package store

import (
	"context"
	"database/sql"
	"errors"
	"fmt"
	"net"
)

// RecordConsolePlayer notes which player is logged in from an address.
//
// address may carry a port; only the host half is kept, because the overlay's
// HTTP requests come from the same machine as the game's traffic but not the
// same port.
func (s *Store) RecordConsolePlayer(ctx context.Context, address string, principal uint32, now int64) error {
	host := hostOf(address)
	if host == "" || principal == 0 {
		return nil
	}
	_, err := s.db.ExecContext(ctx,
		`INSERT INTO console_players (address, principal, seen) VALUES (?, ?, ?)
		 ON CONFLICT (address) DO UPDATE SET principal = excluded.principal, seen = excluded.seen`,
		host, principal, now)
	if err != nil {
		return fmt.Errorf("store: recording the player at %s: %w", host, err)
	}
	return nil
}

// ConsolePlayer returns the player last logged in from an address.
func (s *Store) ConsolePlayer(ctx context.Context, address string) (uint32, bool, error) {
	host := hostOf(address)
	if host == "" {
		return 0, false, nil
	}
	var principal uint32
	err := s.db.QueryRowContext(ctx,
		`SELECT principal FROM console_players WHERE address = ?`, host).Scan(&principal)
	if errors.Is(err, sql.ErrNoRows) {
		return 0, false, nil
	}
	if err != nil {
		return 0, false, fmt.Errorf("store: finding the player at %s: %w", host, err)
	}
	return principal, true, nil
}

// hostOf strips a port if there is one. A bare host is returned unchanged, so
// this accepts both what a network address gives and what a caller may already
// have trimmed.
func hostOf(address string) string {
	if address == "" {
		return ""
	}
	if host, _, err := net.SplitHostPort(address); err == nil {
		return host
	}
	return address
}
