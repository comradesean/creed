package services

import (
	"bufio"
	"context"
	"encoding/hex"
	"os"
	"testing"

	"github.com/comradesean/acb-server/internal/rmc"
)

// capturedVirginBodies is every distinct SendVirginInformation body in
// runtime/logs, verbatim.
func capturedVirginBodies(t *testing.T) [][]byte {
	t.Helper()
	f, err := os.Open("testdata/virgin_bodies.hex")
	if err != nil {
		t.Fatalf("reading the captured bodies: %v", err)
	}
	defer f.Close()

	var out [][]byte
	sc := bufio.NewScanner(f)
	for sc.Scan() {
		line := sc.Text()
		if line == "" {
			continue
		}
		b, err := hex.DecodeString(line)
		if err != nil {
			t.Fatalf("decoding %q: %v", line, err)
		}
		out = append(out, b)
	}
	if err := sc.Err(); err != nil {
		t.Fatal(err)
	}
	if len(out) == 0 {
		t.Fatal("no captured bodies")
	}
	return out
}

// Every captured report decodes with nothing left over. That is the check that
// the field widths are right: a wrong one would still parse and would not land
// on the end of the body.
func TestVirginDecodesEveryCapturedBody(t *testing.T) {
	for i, body := range capturedVirginBodies(t) {
		if len(body) != 44 {
			t.Errorf("body %d is %d bytes, want 44", i, len(body))
		}
		s, err := decodeVirginSession(body)
		if err != nil {
			t.Fatalf("body %d: %v", i, err)
		}
		// Every capture is one of the two principals that have played here.
		if s.PID != 0x10000 && s.PID != 0x10001 {
			t.Errorf("body %d names principal %#x", i, s.PID)
		}
		if s.Begin == 0 {
			t.Errorf("body %d has no start time", i)
		}
	}
}

// The two phases are what make the row an upsert rather than an append: the
// same session is reported once on open with no end and once on close with the
// outcome.
func TestVirginReportsOpenAndCloseForOneSession(t *testing.T) {
	type phase struct{ open, closed bool }
	seen := map[uint64]*phase{}

	for _, body := range capturedVirginBodies(t) {
		s, err := decodeVirginSession(body)
		if err != nil {
			t.Fatal(err)
		}
		p, ok := seen[s.SessionID]
		if !ok {
			p = &phase{}
			seen[s.SessionID] = p
		}
		if s.End == 0 {
			p.open = true
		} else {
			p.closed = true
		}
	}

	paired := 0
	for _, p := range seen {
		if p.open && p.closed {
			paired++
		}
	}
	if paired == 0 {
		t.Error("no session was reported both open and closed; the upsert has nothing to merge")
	}
}

// A finished match carries its outcome. This is what says the trailing fields
// are a score and a kill count rather than padding.
func TestVirginCarriesAMatchOutcome(t *testing.T) {
	best := VirginSession{}
	for _, body := range capturedVirginBodies(t) {
		s, err := decodeVirginSession(body)
		if err != nil {
			t.Fatal(err)
		}
		if s.Score > best.Score {
			best = s
		}
	}
	if best.Score == 0 {
		t.Fatal("no captured report carries a score")
	}
	if best.End == 0 {
		t.Error("the scoring report has no end time, so it is not a closing report")
	}
	if best.KillNumber == 0 {
		t.Error("the scoring report has no kills")
	}
}

// The report is filed under the session, and the method returns nothing.
func TestVirginIsFiledUnderTheSession(t *testing.T) {
	var got VirginSession
	calls := 0
	v := &Virgin{Record: func(_ context.Context, s VirginSession) error {
		got = s
		calls++
		return nil
	}}

	router := rmc.NewRouter()
	router.Register(v.Service())
	out, err := router.Dispatch(&rmc.Context{Account: &rmc.Account{PID: 0x10001}}, &rmc.Message{
		Protocol: rmc.ProtoVirgin, MethodID: MethodVirginSendInformation,
		IsRequest: true, CallID: 1, Body: capturedVirginBodies(t)[0],
	})
	if err != nil {
		t.Fatalf("Dispatch: %v", err)
	}
	if len(out) != 0 {
		t.Errorf("replied with %d bytes, want none", len(out))
	}
	if calls != 1 {
		t.Fatalf("Record called %d times, want once", calls)
	}
	if got.PID != 0x10001 {
		t.Errorf("filed under %#x, want the session's 0x10001", got.PID)
	}
}
