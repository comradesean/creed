package services

import (
	"context"
	"errors"
	"testing"

	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

func dispatchPrivileges(t *testing.T, p *Privileges, account *rmc.Account) []byte {
	t.Helper()

	router := rmc.NewRouter()
	router.Register(p.Service())

	out, err := router.Dispatch(&rmc.Context{Account: account}, &rmc.Message{
		Protocol:  rmc.ProtoPrivileges,
		MethodID:  MethodGetPrivileges,
		IsRequest: true,
		CallID:    27,
	})
	if err != nil {
		t.Fatalf("Dispatch: %v", err)
	}
	return out
}

// A privilege is only the player's if it was recorded against their principal.
// Answering with the whole catalogue instead would hand every account the
// online pass and every piece of downloadable content, which is the behaviour
// this table exists to replace.
func TestOnlyGrantedPrivilegesAreServed(t *testing.T) {
	p := NewPrivileges()
	p.Lookup = func(_ context.Context, principal uint32) ([]uint32, error) {
		if principal != 0x10000 {
			t.Errorf("looked up principal %d, want 0x10000", principal)
		}
		return []uint32{1, 1004}, nil
	}

	r := qtypes.NewReader(dispatchPrivileges(t, p, &rmc.Account{PID: 0x10000}))

	n, err := r.ListLen()
	if err != nil {
		t.Fatalf("reading the privilege count: %v", err)
	}
	if n != 2 {
		t.Fatalf("returned %d privileges, want 2", n)
	}

	// Each entry carries its identifier twice, once as the collection key and
	// once inside the value, then the description.
	for _, want := range []uint32{1, 1004} {
		key, err := r.U32()
		if err != nil {
			t.Fatalf("reading the key: %v", err)
		}
		id, err := r.U32()
		if err != nil {
			t.Fatalf("reading the identifier: %v", err)
		}
		if key != want || id != want {
			t.Errorf("entry = key %d, id %d, want both %d", key, id, want)
		}
		if _, err := r.String(); err != nil {
			t.Fatalf("reading the description: %v", err)
		}
	}
}

// Without a player database nothing has been granted to anybody, and saying so
// is what makes the omission visible. Falling back to the full catalogue would
// hide a misconfigured server behind a game that looks correct.
func TestPrivilegesWithoutALookup(t *testing.T) {
	n, err := qtypes.NewReader(dispatchPrivileges(t, NewPrivileges(), &rmc.Account{PID: 0x10000})).ListLen()
	if err != nil {
		t.Fatalf("reading the privilege count: %v", err)
	}
	if n != 0 {
		t.Errorf("returned %d privileges, want 0", n)
	}
}

// A database that cannot be read must not stop the client: it blocks on this
// call during the lobby bring-up, so an error reply strands it where an empty
// list merely understates what the player owns.
func TestAFailedPrivilegeLookupStillAnswers(t *testing.T) {
	p := NewPrivileges()
	p.Lookup = func(context.Context, uint32) ([]uint32, error) {
		return nil, errors.New("database is on fire")
	}

	n, err := qtypes.NewReader(dispatchPrivileges(t, p, &rmc.Account{PID: 0x10000})).ListLen()
	if err != nil {
		t.Fatalf("reading the privilege count: %v", err)
	}
	if n != 0 {
		t.Errorf("returned %d privileges, want 0", n)
	}
}

// Before login there is no principal to look anything up for, and the call
// still has to be answered.
func TestPrivilegesWithoutAnAccount(t *testing.T) {
	p := NewPrivileges()
	p.Lookup = func(context.Context, uint32) ([]uint32, error) {
		t.Error("looked up privileges for a caller with no identity")
		return nil, nil
	}

	if _, err := qtypes.NewReader(dispatchPrivileges(t, p, nil)).ListLen(); err != nil {
		t.Fatalf("reading the privilege count: %v", err)
	}
}
