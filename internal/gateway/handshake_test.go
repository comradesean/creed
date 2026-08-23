package gateway

import (
	"crypto/rc4"
	"encoding/binary"
	"encoding/hex"
	"io"
	"log/slog"
	"net"
	"testing"

	"github.com/comradesean/acb-server/internal/prudp"
	"github.com/comradesean/acb-server/internal/rmc"
)

// realSyn is the first datagram Assassin's Creed Brotherhood on PS3 actually
// sent us, taken verbatim from a capture. Using the real bytes rather than a
// synthetic packet keeps the test honest about what the client does: it opens
// with a zero connection signature, no payload, and NEED_ACK set.
const realSyn = "3f3120000000000000000000000024"

// realSynTracking is the same, from the telemetry virtual port.
const realSynTracking = "3e3120000000000000000000000023"

type recorder struct {
	sent [][]byte
}

func (r *recorder) Send(_ net.Addr, data []byte) error {
	r.sent = append(r.sent, append([]byte(nil), data...))
	return nil
}

func testPeer() net.Addr {
	return &net.UDPAddr{IP: net.IPv4(127, 0, 0, 1), Port: 3659}
}

func newTestHandshake() (*Handshake, *prudp.Codec) {
	codec := prudp.NewCodec("HgBfd54p", []byte("CD&ML"))
	return NewHandshake(codec, testLog()), codec
}

// testLog discards log output. The tests assert on packets, not on lines, and
// a real handler would bury the failure message when one of them fails.
func testLog() *slog.Logger {
	return slog.New(slog.NewTextHandler(io.Discard, &slog.HandlerOptions{Level: slog.LevelError}))
}

// The client retried its SYN 125 times and gave up because nothing answered.
// This is the packet that unblocks the entire connection.
func TestSynIsAnswered(t *testing.T) {
	data, err := hex.DecodeString(realSyn)
	if err != nil {
		t.Fatal(err)
	}

	h, codec := newTestHandshake()

	// The captured checksum must validate, otherwise the rest is meaningless.
	p, err := codec.Decode(data)
	if err != nil {
		t.Fatalf("Decode: %v", err)
	}
	if err := codec.VerifyChecksum(p, data); err != nil {
		t.Fatalf("the real client's SYN failed our checksum: %v", err)
	}

	rec := &recorder{}
	if err := h.HandlePacket(t.Context(), rec, testPeer(), p); err != nil {
		t.Fatalf("HandlePacket: %v", err)
	}
	if len(rec.sent) != 1 {
		t.Fatalf("sent %d replies, want 1", len(rec.sent))
	}

	reply, err := codec.Decode(rec.sent[0])
	if err != nil {
		t.Fatalf("our own reply does not decode: %v", err)
	}
	if err := codec.VerifyChecksum(reply, rec.sent[0]); err != nil {
		t.Errorf("our reply has a bad checksum: %v", err)
	}

	if reply.Type != prudp.TypeSyn {
		t.Errorf("reply type = %v, want SYN", reply.Type)
	}
	if !reply.Flags.Has(prudp.FlagAck) {
		t.Errorf("reply flags = %v, want ACK set", reply.Flags)
	}
	// The virtual ports must be mirrored or the client will not associate the
	// reply with its request.
	if reply.Source != p.Dest || reply.Dest != p.Source {
		t.Errorf("virtual ports not mirrored: got %s->%s, want %s->%s",
			reply.Source, reply.Dest, p.Dest, p.Source)
	}
	if reply.SessionID != p.SessionID || reply.SequenceID != p.SequenceID {
		t.Errorf("session/sequence not echoed: got %d/%d, want %d/%d",
			reply.SessionID, reply.SequenceID, p.SessionID, p.SequenceID)
	}
	// The whole point of the reply is to hand the client our signature.
	if reply.ConnectionSignature == 0 {
		t.Error("reply carries no connection signature")
	}
}

// The player and telemetry virtual ports are separate connections on the same
// socket, and the client opens both.
func TestBothVirtualPortsAreAnswered(t *testing.T) {
	h, codec := newTestHandshake()
	rec := &recorder{}

	for _, sample := range []struct {
		name string
		hex  string
		port uint8
	}{
		{"player", realSyn, 15},
		{"tracking", realSynTracking, 14},
	} {
		data, err := hex.DecodeString(sample.hex)
		if err != nil {
			t.Fatal(err)
		}
		p, err := codec.Decode(data)
		if err != nil {
			t.Fatalf("%s: Decode: %v", sample.name, err)
		}
		if p.Source.Port != sample.port {
			t.Fatalf("%s: source port = %d, want %d", sample.name, p.Source.Port, sample.port)
		}
		if err := h.HandlePacket(t.Context(), rec, testPeer(), p); err != nil {
			t.Fatalf("%s: HandlePacket: %v", sample.name, err)
		}
	}

	if len(rec.sent) != 2 {
		t.Fatalf("sent %d replies, want 2", len(rec.sent))
	}
}

// Acknowledgements must not themselves be acknowledged, or two servers would
// bounce a packet between them indefinitely.
func TestAcksAreNotAnswered(t *testing.T) {
	h, codec := newTestHandshake()
	rec := &recorder{}

	raw, err := codec.Encode(&prudp.Packet{
		Source: prudp.VPort{Type: prudp.StreamOldRVSec, Port: 1},
		Dest:   prudp.VPort{Type: prudp.StreamOldRVSec, Port: 15},
		Type:   prudp.TypeSyn,
		Flags:  prudp.FlagAck,
	})
	if err != nil {
		t.Fatal(err)
	}
	p, err := codec.Decode(raw)
	if err != nil {
		t.Fatal(err)
	}
	if err := h.HandlePacket(t.Context(), rec, testPeer(), p); err != nil {
		t.Fatalf("HandlePacket: %v", err)
	}
	if len(rec.sent) != 0 {
		t.Errorf("an ACK was answered with %d packet(s)", len(rec.sent))
	}
}

// A connection is keyed on the peer address, so repeated SYNs from the same
// client must not each allocate fresh state.
func TestRepeatedSynReusesConnection(t *testing.T) {
	data, err := hex.DecodeString(realSyn)
	if err != nil {
		t.Fatal(err)
	}

	h, codec := newTestHandshake()
	p, err := codec.Decode(data)
	if err != nil {
		t.Fatal(err)
	}

	rec := &recorder{}
	for i := 0; i < 5; i++ {
		if err := h.HandlePacket(t.Context(), rec, testPeer(), p); err != nil {
			t.Fatalf("HandlePacket %d: %v", i, err)
		}
	}
	if got := h.Registry.Len(); got != 1 {
		t.Errorf("registry holds %d connections, want 1", got)
	}

	// Every reply must offer the same signature; changing it mid-handshake
	// would invalidate the connection the client is building.
	var first uint32
	for i, raw := range rec.sent {
		reply, err := codec.Decode(raw)
		if err != nil {
			t.Fatalf("reply %d: %v", i, err)
		}
		if i == 0 {
			first = reply.ConnectionSignature
			continue
		}
		if reply.ConnectionSignature != first {
			t.Errorf("reply %d signature = %#08x, want %#08x", i, reply.ConnectionSignature, first)
		}
	}
}

// The CONNECT challenge is the step that yields the client's principal ID and
// proves our session key is right.
func TestConnectChallengeIsAnswered(t *testing.T) {
	h, codec := newTestHandshake()

	const (
		wantPID       = uint32(0x1234)
		wantCID       = uint32(7)
		wantChallenge = uint32(0xAABBCCDD)
	)

	// Build a CONNECT payload the way the client does.
	plain := make([]byte, 12)
	binary.LittleEndian.PutUint32(plain[0:4], wantPID)
	binary.LittleEndian.PutUint32(plain[4:8], wantCID)
	binary.LittleEndian.PutUint32(plain[8:12], wantChallenge)

	sealed := rc4Seal(t, h.SessionKey, plain)

	payload := make([]byte, 0, 8+len(sealed))
	payload = binary.LittleEndian.AppendUint32(payload, 0) // empty ticket
	// The declared length includes a trailing 16-byte HMAC.
	payload = binary.LittleEndian.AppendUint32(payload, uint32(len(sealed)+16))
	payload = append(payload, sealed...)
	payload = append(payload, make([]byte, 16)...)

	raw, err := codec.Encode(&prudp.Packet{
		Source:  prudp.VPort{Type: prudp.StreamOldRVSec, Port: 15},
		Dest:    prudp.VPort{Type: prudp.StreamOldRVSec, Port: 1},
		Type:    prudp.TypeConnect,
		Flags:   prudp.FlagNeedAck | prudp.FlagHasSize,
		Payload: payload,
	})
	if err != nil {
		t.Fatal(err)
	}
	p, err := codec.Decode(raw)
	if err != nil {
		t.Fatal(err)
	}

	rec := &recorder{}
	if err := h.HandlePacket(t.Context(), rec, testPeer(), p); err != nil {
		t.Fatalf("HandlePacket: %v", err)
	}
	if len(rec.sent) != 1 {
		t.Fatalf("sent %d replies, want 1", len(rec.sent))
	}

	reply, err := codec.Decode(rec.sent[0])
	if err != nil {
		t.Fatal(err)
	}
	if err := codec.Unseal(reply); err != nil {
		t.Fatalf("Unseal reply: %v", err)
	}
	if len(reply.Payload) != 8 {
		t.Fatalf("reply payload is %d bytes, want 8: %x", len(reply.Payload), reply.Payload)
	}
	if got := binary.LittleEndian.Uint32(reply.Payload[0:4]); got != 4 {
		t.Errorf("reply length field = %d, want 4", got)
	}
	if got := binary.LittleEndian.Uint32(reply.Payload[4:8]); got != wantChallenge+1 {
		t.Errorf("challenge answer = %#08x, want %#08x", got, wantChallenge+1)
	}

	if got := h.Registry.Get(testPeer()).PrincipalID; got != wantPID {
		t.Errorf("principal ID = %#x, want %#x", got, wantPID)
	}
}

// The Uplay browser presents its ticket on virtual port 14, the same port the
// telemetry pseudo-user uses. Identity must still bind: telemetry opens with an
// empty CONNECT and never reaches this code, so a payload arriving here is a
// real login whichever port carried it.
//
// When this regressed, UbiAccountManagement.GetAccount answered with an empty
// account and an all-zeros identifier, the browser had nobody to ask about, and
// it sat on its pre-login screen making no web service calls at all.
func TestTicketedConnectOnTheTrackingPortStillIdentifies(t *testing.T) {
	h, codec := newTestHandshake()

	const (
		wantPID       = uint32(0x10000)
		wantCID       = uint32(3)
		wantChallenge = uint32(0x11223344)
	)

	plain := make([]byte, 12)
	binary.LittleEndian.PutUint32(plain[0:4], wantPID)
	binary.LittleEndian.PutUint32(plain[4:8], wantCID)
	binary.LittleEndian.PutUint32(plain[8:12], wantChallenge)

	sealed := rc4Seal(t, h.SessionKey, plain)

	payload := make([]byte, 0, 8+len(sealed))
	payload = binary.LittleEndian.AppendUint32(payload, 0)
	payload = binary.LittleEndian.AppendUint32(payload, uint32(len(sealed)+16))
	payload = append(payload, sealed...)
	payload = append(payload, make([]byte, 16)...)

	raw, err := codec.Encode(&prudp.Packet{
		Source:  prudp.VPort{Type: prudp.StreamOldRVSec, Port: 14},
		Dest:    prudp.VPort{Type: prudp.StreamOldRVSec, Port: 1},
		Type:    prudp.TypeConnect,
		Flags:   prudp.FlagNeedAck | prudp.FlagHasSize,
		Payload: payload,
	})
	if err != nil {
		t.Fatal(err)
	}
	p, err := codec.Decode(raw)
	if err != nil {
		t.Fatal(err)
	}

	if err := h.HandlePacket(t.Context(), &recorder{}, testPeer(), p); err != nil {
		t.Fatalf("HandlePacket: %v", err)
	}

	if got := h.Registry.Get(testPeer()).PrincipalID; got != wantPID {
		t.Errorf("principal ID = %#x, want %#x -- the browser's identity was discarded", got, wantPID)
	}
}

// A CONNECT we cannot decrypt must still be answered. Refusing to reply would
// strand the client, and the payload being unreadable is exactly the situation
// we expect while the session key is unconfirmed.
func TestUnparseableConnectStillReplies(t *testing.T) {
	h, codec := newTestHandshake()

	raw, err := codec.Encode(&prudp.Packet{
		Source:  prudp.VPort{Type: prudp.StreamOldRVSec, Port: 15},
		Dest:    prudp.VPort{Type: prudp.StreamOldRVSec, Port: 1},
		Type:    prudp.TypeConnect,
		Flags:   prudp.FlagNeedAck | prudp.FlagHasSize,
		Payload: []byte{0xFF, 0xFF, 0xFF, 0xFF, 0x01},
	})
	if err != nil {
		t.Fatal(err)
	}
	p, err := codec.Decode(raw)
	if err != nil {
		t.Fatal(err)
	}

	rec := &recorder{}
	if err := h.HandlePacket(t.Context(), rec, testPeer(), p); err != nil {
		t.Fatalf("HandlePacket: %v", err)
	}
	if len(rec.sent) != 1 {
		t.Errorf("sent %d replies, want 1 even though the challenge was unreadable", len(rec.sent))
	}
}

// rc4Seal encrypts the challenge the way the client does. The CONNECT payload
// carries no compression byte, so this is a plain RC4 pass rather than the
// codec's payload transform.
func rc4Seal(t *testing.T, key, plain []byte) []byte {
	t.Helper()

	cipher, err := rc4.NewCipher(key)
	if err != nil {
		t.Fatalf("rc4.NewCipher: %v", err)
	}
	out := make([]byte, len(plain))
	cipher.XORKeyStream(out, plain)
	return out
}

// The acknowledgement of a DATA packet must carry the client's own connection
// signature, the same one our responses carry.
//
// Echoing the signature that arrived instead sends the client the value it uses
// when writing to us. The client discards such a packet, so nothing it sends is
// ever retired: it resends every request forever, and once its window is full it
// cannot issue a new call at all. That presented as the lobby loading endlessly
// while every call was being answered.
func TestDataAcknowledgementCarriesTheClientSignature(t *testing.T) {
	h, codec := newTestHandshake()

	const clientSignature = uint32(0x7F270001)

	conn := h.Registry.Get(testPeer())
	conn.setSignature(15, clientSignature)

	raw, err := codec.Encode(&prudp.Packet{
		Source:    prudp.VPort{Type: prudp.StreamOldRVSec, Port: 15},
		Dest:      prudp.VPort{Type: prudp.StreamOldRVSec, Port: 1},
		Type:      prudp.TypeData,
		Flags:     prudp.FlagReliable | prudp.FlagNeedAck,
		Signature: conn.RecvSignature,
		SessionID: 0x66,
	})
	if err != nil {
		t.Fatal(err)
	}
	p, err := codec.Decode(raw)
	if err != nil {
		t.Fatal(err)
	}

	rec := &recorder{}
	if err := h.HandlePacket(t.Context(), rec, testPeer(), p); err != nil {
		t.Fatalf("HandlePacket: %v", err)
	}
	if len(rec.sent) == 0 {
		t.Fatal("the DATA packet was not acknowledged")
	}

	ack, err := codec.Decode(rec.sent[0])
	if err != nil {
		t.Fatal(err)
	}
	if !ack.Flags.Has(prudp.FlagAck) {
		t.Fatalf("first reply is not an acknowledgement: flags = %v", ack.Flags)
	}
	if ack.Signature != clientSignature {
		t.Errorf("acknowledgement signature = %#08x, want %#08x (ours is %#08x)",
			ack.Signature, clientSignature, conn.RecvSignature)
	}
	if ack.SequenceID != p.SequenceID {
		t.Errorf("acknowledgement sequence = %d, want %d", ack.SequenceID, p.SequenceID)
	}
}

// The connection signature the client expects is derived from our address, not
// from anything we invent or echo.
//
// The client computes what it will accept in four instructions at 0x1422410 of
// the disc mp_scimitar_fin.elf (runtime): (udp_port << 16) | ipv4. It ignores
// its own `this` argument, so there is no per-session secret and the value is
// reproducible with no state -- which is what lets a restarted server be
// understood by a console that is still running.
//
// The two expected values are taken from captures, not from the formula, so
// this fails if the formula is ever quietly changed to something that happens
// to be self-consistent.
func TestConnectionSignatureIsDerivedFromOurAddress(t *testing.T) {
	for _, c := range []struct {
		advertise string
		port      uint16
		want      uint32
	}{
		{"127.0.0.1", 21030, 0x7f260001}, // captured
		{"127.0.0.1", 21031, 0x7f270001}, // captured
		{"192.168.1.100", 21031, 0xd2af0164},
	} {
		h, _ := newTestHandshake()
		h.Config.Advertise = c.advertise
		h.LocalPort = c.port

		if got := h.derivedSignature(); got != c.want {
			t.Errorf("%s:%d gave %#08x, want %#08x", c.advertise, c.port, got, c.want)
		}
	}

	// Nothing to derive from is reported as such, so the caller keeps whatever
	// the handshake stored rather than stamping a zero on the wire.
	h, _ := newTestHandshake()
	h.Config.Advertise = "192.168.1.100"
	if got := h.derivedSignature(); got != 0 {
		t.Errorf("no port gave %#08x, want 0", got)
	}
	h.LocalPort = 21031
	h.Config.Advertise = "not-an-address"
	if got := h.derivedSignature(); got != 0 {
		t.Errorf("an unparseable address gave %#08x, want 0", got)
	}
}

// A call arriving on a session this process never established must not reach a
// handler.
//
// The client repeats an unanswered request twenty times before giving up, and
// it was reaching the handler on every one of them: twenty executions of
// UpdateSaveGame and fourteen of GetACPLCash have been observed. Those are
// reads, but a handler that spends units or writes a save would have applied it
// twenty times to a session that will never see the reply.
//
// Dropping rather than acknowledging is also deliberate. The client heals
// itself in roughly forty seconds, but only while it is still retransmitting;
// an acknowledgement it cannot act on would stop that and hang it instead.
func TestAStaleSessionReachesNoHandler(t *testing.T) {
	h, _ := newTestHandshake()

	called := 0
	h.Router = rmc.NewRouter()
	h.Router.Register(&rmc.Service{
		Protocol: rmc.ProtoAuthentication,
		Methods: map[uint32]rmc.MethodHandler{
			1: func(*rmc.Context, *rmc.Message) ([]byte, error) {
				called++
				return nil, nil
			},
		},
	})

	// A DATA packet on the player port, from a peer that never handshook.
	peer := &net.UDPAddr{IP: net.IPv4(192, 168, 1, 100), Port: 3659}
	body := rmc.NewCodec(binary.LittleEndian).EncodeRequest(rmc.ProtoAuthentication, 46, 1, nil)
	p := &prudp.Packet{
		Source:  prudp.VPort{Port: 15, Type: prudp.StreamOldRVSec},
		Dest:    prudp.VPort{Port: 15, Type: prudp.StreamOldRVSec},
		Type:    prudp.TypeData,
		Payload: body,
	}

	var sent int
	r := responderFunc(func(net.Addr, []byte) error { sent++; return nil })

	// Twenty times, as the client would.
	for range 20 {
		if err := h.HandlePacket(t.Context(), r, peer, p); err != nil {
			t.Fatalf("handling a stale packet failed: %v", err)
		}
	}

	if called != 0 {
		t.Errorf("the handler ran %d times for a session that was never established", called)
	}
	if sent != 0 {
		t.Errorf("replied %d times; an acknowledgement it cannot act on stops the client healing itself", sent)
	}
}

// responderFunc adapts a function to the Responder interface.
type responderFunc func(net.Addr, []byte) error

func (f responderFunc) Send(peer net.Addr, data []byte) error { return f(peer, data) }

// Signatures are stored under the virtual port a CONNECT actually arrived on,
// not sorted into a "player" slot and a "telemetry" slot by whether the port
// is 14. The 14/15-as-roles assumption is established-wrong (see
// rememberPlayerRoute), and the old two-slot scheme additionally merged every
// non-14 port into one slot -- safe only while a connection's ports happened
// to be exactly {14, 15}, which nothing guarantees.
func TestSignaturesAreKeyedByTheObservedPort(t *testing.T) {
	c := &Connection{}
	c.setSignature(15, 0x11111111)
	c.setSignature(14, 0x22222222)
	c.setSignature(13, 0x33333333)

	for port, want := range map[uint8]uint32{15: 0x11111111, 14: 0x22222222, 13: 0x33333333} {
		if got := c.SignatureFor(port); got != want {
			t.Errorf("SignatureFor(%d) = %#08x, want %#08x", port, got, want)
		}
	}

	// Resetting one port must not touch the others.
	c.resetVPort(14)
	if got := c.SignatureFor(14); got != 0 {
		t.Errorf("SignatureFor(14) = %#08x after resetVPort(14), want 0", got)
	}
	if got := c.SignatureFor(15); got != 0x11111111 {
		t.Errorf("resetVPort(14) disturbed port 15's signature: %#08x", got)
	}
	if got := c.SignatureFor(13); got != 0x33333333 {
		t.Errorf("resetVPort(14) disturbed port 13's signature: %#08x", got)
	}
}
