package gateway

import (
	"bytes"
	"encoding/hex"
	"testing"
	"time"

	"github.com/comradesean/acb-server/internal/prudp"
)

// A large response is split across many packets, and the client reassembles
// them by sequence number on the reliable substream. Sending fragments with
// numbers drawn from the unreliable counter leaves the client waiting forever,
// which presents as the game hanging on a loading screen.
func TestFragmentedResponseUsesTheReliableSubstream(t *testing.T) {
	h, codec := newTestHandshake()

	// Establish the connection so the response has a signature to quote.
	synBytes, err := hex.DecodeString(realSyn)
	if err != nil {
		t.Fatal(err)
	}
	syn, err := codec.Decode(synBytes)
	if err != nil {
		t.Fatal(err)
	}
	rec := &recorder{}
	if err := h.HandlePacket(t.Context(), rec, testPeer(), syn); err != nil {
		t.Fatal(err)
	}

	conn := h.Registry.Get(testPeer())

	// A small response first, which goes out unreliably.
	small := bytes.Repeat([]byte{0xAA}, 32)
	rec.sent = nil
	if err := h.sendRMC(t.Context(), testLog(), rec, testPeer(), conn, syn, small); err != nil {
		t.Fatalf("sendRMC small: %v", err)
	}
	if len(rec.sent) != 1 {
		t.Fatalf("small response used %d packets, want 1", len(rec.sent))
	}
	first, err := codec.Decode(rec.sent[0])
	if err != nil {
		t.Fatal(err)
	}
	if first.Flags.Has(prudp.FlagReliable) {
		t.Error("a response that fits should not be marked reliable")
	}

	// Now one that must be fragmented.
	large := bytes.Repeat([]byte{0xBB}, prudp.MaxRMCPayload*3+17)
	rec.sent = nil
	// Call the fragment path directly: sendRMC hands it to a goroutine so the
	// receive loop is not blocked by pacing.
	h.FragmentDelay = time.Microsecond
	if err := h.sendFragments(t.Context(), testLog(), rec, testPeer(), conn, syn, large); err != nil {
		t.Fatalf("sendFragments: %v", err)
	}
	if len(rec.sent) != 4 {
		t.Fatalf("large response used %d packets, want 4", len(rec.sent))
	}

	var (
		reassembled []byte
		seqs        []uint16
		parts       []uint8
	)
	for i, raw := range rec.sent {
		p, err := codec.Decode(raw)
		if err != nil {
			t.Fatalf("fragment %d: %v", i, err)
		}
		if !p.Flags.Has(prudp.FlagReliable) {
			t.Errorf("fragment %d is not marked reliable", i)
		}
		if err := codec.Unseal(p); err != nil {
			t.Fatalf("fragment %d: unseal: %v", i, err)
		}
		reassembled = append(reassembled, p.Payload...)
		seqs = append(seqs, p.SequenceID)
		parts = append(parts, p.PartNumber)
	}

	if !bytes.Equal(reassembled, large) {
		t.Errorf("reassembled %d bytes, want %d", len(reassembled), len(large))
	}

	// Fragments count from one; the final one is zero to mark the end.
	want := []uint8{1, 2, 3, 0}
	for i := range want {
		if parts[i] != want[i] {
			t.Errorf("part numbers = %v, want %v", parts, want)
			break
		}
	}

	// The reliable numbering must start at one and be contiguous, independent
	// of the unreliable packet sent earlier.
	if seqs[0] != 1 {
		t.Errorf("reliable sequence starts at %d, want 1", seqs[0])
	}
	for i := 1; i < len(seqs); i++ {
		if seqs[i] != seqs[i-1]+1 {
			t.Errorf("reliable sequence is not contiguous: %v", seqs)
			break
		}
	}
}

// The two substreams and the virtual ports must not share counters. Ports 14
// and 15 are the ones every capture shows, but they are per-boot choices
// rather than roles (see rememberPlayerRoute), so the counters key off the
// observed port number itself -- a third port value gets its own counters too,
// where the old fixed four-slot scheme silently merged it with port 15's.
func TestSequenceCountersAreIndependent(t *testing.T) {
	c := &Connection{}

	for i := uint16(1); i <= 3; i++ {
		if got := c.NextSequence(15, false); got != i {
			t.Errorf("port 15 unreliable %d = %d", i, got)
		}
	}
	// Each of the other spaces must still be at one.
	for _, tc := range []struct {
		vport    uint8
		reliable bool
		name     string
	}{
		{15, true, "port 15 reliable"},
		{14, false, "port 14 unreliable"},
		{14, true, "port 14 reliable"},
		{13, false, "port 13 unreliable"},
		{13, true, "port 13 reliable"},
	} {
		if got := c.NextSequence(tc.vport, tc.reliable); got != 1 {
			t.Errorf("%s started at %d, want 1", tc.name, got)
		}
	}
}
