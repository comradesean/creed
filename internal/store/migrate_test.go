package store

import (
	"context"
	"database/sql"
	"path/filepath"
	"testing"
)

// oldUbiAccounts is ubi_accounts as it shipped, before the profile became
// columns. It is written out by hand rather than derived from the schema
// because the point of the test is a database that predates the current one.
const oldUbiAccounts = `CREATE TABLE ubi_accounts (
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
)`

// A column added after a table shipped has to reach a database that is already
// in the field, and CREATE TABLE IF NOT EXISTS silently cannot do it: SQLite
// sees the name and does nothing with the new body, so a fresh database would
// get the column and every existing one would not.
//
// So this builds the old table by hand, opens the store over it, and checks
// that the row that was already there survives with the new columns filled in
// with their defaults.
func TestOpeningAnOlderDatabaseAddsTheNewColumns(t *testing.T) {
	ctx := context.Background()
	path := filepath.Join(t.TempDir(), "old.sqlite")

	raw, err := sql.Open("sqlite", path)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := raw.ExecContext(ctx, oldUbiAccounts); err != nil {
		t.Fatal(err)
	}
	if _, err := raw.ExecContext(ctx,
		`INSERT INTO ubi_accounts
		   (username, username_fold, email, email_fold, password, created, updated)
		 VALUES ('comradesean', 'comradesean', '111@gmail.com', '111@gmail.com', 'hash', 1, 1)`); err != nil {
		t.Fatal(err)
	}
	if err := raw.Close(); err != nil {
		t.Fatal(err)
	}

	s, err := Open(ctx, path)
	if err != nil {
		t.Fatalf("opening the older database: %v", err)
	}
	defer s.Close()

	have, err := s.tableColumns(ctx, "ubi_accounts")
	if err != nil {
		t.Fatal(err)
	}
	for _, c := range columns {
		if c.Table != "ubi_accounts" {
			continue
		}
		if !have[c.Column] {
			t.Errorf("%s was not added to a table that already existed", c.Column)
		}
	}

	// The account that was there is still there, and reads back through the
	// current columns.
	a, found, err := s.UbiAccountByLogin(ctx, "comradesean")
	if err != nil || !found {
		t.Fatalf("the existing account did not survive: found=%v err=%v", found, err)
	}
	if a.Avatar != "" || a.FirstName != "" || a.Gender != "" {
		t.Errorf("an added column arrived holding something: %+v", a)
	}
}

// Adding columns is idempotent, because it asks the table what it has rather
// than remembering what it did. Nothing is versioned, so nothing can drift out
// of step with the file it describes.
func TestAddingColumnsTwiceChangesNothing(t *testing.T) {
	ctx := context.Background()
	s := open(t)

	before, err := s.tableColumns(ctx, "ubi_accounts")
	if err != nil {
		t.Fatal(err)
	}
	for i := 0; i < 2; i++ {
		if err := s.addColumns(ctx); err != nil {
			t.Fatalf("run %d: %v", i, err)
		}
	}
	after, err := s.tableColumns(ctx, "ubi_accounts")
	if err != nil {
		t.Fatal(err)
	}
	if len(before) != len(after) {
		t.Errorf("the table went from %d columns to %d", len(before), len(after))
	}
}

// A table that does not exist reports no columns rather than failing, so a
// declaration naming one is a mistake that shows up as a missing column and
// not as a server that will not start.
func TestColumnsOfAMissingTable(t *testing.T) {
	cols, err := open(t).tableColumns(context.Background(), "no_such_table")
	if err != nil {
		t.Fatalf("asking about a table that is not there: %v", err)
	}
	if len(cols) != 0 {
		t.Errorf("a table that does not exist reported %v", cols)
	}
}
