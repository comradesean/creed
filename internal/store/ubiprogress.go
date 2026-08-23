package store

import (
	"context"
	"database/sql"
	"errors"
	"fmt"
)

// What a player owns, has done, and has been paid -- all held against the
// Ubisoft account rather than the console they were sitting at.
//
// The game asks by principal, so every read here is reached through
// AccountOf. A console with no account owns nothing, which is correct: it has
// never been able to reach the store to buy anything.

// ErrInsufficientTokens is returned when a reward costs more than the player
// holds. It is a normal outcome rather than a failure: the browser asks the
// server to price the purchase precisely because the client does not.
var ErrInsufficientTokens = errors.New("store: not enough Uplay units")

// OwnedReward is one reward a player has bought, on one platform.
type OwnedReward struct {
	Code         string
	PlatformCode string
}

// LedgerEntry is one movement of Uplay units.
//
// Delta is signed and is the amount as it was at the time, not as the catalogue
// prices it now. That distinction is the point of the table: the units page
// used to rebuild each line from the current catalogue, so editing a price
// rewrote what a player had already been paid.
type LedgerEntry struct {
	// ID is the row's own identifier, stable for as long as the row exists.
	//
	// The overlay's unit history needs every entry to carry a code it can put
	// in a URL and look back up, and a grant has no catalogue code to use. This
	// is what one is derived from; see uplay.Service.history.
	ID int64

	At    int64
	Delta int32

	// Kind is what moved the units, and is what the overlay's history splits
	// on: an action earned them, a reward spent them, a grant is ours.
	Kind string

	Code string
	Note string
}

// Kinds of ledger entry. They are stored as text so that a row still explains
// itself to somebody reading the database by hand.
const (
	LedgerAction = "action"
	LedgerReward = "reward"
	LedgerGrant  = "grant"
)

// AccountOf resolves a console identity to the Ubisoft account it is signed in
// to. Nothing is owned by a console that has not signed in to one.
func (s *Store) AccountOf(ctx context.Context, principal uint32) (int64, bool, error) {
	var id int64
	err := s.db.QueryRowContext(ctx,
		`SELECT account FROM ubi_links WHERE principal = ?`, principal).Scan(&id)
	if errors.Is(err, sql.ErrNoRows) {
		return 0, false, nil
	}
	if err != nil {
		return 0, false, fmt.Errorf("store: resolving the account for a principal: %w", err)
	}
	return id, true, nil
}

// UbiBalance is the sum of the ledger, which is the only place a balance
// exists. A negative total would mean the ledger disagrees with itself, so it
// is reported as zero rather than as an impossible debt.
func (s *Store) UbiBalance(ctx context.Context, account int64) (uint32, error) {
	var total sql.NullInt64
	err := s.db.QueryRowContext(ctx,
		`SELECT SUM(delta) FROM ubi_ledger WHERE account = ?`, account).Scan(&total)
	if err != nil {
		return 0, fmt.Errorf("store: totalling the Uplay ledger: %w", err)
	}
	if !total.Valid || total.Int64 < 0 {
		return 0, nil
	}
	return uint32(total.Int64), nil
}

// UbiLedgerEntries returns the account's unit history, newest first.
func (s *Store) UbiLedgerEntries(ctx context.Context, account int64) ([]LedgerEntry, error) {
	rows, err := s.db.QueryContext(ctx,
		`SELECT id, at, delta, kind, code, note FROM ubi_ledger
		  WHERE account = ? ORDER BY at DESC, id DESC`, account)
	if err != nil {
		return nil, fmt.Errorf("store: reading the Uplay ledger: %w", err)
	}
	defer rows.Close()

	var out []LedgerEntry
	for rows.Next() {
		var e LedgerEntry
		if err := rows.Scan(&e.ID, &e.At, &e.Delta, &e.Kind, &e.Code, &e.Note); err != nil {
			return nil, fmt.Errorf("store: reading a Uplay ledger row: %w", err)
		}
		out = append(out, e)
	}
	return out, rows.Err()
}

// UbiOwnedRewards returns everything the account has bought.
func (s *Store) UbiOwnedRewards(ctx context.Context, account int64) ([]OwnedReward, error) {
	rows, err := s.db.QueryContext(ctx,
		`SELECT code, platform_code FROM ubi_owned_rewards
		  WHERE account = ? ORDER BY code, platform_code`, account)
	if err != nil {
		return nil, fmt.Errorf("store: reading owned rewards: %w", err)
	}
	defer rows.Close()

	var out []OwnedReward
	for rows.Next() {
		var r OwnedReward
		if err := rows.Scan(&r.Code, &r.PlatformCode); err != nil {
			return nil, fmt.Errorf("store: reading an owned-reward row: %w", err)
		}
		out = append(out, r)
	}
	return out, rows.Err()
}

// UbiDoneActions returns the codes of the actions the account has completed.
func (s *Store) UbiDoneActions(ctx context.Context, account int64) ([]string, error) {
	rows, err := s.db.QueryContext(ctx,
		`SELECT code FROM ubi_done_actions WHERE account = ? ORDER BY code`, account)
	if err != nil {
		return nil, fmt.Errorf("store: reading completed actions: %w", err)
	}
	defer rows.Close()

	var out []string
	for rows.Next() {
		var code string
		if err := rows.Scan(&code); err != nil {
			return nil, fmt.Errorf("store: reading a completed-action row: %w", err)
		}
		out = append(out, code)
	}
	return out, rows.Err()
}

// UbiCompleteAction marks an action done and pays for it, reporting whether it
// was the first time.
//
// The payment only happens once. The client re-sends completions freely -- it
// keeps no record of what the server already knows -- so paying every time
// would make units trivially farmable.
func (s *Store) UbiCompleteAction(ctx context.Context, account int64, code string, award uint32, now int64) (bool, error) {
	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return false, fmt.Errorf("store: beginning a transaction: %w", err)
	}
	defer tx.Rollback()

	res, err := tx.ExecContext(ctx,
		`INSERT INTO ubi_done_actions (account, code, completed_at) VALUES (?, ?, ?)
		 ON CONFLICT (account, code) DO NOTHING`, account, code, now)
	if err != nil {
		return false, fmt.Errorf("store: recording action %s: %w", code, err)
	}
	n, err := res.RowsAffected()
	if err != nil {
		return false, err
	}
	if n == 0 {
		return false, nil
	}

	if award > 0 {
		if _, err := tx.ExecContext(ctx,
			`INSERT INTO ubi_ledger (account, at, delta, kind, code) VALUES (?, ?, ?, ?, ?)`,
			account, now, int64(award), LedgerAction, code); err != nil {
			return false, fmt.Errorf("store: paying for action %s: %w", code, err)
		}
	}
	return true, tx.Commit()
}

// UbiPurchaseReward charges for a reward and records it, or does neither.
//
// Both halves are one transaction so a failed insert cannot spend the player's
// units. Buying something already owned succeeds without charging again: the
// overlay re-sends a purchase it did not see acknowledged, and billing twice
// for that would be worse than doing nothing.
func (s *Store) UbiPurchaseReward(ctx context.Context, account int64, code, platformCode string, price uint32, now int64) error {
	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return fmt.Errorf("store: beginning a transaction: %w", err)
	}
	defer tx.Rollback()

	var owned int
	if err := tx.QueryRowContext(ctx,
		`SELECT COUNT(*) FROM ubi_owned_rewards WHERE account = ? AND code = ? AND platform_code = ?`,
		account, code, platformCode).Scan(&owned); err != nil {
		return fmt.Errorf("store: checking reward ownership: %w", err)
	}
	if owned > 0 {
		return nil
	}

	// The same SUM(delta) as UbiBalance, inside this transaction. Unlike
	// UbiBalance it does not clamp a negative total to zero: a ledger that
	// disagrees with itself should refuse the purchase, not price it against
	// a balance it does not have.
	var total sql.NullInt64
	if err := tx.QueryRowContext(ctx,
		`SELECT SUM(delta) FROM ubi_ledger WHERE account = ?`, account).Scan(&total); err != nil {
		return fmt.Errorf("store: pricing reward %s: %w", code, err)
	}
	if !total.Valid || total.Int64 < int64(price) {
		return ErrInsufficientTokens
	}

	if _, err := tx.ExecContext(ctx,
		`INSERT INTO ubi_owned_rewards (account, code, platform_code, purchased_at) VALUES (?, ?, ?, ?)`,
		account, code, platformCode, now); err != nil {
		return fmt.Errorf("store: recording reward %s: %w", code, err)
	}
	if price > 0 {
		if _, err := tx.ExecContext(ctx,
			`INSERT INTO ubi_ledger (account, at, delta, kind, code) VALUES (?, ?, ?, ?, ?)`,
			account, now, -int64(price), LedgerReward, code); err != nil {
			return fmt.Errorf("store: charging for reward %s: %w", code, err)
		}
	}
	return tx.Commit()
}

// UbiGrantReward records ownership without charging for it.
//
// Buying goes through UbiPurchaseReward; this is how a reward is put into an
// account to see what the game does with it, which the reward economy cannot
// answer on its own.
func (s *Store) UbiGrantReward(ctx context.Context, account int64, code, platformCode string, now int64) error {
	_, err := s.db.ExecContext(ctx,
		`INSERT INTO ubi_owned_rewards (account, code, platform_code, purchased_at) VALUES (?, ?, ?, ?)
		 ON CONFLICT (account, code, platform_code) DO NOTHING`,
		account, code, platformCode, now)
	if err != nil {
		return fmt.Errorf("store: granting reward %s: %w", code, err)
	}
	return nil
}

// UbiCredit adds a movement of units that nothing in the game caused.
//
// It is how an administrator tops an account up, and it goes through the ledger
// like everything else so that the balance still explains itself.
func (s *Store) UbiCredit(ctx context.Context, account int64, delta int32, note string, now int64) error {
	_, err := s.db.ExecContext(ctx,
		`INSERT INTO ubi_ledger (account, at, delta, kind, note) VALUES (?, ?, ?, ?, ?)`,
		account, now, delta, LedgerGrant, note)
	if err != nil {
		return fmt.Errorf("store: crediting the Uplay ledger: %w", err)
	}
	return nil
}

// UbiSetBalance moves the balance to an exact figure by writing the difference.
//
// The ledger is append-only, so setting a balance is a correction recorded as
// one, not an edit of what came before.
func (s *Store) UbiSetBalance(ctx context.Context, account int64, want uint32, now int64) error {
	have, err := s.UbiBalance(ctx, account)
	if err != nil {
		return err
	}
	if have == want {
		return nil
	}
	return s.UbiCredit(ctx, account, int32(want)-int32(have), "set by an administrator", now)
}

// MigrateProgressToAccount moves what a console owned onto the account it has
// signed in to.
//
// It exists for databases that predate accounts, where everything was keyed on
// the console because there was nothing else to key it on. It runs at startup,
// does nothing once there is nothing left to move, and is safe to run again.
//
// Only the Uplay three move. Entitlements, statistics and progression stay
// where they are, because a privilege came with the disc and a match record
// belongs to whoever was sitting at the machine.
//
// The old rows are left in place rather than deleted. They are the evidence
// that the migration was needed, they cost nothing, and a mistake here would
// otherwise be unrecoverable.
func (s *Store) MigrateProgressToAccount(ctx context.Context, principal uint32, account int64, now int64) (moved int, err error) {
	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return 0, fmt.Errorf("store: beginning a transaction: %w", err)
	}
	defer tx.Rollback()

	rewards, err := tx.QueryContext(ctx,
		`SELECT code, platform_code, purchased_at FROM uplay_rewards WHERE principal = ?`, principal)
	if err != nil {
		return 0, fmt.Errorf("store: reading the old rewards: %w", err)
	}
	type owned struct {
		code, platform string
		at             int64
	}
	var carry []owned
	for rewards.Next() {
		var o owned
		if err := rewards.Scan(&o.code, &o.platform, &o.at); err != nil {
			rewards.Close()
			return 0, fmt.Errorf("store: reading an old reward: %w", err)
		}
		carry = append(carry, o)
	}
	rewards.Close()
	if err := rewards.Err(); err != nil {
		return 0, err
	}

	for _, o := range carry {
		res, err := tx.ExecContext(ctx,
			`INSERT INTO ubi_owned_rewards (account, code, platform_code, purchased_at) VALUES (?, ?, ?, ?)
			 ON CONFLICT (account, code, platform_code) DO NOTHING`,
			account, o.code, o.platform, o.at)
		if err != nil {
			return 0, fmt.Errorf("store: carrying reward %s over: %w", o.code, err)
		}
		if n, _ := res.RowsAffected(); n > 0 {
			moved++
		}
	}

	actions, err := tx.QueryContext(ctx,
		`SELECT code, completed_at FROM uplay_actions WHERE principal = ?`, principal)
	if err != nil {
		return 0, fmt.Errorf("store: reading the old actions: %w", err)
	}
	type completed struct {
		code string
		at   int64
	}
	var done []completed
	for actions.Next() {
		var c completed
		if err := actions.Scan(&c.code, &c.at); err != nil {
			actions.Close()
			return 0, fmt.Errorf("store: reading an old action: %w", err)
		}
		done = append(done, c)
	}
	actions.Close()
	if err := actions.Err(); err != nil {
		return 0, err
	}

	for _, c := range done {
		res, err := tx.ExecContext(ctx,
			`INSERT INTO ubi_done_actions (account, code, completed_at) VALUES (?, ?, ?)
			 ON CONFLICT (account, code) DO NOTHING`, account, c.code, c.at)
		if err != nil {
			return 0, fmt.Errorf("store: carrying action %s over: %w", c.code, err)
		}
		if n, _ := res.RowsAffected(); n > 0 {
			moved++
		}
	}

	// The old wallet was a bare number with no account of itself, so it becomes
	// one ledger entry saying where it came from. Only if the ledger is empty:
	// running twice must not pay twice.
	var entries int
	if err := tx.QueryRowContext(ctx,
		`SELECT COUNT(*) FROM ubi_ledger WHERE account = ?`, account).Scan(&entries); err != nil {
		return 0, fmt.Errorf("store: checking the ledger: %w", err)
	}
	if entries == 0 {
		var tokens uint32
		err := tx.QueryRowContext(ctx,
			`SELECT tokens FROM uplay_wallet WHERE principal = ?`, principal).Scan(&tokens)
		if err != nil && !errors.Is(err, sql.ErrNoRows) {
			return 0, fmt.Errorf("store: reading the old wallet: %w", err)
		}
		if tokens > 0 {
			if _, err := tx.ExecContext(ctx,
				`INSERT INTO ubi_ledger (account, at, delta, kind, note) VALUES (?, ?, ?, ?, ?)`,
				account, now, int64(tokens), LedgerGrant,
				"carried over from the console this account signed in from"); err != nil {
				return 0, fmt.Errorf("store: carrying the balance over: %w", err)
			}
			moved++
		}
	}

	return moved, tx.Commit()
}
