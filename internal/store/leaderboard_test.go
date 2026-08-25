package store

import (
	"context"
	"testing"
)

// A board ranks each player once, by their best run -- not once per attempt.
// Storing every submission is what makes that a read-path decision, so this is
// the test that the read path actually makes it.
func TestLeaderboardRanksBestRunPerPlayer(t *testing.T) {
	s := open(t)
	ctx := context.Background()

	fast, err := s.AccountFor(ctx, "fast-player", 1)
	if err != nil {
		t.Fatal(err)
	}
	slow, err := s.AccountFor(ctx, "slow-player", 2)
	if err != nil {
		t.Fatal(err)
	}

	// The slower player goes first and improves; the faster one runs once.
	for _, sub := range []struct {
		principal uint32
		timeMS    uint32
		at        int64
	}{
		{slow.Principal, 9000, 10},
		{slow.Principal, 5000, 20},
		{fast.Principal, 3000, 30},
	} {
		if err := s.RecordLeaderboardScore(ctx, LeaderboardSubmission{Principal: sub.principal, Mission: 7, TimeMS: sub.timeMS, Friends: 0, At: sub.at}); err != nil {
			t.Fatal(err)
		}
	}

	board, err := s.Leaderboard(ctx, 7)
	if err != nil {
		t.Fatal(err)
	}
	if len(board) != 2 {
		t.Fatalf("board has %d rows, want one per player", len(board))
	}
	if board[0].Principal != fast.Principal || board[0].Rank != 1 || board[0].Score != 3000 {
		t.Errorf("first row = %+v, want rank 1, %d, 3000", board[0], fast.Principal)
	}
	if board[1].Principal != slow.Principal || board[1].Rank != 2 || board[1].Score != 5000 {
		t.Errorf("second row = %+v, want rank 2, %d, 5000 (their best, not their first)", board[1], slow.Principal)
	}
	if board[0].Name != "fast-player" {
		t.Errorf("name = %q, want the account's online ID", board[0].Name)
	}
}

// A tie is broken by who got there first, so that an existing rank never moves
// because somebody else matched it later.
func TestLeaderboardBreaksTiesByWhoGotThereFirst(t *testing.T) {
	s := open(t)
	ctx := context.Background()

	first, err := s.AccountFor(ctx, "first-there", 1)
	if err != nil {
		t.Fatal(err)
	}
	later, err := s.AccountFor(ctx, "matched-later", 2)
	if err != nil {
		t.Fatal(err)
	}
	if err := s.RecordLeaderboardScore(ctx, LeaderboardSubmission{Principal: first.Principal, Mission: 7, TimeMS: 4000, Friends: 0, At: 10}); err != nil {
		t.Fatal(err)
	}
	if err := s.RecordLeaderboardScore(ctx, LeaderboardSubmission{Principal: later.Principal, Mission: 7, TimeMS: 4000, Friends: 0, At: 99}); err != nil {
		t.Fatal(err)
	}

	board, err := s.Leaderboard(ctx, 7)
	if err != nil {
		t.Fatal(err)
	}
	if board[0].Principal != first.Principal {
		t.Errorf("rank 1 is %d, want %d -- the earlier submission", board[0].Principal, first.Principal)
	}
}

// Boards are per mission. A score on one must not appear on another, or every
// board would show the same rows.
func TestLeaderboardsAreSeparatePerMission(t *testing.T) {
	s := open(t)
	ctx := context.Background()

	a, err := s.AccountFor(ctx, "player", 1)
	if err != nil {
		t.Fatal(err)
	}
	if err := s.RecordLeaderboardScore(ctx, LeaderboardSubmission{Principal: a.Principal, Mission: 7, TimeMS: 1000, Friends: 0, At: 10}); err != nil {
		t.Fatal(err)
	}

	n, err := s.LeaderboardCount(ctx, 7)
	if err != nil {
		t.Fatal(err)
	}
	if n != 1 {
		t.Errorf("mission 7 count = %d, want 1", n)
	}

	n, err = s.LeaderboardCount(ctx, 103)
	if err != nil {
		t.Fatal(err)
	}
	if n != 0 {
		t.Errorf("mission 103 count = %d, want 0", n)
	}

	board, err := s.Leaderboard(ctx, 103)
	if err != nil {
		t.Fatal(err)
	}
	if len(board) != 0 {
		t.Errorf("mission 103 has %d rows, want none", len(board))
	}
}

// Repeat runs are all kept. The count is of players, not attempts -- it feeds
// GetRanksCount, which the client uses to size a board it is about to page.
func TestLeaderboardCountsPlayersNotAttempts(t *testing.T) {
	s := open(t)
	ctx := context.Background()

	a, err := s.AccountFor(ctx, "player", 1)
	if err != nil {
		t.Fatal(err)
	}
	for i := 0; i < 5; i++ {
		if err := s.RecordLeaderboardScore(ctx, LeaderboardSubmission{Principal: a.Principal, Mission: 7, TimeMS: uint32(1000 + i), Friends: 0, At: int64(i)}); err != nil {
			t.Fatal(err)
		}
	}

	n, err := s.LeaderboardCount(ctx, 7)
	if err != nil {
		t.Fatal(err)
	}
	if n != 1 {
		t.Errorf("count = %d, want 1 player after five attempts", n)
	}
}

// Both outside identities are written onto the row, so a score still says who
// set it without depending on accounts still agreeing.
func TestLeaderboardSubmissionCarriesBothIdentities(t *testing.T) {
	s := open(t)
	ctx := context.Background()

	a, err := s.AccountFor(ctx, "comradesean", 1)
	if err != nil {
		t.Fatal(err)
	}
	if err := s.RecordLeaderboardScore(ctx, LeaderboardSubmission{
		Principal: a.Principal, Mission: 7, TimeMS: 7175,
		NPAccount: 334697, UbiAccount: 42, At: 10,
	}); err != nil {
		t.Fatal(err)
	}

	var np uint64
	var ubi int64
	err = s.db.QueryRowContext(ctx,
		`SELECT np_account, ubi_account FROM leaderboard_submissions WHERE principal = ?`,
		a.Principal).Scan(&np, &ubi)
	if err != nil {
		t.Fatal(err)
	}
	if np != 334697 {
		t.Errorf("np_account = %d, want the PSN/RPCN account identifier 334697", np)
	}
	if ubi != 42 {
		t.Errorf("ubi_account = %d, want the linked Ubisoft account 42", ubi)
	}
}

// The point of storing np_account: an online-ID change mints a new principal,
// which orphans the old rows behind an identifier nobody logs in as any more.
// The network account identifier is what still joins the two together.
func TestScoresSurviveAnOnlineIDChangeThroughNPAccount(t *testing.T) {
	s := open(t)
	ctx := context.Background()

	before, err := s.AccountFor(ctx, "old-name", 1)
	if err != nil {
		t.Fatal(err)
	}
	after, err := s.AccountFor(ctx, "new-name", 2)
	if err != nil {
		t.Fatal(err)
	}
	if before.Principal == after.Principal {
		t.Fatal("renaming reused the principal; this test no longer describes the schema")
	}

	// The same human, one score either side of the rename.
	for _, sub := range []LeaderboardSubmission{
		{Principal: before.Principal, Mission: 7, TimeMS: 9000, NPAccount: 334697, At: 10},
		{Principal: after.Principal, Mission: 7, TimeMS: 4000, NPAccount: 334697, At: 20},
	} {
		if err := s.RecordLeaderboardScore(ctx, sub); err != nil {
			t.Fatal(err)
		}
	}

	// Ranked by principal they are two players; by network account, one.
	board, err := s.Leaderboard(ctx, 7)
	if err != nil {
		t.Fatal(err)
	}
	if len(board) != 2 {
		t.Errorf("board has %d rows; the rename is visible on the wire, as expected", len(board))
	}

	var players int
	if err := s.db.QueryRowContext(ctx,
		`SELECT COUNT(DISTINCT np_account) FROM leaderboard_submissions WHERE mission = ?`,
		7).Scan(&players); err != nil {
		t.Fatal(err)
	}
	if players != 1 {
		t.Errorf("np_account says %d players, want 1 -- the rows cannot be reattached", players)
	}
}
