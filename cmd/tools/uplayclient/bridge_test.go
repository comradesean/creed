package main

import (
	"math/rand"
	"strings"
	"testing"
)

// A reply whose requestID does not match is dropped with no event at all.
//
// If this breaks, the tool reports a hung overlay as a working one, because the
// silent drop is exactly what the player sees as a spinner that never clears.
func TestAMismatchedRequestIDIsDroppedRatherThanFailed(t *testing.T) {
	v := JudgeServiceResponse("BootstrapService123a", "BootstrapService", "200", "<x/>")
	if !v.Dropped || v.Accepted {
		t.Fatalf("dropped = %t, accepted = %t; want dropped", v.Dropped, v.Accepted)
	}
}

// The status is compared against the string "200".
//
// If this breaks, the tool passes a host that hands the movie a number and the
// real overlay would fail every call.
func TestStatusIsComparedAsAString(t *testing.T) {
	if v := JudgeServiceResponse("id", "id", "200", "<x/>"); !v.Accepted {
		t.Fatalf("status \"200\" was not accepted: %s", v.Reason)
	}
	if v := JudgeServiceResponse("id", "id", "OK", "<x/>"); v.Accepted {
		t.Fatalf("status \"OK\" was accepted")
	}
}

// An empty body fails even when the status is right.
//
// If this breaks, a server that answers 200 with nothing looks healthy while the
// overlay shows a bare error.
func TestAnEmptyBodyFailsDespiteA200(t *testing.T) {
	if v := JudgeServiceResponse("id", "id", "200", ""); v.Accepted {
		t.Fatalf("an empty body was accepted")
	}
}

// The generated identifier keeps the service's base and appends digits then a
// letter, which is the shape the host must echo untouched.
//
// If this breaks, the tool stops exercising the echo path the real movie
// depends on.
func TestRequestIDKeepsItsBaseAndEndsInALetter(t *testing.T) {
	rng := rand.New(rand.NewSource(1))
	id := newRequestID("BootstrapService", rng)
	if !strings.HasPrefix(id, "BootstrapService") {
		t.Fatalf("id %q does not start with the service's REQUEST_ID", id)
	}
	last := id[len(id)-1]
	if !strings.ContainsRune(requestIDAlphabet, rune(last)) {
		t.Fatalf("id %q does not end in a letter from the movie's alphabet", id)
	}
	if len(id) <= len("BootstrapService")+1 {
		t.Fatalf("id %q carries no random digits", id)
	}
}
