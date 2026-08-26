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
	"log/slog"

	_ "modernc.org/sqlite"
)

// Store is the player database.
type Store struct {
	db *sql.DB

	// uplayPresence is the fourth condition an Uplay session token is admitted
	// on, and presenceLog is where a token that would have been refused under
	// it is reported. Off unless a caller asks for it, so a Store nobody
	// configured behaves exactly as it always has; see
	// RequireUplaySessionPresence.
	uplayPresence UplayPresenceMode
	presenceLog   *slog.Logger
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
	// np_account, the network account identifier, is the only stable,
	// collision-free identity the client offers: an online ID can be changed,
	// and a name cannot promise uniqueness. It arrives later than the
	// principal does, so it is filled in rather than required.
	`CREATE TABLE IF NOT EXISTS accounts (
		principal    INTEGER PRIMARY KEY,
		online_id    TEXT    NOT NULL UNIQUE,
		np_account   INTEGER,
		first_seen   INTEGER NOT NULL,
		last_seen    INTEGER NOT NULL
	)`,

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

	// allocator is a single-row table whose next column is the next principal
	// to hand out. Principals must be handed out rather than derived, or two
	// names that hash alike become one player.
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

	// The catch-all for profile fields nothing here recognises.
	//
	// It used to hold the whole profile -- quote, avatar, timezone, names,
	// birth date -- as name/value rows, and that was never a preference: the
	// migration could not add a column to a table that already existed, so new
	// state had to go into a new table. It can now (see addColumns), and every
	// field the overlay is known to post has a column on ubi_accounts.
	//
	// What is left is the reason to keep the table at all: the client's profile
	// element is literally a list of {Field, Value}, so a page nobody has
	// implemented yet can post a field nobody has thought of, and it is kept
	// here rather than dropped. A value that will not convert into the column
	// it belongs in lands here too, so an unexpected spelling can be found by
	// looking. The rows written before the columns existed are also still here:
	// CarryProfilesToColumns copies rather than moves, so a carry-over that
	// turns out to have been wrong can be redone.
	//
	// The e-mail and the password have never been here: those are the account's
	// own, they carry uniqueness and hashing, and they live on ubi_accounts.
	// ubi_profile is gone. It held the profile as name/value rows, which was
	// never a preference -- it was the only shape a migration that could not
	// ALTER a table could express (see the retired constraint 5 in
	// docs/accounts.md). Every field it carried now has a column on
	// ubi_accounts, and an unrecognised field name is reported to the log
	// rather than filed anywhere.
	//
	// There is no DROP for it here. One ran for a while and was removed: a
	// destructive statement in a list that executes on every open will happily
	// delete a restored backup's rows years from now, long after anyone
	// remembers why it was added. Nothing creates the table any more, so a
	// database that still has it carries a few dead rows -- which is the
	// cheaper mistake by a wide margin.

	// Every AC2RomeLeaderboard.SubmitStats call, kept in full rather than
	// reduced to a best-per-player on arrival.
	//
	// The reduction is deliberately left to the read path. What missionType
	// selects is not established -- the observed values fall into two disjoint
	// bands (see docs/services.md) -- and neither is whether a lower figure is
	// better on every board. The DDL calls the field timeInMilliseconds, which
	// is why the reads rank it ascending, but if some band turns out to carry a
	// score instead, only the ordering was wrong and every submission is still
	// here to re-derive it from. Reducing on write would have thrown that away.
	//
	// friends is the length of the friendIDs list the client sent, not its
	// contents: every captured call sends it empty, so there has never been an
	// identifier in one to store, and a count is enough to notice the day one
	// arrives.
	// There is deliberately no identity on this row beyond the principal.
	//
	// The principal is the join key to both of the player's outside identities
	// -- accounts.np_account for PlayStation Network or RPCN, ubi_links for the
	// Ubisoft account -- so copying either one here would duplicate what a join
	// already answers. That includes across an online-ID change: a rename mints
	// a fresh principal, but the old accounts row survives carrying the same
	// np_account, so both principals still resolve to one person.
	`CREATE TABLE IF NOT EXISTS leaderboard_submissions (
		id        INTEGER PRIMARY KEY,
		principal INTEGER NOT NULL REFERENCES accounts(principal) ON DELETE CASCADE,
		mission   INTEGER NOT NULL,
		time_ms   INTEGER NOT NULL,
		friends   INTEGER NOT NULL,
		submitted INTEGER NOT NULL
	)`,

	`CREATE INDEX IF NOT EXISTS leaderboard_submissions_board
		ON leaderboard_submissions(mission, time_ms)`,

	// What the single-player build reports through PlayerStatistics
	// (0x65) WritePlayerStats. Every field of the DDL's Statistic is kept,
	// not just the integer: the client sends a float on at least one property
	// and a string field exists that nothing has been seen to fill, and which
	// of the three a property actually uses is not established.
	//
	// One row per property, replaced on each write rather than appended. This
	// is the opposite of leaderboard_submissions and for the opposite reason:
	// the client sends its whole set of 72 properties every time, as its own
	// current totals, so each call is a complete picture rather than an event.
	// write_policy is recorded and deliberately not applied -- the multiplayer
	// meaning (2 replaces, 0 adds a delta) has not been shown to hold here, and
	// nothing reads these back, so mirroring what arrived is the honest thing
	// to store.
	`CREATE TABLE IF NOT EXISTS sp_statistics (
		principal    INTEGER NOT NULL REFERENCES accounts(principal) ON DELETE CASCADE,
		board        INTEGER NOT NULL,
		property     INTEGER NOT NULL,
		value_int    INTEGER NOT NULL,
		value_text   TEXT    NOT NULL,
		value_real   REAL    NOT NULL,
		type_value   INTEGER NOT NULL,
		write_policy INTEGER NOT NULL,
		updated      INTEGER NOT NULL,
		PRIMARY KEY (principal, board, property)
	) WITHOUT ROWID`,

	// What Virgin (0x76) SendVirginInformation reports: one multiplayer
	// session per row, opened and then closed.
	//
	// The client sends the row twice. The opening call carries begin with end
	// left zero; the closing call repeats the same principal and session_id
	// with end filled in and the outcome attached, so the row is upserted
	// rather than appended -- the pair describes one session, not two events.
	//
	// begin and end are kept as the packed Quazal datetime words the client
	// sent rather than converted on the way in. Nothing reads these back yet,
	// and storing the number that arrived keeps the decode reversible if the
	// packing turns out to be read wrongly.
	`CREATE TABLE IF NOT EXISTS virgin_sessions (
		principal         INTEGER NOT NULL REFERENCES accounts(principal) ON DELETE CASCADE,
		session_id        INTEGER NOT NULL,
		begin_packed      INTEGER NOT NULL,
		end_packed        INTEGER NOT NULL,
		host              INTEGER NOT NULL,
		has_quit          INTEGER NOT NULL,
		unique_player_max INTEGER NOT NULL,
		game_mode         INTEGER NOT NULL,
		platform          INTEGER NOT NULL,
		score             INTEGER NOT NULL,
		kill_number       INTEGER NOT NULL,
		updated           INTEGER NOT NULL,
		PRIMARY KEY (principal, session_id)
	) WITHOUT ROWID`,

	// The Uplay overlay's identity for one launch.
	//
	// The overlay never says who it is -- it sends a compile-time literal where
	// a player id belongs (see internal/uplay's CurrentUserID) -- so the server
	// hands it one in the base URL it is configured with, and the overlay
	// carries it back on every request. This table is what makes that token
	// mean something.
	//
	// **Only the hash is stored.** A dump of this file must not hand anybody a
	// live credential, because the token is a bearer string: whoever holds it
	// is treated as that player until it expires.
	//
	// One live token per principal. A fresh one is minted on every online
	// config fetch and the previous is dropped, which bounds a leaked token to
	// a single overlay launch; expires is a hard ceiling on top of that.
	`CREATE TABLE IF NOT EXISTS uplay_sessions (
		token_hash TEXT    PRIMARY KEY,
		principal  INTEGER NOT NULL REFERENCES accounts(principal) ON DELETE CASCADE,
		minted     INTEGER NOT NULL,
		expires    INTEGER NOT NULL,
		last_used  INTEGER NOT NULL DEFAULT 0
	) WITHOUT ROWID`,

	`CREATE INDEX IF NOT EXISTS uplay_sessions_principal ON uplay_sessions(principal)`,

	// Which consoles are actually switched on, as far as the game server can
	// tell.
	//
	// This is the one thing the two processes have to tell each other that is
	// not player data. The Uplay overlay's HTTP surface (cmd/uplayserver)
	// admits a session token on the token alone, and a token that leaked into
	// a proxy record or an archived capture keeps working until it expires.
	// A row here says the game server heard from that player's connection at
	// last_seen, which is what lets the token be refused once the console it
	// was minted for has gone away -- see UplaySessionPrincipal's fourth
	// condition, and docs/accounts.md for why that bounds a leak rather than
	// authenticating anybody.
	//
	// One row per principal, replaced on every flush: this is an observation
	// about right now, not a history, and nothing wants the previous answer.
	// It is written by cmd/acbserver on an interval and deleted when the
	// player's last connection goes, so an empty table is the ordinary state
	// of a server nobody is playing on.
	`CREATE TABLE IF NOT EXISTS presence (
		principal INTEGER PRIMARY KEY REFERENCES accounts(principal) ON DELETE CASCADE,
		last_seen INTEGER NOT NULL
	) WITHOUT ROWID`,
}

// addedColumn is one column added to a table the database may already hold.
//
// **CREATE TABLE IF NOT EXISTS cannot do this, and it fails silently.** The
// schema above is re-run on every open, so an edited CREATE looks like it
// takes -- but SQLite sees a table of that name already there and does
// nothing at all with the new body. A fresh database gets the column, every
// database already in the field does not, and the two disagree for as long as
// nobody notices. That is why every field added after a table shipped used to
// go into a table of its own, and why the profile spent a while as key/value
// rows.
//
// So the additions are declared separately and applied by reading what the
// table actually has. No version counter: the database itself is the record of
// what has been applied, which cannot drift from a number kept beside it.
type addedColumn struct {
	// Table and Column name what is being added; Definition is the rest of the
	// ADD COLUMN clause.
	//
	// SQLite requires a *constant* default on ADD COLUMN -- it has to fill the
	// existing rows without evaluating anything -- so NOT NULL here always
	// comes with a literal DEFAULT.
	Table      string
	Column     string
	Definition string
}

// columns is applied after schema, in order, and each entry is skipped if the
// table already has it.
var columns = []addedColumn{
	// The player's profile, as the Uplay overlay's edit pages write it and its
	// header and profile page read it.
	//
	// One column each rather than the name/value rows these used to be. The
	// key/value shape was never a preference: it was the only shape a
	// migration that could not ALTER a table could express, and it cost a
	// second read on every page, a second write path, and an RMC side that
	// described the same player differently because it could not reach the
	// rows at all. Unrecognised field names still go to ubi_profile, which is
	// what that table is now for; see UpdateUbiProfile.
	//
	// The date of birth is deliberately absent from this list. ubi_accounts
	// has carried date_of_birth since it shipped, as the packed Quazal
	// timestamp the client sends, and a second date column would be two
	// answers to one question.
	{"ubi_accounts", "first_name", `TEXT NOT NULL DEFAULT ''`},
	{"ubi_accounts", "last_name", `TEXT NOT NULL DEFAULT ''`},

	// gender is the single letter the overlay's edit page posts -- a live edit
	// sent "M" -- and is not the u32 the RMC ACCOUNT structure carries. No
	// mapping between the two is established, so nothing converts it.
	{"ubi_accounts", "gender", `TEXT NOT NULL DEFAULT ''`},

	// timezone is parsed by the overlay out of both documents it reads a user
	// from, and no consumer of the parsed value has been found. It is stored
	// so the field can be answered with whatever the player set rather than
	// with a constant this server picked.
	{"ubi_accounts", "timezone", `TEXT NOT NULL DEFAULT ''`},

	// avatar is an identifier into Games/Common/iconList.xml, which the
	// overlay resolves against the icon collection it builds; it is not an
	// image address.
	{"ubi_accounts", "avatar", `TEXT NOT NULL DEFAULT ''`},

	// quote is the line shown under the player's name, capped at 25
	// characters by the page that sets it.
	{"ubi_accounts", "quote", `TEXT NOT NULL DEFAULT ''`},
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
	if err := s.addColumns(ctx); err != nil {
		return err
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

	// Created is true when this call to AccountFor is what minted the
	// principal, false when it found one already on record.
	Created bool
}

// AccountFor returns the account for an online ID, creating it on first sight.
//
// The principal is allocated and stored, never derived. A player keeps the same
// identifier for as long as the database survives, and two players never share
// one however their names hash.
//
// seed is written in the same transaction as the account, and only when this
// call is what creates it -- never for one already on record. Folding it into
// the creating transaction, rather than writing it separately afterwards, is
// what keeps "account exists but its seed never landed" from being a state a
// crash between two calls could leave behind.
func (s *Store) AccountFor(ctx context.Context, onlineID string, now int64, seed ...Stat) (Account, error) {
	if onlineID == "" {
		return Account{}, errors.New("store: empty online ID")
	}

	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return Account{}, fmt.Errorf("store: beginning a transaction: %w", err)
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
			return Account{}, fmt.Errorf("store: recording when %q was last seen: %w", onlineID, err)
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

	for _, st := range seed {
		if _, err := tx.ExecContext(ctx,
			`INSERT INTO statistics (principal, stat, part, value, updated) VALUES (?, ?, ?, ?, ?)`,
			principal, st.Stat, st.Part, st.Value, now); err != nil {
			return Account{}, fmt.Errorf("store: seeding statistic %d part %d for %q: %w", st.Stat, st.Part, onlineID, err)
		}
	}

	return Account{Principal: principal, OnlineID: onlineID, Created: true}, tx.Commit()
}

// LinkNPAccount records the network account identifier for a principal.
//
// The identifier arrives on Secure.RegisterEx, on the secure port, while the
// principal was minted at Login on the authentication port -- which happens
// first. So the identity cannot be keyed on it at allocation time, and this is
// meant to reconcile it on first sight of a ticket. That wiring does not exist
// yet: the RegisterEx handler only logs the identifier, so nothing in
// production calls this and the column stays empty.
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
		return Account{}, false, fmt.Errorf("store: reading account %d: %w", principal, err)
	}
	a.NPAccount = uint64(np.Int64)
	return a, true, nil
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
			return nil, fmt.Errorf("store: reading an account row: %w", err)
		}
		out = append(out, p)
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
			return nil, fmt.Errorf("store: reading a statistics row: %w", err)
		}
		if out[st.Stat] == nil {
			out[st.Stat] = map[uint8]uint32{}
		}
		out[st.Stat][st.Part] = st.Value
	}
	return out, rows.Err()
}

// PlayerStats is one player's recorded parts of a single statistic, together
// with who they are. A leaderboard row is built from exactly these three
// things: the principal that heads the container, the name the screen prints,
// and the parts the board's figure is computed from.
type PlayerStats struct {
	Principal uint32
	Name      string
	Parts     map[uint8]uint32
}

// Standings returns everyone who has recorded any part of one statistic, with
// all of that statistic's parts, so a leaderboard can rank them by whichever
// part it displays -- including the derived figures, which divide one part by
// another and therefore need more than the ranked part itself.
//
// A statistic nobody has recorded returns an empty slice, not an error: on a
// fresh server that is the normal state of every board, and the templar-grade
// statistics (3, 13, 23, 33) are never submitted at all today.
//
// The order is by principal -- oldest account first -- which gives callers a
// deterministic input before they sort by value.
func (s *Store) Standings(ctx context.Context, stat uint32) ([]PlayerStats, error) {
	rows, err := s.db.QueryContext(ctx,
		`SELECT s.principal, a.online_id, s.part, s.value
		 FROM statistics s JOIN accounts a ON a.principal = s.principal
		 WHERE s.stat = ? ORDER BY s.principal`, stat)
	if err != nil {
		return nil, fmt.Errorf("store: reading the standings for statistic %d: %w", stat, err)
	}
	defer rows.Close()

	var out []PlayerStats
	for rows.Next() {
		var principal uint32
		var name string
		var st Stat
		if err := rows.Scan(&principal, &name, &st.Part, &st.Value); err != nil {
			return nil, fmt.Errorf("store: reading a standings row: %w", err)
		}
		if len(out) == 0 || out[len(out)-1].Principal != principal {
			out = append(out, PlayerStats{Principal: principal, Name: name, Parts: map[uint8]uint32{}})
		}
		out[len(out)-1].Parts[st.Part] = st.Value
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
		return fmt.Errorf("store: beginning a transaction: %w", err)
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
		return 0, false, fmt.Errorf("store: reading experience: %w", err)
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

// addColumns brings a table created by an older build up to the current shape.
//
// Idempotent by asking rather than by remembering: PRAGMA table_info says what
// the table has right now, and only what is missing is added. So a database
// the schema above just created and one that has been in the field for months
// end up the same shape, and a second open adds nothing to either.
//
// An added column is declared here and *not* also written into its CREATE
// above, so there is exactly one statement of what it is. Repeating it in the
// CREATE would only give the two places somewhere to disagree.
//
// ADD COLUMN is the only ALTER worth relying on here. SQLite rewrites nothing
// for it, existing rows take the constant default, and no data is copied
// through a temporary table -- which is what makes it safe to run at every
// open on the one file this server cannot rebuild.
func (s *Store) addColumns(ctx context.Context) error {
	have := map[string]map[string]bool{}
	for _, c := range columns {
		if have[c.Table] == nil {
			cols, err := s.tableColumns(ctx, c.Table)
			if err != nil {
				return err
			}
			have[c.Table] = cols
		}
		if have[c.Table][c.Column] {
			continue
		}
		if _, err := s.db.ExecContext(ctx,
			`ALTER TABLE `+c.Table+` ADD COLUMN `+c.Column+` `+c.Definition); err != nil {
			return fmt.Errorf("store: adding %s.%s: %w", c.Table, c.Column, err)
		}
		have[c.Table][c.Column] = true
	}
	return nil
}

// tableColumns reports which columns a table has, empty for a table that does
// not exist.
//
// Asked through pragma_table_info rather than the PRAGMA statement, because
// the table-valued form takes the name as an ordinary parameter and PRAGMA
// does not -- so no name is ever interpolated into SQL here.
func (s *Store) tableColumns(ctx context.Context, table string) (map[string]bool, error) {
	rows, err := s.db.QueryContext(ctx, `SELECT name FROM pragma_table_info(?)`, table)
	if err != nil {
		return nil, fmt.Errorf("store: reading the columns of %s: %w", table, err)
	}
	defer rows.Close()

	out := map[string]bool{}
	for rows.Next() {
		var name string
		if err := rows.Scan(&name); err != nil {
			return nil, fmt.Errorf("store: reading a column of %s: %w", table, err)
		}
		out[name] = true
	}
	return out, rows.Err()
}
