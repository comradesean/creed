package services

import (
	"context"
	"encoding/hex"
	"errors"
	"testing"

	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

func dispatchGetRewards(t *testing.T, u *UplayWin, account *rmc.Account) []byte {
	t.Helper()

	router := rmc.NewRouter()
	router.Register(u.Service())

	out, err := router.Dispatch(&rmc.Context{Account: account}, &rmc.Message{
		Protocol:  rmc.ProtoUplayWin,
		MethodID:  MethodUplayWinGetRewards,
		IsRequest: true,
		CallID:    28,
	})
	if err != nil {
		t.Fatalf("Dispatch: %v", err)
	}
	return out
}

// A reward bought in the browser overlay reaches the game only through this
// call: the purchase is never handed back in band, so the game re-reads
// ownership here at the next boot. If the lookup is not consulted, everything
// bought over HTTP is invisible in game.
func TestOwnedRewardsAreServedToTheGame(t *testing.T) {
	u := NewUplayWin()
	u.Lookup = func(_ context.Context, principal uint32) ([]UplayReward, error) {
		if principal != 0x10000 {
			t.Errorf("looked up principal %d, want 0x10000", principal)
		}
		return []UplayReward{{
			Code:      "ACBREWARD02",
			Value:     20,
			Platforms: []UplayRewardPlatform{{PlatformCode: "PS3", Purchased: true}},
		}}, nil
	}

	out := dispatchGetRewards(t, u, &rmc.Account{PID: 0x10000})

	r := qtypes.NewReader(out)
	n, err := r.ListLen()
	if err != nil {
		t.Fatalf("reading the reward count: %v", err)
	}
	if n != 1 {
		t.Fatalf("returned %d rewards, want 1", n)
	}

	code, err := r.String()
	if err != nil {
		t.Fatalf("reading the reward code: %v", err)
	}
	// The code is the only field the game takes off this call, after checking
	// the platform and purchased flag beside it.
	if code != "ACBREWARD02" {
		t.Errorf("code = %q, want ACBREWARD02", code)
	}
}

// Method 11 is called before anything else on this protocol, and the overlay
// decodes its reply as exactly one string: a uint16 byte count, then that many
// bytes ending in a NUL. Sending any other encoding leaves the overlay reading
// a length off whatever bytes it finds, so this is the one call whose wire
// shape is not negotiable.
func TestUnknown11AnswersOneString(t *testing.T) {
	cases := []struct {
		value string
		want  string
	}{
		// The empty string still occupies three bytes: a count of one, then the
		// terminator it counts.
		{"", "010000"},
		{"Main", "05004d61696e00"},
	}
	for _, c := range cases {
		u := NewUplayWin()
		u.Unknown11Value = c.value

		router := rmc.NewRouter()
		router.Register(u.Service())
		out, err := router.Dispatch(&rmc.Context{}, &rmc.Message{
			Protocol:  rmc.ProtoUplayWin,
			MethodID:  MethodUplayWinGetUserToken,
			IsRequest: true,
			CallID:    27,
		})
		if err != nil {
			t.Fatalf("%q: Dispatch: %v", c.value, err)
		}
		if got := hex.EncodeToString(out); got != c.want {
			t.Errorf("%q: body = %q, want %q", c.value, got, c.want)
		}
	}
}

// A database that cannot be read must not stop the client's startup: it blocks
// on this call, so an error reply strands it on the loading screen where an
// empty list merely understates what the player owns.
func TestAFailedLookupStillAnswers(t *testing.T) {
	u := NewUplayWin()
	u.Lookup = func(context.Context, uint32) ([]UplayReward, error) {
		return nil, errors.New("database is on fire")
	}

	out := dispatchGetRewards(t, u, &rmc.Account{PID: 0x10000})

	n, err := qtypes.NewReader(out).ListLen()
	if err != nil {
		t.Fatalf("reading the reward count: %v", err)
	}
	if n != 0 {
		t.Errorf("returned %d rewards, want 0", n)
	}
}

func dispatchUnknown7(t *testing.T, u *UplayWin, account *rmc.Account, culture string) []byte {
	t.Helper()

	router := rmc.NewRouter()
	router.Register(u.Service())

	out, err := router.Dispatch(&rmc.Context{Account: account}, &rmc.Message{
		Protocol:  rmc.ProtoUplayWin,
		MethodID:  MethodUplayWinUnknown7,
		IsRequest: true,
		CallID:    29,
		Body:      qtypes.NewWriter().String(culture).Bytes(),
	})
	if err != nil {
		t.Fatalf("Dispatch: %v", err)
	}
	return out
}

// readAction decodes one element the way the overlay's reader at 0x170710
// does, so a change to the encoder that the reader would not survive fails
// here rather than in front of a console.
func readAction(t *testing.T, r *qtypes.Reader) UplayAction {
	t.Helper()

	var a UplayAction
	read := func(dst *string) {
		s, err := r.String()
		if err != nil {
			t.Fatalf("reading a string: %v", err)
		}
		*dst = s
	}

	read(&a.Code)
	read(&a.Name)
	read(&a.Description)
	value, err := r.U32()
	if err != nil {
		t.Fatalf("reading the value: %v", err)
	}
	a.Value = value
	read(&a.GameCode)

	n, err := r.ListLen()
	if err != nil {
		t.Fatalf("reading the platform count: %v", err)
	}
	for range n {
		var p UplayActionPlatform
		read(&p.PlatformCode)
		done, err := r.Bool()
		if err != nil {
			t.Fatalf("reading the completed flag: %v", err)
		}
		p.Completed = done
		read(&p.Unknown)
		a.Platforms = append(a.Platforms, p)
	}
	return a
}

func catalogAction(completed bool) UplayAction {
	return UplayAction{
		Code:        "ACB_ACTION01",
		Name:        "Reach the Animus",
		Description: "Finish the first sequence.",
		Value:       20,
		GameCode:    "ACB",
		Platforms:   []UplayActionPlatform{{PlatformCode: "PS3", Completed: completed}},
	}
}

// Method 7 is the link app's, not the overlay's, and only the length of its
// reply is read: it picks the welcome page's new-account text over the returning
// one. A console that has just registered gets the catalog, so the count is
// non-zero. The reply still has to decode exactly, with nothing left over.
func TestUnknown7ServesTheActionCatalogAfterRegistering(t *testing.T) {
	u := NewUplayWin()
	u.Registrations = &NewRegistrations{}
	u.Registrations.Mark(0x10000)
	u.Actions = []UplayAction{catalogAction(false)}
	u.ActionLookup = func(_ context.Context, principal uint32) ([]UplayAction, error) {
		if principal != 0x10000 {
			t.Errorf("looked up principal %d, want 0x10000", principal)
		}
		return []UplayAction{catalogAction(true)}, nil
	}

	r := qtypes.NewReader(dispatchUnknown7(t, u, &rmc.Account{PID: 0x10000}, "en-US"))
	n, err := r.ListLen()
	if err != nil {
		t.Fatalf("reading the action count: %v", err)
	}
	if n != 1 {
		t.Fatalf("returned %d actions, want 1", n)
	}

	got := readAction(t, r)
	want := catalogAction(true)
	if got.Code != want.Code || got.Name != want.Name || got.Description != want.Description {
		t.Errorf("action = %+v, want %+v", got, want)
	}
	if got.Value != want.Value || got.GameCode != want.GameCode {
		t.Errorf("value/gameCode = %d/%q, want %d/%q", got.Value, got.GameCode, want.Value, want.GameCode)
	}
	if len(got.Platforms) != 1 || got.Platforms[0] != want.Platforms[0] {
		t.Errorf("platforms = %+v, want %+v", got.Platforms, want.Platforms)
	}
	if r.Remaining() != 0 {
		t.Errorf("%d bytes left after the list, want 0", r.Remaining())
	}
}

// A console that signed in rather than registered gets an empty list, which is
// what tells the welcome page to say "Thanks for playing with us" instead of
// congratulating them on an account they have had for weeks.
//
// The count is the entire meaning of this reply, so an empty list is not a
// failure to answer -- it is the answer.
func TestUnknown7IsEmptyForAReturningPlayer(t *testing.T) {
	u := NewUplayWin()
	u.Registrations = &NewRegistrations{} // nothing marked: this console signed in
	u.Actions = []UplayAction{catalogAction(false)}
	u.ActionLookup = func(context.Context, uint32) ([]UplayAction, error) {
		t.Error("looked up completions for a returning player; only the count matters here")
		return nil, nil
	}

	r := qtypes.NewReader(dispatchUnknown7(t, u, &rmc.Account{PID: 0x10000}, "en-US"))
	n, err := r.ListLen()
	if err != nil {
		t.Fatalf("reading the action count: %v", err)
	}
	if n != 0 {
		t.Errorf("returned %d actions, want 0; a non-empty reply claims the account is new", n)
	}
	if r.Remaining() != 0 {
		t.Errorf("%d bytes left after the count, want 0", r.Remaining())
	}
}

// A registration is answered once. The welcome page is shown once, and by the
// next call the player is returning like anybody else.
func TestUnknown7ForgetsARegistrationAfterAnswering(t *testing.T) {
	u := NewUplayWin()
	u.Registrations = &NewRegistrations{}
	u.Registrations.Mark(0x10000)
	u.Actions = []UplayAction{catalogAction(false)}

	first := qtypes.NewReader(dispatchUnknown7(t, u, &rmc.Account{PID: 0x10000}, "en-US"))
	if n, _ := first.ListLen(); n != 1 {
		t.Fatalf("the registering console got %d actions, want 1", n)
	}

	second := qtypes.NewReader(dispatchUnknown7(t, u, &rmc.Account{PID: 0x10000}, "en-US"))
	if n, _ := second.ListLen(); n != 0 {
		t.Errorf("the second call got %d actions, want 0", n)
	}
}

// Before login there is no principal, so there is nothing that could have just
// registered. The call still has to be answered, and empty is the answer.
func TestUnknown7IsEmptyWithoutAnAccount(t *testing.T) {
	u := NewUplayWin()
	u.Registrations = &NewRegistrations{}
	u.Actions = []UplayAction{catalogAction(false)}
	u.ActionLookup = func(context.Context, uint32) ([]UplayAction, error) {
		t.Error("looked up completions for a caller with no identity")
		return nil, nil
	}

	r := qtypes.NewReader(dispatchUnknown7(t, u, nil, "en-US"))
	if n, err := r.ListLen(); err != nil || n != 0 {
		t.Errorf("count = %d (%v), want 0", n, err)
	}
}

// A database that cannot be read costs the registering player their progress
// marks, not the list itself -- which here means not the welcome text either,
// since an empty list would tell them their new account is an old one.
func TestUnknown7SurvivesAFailedActionLookup(t *testing.T) {
	u := NewUplayWin()
	u.Registrations = &NewRegistrations{}
	u.Registrations.Mark(0x10000)
	u.Actions = []UplayAction{catalogAction(false)}
	u.ActionLookup = func(context.Context, uint32) ([]UplayAction, error) {
		return nil, errors.New("database is on fire")
	}

	r := qtypes.NewReader(dispatchUnknown7(t, u, &rmc.Account{PID: 0x10000}, "en-US"))
	n, err := r.ListLen()
	if err != nil {
		t.Fatalf("reading the action count: %v", err)
	}
	if n != 1 {
		t.Fatalf("returned %d actions, want 1", n)
	}
	if got := readAction(t, r); got.Platforms[0].Completed {
		t.Error("a failed lookup reported the action completed")
	}
}

// Without a NewRegistrations nobody can be told apart, so the catalog goes out
// as it always did. That reads as "new account" every time, which is the old
// behaviour and is why the wiring exists.
func TestUnknown7WithoutRegistrationsServesTheCatalog(t *testing.T) {
	u := NewUplayWin()
	u.Actions = []UplayAction{catalogAction(false)}

	r := qtypes.NewReader(dispatchUnknown7(t, u, &rmc.Account{PID: 0x10000}, "en-US"))
	if n, err := r.ListLen(); err != nil || n != 1 {
		t.Errorf("count = %d (%v), want 1", n, err)
	}
}

// Before login there is no principal to look anything up for. The call still
// has to be answered.
func TestRewardsWithoutAnAccount(t *testing.T) {
	u := NewUplayWin()
	u.Lookup = func(context.Context, uint32) ([]UplayReward, error) {
		t.Error("looked up rewards for a caller with no identity")
		return nil, nil
	}

	out := dispatchGetRewards(t, u, nil)

	n, err := qtypes.NewReader(out).ListLen()
	if err != nil {
		t.Fatalf("reading the reward count: %v", err)
	}
	if n != 0 {
		t.Errorf("returned %d rewards, want 0", n)
	}
}

// The game re-announces its whole completed set at every login, so the same
// codes arrive over and over. Recording them must be driven by the report and
// must survive being told twice.
func TestSetActionsCompletedRecordsWhatTheGameReports(t *testing.T) {
	var seen [][]string
	u := NewUplayWin()
	u.Actions = []UplayAction{{Code: "1"}}
	u.CompleteActions = func(_ context.Context, _ *rmc.Account, codes []string) (int, error) {
		seen = append(seen, codes)
		return len(codes), nil
	}

	// The captured body: a list of one code "1", then the culture "en-US".
	body, err := hex.DecodeString("01000000020031000600656e2d555300")
	if err != nil {
		t.Fatal(err)
	}

	router := rmc.NewRouter()
	router.Register(u.Service())
	for i := 0; i < 2; i++ {
		if _, err := router.Dispatch(
			&rmc.Context{Account: &rmc.Account{PID: 0x10000}},
			&rmc.Message{
				Protocol: rmc.ProtoUplayWin, MethodID: MethodUplayWinSetActionsCompleted,
				IsRequest: true, CallID: uint32(i), Body: body,
			}); err != nil {
			t.Fatalf("Dispatch: %v", err)
		}
	}

	if len(seen) != 2 {
		t.Fatalf("recorded %d reports, want 2", len(seen))
	}
	for i, codes := range seen {
		if len(codes) != 1 || codes[0] != "1" {
			t.Errorf("report %d carried %v, want [1]", i, codes)
		}
	}
}

// The captured SetActionCompleted body: the action code the player just
// earned, then the culture. Taken verbatim from the first one this server ever
// saw, on 2026-08-25.
const capturedSetActionCompleted = "020031000600656e2d555300"

// The reply is one action, not a list, and it is answered rather than refused.
// This is the call a player makes at the moment of an unlock; returning an RMC
// error for it is what this server did until the call was finally observed.
func TestSetActionCompletedRecordsAndAnswersWithTheAction(t *testing.T) {
	var got []string
	u := NewUplayWin()
	u.Actions = []UplayAction{{
		Code: "1", Name: "Welcome to the Brotherhood", Value: 20,
		Platforms: []UplayActionPlatform{{PlatformCode: "PS3", Completed: false}},
	}}
	u.CompleteActions = func(_ context.Context, _ *rmc.Account, codes []string) (int, error) {
		got = codes
		return len(codes), nil
	}

	body, err := hex.DecodeString(capturedSetActionCompleted)
	if err != nil {
		t.Fatal(err)
	}

	router := rmc.NewRouter()
	router.Register(u.Service())
	out, err := router.Dispatch(&rmc.Context{Account: &rmc.Account{PID: 0x10000}}, &rmc.Message{
		Protocol: rmc.ProtoUplayWin, MethodID: MethodUplayWinSetActionCompleted,
		IsRequest: true, CallID: 51, Body: body,
	})
	if err != nil {
		t.Fatalf("Dispatch: %v", err)
	}

	if len(got) != 1 || got[0] != "1" {
		t.Errorf("recorded %v, want the single code [1]", got)
	}

	r := qtypes.NewReader(out)
	code, err := r.String()
	if err != nil {
		t.Fatal(err)
	}
	if code != "1" {
		t.Errorf("replied about %q, want the code the client named", code)
	}
	name, _ := r.String()
	if name != "Welcome to the Brotherhood" {
		t.Errorf("name = %q, want the catalogue entry", name)
	}
	if _, err := r.String(); err != nil { // description
		t.Fatal(err)
	}
	value, _ := r.U32()
	if value != 20 {
		t.Errorf("value = %d, want 20", value)
	}
	if _, err := r.String(); err != nil { // gameCode
		t.Fatal(err)
	}
	n, err := r.ListLen()
	if err != nil || n != 1 {
		t.Fatalf("platforms = %d (%v), want 1", n, err)
	}
	if _, err := r.String(); err != nil { // platformCode
		t.Fatal(err)
	}
	done, err := r.Bool()
	if err != nil {
		t.Fatal(err)
	}
	if !done {
		t.Error("the action came back not completed; the client just said it was")
	}
	if _, err := r.String(); err != nil { // specific key
		t.Fatal(err)
	}
	if r.Remaining() != 0 {
		t.Errorf("%d bytes left over -- the reply is one action, not a list", r.Remaining())
	}
}

// A code the catalogue does not carry is still answered. Its action names are
// invented and only the codes are recovered, so an unknown code is more likely
// a gap here than a fault in the client.
func TestSetActionCompletedAnswersAnUnknownCode(t *testing.T) {
	u := NewUplayWin()
	u.Actions = nil

	body, err := hex.DecodeString(capturedSetActionCompleted)
	if err != nil {
		t.Fatal(err)
	}
	router := rmc.NewRouter()
	router.Register(u.Service())
	out, err := router.Dispatch(&rmc.Context{Account: &rmc.Account{PID: 0x10000}}, &rmc.Message{
		Protocol: rmc.ProtoUplayWin, MethodID: MethodUplayWinSetActionCompleted,
		IsRequest: true, CallID: 51, Body: body,
	})
	if err != nil {
		t.Fatalf("Dispatch: %v", err)
	}
	if len(out) == 0 {
		t.Fatal("answered with nothing")
	}
	if code, _ := qtypes.NewReader(out).String(); code != "1" {
		t.Errorf("replied about %q, want the code the client named", code)
	}
}
