package store

import (
	"context"
	"fmt"
)

// LeaderboardEntry is one row of a ranked board.
//
// Name is the player's online ID, carried alongside the principal because the
// client draws it directly: a row whose name is empty renders blank rather
// than falling back to anything.
type LeaderboardEntry struct {
	Rank      uint32
	Principal uint32
	Name      string
	Score     uint32
}

// LeaderboardSubmission is one score as it was set, identity included.
//
// Principal is what the boards rank on, because it is what the protocol puts
// on the wire. NPAccount and UbiAccount are carried alongside so the row still
// says who set it after the principal stops being a useful name for them --
// see the schema comment for the two ways that happens.
type LeaderboardSubmission struct {
	Principal uint32
	Mission   uint32
	TimeMS    uint32
	Friends   uint32

	// NPAccount is the PlayStation Network (or RPCN) account identifier, zero
	// if no ticket has been seen for this player.
	NPAccount uint64

	// UbiAccount is ubi_accounts.id for the Ubisoft account the console was
	// signed in to, zero if none is linked.
	UbiAccount int64

	// At is the Unix time the score arrived.
	At int64
}

// RecordLeaderboardScore appends one submission.
//
// Nothing is overwritten and nothing is compared against a previous best. A
// player who runs the same mission twice has two rows, and which of them counts
// is the read path's decision -- see the schema comment for why that separation
// is deliberate rather than lazy.
func (s *Store) RecordLeaderboardScore(ctx context.Context, sub LeaderboardSubmission) error {
	_, err := s.db.ExecContext(ctx,
		`INSERT INTO leaderboard_submissions
		        (principal, mission, time_ms, friends, np_account, ubi_account, submitted)
		 VALUES (?, ?, ?, ?, ?, ?, ?)`,
		sub.Principal, sub.Mission, sub.TimeMS, sub.Friends,
		sub.NPAccount, sub.UbiAccount, sub.At)
	if err != nil {
		return fmt.Errorf("store: recording a leaderboard score: %w", err)
	}
	return nil
}

// Leaderboard returns a whole board, best first, with ranks already assigned.
//
// One row per player, their best submission on that mission. Ties are broken by
// who got there first, so a rank never changes because someone else matched it
// later.
//
// The whole board is returned rather than a page. These boards hold one row per
// player who has run the mission on this server, which is a number in the
// dozens at most; paging them in SQL would be arranging for a scale that cannot
// happen here, and every caller below needs ranks computed across the full
// board anyway before it can take a slice of it.
func (s *Store) Leaderboard(ctx context.Context, mission uint32) ([]LeaderboardEntry, error) {
	rows, err := s.db.QueryContext(ctx,
		`SELECT b.principal, COALESCE(a.online_id, ''), b.score
		   FROM (SELECT principal,
		                MIN(time_ms)   AS score,
		                MIN(submitted) AS first_at
		           FROM leaderboard_submissions
		          WHERE mission = ?
		          GROUP BY principal) AS b
		   LEFT JOIN accounts a ON a.principal = b.principal
		  ORDER BY b.score ASC, b.first_at ASC`, mission)
	if err != nil {
		return nil, fmt.Errorf("store: reading leaderboard %d: %w", mission, err)
	}
	defer rows.Close()

	var out []LeaderboardEntry
	for rows.Next() {
		var e LeaderboardEntry
		if err := rows.Scan(&e.Principal, &e.Name, &e.Score); err != nil {
			return nil, fmt.Errorf("store: reading a leaderboard row: %w", err)
		}
		e.Rank = uint32(len(out)) + 1
		out = append(out, e)
	}
	return out, rows.Err()
}

// LeaderboardCount is how many players have a score on a board.
func (s *Store) LeaderboardCount(ctx context.Context, mission uint32) (int, error) {
	var n int
	err := s.db.QueryRowContext(ctx,
		`SELECT COUNT(DISTINCT principal) FROM leaderboard_submissions WHERE mission = ?`,
		mission).Scan(&n)
	if err != nil {
		return 0, fmt.Errorf("store: counting leaderboard %d: %w", mission, err)
	}
	return n, nil
}
