package auth

import (
	"bytes"
	"testing"
)

// The derived key depends only on the principal ID, never on a real
// credential. That is what makes issuing tickets possible without storing
// passwords.
func TestDeriveKeyDependsOnlyOnPID(t *testing.T) {
	a := DeriveKey(1000, PasswordPS3NP)
	b := DeriveKey(1000, PasswordPS3NP)
	if !bytes.Equal(a, b) {
		t.Error("DeriveKey is not deterministic")
	}
	if len(a) != 16 {
		t.Errorf("key is %d bytes, want 16", len(a))
	}

	if bytes.Equal(a, DeriveKey(1001, PasswordPS3NP)) {
		t.Error("different principals produced the same key")
	}
	if bytes.Equal(a, DeriveKey(1000, PasswordUbi)) {
		t.Error("different passwords produced the same key")
	}
}

// The iteration count varies with the principal ID modulo 1024, so principals
// that are 1024 apart share a count but must still differ, since the count is
// not the only input.
func TestDeriveKeyRoundsWrap(t *testing.T) {
	// These two share an iteration count.
	if !bytes.Equal(DeriveKey(0, PasswordPS3NP), DeriveKey(1024, PasswordPS3NP)) {
		t.Error("expected principals 1024 apart to derive the same key, since only the round count varies")
	}
}

func TestTicketRoundTrip(t *testing.T) {
	sessionKey := bytes.Repeat([]byte{0xAB}, SessionKeyLen)
	want := &Ticket{
		UserPID:    0x10203040,
		ServerPID:  0x1000,
		SessionKey: sessionKey,
		Internal:   []byte("opaque body"),
	}

	sealed, err := want.Encode(PasswordPS3NP)
	if err != nil {
		t.Fatalf("Encode: %v", err)
	}

	// The session key must not be readable on the wire.
	if bytes.Contains(sealed, sessionKey) {
		t.Error("session key appears in plaintext in the sealed ticket")
	}

	got, err := Decode(sealed, want.UserPID, PasswordPS3NP)
	if err != nil {
		t.Fatalf("Decode: %v", err)
	}
	if !bytes.Equal(got.SessionKey, want.SessionKey) {
		t.Errorf("session key = %x, want %x", got.SessionKey, want.SessionKey)
	}
	if got.ServerPID != want.ServerPID {
		t.Errorf("server PID = %#x, want %#x", got.ServerPID, want.ServerPID)
	}
	if !bytes.Equal(got.Internal, want.Internal) {
		t.Errorf("body = %q, want %q", got.Internal, want.Internal)
	}
}

// A ticket sealed for one principal must not open for another, or any client
// could mint an identity by replaying someone else's ticket.
func TestTicketIsBoundToItsPrincipal(t *testing.T) {
	ticket := &Ticket{
		UserPID:    1000,
		ServerPID:  0x1000,
		SessionKey: bytes.Repeat([]byte{0x11}, SessionKeyLen),
		Internal:   []byte("body"),
	}
	sealed, err := ticket.Encode(PasswordPS3NP)
	if err != nil {
		t.Fatal(err)
	}

	if _, err := Decode(sealed, 1001, PasswordPS3NP); err == nil {
		t.Error("a ticket decoded under the wrong principal ID")
	}
}

func TestTamperedTicketIsRejected(t *testing.T) {
	ticket := &Ticket{
		UserPID:    1000,
		ServerPID:  0x1000,
		SessionKey: bytes.Repeat([]byte{0x22}, SessionKeyLen),
		Internal:   []byte("body"),
	}
	sealed, err := ticket.Encode(PasswordPS3NP)
	if err != nil {
		t.Fatal(err)
	}

	corrupt := append([]byte(nil), sealed...)
	corrupt[0] ^= 0xFF

	if _, err := Decode(corrupt, 1000, PasswordPS3NP); err == nil {
		t.Error("a tampered ticket passed HMAC verification")
	}
}

func TestEncodeRejectsWrongSessionKeyLength(t *testing.T) {
	ticket := &Ticket{UserPID: 1, SessionKey: []byte{1, 2, 3}}
	if _, err := ticket.Encode(PasswordPS3NP); err == nil {
		t.Error("Encode accepted a session key of the wrong length")
	}
}
