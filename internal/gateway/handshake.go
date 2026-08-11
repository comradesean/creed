package gateway

import (
	"crypto/rc4"
	"fmt"
	"log/slog"
	"net"
	"sync"

	"github.com/comradesean/acb-server/internal/prudp"
	"github.com/comradesean/acb-server/internal/rmc"
)

// trackingVPort is the virtual port the telemetry pseudo-user connects on.
// It is distinct from the player port and keeps its own connection state.
const trackingVPort = 14

// defaultSessionKey is the key the client encrypts its CONNECT challenge with
// before a real session key has been negotiated.
//
// This value comes from the PC community server, where it is used verbatim for
// every client. Whether the PS3 build agrees is unconfirmed; if the challenge
// fails to decrypt sensibly this is the first thing to doubt.
var defaultSessionKey = []byte{
	0x9C, 0xB0, 0x1D, 0x7A, 0x2C, 0x5A, 0x6C, 0x5B,
	0xED, 0x12, 0x68, 0x45, 0x69, 0xAE, 0x09, 0x0D,
}

// trackingChallenge is the challenge response the telemetry connection expects.
//
// The reference server replies with this fixed value rather than deriving it,
// having taken it from a recorded session. It is reproduced here for the same
// reason: the derivation is not known.
const trackingChallenge uint32 = 0xF94C56FB

// Connection is the server's state for one client endpoint.
type Connection struct {
	Peer net.Addr

	// RecvSignature is the signature we generate and expect the client to
	// quote back to us.
	RecvSignature uint32

	// SendSignature is the signature the client generated, which we quote in
	// packets we send.
	SendSignature uint32

	// PlayerSignature and TrackingSignature are tracked separately because the
	// two virtual ports are independent connections.
	PlayerSignature   uint32
	TrackingSignature uint32

	// PrincipalID is the Quazal account this connection is bound to.
	PrincipalID uint32

	// Name is the account name the client logged in with.
	Name string

	SessionID uint8

	// Outgoing sequence numbers. The player and telemetry virtual ports are
	// independent connections and each counts from one.
	mu          sync.Mutex
	seqPlayer   uint16
	seqTracking uint16
}

// NextSequence returns the next outgoing sequence number for a virtual port.
func (c *Connection) NextSequence(vport uint8) uint16 {
	c.mu.Lock()
	defer c.mu.Unlock()

	seq := &c.seqPlayer
	if vport == trackingVPort {
		seq = &c.seqTracking
	}
	if *seq == 0 {
		*seq = 1
	}
	v := *seq
	*seq++
	return v
}

// SignatureFor returns the signature to stamp on packets sent to a virtual
// port. Quoting the wrong one makes the client discard the packet.
func (c *Connection) SignatureFor(vport uint8) uint32 {
	if vport == trackingVPort {
		return c.TrackingSignature
	}
	return c.PlayerSignature
}

// Registry holds the live connections.
type Registry struct {
	mu sync.Mutex
	by map[string]*Connection

	nextSignature uint32
	nextPID       uint32
}

// NewRegistry returns an empty registry.
//
// The counters start where the reference server's do. Nothing is known to
// depend on the particular values, but matching them removes a variable when
// comparing traffic against a known-good session.
func NewRegistry() *Registry {
	return &Registry{
		by:            make(map[string]*Connection),
		nextSignature: 0x12345678,
		nextPID:       0x1234,
	}
}

// Get returns the connection for a peer, creating it on first contact.
func (r *Registry) Get(peer net.Addr) *Connection {
	r.mu.Lock()
	defer r.mu.Unlock()

	key := peer.String()
	if c, ok := r.by[key]; ok {
		return c
	}

	c := &Connection{
		Peer:          peer,
		RecvSignature: r.nextSignature,
		PrincipalID:   r.nextPID,
	}
	r.nextSignature++
	r.nextPID++
	r.by[key] = c
	return c
}

// Remove drops a connection.
func (r *Registry) Remove(peer net.Addr) {
	r.mu.Lock()
	defer r.mu.Unlock()
	delete(r.by, peer.String())
}

// Len reports how many connections are live.
func (r *Registry) Len() int {
	r.mu.Lock()
	defer r.mu.Unlock()
	return len(r.by)
}

// Handshake answers the PRUDP connection lifecycle: SYN, CONNECT, PING and
// DISCONNECT. It deliberately does not touch RMC, which rides on DATA packets
// and is handled above this layer.
type Handshake struct {
	Codec    *prudp.Codec
	Registry *Registry
	Log      *slog.Logger

	// SessionKey decrypts the CONNECT challenge.
	SessionKey []byte

	// Router dispatches the RMC calls carried in DATA packets. When nil, DATA
	// packets are acknowledged but not answered.
	Router *rmc.Router

	// Config is what handlers are told about this server.
	Config ServiceConfig
}

// NewHandshake builds a Handshake with the default session key.
func NewHandshake(codec *prudp.Codec, log *slog.Logger) *Handshake {
	return &Handshake{
		Codec:      codec,
		Registry:   NewRegistry(),
		Log:        log,
		SessionKey: defaultSessionKey,
	}
}

// HandlePacket implements Handler.
func (h *Handshake) HandlePacket(r Responder, peer net.Addr, p *prudp.Packet) error {
	// Acknowledgements need no reply; treating one as a fresh packet would
	// bounce traffic back and forth forever.
	if p.Flags.Has(prudp.FlagAck) {
		return nil
	}

	switch p.Type {
	case prudp.TypeSyn:
		return h.reply(r, peer, h.onSyn(peer, p))
	case prudp.TypeConnect:
		reply, err := h.onConnect(peer, p)
		if err != nil {
			return err
		}
		return h.reply(r, peer, reply)
	case prudp.TypeData:
		return h.onData(r, peer, p)
	case prudp.TypePing:
		return h.reply(r, peer, h.ack(p))
	case prudp.TypeDisconnect:
		h.log().Info("client disconnected", "peer", peer)
		defer h.Registry.Remove(peer)
		return h.reply(r, peer, h.ack(p))
	default:
		// NATPING belongs to the traversal layer, which is not built yet.
		return nil
	}
}

// onSyn opens a connection and offers the client our signature.
func (h *Handshake) onSyn(peer net.Addr, p *prudp.Packet) *prudp.Packet {
	conn := h.Registry.Get(peer)
	conn.SessionID = p.SessionID

	h.log().Info("SYN",
		"peer", peer, "vport", p.Source,
		"signature", fmt.Sprintf("%#08x", conn.RecvSignature),
		"pid", conn.PrincipalID)

	reply := h.ack(p)
	reply.ConnectionSignature = conn.RecvSignature
	return reply
}

// onConnect completes the handshake by answering the client's challenge.
func (h *Handshake) onConnect(peer net.Addr, p *prudp.Packet) (*prudp.Packet, error) {
	conn := h.Registry.Get(peer)

	// The client's connection signature is what we must quote back on
	// everything we send it from now on.
	conn.SendSignature = p.ConnectionSignature
	if p.Source.Port == trackingVPort {
		conn.TrackingSignature = p.ConnectionSignature
	} else {
		conn.PlayerSignature = p.ConnectionSignature
	}

	reply := h.ack(p)
	reply.Type = prudp.TypeConnect
	reply.Signature = p.ConnectionSignature
	reply.ConnectionSignature = conn.RecvSignature

	if len(p.RawPayload) == 0 {
		h.log().Info("CONNECT (no challenge)", "peer", peer, "vport", p.Source)
		return reply, nil
	}

	// The CONNECT payload is encrypted and compressed like any other packet on
	// the secure stream, so it has to be unsealed before the challenge inside
	// can be read. A failure here means the stream key is wrong, which is
	// worth saying plainly because it is the likeliest thing to be wrong.
	if err := h.Codec.Unseal(p); err != nil {
		h.log().Warn("CONNECT payload could not be decrypted; the RC4 key is probably wrong",
			"peer", peer, "vport", p.Source, "err", err,
			"hex", fmt.Sprintf("%x", p.RawPayload))
		return reply, nil
	}

	challenge, pid, cid, err := h.parseChallenge(p.Payload)
	if err != nil {
		h.log().Warn("CONNECT challenge could not be parsed",
			"peer", peer, "vport", p.Source, "err", err,
			"hex", fmt.Sprintf("%x", p.Payload))
		return reply, nil
	}

	answer := challenge + 1
	if p.Source.Port == trackingVPort {
		// The telemetry connection expects a fixed value instead.
		answer = trackingChallenge
	} else {
		conn.PrincipalID = pid
	}

	h.log().Info("CONNECT",
		"peer", peer, "vport", p.Source,
		"pid", pid, "cid", cid,
		"challenge", fmt.Sprintf("%#08x", challenge),
		"answer", fmt.Sprintf("%#08x", answer))

	body := make([]byte, 8)
	h.Codec.ByteOrder.PutUint32(body[0:4], 4)
	h.Codec.ByteOrder.PutUint32(body[4:8], answer)
	reply.Payload = body

	return reply, nil
}

// parseChallenge decodes a CONNECT payload.
//
// Layout: a length-prefixed Kerberos ticket, which the server has no need to
// inspect, followed by a length-prefixed encrypted blob. That length includes
// a trailing 16-byte HMAC which is not part of the ciphertext.
func (h *Handshake) parseChallenge(data []byte) (challenge, pid, cid uint32, err error) {
	order := h.Codec.ByteOrder
	pos := 0

	read32 := func() (uint32, bool) {
		if pos+4 > len(data) {
			return 0, false
		}
		v := order.Uint32(data[pos : pos+4])
		pos += 4
		return v, true
	}

	ticketLen, ok := read32()
	if !ok {
		return 0, 0, 0, fmt.Errorf("truncated ticket length")
	}
	if pos+int(ticketLen) > len(data) {
		return 0, 0, 0, fmt.Errorf("ticket length %d exceeds payload", ticketLen)
	}
	pos += int(ticketLen)

	blobLen, ok := read32()
	if !ok {
		return 0, 0, 0, fmt.Errorf("truncated blob length")
	}
	if blobLen < 16 {
		return 0, 0, 0, fmt.Errorf("blob length %d is too small to include its HMAC", blobLen)
	}
	cipherLen := int(blobLen) - 16
	if pos+cipherLen > len(data) {
		return 0, 0, 0, fmt.Errorf("blob length %d exceeds payload", blobLen)
	}

	cipher, err := rc4.NewCipher(h.SessionKey)
	if err != nil {
		return 0, 0, 0, err
	}
	plain := make([]byte, cipherLen)
	cipher.XORKeyStream(plain, data[pos:pos+cipherLen])

	if len(plain) < 12 {
		return 0, 0, 0, fmt.Errorf("decrypted challenge is %d bytes, need 12", len(plain))
	}
	pid = order.Uint32(plain[0:4])
	cid = order.Uint32(plain[4:8])
	challenge = order.Uint32(plain[8:12])
	return challenge, pid, cid, nil
}

// ack builds a reply mirroring a packet back at its sender.
func (h *Handshake) ack(p *prudp.Packet) *prudp.Packet {
	return &prudp.Packet{
		Source:     p.Dest,
		Dest:       p.Source,
		Type:       p.Type,
		Flags:      prudp.FlagAck,
		SessionID:  p.SessionID,
		Signature:  p.Signature,
		SequenceID: p.SequenceID,
	}
}

func (h *Handshake) reply(r Responder, peer net.Addr, p *prudp.Packet) error {
	if p == nil {
		return nil
	}
	raw, err := h.Codec.Encode(p)
	if err != nil {
		return fmt.Errorf("encoding %s reply: %w", p.Type, err)
	}
	return r.Send(peer, raw)
}

func (h *Handshake) log() *slog.Logger {
	if h.Log != nil {
		return h.Log
	}
	return slog.Default()
}
