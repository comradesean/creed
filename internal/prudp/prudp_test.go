package prudp

import (
	"bytes"
	"encoding/binary"
	"testing"
)

// The access key is embedded in the game as the -rvkey argument. Its byte sum
// is what gets mixed into the checksum, so pin the value down: if this is
// wrong, every packet we emit is rejected.
//
// The three non-Brotherhood entries are cross-checks. Other Quazal titles have
// both their access key and their checksum constant publicly known from
// separate sources, and the rule reproduces all of them, which is what gives
// confidence in the derived 0x94 for Brotherhood on PS3 -- a value that has
// never been observed directly.
//
// 0xE3 is a particularly good witness: it appears as a commented-out constant
// in the PC community server, inherited from a Ghost Recon codebase, and falls
// straight out of Ghost Recon's own access key.
func TestChecksumBase(t *testing.T) {
	tests := []struct {
		title     string
		accessKey string
		want      byte
	}{
		{"Assassin's Creed Brotherhood (PS3)", "HgBfd54p", 0x94},
		{"Ghost Recon Online", "8dtRv2oj", 0xE3},
		{"Driver: San Francisco", "w6kAtr3T", 0xC6},
		{"Splinter Cell: Blacklist", "yl4NG7qZ", 0xB0},
		{"empty", "", 0x00},
	}
	for _, tt := range tests {
		if got := ChecksumBase(tt.accessKey); got != tt.want {
			t.Errorf("%s: ChecksumBase(%q) = %#02x, want %#02x", tt.title, tt.accessKey, got, tt.want)
		}
	}
}

// Only the secure stream mixes in the title constant. The duplicated-objects
// stream that carries peer-to-peer gameplay uses a seed of zero, so getting
// this wrong breaks exactly one stream and is easy to misdiagnose.
func TestChecksumSeedIsPerStream(t *testing.T) {
	c := testCodec()

	if got := c.setting(StreamOldRVSec); got != 0x94 {
		t.Errorf("secure stream seed = %#02x, want 0x94", got)
	}
	for _, s := range []StreamType{StreamDO, StreamNAT, StreamRV, StreamRVSecure} {
		if got := c.setting(s); got != 0 {
			t.Errorf("%v seed = %#02x, want 0", s, got)
		}
	}
}

func TestVPortRoundTrip(t *testing.T) {
	for _, v := range []VPort{
		{Type: StreamOldRVSec, Port: 15},
		{Type: StreamOldRVSec, Port: 14},
		{Type: StreamNAT, Port: 1},
		{Type: StreamRelay, Port: 0},
	} {
		if got := DecodeVPort(v.Byte()); got != v {
			t.Errorf("DecodeVPort(%#02x) = %v, want %v", v.Byte(), got, v)
		}
	}
}

// The player connection and the telemetry connection are distinguished only by
// the low nibble, and they keep independent sequence state, so mixing them up
// desynchronises both.
func TestVPortNibbleLayout(t *testing.T) {
	v := DecodeVPort(0x3F)
	if v.Type != StreamOldRVSec || v.Port != 15 {
		t.Errorf("0x3F decoded to %v, want OldRVSec:15", v)
	}
	if v := DecodeVPort(0x3E); v.Port != 14 {
		t.Errorf("0x3E port = %d, want 14", v.Port)
	}
}

func TestFlagsHas(t *testing.T) {
	f := FlagAck | FlagHasSize
	if !f.Has(FlagAck) || !f.Has(FlagHasSize) {
		t.Error("expected ACK and HAS_SIZE to be set")
	}
	if f.Has(FlagReliable) {
		t.Error("RELIABLE should not be set")
	}
	if !f.Has(FlagAck | FlagHasSize) {
		t.Error("Has should accept a combined mask")
	}
}

func testCodec() *Codec { return NewCodec("HgBfd54p", []byte("CD&ML")) }

func TestSynRoundTrip(t *testing.T) {
	c := testCodec()

	want := &Packet{
		Source:              VPort{Type: StreamOldRVSec, Port: 15},
		Dest:                VPort{Type: StreamOldRVSec, Port: 1},
		Type:                TypeSyn,
		Flags:               FlagNeedAck,
		SessionID:           0,
		Signature:           0,
		SequenceID:          0,
		ConnectionSignature: 0x12345678,
	}

	raw, err := c.Encode(want)
	if err != nil {
		t.Fatalf("Encode: %v", err)
	}

	got, err := c.Decode(raw)
	if err != nil {
		t.Fatalf("Decode: %v", err)
	}
	if err := c.VerifyChecksum(got, raw); err != nil {
		t.Errorf("VerifyChecksum: %v", err)
	}
	if got.Size != len(raw) {
		t.Errorf("Size = %d, want %d", got.Size, len(raw))
	}
	if got.ConnectionSignature != want.ConnectionSignature {
		t.Errorf("ConnectionSignature = %#x, want %#x", got.ConnectionSignature, want.ConnectionSignature)
	}
	if got.Type != TypeSyn || got.Flags != FlagNeedAck {
		t.Errorf("type/flags = %v/%v", got.Type, got.Flags)
	}
}

// A DATA packet exercises every optional field at once: the part number, the
// explicit size, encryption and compression.
func TestDataRoundTripEncryptedAndCompressed(t *testing.T) {
	c := testCodec()

	payload := bytes.Repeat([]byte("RMC payload that compresses well. "), 8)
	want := &Packet{
		Source:     VPort{Type: StreamOldRVSec, Port: 15},
		Dest:       VPort{Type: StreamOldRVSec, Port: 1},
		Type:       TypeData,
		Flags:      FlagReliable | FlagNeedAck | FlagHasSize,
		SessionID:  0x42,
		Signature:  0xDEADBEEF,
		SequenceID: 7,
		PartNumber: 0,
		Payload:    payload,
		Compressed: true,
	}

	raw, err := c.Encode(want)
	if err != nil {
		t.Fatalf("Encode: %v", err)
	}

	got, err := c.Decode(raw)
	if err != nil {
		t.Fatalf("Decode: %v", err)
	}
	if err := c.VerifyChecksum(got, raw); err != nil {
		t.Errorf("VerifyChecksum: %v", err)
	}

	// The payload must not be readable on the wire.
	if bytes.Contains(raw, payload[:16]) {
		t.Error("payload appears in plaintext on the wire")
	}

	if err := c.Unseal(got); err != nil {
		t.Fatalf("Unseal: %v", err)
	}
	if !bytes.Equal(got.Payload, payload) {
		t.Errorf("payload round-trip mismatch: got %d bytes, want %d", len(got.Payload), len(payload))
	}
	if !got.Compressed {
		t.Error("Compressed flag lost in round trip")
	}
	if got.SessionID != 0x42 || got.Signature != 0xDEADBEEF || got.SequenceID != 7 {
		t.Errorf("header fields wrong: %+v", got)
	}
}

func TestDataRoundTripUncompressed(t *testing.T) {
	c := testCodec()

	payload := []byte{0x01, 0x02, 0x03, 0x04}
	p := &Packet{
		Source:     VPort{Type: StreamOldRVSec, Port: 15},
		Dest:       VPort{Type: StreamOldRVSec, Port: 1},
		Type:       TypeData,
		Flags:      FlagHasSize,
		Payload:    payload,
		Compressed: false,
	}

	raw, err := c.Encode(p)
	if err != nil {
		t.Fatalf("Encode: %v", err)
	}
	got, err := c.Decode(raw)
	if err != nil {
		t.Fatalf("Decode: %v", err)
	}
	if err := c.Unseal(got); err != nil {
		t.Fatalf("Unseal: %v", err)
	}
	if !bytes.Equal(got.Payload, payload) {
		t.Errorf("payload = %x, want %x", got.Payload, payload)
	}
	if got.Compressed {
		t.Error("payload should not be marked compressed")
	}
}

// SYN packets are never encrypted: no key has been agreed at that point.
func TestSynPayloadNotEncrypted(t *testing.T) {
	c := testCodec()

	payload := []byte("plaintext")
	p := &Packet{
		Source:  VPort{Type: StreamOldRVSec, Port: 15},
		Dest:    VPort{Type: StreamOldRVSec, Port: 1},
		Type:    TypeSyn,
		Flags:   FlagHasSize,
		Payload: payload,
	}

	raw, err := c.Encode(p)
	if err != nil {
		t.Fatalf("Encode: %v", err)
	}
	if !bytes.Contains(raw, payload) {
		t.Error("SYN payload should be sent in the clear")
	}
}

// NAT probes bypass the payload transforms entirely.
func TestNATStreamNotTransformed(t *testing.T) {
	c := testCodec()

	payload := []byte("probe")
	p := &Packet{
		Source:  VPort{Type: StreamNAT, Port: 1},
		Dest:    VPort{Type: StreamNAT, Port: 1},
		Type:    TypeData,
		Flags:   FlagHasSize,
		Payload: payload,
	}

	raw, err := c.Encode(p)
	if err != nil {
		t.Fatalf("Encode: %v", err)
	}
	if !bytes.Contains(raw, payload) {
		t.Error("NAT payload should not be encrypted")
	}
}

// Several packets can share a datagram. Decoding only the first would silently
// drop the rest.
func TestDecodeAllCoalescedPackets(t *testing.T) {
	c := testCodec()

	var datagram []byte
	for i := 0; i < 3; i++ {
		raw, err := c.Encode(&Packet{
			Source:     VPort{Type: StreamOldRVSec, Port: 15},
			Dest:       VPort{Type: StreamOldRVSec, Port: 1},
			Type:       TypeData,
			Flags:      FlagHasSize,
			SequenceID: uint16(i),
			Payload:    []byte{byte(i)},
		})
		if err != nil {
			t.Fatalf("Encode %d: %v", i, err)
		}
		datagram = append(datagram, raw...)
	}

	packets, err := c.DecodeAll(datagram)
	if err != nil {
		t.Fatalf("DecodeAll: %v", err)
	}
	if len(packets) != 3 {
		t.Fatalf("decoded %d packets, want 3", len(packets))
	}
	for i, p := range packets {
		if p.SequenceID != uint16(i) {
			t.Errorf("packet %d SequenceID = %d", i, p.SequenceID)
		}
	}
}

// Without HAS_SIZE the payload is delimited by the checksum byte instead.
func TestPayloadWithoutExplicitSize(t *testing.T) {
	c := testCodec()

	p := &Packet{
		Source:  VPort{Type: StreamOldRVSec, Port: 15},
		Dest:    VPort{Type: StreamOldRVSec, Port: 1},
		Type:    TypeData,
		Payload: []byte{0xAA, 0xBB, 0xCC},
	}
	raw, err := c.Encode(p)
	if err != nil {
		t.Fatalf("Encode: %v", err)
	}

	got, err := c.Decode(raw)
	if err != nil {
		t.Fatalf("Decode: %v", err)
	}
	if err := c.Unseal(got); err != nil {
		t.Fatalf("Unseal: %v", err)
	}
	if !bytes.Equal(got.Payload, p.Payload) {
		t.Errorf("payload = %x, want %x", got.Payload, p.Payload)
	}
}

func TestDecodeRejectsTruncated(t *testing.T) {
	c := testCodec()

	raw, err := c.Encode(&Packet{
		Source: VPort{Type: StreamOldRVSec, Port: 15},
		Dest:   VPort{Type: StreamOldRVSec, Port: 1},
		Type:   TypeSyn,
	})
	if err != nil {
		t.Fatalf("Encode: %v", err)
	}

	for n := 0; n < len(raw); n++ {
		if _, err := c.Decode(raw[:n]); err == nil {
			t.Errorf("Decode succeeded on %d of %d bytes", n, len(raw))
		}
	}
}

func TestChecksumDetectsCorruption(t *testing.T) {
	c := testCodec()

	raw, err := c.Encode(&Packet{
		Source:  VPort{Type: StreamOldRVSec, Port: 15},
		Dest:    VPort{Type: StreamOldRVSec, Port: 1},
		Type:    TypeData,
		Flags:   FlagHasSize,
		Payload: []byte{1, 2, 3, 4, 5},
	})
	if err != nil {
		t.Fatalf("Encode: %v", err)
	}

	corrupt := append([]byte(nil), raw...)
	corrupt[5]++

	p, err := c.Decode(corrupt)
	if err != nil {
		t.Fatalf("Decode: %v", err)
	}
	if err := c.VerifyChecksum(p, corrupt); err == nil {
		t.Error("corrupted packet passed checksum verification")
	}
}

// Folding the word sum down to one byte makes the checksum a sum modulo 255,
// which cannot distinguish a zero byte from 0xFF. This is a property of
// Quazal's algorithm rather than of this implementation, and it is pinned here
// so that a future "fix" to the checksum is recognised as a wire-format change.
func TestChecksumIsBlindToZeroFFSwap(t *testing.T) {
	c := testCodec()

	raw, err := c.Encode(&Packet{
		Source:    VPort{Type: StreamOldRVSec, Port: 15},
		Dest:      VPort{Type: StreamOldRVSec, Port: 1},
		Type:      TypeData,
		Flags:     FlagHasSize,
		Signature: 0, // byte 5 is therefore zero
		Payload:   []byte{1, 2, 3, 4, 5},
	})
	if err != nil {
		t.Fatalf("Encode: %v", err)
	}
	if raw[5] != 0x00 {
		t.Fatalf("precondition: raw[5] = %#02x, want 0", raw[5])
	}

	corrupt := append([]byte(nil), raw...)
	corrupt[5] = 0xFF

	if c.Checksum(corrupt[:len(corrupt)-1]) != c.Checksum(raw[:len(raw)-1]) {
		t.Error("expected the checksum to be blind to a 0x00 -> 0xFF swap")
	}
}

// Endianness of the header fields is settled -- the PS3 build is little
// endian like the PC build, confirmed against a retail capture (see
// CandidateKeys in analyze.go and the gateway's handshake tests) -- but the
// codec must still genuinely honour the setting rather than assuming little
// endian somewhere internally.
func TestByteOrderIsHonoured(t *testing.T) {
	p := &Packet{
		Source:    VPort{Type: StreamOldRVSec, Port: 15},
		Dest:      VPort{Type: StreamOldRVSec, Port: 1},
		Type:      TypeData,
		Flags:     FlagHasSize,
		Signature: 0x11223344,
	}

	le := testCodec()
	le.ByteOrder = binary.LittleEndian
	rawLE, err := le.Encode(p)
	if err != nil {
		t.Fatalf("Encode LE: %v", err)
	}

	be := testCodec()
	be.ByteOrder = binary.BigEndian
	rawBE, err := be.Encode(p)
	if err != nil {
		t.Fatalf("Encode BE: %v", err)
	}

	if bytes.Equal(rawLE[4:8], rawBE[4:8]) {
		t.Error("signature encoded identically under both byte orders")
	}

	got, err := be.Decode(rawBE)
	if err != nil {
		t.Fatalf("Decode BE: %v", err)
	}
	if got.Signature != 0x11223344 {
		t.Errorf("Signature = %#x under big endian", got.Signature)
	}
}

// Traffic must be capturable before the key is known, so decoding cannot
// depend on decryption succeeding.
func TestDecodeWorksWithoutKey(t *testing.T) {
	c := testCodec()
	raw, err := c.Encode(&Packet{
		Source:  VPort{Type: StreamOldRVSec, Port: 15},
		Dest:    VPort{Type: StreamOldRVSec, Port: 1},
		Type:    TypeData,
		Flags:   FlagHasSize,
		Payload: []byte("secret"),
	})
	if err != nil {
		t.Fatalf("Encode: %v", err)
	}

	keyless := &Codec{ByteOrder: binary.LittleEndian, ChecksumBase: ChecksumBase("HgBfd54p")}
	p, err := keyless.Decode(raw)
	if err != nil {
		t.Fatalf("Decode without key: %v", err)
	}
	if len(p.RawPayload) == 0 {
		t.Error("RawPayload should be captured even without a key")
	}
	if err := keyless.Unseal(p); err == nil {
		t.Error("Unseal should fail without a key")
	}
}
