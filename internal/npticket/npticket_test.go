package npticket

import (
	"encoding/hex"
	"testing"
	"time"
)

// capturedTicket is the SonyNPTicket structure the retail game presented to the
// secure server, taken verbatim from a capture. It was issued by RPCN, RPCS3's
// replacement for PlayStation Network.
//
// It contains a real account's identifiers. They are not secrets -- the online
// ID is visible to every other player -- but it is worth knowing they are here
// if this repository is ever published.
const capturedTicket = "" +
	"05010000ff000000ff0021010000000000f7300000a400080014313238383838" +
	"00000000000000000000000000000001000400000100000700080000019ff2a5" +
	"24dc000700080000019ff2b2e07c000200080000000000051b6900040020636f" +
	"6d726164657365616e0000000000000000000000000000000000000000000008" +
	"00046272000000040004756e0000000800185550303030312d424c5553333035" +
	"33375f30300000000000000100040000000000000000000000003002004b0008" +
	"00045250434e0008003f303d021c77f9359ffb275f5df50ae85116dc0a2ba3e4" +
	"d82f5c5c224a78e43230021d00e12dfe7aa2077360f8d40d7c2de6b976bd73d8" +
	"65639adba2aec1fee3"

func TestParseCapturedTicket(t *testing.T) {
	raw, err := hex.DecodeString(capturedTicket)
	if err != nil {
		t.Fatalf("fixture is not valid hex: %v", err)
	}

	ticket, err := ParseQuazalTicket(raw)
	if err != nil {
		t.Fatalf("ParseQuazalTicket: %v", err)
	}

	if ticket.Version != 0x21010000 {
		t.Errorf("version = %#08x, want 0x21010000", ticket.Version)
	}

	// The online ID is the player's visible name and must match what the
	// client sent in its login call.
	if ticket.OnlineID != "comradesean" {
		t.Errorf("OnlineID = %q, want %q", ticket.OnlineID, "comradesean")
	}

	// The service ID confirms the ticket was issued for this title rather than
	// replayed from another game.
	if ticket.ServiceID != "UP0001-BLUS30537_00" {
		t.Errorf("ServiceID = %q", ticket.ServiceID)
	}
	if ticket.Region != "br" {
		t.Errorf("Region = %q, want %q", ticket.Region, "br")
	}
	if ticket.Domain != "un" {
		t.Errorf("Domain = %q, want %q", ticket.Domain, "un")
	}

	// The numeric account ID never changes, unlike the online ID, so it is the
	// right key for an account.
	if ticket.AccountID == 0 {
		t.Error("AccountID is zero")
	}
	if ticket.Status != 0 {
		t.Errorf("Status = %d, want 0 for a healthy account", ticket.Status)
	}

	// Validity is a fifteen minute window.
	if ticket.IssuedAt.IsZero() || ticket.ExpiresAt.IsZero() {
		t.Fatalf("timestamps not decoded: issued %v, expires %v", ticket.IssuedAt, ticket.ExpiresAt)
	}
	if window := ticket.ExpiresAt.Sub(ticket.IssuedAt); window != 15*time.Minute {
		t.Errorf("validity window = %v, want 15m", window)
	}

	// RPCN tickets are unverifiable by design: anyone can mint one, so the
	// server must not treat the signature as proof of anything.
	if ticket.IssuerName != "RPCN" {
		t.Errorf("IssuerName = %q, want %q", ticket.IssuerName, "RPCN")
	}
	if !ticket.FromRPCN() {
		t.Error("FromRPCN should be true for an RPCN-issued ticket")
	}
	if len(ticket.Signature) == 0 {
		t.Error("signature not captured")
	}
}

func TestParseRejectsMalformed(t *testing.T) {
	raw, err := hex.DecodeString(capturedTicket)
	if err != nil {
		t.Fatal(err)
	}

	// Truncation at any point must be reported rather than producing a
	// half-decoded ticket, since the fields are positional and a short read
	// would silently shift every value after it.
	for _, n := range []int{0, 4, 9, 20, len(raw) - 1} {
		if _, err := ParseQuazalTicket(raw[:n]); err == nil {
			t.Errorf("ParseQuazalTicket accepted %d of %d bytes", n, len(raw))
		}
	}
}

func TestExpiry(t *testing.T) {
	raw, _ := hex.DecodeString(capturedTicket)
	ticket, err := ParseQuazalTicket(raw)
	if err != nil {
		t.Fatal(err)
	}

	if ticket.Expired(ticket.IssuedAt.Add(time.Minute)) {
		t.Error("ticket reported expired inside its window")
	}
	if !ticket.Expired(ticket.ExpiresAt.Add(time.Minute)) {
		t.Error("ticket reported valid after its expiry")
	}
}
