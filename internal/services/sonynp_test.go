package services

import (
	"testing"

	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

func dispatchSonyNP(t *testing.T, s *SonyNP, account *rmc.Account, method uint32, body []byte) []byte {
	t.Helper()

	router := rmc.NewRouter()
	router.Register(s.Service())

	out, err := router.Dispatch(&rmc.Context{Account: account}, &rmc.Message{
		Protocol:  rmc.ProtoSonyNP,
		MethodID:  method,
		IsRequest: true,
		CallID:    1,
		Body:      body,
	})
	if err != nil {
		t.Fatalf("Dispatch method %d: %v", method, err)
	}
	return out
}

// The two directions have to agree, or a client that resolves a leaderboard row
// to a name and then asks for that name's principal gets a different player
// back than the one the row named.
func TestSonyNPLookupsRoundTrip(t *testing.T) {
	s := &SonyNP{
		Names: func(pid uint32) (string, bool) {
			if pid == 0x10001 {
				return "playerseven", true
			}
			return "", false
		},
		Principals: func(name string) (uint32, bool) {
			if name == "playerseven" {
				return 0x10001, true
			}
			return 0, false
		},
	}

	// principal -> SceNpId
	forward := dispatchSonyNP(t, s, nil, MethodSonyNPLookupSceNpIds,
		qtypes.NewWriter().ListLen(1).U32(0x10001).Bytes())
	fr := qtypes.NewReader(forward)
	n, err := fr.ListLen()
	if err != nil || n != 1 {
		t.Fatalf("forward list = %d, %v", n, err)
	}
	if _, err := fr.U32(); err != nil {
		t.Fatal(err)
	}
	npid, err := fr.QBuffer()
	if err != nil {
		t.Fatal(err)
	}
	if got := onlineIDFrom(npid); got != "playerseven" {
		t.Fatalf("forward name = %q", got)
	}

	// SceNpId -> principal, using the identity the forward call produced
	back := dispatchSonyNP(t, s, nil, MethodSonyNPLookupPrincipalIds,
		qtypes.NewWriter().ListLen(1).QBuffer(npid).Bytes())
	br := qtypes.NewReader(back)
	if n, err = br.ListLen(); err != nil || n != 1 {
		t.Fatalf("reverse list = %d, %v", n, err)
	}
	key, err := br.QBuffer()
	if err != nil {
		t.Fatal(err)
	}
	pid, err := br.U32()
	if err != nil {
		t.Fatal(err)
	}
	if pid != 0x10001 {
		t.Errorf("reverse principal = %#x, want 0x10001", pid)
	}
	// The key must come back byte-for-byte: the client looks the reply up by
	// the identity it sent, so a rebuilt key that differs anywhere never hits.
	if string(key) != string(npid) {
		t.Errorf("key was not echoed verbatim:\n sent %x\n got  %x", npid, key)
	}
	if br.Remaining() != 0 {
		t.Errorf("%d bytes left over", br.Remaining())
	}
}

// A friend who has never played here is left out rather than answered with a
// zero principal, which would name a player that does not exist.
func TestSonyNPOmitsUnknownIdentities(t *testing.T) {
	s := &SonyNP{Principals: func(string) (uint32, bool) { return 0, false }}

	body := qtypes.NewWriter().ListLen(1).QBuffer(sceNpID("a-stranger")).Bytes()
	r := qtypes.NewReader(dispatchSonyNP(t, s, nil, MethodSonyNPLookupPrincipalIds, body))
	n, err := r.ListLen()
	if err != nil {
		t.Fatal(err)
	}
	if n != 0 {
		t.Errorf("resolved %d entries, want none", n)
	}
}

// The caller's own identity resolves from the session even with no registry
// wired, so "where do I rank" is answerable on a bare server.
func TestSonyNPResolvesTheCallerFromTheSession(t *testing.T) {
	s := &SonyNP{}

	body := qtypes.NewWriter().ListLen(1).QBuffer(sceNpID("playerseven")).Bytes()
	r := qtypes.NewReader(dispatchSonyNP(t, s,
		&rmc.Account{PID: 0x10001, Name: "playerseven"}, MethodSonyNPLookupPrincipalIds, body))
	n, err := r.ListLen()
	if err != nil {
		t.Fatal(err)
	}
	if n != 1 {
		t.Fatalf("resolved %d entries, want 1", n)
	}
	if _, err := r.QBuffer(); err != nil {
		t.Fatal(err)
	}
	pid, err := r.U32()
	if err != nil {
		t.Fatal(err)
	}
	if pid != 0x10001 {
		t.Errorf("principal = %#x, want 0x10001", pid)
	}
}

// A 16-byte name fills the field with no terminator; reading past it would
// splice the padding onto the name and resolve nobody.
func TestOnlineIDFromHandlesAFullField(t *testing.T) {
	full := "abcdefghijklmnop" // exactly 16
	if got := onlineIDFrom(sceNpID(full)); got != full {
		t.Errorf("got %q, want %q", got, full)
	}
	if got := onlineIDFrom(sceNpID("short")); got != "short" {
		t.Errorf("got %q, want %q", got, "short")
	}
}
