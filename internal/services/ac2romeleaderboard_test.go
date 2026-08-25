package services

import (
	"context"
	"encoding/hex"
	"errors"
	"testing"

	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

func dispatchAC2Rome(t *testing.T, l *AC2RomeLeaderboard, account *rmc.Account, method uint32, body []byte) []byte {
	t.Helper()

	router := rmc.NewRouter()
	router.Register(l.Service())

	out, err := router.Dispatch(&rmc.Context{Account: account}, &rmc.Message{
		Protocol:  rmc.ProtoAC2RomeLeaderboard,
		MethodID:  method,
		IsRequest: true,
		CallID:    1,
		Body:      body,
	})
	if err != nil {
		t.Fatalf("Dispatch method %d: %v", method, err)
	}
	return out
}

// ac2SampleBoard is three players on one mission, already ranked.
func ac2SampleBoard() []LeaderboardEntry {
	return []LeaderboardEntry{
		{Rank: 1, Principal: 0x10001, Name: "first", Score: 1000},
		{Rank: 2, Principal: 0x10002, Name: "second", Score: 2000},
		{Rank: 3, Principal: 0x10003, Name: "third", Score: 3000},
	}
}

func ac2BoardServing(rows []LeaderboardEntry) *AC2RomeLeaderboard {
	return &AC2RomeLeaderboard{
		Board: func(context.Context, uint32) ([]LeaderboardEntry, error) { return rows, nil },
		Count: func(context.Context, uint32) (int, error) { return len(rows), nil },
	}
}

// ac2ReadEntries decodes a qlist<LeaderboardEntry>: rank, then the flat
// StatboardEntry of player, name and figure.
func ac2ReadEntries(t *testing.T, body []byte) []LeaderboardEntry {
	t.Helper()

	r := qtypes.NewReader(body)
	n, err := r.ListLen()
	if err != nil {
		t.Fatalf("list length: %v", err)
	}
	out := make([]LeaderboardEntry, 0, n)
	for i := 0; i < n; i++ {
		var e LeaderboardEntry
		if e.Rank, err = r.U32(); err != nil {
			t.Fatalf("row %d rank: %v", i, err)
		}
		if e.Principal, err = r.U32(); err != nil {
			t.Fatalf("row %d principal: %v", i, err)
		}
		if e.Name, err = r.String(); err != nil {
			t.Fatalf("row %d name: %v", i, err)
		}
		if e.Score, err = r.U32(); err != nil {
			t.Fatalf("row %d score: %v", i, err)
		}
		out = append(out, e)
	}
	if r.Remaining() != 0 {
		t.Errorf("%d bytes left over after decoding %d rows", r.Remaining(), n)
	}
	return out
}

func ac2Req(fields ...uint32) []byte {
	w := qtypes.NewWriter()
	for _, f := range fields {
		w.U32(f)
	}
	return w.Bytes()
}

// The bodies below are captured calls from
// runtime/logs/acbserver-20260813-211956.log, copied verbatim. They pin the
// decode to real bytes: read big-endian the first would be mission 117440512,
// and the two-band structure the log actually shows would vanish into noise.
func TestSubmitStatsDecodesCapturedBodies(t *testing.T) {
	cases := []struct {
		body        string
		missionType uint32
		friends     uint32
		timeMS      uint32
	}{
		{"0700000000000000071c0000", 7, 0, 7175},
		{"1f000000000000006c0f0000", 31, 0, 3948},
		{"67000000000000002a000000", 103, 0, 42},
		{"6b0000000000000009030000", 107, 0, 777},
	}

	for _, c := range cases {
		body, err := hex.DecodeString(c.body)
		if err != nil {
			t.Fatalf("decode %s: %v", c.body, err)
		}
		mission, friends, timeMS, err := decodeSubmitStats(body)
		if err != nil {
			t.Fatalf("%s: %v", c.body, err)
		}
		if mission != c.missionType || friends != c.friends || timeMS != c.timeMS {
			t.Errorf("%s: got %d/%d/%d, want %d/%d/%d", c.body,
				mission, friends, timeMS, c.missionType, c.friends, c.timeMS)
		}
	}
}

// A submission is recorded against whoever made the call. The request carries
// no player identifier of its own, so the session is the only thing that says
// whose score this is.
func TestSubmitStatsStoresAgainstTheCaller(t *testing.T) {
	var got struct {
		principal, mission, timeMS, friends uint32
		calls                               int
	}
	l := &AC2RomeLeaderboard{
		Record: func(_ context.Context, principal, mission, timeMS, friends uint32) error {
			got.principal, got.mission, got.timeMS, got.friends = principal, mission, timeMS, friends
			got.calls++
			return nil
		},
	}

	body, err := hex.DecodeString("0700000000000000071c0000")
	if err != nil {
		t.Fatal(err)
	}
	out := dispatchAC2Rome(t, l, &rmc.Account{PID: 0x10001}, MethodAC2RomeSubmitStats, body)

	// The DDL declares no return value, so a reply body would be wrong.
	if len(out) != 0 {
		t.Errorf("replied with %d bytes, want none", len(out))
	}
	if got.calls != 1 {
		t.Fatalf("Record called %d times, want once", got.calls)
	}
	if got.principal != 0x10001 || got.mission != 7 || got.timeMS != 7175 {
		t.Errorf("stored %+v, want principal 0x10001, mission 7, 7175ms", got)
	}
}

// A storage failure must not become an RMC error: nothing reads the reply, so
// the only thing an error could achieve is a log line the server already
// writes itself.
func TestSubmitStatsSurvivesAStorageFailure(t *testing.T) {
	l := &AC2RomeLeaderboard{
		Record: func(context.Context, uint32, uint32, uint32, uint32) error {
			return errors.New("database is gone")
		},
	}

	body, err := hex.DecodeString("0700000000000000071c0000")
	if err != nil {
		t.Fatal(err)
	}
	if out := dispatchAC2Rome(t, l, &rmc.Account{PID: 0x10001}, MethodAC2RomeSubmitStats, body); len(out) != 0 {
		t.Errorf("replied with %d bytes, want none", len(out))
	}
}

// Without a database the service still answers. An RMC error here is what
// paints "server is not available"; an empty board is a state the screens are
// built to draw.
func TestBoardsAreEmptyWithoutADatabase(t *testing.T) {
	l := &AC2RomeLeaderboard{}

	if rows := ac2ReadEntries(t, dispatchAC2Rome(t, l, nil, MethodAC2RomeGetRanks, ac2Req(7, 0, 10))); len(rows) != 0 {
		t.Errorf("got %d rows, want none", len(rows))
	}

	count, err := qtypes.NewReader(dispatchAC2Rome(t, l, nil, MethodAC2RomeGetRanksCount, ac2Req(7))).U32()
	if err != nil {
		t.Fatal(err)
	}
	if count != 0 {
		t.Errorf("count = %d, want 0", count)
	}
}

// A board that fails to read is reported as empty for the same reason.
func TestABoardThatFailsToReadIsEmptyNotAnError(t *testing.T) {
	l := &AC2RomeLeaderboard{
		Board: func(context.Context, uint32) ([]LeaderboardEntry, error) {
			return nil, errors.New("database is gone")
		},
	}
	if rows := ac2ReadEntries(t, dispatchAC2Rome(t, l, nil, MethodAC2RomeGetRanks, ac2Req(7, 0, 10))); len(rows) != 0 {
		t.Errorf("got %d rows, want none", len(rows))
	}
}

func TestGetRanksCountAnswersTheBoardSize(t *testing.T) {
	l := ac2BoardServing(ac2SampleBoard())
	count, err := qtypes.NewReader(dispatchAC2Rome(t, l, nil, MethodAC2RomeGetRanksCount, ac2Req(7))).U32()
	if err != nil {
		t.Fatal(err)
	}
	if count != 3 {
		t.Errorf("count = %d, want 3", count)
	}
}

func TestGetRanksPagesTheBoard(t *testing.T) {
	l := ac2BoardServing(ac2SampleBoard())

	rows := ac2ReadEntries(t, dispatchAC2Rome(t, l, nil, MethodAC2RomeGetRanks, ac2Req(7, 1, 2)))
	if len(rows) != 2 {
		t.Fatalf("got %d rows, want 2", len(rows))
	}
	if rows[0].Rank != 2 || rows[1].Rank != 3 {
		t.Errorf("page starts at rank %d and ends at %d, want 2 then 3", rows[0].Rank, rows[1].Rank)
	}

	// A window past the end is empty, not an error and not a wrapped page.
	if rows := ac2ReadEntries(t, dispatchAC2Rome(t, l, nil, MethodAC2RomeGetRanks, ac2Req(7, 99, 10))); len(rows) != 0 {
		t.Errorf("past the end got %d rows, want none", len(rows))
	}
}

// GetFriendScores answers with StatboardEntry -- no rank -- so its rows are
// three fields, not four. Decoding it as a ranked list would silently read the
// player identifier as a rank.
func TestGetFriendScoresAnswersOnlyTheNamedPlayersUnranked(t *testing.T) {
	l := ac2BoardServing(ac2SampleBoard())

	body := dispatchAC2Rome(t, l, nil, MethodAC2RomeGetFriendScores, ac2Req(7, 2, 0x10003, 0x10001))
	r := qtypes.NewReader(body)
	n, err := r.ListLen()
	if err != nil {
		t.Fatal(err)
	}
	if n != 2 {
		t.Fatalf("got %d rows, want the 2 players asked for", n)
	}

	// Board order, not request order: the reply is a ranked fragment.
	for i, want := range []LeaderboardEntry{
		{Principal: 0x10001, Name: "first", Score: 1000},
		{Principal: 0x10003, Name: "third", Score: 3000},
	} {
		principal, err := r.U32()
		if err != nil {
			t.Fatal(err)
		}
		name, err := r.String()
		if err != nil {
			t.Fatal(err)
		}
		score, err := r.U32()
		if err != nil {
			t.Fatal(err)
		}
		if principal != want.Principal || name != want.Name || score != want.Score {
			t.Errorf("row %d = %d/%q/%d, want %d/%q/%d", i,
				principal, name, score, want.Principal, want.Name, want.Score)
		}
	}
	if r.Remaining() != 0 {
		t.Errorf("%d bytes left over -- the row shape is wrong", r.Remaining())
	}
}

func TestGetPlayerRanksCarriesTheRanks(t *testing.T) {
	l := ac2BoardServing(ac2SampleBoard())

	rows := ac2ReadEntries(t, dispatchAC2Rome(t, l, nil, MethodAC2RomeGetPlayerRanks, ac2Req(7, 1, 0x10002)))
	if len(rows) != 1 {
		t.Fatalf("got %d rows, want 1", len(rows))
	}
	if rows[0].Rank != 2 || rows[0].Principal != 0x10002 {
		t.Errorf("row = %+v, want rank 2 for 0x10002", rows[0])
	}
}

// The window is centred on the player and slides to stay inside the board, so
// somebody at either end still gets a full one rather than a short page.
func TestGetRanksNearPlayerCentresAndClampsTheWindow(t *testing.T) {
	board := []LeaderboardEntry{}
	for i := uint32(1); i <= 10; i++ {
		board = append(board, LeaderboardEntry{Rank: i, Principal: 0x10000 + i, Name: "p", Score: i * 100})
	}
	l := ac2BoardServing(board)

	// Mid-board: centred.
	rows := ac2ReadEntries(t, dispatchAC2Rome(t, l, nil, MethodAC2RomeGetRanksNearPlayer, ac2Req(7, 0x10005, 3)))
	if len(rows) != 3 || rows[0].Rank != 4 || rows[2].Rank != 6 {
		t.Errorf("mid-board window = %v, want ranks 4-6", ac2RanksOf(rows))
	}

	// At the top: slid down, still full length.
	rows = ac2ReadEntries(t, dispatchAC2Rome(t, l, nil, MethodAC2RomeGetRanksNearPlayer, ac2Req(7, 0x10001, 3)))
	if len(rows) != 3 || rows[0].Rank != 1 || rows[2].Rank != 3 {
		t.Errorf("top window = %v, want ranks 1-3", ac2RanksOf(rows))
	}

	// At the bottom: slid up, still full length.
	rows = ac2ReadEntries(t, dispatchAC2Rome(t, l, nil, MethodAC2RomeGetRanksNearPlayer, ac2Req(7, 0x1000a, 3)))
	if len(rows) != 3 || rows[0].Rank != 8 || rows[2].Rank != 10 {
		t.Errorf("bottom window = %v, want ranks 8-10", ac2RanksOf(rows))
	}

	// A window wider than the board is the whole board, not a padded one.
	rows = ac2ReadEntries(t, dispatchAC2Rome(t, l, nil, MethodAC2RomeGetRanksNearPlayer, ac2Req(7, 0x10005, 99)))
	if len(rows) != 10 {
		t.Errorf("oversized window returned %d rows, want the whole board of 10", len(rows))
	}
}

// A player with no score on this board is asking "show me where I am". The top
// of the board answers that; an empty reply is a blank screen.
func TestGetRanksNearAnAbsentPlayerShowsTheTop(t *testing.T) {
	l := ac2BoardServing(ac2SampleBoard())

	rows := ac2ReadEntries(t, dispatchAC2Rome(t, l, nil, MethodAC2RomeGetRanksNearPlayer, ac2Req(7, 0xdead, 2)))
	if len(rows) != 2 || rows[0].Rank != 1 {
		t.Errorf("window = %v, want the top two", ac2RanksOf(rows))
	}
}

// The client resolves each row's principal through SonyNP and formats the row
// around the answer; one it cannot resolve is a recorded crash. A nameless row
// cannot resolve, so it is dropped -- and the ranks around it are left alone,
// because the dropped player really does hold that place.
func TestNamelessRowsAreDroppedWithoutRenumbering(t *testing.T) {
	l := ac2BoardServing([]LeaderboardEntry{
		{Rank: 1, Principal: 0x10001, Name: "named", Score: 1000},
		{Rank: 2, Principal: 0x10002, Name: "", Score: 2000},
		{Rank: 3, Principal: 0x10003, Name: "also-named", Score: 3000},
	})

	rows := ac2ReadEntries(t, dispatchAC2Rome(t, l, nil, MethodAC2RomeGetRanks, ac2Req(7, 0, 10)))
	if len(rows) != 2 {
		t.Fatalf("got %d rows, want the 2 that can be resolved", len(rows))
	}
	if rows[0].Rank != 1 || rows[1].Rank != 3 {
		t.Errorf("ranks = %v, want 1 and 3 kept as they were", ac2RanksOf(rows))
	}
}

// The protocol id is the whole finding: this build registers
// AC2RomeLeaderboardProtocol as 115, not the 119 the PC community server uses.
func TestAC2RomeLeaderboardIsProtocol73(t *testing.T) {
	if got := rmc.ProtoAC2RomeLeaderboard; got != 0x73 {
		t.Errorf("AC2RomeLeaderboard = %#x, want 0x73", uint16(got))
	}
	if got := rmc.ProtoAC2RomeLeaderboard.String(); got != "AC2RomeLeaderboard" {
		t.Errorf("name = %q", got)
	}
}

func ac2RanksOf(rows []LeaderboardEntry) []uint32 {
	out := make([]uint32, len(rows))
	for i, e := range rows {
		out[i] = e.Rank
	}
	return out
}
