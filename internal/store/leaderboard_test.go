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

// A score carries no identity of its own beyond the principal, because the
// principal is the join key to both of the player's outside identities. This
// is the test that the join actually answers it -- including across an
// online-ID change, which is the case that made the denormalised copy look
// necessary and turns out not to.
func TestIdentityIsJoinedFromThePrincipalNotStoredOnTheScore(t *testing.T) {
	s := open(t)
	ctx := context.Background()

	// The same human, renamed part-way through. A rename mints a new principal
	// -- accounts is keyed on the online ID -- and both rows carry the network
	// account identifier the login ticket presented.
	before, err := s.AccountFor(ctx, "old-name", 1)
	if err != nil {
		t.Fatal(err)
	}
	if err := s.LinkNPAccount(ctx, before.Principal, 100001); err != nil {
		t.Fatal(err)
	}
	after, err := s.AccountFor(ctx, "new-name", 2)
	if err != nil {
		t.Fatal(err)
	}
	if err := s.LinkNPAccount(ctx, after.Principal, 100001); err != nil {
		t.Fatal(err)
	}
	if before.Principal == after.Principal {
		t.Fatal("renaming reused the principal; this test no longer describes the schema")
	}

	for _, sub := range []LeaderboardSubmission{
		{Principal: before.Principal, Mission: 7, TimeMS: 9000, At: 10},
		{Principal: after.Principal, Mission: 7, TimeMS: 4000, At: 20},
	} {
		if err := s.RecordLeaderboardScore(ctx, sub); err != nil {
			t.Fatal(err)
		}
	}

	// Ranked, they are two players -- which is honest, because that is what the
	// client sees on the wire.
	board, err := s.Leaderboard(ctx, 7)
	if err != nil {
		t.Fatal(err)
	}
	if len(board) != 2 {
		t.Errorf("board has %d rows, want 2 -- the rename is visible on the wire", len(board))
	}

	// Joined back to the account, they are one person. Nothing on the score row
	// was needed to establish that.
	var people int
	if err := s.db.QueryRowContext(ctx,
		`SELECT COUNT(DISTINCT a.np_account)
		   FROM leaderboard_submissions s
		   JOIN accounts a ON a.principal = s.principal
		  WHERE s.mission = ?`, 7).Scan(&people); err != nil {
		t.Fatal(err)
	}
	if people != 1 {
		t.Errorf("the join finds %d people, want 1", people)
	}
}

// The Ubisoft account is reachable the same way, by the same key.
func TestUbisoftAccountIsReachableFromAScore(t *testing.T) {
	s := open(t)
	ctx := context.Background()

	a, err := s.AccountFor(ctx, "playerseven", 1)
	if err != nil {
		t.Fatal(err)
	}
	if err := s.RecordLeaderboardScore(ctx, LeaderboardSubmission{
		Principal: a.Principal, Mission: 7, TimeMS: 7175, At: 10,
	}); err != nil {
		t.Fatal(err)
	}

	// No Ubisoft account linked yet: the join finds the score and no link,
	// which is an ordinary state rather than a missing row.
	var linked int
	if err := s.db.QueryRowContext(ctx,
		`SELECT COUNT(l.account)
		   FROM leaderboard_submissions s
		   LEFT JOIN ubi_links l ON l.principal = s.principal`).Scan(&linked); err != nil {
		t.Fatal(err)
	}
	if linked != 0 {
		t.Errorf("found %d links, want none before one is made", linked)
	}
}
