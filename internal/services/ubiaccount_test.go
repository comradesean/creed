package services

import (
	"context"
	"encoding/hex"
	"errors"
	"testing"

	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

func ubiRouter(u *UbiAccountManagement) *rmc.Router {
	router := rmc.NewRouter()
	router.Register(u.Service())
	return router
}

func callUbi(t *testing.T, u *UbiAccountManagement, method uint32, body []byte) ([]byte, error) {
	t.Helper()

	return ubiRouter(u).Dispatch(&rmc.Context{Account: &rmc.Account{PID: 0x10000, Name: "playerseven"}},
		&rmc.Message{
			Protocol:  rmc.ProtoUbiAccountManagement,
			MethodID:  method,
			IsRequest: true,
			CallID:    7,
			Body:      body,
		})
}

// This protocol has no tolerated-error list. A failure on it does not divert
// the client, it stops the boot sequencer dead, and the console has to be
// restarted. So the property that matters is not what any handler replies but
// that none of them ever fails -- including when the request is malformed,
// which is the case a handler is most likely to get wrong.
//
// A registration died on exactly this: method 6 was unregistered, the router
// answered with an error, and the screen never came back.
func TestNoUbiAccountMethodEverFails(t *testing.T) {
	bodies := map[string][]byte{
		"empty":      {},
		"truncated":  {0x05, 0x00, 'a'},
		"garbage":    {0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff},
		"one string": qtypes.NewWriter().String("playertwo").Bytes(),
	}

	methods := []uint32{
		MethodUbiCreateAccount, MethodUbiUnknown2, MethodUbiGetAccount, MethodUbiSignin,
		MethodUbiUnknown5, MethodUbiUnknown6, MethodUbiUnknown7, MethodUbiUnknown8,
		MethodUbiUnknown9,
	}

	u := &UbiAccountManagement{}
	for _, method := range methods {
		for name, body := range bodies {
			if _, err := callUbi(t, u, method, body); err != nil {
				t.Errorf("method %d with a %s body returned %v; on this protocol that stops the client", method, name, err)
			}
		}
	}
}

// The registration screen asks about the username before it creates anything.
// Its reply is a list of alternatives and a list of problems; two empty lists
// are what a free name looks like.
func TestNameCheckAnswersAvailable(t *testing.T) {
	u := &UbiAccountManagement{}

	body, err := callUbi(t, u, MethodUbiUnknown6, qtypes.NewWriter().String("playertwo").Bytes())
	if err != nil {
		t.Fatalf("checking a name: %v", err)
	}

	r := qtypes.NewReader(body)
	suggestions, err := r.ListLen()
	if err != nil {
		t.Fatalf("reading the suggestion count: %v", err)
	}
	problems, err := r.ListLen()
	if err != nil {
		t.Fatalf("reading the problem count: %v", err)
	}
	if suggestions != 0 || problems != 0 {
		t.Errorf("answered %d suggestions and %d problems, want none of either", suggestions, problems)
	}
	if r.Remaining() != 0 {
		t.Errorf("%d bytes left over, so the client would read the next field off them", r.Remaining())
	}
}

// Methods 1 and 2 answer with a whole account and then the problems. The
// account has to be complete even when the answer is a refusal: the client
// decodes the structure before it reaches the list, so a short body fails the
// decode rather than reporting the failure.
func TestAccountResultIsCompleteBeforeTheProblems(t *testing.T) {
	w := qtypes.NewWriter()
	writeAccountResult(w, nil, []UbiAccountProblem{ProblemUsernameNotAvailable})

	r := qtypes.NewReader(w.Bytes())
	// Fourteen fields, in the order UbiAccount.write puts them.
	for _, read := range []func() error{
		func() error { _, err := r.String(); return err }, // ID
		func() error { _, err := r.String(); return err }, // Username
		func() error { _, err := r.String(); return err }, // Password
		func() error { _, err := r.U32(); return err },    // Status.BasicStatus
		func() error { _, err := r.Bool(); return err },
		func() error { _, err := r.Bool(); return err },
		func() error { _, err := r.Bool(); return err },
		func() error { _, err := r.String(); return err }, // Email
		func() error { _, err := r.U64(); return err },    // DateOfBirth
		func() error { _, err := r.U32(); return err },    // Gender
		func() error { _, err := r.String(); return err }, // CountryCode
		func() error { _, err := r.Bool(); return err },
		func() error { _, err := r.Bool(); return err },
		func() error { _, err := r.String(); return err }, // FirstName
		func() error { _, err := r.String(); return err }, // LastName
		func() error { _, err := r.String(); return err }, // PreferredLanguage
		func() error { _, err := r.ListLen(); return err },
	} {
		if err := read(); err != nil {
			t.Fatalf("the zeroed account did not decode: %v", err)
		}
	}

	n, err := r.ListLen()
	if err != nil {
		t.Fatalf("reading the problem count: %v", err)
	}
	if n != 1 {
		t.Fatalf("got %d problems, want 1", n)
	}
	code, err := r.U32()
	if err != nil {
		t.Fatalf("reading the problem code: %v", err)
	}
	token, err := r.String()
	if err != nil {
		t.Fatalf("reading the problem token: %v", err)
	}
	// The number is the message. 8 is the code that makes the screen say "The
	// username you entered is not available"; the token beside it is never read
	// by the client and is carried for our logs.
	want := ProblemUsernameNotAvailable
	if code != want.Code || token != want.Token {
		t.Errorf("problem = {%d, %q}, want {%d, %q}", code, token, want.Code, want.Token)
	}
	if r.Remaining() != 0 {
		t.Errorf("%d bytes left over", r.Remaining())
	}
}

// Sign-in's whole reply is its emptiness: the client's decoder for this method
// lands on the function epilogue and reads nothing, so a body of any length
// would be read as the next thing on the wire.
func TestSigninRepliesWithNothing(t *testing.T) {
	u := &UbiAccountManagement{}

	body, err := callUbi(t, u, MethodUbiSignin,
		qtypes.NewWriter().String("playertwo").String("hunter2").Bytes())
	if err != nil {
		t.Fatalf("signing in: %v", err)
	}
	if len(body) != 0 {
		t.Errorf("replied with %d bytes, want none", len(body))
	}
}

// An empty string on this protocol is not the harmless thing an empty list is.
//
// Answering method 5 with three of them crashed a console: it faulted writing
// 0xd0000fe0 on a stack-frame prologue, which is a function recursing until the
// stack is exhausted -- the privacy-statement chunker, given nothing to consume,
// never reaching its end. A count of zero is fine because nothing walks it; a
// string of zero length is read by something that expects to make progress.
//
// So no handler on this protocol may answer with an empty string.
// The privacy statement reaches all three slots, and a blank one is replaced
// rather than passed through.
//
// The second slot is the one the registration screen renders -- read off the
// page headed "Ubisoft Online Privacy Statement" on console -- so that is the
// one asserted by position. The other two carry the same document because what
// they are for is still unknown and an empty string is the one thing that must
// not happen.
func TestThePrivacyStatementIsServed(t *testing.T) {
	const doc = "This server keeps your username and a hash of your password."

	for _, c := range []struct {
		name string
		set  string
		want string
	}{
		{"an authored document", doc, doc},
		{"none configured", "", DefaultPrivacy},
		{"whitespace only", "   \n\t\n  ", DefaultPrivacy},
		{"padded", "\n\n" + doc + "\n\n", doc},
	} {
		body, err := callUbi(t, &UbiAccountManagement{Privacy: c.set}, MethodUbiUnknown5,
			qtypes.NewWriter().String("US").String("en").U8(0).Bytes())
		if err != nil {
			t.Fatalf("%s: %v", c.name, err)
		}
		r := qtypes.NewReader(body)
		for i := range 3 {
			got, err := r.String()
			if err != nil {
				t.Fatalf("%s: string %d: %v", c.name, i+1, err)
			}
			if got != c.want {
				t.Errorf("%s: string %d = %q, want %q", c.name, i+1, got, c.want)
			}
		}
		if r.Remaining() != 0 {
			t.Errorf("%s: %d bytes left over", c.name, r.Remaining())
		}
	}
}

func TestNoUbiAccountMethodRepliesWithAnEmptyString(t *testing.T) {
	u := &UbiAccountManagement{}

	// Method 5 is the one that crashed, and the only one whose reply is bare
	// strings rather than counted lists.
	body, err := callUbi(t, u, MethodUbiUnknown5,
		qtypes.NewWriter().String("US").String("en").U8(0).Bytes())
	if err != nil {
		t.Fatalf("method 5: %v", err)
	}

	r := qtypes.NewReader(body)
	for i := range 3 {
		s, err := r.String()
		if err != nil {
			t.Fatalf("reading string %d: %v", i+1, err)
		}
		if s == "" {
			t.Errorf("string %d is empty; that crashed the console", i+1)
		}
	}
	if r.Remaining() != 0 {
		t.Errorf("%d bytes left over", r.Remaining())
	}
}

// The body a console actually sent when a player registered, captured live,
// with an invented name and address.
// It is the whole account structure, not the six-field prefix the notes
// described: eighty-three bytes, fourteen fields, nothing left over.
const liveRegistration = "0100000c00706c61796572736576656e000900313233343536376100000000000000000e00" +
	"31406578616d706c652e636f6d000000000000000000000000000300757300010101000001000001000000000000"

func TestRegistrationDecodesTheBodyAConsoleSent(t *testing.T) {
	body, err := hex.DecodeString(liveRegistration)
	if err != nil {
		t.Fatal(err)
	}

	form, err := readUbiAccount(qtypes.NewReader(body))
	if err != nil {
		t.Fatalf("reading the registration: %v", err)
	}
	if form.Username != "playerseven" {
		t.Errorf("username = %q, want playerseven", form.Username)
	}
	if form.Password != "1234567a" {
		t.Errorf("password = %q, want the one that was typed", form.Password)
	}
	if form.Email != "1@example.com" {
		t.Errorf("email = %q", form.Email)
	}
	if form.CountryCode != "us" {
		t.Errorf("country = %q, want the lower-case us the console sends", form.CountryCode)
	}
	if !form.OptIn || !form.ThirdPartyOptIn {
		t.Errorf("opt-ins = %v/%v, want both set as the form had them", form.OptIn, form.ThirdPartyOptIn)
	}
	if len(form.ExternalAccounts) != 0 {
		t.Errorf("%d external accounts, want none from a console", len(form.ExternalAccounts))
	}
}

// Registering has to leave the player linked, because the client asks
// GetAccount again immediately afterwards. Answering "still no account" there
// is what it reports as "Uplay could not be initialized".
func TestRegisteringLeavesThePlayerLinked(t *testing.T) {
	var stored RegisteredAccount
	var linked bool

	u := &UbiAccountManagement{
		AccountLinked: LinkedAuto,
		NameTaken:     func(context.Context, string, string) (bool, bool, error) { return false, false, nil },
		Register: func(_ context.Context, principal uint32, a RegisteredAccount, password string) ([]UbiAccountProblem, error) {
			if principal != 0x10000 {
				t.Errorf("registered for principal %d", principal)
			}
			if password != "1234567a" {
				t.Errorf("password reached the store as %q", password)
			}
			stored, linked = a, true
			return nil, nil
		},
		Registered: func(context.Context, uint32) (*RegisteredAccount, error) {
			if !linked {
				return nil, nil
			}
			return &stored, nil
		},
	}

	body, err := hex.DecodeString(liveRegistration)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := callUbi(t, u, MethodUbiCreateAccount, body); err != nil {
		t.Fatalf("registering: %v", err)
	}
	if !linked {
		t.Fatal("registration did not reach the store")
	}
	if stored.Username != "playerseven" || stored.Email != "1@example.com" {
		t.Errorf("stored %+v, want what was registered", stored)
	}

	// Now the call the client makes next.
	reply, err := callUbi(t, u, MethodUbiGetAccount, nil)
	if err != nil {
		t.Fatalf("asking for the account: %v", err)
	}
	if !linkedFlagOf(t, reply) {
		t.Error("the account reports unlinked right after being created")
	}
}

// Whitespace around what the player typed is not part of it.
//
// Observed live: a registration arrived with the e-mail "player@example.com " --
// the on-screen keyboard left a trailing space in the field. Stored as it came,
// that is an address the player can never type again, because sign-in matches
// the whole string. Our own validation would not have caught it either: it
// checks where the last "@" and "." fall, and a trailing space passes both.
//
// The password is deliberately excluded. A space in a password is a character,
// and trimming at registration but not at sign-in would lock out anyone who
// used one.
func TestRegistrationTrimsWhatThePlayerTyped(t *testing.T) {
	var stored RegisteredAccount
	var storedPassword string
	u := &UbiAccountManagement{
		Register: func(_ context.Context, _ uint32, a RegisteredAccount, password string) ([]UbiAccountProblem, error) {
			stored, storedPassword = a, password
			return nil, nil
		},
	}

	form := UbiAccount{
		Username:          "  playerseven  ",
		Password:          " pass1234 ",
		Email:             "player@example.com ",
		CountryCode:       " us ",
		PreferredLanguage: " en ",
	}
	w := qtypes.NewWriter()
	form.write(w)

	if _, err := callUbi(t, u, MethodUbiCreateAccount, w.Bytes()); err != nil {
		t.Fatalf("creating the account: %v", err)
	}

	for _, c := range []struct{ field, got, want string }{
		{"username", stored.Username, "playerseven"},
		{"e-mail", stored.Email, "player@example.com"},
		{"country", stored.CountryCode, "us"},
		{"language", stored.Language, "en"},
	} {
		if c.got != c.want {
			t.Errorf("%s stored as %q, want %q", c.field, c.got, c.want)
		}
	}
	if storedPassword != " pass1234 " {
		t.Errorf("password stored as %q; it must be taken exactly as typed", storedPassword)
	}
}

// The sign-in field is trimmed too, or a trailing space would fail to match the
// record registration trimmed.
func TestSigninTrimsTheLogin(t *testing.T) {
	var seenLogin, seenPassword string
	u := &UbiAccountManagement{
		Signin: func(_ context.Context, _ uint32, login, password string) (SigninResult, error) {
			seenLogin, seenPassword = login, password
			return SigninOK, nil
		},
	}

	if _, err := callUbi(t, u, MethodUbiSignin,
		qtypes.NewWriter().String("  playertwo ").String(" pass1234 ").Bytes()); err != nil {
		t.Fatalf("signing in: %v", err)
	}
	if seenLogin != "playertwo" {
		t.Errorf("login looked up as %q, want %q", seenLogin, "playertwo")
	}
	if seenPassword != " pass1234 " {
		t.Errorf("password checked as %q; it must be taken exactly as typed", seenPassword)
	}
}

// An unregistered console gets an account with nothing in it.
//
// This used to be a plausible fabrication -- the PlayStation Network name as
// the username, "<name>@example.invalid" as the e-mail, a date of birth of
// 2001-09-27, a country of US and a status claiming the account was in good
// standing -- reported alongside a flag saying no account was linked. An account
// that does not exist, described in detail.
//
// The identifier is the exception and is kept: it is derived from the principal
// rather than invented, it is how the console is addressed, and it is the same
// value before and after anyone registers.
func TestAnUnregisteredPlayerGetsAnEmptyAccount(t *testing.T) {
	u := &UbiAccountManagement{
		AccountLinked: LinkedAuto,
		Registered:    func(context.Context, uint32) (*RegisteredAccount, error) { return nil, nil },
	}

	reply, err := callUbi(t, u, MethodUbiGetAccount, nil)
	if err != nil {
		t.Fatalf("asking for the account: %v", err)
	}

	r := qtypes.NewReader(reply)
	id, _ := r.String()
	username, _ := r.String()
	password, _ := r.String()
	status, _ := r.U32()
	for range 3 {
		if _, err := r.Bool(); err != nil {
			t.Fatalf("reading a status flag: %v", err)
		}
	}
	email, _ := r.String()
	dob, _ := r.U64()

	if id == "" {
		t.Error("no identifier; the console has nothing to address itself as")
	}
	for _, c := range []struct{ name, got string }{
		{"username", username},
		{"password", password},
		{"e-mail", email},
	} {
		if c.got != "" {
			t.Errorf("%s = %q, want empty: nobody registered, so there is nothing to report",
				c.name, c.got)
		}
	}
	if status != 0 {
		t.Errorf("status = %d, want 0; %d would claim an account in good standing",
			status, ubiAccountStatusActive)
	}
	if dob != 0 {
		t.Errorf("date of birth = %d, want 0; anything else is invented", dob)
	}

	// The structure still has to be complete. GetAccount belongs to the boot
	// sequencer, which has no failure handling, so a short body is fatal.
	for _, read := range []func() error{
		func() error { _, err := r.U32(); return err },    // Gender
		func() error { _, err := r.String(); return err }, // CountryCode
		func() error { _, err := r.Bool(); return err },   // OptIn
		func() error { _, err := r.Bool(); return err },   // ThirdPartyOptIn
		func() error { _, err := r.String(); return err }, // FirstName
		func() error { _, err := r.String(); return err }, // LastName
		func() error { _, err := r.String(); return err }, // PreferredLanguage
		func() error { _, err := r.ListLen(); return err },
		func() error { _, err := r.Bool(); return err }, // the linked flag
	} {
		if err := read(); err != nil {
			t.Fatalf("the empty account did not decode in full: %v", err)
		}
	}
	if r.Remaining() != 0 {
		t.Errorf("%d bytes left over", r.Remaining())
	}
}

// linkedFlagOf reads the trailing bool, which is the last byte of the reply.
func linkedFlagOf(t *testing.T, reply []byte) bool {
	t.Helper()
	if len(reply) == 0 {
		t.Fatal("empty reply")
	}
	return reply[len(reply)-1] != 0
}

// A console that has never registered must be told so, or it is sent to the
// browser and never offered the sign-in screen at all.
func TestAnUnregisteredPlayerIsReportedUnlinked(t *testing.T) {
	u := &UbiAccountManagement{
		AccountLinked: LinkedAuto,
		Registered:    func(context.Context, uint32) (*RegisteredAccount, error) { return nil, nil },
	}

	reply, err := callUbi(t, u, MethodUbiGetAccount, nil)
	if err != nil {
		t.Fatalf("asking for the account: %v", err)
	}
	if linkedFlagOf(t, reply) {
		t.Error("a player who never registered was reported as linked")
	}
}

// The server's rules have to be a superset of the screen's own, or a player is
// refused for something the form accepted and has nothing to correct.
func TestRegistrationRulesMatchTheScreen(t *testing.T) {
	u := &UbiAccountManagement{}
	ok := RegisteredAccount{Username: "playerseven", Email: "1@example.com"}

	if problems := u.validate(ok, "1234567a"); len(problems) != 0 {
		t.Errorf("a registration the screen accepted was refused: %+v", problems)
	}

	// The want is compared on Code, not Token, because Code is the field the
	// client reads and so the only one that decides what the player is told.
	for _, c := range []struct {
		name     string
		account  RegisteredAccount
		password string
		want     UbiAccountProblem
	}{
		{"an empty username", RegisteredAccount{Email: "1@example.com"}, "1234567a", ProblemUsernameFormat},
		{"a username of two", RegisteredAccount{Username: "ab", Email: "1@example.com"}, "1234567a", ProblemUsernameFormat},
		{"a username of sixteen", RegisteredAccount{Username: "abcdefghijklmnop", Email: "1@example.com"}, "1234567a", ProblemUsernameFormat},
		{"an e-mail with no at", RegisteredAccount{Username: "playerseven", Email: "example.com"}, "1234567a", ProblemEmailWrongFormat},
		{"a password of only digits", ok, "12345678", ProblemPasswordWrongFormat},
		{"a password of only letters", ok, "abcdefgh", ProblemPasswordWrongFormat},
		{"a password holding the username", ok, "playerseven1", ProblemPasswordWithinUsername},
	} {
		problems := u.validate(c.account, c.password)
		var found bool
		for _, p := range problems {
			found = found || p.Code == c.want.Code
		}
		if !found {
			t.Errorf("%s: got %+v, want one of them to carry code %d (%s)",
				c.name, problems, c.want.Code, c.want.Token)
		}
	}
}

// Every problem the server can report must carry a code the client's switch
// recognises, because the token beside it is never read: an unmapped code
// renders as InvalidParameter and tells the player nothing about what they got
// wrong. This is the assertion that would have caught the original defect,
// where every problem went out as code 0 and rendered as the username rules.
func TestEveryProblemCarriesAMappedCode(t *testing.T) {
	// The nine keys the switch at 0x13AD48-0x13ADAC can pick, by the code that
	// picks each.
	mapped := map[uint32]bool{0: true, 2: true, 3: true, 5: true, 7: true, 8: true, 9: true, 10: true}

	for _, p := range []UbiAccountProblem{
		ProblemUsernameFormat,
		ProblemPasswordWrongFormat,
		ProblemEmailWrongFormat,
		ProblemFailedValidation,
		ProblemPasswordWithinUsername,
		ProblemUsernameNotAvailable,
		ProblemEmailNotAvailable,
	} {
		if !mapped[p.Code] {
			t.Errorf("%s carries code %d, which the client does not map; it would render as InvalidParameter",
				p.Token, p.Code)
		}
	}

	// These three are deliberately unmapped: the link app has the strings but
	// only its error formatter can reach them, from an RMC error rather than
	// from this list. Asserted so that stops being a surprise.
	for _, p := range []UbiAccountProblem{ProblemInvalidParameter, ProblemMissingParameter, ProblemLspError} {
		if mapped[p.Code] {
			t.Errorf("%s carries code %d, which is mapped; it was meant to fall through to InvalidParameter",
				p.Token, p.Code)
		}
	}
}

// A wrong password must not sign anybody in, and must say so.
//
// Both halves are asserted because the second was got wrong twice: first by
// answering success, which left nothing signed in but let the console
// congratulate the player on an account they had not signed in to, and then by
// refusing with a *tolerated* error, which the client reports to its caller as
// success and which therefore congratulated them just the same.
func TestAWrongPasswordSignsNobodyIn(t *testing.T) {
	var signedIn bool
	result := SigninBadPassword
	u := &UbiAccountManagement{
		Signin: func(context.Context, uint32, string, string) (SigninResult, error) {
			return result, nil
		},
		Registered: func(context.Context, uint32) (*RegisteredAccount, error) {
			if signedIn {
				return &RegisteredAccount{Username: "playertwo"}, nil
			}
			return nil, nil
		},
	}

	body, err := callUbi(t, u, MethodUbiSignin,
		qtypes.NewWriter().String("playertwo").String("wrong").Bytes())
	if err != nil {
		t.Fatalf("the default must not fail the call: %v", err)
	}
	if len(body) != 0 {
		t.Errorf("replied with %d bytes, want none", len(body))
	}
	if signedIn {
		t.Error("a wrong password signed the console in")
	}

	// And when it refuses, it must refuse with a code the client does *not*
	// tolerate.
	//
	// This is not a preference, and it is the inverse of what this test asserted
	// first. 0x80030064 and 0x80030065 are the pair the overlay's Connect
	// operation registers into its tolerated list at RVOS+0xA4, and the filter's
	// success arm at 0x13ACD4 answers a tolerated error by writing +0x84 = 2 --
	// the success value. The message is shown and the screen advances behind it,
	// which is exactly the congratulation this test exists to prevent.
	//
	// 0x80090004 renders the same sentence through the error formatter at
	// 0x13BC8C and is not on that list, so the step fails and the sign-in screen
	// stays put. Both failure kinds use it: the client says the same thing for
	// either, so telling them apart on the wire would only help an attacker.
	u.RejectBadPassword = true
	for _, c := range []struct {
		name   string
		result SigninResult
		want   uint32
	}{
		{"a wrong password", SigninBadPassword, rmc.ErrUbiAccountNotFound},
		{"a username that does not exist", SigninUnknownUser, rmc.ErrUbiAccountNotFound},
	} {
		result = c.result
		_, err := callUbi(t, u, MethodUbiSignin,
			qtypes.NewWriter().String("playertwo").String("wrong").Bytes())
		if err == nil {
			t.Errorf("%s was accepted", c.name)
			continue
		}
		var code rmc.Error
		if !errors.As(err, &code) {
			t.Errorf("%s gave %T, want an rmc.Error", c.name, err)
			continue
		}
		if uint32(code) != c.want {
			t.Errorf("%s answered %#08x, want %#08x -- 0x80030064 and 0x80030065 are tolerated, "+
				"and a tolerated error reports success and lets the screen advance",
				c.name, uint32(code), c.want)
		}
	}
}

// The right password signs in and answers with nothing, which is what this
// method's success looks like.
func TestTheRightPasswordSignsIn(t *testing.T) {
	var got string
	u := &UbiAccountManagement{
		Signin: func(_ context.Context, principal uint32, login, password string) (SigninResult, error) {
			got = login + "/" + password
			if principal != 0x10000 {
				t.Errorf("signed in principal %d", principal)
			}
			return SigninOK, nil
		},
	}

	body, err := callUbi(t, u, MethodUbiSignin,
		qtypes.NewWriter().String("playertwo").String("1234567a").Bytes())
	if err != nil {
		t.Fatalf("signing in: %v", err)
	}
	if len(body) != 0 {
		t.Errorf("replied with %d bytes, want none", len(body))
	}
	if got != "playertwo/1234567a" {
		t.Errorf("the handler passed %q to the store", got)
	}
}

// A database we cannot read is our fault, and it must never be reported as a
// wrong password -- that would look like every player forgetting theirs at once.
func TestAFailedLookupIsNotAWrongPassword(t *testing.T) {
	u := &UbiAccountManagement{
		RejectBadPassword: true,
		Signin: func(context.Context, uint32, string, string) (SigninResult, error) {
			return SigninFailed, errors.New("database is on fire")
		},
	}

	// It still refuses, but the call itself must not be the thing that breaks.
	if _, err := callUbi(t, u, MethodUbiSignin,
		qtypes.NewWriter().String("playertwo").String("1234567a").Bytes()); err == nil {
		t.Error("a failed check let the sign-in through while rejecting was on")
	}
}
