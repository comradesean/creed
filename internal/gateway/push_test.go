package gateway

import (
	"context"
	"net"
	"testing"

	"github.com/comradesean/acb-server/internal/prudp"
	"github.com/comradesean/acb-server/internal/rmc"
)

// capturingResponder stands in for the UDP socket, recording what would have
// been sent instead of putting it on the wire.
type capturingResponder struct {
	peer net.Addr
	data []byte
}

func (c *capturingResponder) Send(peer net.Addr, data []byte) error {
	c.peer = peer
	c.data = append([]byte(nil), data...)
	return nil
}

// TestPushRequestToKnownConnection introduces one connection to another the
// way NATTraversalRelay does: PushRequest is given a principal ID rather than
// an address, and the resulting datagram must decode back into the request
// that was asked for, addressed to the right peer.
func TestPushRequestToKnownConnection(t *testing.T) {
	h := NewHandshake(prudp.NewCodec("HgBfd54p", []byte("CD&ML")), nil)

	targetPeer := &net.UDPAddr{IP: net.ParseIP("192.168.1.50"), Port: 4000}
	conn := h.Registry.Get(targetPeer)
	conn.identify(65537, "mgnomad2")
	conn.rememberPlayerRoute(prudp.VPort{Type: prudp.StreamOldRVSec, Port: 15}, 0xea)

	r := &capturingResponder{}
	body := []byte("prudp:/address=192.168.1.100;port=3658;PID=65536")

	connected, err := h.PushRequest(context.Background(), r, 65537, rmc.ProtoNATTraversalRelay, MethodInitiateProbeForTest, body)
	if err != nil {
		t.Fatalf("PushRequest: %v", err)
	}
	if !connected {
		t.Fatal("PushRequest reported the target as not connected")
	}
	if r.peer != targetPeer {
		t.Fatalf("sent to %v, want %v", r.peer, targetPeer)
	}

	packets, err := h.Codec.DecodeAll(r.data)
	if err != nil {
		t.Fatalf("decoding the pushed datagram: %v", err)
	}
	if len(packets) != 1 {
		t.Fatalf("decoded %d packets, want 1", len(packets))
	}
	p := packets[0]
	if p.Dest != (prudp.VPort{Type: prudp.StreamOldRVSec, Port: 15}) {
		t.Errorf("dest vport = %v, want OldRVSec:15 (the target's remembered vport)", p.Dest)
	}
	if p.Source != serverVPort {
		t.Errorf("source vport = %v, want %v (this server's own identity)", p.Source, serverVPort)
	}
	if p.SessionID != 0xea {
		t.Errorf("session ID = %#x, want 0xea (the target's remembered player session)", p.SessionID)
	}
	if p.Flags&prudp.FlagReliable != 0 {
		t.Error("pushed datagram is marked RELIABLE, but ref/acb-rdv's SendRequest sends this unreliable " +
			"(FLAG_NEED_ACK only) -- RELIABLE draws the sequence number from the wrong substream")
	}
	if err := h.Codec.Unseal(p); err != nil {
		t.Fatalf("unsealing the pushed payload: %v", err)
	}

	msg, err := rmc.NewCodec(h.Codec.ByteOrder).Decode(p.Payload)
	if err != nil {
		t.Fatalf("decoding RMC message: %v", err)
	}
	if !msg.IsRequest {
		t.Error("pushed message is not marked as a request")
	}
	if msg.Protocol != rmc.ProtoNATTraversalRelay {
		t.Errorf("protocol = %v, want NATTraversalRelay", msg.Protocol)
	}
	if msg.MethodID != MethodInitiateProbeForTest {
		t.Errorf("method = %d, want %d", msg.MethodID, MethodInitiateProbeForTest)
	}
	if string(msg.Body) != string(body) {
		t.Errorf("body = %q, want %q", msg.Body, body)
	}
}

// MethodInitiateProbeForTest mirrors services.MethodInitiateProbe (2) without
// importing the services package, which would be a cycle (services already
// imports nothing from gateway, but gateway's own tests staying free of that
// dependency keeps this package's test boundary the same as its build one).
const MethodInitiateProbeForTest = 2

// TestPushRequestToUnknownPrincipal reports "not connected" rather than an
// error when nobody is connected as the target principal at all -- the
// ordinary case for a session peer who has since logged off.
func TestPushRequestToUnknownPrincipal(t *testing.T) {
	h := NewHandshake(prudp.NewCodec("HgBfd54p", []byte("CD&ML")), nil)

	connected, err := h.PushRequest(context.Background(), &capturingResponder{}, 999999, rmc.ProtoNATTraversalRelay, MethodInitiateProbeForTest, nil)
	if err != nil {
		t.Fatalf("PushRequest: %v", err)
	}
	if connected {
		t.Fatal("PushRequest reported a principal nobody is connected as as connected")
	}
}

// TestPushRequestBeforeAnyTrafficSeen reports an error rather than silently
// sending to a fabricated virtual port when the target has never made an RMC
// call of its own -- PushRequest has no way to know their vport otherwise.
func TestPushRequestBeforeAnyTrafficSeen(t *testing.T) {
	h := NewHandshake(prudp.NewCodec("HgBfd54p", []byte("CD&ML")), nil)

	peer := &net.UDPAddr{IP: net.ParseIP("192.168.1.51"), Port: 4001}
	conn := h.Registry.Get(peer)
	conn.identify(65538, "someone")
	// No rememberPlayerRoute call: this connection's player substream has
	// never SYN'd.

	_, err := h.PushRequest(context.Background(), &capturingResponder{}, 65538, rmc.ProtoNATTraversalRelay, MethodInitiateProbeForTest, nil)
	if err == nil {
		t.Fatal("PushRequest succeeded with no known virtual port for the target")
	}
}
