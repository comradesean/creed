package store

import (
	"context"
	"database/sql"
	"errors"
	"fmt"
)

// ErrInsufficientTokens is returned when a reward costs more than the player
// holds. It is a normal outcome rather than a failure: the browser asks the
// server to price the purchase precisely because the client does not.
var ErrInsufficientTokens = errors.New("store: not enough Uplay units")

// OwnedReward is one reward a player has bought, on one platform.
type OwnedReward struct {
	Code         string
	PlatformCode string
}

// UplayWallet returns a principal's Uplay unit balance.
//
// A missing row is zero rather than an error: every player starts with no
// units, and writing a row before they have earned any would say nothing.
func (s *Store) UplayWallet(ctx context.Context, principal uint32) (uint32, error) {
	var tokens uint32
	err := s.db.QueryRowContext(ctx, `SELECT tokens FROM uplay_wallet WHERE principal = ?`, principal).Scan(&tokens)
	if errors.Is(err, sql.ErrNoRows) {
		return 0, nil
	}
	if err != nil {
		return 0, fmt.Errorf("store: reading the Uplay wallet: %w", err)
	}
	return tokens, nil
}

// SetUplayWallet records a principal's Uplay unit balance.
func (s *Store) SetUplayWallet(ctx context.Context, principal, tokens uint32, now int64) error {
	_, err := s.db.ExecContext(ctx,
		`INSERT INTO uplay_wallet (principal, tokens, updated) VALUES (?, ?, ?)
		 ON CONFLICT (principal) DO UPDATE SET tokens = excluded.tokens, updated = excluded.updated`,
		principal, tokens, now)
	if err != nil {
		return fmt.Errorf("store: recording the Uplay wallet: %w", err)
	}
	return nil
}

// UplayRewards returns everything a principal owns.
func (s *Store) UplayRewards(ctx context.Context, principal uint32) ([]OwnedReward, error) {
	rows, err := s.db.QueryContext(ctx,
		`SELECT code, platform_code FROM uplay_rewards WHERE principal = ? ORDER BY code, platform_code`, principal)
	if err != nil {
		return nil, fmt.Errorf("store: reading Uplay rewards: %w", err)
	}
	defer rows.Close()

	var out []OwnedReward
	for rows.Next() {
		var r OwnedReward
		if err := rows.Scan(&r.Code, &r.PlatformCode); err != nil {
			return nil, err
		}
		out = append(out, r)
	}
	return out, rows.Err()
}

// PurchaseUplayReward debits price and records ownership, or does neither.
//
// Both halves run in one transaction so that a failed insert cannot spend the
// player's units. Buying something already owned succeeds without charging
// again: the browser can re-send a purchase it did not see acknowledged, and
// billing twice for that would be worse than doing nothing.
func (s *Store) PurchaseUplayReward(ctx context.Context, principal uint32, code, platformCode string, price uint32, now int64) error {
	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return err
	}
	defer tx.Rollback()

	var owned int
	err = tx.QueryRowContext(ctx,
		`SELECT COUNT(*) FROM uplay_rewards WHERE principal = ? AND code = ? AND platform_code = ?`,
		principal, code, platformCode).Scan(&owned)
	if err != nil {
		return fmt.Errorf("store: checking Uplay reward ownership: %w", err)
	}
	if owned > 0 {
		return nil
	}

	var tokens uint32
	err = tx.QueryRowContext(ctx, `SELECT tokens FROM uplay_wallet WHERE principal = ?`, principal).Scan(&tokens)
	if err != nil && !errors.Is(err, sql.ErrNoRows) {
		return fmt.Errorf("store: reading the Uplay wallet: %w", err)
	}
	if tokens < price {
		return ErrInsufficientTokens
	}

	if _, err := tx.ExecContext(ctx,
		`INSERT INTO uplay_wallet (principal, tokens, updated) VALUES (?, ?, ?)
		 ON CONFLICT (principal) DO UPDATE SET tokens = excluded.tokens, updated = excluded.updated`,
		principal, tokens-price, now); err != nil {
		return fmt.Errorf("store: debiting the Uplay wallet: %w", err)
	}

	if _, err := tx.ExecContext(ctx,
		`INSERT INTO uplay_rewards (principal, code, platform_code, purchased_at) VALUES (?, ?, ?, ?)`,
		principal, code, platformCode, now); err != nil {
		return fmt.Errorf("store: recording Uplay reward %s: %w", code, err)
	}
	return tx.Commit()
}

// UplayActions returns the codes of the actions a principal has completed.
func (s *Store) UplayActions(ctx context.Context, principal uint32) ([]string, error) {
	rows, err := s.db.QueryContext(ctx,
		`SELECT code FROM uplay_actions WHERE principal = ? ORDER BY code`, principal)
	if err != nil {
		return nil, fmt.Errorf("store: reading Uplay actions: %w", err)
	}
	defer rows.Close()

	var out []string
	for rows.Next() {
		var code string
		if err := rows.Scan(&code); err != nil {
			return nil, err
		}
		out = append(out, code)
	}
	return out, rows.Err()
}

// CompleteUplayAction marks an action done and credits its award, reporting
// whether it was the first time.
//
// The credit only happens on the first completion. The client re-sends
// completions freely -- it has no record of what the server already knows --
// so paying out every time would make units trivially farmable.
func (s *Store) CompleteUplayAction(ctx context.Context, principal uint32, code string, award uint32, now int64) (bool, error) {
	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return false, err
	}
	defer tx.Rollback()

	res, err := tx.ExecContext(ctx,
		`INSERT INTO uplay_actions (principal, code, completed_at) VALUES (?, ?, ?)
		 ON CONFLICT (principal, code) DO NOTHING`,
		principal, code, now)
	if err != nil {
		return false, fmt.Errorf("store: recording Uplay action %s: %w", code, err)
	}
	n, err := res.RowsAffected()
	if err != nil {
		return false, err
	}
	if n == 0 {
		return false, nil
	}

	if award > 0 {
		var tokens uint32
		err = tx.QueryRowContext(ctx, `SELECT tokens FROM uplay_wallet WHERE principal = ?`, principal).Scan(&tokens)
		if err != nil && !errors.Is(err, sql.ErrNoRows) {
			return false, fmt.Errorf("store: reading the Uplay wallet: %w", err)
		}
		if _, err := tx.ExecContext(ctx,
			`INSERT INTO uplay_wallet (principal, tokens, updated) VALUES (?, ?, ?)
			 ON CONFLICT (principal) DO UPDATE SET tokens = excluded.tokens, updated = excluded.updated`,
			principal, tokens+award, now); err != nil {
			return false, fmt.Errorf("store: crediting the Uplay wallet: %w", err)
		}
	}
	return true, tx.Commit()
}

// Principals lists every account, oldest first.
//
// Only administrative work needs this -- granting a reward to whoever is on
// this machine, so the game can be shown honouring it. Ordinary paths always
// know which principal they are acting for.
func (s *Store) Principals(ctx context.Context) ([]uint32, error) {
	rows, err := s.db.QueryContext(ctx, `SELECT principal FROM accounts ORDER BY first_seen`)
	if err != nil {
		return nil, fmt.Errorf("store: listing accounts: %w", err)
	}
	defer rows.Close()

	var out []uint32
	for rows.Next() {
		var p uint32
		if err := rows.Scan(&p); err != nil {
			return nil, err
		}
		out = append(out, p)
	}
	return out, rows.Err()
}

// UplayHistoryEntry is one thing a player earned or spent units on.
type UplayHistoryEntry struct {
	Code string

	// Purchase distinguishes a reward bought from an action completed. The
	// overlay's units page splits on it, and shows a purchase as a debit.
	Purchase bool

	// At is the unix time it happened, which the page groups entries by.
	At int64
}

// UplayHistory returns everything a principal has earned or bought, newest
// first.
//
// The two tables are unioned rather than joined: an action and a reward can
// share neither a key nor a meaning, and the overlay wants them interleaved in
// one list ordered by time.
func (s *Store) UplayHistory(ctx context.Context, principal uint32) ([]UplayHistoryEntry, error) {
	rows, err := s.db.QueryContext(ctx,
		`SELECT code, 0 AS purchase, completed_at AS at FROM uplay_actions WHERE principal = ?
		 UNION ALL
		 SELECT code, 1 AS purchase, purchased_at AS at FROM uplay_rewards WHERE principal = ?
		 ORDER BY at DESC, code`, principal, principal)
	if err != nil {
		return nil, fmt.Errorf("store: reading the Uplay history: %w", err)
	}
	defer rows.Close()

	var out []UplayHistoryEntry
	for rows.Next() {
		var e UplayHistoryEntry
		if err := rows.Scan(&e.Code, &e.Purchase, &e.At); err != nil {
			return nil, err
		}
		out = append(out, e)
	}
	return out, rows.Err()
}

// CurrentPrincipal returns whoever logged in most recently, and whether there
// was anybody at all.
//
// The overlay's own URLs carry the literal segment "UplayUserId" where the
// player's identifier would go, and never substitute it -- the retail service
// resolved it from the session. There is no session here: the REST surface
// carries no ticket or token, and it arrives on a different connection from the
// login. What it does have is a console with one player on it, who logged in
// over Rendez-Vous moments before the game spawned the overlay. So the most
// recent login is who the overlay is asking about.
//
// This is the one place the server guesses at identity, and it is only sound
// because the two processes share a machine.
func (s *Store) CurrentPrincipal(ctx context.Context) (uint32, bool, error) {
	var principal uint32
	err := s.db.QueryRowContext(ctx,
		`SELECT principal FROM accounts ORDER BY last_seen DESC, first_seen DESC LIMIT 1`).Scan(&principal)
	if errors.Is(err, sql.ErrNoRows) {
		return 0, false, nil
	}
	if err != nil {
		return 0, false, fmt.Errorf("store: finding the current player: %w", err)
	}
	return principal, true, nil
}

// GrantUplayReward records ownership without charging for it.
//
// Buying goes through PurchaseUplayReward; this is the way to put a reward in
// somebody's account to find out what the game does with it, which is a
// question the reward economy cannot answer on its own.
func (s *Store) GrantUplayReward(ctx context.Context, principal uint32, code, platformCode string, now int64) error {
	_, err := s.db.ExecContext(ctx,
		`INSERT INTO uplay_rewards (principal, code, platform_code, purchased_at) VALUES (?, ?, ?, ?)
		 ON CONFLICT (principal, code, platform_code) DO NOTHING`,
		principal, code, platformCode, now)
	if err != nil {
		return fmt.Errorf("store: granting Uplay reward %s: %w", code, err)
	}
	return nil
}
