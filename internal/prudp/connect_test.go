package prudp

import (
	"bytes"
	"crypto/rc4"
	"encoding/binary"
	"encoding/hex"
	"testing"
)

// capturedConnect is the decrypted CONNECT payload the retail PS3 game sent to
// the secure server, taken from a capture. Splitting these exact bytes into
// named fields is what the Kaitai description has to reproduce.
const capturedConnect = "10000000" + // ticket body length, 16
	"4f5eadd99ccdbbbf147c6126888e9a0b" + // ticket body
	"1c000000" + // sealed length, 28 (12 ciphertext + 16 HMAC)
	"863154798ea31eeb239ef6c9" + // ciphertext
	"e3e945ca6b4bca443816dfdcbcf5b48d" // HMAC

func TestParseConnectPayloadFromCapture(t *testing.T) {
	data, err := hex.DecodeString(capturedConnect)
	if err != nil {
		t.Fatal(err)
	}

	p, err := ParseConnectPayload(data, binary.LittleEndian)
	if err != nil {
		t.Fatalf("ParseConnectPayload: %v", err)
	}

	if len(p.TicketBody) != 16 {
		t.Errorf("ticket body is %d bytes, want 16", len(p.TicketBody))
	}
	if p.SealedLen != 28 {
		t.Errorf("sealed length = %d, want 28", p.SealedLen)
	}
	// The declared length counts the HMAC, so the ciphertext is shorter than
	// the field claims. Getting this wrong shifts every later field.
	if len(p.Ciphertext) != 12 {
		t.Errorf("ciphertext is %d bytes, want 12", len(p.Ciphertext))
	}
	if len(p.HMAC) != 16 {
		t.Errorf("HMAC is %d bytes, want 16", len(p.HMAC))
	}

	// The parts must account for the payload exactly.
	total := 4 + len(p.TicketBody) + 4 + len(p.Ciphertext) + len(p.HMAC)
	if total != len(data) {
		t.Errorf("fields account for %d bytes of %d", total, len(data))
	}
}

// The challenge decrypts to three 32-bit fields. Round-tripping under a known
// key proves the field order, which cannot be read off the capture alone.
func TestConnectChallengeRoundTrip(t *testing.T) {
	key := bytes.Repeat([]byte{0x5A}, 16)

	plain := make([]byte, 12)
	binary.LittleEndian.PutUint32(plain[0:4], 0x00011234)
	binary.LittleEndian.PutUint32(plain[4:8], 0x0000000B)
	binary.LittleEndian.PutUint32(plain[8:12], 0xDEADBEEF)

	cipher, err := rc4.NewCipher(key)
	if err != nil {
		t.Fatal(err)
	}
	sealed := make([]byte, len(plain))
	cipher.XORKeyStream(sealed, plain)

	payload := &ConnectPayload{
		TicketBody: []byte("opaque"),
		SealedLen:  uint32(len(sealed) + hmacLen),
		Ciphertext: sealed,
		HMAC:       make([]byte, hmacLen),
	}

	got, err := payload.Open(key, binary.LittleEndian)
	if err != nil {
		t.Fatalf("Open: %v", err)
	}
	if got.PrincipalID != 0x00011234 {
		t.Errorf("PrincipalID = %#x", got.PrincipalID)
	}
	if got.ConnectionID != 0x0000000B {
		t.Errorf("ConnectionID = %#x", got.ConnectionID)
	}
	if got.Challenge != 0xDEADBEEF {
		t.Errorf("Challenge = %#x", got.Challenge)
	}
	// The server proves it holds the session key by returning challenge+1.
	if got.Answer() != 0xDEADBEF0 {
		t.Errorf("Answer = %#x, want 0xDEADBEF0", got.Answer())
	}
}

func TestEncodeChallengeAnswer(t *testing.T) {
	got := EncodeChallengeAnswer(0xDEADBEF0, binary.LittleEndian)
	want := []byte{0x04, 0x00, 0x00, 0x00, 0xF0, 0xBE, 0xAD, 0xDE}
	if !bytes.Equal(got, want) {
		t.Errorf("EncodeChallengeAnswer = %x, want %x", got, want)
	}
}

func TestParseConnectPayloadRejectsBadLengths(t *testing.T) {
	for name, hexData := range map[string]string{
		"truncated ticket length": "1000",
		"ticket overruns payload": "ff000000aabb",
		"sealed length too small": "00000000" + "01000000",
		"sealed overruns payload": "00000000" + "ff000000" + "aabb",
	} {
		data, err := hex.DecodeString(hexData)
		if err != nil {
			t.Fatalf("%s: %v", name, err)
		}
		if _, err := ParseConnectPayload(data, binary.LittleEndian); err == nil {
			t.Errorf("%s: expected an error", name)
		}
	}
}
