package gateway

import (
	"fmt"
	"log/slog"
	"net"
	"sync"
	"time"

	"github.com/comradesean/acb-server/internal/auth"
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

	// Outgoing sequence numbers.
	//
	// There are four, because two independent things divide the space. The
	// player and telemetry virtual ports are separate connections, and within
	// each, the reliable and unreliable substreams are numbered separately.
	// Drawing a reliable packet's number from the unreliable counter leaves
	// the client waiting for a sequence number that will never arrive, which
	// is exactly what a stalled fragmented transfer looks like.
	mu      sync.Mutex
	seq     [4]uint16
	pending map[pendingKey]*pending

	// sending serialises fragmented responses. Two of them running at once
	// interleave their sequence numbers on the same substream, and the client
	// reassembles the mixture into nonsense. The client repeats a request it
	// believes went unanswered, so overlapping sends are the normal case rather
	// than a rare one.
	sending sync.Mutex
}

// substream indexes the four outgoing sequence counters.
func substream(vport uint8, reliable bool) int {
	i := 0
	if vport == trackingVPort {
		i |= 1
	}
	if reliable {
		i |= 2
	}
	return i
}

// NextSequence returns the next outgoing sequence number for a virtual port's
// reliable or unreliable substream.
func (c *Connection) NextSequence(vport uint8, reliable bool) uint16 {
	c.mu.Lock()
	defer c.mu.Unlock()

	seq := &c.seq[substream(vport, reliable)]
	if *seq == 0 {
		*seq = 1
	}
	v := *seq
	*seq++
	return v
}

// resetVPort returns a virtual port to its opening state.
//
// A client that restarts its session sends a fresh SYN from the same address
// and port, and begins numbering again from one. Carrying our counters over
// means everything we send afterwards is numbered far ahead of what it expects,
// so it discards all of it and the connection appears to hang. Anything still
// queued for retransmission belongs to the previous session and is dropped for
// the same reason.
//
// Only the given port is reset. The player and telemetry connections restart
// independently, and clearing both would break whichever one was still healthy.
func (c *Connection) resetVPort(vport uint8) {
	c.mu.Lock()
	defer c.mu.Unlock()

	c.seq[substream(vport, false)] = 0
	c.seq[substream(vport, true)] = 0

	for key := range c.pending {
		if key.vport == vport {
			delete(c.pending, key)
		}
	}

	if vport == trackingVPort {
		c.TrackingSignature = 0
	} else {
		c.PlayerSignature = 0
	}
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

	// PrincipalID stays zero until the client proves who it is, either by
	// logging in or by presenting a ticket we issued.
	c := &Connection{
		Peer:          peer,
		RecvSignature: r.nextSignature,
	}
	r.nextSignature++
	r.by[key] = c
	return c
}

// Lookup returns the connection for a peer, or nil if there is none. Unlike
// Get it does not open one, so it is safe to call while deciding how to answer
// a packet that may not belong to a connection at all.
func (r *Registry) Lookup(peer net.Addr) *Connection {
	r.mu.Lock()
	defer r.mu.Unlock()
	return r.by[peer.String()]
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

	// SessionKey is the fallback used when a client presents no usable ticket
	// body. Real sessions use the key carried inside the ticket instead.
	SessionKey []byte

	// Sealer opens the ticket bodies we issued, recovering the session key the
	// client is using.
	Sealer *auth.Sealer

	// Router dispatches the RMC calls carried in DATA packets. When nil, DATA
	// packets are acknowledged but not answered.
	Router *rmc.Router

	// Config is what handlers are told about this server.
	Config ServiceConfig

	// FragmentDelay paces the packets of a fragmented response. Zero selects a
	// default.
	FragmentDelay time.Duration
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
	// bounce traffic back and forth forever. They do retire whatever they
	// acknowledge, which is what stops it being resent.
	if p.Flags.Has(prudp.FlagAck) {
		h.noteAck(peer, p)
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
		return h.reply(r, peer, h.ack(peer, p))
	case prudp.TypeDisconnect:
		h.log().Info("client disconnected", "peer", peer)
		defer h.Registry.Remove(peer)
		return h.reply(r, peer, h.ack(peer, p))
	default:
		// NATPING belongs to the traversal layer, which is not built yet.
		return nil
	}
}

// onSyn opens a connection and offers the client our signature.
func (h *Handshake) onSyn(peer net.Addr, p *prudp.Packet) *prudp.Packet {
	conn := h.Registry.Get(peer)

	// A SYN opens a connection, including when one was already open on this
	// port: the client reuses its address across restarts, so this is how a
	// restart presents. Everything numbered against the previous session has to
	// go.
	conn.resetVPort(p.Source.Port)
	conn.SessionID = p.SessionID

	h.log().Info("SYN",
		"peer", peer, "vport", p.Source,
		"signature", fmt.Sprintf("%#08x", conn.RecvSignature))

	reply := h.ack(peer, p)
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

	reply := h.ack(peer, p)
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

	payload, err := prudp.ParseConnectPayload(p.Payload, h.Codec.ByteOrder)
	if err != nil {
		h.log().Warn("CONNECT payload could not be split",
			"peer", peer, "vport", p.Source, "err", err,
			"hex", fmt.Sprintf("%x", p.Payload))
		return reply, nil
	}

	key, sealed := h.sessionKeyFor(payload.TicketBody)

	challenge, err := payload.Open(key, h.Codec.ByteOrder)
	if err != nil {
		h.log().Warn("CONNECT challenge could not be decrypted",
			"peer", peer, "vport", p.Source, "err", err, "payload", payload.String())
		return reply, nil
	}

	answer := challenge.Answer()
	if p.Source.Port == trackingVPort {
		// The telemetry connection expects a fixed value instead.
		answer = trackingChallenge
	} else {
		conn.PrincipalID = challenge.PrincipalID
	}

	h.log().Info("CONNECT",
		"peer", peer, "vport", p.Source,
		"pid", challenge.PrincipalID, "cid", challenge.ConnectionID,
		"challenge", fmt.Sprintf("%#08x", challenge.Challenge),
		"answer", fmt.Sprintf("%#08x", answer),
		"ticketBody", len(payload.TicketBody), "fromTicket", sealed)

	reply.Payload = prudp.EncodeChallengeAnswer(answer, h.Codec.ByteOrder)
	return reply, nil
}

// sessionKeyFor recovers the session key from a forwarded ticket body.
//
// If the body cannot be opened the fixed fallback key is used, which keeps a
// client that presents something unexpected from being stranded and makes the
// failure visible in the log rather than silent.
func (h *Handshake) sessionKeyFor(body []byte) (key []byte, fromTicket bool) {
	if h.Sealer == nil || len(body) == 0 {
		return h.SessionKey, false
	}

	data, err := h.Sealer.Open(body)
	if err != nil {
		h.log().Warn("ticket body could not be opened; falling back to the fixed session key",
			"err", err, "bytes", len(body))
		return h.SessionKey, false
	}
	return data.SessionKey, true
}

// ack builds a reply mirroring a packet back at its sender.
//
// The signature is the client's, not the one that arrived. Each side stamps
// every packet it sends with the signature the other side offered during the
// handshake, and that applies to acknowledgements exactly as it does to data.
// Quoting the incoming signature instead sends the client its own value back;
// the client discards the packet, never retires the request it acknowledged,
// and keeps resending it until its window fills and it can ask nothing further.
func (h *Handshake) ack(peer net.Addr, p *prudp.Packet) *prudp.Packet {
	signature := p.Signature
	if conn := h.Registry.Lookup(peer); conn != nil {
		// Zero means the handshake has not got far enough to know it, which is
		// the case for the SYN that starts it.
		if s := conn.SignatureFor(p.Source.Port); s != 0 {
			signature = s
		}
	}

	return &prudp.Packet{
		Source:     p.Dest,
		Dest:       p.Source,
		Type:       p.Type,
		Flags:      prudp.FlagAck,
		SessionID:  p.SessionID,
		Signature:  signature,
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
