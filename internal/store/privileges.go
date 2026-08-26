package store

import (
	"context"
	"fmt"
)

// Privileges returns the identifiers a principal holds, lowest first.
//
// A player with none gets an empty list rather than an error. That is a real
// state -- a fresh account that has bought nothing -- and it is what the game
// is built to handle, so it must not look like a failure.
func (s *Store) Privileges(ctx context.Context, principal uint32) ([]uint32, error) {
	rows, err := s.db.QueryContext(ctx,
		`SELECT id FROM privileges WHERE principal = ? ORDER BY id`, principal)
	if err != nil {
		return nil, fmt.Errorf("store: reading privileges: %w", err)
	}
	defer rows.Close()

	var out []uint32
	for rows.Next() {
		var id uint32
		if err := rows.Scan(&id); err != nil {
			return nil, fmt.Errorf("store: reading a privilege row: %w", err)
		}
		out = append(out, id)
	}
	return out, rows.Err()
}

// GrantPrivilege records that a principal holds one, and is silent about
// holding it already.
//
// Silent about a repeat on purpose. An entitlement a player already holds is
// not an error to grant again -- the operator asking for it twice means the
// same thing both times -- and a grant that failed the second time would make
// every caller write the same existence check first.
func (s *Store) GrantPrivilege(ctx context.Context, principal, id uint32, now int64) error {
	_, err := s.db.ExecContext(ctx,
		`INSERT INTO privileges (principal, id, granted_at) VALUES (?, ?, ?)
		 ON CONFLICT (principal, id) DO NOTHING`,
		principal, id, now)
	if err != nil {
		return fmt.Errorf("store: granting privilege %d: %w", id, err)
	}
	return nil
}
