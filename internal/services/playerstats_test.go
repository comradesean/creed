package services

import (
	"context"
	"fmt"
	"slices"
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

// forPlayer builds a method 5 request. Two counts are observed on the wire:
// 1 on every board opening, and 30 -- the 10-row page plus the broker's 20 --
// from the ME button.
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
// assert on. part and value are the row's first part -- the ranked one, which
// leads every column set -- and parts is everything the row carries, in the
// order written, because the client's screen fetches its columns from the row
// by part identifier and a missing one is a client crash, not a blank cell.
type lbRow struct {
	principal uint32
	name      string
	rank      uint32
	part      uint8
	value     uint32
	parts     []uint8
	values    map[uint8]uint32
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
		if parts < 1 {
			t.Fatalf("container %d holds no parts; the screen has nothing to fetch", i)
		}
		row.values = make(map[uint8]uint32, parts)
		// The rest of a variant after its i32, the policy byte, then the two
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
		for p := 0; p < parts; p++ {
			id, err := r.U8()
			fatal("a part identifier", err)
			value, err := r.U32()
			fatal("a value", err)
			skipValueTail()
			_, err = r.U8()
			fatal("the policy byte", err)
			for skip := 0; skip < 2; skip++ {
				_, err = r.U32()
				fatal("a variant integer", err)
				skipValueTail()
			}
			row.parts = append(row.parts, id)
			row.values[id] = value
		}
		row.part, row.value = row.parts[0], row.values[row.parts[0]]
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

// The ME button's method 5 -- count > 1 -- must cover the player's page to
// its end or the client hangs on "Update in progress..." forever: its
// completion records how far the reply reached (rank of row 0 through
// min(rank + rows - 1, trailing u32)) and serves the player's page only from
// inside that window; a refetch on a miss is swallowed by the screen's own
// in-flight flag, and nothing retries. On a two-player board that means
// padding: placeholder rows through rank 10, and the trailing u32 raised to
// match, because the client clamps its coverage to it.
func TestLeaderboardMEWindowCoversThePlayersPage(t *testing.T) {
	h := standingsOf(scored(1, "comradesean", 90), scored(2, "gmnomad", 10))

	rows, total := readLeaderboard(t, dispatchLeaderboard(t, h,
		MethodPlayerStatsLeaderboardForPlayer, forPlayer(11, 2, "comradesean", 30)))
	if len(rows) != 10 {
		t.Fatalf("got %d rows, want the full 10-row page the client demands", len(rows))
	}
	if total != 10 {
		t.Errorf("trailing total is %d, want it raised to the padded 10: the client"+
			" clamps its coverage to this value and a truthful 2 undoes the padding", total)
	}
	for i, row := range rows {
		if row.rank != uint32(i+1) {
			t.Errorf("row %d has rank %d, want the contiguous %d", i, row.rank, i+1)
		}
		if want := []uint8{2, 1, 3}; len(row.parts) != 3 ||
			row.parts[0] != want[0] || row.parts[1] != want[1] || row.parts[2] != want[2] {
			t.Errorf("row %d carries parts %v, want the board's full column set %v"+
				" -- a padded row with a column missing is the same client crash"+
				" as a real one", i, row.parts, want)
		}
	}
	if rows[0].name != "comradesean" || rows[1].name != "gmnomad" {
		t.Errorf("real rows are %q, %q, want comradesean then gmnomad", rows[0].name, rows[1].name)
	}
	for i := 2; i < 10; i++ {
		if rows[i].name != "" || rows[i].value != 0 {
			t.Errorf("padding row %d is %q with %d, want a blank zero row", i, rows[i].name, rows[i].value)
		}
	}
}

// A player with nothing recorded still presses ME. The client can only leave
// the wait by finding the player's own row in the reply -- its no-rank
// fallback provably never satisfies its own coverage check -- so they are
// seated in a placeholder row bearing their name, just below the real board.
func TestLeaderboardMEWindowSeatsTheOffBoardPlayer(t *testing.T) {
	h := standingsOf(scored(1, "ahead", 90), scored(2, "also", 50))

	rows, total := readLeaderboard(t, dispatchLeaderboard(t, h,
		MethodPlayerStatsLeaderboardForPlayer, forPlayer(11, 2, "stranger", 30)))
	if len(rows) != 10 || total != 10 {
		t.Fatalf("got %d rows over total %d, want the 10-row page over 10", len(rows), total)
	}
	if rows[2].name != "stranger" || rows[2].rank != 3 {
		t.Errorf("row 2 is %q at rank %d, want stranger seated at rank 3,"+
			" one below the two-player board", rows[2].name, rows[2].rank)
	}
	for _, i := range []int{3, 9} {
		if rows[i].name != "" {
			t.Errorf("padding row %d is %q, want blank", i, rows[i].name)
		}
	}
}

// On a board deeper than the request, the ME window is real rows alone: it
// starts 10 ranks above the player -- the client's own padding convention,
// and what keeps the window's first rank at or above their page start -- and
// runs the requested count, no placeholders, over the true total.
func TestLeaderboardMEWindowOnADeepBoard(t *testing.T) {
	players := make([]PlayerStanding, 0, 45)
	for i := 1; i <= 45; i++ {
		name := fmt.Sprintf("player%02d", i)
		players = append(players, scored(uint32(i), name, uint32(1000-i)))
	}
	h := standingsOf(players...)

	// player27 sits at rank 27, page 21-30.
	rows, total := readLeaderboard(t, dispatchLeaderboard(t, h,
		MethodPlayerStatsLeaderboardForPlayer, forPlayer(11, 2, "player27", 30)))
	if total != 45 {
		t.Errorf("trailing total is %d, want the true 45: nothing needed raising", total)
	}
	if len(rows) != 29 || rows[0].rank != 17 || rows[len(rows)-1].rank != 45 {
		t.Fatalf("window is %d rows, ranks %d-%d; want ranks 17-45 -- ten above the"+
			" player, then the board to its true end",
			len(rows), rows[0].rank, rows[len(rows)-1].rank)
	}
	for _, row := range rows {
		if row.name == "" {
			t.Errorf("rank %d is blank; a board this deep needs no padding", row.rank)
		}
	}
}

// A player on a partial last page is the deep-board case that still needs
// padding: the client wants coverage to their page's end, which is past the
// board's true bottom whenever the total is not a multiple of the page.
func TestLeaderboardMEWindowPadsThePartialLastPage(t *testing.T) {
	players := make([]PlayerStanding, 0, 12)
	for i := 1; i <= 12; i++ {
		players = append(players, scored(uint32(i), fmt.Sprintf("player%02d", i), uint32(100-i)))
	}
	h := standingsOf(players...)

	// player12 is rank 12, on page 11-20; ranks 13-20 do not exist.
	rows, total := readLeaderboard(t, dispatchLeaderboard(t, h,
		MethodPlayerStatsLeaderboardForPlayer, forPlayer(11, 2, "player12", 30)))
	if total != 20 {
		t.Errorf("trailing total is %d, want 20, the padded page end", total)
	}
	if len(rows) != 19 || rows[0].rank != 2 || rows[len(rows)-1].rank != 20 {
		t.Fatalf("window is %d rows, ranks %d-%d; want ranks 2-20",
			len(rows), rows[0].rank, rows[len(rows)-1].rank)
	}
	if rows[10].name != "player12" {
		t.Errorf("rank 12 is %q, want player12", rows[10].name)
	}
	for i := 11; i < 19; i++ {
		if rows[i].name != "" {
			t.Errorf("rank %d is %q, want the blank padding below the real board",
				rows[i].rank, rows[i].name)
		}
	}
}

// Method 6 ranks only the named set -- the player and their friends -- and a
// name with nothing on the board gets no row: the client's friends completion
// never revisits the request's names, so the reply is the subset that exists,
// which is what a retail server must have answered constantly. Ranks are
// non-zero (a zero-ranked row is silently dropped client-side) and dense
// within the set; the client sorts by the field and derives positions itself.
//
// The trailing u32 is a coverage claim, not the row count: the client copies
// it into its cache window's end and demands the visible page be covered
// before serving, while replacing its own total with the rows it kept -- so
// serving the row count hung every FRIENDS board, and the claim must reach
// the page end.
func TestLeaderboardByPlayerNamesDropsTheUnknown(t *testing.T) {
	h := standingsOf(
		scored(1, "somebody", 99), // on the board, not named: must not appear
		scored(2, "comradesean", 50),
		scored(3, "gmnomad", 70),
	)

	rows, total := readLeaderboard(t, dispatchLeaderboard(t, h,
		MethodPlayerStatsLeaderboardByPlayerNames,
		byNames(11, 2, "comradesean", "gmnomad", "mgnomad2")))
	if total != 10 {
		t.Errorf("trailing u32 is %d, want the page-covering claim 10: the client"+
			" serves the visible page only if this reaches its end, and shows"+
			" its own row count as the total regardless", total)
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

// The friends coverage claim rounds to the end of the last page the set
// occupies, so a set deeper than one page can be paged all the way down;
// an empty set claims nothing, because the client's empty path draws
// without consulting coverage.
func TestLeaderboardByPlayerNamesClaimsThroughTheLastPage(t *testing.T) {
	players := make([]PlayerStanding, 0, 15)
	names := make([]string, 0, 15)
	for i := 1; i <= 15; i++ {
		name := fmt.Sprintf("friend%02d", i)
		players = append(players, scored(uint32(i), name, uint32(100-i)))
		names = append(names, name)
	}
	h := standingsOf(players...)

	rows, total := readLeaderboard(t, dispatchLeaderboard(t, h,
		MethodPlayerStatsLeaderboardByPlayerNames, byNames(11, 2, names...)))
	if len(rows) != 15 || total != 20 {
		t.Errorf("15 friends gave %d rows over claim %d, want 15 over 20 --"+
			" the end of page 2, which ranks 11-15 sit on", len(rows), total)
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

// Every row must carry every part the board's screen fetches -- the client
// looks each column up by part identifier and dereferences the result without
// a null check (update 0x436610), so a row served with only the ranked part
// crashes it. The column sets are the client's own board-to-parts table
// (update 0x246ab8, templar override at 0x436360); the ranked part leads each
// set. A part the player never recorded still gets a row, as zero -- the
// templar boards fetch parts 6 and 7, which no submission ever carries.
func TestLeaderboardRowsCarryEveryColumnTheScreenFetches(t *testing.T) {
	boards := []struct {
		stat, part uint32
		columns    []uint8
	}{
		{11, 2, []uint8{2, 1, 3}},     // ALL-TIME SCORE
		{11, 3, []uint8{3, 1, 4}},     // AVERAGE SCORE PER SESSION
		{11, 12, []uint8{12, 1, 15}},  // KILLS/DEATHS RATIO
		{11, 4, []uint8{4, 5, 13}},    // BEST SESSION SCORE
		{11, 25, []uint8{25, 24, 28}}, // CHASE AND ESCAPE
		{11, 13, []uint8{13, 16, 22}}, // KILLS
		{11, 17, []uint8{17, 18, 19}}, // STUNS
		{3, 1, []uint8{1, 6, 2, 7}},   // TEMPLAR GRADE, FREE FOR ALL MODES
	}

	// One player with a few raw counters; most columns have no recorded row
	// and must still be served, as zero.
	h := standingsOf(PlayerStanding{Principal: 1, Name: "comradesean",
		Parts: map[uint8]uint32{
			PartAllTimeScore:   1200,
			PartSessionsPlayed: 4,
		}})

	for _, b := range boards {
		rows, _ := readLeaderboard(t, dispatchLeaderboard(t, h,
			MethodPlayerStatsLeaderboardByRange, byRange(b.stat, b.part, 1, 20)))
		if len(rows) != 1 {
			t.Fatalf("board (%d, %d): got %d rows, want the one player", b.stat, b.part, len(rows))
		}
		row := rows[0]
		if !slices.Equal(row.parts, b.columns) {
			t.Errorf("board (%d, %d) carries parts %v, want the screen's columns %v",
				b.stat, b.part, row.parts, b.columns)
		}
	}

	// A derived column is computed from the raw counters, not read as stored:
	// board (11, 2)'s third column is part 3, score per session, and this
	// player's is 1200/4 in the client's hundredths.
	rows, _ := readLeaderboard(t, dispatchLeaderboard(t, h,
		MethodPlayerStatsLeaderboardByRange, byRange(11, 2, 1, 20)))
	if got := rows[0].values[3]; got != 30000 {
		t.Errorf("part 3 is %d, want 1200/4 in hundredths = 30000", got)
	}
	if got := rows[0].values[1]; got != 0 {
		t.Errorf("part 1 is %d, want the unrecorded part served as zero", got)
	}
}

// A part outside the client's board table names a screen we have never seen,
// so there is no column set to invent: the reply carries the ranked part
// alone, exactly as before.
func TestUnknownBoardCarriesTheRankedPartAlone(t *testing.T) {
	h := standingsOf(PlayerStanding{Principal: 1, Name: "comradesean",
		Parts: map[uint8]uint32{9: 7}})

	rows, _ := readLeaderboard(t, dispatchLeaderboard(t, h,
		MethodPlayerStatsLeaderboardByRange, byRange(11, 9, 1, 20)))
	if len(rows) != 1 {
		t.Fatalf("got %d rows, want 1", len(rows))
	}
	if !slices.Equal(rows[0].parts, []uint8{9}) || rows[0].value != 7 {
		t.Errorf("row carries %v with value %d, want just part 9 with 7", rows[0].parts, rows[0].value)
	}
}
