// Package store persists what a player accumulates: who they are, and what
// they have done.
//
// Nothing in this server survived a restart before it. Principal identifiers
// were a CRC-32 of the account name, which is stable but collides -- two
// players whose names happen to hash alike become one player. Statistics were
// fixed constants copied from a reference server, and everything the client
// submitted was logged and discarded.
//
// The settings archive is not involved. It carries the XP curve -- the
// thresholds -- and never anybody's XP. Rules and player data are separate
// systems and conflating them would put a player's progress in a file we
// regenerate at every startup.
package store

import (
	"context"
	"database/sql"
	"errors"
	"fmt"

	_ "modernc.org/sqlite"
)

// Store is the player database.
type Store struct {
	db *sql.DB
}

// Open opens or creates the database at path.
//
// A pure-Go SQLite driver is used deliberately: it needs no cgo, so
// cross-compiling the server to Windows stays a single command.
func Open(ctx context.Context, path string) (*Store, error) {
	// Foreign keys are off by default in SQLite and have to be asked for.
	// Without them the statistics of a deleted account would linger.
	//
	// WAL mode matters once the game server and the Uplay server are two
	// separate processes opening the same file: the default rollback journal
	// takes an exclusive lock for a whole write transaction, so a stats submit
	// on one process and a reward purchase on the other can queue behind each
	// other for the full busy_timeout instead of proceeding concurrently. WAL
	// lets one writer and any number of readers run at once, which is the
	// actual shape of this workload.
	db, err := sql.Open("sqlite", path+"?_pragma=foreign_keys(1)&_pragma=busy_timeout(5000)&_pragma=journal_mode(WAL)")
	if err != nil {
		return nil, fmt.Errorf("store: opening %s: %w", path, err)
	}
	if err := db.PingContext(ctx); err != nil {
		db.Close()
		return nil, fmt.Errorf("store: opening %s: %w", path, err)
	}

	s := &Store{db: db}
	if err := s.migrate(ctx); err != nil {
		db.Close()
		return nil, err
	}
	return s, nil
}

// Close releases the database.
func (s *Store) Close() error {
	if s == nil || s.db == nil {
		return nil
	}
	return s.db.Close()
}

// schema is applied in order, and each statement must be safe to re-run.
//
// Migrations are numbered rather than inferred, because a settings archive can
// be rebuilt from source and a player database cannot.
var schema = []string{
	`CREATE TABLE IF NOT EXISTS accounts (
		principal    INTEGER PRIMARY KEY,
		online_id    TEXT    NOT NULL UNIQUE,
		np_account   INTEGER,
		first_seen   INTEGER NOT NULL,
		last_seen    INTEGER NOT NULL
	)`,

	// The network account identifier is the only stable, collision-free
	// identity the client offers: an online ID can be changed, and a name
	// cannot promise uniqueness. It arrives later than the principal does, so
	// it is filled in rather than required.
	`CREATE INDEX IF NOT EXISTS accounts_np_account ON accounts(np_account)`,

	// One row per statistic and part. The client asks for particular parts of
	// particular statistics and the reply has to mirror the request's shape,
	// so storing them individually is what lets any shape be answered.
	//
	// Valid part identifiers are 1 to 5 and 9 to 28; 6, 7 and 8 do not exist.
	`CREATE TABLE IF NOT EXISTS statistics (
		principal INTEGER NOT NULL REFERENCES accounts(principal) ON DELETE CASCADE,
		stat      INTEGER NOT NULL,
		part      INTEGER NOT NULL,
		value     INTEGER NOT NULL,
		updated   INTEGER NOT NULL,
		PRIMARY KEY (principal, stat, part)
	) WITHOUT ROWID`,

	`CREATE TABLE IF NOT EXISTS progression (
		principal INTEGER PRIMARY KEY REFERENCES accounts(principal) ON DELETE CASCADE,
		xp        INTEGER NOT NULL DEFAULT 0,
		updated   INTEGER NOT NULL
	)`,

	// nextPrincipal is a single-row table holding the allocator's position.
	// Principals must be handed out rather than derived, or two names that
	// hash alike become one player.
	`CREATE TABLE IF NOT EXISTS allocator (
		id        INTEGER PRIMARY KEY CHECK (id = 0),
		next      INTEGER NOT NULL
	)`,

	// The sealer's key lives here so that restarting the server stops
	// invalidating every ticket already in a client's hands.
	`CREATE TABLE IF NOT EXISTS server_keys (
		name INTEGER PRIMARY KEY,
		key  BLOB NOT NULL
	)`,

	// The player's balance of Uplay units, the currency rewards are bought
	// with. The browser overlay spends it and the catalog prices against it,
	// so it is player data even though the prices are not.
	`CREATE TABLE IF NOT EXISTS uplay_wallet (
		principal INTEGER PRIMARY KEY REFERENCES accounts(principal) ON DELETE CASCADE,
		tokens    INTEGER NOT NULL DEFAULT 0,
		updated   INTEGER NOT NULL
	)`,

	// What the player owns. Two different clients read this: the browser
	// overlay over HTTP, and the game over RMC 0x78 at every boot. A purchase
	// is not handed back to the game in band -- it re-queries -- so this table
	// is the only thing connecting the two, and both must read it rather than
	// keeping their own idea of ownership.
	//
	// Ownership is per platform because the reward contract is: the client
	// compares each platform code against "PS3" and reads that entry's
	// purchased flag, ignoring the others.
	`CREATE TABLE IF NOT EXISTS uplay_rewards (
		principal     INTEGER NOT NULL REFERENCES accounts(principal) ON DELETE CASCADE,
		code          TEXT    NOT NULL,
		platform_code TEXT    NOT NULL,
		purchased_at  INTEGER NOT NULL,
		PRIMARY KEY (principal, code, platform_code)
	) WITHOUT ROWID`,

	// Actions are what earn units: the browser marks one complete and the
	// player is credited. Recording which have been completed is what stops
	// the same action paying out twice.
	`CREATE TABLE IF NOT EXISTS uplay_actions (
		principal    INTEGER NOT NULL REFERENCES accounts(principal) ON DELETE CASCADE,
		code         TEXT    NOT NULL,
		completed_at INTEGER NOT NULL,
		PRIMARY KEY (principal, code)
	) WITHOUT ROWID`,

	// Privileges are the multiplayer half of the same idea as uplay_rewards:
	// content the server says a player is entitled to, which the game then acts
	// on. They are stored the same way and granted the same way, because the
	// only real difference is which call carries them -- Privileges.GetPrivileges
	// rather than UplayWin.GetRewards -- and what they unlock.
	//
	// Holding them per principal is the point. The reference server keeps a flat
	// catalogue with no account column and hands the whole list to anyone who
	// asks, so every player owns everything by construction and there is nowhere
	// to record that one of them bought the online pass and another did not.
	`CREATE TABLE IF NOT EXISTS privileges (
		principal  INTEGER NOT NULL REFERENCES accounts(principal) ON DELETE CASCADE,
		id         INTEGER NOT NULL,
		granted_at INTEGER NOT NULL,
		PRIMARY KEY (principal, id)
	) WITHOUT ROWID`,

	// The Ubisoft account the player registers on the console, and the only
	// real credential this server holds.
	//
	// It is keyed on an identifier of its own rather than on a principal
	// because the two are not the same thing and do not arrive together: the
	// account is created by the registration screen, and the console identity
	// that will use it is a separate fact recorded next to it.
	//
	// The folded columns carry the uniqueness. A player retypes their username
	// and does not intend case to distinguish it, so "taken" has to be decided
	// case-insensitively -- and deciding it with a constraint rather than a
	// lookup is what stops two registrations racing into the same name. The
	// display columns keep whatever casing they typed.
	`CREATE TABLE IF NOT EXISTS ubi_accounts (
		id                 INTEGER PRIMARY KEY AUTOINCREMENT,
		username           TEXT    NOT NULL,
		username_fold      TEXT    NOT NULL UNIQUE,
		email              TEXT    NOT NULL,
		email_fold         TEXT    NOT NULL UNIQUE,
		password           TEXT    NOT NULL,
		status             INTEGER NOT NULL DEFAULT 2,
		date_of_birth      INTEGER NOT NULL DEFAULT 0,
		country_code       TEXT    NOT NULL DEFAULT '',
		language           TEXT    NOT NULL DEFAULT '',
		opt_in             INTEGER NOT NULL DEFAULT 0,
		third_party_opt_in INTEGER NOT NULL DEFAULT 0,
		created            INTEGER NOT NULL,
		updated            INTEGER NOT NULL
	)`,

	// Which console identity is signed in to which account.
	//
	// One row per principal, which is the "one console, one player" rule
	// written down. The account side is deliberately not unique: the same
	// person signing in from a second console is a real thing to want.
	`CREATE TABLE IF NOT EXISTS ubi_links (
		principal   INTEGER PRIMARY KEY REFERENCES accounts(principal) ON DELETE CASCADE,
		account     INTEGER NOT NULL REFERENCES ubi_accounts(id) ON DELETE CASCADE,
		linked_at   INTEGER NOT NULL,
		last_signin INTEGER NOT NULL DEFAULT 0
	)`,

	`CREATE INDEX IF NOT EXISTS ubi_links_account ON ubi_links(account)`,

	// What the player owns and has done, held against the Ubisoft account
	// rather than the console.
	//
	// That is what a Uplay account was for: units and rewards followed the
	// account, not the machine. It is also the only key that can be right here,
	// because every one of these rows is written by the browser overlay, which
	// identifies itself by the account it is signed in to. The game reads them
	// by principal and is resolved through ubi_links.
	//
	// Entitlements, statistics and progression deliberately stay on the
	// console: a privilege came with the disc and a match record belongs to
	// whoever was sitting at the machine.
	`CREATE TABLE IF NOT EXISTS ubi_owned_rewards (
		account       INTEGER NOT NULL REFERENCES ubi_accounts(id) ON DELETE CASCADE,
		code          TEXT    NOT NULL,
		platform_code TEXT    NOT NULL,
		purchased_at  INTEGER NOT NULL,
		PRIMARY KEY (account, code, platform_code)
	) WITHOUT ROWID`,

	`CREATE TABLE IF NOT EXISTS ubi_done_actions (
		account      INTEGER NOT NULL REFERENCES ubi_accounts(id) ON DELETE CASCADE,
		code         TEXT    NOT NULL,
		completed_at INTEGER NOT NULL,
		PRIMARY KEY (account, code)
	) WITHOUT ROWID`,

	// Every movement of Uplay units, one row each, and the only record of the
	// balance.
	//
	// A stored balance and a list of what caused it are two statements that can
	// disagree, and the one that was here disagreed in a particular way: the
	// units page rebuilt each entry's value from the *current* catalogue, so
	// editing a price rewrote what a player had already been paid. Recording
	// the amount as it was at the time fixes that, and makes the balance a
	// consequence of the history rather than a number kept beside it.
	//
	// delta is signed: earning is positive and spending negative.
	`CREATE TABLE IF NOT EXISTS ubi_ledger (
		id      INTEGER PRIMARY KEY AUTOINCREMENT,
		account INTEGER NOT NULL REFERENCES ubi_accounts(id) ON DELETE CASCADE,
		at      INTEGER NOT NULL,
		delta   INTEGER NOT NULL,
		kind    TEXT    NOT NULL,
		code    TEXT    NOT NULL DEFAULT '',
		note    TEXT    NOT NULL DEFAULT ''
	)`,

	`CREATE INDEX IF NOT EXISTS ubi_ledger_account ON ubi_ledger(account, at DESC)`,

	// The profile fields the overlay's edit pages write: a quote, an avatar, a
	// timezone, names, a birth date.
	//
	// Held as name and value rather than as columns because that is the shape
	// the client sends and reads -- its profile element is literally a list of
	// {Field, Value} -- and because a page we have not implemented yet can post
	// a field we have not thought of without needing a schema change to keep it.
	// The e-mail and the password are not here: those are the account's own,
	// they carry uniqueness and hashing, and they live on ubi_accounts.
	`CREATE TABLE IF NOT EXISTS ubi_profile (
		account INTEGER NOT NULL REFERENCES ubi_accounts(id) ON DELETE CASCADE,
		field   TEXT    NOT NULL,
		value   TEXT    NOT NULL,
		updated INTEGER NOT NULL,
		PRIMARY KEY (account, field)
	) WITHOUT ROWID`,
}

// Named server keys. The number is what the row is keyed on, so a value here
// must never be reused for a different purpose.
const (
	// KeyTicketSealer protects the ticket body carrying the session key from
	// the authentication port to the secure port.
	KeyTicketSealer = 1
)

// firstPrincipal is where allocation starts.
//
// Quazal reserves low values, and the telemetry pseudo-user is a fixed 105, so
// real players begin well above both.
const firstPrincipal = 0x10000

func (s *Store) migrate(ctx context.Context) error {
	for i, stmt := range schema {
		if _, err := s.db.ExecContext(ctx, stmt); err != nil {
			return fmt.Errorf("store: migration %d: %w", i, err)
		}
	}
	_, err := s.db.ExecContext(ctx,
		`INSERT INTO allocator (id, next) VALUES (0, ?) ON CONFLICT (id) DO NOTHING`, firstPrincipal)
	if err != nil {
		return fmt.Errorf("store: seeding the allocator: %w", err)
	}
	return nil
}

// Account is a player's identity.
type Account struct {
	Principal uint32
	OnlineID  string

	// NPAccount is the PlayStation Network account identifier, zero until a
	// ticket has been seen.
	NPAccount uint64
}

// AccountFor returns the account for an online ID, creating it on first sight.
//
// The principal is allocated and stored, never derived. A player keeps the same
// identifier for as long as the database survives, and two players never share
// one however their names hash.
func (s *Store) AccountFor(ctx context.Context, onlineID string, now int64) (Account, error) {
	if onlineID == "" {
		return Account{}, errors.New("store: empty online ID")
	}

	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return Account{}, err
	}
	defer tx.Rollback()

	var a Account
	var np sql.NullInt64
	err = tx.QueryRowContext(ctx,
		`SELECT principal, online_id, np_account FROM accounts WHERE online_id = ?`,
		onlineID).Scan(&a.Principal, &a.OnlineID, &np)

	switch {
	case err == nil:
		a.NPAccount = uint64(np.Int64)
		if _, err := tx.ExecContext(ctx,
			`UPDATE accounts SET last_seen = ? WHERE principal = ?`, now, a.Principal); err != nil {
			return Account{}, err
		}
		return a, tx.Commit()

	case !errors.Is(err, sql.ErrNoRows):
		return Account{}, fmt.Errorf("store: looking up %q: %w", onlineID, err)
	}

	// First sight: take the next principal and advance the allocator.
	var principal uint32
	if err := tx.QueryRowContext(ctx,
		`UPDATE allocator SET next = next + 1 WHERE id = 0 RETURNING next - 1`).Scan(&principal); err != nil {
		return Account{}, fmt.Errorf("store: allocating a principal: %w", err)
	}

	if _, err := tx.ExecContext(ctx,
		`INSERT INTO accounts (principal, online_id, first_seen, last_seen) VALUES (?, ?, ?, ?)`,
		principal, onlineID, now, now); err != nil {
		return Account{}, fmt.Errorf("store: creating %q: %w", onlineID, err)
	}

	return Account{Principal: principal, OnlineID: onlineID}, tx.Commit()
}

// LinkNPAccount records the network account identifier for a principal.
//
// It arrives on Secure.RegisterEx, on the secure port, while the principal was
// minted at Login on the authentication port -- which happens first. So the
// identity cannot be keyed on it at allocation time, and is reconciled here on
// first sight of a ticket instead.
func (s *Store) LinkNPAccount(ctx context.Context, principal uint32, npAccount uint64) error {
	if npAccount == 0 {
		return nil
	}
	_, err := s.db.ExecContext(ctx,
		`UPDATE accounts SET np_account = ? WHERE principal = ?`, int64(npAccount), principal)
	if err != nil {
		return fmt.Errorf("store: linking network account: %w", err)
	}
	return nil
}

// AccountByPrincipal returns an account by identifier.
func (s *Store) AccountByPrincipal(ctx context.Context, principal uint32) (Account, bool, error) {
	var a Account
	var np sql.NullInt64
	err := s.db.QueryRowContext(ctx,
		`SELECT principal, online_id, np_account FROM accounts WHERE principal = ?`,
		principal).Scan(&a.Principal, &a.OnlineID, &np)
	if errors.Is(err, sql.ErrNoRows) {
		return Account{}, false, nil
	}
	if err != nil {
		return Account{}, false, err
	}
	a.NPAccount = uint64(np.Int64)
	return a, true, nil
}

// ServerKey returns a stored key, generating and saving one on first use.
//
// The ticket sealer's key was regenerated per process, so every restart
// invalidated tickets already issued and a client mid-handover was stranded.
func (s *Store) ServerKey(ctx context.Context, name int, size int, generate func(int) ([]byte, error)) ([]byte, error) {
	var key []byte
	err := s.db.QueryRowContext(ctx, `SELECT key FROM server_keys WHERE name = ?`, name).Scan(&key)
	if err == nil {
		return key, nil
	}
	if !errors.Is(err, sql.ErrNoRows) {
		return nil, fmt.Errorf("store: reading key %d: %w", name, err)
	}

	key, err = generate(size)
	if err != nil {
		return nil, err
	}
	if _, err := s.db.ExecContext(ctx,
		`INSERT INTO server_keys (name, key) VALUES (?, ?) ON CONFLICT (name) DO NOTHING`,
		name, key); err != nil {
		return nil, fmt.Errorf("store: saving key %d: %w", name, err)
	}

	// Re-read rather than trust the insert: another process may have won.
	if err := s.db.QueryRowContext(ctx,
		`SELECT key FROM server_keys WHERE name = ?`, name).Scan(&key); err != nil {
		return nil, fmt.Errorf("store: reading back key %d: %w", name, err)
	}
	return key, nil
}

// Stat is one measurement: a part of a statistic.
//
// Valid part identifiers are 1 to 5 and 9 to 28. Six, seven and eight do not
// exist -- the game neither requests nor submits them -- so a row carrying one
// came from somewhere other than this client.
type Stat struct {
	Stat  uint32
	Part  uint8
	Value uint32
}

// Stats returns everything recorded for a principal, keyed by statistic and
// part so a reply can be assembled in whatever shape the request asks for.
func (s *Store) Stats(ctx context.Context, principal uint32) (map[uint32]map[uint8]uint32, error) {
	rows, err := s.db.QueryContext(ctx,
		`SELECT stat, part, value FROM statistics WHERE principal = ?`, principal)
	if err != nil {
		return nil, fmt.Errorf("store: reading statistics: %w", err)
	}
	defer rows.Close()

	out := map[uint32]map[uint8]uint32{}
	for rows.Next() {
		var st Stat
		if err := rows.Scan(&st.Stat, &st.Part, &st.Value); err != nil {
			return nil, err
		}
		if out[st.Stat] == nil {
			out[st.Stat] = map[uint8]uint32{}
		}
		out[st.Stat][st.Part] = st.Value
	}
	return out, rows.Err()
}

// RecordStats stores measurements, replacing any already held for the same
// statistic and part.
func (s *Store) RecordStats(ctx context.Context, principal uint32, stats []Stat, now int64) error {
	if len(stats) == 0 {
		return nil
	}

	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return err
	}
	defer tx.Rollback()

	stmt, err := tx.PrepareContext(ctx,
		`INSERT INTO statistics (principal, stat, part, value, updated) VALUES (?, ?, ?, ?, ?)
		 ON CONFLICT (principal, stat, part) DO UPDATE SET value = excluded.value, updated = excluded.updated`)
	if err != nil {
		return err
	}
	defer stmt.Close()

	for _, st := range stats {
		if _, err := stmt.ExecContext(ctx, principal, st.Stat, st.Part, st.Value, now); err != nil {
			return fmt.Errorf("store: recording statistic %d part %d: %w", st.Stat, st.Part, err)
		}
	}
	return tx.Commit()
}

// XP returns a principal's experience, and whether a row existed.
func (s *Store) XP(ctx context.Context, principal uint32) (uint32, bool, error) {
	var xp uint32
	err := s.db.QueryRowContext(ctx, `SELECT xp FROM progression WHERE principal = ?`, principal).Scan(&xp)
	if errors.Is(err, sql.ErrNoRows) {
		return 0, false, nil
	}
	if err != nil {
		return 0, false, err
	}
	return xp, true, nil
}

// SetXP records a principal's experience.
//
// The level is not stored. It is derived from this against the XP curve in the
// settings archive, and storing both would let them disagree the moment the
// curve is retuned -- which is exactly the sort of thing the archive exists to
// allow.
func (s *Store) SetXP(ctx context.Context, principal uint32, xp uint32, now int64) error {
	_, err := s.db.ExecContext(ctx,
		`INSERT INTO progression (principal, xp, updated) VALUES (?, ?, ?)
		 ON CONFLICT (principal) DO UPDATE SET xp = excluded.xp, updated = excluded.updated`,
		principal, xp, now)
	if err != nil {
		return fmt.Errorf("store: recording experience: %w", err)
	}
	return nil
}
