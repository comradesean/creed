package rmc

import (
	"bytes"
	"encoding/binary"
	"testing"
)

func testCodec() *Codec { return NewCodec(binary.LittleEndian) }

func TestRequestRoundTrip(t *testing.T) {
	c := testCodec()

	body := []byte{0xDE, 0xAD, 0xBE, 0xEF}
	raw := c.EncodeRequest(ProtoAuthentication, 42, 3, body)

	got, err := c.Decode(raw)
	if err != nil {
		t.Fatalf("Decode: %v", err)
	}
	if !got.IsRequest {
		t.Error("IsRequest = false, want true")
	}
	if got.Protocol != ProtoAuthentication {
		t.Errorf("Protocol = %v, want Authentication", got.Protocol)
	}
	if got.CallID != 42 || got.MethodID != 3 {
		t.Errorf("callID/methodID = %d/%d, want 42/3", got.CallID, got.MethodID)
	}
	if !bytes.Equal(got.Body, body) {
		t.Errorf("Body = %x, want %x", got.Body, body)
	}
}

func TestSuccessResponseRoundTrip(t *testing.T) {
	c := testCodec()

	req := &Message{Protocol: ProtoGameSession, CallID: 7, MethodID: 1, IsRequest: true}
	body := []byte{1, 2, 3}
	raw := c.EncodeResponse(req, body)

	got, err := c.Decode(raw)
	if err != nil {
		t.Fatalf("Decode: %v", err)
	}
	if got.IsRequest {
		t.Error("IsRequest = true, want false")
	}
	if !got.Success {
		t.Error("Success = false, want true")
	}
	if got.Protocol != ProtoGameSession {
		t.Errorf("Protocol = %v", got.Protocol)
	}
	// The 0x8000 bit marks the response and must not leak into the method ID.
	if got.MethodID != 1 {
		t.Errorf("MethodID = %d, want 1 (0x8000 bit should be stripped)", got.MethodID)
	}
	if got.CallID != 7 {
		t.Errorf("CallID = %d, want 7", got.CallID)
	}
	if !bytes.Equal(got.Body, body) {
		t.Errorf("Body = %x, want %x", got.Body, body)
	}
}

// The client matches a response to its pending call by call ID, so an error
// reply must still carry it or the call hangs until it times out.
func TestErrorResponseCarriesCallID(t *testing.T) {
	c := testCodec()

	req := &Message{Protocol: ProtoAuthentication, CallID: 99, MethodID: 2, IsRequest: true}
	raw := c.EncodeError(req, ErrRendezVousInvalidPassword)

	got, err := c.Decode(raw)
	if err != nil {
		t.Fatalf("Decode: %v", err)
	}
	if got.Success {
		t.Error("Success = true, want false")
	}
	if got.ErrorCode != ErrRendezVousInvalidPassword {
		t.Errorf("ErrorCode = %#08x, want %#08x", got.ErrorCode, ErrRendezVousInvalidPassword)
	}
	if got.CallID != 99 {
		t.Errorf("CallID = %d, want 99", got.CallID)
	}
}

// Protocol IDs of 0x7F and above do not fit in the seven bits available in the
// protocol byte and must escape to a 16-bit field. The game-specific services
// live in exactly that range.
func TestExtendedProtocolIDs(t *testing.T) {
	c := testCodec()

	for _, proto := range []ProtocolID{
		ProtoUplayWin,            // 0x78, still fits in seven bits
		ProtoACBProxyGameProfile, // 0x79
		ProtoShopRenting,         // 0x7A
		0x7F,                     // the escape value itself
		0x1234,                   // genuinely wide
	} {
		raw := c.EncodeRequest(proto, 1, 1, nil)
		got, err := c.Decode(raw)
		if err != nil {
			t.Fatalf("Decode(%v): %v", proto, err)
		}
		if got.Protocol != proto {
			t.Errorf("Protocol = %#x, want %#x", got.Protocol, proto)
		}
		if !got.IsRequest {
			t.Errorf("%v: IsRequest lost when escaping", proto)
		}
	}
}

// Protocols below the escape value must stay in the compact one-byte form;
// widening them would change the bytes on the wire.
func TestSmallProtocolsUseSingleByte(t *testing.T) {
	c := testCodec()

	raw := c.EncodeRequest(ProtoAuthentication, 1, 1, nil)
	// 4 bytes of length prefix, then the protocol byte.
	if raw[4] != byte(ProtoAuthentication)|0x80 {
		t.Errorf("protocol byte = %#02x, want %#02x", raw[4], byte(ProtoAuthentication)|0x80)
	}
	if len(raw) != 4+1+8 {
		t.Errorf("encoded length = %d, want %d", len(raw), 4+1+8)
	}
}

func TestSizePrefixIsValidated(t *testing.T) {
	c := testCodec()

	raw := c.EncodeRequest(ProtoAuthentication, 1, 1, []byte{1, 2, 3})

	truncated := raw[:len(raw)-1]
	if _, err := c.Decode(truncated); err == nil {
		t.Error("Decode accepted a buffer shorter than its length prefix")
	}

	extended := append(append([]byte(nil), raw...), 0xFF)
	if _, err := c.Decode(extended); err == nil {
		t.Error("Decode accepted a buffer longer than its length prefix")
	}
}

func TestDecodeRejectsTruncated(t *testing.T) {
	c := testCodec()

	raw := c.EncodeRequest(ProtoAuthentication, 1, 1, nil)
	for n := 0; n < len(raw); n++ {
		if _, err := c.Decode(raw[:n]); err == nil {
			t.Errorf("Decode succeeded on %d of %d bytes", n, len(raw))
		}
	}
}

func TestIsError(t *testing.T) {
	if IsError(ResultSuccess) {
		t.Error("ResultSuccess should not be an error")
	}
	if !IsError(ErrGameSessionNoPublicSlotLeft) {
		t.Error("0x8xxxxxxx codes should be errors")
	}
}

func TestProtocolNames(t *testing.T) {
	if got := ProtoACBProxyGameProfile.String(); got != "ACBProxyGameProfile" {
		t.Errorf("0x79 = %q", got)
	}
	if got := ProtocolID(0x99).String(); got != "Protocol(0x99)" {
		t.Errorf("unknown protocol = %q", got)
	}
}
