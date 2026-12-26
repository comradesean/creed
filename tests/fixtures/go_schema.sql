-- The Go server's tables, copied from internal/store/store.go of commit 83413bfcebf53072bef8cef5bb0f2bf17b8f7634.
-- First `schema`, then what its `columns` add. A `;` ends each statement, and is in none.

CREATE TABLE IF NOT EXISTS accounts (
		principal    INTEGER PRIMARY KEY,
		online_id    TEXT    NOT NULL UNIQUE,
		np_account   INTEGER,
		first_seen   INTEGER NOT NULL,
		last_seen    INTEGER NOT NULL
	);

CREATE INDEX IF NOT EXISTS accounts_np_account ON accounts(np_account);

CREATE TABLE IF NOT EXISTS statistics (
		principal INTEGER NOT NULL REFERENCES accounts(principal) ON DELETE CASCADE,
		stat      INTEGER NOT NULL,
		part      INTEGER NOT NULL,
		value     INTEGER NOT NULL,
		updated   INTEGER NOT NULL,
		PRIMARY KEY (principal, stat, part)
	) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS progression (
		principal INTEGER PRIMARY KEY REFERENCES accounts(principal) ON DELETE CASCADE,
		xp        INTEGER NOT NULL DEFAULT 0,
		updated   INTEGER NOT NULL
	);

CREATE TABLE IF NOT EXISTS allocator (
		id        INTEGER PRIMARY KEY CHECK (id = 0),
		next      INTEGER NOT NULL
	);

CREATE TABLE IF NOT EXISTS server_keys (
		name INTEGER PRIMARY KEY,
		key  BLOB NOT NULL
	);

CREATE TABLE IF NOT EXISTS uplay_wallet (
		principal INTEGER PRIMARY KEY REFERENCES accounts(principal) ON DELETE CASCADE,
		tokens    INTEGER NOT NULL DEFAULT 0,
		updated   INTEGER NOT NULL
	);

CREATE TABLE IF NOT EXISTS uplay_rewards (
		principal     INTEGER NOT NULL REFERENCES accounts(principal) ON DELETE CASCADE,
		code          TEXT    NOT NULL,
		platform_code TEXT    NOT NULL,
		purchased_at  INTEGER NOT NULL,
		PRIMARY KEY (principal, code, platform_code)
	) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS uplay_actions (
		principal    INTEGER NOT NULL REFERENCES accounts(principal) ON DELETE CASCADE,
		code         TEXT    NOT NULL,
		completed_at INTEGER NOT NULL,
		PRIMARY KEY (principal, code)
	) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS privileges (
		principal  INTEGER NOT NULL REFERENCES accounts(principal) ON DELETE CASCADE,
		id         INTEGER NOT NULL,
		granted_at INTEGER NOT NULL,
		PRIMARY KEY (principal, id)
	) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS ubi_accounts (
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
	);

CREATE TABLE IF NOT EXISTS ubi_links (
		principal   INTEGER PRIMARY KEY REFERENCES accounts(principal) ON DELETE CASCADE,
		account     INTEGER NOT NULL REFERENCES ubi_accounts(id) ON DELETE CASCADE,
		linked_at   INTEGER NOT NULL,
		last_signin INTEGER NOT NULL DEFAULT 0
	);

CREATE INDEX IF NOT EXISTS ubi_links_account ON ubi_links(account);

CREATE TABLE IF NOT EXISTS ubi_owned_rewards (
		account       INTEGER NOT NULL REFERENCES ubi_accounts(id) ON DELETE CASCADE,
		code          TEXT    NOT NULL,
		platform_code TEXT    NOT NULL,
		purchased_at  INTEGER NOT NULL,
		PRIMARY KEY (account, code, platform_code)
	) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS ubi_done_actions (
		account      INTEGER NOT NULL REFERENCES ubi_accounts(id) ON DELETE CASCADE,
		code         TEXT    NOT NULL,
		completed_at INTEGER NOT NULL,
		PRIMARY KEY (account, code)
	) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS ubi_ledger (
		id      INTEGER PRIMARY KEY AUTOINCREMENT,
		account INTEGER NOT NULL REFERENCES ubi_accounts(id) ON DELETE CASCADE,
		at      INTEGER NOT NULL,
		delta   INTEGER NOT NULL,
		kind    TEXT    NOT NULL,
		code    TEXT    NOT NULL DEFAULT '',
		note    TEXT    NOT NULL DEFAULT ''
	);

CREATE INDEX IF NOT EXISTS ubi_ledger_account ON ubi_ledger(account, at DESC);

CREATE TABLE IF NOT EXISTS leaderboard_submissions (
		id        INTEGER PRIMARY KEY,
		principal INTEGER NOT NULL REFERENCES accounts(principal) ON DELETE CASCADE,
		mission   INTEGER NOT NULL,
		time_ms   INTEGER NOT NULL,
		friends   INTEGER NOT NULL,
		submitted INTEGER NOT NULL
	);

CREATE INDEX IF NOT EXISTS leaderboard_submissions_board
		ON leaderboard_submissions(mission, time_ms);

CREATE TABLE IF NOT EXISTS sp_statistics (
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
	) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS virgin_sessions (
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
	) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS uplay_sessions (
		token_hash TEXT    PRIMARY KEY,
		principal  INTEGER NOT NULL REFERENCES accounts(principal) ON DELETE CASCADE,
		minted     INTEGER NOT NULL,
		expires    INTEGER NOT NULL,
		last_used  INTEGER NOT NULL DEFAULT 0
	) WITHOUT ROWID;

CREATE INDEX IF NOT EXISTS uplay_sessions_principal ON uplay_sessions(principal);

CREATE TABLE IF NOT EXISTS presence (
		principal INTEGER PRIMARY KEY REFERENCES accounts(principal) ON DELETE CASCADE,
		last_seen INTEGER NOT NULL
	) WITHOUT ROWID;

ALTER TABLE ubi_accounts ADD COLUMN first_name TEXT NOT NULL DEFAULT '';

ALTER TABLE ubi_accounts ADD COLUMN last_name TEXT NOT NULL DEFAULT '';

ALTER TABLE ubi_accounts ADD COLUMN gender TEXT NOT NULL DEFAULT '';

ALTER TABLE ubi_accounts ADD COLUMN timezone TEXT NOT NULL DEFAULT '';

ALTER TABLE ubi_accounts ADD COLUMN avatar TEXT NOT NULL DEFAULT '';

ALTER TABLE ubi_accounts ADD COLUMN quote TEXT NOT NULL DEFAULT '';
