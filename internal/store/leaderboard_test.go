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
		if err := s.RecordLeaderboardScore(ctx, sub.principal, 7, sub.timeMS, 0, sub.at); err != nil {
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
	if err := s.RecordLeaderboardScore(ctx, first.Principal, 7, 4000, 0, 10); err != nil {
		t.Fatal(err)
	}
	if err := s.RecordLeaderboardScore(ctx, later.Principal, 7, 4000, 0, 99); err != nil {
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
	if err := s.RecordLeaderboardScore(ctx, a.Principal, 7, 1000, 0, 10); err != nil {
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
		if err := s.RecordLeaderboardScore(ctx, a.Principal, 7, uint32(1000+i), 0, int64(i)); err != nil {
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
