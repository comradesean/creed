package store

import (
	"context"
	"database/sql"
	"errors"
	"fmt"
	"sort"
	"strings"
	"time"

	"github.com/comradesean/acb-server/internal/qtypes"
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
	// form it arrived in so that what we hand back is what we were given. It
	// is also where the REST profile edit's date lands, packed on the way in:
	// one date on the account, read by both protocols, rather than one each.
	DateOfBirth uint64

	CountryCode string
	Language    string

	// The profile the overlay's edit pages write and its header, profile page
	// and user document read. Each is a column on the account because each is
	// asked for by name on a page that is live; see the columns list in
	// store.go for what a key/value row cost.
	//
	// FirstName and LastName are the player's own or empty -- the console's
	// registration screen never asks for either, so empty is the ordinary
	// state and not a gap for this server to fill.
	FirstName string
	LastName  string

	// Gender is the single letter the edit page posts, "M" or otherwise. It is
	// deliberately not the u32 the RMC ACCOUNT structure carries: no mapping
	// between the letter and the number is established.
	Gender string

	// Timezone is parsed by the overlay out of both documents it reads a user
	// from, and no consumer of the parsed value has ever been found. It is
	// stored so the field can be answered with the player's own value instead
	// of a constant picked here.
	Timezone string

	// Avatar is an identifier into Games/Common/iconList.xml, which the
	// overlay resolves against the icon collection it has already built.
	Avatar string

	// Quote is the line shown under the player's name on the profile page,
	// capped at 25 characters by the page that sets it.
	Quote string

	OptIn           bool
	ThirdPartyOptIn bool

	Created int64
	Updated int64
}

func fold(s string) string { return strings.ToLower(strings.TrimSpace(s)) }

// The profile fields the overlay reads out of a user document, and what a new
// account is created holding.
//
// **The rule is that nothing is invented at serving time.** Every field the
// overlay asks for is on the account from the moment the account exists, so
// what the page shows is what the database holds and an edit replaces a value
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
// player has not been asked. Timezone in particular: the overlay parses it out
// of both documents it reads a user from, and no consumer of the parsed value
// has ever been found, so there is nothing to say what a right value would be.
const (
	// DefaultDateOfBirth is in the form the edit page posts, dd-mm-yyyy. The
	// column holds it packed; see defaultDateOfBirth.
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

// defaultDateOfBirth is DefaultDateOfBirth as the column holds it.
//
// Packed rather than kept as the posted string because date_of_birth is the
// column the client's own registration writes, in the client's own format, and
// two spellings of one date in one column is how they start disagreeing.
func defaultDateOfBirth() uint64 {
	return qtypes.PackDateTime(time.Date(1980, time.January, 1, 0, 0, 0, 0, time.UTC))
}

// seedProfile fills in the profile columns a caller left empty.
//
// It must never overwrite a value that is already there. Only the three fields
// above have anything to seed; the rest are empty by seed and by default
// alike, which is why they are not here.
func seedProfile(a UbiAccount) UbiAccount {
	if a.DateOfBirth == 0 {
		a.DateOfBirth = defaultDateOfBirth()
	}
	if a.Avatar == "" {
		a.Avatar = DefaultAvatarIcon
	}
	if a.Gender == "" {
		a.Gender = DefaultGender
	}
	return a
}

// CreateUbiAccount registers an account, or says which half of it was taken.
//
// The uniqueness is enforced by the constraint rather than by the lookup above
// it: the lookup decides which error to report, and the constraint decides
// whether the row exists. Doing it the other way round leaves a gap between
// checking and inserting.
//
// The profile columns a registration does not carry are seeded here rather
// than at serving time; see seedProfile.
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

	a = seedProfile(a)
	a.Created, a.Updated = now, now
	res, err := tx.ExecContext(ctx,
		`INSERT INTO ubi_accounts
		   (username, username_fold, email, email_fold, password, status,
		    date_of_birth, country_code, language, opt_in, third_party_opt_in,
		    first_name, last_name, gender, timezone, avatar, quote, created, updated)
		 VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
		a.Username, fold(a.Username), a.Email, fold(a.Email), a.Password, a.Status,
		a.DateOfBirth, a.CountryCode, a.Language, a.OptIn, a.ThirdPartyOptIn,
		a.FirstName, a.LastName, a.Gender, a.Timezone, a.Avatar, a.Quote, a.Created, a.Updated)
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
	// nothing downstream has to invent one. See seedProfile.
	return a, tx.Commit()
}

const ubiColumns = `id, username, email, password, status, date_of_birth,
	country_code, language, opt_in, third_party_opt_in,
	first_name, last_name, gender, timezone, avatar, quote, created, updated`

func scanUbi(row interface{ Scan(...any) error }) (UbiAccount, error) {
	var a UbiAccount
	err := row.Scan(&a.ID, &a.Username, &a.Email, &a.Password, &a.Status, &a.DateOfBirth,
		&a.CountryCode, &a.Language, &a.OptIn, &a.ThirdPartyOptIn,
		&a.FirstName, &a.LastName, &a.Gender, &a.Timezone, &a.Avatar, &a.Quote,
		&a.Created, &a.Updated)
	return a, err
}

// UbiAccountByID returns one account by its own identifier.
//
// The overlay's REST surface resolves a request to an account id first -- that
// is the key everything it owns hangs off -- and then wants the whole row, so
// it asks by the identifier it already has rather than re-walking the link.
func (s *Store) UbiAccountByID(ctx context.Context, id int64) (UbiAccount, bool, error) {
	a, err := scanUbi(s.db.QueryRowContext(ctx,
		`SELECT `+ubiColumns+` FROM ubi_accounts WHERE id = ?`, id))
	if errors.Is(err, sql.ErrNoRows) {
		return UbiAccount{}, false, nil
	}
	if err != nil {
		return UbiAccount{}, false, fmt.Errorf("store: reading Ubisoft account %d: %w", id, err)
	}
	return a, true, nil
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
// It reports who last proved a password, rather than whoever the game last
// logged in -- a login is only ever a proxy for who is playing, while a
// sign-in is the player saying so.
//
// **Nothing calls this any more.** The overlay's "current user" is resolved
// from its session token now, which names one console rather than guessing at
// the most recent one; see internal/uplay. This is kept because the question
// it answers is a real one for any surface that has no token to read, and
// because it assumes one console about an *account* rather than about a login.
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

// profileColumn maps the profile field names the overlay posts onto the
// account columns that hold them. Same lower-cased keys and same
// never-from-a-caller rule as optInColumn: these names are interpolated into
// the statement.
//
// dateofbirth is not here because it is not a string on the way in -- it
// arrives as dd-mm-yyyy and is stored packed, in the same column the console's
// own registration writes. See UpdateUbiProfile.
var profileColumn = map[string]string{
	"firstname": "first_name",
	"lastname":  "last_name",
	"gender":    "gender",
	"timezone":  "timezone",
	"avatar":    "avatar",
	"quote":     "quote",
}

// packPostedDate reads the date the overlay's edit page posts.
//
// Inbound is dd-mm-yyyy, which is what a live edit sent and what the page's
// own field is formatted as. The stored form is the packed Quazal timestamp,
// because that column is also what a console registration writes and what the
// RMC ACCOUNT structure carries -- converting here is what keeps one date on
// the account instead of one per protocol.
func packPostedDate(v string) (uint64, bool) {
	day, err := time.Parse("02-01-2006", strings.TrimSpace(v))
	if err != nil {
		return 0, false
	}
	return qtypes.PackDateTime(day), true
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
// to ubi_accounts along with its folded twin, and every field the overlay's
// pages are known to post has a column of its own beside it.
//
// **A field name nothing here recognises is reported and not stored.** It used
// to go to a `ubi_profile` catch-all table, which was kept so that a page
// nobody had implemented could not silently lose what it was already being
// told. That table is gone, and the reporting is what replaced it: an
// unrecognised name is returned to the caller, which logs it. The value is
// lost, and the fact that it arrived is not -- which is the half that made
// anyone look.
//
// The unknown names are returned rather than logged here because internal/store
// has no logger of its own and should not grow one for this.
func (s *Store) UpdateUbiProfile(ctx context.Context, id int64, fields map[string]string, now int64) (unknown []string, err error) {
	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return nil, fmt.Errorf("store: beginning a transaction: %w", err)
	}
	defer tx.Rollback()

	for field, value := range fields {
		if field == "email" {
			if _, err := tx.ExecContext(ctx,
				`UPDATE ubi_accounts SET email = ?, email_fold = ?, updated = ? WHERE id = ?`,
				value, fold(value), now, id); err != nil {
				return nil, fmt.Errorf("store: updating the Ubisoft e-mail: %w", err)
			}
			continue
		}

		// The two notification checkboxes have columns of their own, because
		// registration writes them there. Left as profile rows they would be
		// written to one place and read from another, and the page would keep
		// showing whatever was ticked at registration however it was changed.
		//
		// A value that does not read as a boolean is reported as unknown rather
		// than written, so the unexpected spelling reaches a log.
		// The date is the one field that is not stored as it arrives: it goes
		// into date_of_birth packed, beside the one a registration writes.
		//
		// A value that will not parse is **not** written to the column -- a
		// garbage date there would be indistinguishable from a real one and
		// would go out on both protocols. It is reported as unknown instead,
		// so the spelling that broke reaches a log rather than the account.
		if field == "dateofbirth" || field == "birthdate" {
			if packed, ok := packPostedDate(value); ok {
				if _, err := tx.ExecContext(ctx,
					`UPDATE ubi_accounts SET date_of_birth = ?, updated = ? WHERE id = ?`,
					packed, now, id); err != nil {
					return nil, fmt.Errorf("store: updating the date of birth: %w", err)
				}
				continue
			}
		}

		if column, ok := profileColumn[field]; ok {
			if _, err := tx.ExecContext(ctx,
				`UPDATE ubi_accounts SET `+column+` = ?, updated = ? WHERE id = ?`,
				value, now, id); err != nil {
				return nil, fmt.Errorf("store: updating %s: %w", column, err)
			}
			continue
		}

		if column, ok := optInColumn[field]; ok {
			if on, ok := parseBool(value); ok {
				if _, err := tx.ExecContext(ctx,
					`UPDATE ubi_accounts SET `+column+` = ?, updated = ? WHERE id = ?`,
					on, now, id); err != nil {
					return nil, fmt.Errorf("store: updating %s: %w", column, err)
				}
				continue
			}
		}
		unknown = append(unknown, field)
	}
	sort.Strings(unknown)
	if err := tx.Commit(); err != nil {
		return nil, err
	}
	return unknown, nil
}
