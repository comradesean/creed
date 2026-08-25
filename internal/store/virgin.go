package store

import (
	"context"
	"fmt"
)

// VirginSession is one multiplayer session as SendVirginInformation reports it.
//
// Begin and End are the packed Quazal datetime words as they arrived, not
// converted: see the schema comment.
type VirginSession struct {
	Principal       uint32
	SessionID       uint64
	Begin           uint64
	End             uint64
	Host            bool
	HasQuit         bool
	UniquePlayerMax int32
	GameMode        int8
	Platform        int8
	Score           int32
	KillNumber      int32
}

// RecordVirginSession stores one report, replacing any earlier one for the same
// session.
//
// The client sends each session twice -- once on open with End zero, once on
// close with the outcome -- so the second call must land on the first row
// rather than beside it.
func (s *Store) RecordVirginSession(ctx context.Context, v VirginSession, now int64) error {
	_, err := s.db.ExecContext(ctx,
		`INSERT INTO virgin_sessions
		        (principal, session_id, begin_packed, end_packed, host, has_quit,
		         unique_player_max, game_mode, platform, score, kill_number, updated)
		 VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
		 ON CONFLICT (principal, session_id) DO UPDATE SET
		        begin_packed      = excluded.begin_packed,
		        end_packed        = excluded.end_packed,
		        host              = excluded.host,
		        has_quit          = excluded.has_quit,
		        unique_player_max = excluded.unique_player_max,
		        game_mode         = excluded.game_mode,
		        platform          = excluded.platform,
		        score             = excluded.score,
		        kill_number       = excluded.kill_number,
		        updated           = excluded.updated`,
		v.Principal, int64(v.SessionID), int64(v.Begin), int64(v.End), v.Host, v.HasQuit,
		v.UniquePlayerMax, v.GameMode, v.Platform, v.Score, v.KillNumber, now)
	if err != nil {
		return fmt.Errorf("store: recording a session report: %w", err)
	}
	return nil
}

// VirginSessions returns what a principal has reported, newest session first.
func (s *Store) VirginSessions(ctx context.Context, principal uint32) ([]VirginSession, error) {
	rows, err := s.db.QueryContext(ctx,
		`SELECT session_id, begin_packed, end_packed, host, has_quit,
		        unique_player_max, game_mode, platform, score, kill_number
		   FROM virgin_sessions WHERE principal = ? ORDER BY session_id DESC`, principal)
	if err != nil {
		return nil, fmt.Errorf("store: reading session reports: %w", err)
	}
	defer rows.Close()

	var out []VirginSession
	for rows.Next() {
		v := VirginSession{Principal: principal}
		var id, begin, end int64
		if err := rows.Scan(&id, &begin, &end, &v.Host, &v.HasQuit,
			&v.UniquePlayerMax, &v.GameMode, &v.Platform, &v.Score, &v.KillNumber); err != nil {
			return nil, fmt.Errorf("store: reading a session report row: %w", err)
		}
		v.SessionID, v.Begin, v.End = uint64(id), uint64(begin), uint64(end)
		out = append(out, v)
	}
	return out, rows.Err()
}
