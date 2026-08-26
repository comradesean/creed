package npticket

import (
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/sha1"
	"crypto/sha256"
	"crypto/sha512"
	"crypto/x509"
	"encoding/hex"
	"encoding/pem"
	"hash"
	"io"
	"log/slog"
	"os"
	"testing"
)

// testVerifier is a Verifier in the named mode holding RPCN's published
// signing key, read from testdata. The key is public -- RPCN ships it in its
// repository root as ticket_public.pem -- so keeping a copy here is a fixture,
// not a secret.
func testVerifier(t *testing.T, mode Mode) *Verifier {
	t.Helper()

	v, err := LoadVerifier(mode, "testdata/rpcn_ticket_public.pem")
	if err != nil {
		t.Fatalf("LoadVerifier: %v", err)
	}
	return v
}

// quietLogger discards what Admit reports. The tests below assert on Admit's
// decision, not on its log line.
func quietLogger() *slog.Logger {
	return slog.New(slog.NewTextHandler(io.Discard, nil))
}

func mustParseCaptured(t *testing.T) (*Ticket, []byte) {
	t.Helper()

	raw, err := hex.DecodeString(capturedTicket)
	if err != nil {
		t.Fatalf("fixture is not valid hex: %v", err)
	}
	ticket, err := ParseQuazalTicket(raw)
	if err != nil {
		t.Fatalf("ParseQuazalTicket: %v", err)
	}
	return ticket, raw
}

// TestVerifyCapturedTicket is the experiment this whole feature rests on: a
// real ticket, captured from this project's own session, checks out against
// RPCN's published key.
func TestVerifyCapturedTicket(t *testing.T) {
	ticket, _ := mustParseCaptured(t)

	if ticket.IssuerName != "RPCN" {
		t.Fatalf("issuer = %q, want RPCN -- the fixture is not a signed ticket", ticket.IssuerName)
	}
	if got := testVerifier(t, ModeEnforce).Check(ticket); got != Valid {
		t.Errorf("Check = %v, want valid", got)
	}
}

// TestCapturedTicketDigest records how the digest was determined, rather than
// leaving SHA-224 as an unexplained constant. RPCN's digest is per-instance
// configuration, so the only way to know the public instance's is to try them
// against a real ticket: exactly one works.
func TestCapturedTicketDigest(t *testing.T) {
	ticket, _ := mustParseCaptured(t)

	key, err := ParsePublicKeyPEM(readFile(t, "testdata/rpcn_ticket_public.pem"))
	if err != nil {
		t.Fatalf("ParsePublicKeyPEM: %v", err)
	}

	tests := []struct {
		digest string
		new    func() hash.Hash
		want   bool
	}{
		{"sha1", sha1.New, false},
		{"sha224", sha256.New224, true},
		{"sha256", sha256.New, false},
		{"sha384", sha512.New384, false},
		{"sha512", sha512.New, false},
	}
	for _, tc := range tests {
		t.Run(tc.digest, func(t *testing.T) {
			h := tc.new()
			h.Write(ticket.SignedBytes)
			if got := key.verifyECDSA(h.Sum(nil), ticket.Signature); got != tc.want {
				t.Errorf("verifyECDSA under %s = %v, want %v", tc.digest, got, tc.want)
			}
		})
	}
}

// TestSignedBytesFraming pins down what the signature covers. RPCN signs the
// serialised body blob including its own tag and length header, so the first
// four bytes of the signed message are the 0x3000 tag and the body's length.
func TestSignedBytesFraming(t *testing.T) {
	ticket, raw := mustParseCaptured(t)

	if len(ticket.SignedBytes) < 4 {
		t.Fatalf("SignedBytes is %d bytes", len(ticket.SignedBytes))
	}
	if got := hex.EncodeToString(ticket.SignedBytes[:2]); got != "3000" {
		t.Errorf("signed message starts %s, want the 0x3000 body tag", got)
	}
	declared := int(ticket.SignedBytes[2])<<8 | int(ticket.SignedBytes[3])
	if declared+4 != len(ticket.SignedBytes) {
		t.Errorf("signed message is %d bytes, want %d from its own header", len(ticket.SignedBytes), declared+4)
	}
	// And it is the bytes as they arrived, not a re-serialisation: it has to
	// be a slice of the original buffer.
	if !containsBytes(raw, ticket.SignedBytes) {
		t.Error("SignedBytes is not a run of the ticket as it arrived")
	}
}

func TestVerifyRejectsTamperedTicket(t *testing.T) {
	v := testVerifier(t, ModeEnforce)

	// The account identifier is the field a forger would want to change: it is
	// what an account is keyed on, so everything about the player follows it.
	original, raw := mustParseCaptured(t)
	field := indexOf(raw, mustHex(t, "000200080000000000051b69"))
	if field < 0 {
		t.Fatal("could not find the account identifier field in the fixture")
	}

	tampered := append([]byte(nil), raw...)
	tampered[field+11] ^= 0x01

	ticket, err := ParseQuazalTicket(tampered)
	if err != nil {
		t.Fatalf("ParseQuazalTicket on the tampered ticket: %v", err)
	}
	if ticket.AccountID == original.AccountID {
		t.Fatalf("the tamper did not change the account identifier (%d)", ticket.AccountID)
	}
	if got := v.Check(ticket); got != Invalid {
		t.Errorf("Check on a tampered body = %v, want invalid", got)
	}
	if _, admit := v.Admit(quietLogger(), ticket); admit {
		t.Error("enforce admitted a tampered ticket")
	}
}

func TestVerifyRejectsBadSignatures(t *testing.T) {
	v := testVerifier(t, ModeEnforce)
	good, _ := mustParseCaptured(t)

	tests := []struct {
		name string
		sig  []byte
	}{
		{"empty", nil},
		{"truncated DER", good.Signature[:len(good.Signature)/2]},
		{"garbage", []byte("not a signature at all")},
		{"trailing bytes after the DER", append(append([]byte(nil), good.Signature...), 0x00)},
		{"one bit flipped", flipLast(good.Signature)},
	}
	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			ticket, _ := mustParseCaptured(t)
			ticket.Signature = tc.sig
			if got := v.Check(ticket); got != Invalid {
				t.Errorf("Check = %v, want invalid", got)
			}
		})
	}
}

// TestUnsignedTicketIsNotInvalid is the distinction the feature turns on: a
// ticket the issuer declined to sign claims nothing, where a bad signature
// claims something false. Both are refused under enforce, but they are
// reported differently so an operator can tell an RPCN instance with signing
// switched off from an attack.
func TestUnsignedTicketIsNotInvalid(t *testing.T) {
	ticket := unsignedTicket(t)

	if !ticket.Unsigned() {
		t.Fatalf("issuer = %q, want the empty issuer of an unsigned ticket", ticket.IssuerName)
	}

	tests := []struct {
		mode      Mode
		want      Result
		wantAdmit bool
	}{
		{ModeOff, Unchecked, true},
		{ModeLog, Unsigned, true},
		{ModeEnforce, Unsigned, false},
	}
	for _, tc := range tests {
		t.Run(tc.mode.String(), func(t *testing.T) {
			v := testVerifier(t, tc.mode)
			if got := v.Check(ticket); got != tc.want {
				t.Errorf("Check = %v, want %v", got, tc.want)
			}
			got, admit := v.Admit(quietLogger(), ticket)
			if got != tc.want || admit != tc.wantAdmit {
				t.Errorf("Admit = %v, %v; want %v, %v", got, admit, tc.want, tc.wantAdmit)
			}
		})
	}
}

// TestAdmitByResult covers the rest of the decision table, and in particular
// that a retail ticket -- signed by Sony, whose key nobody here has -- is
// admitted even under enforce. Refusing it would refuse every real console
// rather than every forgery.
func TestAdmitByResult(t *testing.T) {
	valid, _ := mustParseCaptured(t)

	retail, _ := mustParseCaptured(t)
	retail.IssuerName = "np"

	tampered, _ := mustParseCaptured(t)
	tampered.Signature = flipLast(tampered.Signature)

	tests := []struct {
		name      string
		mode      Mode
		ticket    *Ticket
		want      Result
		wantAdmit bool
	}{
		{"off admits a bad signature unchecked", ModeOff, tampered, Unchecked, true},
		{"log reports a bad signature and admits", ModeLog, tampered, Invalid, true},
		{"enforce refuses a bad signature", ModeEnforce, tampered, Invalid, false},
		{"enforce admits a valid signature", ModeEnforce, valid, Valid, true},
		{"enforce admits a retail issuer", ModeEnforce, retail, ForeignIssuer, true},
		{"a nil verifier checks nothing", ModeOff, tampered, Unchecked, true},
	}
	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			v := testVerifier(t, tc.mode)
			got, admit := v.Admit(quietLogger(), tc.ticket)
			if got != tc.want || admit != tc.wantAdmit {
				t.Errorf("Admit = %v, %v; want %v, %v", got, admit, tc.want, tc.wantAdmit)
			}
		})
	}

	var nilVerifier *Verifier
	if got, admit := nilVerifier.Admit(quietLogger(), tampered); got != Unchecked || !admit {
		t.Errorf("a nil verifier gave %v, %v; want unchecked, true", got, admit)
	}
}

func TestParseMode(t *testing.T) {
	tests := []struct {
		raw  string
		want Mode
		ok   bool
	}{
		{"", ModeOff, true},
		{"off", ModeOff, true},
		{"OFF", ModeOff, true},
		{"  log  ", ModeLog, true},
		{"Enforce", ModeEnforce, true},
		{"enforced", ModeOff, false},
		{"on", ModeOff, false},
		{"true", ModeOff, false},
		{"1", ModeOff, false},
	}
	for _, tc := range tests {
		t.Run(tc.raw, func(t *testing.T) {
			got, ok := ParseMode(tc.raw)
			if got != tc.want || ok != tc.ok {
				t.Errorf("ParseMode(%q) = %v, %v; want %v, %v", tc.raw, got, ok, tc.want, tc.ok)
			}
			// The one thing no bad value may ever do is land on the mode that
			// refuses players.
			if !ok && got == ModeEnforce {
				t.Errorf("ParseMode(%q) rejected the value but returned enforce", tc.raw)
			}
		})
	}
}

func TestLoadVerifierRefusesAMissingKey(t *testing.T) {
	tests := []struct {
		name    string
		mode    Mode
		path    string
		wantErr bool
	}{
		{"off needs no key", ModeOff, "testdata/there-is-no-such-file.pem", false},
		{"log needs one", ModeLog, "testdata/there-is-no-such-file.pem", true},
		{"enforce needs one", ModeEnforce, "testdata/there-is-no-such-file.pem", true},
		{"an empty path is not a key", ModeEnforce, "", true},
		{"the real key loads", ModeEnforce, "testdata/rpcn_ticket_public.pem", false},
	}
	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			v, err := LoadVerifier(tc.mode, tc.path)
			if (err != nil) != tc.wantErr {
				t.Fatalf("LoadVerifier = %v, wantErr %v", err, tc.wantErr)
			}
			if err == nil && v.Mode() != tc.mode {
				t.Errorf("mode = %v, want %v", v.Mode(), tc.mode)
			}
		})
	}
}

func TestParsePublicKey(t *testing.T) {
	// A P-256 key: parseable as PKIX, on the wrong curve. This is the mistake
	// an operator makes by pointing the setting at some other key file, and it
	// has to be refused rather than fed to arithmetic that assumes secp224k1.
	p256, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if err != nil {
		t.Fatalf("generating a P-256 key: %v", err)
	}
	p256DER, err := x509.MarshalPKIXPublicKey(&p256.PublicKey)
	if err != nil {
		t.Fatalf("marshalling the P-256 key: %v", err)
	}
	p256PEM := pem.EncodeToMemory(&pem.Block{Type: "PUBLIC KEY", Bytes: p256DER})

	good := readFile(t, "testdata/rpcn_ticket_public.pem")

	tests := []struct {
		name    string
		pem     []byte
		wantErr bool
	}{
		{"RPCN's key", good, false},
		{"a P-256 key", p256PEM, true},
		{"not PEM at all", []byte("hello"), true},
		{"the wrong PEM type", pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: p256DER}), true},
		{"a truncated body", good[:len(good)/2], true},
	}
	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			if _, err := ParsePublicKeyPEM(tc.pem); (err != nil) != tc.wantErr {
				t.Errorf("ParsePublicKeyPEM = %v, wantErr %v", err, tc.wantErr)
			}
		})
	}

	// And the standard library really cannot do this, which is why the hand
	// parser exists. If this ever starts working the hand parser can go.
	block, _ := pem.Decode(good)
	if _, err := x509.ParsePKIXPublicKey(block.Bytes); err == nil {
		t.Error("x509 now parses secp224k1; the hand-rolled parser is no longer needed")
	}
}

// unsignedTicket builds the ticket RPCN emits with signing switched off: four
// zero bytes where the issuer name goes, then 56 zero bytes of signature
// (src/server/client/ticket.rs).
func unsignedTicket(t *testing.T) *Ticket {
	t.Helper()

	signed, _ := mustParseCaptured(t)

	footer := make([]byte, 0, 4+4+4+4+56)
	footer = append(footer, 0x00, 0x08, 0x00, 0x04, 0, 0, 0, 0)
	footer = append(footer, 0x00, 0x08, 0x00, 56)
	footer = append(footer, make([]byte, 56)...)

	body := signed.SignedBytes
	inner := make([]byte, 0, len(body)+4+len(footer))
	inner = append(inner, body...)
	inner = append(inner, 0x30, 0x02, byte(len(footer)>>8), byte(len(footer)))
	inner = append(inner, footer...)

	raw := make([]byte, 0, 8+len(inner))
	raw = append(raw, 0x21, 0x01, 0x00, 0x00)
	raw = append(raw, byte(len(inner)>>24), byte(len(inner)>>16), byte(len(inner)>>8), byte(len(inner)))
	raw = append(raw, inner...)

	ticket, err := Parse(raw)
	if err != nil {
		t.Fatalf("parsing the unsigned ticket: %v", err)
	}
	return ticket
}

func readFile(t *testing.T, path string) []byte {
	t.Helper()

	data, err := os.ReadFile(path)
	if err != nil {
		t.Fatalf("reading %s: %v", path, err)
	}
	return data
}

func mustHex(t *testing.T, s string) []byte {
	t.Helper()

	b, err := hex.DecodeString(s)
	if err != nil {
		t.Fatalf("bad hex %q: %v", s, err)
	}
	return b
}

func flipLast(sig []byte) []byte {
	out := append([]byte(nil), sig...)
	out[len(out)-1] ^= 0x01
	return out
}

func indexOf(haystack, needle []byte) int {
	for i := 0; i+len(needle) <= len(haystack); i++ {
		if string(haystack[i:i+len(needle)]) == string(needle) {
			return i
		}
	}
	return -1
}

func containsBytes(haystack, needle []byte) bool { return indexOf(haystack, needle) >= 0 }

// One setting drives every identity check, so its parser is the only place a
// typo could quietly turn them all off -- or, worse, on.
func TestParseModeIsTheOnlyGate(t *testing.T) {
	for _, tc := range []struct {
		raw  string
		want Mode
		ok   bool
	}{
		{"", ModeOff, true},
		{"off", ModeOff, true},
		{"log", ModeLog, true},
		{"enforce", ModeEnforce, true},
		{" ENFORCE ", ModeEnforce, true},
		{"enforced", ModeOff, false},
		{"on", ModeOff, false},
		{"true", ModeOff, false},
	} {
		got, ok := ParseMode(tc.raw)
		if got != tc.want || ok != tc.ok {
			t.Errorf("ParseMode(%q) = %v, %v; want %v, %v", tc.raw, got, ok, tc.want, tc.ok)
		}
		if !ok && got == ModeEnforce {
			t.Errorf("ParseMode(%q) was rejected and still returned enforce", tc.raw)
		}
	}
}
