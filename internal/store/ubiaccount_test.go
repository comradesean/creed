package store

import (
	"context"
	"errors"
	"fmt"
	"testing"
	"time"

	"github.com/comradesean/acb-server/internal/qtypes"
)

// registration is the account a real console actually sent, decoded from the
// body of a live CreateUbiAccount call.
func registration() UbiAccount {
	return UbiAccount{
		Username:        "comradesean",
		Email:           "111@gmail.com",
		Password:        "$argon2id$v=19$m=65536,t=3,p=2$c2FsdHNhbHRzYWx0c2E$a2V5",
		Status:          2,
		CountryCode:     "us",
		OptIn:           true,
		ThirdPartyOptIn: true,
	}
}

func TestUbiAccountRoundTrip(t *testing.T) {
	s := open(t)
	ctx := context.Background()

	created, err := s.CreateUbiAccount(ctx, registration(), 100)
	if err != nil {
		t.Fatalf("creating: %v", err)
	}
	if created.ID == 0 {
		t.Fatal("the account came back without an identifier")
	}

	got, found, err := s.UbiAccountByLogin(ctx, "comradesean")
	if err != nil || !found {
		t.Fatalf("looking up by username: found=%v err=%v", found, err)
	}
	if got.Email != "111@gmail.com" || got.CountryCode != "us" || !got.OptIn {
		t.Errorf("stored account = %+v, want the one that was registered", got)
	}
}

// A player retypes their username and does not intend case to distinguish it.
// The sign-in field is also labelled as a username while being named as an
// e-mail in the page that draws it, so either has to find the account.
func TestUbiAccountIsFoundByEitherNameAndAnyCase(t *testing.T) {
	s := open(t)
	ctx := context.Background()

	if _, err := s.CreateUbiAccount(ctx, registration(), 100); err != nil {
		t.Fatalf("creating: %v", err)
	}

	for _, login := range []string{"comradesean", "ComradeSean", "COMRADESEAN", "111@gmail.com", "111@GMail.com", "  comradesean  "} {
		if _, found, err := s.UbiAccountByLogin(ctx, login); err != nil || !found {
			t.Errorf("%q did not find the account: found=%v err=%v", login, found, err)
		}
	}
	if _, found, _ := s.UbiAccountByLogin(ctx, "someone-else"); found {
		t.Error("a name nobody registered found an account")
	}
}

// Which half was taken decides which message the console shows, so the two
// have to be distinguishable rather than one generic refusal.
func TestUbiAccountRefusesTakenNamesSeparately(t *testing.T) {
	s := open(t)
	ctx := context.Background()

	if _, err := s.CreateUbiAccount(ctx, registration(), 100); err != nil {
		t.Fatalf("creating: %v", err)
	}

	sameUser := registration()
	sameUser.Email = "different@gmail.com"
	sameUser.Username = "ComradeSean" // a different casing of a taken name
	if _, err := s.CreateUbiAccount(ctx, sameUser, 200); !errors.Is(err, ErrUbiUsernameTaken) {
		t.Errorf("re-registering the username gave %v, want ErrUbiUsernameTaken", err)
	}

	sameMail := registration()
	sameMail.Username = "someoneelse"
	sameMail.Email = "111@GMAIL.COM"
	if _, err := s.CreateUbiAccount(ctx, sameMail, 200); !errors.Is(err, ErrUbiEmailTaken) {
		t.Errorf("re-registering the e-mail gave %v, want ErrUbiEmailTaken", err)
	}
}

// The account and the console identity are separate facts that arrive at
// different times, which is why the account is not keyed on a principal.
func TestUbiAccountLinksToAPrincipal(t *testing.T) {
	s := open(t)
	ctx := context.Background()

	player, err := s.AccountFor(ctx, "comradesean", 1)
	if err != nil {
		t.Fatalf("creating the console identity: %v", err)
	}
	created, err := s.CreateUbiAccount(ctx, registration(), 100)
	if err != nil {
		t.Fatalf("creating the account: %v", err)
	}

	if _, found, _ := s.UbiAccountForPrincipal(ctx, player.Principal); found {
		t.Fatal("the principal was linked before anything linked it")
	}
	if err := s.LinkUbiAccount(ctx, player.Principal, created.ID, 200); err != nil {
		t.Fatalf("linking: %v", err)
	}

	got, found, err := s.UbiAccountForPrincipal(ctx, player.Principal)
	if err != nil || !found {
		t.Fatalf("after linking: found=%v err=%v", found, err)
	}
	if got.ID != created.ID {
		t.Errorf("linked account %d, want %d", got.ID, created.ID)
	}
}

// One console, one player: signing in to a second account replaces the first
// rather than accumulating, so there is never a question of which one is meant.
func TestLinkingASecondAccountReplacesTheFirst(t *testing.T) {
	s := open(t)
	ctx := context.Background()

	player, err := s.AccountFor(ctx, "comradesean", 1)
	if err != nil {
		t.Fatal(err)
	}
	first, err := s.CreateUbiAccount(ctx, registration(), 100)
	if err != nil {
		t.Fatal(err)
	}
	other := registration()
	other.Username, other.Email = "someoneelse", "other@gmail.com"
	second, err := s.CreateUbiAccount(ctx, other, 100)
	if err != nil {
		t.Fatal(err)
	}

	if err := s.LinkUbiAccount(ctx, player.Principal, first.ID, 200); err != nil {
		t.Fatal(err)
	}
	if err := s.LinkUbiAccount(ctx, player.Principal, second.ID, 300); err != nil {
		t.Fatal(err)
	}

	got, _, err := s.UbiAccountForPrincipal(ctx, player.Principal)
	if err != nil {
		t.Fatal(err)
	}
	if got.ID != second.ID {
		t.Errorf("still linked to %d, want the account signed in to most recently, %d", got.ID, second.ID)
	}
}

// The overlay's REST surface carries no identity at all, so it has to be told
// who is asking. Who last proved a password is a better answer than who the
// game last logged in.
func TestSignedInPrincipalFollowsTheSignIn(t *testing.T) {
	s := open(t)
	ctx := context.Background()

	if _, found, err := s.SignedInPrincipal(ctx); err != nil || found {
		t.Fatalf("somebody was signed in before anybody signed in: found=%v err=%v", found, err)
	}

	first, err := s.AccountFor(ctx, "comradesean", 1)
	if err != nil {
		t.Fatal(err)
	}
	second, err := s.AccountFor(ctx, "someone-else", 2)
	if err != nil {
		t.Fatal(err)
	}
	account, err := s.CreateUbiAccount(ctx, registration(), 100)
	if err != nil {
		t.Fatal(err)
	}

	if err := s.LinkUbiAccount(ctx, first.Principal, account.ID, 200); err != nil {
		t.Fatal(err)
	}
	if err := s.LinkUbiAccount(ctx, second.Principal, account.ID, 300); err != nil {
		t.Fatal(err)
	}

	who, found, err := s.SignedInPrincipal(ctx)
	if err != nil || !found {
		t.Fatalf("found=%v err=%v", found, err)
	}
	if who != second.Principal {
		t.Errorf("reported %d, want the one who signed in last, %d", who, second.Principal)
	}
}

// Everything hangs off the console identity, so removing it must not leave a
// link pointing at nothing.
func TestDeletingAPlayerRemovesTheLink(t *testing.T) {
	s := open(t)
	ctx := context.Background()

	player, err := s.AccountFor(ctx, "comradesean", 1)
	if err != nil {
		t.Fatal(err)
	}
	account, err := s.CreateUbiAccount(ctx, registration(), 100)
	if err != nil {
		t.Fatal(err)
	}
	if err := s.LinkUbiAccount(ctx, player.Principal, account.ID, 200); err != nil {
		t.Fatal(err)
	}

	if _, err := s.db.ExecContext(ctx, `DELETE FROM accounts WHERE principal = ?`, player.Principal); err != nil {
		t.Fatalf("deleting the player: %v", err)
	}

	var links int
	if err := s.db.QueryRowContext(ctx, `SELECT COUNT(*) FROM ubi_links`).Scan(&links); err != nil {
		t.Fatal(err)
	}
	if links != 0 {
		t.Errorf("%d links survived the player they belonged to", links)
	}
}

// The notification checkboxes have to round-trip: registration writes them to
// ubi_accounts, so an edit from the overlay must land in the same columns.
// Stored as ordinary profile rows they would be written to one place and read
// from another, and the page would go on showing whatever was ticked at
// registration however the player changed it.
func TestUpdateUbiProfileWritesTheOptInColumns(t *testing.T) {
	s := open(t)
	ctx := context.Background()

	created, err := s.CreateUbiAccount(ctx, registration(), 100)
	if err != nil {
		t.Fatalf("creating: %v", err)
	}
	id := created.ID
	if !created.OptIn || !created.ThirdPartyOptIn {
		t.Fatalf("the fixture does not opt in; this test has nothing to turn off")
	}

	if _, err := s.UpdateUbiProfile(ctx, id, map[string]string{
		"optinubisoft":    "false",
		"optinthirdparty": "0",
	}, 200); err != nil {
		t.Fatalf("updating: %v", err)
	}
	if a, _, _ := s.UbiAccountByLogin(ctx, "comradesean"); a.OptIn || a.ThirdPartyOptIn {
		t.Errorf("opt-ins = %v/%v, want both false", a.OptIn, a.ThirdPartyOptIn)
	}

	// And back on again, through different spellings.
	if _, err := s.UpdateUbiProfile(ctx, id, map[string]string{
		"optinubisoft":    "True",
		"optinthirdparty": "yes",
	}, 300); err != nil {
		t.Fatalf("updating: %v", err)
	}
	if a, _, _ := s.UbiAccountByLogin(ctx, "comradesean"); !a.OptIn || !a.ThirdPartyOptIn {
		t.Errorf("opt-ins = %v/%v, want both true", a.OptIn, a.ThirdPartyOptIn)
	}

	// A value that is not a boolean is reported rather than written, so an
	// unexpected spelling reaches a log instead of the column.
	unknown, err := s.UpdateUbiProfile(ctx, id, map[string]string{
		"optinubisoft": "perhaps",
	}, 400)
	if err != nil {
		t.Fatalf("updating: %v", err)
	}
	if len(unknown) != 1 || unknown[0] != "optinubisoft" {
		t.Errorf("unparseable opt-in reported as %v, want it named", unknown)
	}
	if a, _, _ := s.UbiAccountByLogin(ctx, "comradesean"); !a.OptIn {
		t.Error("an unparseable opt-in changed the column")
	}
}

// A new account is created already holding the profile fields registration
// never asks for.
//
// The registration path carries no date, no timezone and no avatar on any of
// its calls, while the overlay reads all three -- and is believed to refuse
// players it reads as under age. Seeding them on the account itself means
// every field the overlay asks for is answerable from the moment the account
// exists, and an edit replaces a value rather than lifting a curtain on one.
func TestNewAccountIsSeededWithTheFieldsRegistrationNeverCarries(t *testing.T) {
	s := open(t)
	ctx := context.Background()

	created, err := s.CreateUbiAccount(ctx, registration(), 100)
	if err != nil {
		t.Fatalf("creating: %v", err)
	}

	got, found, err := s.UbiAccountByID(ctx, created.ID)
	if err != nil || !found {
		t.Fatalf("reading the account back: found=%v err=%v", found, err)
	}
	// The three seeds that structurally need a value have one, in the form the
	// column holds.
	if got.DateOfBirth != defaultDateOfBirth() {
		t.Errorf("date of birth = %d, want the seeded %s", got.DateOfBirth, DefaultDateOfBirth)
	}
	if got.Avatar != DefaultAvatarIcon {
		t.Errorf("avatar = %q, want %q", got.Avatar, DefaultAvatarIcon)
	}
	if got.Gender != DefaultGender {
		t.Errorf("gender = %q, want %q", got.Gender, DefaultGender)
	}
	// And the four the player has not been asked for are empty.
	if got.FirstName != "" || got.LastName != "" || got.Timezone != "" || got.Quote != "" {
		t.Errorf("a field the player has not been asked for was invented: %+v", got)
	}

	// An edit replaces it. The seed is a starting value, not a floor.
	if _, err := s.UpdateUbiProfile(ctx, created.ID, map[string]string{"dateofbirth": "27-09-2001"}, 200); err != nil {
		t.Fatalf("editing: %v", err)
	}
	got, _, err = s.UbiAccountByID(ctx, created.ID)
	if err != nil {
		t.Fatal(err)
	}
	if want := qtypes.PackDateTime(time.Date(2001, time.September, 27, 0, 0, 0, 0, time.UTC)); got.DateOfBirth != want {
		t.Fatalf("after an edit the date is %d, want %d", got.DateOfBirth, want)
	}
}

// Every field the overlay's pages post has a column, and an edit is read back
// from it.
//
// These were name/value rows, which meant the RMC side could not reach them at
// all and described the same player with no name and no birthday.
func TestProfileEditsWriteTheirColumns(t *testing.T) {
	s := open(t)
	ctx := context.Background()

	created, err := s.CreateUbiAccount(ctx, registration(), 100)
	if err != nil {
		t.Fatalf("creating: %v", err)
	}

	cases := []struct {
		field, value string
		want         func(UbiAccount) string
	}{
		{"firstname", "Sean", func(a UbiAccount) string { return a.FirstName }},
		{"lastname", "Streight", func(a UbiAccount) string { return a.LastName }},
		{"gender", "F", func(a UbiAccount) string { return a.Gender }},
		{"timezone", "UTC", func(a UbiAccount) string { return a.Timezone }},
		{"avatar", "42", func(a UbiAccount) string { return a.Avatar }},
		{"quote", "noogles", func(a UbiAccount) string { return a.Quote }},
	}
	for _, tc := range cases {
		t.Run(tc.field, func(t *testing.T) {
			if _, err := s.UpdateUbiProfile(ctx, created.ID, map[string]string{tc.field: tc.value}, 200); err != nil {
				t.Fatalf("editing: %v", err)
			}
			got, _, err := s.UbiAccountByID(ctx, created.ID)
			if err != nil {
				t.Fatal(err)
			}
			if tc.want(got) != tc.value {
				t.Errorf("%s = %q, want %q", tc.field, tc.want(got), tc.value)
			}
			// A field with a column of its own is never reported as unknown,
			// or a log line would claim it had been lost.
			if unknown, err := s.UpdateUbiProfile(ctx, created.ID, map[string]string{tc.field: tc.value}, 210); err != nil {
				t.Fatal(err)
			} else if len(unknown) != 0 {
				t.Errorf("%s was reported as unknown: %v", tc.field, unknown)
			}
		})
	}
}

// A date that will not parse never reaches the column.
//
// A garbage date there would be indistinguishable from a real one and would go
// out on both protocols; reported instead, it reaches a log, exactly as an
// unreadable opt-in does.
func TestAMalformedDateIsNotStoredAsADate(t *testing.T) {
	s := open(t)
	ctx := context.Background()

	created, err := s.CreateUbiAccount(ctx, registration(), 100)
	if err != nil {
		t.Fatalf("creating: %v", err)
	}
	unknown, err := s.UpdateUbiProfile(ctx, created.ID, map[string]string{
		"dateofbirth": "1980-01-01",
	}, 200)
	if err != nil {
		t.Fatalf("editing: %v", err)
	}

	got, _, err := s.UbiAccountByID(ctx, created.ID)
	if err != nil {
		t.Fatal(err)
	}
	if got.DateOfBirth != defaultDateOfBirth() {
		t.Errorf("date of birth = %d, want the seeded one left alone", got.DateOfBirth)
	}
	if len(unknown) != 1 || unknown[0] != "dateofbirth" {
		t.Errorf("the unreadable date was reported as %v, want it named", unknown)
	}
}

// The date the edit page posts, the number the column holds and the string the
// overlay reads are one value in three forms, and the conversion has to be
// exact in both directions.
func TestTheDateRoundTrips(t *testing.T) {
	for _, posted := range []string{"01-01-1980", "27-09-2001", "29-02-2004"} {
		packed, ok := packPostedDate(posted)
		if !ok {
			t.Fatalf("%q did not parse", posted)
		}
		back := qtypes.UnpackDateTime(packed)
		if got := back.Format("02-01-2006"); got != posted {
			t.Errorf("%q packed and unpacked to %q", posted, got)
		}
		// And the form the overlay's documents carry.
		if got, want := back.Format("2006-01-02T15:04:05"), fmt.Sprintf("%s-%s-%sT00:00:00",
			posted[6:], posted[3:5], posted[:2]); got != want {
			t.Errorf("wire form = %q, want %q", got, want)
		}
	}

	if _, ok := packPostedDate("1980-01-01"); ok {
		t.Error("a date in the wrong order parsed")
	}
}
