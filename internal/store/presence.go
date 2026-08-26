package store

import (
	"context"
	"database/sql"
	"errors"
	"fmt"
)

// Presence is one principal and the Unix second the game server last heard a
// datagram from them.
//
// It is not progress and it is not identity: it is an observation with a short
// shelf life, recorded by cmd/acbserver and read by cmd/uplayserver to decide
// whether an Uplay session token still names a console that is switched on.
type Presence struct {
	Principal uint32
	LastSeen  int64
}

// RecordPresence writes down when each of these principals was last heard
// from.
//
// One transaction for the whole batch, because the caller flushes every
// connection it has at once and the Uplay server holds the same file open --
// WAL admits one writer at a time (see Open), so a batch of ten single-row
// transactions would take the write lock ten times to say one thing.
//
// A principal with no accounts row is skipped rather than failing the batch.
// The telemetry pseudo-user is the case that exists today: it is handed a
// fixed principal by Authentication.Login and never allocated one, so it has
// no row to reference. Skipping it loses nothing, since a session token can
// only ever have been minted for a real account.
func (s *Store) RecordPresence(ctx context.Context, seen []Presence) error {
	if len(seen) == 0 {
		return nil
	}

	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return fmt.Errorf("store: recording presence: %w", err)
	}
	defer tx.Rollback()

	for _, p := range seen {
		if p.Principal == 0 {
			continue
		}
		if _, err := tx.ExecContext(ctx,
			`INSERT INTO presence (principal, last_seen)
			 SELECT ?, ? WHERE EXISTS (SELECT 1 FROM accounts WHERE principal = ?)
			 ON CONFLICT (principal) DO UPDATE SET last_seen = excluded.last_seen`,
			p.Principal, p.LastSeen, p.Principal); err != nil {
			return fmt.Errorf("store: recording presence for %d: %w", p.Principal, err)
		}
	}
	if err := tx.Commit(); err != nil {
		return fmt.Errorf("store: committing presence: %w", err)
	}
	return nil
}

// ClearPresence forgets that a principal was ever connected.
//
// Called when their last connection goes -- a goodbye or a reap, the gateway
// makes no distinction -- so a console that has left stops vouching for its
// own session token straight away instead of ageing out of the grace window.
func (s *Store) ClearPresence(ctx context.Context, principal uint32) error {
	if principal == 0 {
		return nil
	}
	if _, err := s.db.ExecContext(ctx,
		`DELETE FROM presence WHERE principal = ?`, principal); err != nil {
		return fmt.Errorf("store: clearing presence: %w", err)
	}
	return nil
}

// PresentSince reports whether a principal was heard from at or after the
// given Unix second.
//
// No row at all is the same answer as a stale one: absent. That is the honest
// reading of a table that is only ever written by a game server which is
// running -- if nothing recorded this player, nothing saw them.
func (s *Store) PresentSince(ctx context.Context, principal uint32, since int64) (bool, error) {
	if principal == 0 {
		return false, nil
	}
	var lastSeen int64
	err := s.db.QueryRowContext(ctx,
		`SELECT last_seen FROM presence WHERE principal = ?`, principal).Scan(&lastSeen)
	if errors.Is(err, sql.ErrNoRows) {
		return false, nil
	}
	if err != nil {
		return false, fmt.Errorf("store: reading presence: %w", err)
	}
	return lastSeen >= since, nil
}
