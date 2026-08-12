package services

import (
	"context"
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
