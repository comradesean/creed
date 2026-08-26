package store

import (
	"context"
	"errors"
	"testing"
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

	if err := s.UpdateUbiProfile(ctx, id, map[string]string{
		"optinubisoft":    "false",
		"optinthirdparty": "0",
	}, 200); err != nil {
		t.Fatalf("updating: %v", err)
	}
	if a, _, _ := s.UbiAccountByLogin(ctx, "comradesean"); a.OptIn || a.ThirdPartyOptIn {
		t.Errorf("opt-ins = %v/%v, want both false", a.OptIn, a.ThirdPartyOptIn)
	}

	// And back on again, through different spellings.
	if err := s.UpdateUbiProfile(ctx, id, map[string]string{
		"optinubisoft":    "True",
		"optinthirdparty": "yes",
	}, 300); err != nil {
		t.Fatalf("updating: %v", err)
	}
	if a, _, _ := s.UbiAccountByLogin(ctx, "comradesean"); !a.OptIn || !a.ThirdPartyOptIn {
		t.Errorf("opt-ins = %v/%v, want both true", a.OptIn, a.ThirdPartyOptIn)
	}

	// A value that is not a boolean is kept as a profile field rather than
	// dropped, so an unexpected spelling can be found by looking.
	if err := s.UpdateUbiProfile(ctx, id, map[string]string{
		"optinubisoft": "perhaps",
	}, 400); err != nil {
		t.Fatalf("updating: %v", err)
	}
	fields, err := s.UbiProfile(ctx, id)
	if err != nil {
		t.Fatalf("reading the profile: %v", err)
	}
	if fields["optinubisoft"] != "perhaps" {
		t.Errorf("an unparseable opt-in was dropped; profile = %v", fields)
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
// players it reads as under age. Seeding them as ordinary profile rows rather
// than inventing them when the page is served means each value sits in the
// same place as an edited one and is overwritten by an edit like any other
// field.
func TestNewAccountIsSeededWithTheFieldsRegistrationNeverCarries(t *testing.T) {
	s := open(t)
	ctx := context.Background()

	created, err := s.CreateUbiAccount(ctx, registration(), 100)
	if err != nil {
		t.Fatalf("creating: %v", err)
	}

	fields, err := s.UbiProfile(ctx, created.ID)
	if err != nil {
		t.Fatalf("reading the profile: %v", err)
	}
	// Every field the overlay reads exists, and only the two that structurally
	// need a value have one.
	for _, seed := range profileSeeds {
		got, present := fields[seed.Field]
		if !present {
			t.Errorf("%s was not seeded at all", seed.Field)
			continue
		}
		if got != seed.Value {
			t.Errorf("seeded %s = %q, want %q", seed.Field, got, seed.Value)
		}
	}
	if fields["dateofbirth"] == "" || fields["avatar"] == "" || fields["gender"] == "" {
		t.Error("the date, the avatar and the gender are the seeds that must not be empty")
	}
	if fields["firstname"] != "" || fields["timezone"] != "" {
		t.Error("a field the player has not been asked for must seed empty")
	}

	// An edit replaces it. The seed is a starting value, not a floor.
	if err := s.UpdateUbiProfile(ctx, created.ID, map[string]string{"dateofbirth": "27-09-2001"}, 200); err != nil {
		t.Fatalf("editing: %v", err)
	}
	fields, err = s.UbiProfile(ctx, created.ID)
	if err != nil {
		t.Fatalf("re-reading the profile: %v", err)
	}
	if got := fields["dateofbirth"]; got != "27-09-2001" {
		t.Fatalf("after an edit the date is %q, want the edited one", got)
	}
}

// An account made before seeding existed gets the same starting rows, and an
// answer the player has already given is never overwritten by one.
func TestSeedingExistingProfilesLeavesAnswersAlone(t *testing.T) {
	s := open(t)
	ctx := context.Background()

	created, err := s.CreateUbiAccount(ctx, registration(), 100)
	if err != nil {
		t.Fatalf("creating: %v", err)
	}
	// Stand in for an older account: drop what creation seeded, then set one
	// field by hand as a player would have.
	if _, err := s.db.ExecContext(ctx, `DELETE FROM ubi_profile WHERE account = ?`, created.ID); err != nil {
		t.Fatal(err)
	}
	if err := s.UpdateUbiProfile(ctx, created.ID, map[string]string{"quote": "noogles"}, 150); err != nil {
		t.Fatal(err)
	}

	if err := s.SeedExistingProfiles(ctx, 200); err != nil {
		t.Fatalf("seeding: %v", err)
	}

	fields, err := s.UbiProfile(ctx, created.ID)
	if err != nil {
		t.Fatal(err)
	}
	if got := fields["quote"]; got != "noogles" {
		t.Errorf("the player's own quote became %q", got)
	}
	if got := fields["avatar"]; got != DefaultAvatarIcon {
		t.Errorf("avatar = %q, want the seed %q", got, DefaultAvatarIcon)
	}

	// Twice changes nothing.
	if err := s.SeedExistingProfiles(ctx, 300); err != nil {
		t.Fatalf("seeding again: %v", err)
	}
	again, err := s.UbiProfile(ctx, created.ID)
	if err != nil {
		t.Fatal(err)
	}
	if len(again) != len(fields) || again["quote"] != "noogles" {
		t.Errorf("a second seeding changed something: %v then %v", fields, again)
	}
}
