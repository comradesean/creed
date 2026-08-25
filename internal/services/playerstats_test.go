package services

import (
	"context"
	"testing"

	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

// submit builds a submission the way the client does: one variant per part with
// only the integer and the tag meaningful, then a trailing byte.
//
// The long and double fields are filled with recognisable rubbish on purpose.
// The client sends uninitialised stack memory there, so a decoder that read
// them would be storing noise, and this is what proves we do not.
func submit(stats []struct {
	stat  uint32
	part  uint8
	value uint32
	extra uint8
}) []byte {
	byStat := map[uint32][]int{}
	var order []uint32
	for i, s := range stats {
		if _, seen := byStat[s.stat]; !seen {
			order = append(order, s.stat)
		}
		byStat[s.stat] = append(byStat[s.stat], i)
	}

	w := qtypes.NewWriter()
	w.ListLen(len(order))
	for _, id := range order {
		w.U32(id)
		w.ListLen(len(byStat[id]))
		for _, i := range byStat[id] {
			s := stats[i]
			w.U8(s.part)
			w.U32(s.value)
			w.U64(0xDEADBEEFCAFEBABE) // stack residue
			w.Double(1.2345e300)      // stack residue
			w.String("")
			w.U8(variantInt32)
			w.U8(s.extra)
		}
	}
	return w.Bytes()
}

type sub = struct {
	stat  uint32
	part  uint8
	value uint32
	extra uint8
}

func TestReadSubmittedStats(t *testing.T) {
	body := submit([]sub{
		{StatExperience, 1, 650000, 0},
		{11, PartTimePlayed, 3600, 2},
		{11, PartSessionsPlayed, 42, 2},
		{11, PartAllTimeKills, 26, 2},
		{11, PartAllTimeDeaths, 28, 2},
	})

	got, err := readSubmittedStats(qtypes.NewReader(body))
	if err != nil {
		t.Fatalf("readSubmittedStats: %v", err)
	}
	if len(got) != 5 {
		t.Fatalf("got %d measurements, want 5: %v", len(got), got)
	}

	want := map[[2]uint32]uint32{
		{StatExperience, 1}:      650000,
		{11, PartTimePlayed}:     3600,
		{11, PartSessionsPlayed}: 42,
		{11, PartAllTimeKills}:   26,
		{11, PartAllTimeDeaths}:  28,
	}
	for _, s := range got {
		key := [2]uint32{s.Stat, uint32(s.Part)}
		if w, ok := want[key]; !ok {
			t.Errorf("unexpected measurement %v", s)
		} else if s.Value != w {
			t.Errorf("statistic %d part %d = %d, want %d", s.Stat, s.Part, s.Value, w)
		}
	}

	if n := sessionsPlayed(got); n != 42 {
		t.Errorf("sessionsPlayed = %d, want 42", n)
	}
}

// The client's AddStat appends rather than replaces, and nothing was found that
// clears its vector between matches, so one submission can carry the same part
// twice. The later element is the later call and must win.
func TestDuplicatePartsLastOneWins(t *testing.T) {
	body := submit([]sub{
		{11, PartAllTimeKills, 26, 2},
		{11, PartAllTimeKills, 31, 2},
	})

	got, err := readSubmittedStats(qtypes.NewReader(body))
	if err != nil {
		t.Fatal(err)
	}
	if len(got) != 1 {
		t.Fatalf("got %d measurements, want the duplicate collapsed: %v", len(got), got)
	}
	if got[0].Value != 31 {
		t.Errorf("value is %d, want the later 31", got[0].Value)
	}
}

// Part 1 is experience on statistic 1 and elapsed time on the ranked boards, so
// a decoder that keyed on the part alone would merge two unrelated figures.
func TestPartOneIsKeyedByStatistic(t *testing.T) {
	body := submit([]sub{
		{StatExperience, 1, 650000, 0},
		{11, 1, 3600, 2},
	})

	got, err := readSubmittedStats(qtypes.NewReader(body))
	if err != nil {
		t.Fatal(err)
	}
	if len(got) != 2 {
		t.Fatalf("got %d measurements, want experience and time kept apart: %v", len(got), got)
	}
}

// A truncated submission must be reported rather than half-decoded into a
// database.
func TestTruncatedSubmissionIsRejected(t *testing.T) {
	body := submit([]sub{{11, PartAllTimeKills, 26, 2}})
	for _, n := range []int{1, 5, 12, len(body) - 1} {
		if _, err := readSubmittedStats(qtypes.NewReader(body[:n])); err == nil {
			t.Errorf("a submission truncated to %d bytes was accepted", n)
		}
	}
}

// A count the client could not have sent is refused before anything is
// allocated from it.
func TestImplausibleCountsAreRejected(t *testing.T) {
	w := qtypes.NewWriter()
	w.ListLen(1 << 20)
	if _, err := readSubmittedStats(qtypes.NewReader(w.Bytes())); err == nil {
		t.Error("an implausible statistic count was accepted")
	}
}

// ---- The leaderboard reads, methods 4, 5 and 6 ----

// standingsOf serves a fixed set of players as every statistic's standings,
// the way the store would for one that all of them have recorded.
func standingsOf(players ...PlayerStanding) *HermesPlayerStats {
	return &HermesPlayerStats{
		Standings: func(context.Context, uint32) ([]PlayerStanding, error) {
			return players, nil
		},
	}
}

// scored is a player with just an All-Time Score, enough to stand on the
// observed board (11, 2).
func scored(principal uint32, name string, score uint32) PlayerStanding {
	return PlayerStanding{Principal: principal, Name: name,
		Parts: map[uint8]uint32{PartAllTimeScore: score}}
}

// dispatchLeaderboard goes through the router, the way adding-a-handler.md
// prescribes, so the method-ID registration is exercised too.
func dispatchLeaderboard(t *testing.T, h *HermesPlayerStats, method uint32, body []byte) []byte {
	t.Helper()
	router := rmc.NewRouter()
	router.Register(h.Service())
	out, err := router.Dispatch(&rmc.Context{}, &rmc.Message{
		Protocol:  rmc.ProtoHermesPlayerStats,
		MethodID:  method,
		IsRequest: true,
		CallID:    9,
		Body:      body,
	})
	if err != nil {
		t.Fatalf("Dispatch: %v", err)
	}
	return out
}

// byRange builds a method 4 request the way the client does, trailing zeros
// included -- its wrappers hard-zero the last two words.
func byRange(stat, part, firstRank, count uint32) []byte {
	w := qtypes.NewWriter()
	w.U32(stat).U32(part).U32(firstRank).U32(count).U32(0).U32(0)
	return w.Bytes()
}

// forPlayer builds a method 5 request; every observed call passes count 1.
func forPlayer(stat, part uint32, name string, count uint32) []byte {
	w := qtypes.NewWriter()
	w.U32(stat).U32(part)
	w.String(name)
	w.U32(count).U32(0).U32(0)
	return w.Bytes()
}

// byNames builds a method 6 request: one (statistic, part) query and the
// player-plus-friends name list, the shape captured on the wire.
func byNames(stat, part uint32, names ...string) []byte {
	w := qtypes.NewWriter()
	w.ListLen(1)
	w.U32(stat).U32(part)
	w.StringList(names)
	return w.Bytes()
}

// lbRow is one decoded leaderboard container, reduced to what the tests
// assert on.
type lbRow struct {
	principal uint32
	name      string
	rank      uint32
	part      uint8
	value     uint32
}

// readLeaderboard decodes a reply the way the client's container reader does
// -- the same decoder ReadPlayerStats replies go through -- and returns the
// rows and the trailing u32.
func readLeaderboard(t *testing.T, body []byte) ([]lbRow, uint32) {
	t.Helper()
	r := qtypes.NewReader(body)

	fatal := func(what string, err error) {
		if err != nil {
			t.Fatalf("reading %s: %v", what, err)
		}
	}

	n, err := r.ListLen()
	fatal("the row count", err)

	rows := make([]lbRow, 0, n)
	for i := 0; i < n; i++ {
		var row lbRow
		row.principal, err = r.U32()
		fatal("a principal", err)
		row.name, err = r.String()
		fatal("a name", err)

		entries, err := r.ListLen()
		fatal("an entry count", err)
		if entries != 1 {
			t.Fatalf("container %d holds %d entries, want the board's one", i, entries)
		}
		_, err = r.U32() // the statistic identifier
		fatal("a statistic", err)
		row.rank, err = r.U32()
		fatal("a rank", err)
		_, err = r.U32() // the float nothing stores
		fatal("the float", err)

		parts, err := r.ListLen()
		fatal("a part count", err)
		if parts != 1 {
			t.Fatalf("container %d holds %d parts, want the ranked one", i, parts)
		}
		row.part, err = r.U8()
		fatal("a part identifier", err)
		row.value, err = r.U32()
		fatal("a value", err)
		// The rest of the first variant, the policy byte, then the two
		// variants nothing consumes.
		skipValueTail := func() {
			_, err = r.U64()
			fatal("a wide value", err)
			_, err = r.U64()
			fatal("a wide value", err)
			_, err = r.String()
			fatal("a variant string", err)
			_, err = r.U8()
			fatal("a type tag", err)
		}
		skipValueTail()
		_, err = r.U8()
		fatal("the policy byte", err)
		for skip := 0; skip < 2; skip++ {
			_, err = r.U32()
			fatal("a variant integer", err)
			skipValueTail()
		}
		_, err = r.U64()
		fatal("the timestamp", err)
		rows = append(rows, row)
	}

	total, err := r.U32()
	fatal("the trailing total", err)
	if r.Remaining() != 0 {
		t.Fatalf("%d bytes follow the trailing total", r.Remaining())
	}
	return rows, total
}

// The page arithmetic is 1-based and the ranks are dense: the UI computes page
// starts as ((N-1)/pageSize)*pageSize + 1, so rank 1 is the first row and a
// gap or a zero breaks its stepping.
func TestLeaderboardRangeIsOneBasedAndDense(t *testing.T) {
	h := standingsOf(
		scored(1, "third", 30),
		scored(2, "first", 90),
		scored(3, "fifth", 10),
		scored(4, "second", 50),
		scored(5, "fourth", 20),
	)

	rows, total := readLeaderboard(t, dispatchLeaderboard(t, h,
		MethodPlayerStatsLeaderboardByRange, byRange(11, 2, 1, 20)))
	if total != 5 {
		t.Errorf("total is %d, want the board's 5", total)
	}
	if len(rows) != 5 {
		t.Fatalf("got %d rows, want the whole 5-row board", len(rows))
	}
	for i, want := range []string{"first", "second", "third", "fourth", "fifth"} {
		if rows[i].name != want {
			t.Errorf("row %d is %q, want %q", i, rows[i].name, want)
		}
		if rows[i].rank != uint32(i+1) {
			t.Errorf("row %d has rank %d, want the dense 1-based %d", i, rows[i].rank, i+1)
		}
		if rows[i].part != 2 {
			t.Errorf("row %d carries part %d, want the ranked part 2", i, rows[i].part)
		}
	}
}

// A page that runs off the end of the board is a partial page, and a page past
// the end is empty -- both with the true total, and neither an error.
func TestLeaderboardPartialAndOvershootingPages(t *testing.T) {
	h := standingsOf(scored(1, "a", 50), scored(2, "b", 40), scored(3, "c", 30),
		scored(4, "d", 20), scored(5, "e", 10))

	rows, total := readLeaderboard(t, dispatchLeaderboard(t, h,
		MethodPlayerStatsLeaderboardByRange, byRange(11, 2, 4, 20)))
	if len(rows) != 2 || total != 5 {
		t.Fatalf("page from rank 4 gave %d rows over total %d, want 2 over 5", len(rows), total)
	}
	if rows[0].rank != 4 || rows[1].rank != 5 {
		t.Errorf("partial page ranks are %d, %d, want 4, 5", rows[0].rank, rows[1].rank)
	}

	rows, total = readLeaderboard(t, dispatchLeaderboard(t, h,
		MethodPlayerStatsLeaderboardByRange, byRange(11, 2, 21, 20)))
	if len(rows) != 0 || total != 5 {
		t.Errorf("page past the end gave %d rows over total %d, want 0 over 5", len(rows), total)
	}
}

// A board with no data is the normal state of a fresh server, and it must be
// an answer, never an RMC error: the error path is exactly what makes the
// client declare the whole server unavailable.
func TestEmptyLeaderboardIsAnAnswerNotAnError(t *testing.T) {
	for name, h := range map[string]*HermesPlayerStats{
		"no store": {},
		"no rows":  standingsOf(),
		"store err": {Standings: func(context.Context, uint32) ([]PlayerStanding, error) {
			return nil, context.DeadlineExceeded
		}},
	} {
		for method, body := range map[uint32][]byte{
			MethodPlayerStatsLeaderboardByRange:       byRange(11, 2, 1, 20),
			MethodPlayerStatsLeaderboardForPlayer:     forPlayer(11, 2, "comradesean", 1),
			MethodPlayerStatsLeaderboardByPlayerNames: byNames(11, 2, "comradesean"),
		} {
			rows, total := readLeaderboard(t, dispatchLeaderboard(t, h, method, body))
			if len(rows) != 0 || total != 0 {
				t.Errorf("%s method %d: got %d rows over total %d, want an empty board",
					name, method, len(rows), total)
			}
		}
	}
}

// Method 5 is "this player's row": their rank on the full board, over the full
// board's total. A player with nothing recorded gets no row -- not an invented
// one -- over the total the board really has.
func TestLeaderboardRowForPlayer(t *testing.T) {
	h := standingsOf(scored(1, "ahead", 90), scored(2, "comradesean", 50), scored(3, "behind", 10))

	rows, total := readLeaderboard(t, dispatchLeaderboard(t, h,
		MethodPlayerStatsLeaderboardForPlayer, forPlayer(11, 2, "comradesean", 1)))
	if len(rows) != 1 || total != 3 {
		t.Fatalf("got %d rows over total %d, want the one row over 3", len(rows), total)
	}
	if rows[0].name != "comradesean" || rows[0].rank != 2 || rows[0].value != 50 {
		t.Errorf("row is %+v, want comradesean at rank 2 with 50", rows[0])
	}

	rows, total = readLeaderboard(t, dispatchLeaderboard(t, h,
		MethodPlayerStatsLeaderboardForPlayer, forPlayer(11, 2, "stranger", 1)))
	if len(rows) != 0 || total != 3 {
		t.Errorf("an unknown player got %d rows over total %d, want none over 3", len(rows), total)
	}
}

// Method 6 ranks only the named set -- the player and their friends -- and a
// name with nothing on the board gets no row, the way getNewsMessages drops
// identifiers it never minted. The ranks are dense within the set, so the
// friends screen's paging arithmetic holds.
func TestLeaderboardByPlayerNamesDropsTheUnknown(t *testing.T) {
	h := standingsOf(
		scored(1, "somebody", 99), // on the board, not named: must not appear
		scored(2, "comradesean", 50),
		scored(3, "gmnomad", 70),
	)

	rows, total := readLeaderboard(t, dispatchLeaderboard(t, h,
		MethodPlayerStatsLeaderboardByPlayerNames,
		byNames(11, 2, "comradesean", "gmnomad", "mgnomad2")))
	if total != 2 {
		t.Errorf("total is %d, want the 2 named players with data", total)
	}
	if len(rows) != 2 {
		t.Fatalf("got %d rows, want gmnomad and comradesean: %+v", len(rows), rows)
	}
	if rows[0].name != "gmnomad" || rows[0].rank != 1 {
		t.Errorf("first row is %q at rank %d, want gmnomad at 1", rows[0].name, rows[0].rank)
	}
	if rows[1].name != "comradesean" || rows[1].rank != 2 {
		t.Errorf("second row is %q at rank %d, want comradesean at the dense 2", rows[1].name, rows[1].rank)
	}
}

// The derived boards divide one part by another, and a zero divisor is not an
// edge case: every player starts with no deaths, no sessions and no chases.
// They rank as zero -- the value a player with nothing recorded has -- rather
// than dividing by it.
func TestDerivedBoardWithAZeroDivisor(t *testing.T) {
	kd := func(principal uint32, name string, kills, deaths uint32) PlayerStanding {
		return PlayerStanding{Principal: principal, Name: name, Parts: map[uint8]uint32{
			PartAllTimeKills: kills, PartAllTimeDeaths: deaths,
		}}
	}
	h := standingsOf(
		kd(1, "undying", 10, 0), // the zero divisor
		kd(2, "sharp", 4, 2),    // 2.00, stored as the client's hundredths: 200
		kd(3, "even", 3, 4),     // 0.75 -> 75
	)

	rows, total := readLeaderboard(t, dispatchLeaderboard(t, h,
		MethodPlayerStatsLeaderboardByRange, byRange(11, 12, 1, 20)))
	if total != 3 || len(rows) != 3 {
		t.Fatalf("got %d rows over total %d, want all 3", len(rows), total)
	}
	want := []struct {
		name  string
		value uint32
	}{{"sharp", 200}, {"even", 75}, {"undying", 0}}
	for i, w := range want {
		if rows[i].name != w.name || rows[i].value != w.value {
			t.Errorf("row %d is %q with %d, want %q with %d",
				i, rows[i].name, rows[i].value, w.name, w.value)
		}
	}
}
