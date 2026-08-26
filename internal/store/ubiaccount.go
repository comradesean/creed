package store

import (
	"context"
	"database/sql"
	"errors"
	"fmt"
	"strings"
)

// Registration refuses for reasons the player can act on, so they are named
// rather than folded into one failure. The console has its own strings for
// both, and telling it which one happened is the difference between "that name
// is taken" and "something went wrong".
var (
	ErrUbiUsernameTaken = errors.New("store: that Ubisoft username is taken")
	ErrUbiEmailTaken    = errors.New("store: that Ubisoft e-mail is taken")
)

// UbiAccount is a Ubisoft account as the console registered it.
//
// Password is the encoded hash, never the password. Nothing in this package
// hashes or verifies anything -- callers pass a hash in and get a hash out, so
// the credential handling stays in one place, in internal/auth.
type UbiAccount struct {
	ID       int64
	Username string
	Email    string
	Password string

	Status uint32

	// DateOfBirth is the packed Quazal timestamp the client sent, kept in the
	// form it arrived in so that what we hand back is what we were given.
	DateOfBirth uint64

	CountryCode string
	Language    string

	OptIn           bool
	ThirdPartyOptIn bool

	Created int64
	Updated int64
}

func fold(s string) string { return strings.ToLower(strings.TrimSpace(s)) }

// CreateUbiAccount registers an account, or says which half of it was taken.
//
// The uniqueness is enforced by the constraint rather than by the lookup above
// it: the lookup decides which error to report, and the constraint decides
// whether the row exists. Doing it the other way round leaves a gap between
// checking and inserting.
// The profile fields the overlay reads out of a user document, and what a new
// account is created holding.
//
// **The rule is that nothing is invented at serving time.** Every field the
// overlay asks for exists as a row from the moment the account does, so what
// the page shows is what the database holds and an edit replaces a value
// rather than lifting a curtain on one. The registration screen asks for none
// of these -- it collects a username, an e-mail, a password, a country, a
// language and two checkboxes, and nothing else -- so without seeding they
// would each be a decision made somewhere else, which is how the same field
// came to be served as "UTC" from one document and "0" from another.
//
// A seeded value is empty unless the field structurally needs one:
//
//   - DefaultDateOfBirth, because the overlay is believed to refuse players it
//     reads as under age, and an empty date is what that gate would see.
//   - DefaultAvatarIcon, because the value is an identifier the overlay
//     resolves through iconCollection and an unresolvable one shows nothing.
//   - DefaultGender, which is the one seed that asserts something about the
//     player rather than standing in for a missing setting. It is here because
//     a live edit through the overlay posted exactly this letter, which is what
//     establishes the format -- a bare "M", not a number and not a word. The
//     value is the operator's choice and an edit replaces it.
//
// Everything else starts empty, which is the honest answer to a question the
// player has not been asked.
const (
	// DefaultDateOfBirth is in the form the edit page posts, dd-mm-yyyy.
	DefaultDateOfBirth = "01-01-1980"

	// DefaultAvatarIcon is an identifier into Games/Common/iconList.xml, not
	// an address. Nine is the Brotherhood Ezio; the retail default in this
	// slot was one, which is Major Joe Sheridan from R.U.S.E. -- a real icon,
	// correctly resolved, from the wrong game.
	DefaultAvatarIcon = "9"

	// DefaultGender is the letter the overlay's own edit page posts. The
	// numeric gender fields elsewhere -- the REST user document and the RMC
	// ACCOUNT structure, both u32 -- are not fed from this and still send
	// zero, because no mapping between the letter and the number is
	// established.
	DefaultGender = "M"
)

// profileSeeds is every field seeded at creation, lower-cased because
// UpdateUbiProfile keys on the folded name and a seeded row spelled
// differently from an edited one would leave two rows disagreeing.
//
// timezone is here with an empty value on purpose: the overlay parses it out
// of both documents it reads a user from, and no consumer of the parsed value
// has ever been found, so there is nothing to say what a right value would be.
// An empty row is the field existing and being answerable, without this server
// asserting a timezone the player never gave it.
var profileSeeds = []struct{ Field, Value string }{
	{"dateofbirth", DefaultDateOfBirth},
	{"avatar", DefaultAvatarIcon},
	{"timezone", ""},
	{"firstname", ""},
	{"lastname", ""},
	{"gender", DefaultGender},
	{"quote", ""},
}

// seedProfile writes the starting profile for one account.
//
// ON CONFLICT DO NOTHING because this also runs over accounts that already
// exist (see SeedExistingProfiles): a seed must never overwrite an answer the
// player has given.
func seedProfile(ctx context.Context, tx *sql.Tx, account int64, now int64) error {
	for _, seed := range profileSeeds {
		if _, err := tx.ExecContext(ctx,
			`INSERT INTO ubi_profile (account, field, value, updated) VALUES (?, ?, ?, ?)
			 ON CONFLICT (account, field) DO NOTHING`,
			account, seed.Field, seed.Value, now); err != nil {
			return fmt.Errorf("store: seeding %s: %w", seed.Field, err)
		}
	}
	return nil
}

// SeedExistingProfiles gives accounts made before seeding existed the same
// starting rows a new one gets.
//
// Without it, serving the profile purely from the database would blank the
// avatar of every account created earlier -- the field would be missing rather
// than empty, which the player would read as this server losing their choice.
// Idempotent: the insert leaves any row that is already there alone.
func (s *Store) SeedExistingProfiles(ctx context.Context, now int64) error {
	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return fmt.Errorf("store: beginning a transaction: %w", err)
	}
	defer tx.Rollback()

	rows, err := tx.QueryContext(ctx, `SELECT id FROM ubi_accounts`)
	if err != nil {
		return fmt.Errorf("store: listing accounts to seed: %w", err)
	}
	var ids []int64
	for rows.Next() {
		var id int64
		if err := rows.Scan(&id); err != nil {
			rows.Close()
			return fmt.Errorf("store: reading an account to seed: %w", err)
		}
		ids = append(ids, id)
	}
	rows.Close()
	if err := rows.Err(); err != nil {
		return fmt.Errorf("store: listing accounts to seed: %w", err)
	}

	for _, id := range ids {
		if err := seedProfile(ctx, tx, id, now); err != nil {
			return err
		}
	}
	return tx.Commit()
}

func (s *Store) CreateUbiAccount(ctx context.Context, a UbiAccount, now int64) (UbiAccount, error) {
	if a.Username == "" || a.Email == "" {
		return UbiAccount{}, errors.New("store: a Ubisoft account needs a username and an e-mail")
	}

	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return UbiAccount{}, fmt.Errorf("store: beginning a transaction: %w", err)
	}
	defer tx.Rollback()

	var takenUser, takenMail int
	if err := tx.QueryRowContext(ctx,
		`SELECT COUNT(*) FROM ubi_accounts WHERE username_fold = ?`, fold(a.Username)).Scan(&takenUser); err != nil {
		return UbiAccount{}, fmt.Errorf("store: checking the Ubisoft username: %w", err)
	}
	if takenUser > 0 {
		return UbiAccount{}, ErrUbiUsernameTaken
	}
	if err := tx.QueryRowContext(ctx,
		`SELECT COUNT(*) FROM ubi_accounts WHERE email_fold = ?`, fold(a.Email)).Scan(&takenMail); err != nil {
		return UbiAccount{}, fmt.Errorf("store: checking the Ubisoft e-mail: %w", err)
	}
	if takenMail > 0 {
		return UbiAccount{}, ErrUbiEmailTaken
	}

	a.Created, a.Updated = now, now
	res, err := tx.ExecContext(ctx,
		`INSERT INTO ubi_accounts
		   (username, username_fold, email, email_fold, password, status,
		    date_of_birth, country_code, language, opt_in, third_party_opt_in, created, updated)
		 VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
		a.Username, fold(a.Username), a.Email, fold(a.Email), a.Password, a.Status,
		a.DateOfBirth, a.CountryCode, a.Language, a.OptIn, a.ThirdPartyOptIn, a.Created, a.Updated)
	if err != nil {
		// The constraint is the authority, so a race that beat the checks above
		// still reports the reason rather than a bare failure.
		if strings.Contains(err.Error(), "username_fold") {
			return UbiAccount{}, ErrUbiUsernameTaken
		}
		if strings.Contains(err.Error(), "email_fold") {
			return UbiAccount{}, ErrUbiEmailTaken
		}
		return UbiAccount{}, fmt.Errorf("store: creating the Ubisoft account: %w", err)
	}
	if a.ID, err = res.LastInsertId(); err != nil {
		return UbiAccount{}, fmt.Errorf("store: reading the new account's identifier: %w", err)
	}

	// The account exists holding every field the overlay will ask it for, so
	// nothing downstream has to invent one. See profileSeeds.
	if err := seedProfile(ctx, tx, a.ID, now); err != nil {
		return UbiAccount{}, err
	}
	return a, tx.Commit()
}

const ubiColumns = `id, username, email, password, status, date_of_birth,
	country_code, language, opt_in, third_party_opt_in, created, updated`

func scanUbi(row interface{ Scan(...any) error }) (UbiAccount, error) {
	var a UbiAccount
	err := row.Scan(&a.ID, &a.Username, &a.Email, &a.Password, &a.Status, &a.DateOfBirth,
		&a.CountryCode, &a.Language, &a.OptIn, &a.ThirdPartyOptIn, &a.Created, &a.Updated)
	return a, err
}

// UbiAccountByLogin finds an account by username or by e-mail.
//
// Both, because the sign-in screen's field is labelled as a username and named
// as an e-mail in the page that draws it, so what arrives is whichever the
// player believed. Matching on either is what makes both beliefs correct.
func (s *Store) UbiAccountByLogin(ctx context.Context, login string) (UbiAccount, bool, error) {
	a, err := scanUbi(s.db.QueryRowContext(ctx,
		`SELECT `+ubiColumns+` FROM ubi_accounts WHERE username_fold = ? OR email_fold = ?`,
		fold(login), fold(login)))
	if errors.Is(err, sql.ErrNoRows) {
		return UbiAccount{}, false, nil
	}
	if err != nil {
		return UbiAccount{}, false, fmt.Errorf("store: reading a Ubisoft account: %w", err)
	}
	return a, true, nil
}

// UbiAccountForPrincipal returns the account this console identity is signed in
// to, if it is signed in to one.
func (s *Store) UbiAccountForPrincipal(ctx context.Context, principal uint32) (UbiAccount, bool, error) {
	a, err := scanUbi(s.db.QueryRowContext(ctx,
		`SELECT `+ubiColumns+` FROM ubi_accounts
		   JOIN ubi_links ON ubi_links.account = ubi_accounts.id
		  WHERE ubi_links.principal = ?`, principal))
	if errors.Is(err, sql.ErrNoRows) {
		return UbiAccount{}, false, nil
	}
	if err != nil {
		return UbiAccount{}, false, fmt.Errorf("store: reading the linked Ubisoft account: %w", err)
	}
	return a, true, nil
}

// UbiNamesTaken reports whether a username and an e-mail are already spoken
// for. It is what the registration screen's checks are answered from, and it
// asks both in one round trip because the screen asks about both in one breath.
func (s *Store) UbiNamesTaken(ctx context.Context, username, email string) (user, mail bool, err error) {
	if username != "" {
		var n int
		if err = s.db.QueryRowContext(ctx,
			`SELECT COUNT(*) FROM ubi_accounts WHERE username_fold = ?`, fold(username)).Scan(&n); err != nil {
			return false, false, fmt.Errorf("store: checking a Ubisoft username: %w", err)
		}
		user = n > 0
	}
	if email != "" {
		var n int
		if err = s.db.QueryRowContext(ctx,
			`SELECT COUNT(*) FROM ubi_accounts WHERE email_fold = ?`, fold(email)).Scan(&n); err != nil {
			return false, false, fmt.Errorf("store: checking a Ubisoft e-mail: %w", err)
		}
		mail = n > 0
	}
	return user, mail, nil
}

// SetUbiPassword replaces the stored hash, which is how a password change over
// the profile pages lands.
func (s *Store) SetUbiPassword(ctx context.Context, id int64, hash string, now int64) error {
	_, err := s.db.ExecContext(ctx,
		`UPDATE ubi_accounts SET password = ?, updated = ? WHERE id = ?`, hash, now, id)
	if err != nil {
		return fmt.Errorf("store: setting a Ubisoft password: %w", err)
	}
	return nil
}

// LinkUbiAccount records that this console identity is signed in to this
// account, replacing whatever it was signed in to before.
//
// Replacing rather than accumulating is the one-console-one-player rule: a
// principal is signed in to exactly one account at a time, and signing in to a
// second is a change of mind rather than a second session.
func (s *Store) LinkUbiAccount(ctx context.Context, principal uint32, account int64, now int64) error {
	_, err := s.db.ExecContext(ctx,
		`INSERT INTO ubi_links (principal, account, linked_at, last_signin) VALUES (?, ?, ?, ?)
		 ON CONFLICT (principal) DO UPDATE SET
		   account = excluded.account, linked_at = excluded.linked_at, last_signin = excluded.last_signin`,
		principal, account, now, now)
	if err != nil {
		return fmt.Errorf("store: linking a Ubisoft account: %w", err)
	}
	return nil
}

// SignedInPrincipal returns whoever signed in most recently.
//
// This is the better answer to the question CurrentPrincipal guesses at. That
// one reports whoever the game last logged in, which is only ever a proxy for
// who is playing; this one reports who last proved a password, which is the
// thing the browser overlay is actually asking about when it says "the current
// user". It still assumes one console, but it assumes it about an account
// rather than about a login.
func (s *Store) SignedInPrincipal(ctx context.Context) (uint32, bool, error) {
	var principal uint32
	err := s.db.QueryRowContext(ctx,
		`SELECT principal FROM ubi_links ORDER BY last_signin DESC, linked_at DESC LIMIT 1`).Scan(&principal)
	if errors.Is(err, sql.ErrNoRows) {
		return 0, false, nil
	}
	if err != nil {
		return 0, false, fmt.Errorf("store: finding the signed-in player: %w", err)
	}
	return principal, true, nil
}

// optInColumn maps the field names the overlay posts onto the account columns
// registration fills. The keys are lower-cased, as UpdateUbiProfile's map is.
//
// The column names are literals rather than anything derived from the request:
// they are interpolated into the statement, so they must never come from a
// caller.
var optInColumn = map[string]string{
	"optinubisoft":    "opt_in",
	"optinthirdparty": "third_party_opt_in",
}

// parseBool reads the spellings a checkbox arrives as.
//
// The overlay sends the literal "true" or "false", lower case. Read from the
// notifications page's submit handler, which builds
// optIn = checkbox.selected ? "true" : "false" and wraps it as
// <KeyValuePair><Key>OptInUbisoft</Key><Value>…</Value></KeyValuePair>. It
// reads the same way: the bootstrap parser compares getValue() == "true", and
// Go's XML encoder writes a bool as exactly that, so both directions agree.
//
// The other spellings are tolerance, not guesswork. They cost a line and mean a
// page nobody has watched submit yet cannot fail silently on a capital letter.
func parseBool(v string) (bool, bool) {
	switch strings.ToLower(strings.TrimSpace(v)) {
	case "1", "t", "true", "yes", "y", "on":
		return true, true
	case "0", "f", "false", "no", "n", "off":
		return false, true
	}
	return false, false
}

// UpdateUbiProfile writes the profile fields the overlay's edit pages send.
//
// The map is keyed on the lower-cased field name because the two pages spell
// the same thing differently -- one posts KeyValuePair with Key "FirstName",
// the other UserProfileData with Field "Quote" -- and a caller should not have
// to know which page a value came from.
//
// The e-mail is the account's own and carries the uniqueness, so it is written
// to ubi_accounts along with its folded twin. Everything else is a profile
// field and is stored as one, including fields we do not recognise: the client
// sends only what the player changed, and an unknown name is far more likely a
// page nobody has implemented yet than anything to be defended against.
func (s *Store) UpdateUbiProfile(ctx context.Context, id int64, fields map[string]string, now int64) error {
	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return fmt.Errorf("store: beginning a transaction: %w", err)
	}
	defer tx.Rollback()

	for field, value := range fields {
		if field == "email" {
			if _, err := tx.ExecContext(ctx,
				`UPDATE ubi_accounts SET email = ?, email_fold = ?, updated = ? WHERE id = ?`,
				value, fold(value), now, id); err != nil {
				return fmt.Errorf("store: updating the Ubisoft e-mail: %w", err)
			}
			continue
		}

		// The two notification checkboxes have columns of their own, because
		// registration writes them there. Left as profile rows they would be
		// written to one place and read from another, and the page would keep
		// showing whatever was ticked at registration however it was changed.
		//
		// A value that does not read as a boolean falls through and is stored as
		// an ordinary profile field, so nothing is silently dropped and the
		// unexpected spelling is there to be looked at.
		if column, ok := optInColumn[field]; ok {
			if on, ok := parseBool(value); ok {
				if _, err := tx.ExecContext(ctx,
					`UPDATE ubi_accounts SET `+column+` = ?, updated = ? WHERE id = ?`,
					on, now, id); err != nil {
					return fmt.Errorf("store: updating %s: %w", column, err)
				}
				continue
			}
		}
		if _, err := tx.ExecContext(ctx,
			`INSERT INTO ubi_profile (account, field, value, updated) VALUES (?, ?, ?, ?)
			 ON CONFLICT (account, field) DO UPDATE SET value = excluded.value, updated = excluded.updated`,
			id, field, value, now); err != nil {
			return fmt.Errorf("store: updating the profile field %s: %w", field, err)
		}
	}
	return tx.Commit()
}

// UbiProfile returns an account's profile fields, keyed as they were written.
func (s *Store) UbiProfile(ctx context.Context, id int64) (map[string]string, error) {
	rows, err := s.db.QueryContext(ctx,
		`SELECT field, value FROM ubi_profile WHERE account = ?`, id)
	if err != nil {
		return nil, fmt.Errorf("store: reading a Ubisoft profile: %w", err)
	}
	defer rows.Close()

	out := map[string]string{}
	for rows.Next() {
		var field, value string
		if err := rows.Scan(&field, &value); err != nil {
			return nil, fmt.Errorf("store: reading a profile row: %w", err)
		}
		out[field] = value
	}
	return out, rows.Err()
}
