package gateway

import (
	"encoding/hex"
	"testing"
	"time"

	"github.com/comradesean/acb-server/internal/prudp"
)

// A reliable packet the client never acknowledges must be sent again. Without
// this a single dropped fragment strands a large transfer: the client holds an
// incomplete message and cannot ask for the missing piece, so it waits until it
// times out and starts over.
func TestUnacknowledgedReliablePacketsAreResent(t *testing.T) {
	h, codec := newTestHandshake()
	h.FragmentDelay = time.Microsecond

	synBytes, _ := hex.DecodeString(realSyn)
	syn, err := codec.Decode(synBytes)
	if err != nil {
		t.Fatal(err)
	}
	rec := &recorder{}
	if err := h.HandlePacket(t.Context(), rec, testPeer(), syn); err != nil {
		t.Fatal(err)
	}

	conn := h.Registry.Get(testPeer())

	// Send a message large enough to fragment.
	body := make([]byte, prudp.MaxRMCPayload*3)
	rec.sent = nil
	if err := h.sendFragments(t.Context(), testLog(), rec, testPeer(), conn, syn, body); err != nil {
		t.Fatalf("sendFragments: %v", err)
	}
	sentFirst := len(rec.sent)
	if sentFirst != 3 {
		t.Fatalf("sent %d fragments, want 3", sentFirst)
	}
	if got := conn.pendingCount(); got != 3 {
		t.Fatalf("%d packets awaiting acknowledgement, want 3", got)
	}

	// Nothing is due immediately.
	if n := resendAt(t, h, rec, time.Now()); n != 0 {
		t.Errorf("resent %d packets before the timeout elapsed", n)
	}

	// Once overdue, every unacknowledged packet goes again.
	if n := resendAt(t, h, rec, time.Now().Add(resendAfter+time.Millisecond)); n != 3 {
		t.Errorf("resent %d packets, want 3", n)
	}
}

// resendAt runs a resend pass as though it were a given time.
func resendAt(t *testing.T, h *Handshake, rec *recorder, now time.Time) int {
	t.Helper()

	rec.sent = nil
	for _, conn := range h.Registry.snapshot() {
		packets, _ := conn.dueForResend(now, 64)
		for _, p := range packets {
			_ = rec.Send(conn.Peer, p)
		}
	}
	return len(rec.sent)
}

// An acknowledgement must retire the packet, or it would be resent forever.
func TestAcknowledgementStopsRetransmission(t *testing.T) {
	h, codec := newTestHandshake()
	h.FragmentDelay = time.Microsecond

	synBytes, _ := hex.DecodeString(realSyn)
	syn, _ := codec.Decode(synBytes)
	rec := &recorder{}
	if err := h.HandlePacket(t.Context(), rec, testPeer(), syn); err != nil {
		t.Fatal(err)
	}
	conn := h.Registry.Get(testPeer())

	rec.sent = nil
	if err := h.sendFragments(t.Context(), testLog(), rec, testPeer(), conn, syn, make([]byte, prudp.MaxRMCPayload*2)); err != nil {
		t.Fatal(err)
	}

	// Acknowledge each fragment the way the client really does: an inbound
	// packet whose source is the client's virtual port and whose destination is
	// ours, which is the mirror of what we sent.
	//
	// Constructing the acknowledgement rather than reusing our own outbound
	// packet matters. An earlier version of this test acknowledged using the
	// outbound packet's destination port, which happens to equal the tracking
	// key, and so passed while the server was reading the wrong field.
	for _, raw := range rec.sent {
		sentPkt, err := codec.Decode(raw)
		if err != nil {
			t.Fatal(err)
		}
		ackRaw, err := codec.Encode(&prudp.Packet{
			Source:     sentPkt.Dest,
			Dest:       sentPkt.Source,
			Type:       prudp.TypeData,
			Flags:      prudp.FlagAck,
			SequenceID: sentPkt.SequenceID,
		})
		if err != nil {
			t.Fatal(err)
		}
		ack, err := codec.Decode(ackRaw)
		if err != nil {
			t.Fatal(err)
		}
		if err := h.HandlePacket(t.Context(), rec, testPeer(), ack); err != nil {
			t.Fatal(err)
		}
	}

	if got := conn.pendingCount(); got != 0 {
		t.Errorf("%d packets still awaiting acknowledgement after all were acked", got)
	}
	if n := resendAt(t, h, rec, time.Now().Add(time.Hour)); n != 0 {
		t.Errorf("resent %d acknowledged packets", n)
	}
}

// A peer that never answers must not be retried forever.
func TestRetransmissionGivesUp(t *testing.T) {
	conn := &Connection{Peer: testPeer()}
	conn.trackReliable(15, 1, []byte{1, 2, 3})

	now := time.Now()
	for i := 0; i < maxResends; i++ {
		now = now.Add(resendAfter + time.Millisecond)
		packets, abandoned := conn.dueForResend(now, 64)
		if len(packets) != 1 || abandoned != 0 {
			t.Fatalf("attempt %d: resent %d, abandoned %d", i, len(packets), abandoned)
		}
	}

	now = now.Add(resendAfter + time.Millisecond)
	packets, abandoned := conn.dueForResend(now, 64)
	if len(packets) != 0 || abandoned != 1 {
		t.Errorf("after %d attempts: resent %d, abandoned %d; want 0 and 1", maxResends, len(packets), abandoned)
	}
	if conn.pendingCount() != 0 {
		t.Error("abandoned packet was not removed")
	}
}

// A client that restarts its session sends a fresh SYN from the same address
// and numbers from one again. If our counters carry over, everything we send
// afterwards is numbered far ahead of what it expects and is discarded, which
// presents as the game hanging on its loading screen.
func TestSynResetsSequenceNumbering(t *testing.T) {
	h, codec := newTestHandshake()
	h.FragmentDelay = time.Microsecond

	synBytes, _ := hex.DecodeString(realSyn)
	syn, err := codec.Decode(synBytes)
	if err != nil {
		t.Fatal(err)
	}

	rec := &recorder{}
	if err := h.HandlePacket(t.Context(), rec, testPeer(), syn); err != nil {
		t.Fatal(err)
	}
	conn := h.Registry.Get(testPeer())

	// Run a transfer so the counters advance and packets are left pending.
	if err := h.sendFragments(t.Context(), testLog(), rec, testPeer(), conn, syn, make([]byte, prudp.MaxRMCPayload*3)); err != nil {
		t.Fatal(err)
	}
	if conn.pendingCount() == 0 {
		t.Fatal("expected packets awaiting acknowledgement")
	}
	if next := conn.NextSequence(15, true); next == 1 {
		t.Fatal("expected the reliable counter to have advanced")
	}

	// The client restarts.
	if err := h.HandlePacket(t.Context(), rec, testPeer(), syn); err != nil {
		t.Fatal(err)
	}

	if got := conn.pendingCount(); got != 0 {
		t.Errorf("%d packets from the previous session survived the reset", got)
	}
	if got := conn.NextSequence(15, true); got != 1 {
		t.Errorf("reliable numbering resumed at %d, want 1", got)
	}
	if got := conn.NextSequence(15, false); got != 1 {
		t.Errorf("unreliable numbering resumed at %d, want 1", got)
	}
}

// The two virtual ports restart independently, so resetting one must not
// disturb the other.
func TestSynResetIsPerVirtualPort(t *testing.T) {
	h, codec := newTestHandshake()

	playerSyn, _ := hex.DecodeString(realSyn)
	trackingSyn, _ := hex.DecodeString(realSynTracking)

	rec := &recorder{}
	for _, raw := range [][]byte{playerSyn, trackingSyn} {
		p, err := codec.Decode(raw)
		if err != nil {
			t.Fatal(err)
		}
		if err := h.HandlePacket(t.Context(), rec, testPeer(), p); err != nil {
			t.Fatal(err)
		}
	}

	conn := h.Registry.Get(testPeer())
	conn.NextSequence(14, true)
	conn.NextSequence(14, true)

	// Restart only the player port.
	p, _ := codec.Decode(playerSyn)
	if err := h.HandlePacket(t.Context(), rec, testPeer(), p); err != nil {
		t.Fatal(err)
	}

	if got := conn.NextSequence(14, true); got != 3 {
		t.Errorf("telemetry numbering was disturbed: resumed at %d, want 3", got)
	}
}
