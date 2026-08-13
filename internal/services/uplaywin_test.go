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
		MethodID:  MethodGetRewards,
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
			MethodID:  MethodUnknown11,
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
		MethodID:  MethodUnknown7,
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

// Method 7 is where the overlay learns what the player has already done, and
// so what the unit balance it shows was earned from. The reply has to decode
// exactly, with nothing left over, or the overlay reads the next field off
// whatever bytes follow.
func TestUnknown7ServesTheActionCatalog(t *testing.T) {
	u := NewUplayWin()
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

// An action nobody has completed still exists, so the catalog goes out whole
// even when there is no player to attribute progress to. This is where method 7
// parts company with GetRewards, which reports only what is owned.
func TestUnknown7ServesTheCatalogWithoutAnAccount(t *testing.T) {
	u := NewUplayWin()
	u.Actions = []UplayAction{catalogAction(false)}
	u.ActionLookup = func(context.Context, uint32) ([]UplayAction, error) {
		t.Error("looked up completions for a caller with no identity")
		return nil, nil
	}

	r := qtypes.NewReader(dispatchUnknown7(t, u, nil, "en-US"))
	n, err := r.ListLen()
	if err != nil {
		t.Fatalf("reading the action count: %v", err)
	}
	if n != 1 {
		t.Fatalf("returned %d actions, want 1", n)
	}
	if got := readAction(t, r); got.Platforms[0].Completed {
		t.Error("an unidentified caller was told the action is completed")
	}
}

// A database that cannot be read costs the player their progress marks, not the
// list itself.
func TestUnknown7SurvivesAFailedActionLookup(t *testing.T) {
	u := NewUplayWin()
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
