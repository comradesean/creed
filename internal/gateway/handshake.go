package gateway

import (
	"context"
	"encoding/binary"
	"errors"
	"fmt"
	"log/slog"
	"net"
	"sync"
	"sync/atomic"
	"time"

	"github.com/comradesean/acb-server/internal/auth"
	"github.com/comradesean/acb-server/internal/prudp"
	"github.com/comradesean/acb-server/internal/rmc"
)

// defaultSessionKey is a fallback for a CONNECT whose challenge we cannot
// otherwise decrypt. It is a diagnostic aid, not a protocol constant.
//
// It came from the PC community server and was long assumed to be what a
// client uses before a session key is negotiated. It is not: these sixteen
// bytes appear nowhere in any of the three PS3 binaries, and this client has no
// key-less path to fall back to. The challenge blob is built at 0x13f3034,
// which always encrypts with the session key at ticket+0x24, and the caller at
// 0x140ca08 refuses to build one at all without a ticket -- it fails the
// connect with 0x80050003 instead.
//
// So reaching this value means the handshake has already gone wrong somewhere
// earlier. Keeping it turns that into a logged warning rather than a stall.
var defaultSessionKey = []byte{
	0x9C, 0xB0, 0x1D, 0x7A, 0x2C, 0x5A, 0x6C, 0x5B,
	0xED, 0x12, 0x68, 0x45, 0x69, 0xAE, 0x09, 0x0D,
}

// Connection is the server's state for one client endpoint.
type Connection struct {
	Peer net.Addr

	// Log carries this connection's identity, so that every line about it says
	// which peer it concerns without each call site having to remember to
	// attach that. Identity accumulates: the principal is added to it once the
	// client says who it is, and lines logged afterwards carry that too.
	Log *slog.Logger

	// Counters record what happened here, for the summary logged when the
	// connection closes.
	Counters Counters

	// RecvSignature is the signature we generate and expect the client to
	// quote back to us.
	RecvSignature uint32

	// PrincipalID is the Quazal account this connection is bound to.
	PrincipalID uint32

	// Name is the account name the client logged in with.
	Name string

	// PlayerVPort and PlayerSessionID are the virtual port and session ID this
	// connection's own RMC traffic carries, remembered the first time that
	// traffic is seen -- not at SYN, whose SessionID field is always zero; the
	// real value only ever appears on DATA packets once CONNECT has finished.
	// Ordinary responses echo the SessionID off the specific inbound packet
	// being answered; these fields are what a server-initiated push needs,
	// since it has no inbound packet to echo. Nothing about PlayerVPort is
	// negotiated -- it is simply whatever the client chose -- so there is no
	// way to know either field before that first packet, which is why a
	// server-initiated push into this connection (see PushRequest) has to
	// wait for one.
	PlayerVPort     prudp.VPort
	PlayerSessionID uint8

	// sigs holds, per virtual port, the connection signature the client
	// offered in its CONNECT on that port, which is what we must stamp on
	// everything we send to that port. Keyed by the port number actually
	// observed rather than split into a player slot and a telemetry slot,
	// because 14 and 15 are not roles: they are two numbers the client hands
	// out per connection, and which one the game gets varies from boot to
	// boot (see rememberPlayerRoute for the capture establishing that). The
	// port number itself is the only thing that identifies a substream.
	sigs map[uint8]uint32

	// Outgoing sequence numbers, one counter per (virtual port, reliability)
	// pair.
	//
	// Two independent things divide the space: each virtual port is its own
	// connection, and within one, the reliable and unreliable substreams are
	// numbered separately. Drawing a reliable packet's number from the
	// unreliable counter leaves the client waiting for a sequence number that
	// will never arrive, which is exactly what a stalled fragmented transfer
	// looks like.
	mu      sync.Mutex
	seq     map[seqKey]uint16
	pending map[pendingKey]*pending

	// inbound holds messages arriving in fragments, one per virtual port.
	inbound map[uint8]*reassembly

	// lastIn is when this connection last received a datagram, as Unix
	// nanoseconds, stamped on the receive path (see Server.handleDatagram).
	// It is how ByPID tells a live connection from a dead one when a
	// principal holds several: a live game connection is heard from
	// continuously -- a keepalive at least every ten seconds -- while an
	// entry orphaned by an unclean drop goes silent, and only a DISCONNECT
	// ever removes an entry from the registry. An atomic because it is
	// written per-datagram, where taking mu would put every reader behind
	// the receive path.
	lastIn atomic.Int64

	// sending serialises fragmented responses. Two of them running at once
	// interleave their sequence numbers on the same substream, and the client
	// reassembles the mixture into nonsense. The client repeats a request it
	// believes went unanswered, so overlapping sends are the normal case rather
	// than a rare one.
	sending sync.Mutex
}

// seqKey names one outgoing sequence counter: one virtual port's reliable or
// unreliable substream. This used to be an index derived from "is the port
// 14", which was safe only while every connection's ports happened to be
// exactly 14 and 15 -- keying by the observed port number carries no such
// assumption.
type seqKey struct {
	vport    uint8
	reliable bool
}

// NextSequence returns the next outgoing sequence number for a virtual port's
// reliable or unreliable substream.
func (c *Connection) NextSequence(vport uint8, reliable bool) uint16 {
	c.mu.Lock()
	defer c.mu.Unlock()

	if c.seq == nil {
		c.seq = make(map[seqKey]uint16)
	}
	key := seqKey{vport, reliable}
	v := c.seq[key]
	if v == 0 {
		v = 1
	}
	c.seq[key] = v + 1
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
// Only the given port is reset. Each virtual port is an independent connection
// that restarts on its own, and clearing the others would break whichever was
// still healthy.
func (c *Connection) resetVPort(vport uint8) {
	c.mu.Lock()
	defer c.mu.Unlock()

	delete(c.seq, seqKey{vport, false})
	delete(c.seq, seqKey{vport, true})

	for key := range c.pending {
		if key.vport == vport {
			delete(c.pending, key)
		}
	}
	c.dropReassembly(vport)
	delete(c.sigs, vport)
}

// SignatureFor returns the signature to stamp on packets sent to a virtual
// port, or zero when no CONNECT has offered one on that port. Quoting the
// wrong one makes the client discard the packet.
func (c *Connection) SignatureFor(vport uint8) uint32 {
	c.mu.Lock()
	defer c.mu.Unlock()
	return c.sigs[vport]
}

// setSignature records the connection signature the client offered at CONNECT
// on one virtual port, under the port it actually arrived on.
func (c *Connection) setSignature(vport uint8, sig uint32) {
	c.mu.Lock()
	defer c.mu.Unlock()
	if c.sigs == nil {
		c.sigs = make(map[uint8]uint32)
	}
	c.sigs[vport] = sig
}

// identify records who this connection is acting as and folds that identity
// into its logger, so that every line logged afterwards names the player
// without the call site having to know it.
//
// Identity arrives in one of two ways — a login on this port, or a ticket
// presented at CONNECT — and both come through here so that neither has to
// remember to update the logger.
func (c *Connection) identify(pid uint32, name string) {
	c.mu.Lock()
	defer c.mu.Unlock()

	if pid == 0 || (c.PrincipalID == pid && c.Name == name) {
		return
	}
	c.PrincipalID = pid
	c.Name = name
	c.Log = c.logLocked().With("principal", pid, "player", name)
}

// rememberPlayerRoute records the player substream's virtual port and session
// ID, from its own RMC traffic (not from SYN, whose SessionID field is always
// zero -- the real value is only ever seen on DATA packets once CONNECT has
// finished). It updates on every call rather than only the first, so a
// reconnect's new session ID replaces the old one rather than going stale.
//
// It takes the port the traffic actually arrived on, whatever that port is.
// This used to skip port 14 on the grounds that telemetry connects there --
// the same wrong assumption onConnect's ticket handling used to make, and
// wrong for the same reason: 14 and 15 are not roles, they are two numbers the
// client hands out per connection, and which one the game gets varies from one
// boot to the next. Established from the capture of 2026-08-23 09:39 (both
// ref/captures/20260823-093904-rdv.acbcap and the run log beside it): one
// player's game ran its whole session on RVSec:15 while the other, after a
// reconnect, ran on RVSec:14 -- CONNECT ticketed for principal 65537 on
// port 14, then every GameSession and ContactsExtensions call of that match on
// port 14 -- and its own telemetry (TrackingExt.IsTrackingSessionActive) came
// up the same substream. The secure endpoint opens exactly one substream per
// connection; only the auth endpoint carries the telemetry pseudo-user's own,
// and nothing is ever pushed into an auth connection.
//
// While the exclusion stood, that player's route stayed unset, so every
// NATTraversalRelay introduction aimed at them failed with "has no known
// virtual port yet" and the peers were never introduced -- which is what a
// contact stuck on UNREACHABLE, and a join that never completes, look like.
func (c *Connection) rememberPlayerRoute(v prudp.VPort, sessionID uint8) {
	c.mu.Lock()
	defer c.mu.Unlock()
	c.PlayerVPort = v
	c.PlayerSessionID = sessionID
}

// touch records that a datagram just arrived on this connection.
func (c *Connection) touch() {
	c.lastIn.Store(time.Now().UnixNano())
}

// playerRoute returns the remembered player virtual port and session ID, or
// the zero values if the player substream has not carried RMC traffic yet.
func (c *Connection) playerRoute() (prudp.VPort, uint8) {
	c.mu.Lock()
	defer c.mu.Unlock()
	return c.PlayerVPort, c.PlayerSessionID
}

// logger returns this connection's scoped logger.
func (c *Connection) logger() *slog.Logger {
	if c == nil {
		return slog.Default()
	}
	c.mu.Lock()
	defer c.mu.Unlock()
	return c.logLocked()
}

func (c *Connection) logLocked() *slog.Logger {
	if c.Log == nil {
		return slog.Default()
	}
	return c.Log
}

// Registry holds the live connections.
type Registry struct {
	mu sync.Mutex
	by map[string]*Connection

	// log is the base that every connection's scoped logger derives from.
	log *slog.Logger

	nextSignature uint32
}

// NewRegistry returns an empty registry whose connections log through base.
//
// The signature counter starts where the reference server's does. Nothing is
// known to depend on the particular values, but matching them removes a
// variable when comparing traffic against a known-good session.
func NewRegistry(base *slog.Logger) *Registry {
	if base == nil {
		base = slog.Default()
	}
	return &Registry{
		by:            make(map[string]*Connection),
		log:           base,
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
		Log:           r.log.With("peer", key),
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

// ByPID returns the live connection for a principal, if one is currently
// connected as that principal.
//
// Unlike Get and Lookup this scans every connection rather than keying by
// address, since nothing else needs it: a connection is looked up by address
// on every packet, but by identity only when introducing two peers for NAT
// traversal, which is comparatively rare.
//
// One principal holding more than one connection here is observed, not
// hypothetical -- see runtime/logs/acbserver-20260823-074312.log, where
// principal 65536's connection at 172.18.0.1:45966 was last heard from at
// 08:06:51, never sent a DISCONNECT (only a DISCONNECT removes an entry, so
// an unclean drop leaves its entry behind indefinitely), and was still
// registered while 172.18.0.1:52590, :34241 and :47889 each presented the
// same principal's ticket from 08:31 onward. A map is scanned in no
// particular order, so an entry that cannot be pushed into must not be
// allowed to shadow the one that can, and the cost of getting this wrong is
// a push into a dead entry -- indistinguishable from the server never having
// answered.
//
// Two rules pick the winner, both read off what the wire actually showed.
// First, a connection that has carried RMC traffic (and so has a known
// route, see rememberPlayerRoute) wins over one that has not. Second --
// because in the log above the orphaned entry had carried a full session's
// RMC traffic, so route-presence alone leaves map order to decide -- among
// route-holders the one heard from most recently wins: a live game
// connection is heard from continuously (a keepalive at least every ten
// seconds), while a dead entry has been silent since its game went away.
func (r *Registry) ByPID(pid uint32) (*Connection, bool) {
	if pid == 0 {
		return nil, false
	}
	r.mu.Lock()
	defer r.mu.Unlock()

	var best, fallback *Connection
	for _, c := range r.by {
		if c.PrincipalID != pid {
			continue
		}
		if vport, _ := c.playerRoute(); vport == (prudp.VPort{}) {
			fallback = c
			continue
		}
		if best == nil || c.lastIn.Load() > best.lastIn.Load() {
			best = c
		}
	}
	if best != nil {
		return best, true
	}
	return fallback, fallback != nil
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

	// LocalPort is the UDP port this endpoint listens on, which is half of the
	// connection signature the client expects to see on everything we send.
	// Zero disables the derivation and falls back to what the handshake stored.
	LocalPort uint16

	// OnPrincipalGone is told when a principal's last connection here is gone,
	// on both paths -- the graceful DISCONNECT and the silence reap (see
	// reap.go). It is how the sessions a vanished player hosted or joined get
	// cleaned up without this layer knowing what a session is: cmd/acbserver
	// wires it to the GameSession registry, and only on the secure endpoint,
	// since the auth endpoint's connections come and go while the game plays
	// on. Nil means nobody is interested, which is every test's case.
	//
	// It reports whether the departure removed anything. That answer is what
	// the reaper's log level hangs off: a reap that cost the player something
	// is a warning, a reap of a connection that owned nothing is routine --
	// see reapSilent for why that is the dividing line.
	OnPrincipalGone func(pid uint32) (removedSomething bool)

	// Principals decides whether a client may identify itself as a principal
	// its own ticket does not name. Zero is PrincipalOff, so a Handshake
	// nobody configured behaves as this server always did; cmd/acbserver sets
	// it explicitly from ACB_CONNECT_PRINCIPAL.
	Principals PrincipalMode

	// ReapAfter is how long a connection may be silent before the reaper
	// treats its client as gone. Zero selects the measured default (see
	// reapAfterDefault); negative disables reaping entirely.
	ReapAfter time.Duration

	// OnPresence is handed, on an interval, the principals this endpoint has
	// lately heard from. It is how the Uplay overlay's HTTP surface -- a
	// separate process, sharing only the database file -- can tell a session
	// token belonging to a console that is switched on from one that leaked
	// into a log months ago; cmd/acbserver wires it to the player database,
	// and only on the secure endpoint, for the same reason OnPrincipalGone is
	// wired there. Nil means presence is not recorded at all, which is the
	// default and costs nothing: RunPresence does not even start.
	//
	// This layer must not know what a database is (constraint 3 in
	// docs/accounts.md), which is why it is a hook rather than a store.
	OnPresence func(ctx context.Context, seen []Presence)

	// OnPresenceGone is told that a principal has no connection here any more,
	// so their presence can be dropped rather than left to age out of the
	// grace window. It is called from principalGone, the single point both
	// departure paths -- the graceful DISCONNECT and the silence reap --
	// converge on, so a console that says goodbye stops vouching for its own
	// session token immediately.
	OnPresenceGone func(ctx context.Context, pid uint32)

	// stale remembers which (peer, virtual port) pairs have already been
	// reported as belonging to a session this process never established, so a
	// client retransmitting twenty times is logged once.
	staleMu sync.Mutex
	stale   map[staleKey]bool
}

// staleKey identifies a connection we have already complained about.
type staleKey struct {
	peer  string
	vport uint8
}

// isStale reports whether a packet belongs to a session this process never
// established, and says so once per virtual port.
//
// SYN and CONNECT are how a session is established, so they are never stale.
// Everything else needs a stored signature, and the absence of one means the
// handshake never happened here: Registry.Get opens a fresh Connection with
// both signatures zero, so this is exactly the condition.
func (h *Handshake) isStale(ctx context.Context, peer net.Addr, p *prudp.Packet) bool {
	switch p.Type {
	case prudp.TypeSyn, prudp.TypeConnect:
		// How a session is established, so never stale by definition.
		return false
	case prudp.TypeDisconnect:
		// The client saying goodbye. There is no handler to run and nothing to
		// replay, and dropping it would lose the connection summary and leave
		// the entry in the registry -- so it is handled whatever we know about
		// the session.
		return false
	}

	// A peer with no connection at all is the same case and more so: nothing
	// here has ever spoken to it. Lookup rather than Get, so that noticing this
	// does not itself create the entry.
	if conn := h.Registry.Lookup(peer); conn != nil && conn.SignatureFor(p.Source.Port) != 0 {
		return false
	}

	h.staleMu.Lock()
	key := staleKey{peer: peer.String(), vport: p.Source.Port}
	first := !h.stale[key]
	if first {
		if h.stale == nil {
			h.stale = map[staleKey]bool{}
		}
		h.stale[key] = true
	}
	h.staleMu.Unlock()

	// Once per virtual port, not once per packet: the client sends twenty of
	// these and twenty identical lines would bury the one that matters.
	if first {
		h.logger().WarnContext(ctx, "packet for a session this process never established",
			"peer", peer, "vport", p.Source, "type", p.Type,
			"signature", fmt.Sprintf("%#08x", p.Signature),
			"session", p.SessionID,
			"why", "the server was almost certainly restarted while the game was running",
			"note", "dropped rather than answered; the client gives up after 20 attempts and re-bootstraps, recovering in roughly 40 seconds")
	}
	return true
}

// logger falls back to the default when none was configured.
func (h *Handshake) logger() *slog.Logger {
	if h.Log != nil {
		return h.Log
	}
	return slog.Default()
}

// derivedSignature is the connection signature the client will accept from this
// endpoint.
//
// **There is no per-session secret in it.** The client computes what it expects
// from the address the datagram arrived from, in four instructions at 0x1422410
// of the disc mp_scimitar_fin.elf (runtime), byte-identical in every other
// build:
//
//	slwi r5,r5,16 ; or r5,r5,r4 ; clrldi r3,r5,32 ; blr
//
// which is (udp_port << 16) | ipv4_address. It ignores its own `this` argument.
// So the value is public, derived from our address, and computable with no
// state at all -- which is what makes a server restart survivable rather than
// something to sit out.
//
// Confirmed against captures: 127.0.0.1:21030 gives 0x7f260001 and :21031 gives
// 0x7f270001, both reproduced exactly.
//
// Returns zero when there is nothing to derive from, and the caller then keeps
// whatever the handshake stored.
func (h *Handshake) derivedSignature() uint32 {
	if h.LocalPort == 0 {
		return 0
	}
	ip := net.ParseIP(h.Config.Advertise)
	if ip == nil {
		return 0
	}
	v4 := ip.To4()
	if v4 == nil {
		return 0
	}
	return uint32(h.LocalPort)<<16 | binary.BigEndian.Uint32(v4)
}

// NewHandshake builds a Handshake with the default session key.
func NewHandshake(codec *prudp.Codec, log *slog.Logger) *Handshake {
	return &Handshake{
		Codec:      codec,
		Registry:   NewRegistry(log),
		Log:        log,
		SessionKey: defaultSessionKey,
	}
}

// HandlePacket implements Handler.
func (h *Handshake) HandlePacket(ctx context.Context, r Responder, peer net.Addr, p *prudp.Packet) error {
	// Acknowledgements need no reply; treating one as a fresh packet would
	// bounce traffic back and forth forever. They do retire whatever they
	// acknowledge, which is what stops it being resent.
	if p.Flags.Has(prudp.FlagAck) {
		h.noteAck(peer, p)
		return nil
	}

	// A packet on a connection this process never established. Almost always
	// the server restarting under a running game: the console carries on
	// talking to a session that existed a moment ago and has no idea anything
	// changed.
	//
	// It is dropped rather than answered, and that is deliberate. The client
	// gives up after exactly twenty attempts and re-bootstraps about ten
	// seconds later, so it heals itself in roughly forty seconds -- but only
	// while it is still retransmitting. Acknowledging without being able to
	// answer would stop the retransmissions and there is no call deadline above
	// this layer, so a self-healing forty seconds would become a permanent
	// hang.
	//
	// **The reason to drop rather than merely not answer is the handler.**
	// Dispatching ran the call on every retransmission: twenty executions of
	// UpdateSaveGame and fourteen of GetACPLCash have been observed. Those are
	// reads and nothing came of it, but a handler that spends units or writes a
	// save would have applied it twenty times to a session that will never see
	// the reply.
	if h.isStale(ctx, peer, p) {
		return nil
	}

	switch p.Type {
	case prudp.TypeSyn:
		return h.reply(r, peer, h.onSyn(ctx, peer, p))
	case prudp.TypeConnect:
		reply, err := h.onConnect(ctx, peer, p)
		if err != nil {
			return err
		}
		return h.reply(r, peer, reply)
	case prudp.TypeData:
		return h.onData(ctx, r, peer, p)
	case prudp.TypePing:
		return h.reply(r, peer, h.ack(peer, p))
	case prudp.TypeDisconnect:
		// The summary is the point of the counters: it turns "did the transport
		// behave?" from an investigation into a line. Logged before the
		// connection is dropped, since removing it discards the numbers.
		conn := h.Registry.Get(peer)
		attrs := append([]any{"healthy", conn.Healthy()}, conn.Summary()...)
		if conn.Healthy() {
			conn.logger().InfoContext(ctx, "client disconnected", attrs...)
		} else {
			// Something went unacknowledged or was abandoned. That is a
			// transport fault and it should not be reported at the same level
			// as an ordinary goodbye.
			conn.logger().WarnContext(ctx, "client disconnected with unfinished business", attrs...)
		}
		// Removal and the principal-gone cleanup are deferred so the goodbye is
		// acknowledged first. principalGone is the same call the silence reap
		// makes (see reap.go), which is what keeps the two paths one path: a
		// player's sessions are cleaned up identically whether their client
		// said goodbye or simply stopped existing.
		defer func() {
			h.Registry.Remove(peer)
			h.principalGone(ctx, conn)
		}()
		return h.reply(r, peer, h.ack(peer, p))
	default:
		// USER, ROUTE and RAW: the client neither sends nor expects them (see
		// the PacketType comment in prudp), so they are dropped. Logged
		// rather than silently discarded -- that assumption has never been
		// tested against a real client, and if it is ever wrong this is the
		// only place that would show it.
		h.logger().WarnContext(ctx, "packet type not handled",
			"peer", peer, "type", p.Type, "flags", p.Flags,
			"payload", fmt.Sprintf("%x", p.RawPayload))
		return nil
	}
}

// onSyn opens a connection and offers the client our signature.
func (h *Handshake) onSyn(ctx context.Context, peer net.Addr, p *prudp.Packet) *prudp.Packet {
	conn := h.Registry.Get(peer)

	// A SYN opens a connection, including when one was already open on this
	// port: the client reuses its address across restarts, so this is how a
	// restart presents. Everything numbered against the previous session has to
	// go.
	conn.resetVPort(p.Source.Port)

	conn.logger().InfoContext(ctx, "SYN",
		"vport", p.Source,
		"signature", fmt.Sprintf("%#08x", conn.RecvSignature))

	reply := h.ack(peer, p)
	reply.ConnectionSignature = conn.RecvSignature
	return reply
}

// onConnect completes the handshake by answering the client's challenge.
func (h *Handshake) onConnect(ctx context.Context, peer net.Addr, p *prudp.Packet) (*prudp.Packet, error) {
	conn := h.Registry.Get(peer)
	log := conn.logger()

	// The client's connection signature is what we must quote back on
	// everything we send to this port from now on. Stored under the port the
	// CONNECT arrived on: each virtual port is its own connection with its
	// own signature, and this used to sort the value into a "player" slot and
	// a "telemetry" slot by whether the port was 14 -- the same 14/15-as-roles
	// assumption rememberPlayerRoute documents as wrong.
	conn.setSignature(p.Source.Port, p.ConnectionSignature)

	// The client just told us what it computed, so check our derivation against
	// it. This is the one thing that can break the derivation: a source address
	// that differs from what the bootstrap advertised -- a multi-homed host, or
	// a wildcard bind answering on another interface. Better to say so here
	// than to have replies silently dropped after the next restart.
	if want := h.derivedSignature(); want != 0 && want != p.ConnectionSignature {
		log.WarnContext(ctx, "the client's connection signature is not the one we derive",
			"client", fmt.Sprintf("%#08x", p.ConnectionSignature),
			"derived", fmt.Sprintf("%#08x", want),
			"advertise", h.Config.Advertise, "localPort", h.LocalPort,
			"note", "the derivation is (port<<16)|ipv4 of the address the client sees us on; replies would be dropped if this process restarted")
	}

	reply := h.ack(peer, p)
	reply.Type = prudp.TypeConnect
	reply.Signature = p.ConnectionSignature
	reply.ConnectionSignature = conn.RecvSignature

	if len(p.RawPayload) == 0 {
		log.InfoContext(ctx, "CONNECT (no challenge)", "vport", p.Source)
		return reply, nil
	}

	// The CONNECT payload is encrypted and compressed like any other packet on
	// the secure stream, so it has to be unsealed before the challenge inside
	// can be read. A failure here means the stream key is wrong, which is
	// worth saying plainly because it is the likeliest thing to be wrong.
	if err := h.Codec.Unseal(p); err != nil {
		log.WarnContext(ctx, "CONNECT payload could not be decrypted; the RC4 key is probably wrong",
			"vport", p.Source, "err", err,
			"hex", fmt.Sprintf("%x", p.RawPayload))
		return reply, nil
	}

	payload, err := prudp.ParseConnectPayload(p.Payload, h.Codec.ByteOrder)
	if err != nil {
		log.WarnContext(ctx, "CONNECT payload could not be split",
			"vport", p.Source, "err", err,
			"hex", fmt.Sprintf("%x", p.Payload))
		return reply, nil
	}

	ticket := h.sessionKeyFor(ctx, log, payload.TicketBody)

	challenge, err := payload.Open(ticket.key, h.Codec.ByteOrder)
	if err != nil {
		log.WarnContext(ctx, "CONNECT challenge could not be decrypted",
			"vport", p.Source, "err", err, "payload", payload.String())
		return reply, nil
	}

	// Every port is answered the same way. There is exactly one CONNECT-response
	// verifier in the client, at 0x13f3290, it has exactly one caller, and it
	// compares against `challenge + 1` unconditionally -- there is no
	// port-specific branch to match.
	//
	// This used to special-case the telemetry port with a fixed answer taken
	// from the reference server. That constant was one recorded session's
	// challenge plus one, and it survived only because it was never used: the
	// telemetry port opens with an empty CONNECT and returns above, so the
	// branch never ran. Our own logs show it -- seven telemetry CONNECTs, all
	// with no challenge, against two on the player port carrying one.
	answer := challenge.Answer()

	// A ticket is the second way identity reaches a connection, and it is how
	// the secure port learns who the client is without having witnessed the
	// login that happened on the other port.
	//
	// This is not conditional on the virtual port. It used to skip port 14 on
	// the grounds that telemetry connects there, but the telemetry CONNECT
	// carries no payload and has already returned above -- so the only thing
	// the condition ever excluded was a real ticketed login that happened to
	// arrive on that port. The Uplay browser is exactly that: it connects on
	// 14 with a ticket, and dropping its identity left UbiAccountManagement
	// answering with an empty account, which is as good as never signing in.
	//
	// Which principal this connection is, and who gets to decide.
	//
	// The challenge carries a principal the client wrote into its own
	// plaintext. The ticket body carries one this server sealed at login and
	// the client cannot alter. Where both exist they should agree, and until
	// 2026-08-26 they were only compared and logged -- rightly, because
	// RequestTicket sealed whatever principal its caller asked for, so a match
	// was two client-chosen values agreeing. That is closed: a ticket is now
	// issued only for the principal that logged in on the connection asking,
	// so the sealed value is something this server established.
	//
	// **Enforcing therefore means preferring the sealed principal, not
	// refusing the connection.** Refusing would strand a console over a
	// disagreement this server can simply answer correctly, and the claim is
	// the half with no evidence behind it. A console that has never disagreed
	// -- which is every session on record -- notices nothing.
	//
	// The unticketed case is the one enforcement actually closes. A CONNECT
	// with no openable ticket is decrypted with the fixed fallback key, which
	// every client has, so a principal claimed there is asserted and nothing
	// more. Under PrincipalEnforce it identifies nobody: the handshake still
	// completes, because answering the challenge costs nothing and a client
	// that is merely out of date should see a working port rather than
	// silence, but the connection carries no identity and the calls that need
	// one will say so.
	identifyAs := challenge.PrincipalID
	switch {
	case ticket.opened && ticket.pid != 0 && challenge.PrincipalID != 0 && ticket.pid != challenge.PrincipalID:
		if h.Principals == PrincipalEnforce {
			identifyAs = ticket.pid
		}
		log.WarnContext(ctx, "CONNECT claims a principal the ticket was not sealed for",
			"peer", peer, "vport", p.Source,
			"claimed", challenge.PrincipalID, "sealed", ticket.pid,
			"identifiedAs", identifyAs, "mode", h.principalMode(),
			"note", "the sealed principal is the one this server issued the ticket for; the claimed one is the client's own word")

	case !ticket.opened && challenge.PrincipalID != 0:
		if h.Principals == PrincipalEnforce {
			identifyAs = 0
		}
		log.WarnContext(ctx, "CONNECT claims a principal with no ticket behind it",
			"peer", peer, "vport", p.Source,
			"claimed", challenge.PrincipalID, "identifiedAs", identifyAs,
			"ticketBody", len(payload.TicketBody), "expired", ticket.expired, "mode", h.principalMode(),
			"note", "the fixed fallback key decrypted this, and every client has it, so the claim is asserted and nothing more -- an expired ticket reads this way too")
	}

	// identify ignores a zero principal, so an unidentified CONNECT still
	// costs nothing here.
	conn.identify(identifyAs, conn.Name)

	log.InfoContext(ctx, "CONNECT",
		"vport", p.Source,
		"principal", challenge.PrincipalID, "cid", challenge.ConnectionID,
		"principalFrom", principalSource(ticket.opened, identifyAs, ticket.pid),
		"challenge", fmt.Sprintf("%#08x", challenge.Challenge),
		"answer", fmt.Sprintf("%#08x", answer),
		"ticketBody", len(payload.TicketBody), "fromTicket", ticket.opened)

	reply.Payload = prudp.EncodeChallengeAnswer(answer, h.Codec.ByteOrder)
	return reply, nil
}

// ticketIdentity is what a forwarded ticket body yielded. It is a struct
// rather than a row of bare return values because the caller needs the sealed
// principal alongside the key, and three anonymous results at a call site say
// nothing about which is which.
type ticketIdentity struct {
	// key decrypts the CONNECT challenge. It is the ticket's own when one was
	// opened and the fixed fallback otherwise, so the caller can decrypt
	// either way without asking which it got.
	key []byte

	// pid is the principal this server sealed the ticket for. Zero when no
	// ticket was opened.
	//
	// **It is not yet a statement about identity that a client cannot write.**
	// The seal is unforgeable -- it is an AEAD under a secret the client does
	// not have -- but Authentication.RequestTicket seals whatever source
	// principal the caller asks for, so a client that wants this to agree with
	// its claim can simply request a ticket for the identity it intends to
	// claim. What this proves today is that the ticket came from us and has
	// not been altered, not who asked for it. Closing that is a change in
	// internal/services, recorded in docs/accounts.md under Still open, and it
	// has to land before a mismatch here can mean anything.
	pid uint32

	// opened says the body was one of ours and still valid. False means the
	// fallback key is in use and there is no sealed principal to compare
	// against -- the case a future enforcement would have to decide about
	// separately, since it is also how a client that presents no ticket at all
	// arrives here.
	opened bool

	// expired distinguishes a body this server did seal and that has merely
	// aged out from one that does not authenticate at all, which is what every
	// outstanding ticket becomes when the server restarts and regenerates its
	// secret. The two look identical in the log otherwise, and an operator
	// reading the warning needs to know which of the two they are seeing.
	expired bool
}

// sessionKeyFor recovers the session key and the sealed principal from a
// forwarded ticket body.
//
// If the body cannot be opened the fixed fallback key is used, which keeps a
// client that presents something unexpected from being stranded and makes the
// failure visible in the log rather than silent.
func (h *Handshake) sessionKeyFor(ctx context.Context, log *slog.Logger, body []byte) ticketIdentity {
	if h.Sealer == nil || len(body) == 0 {
		return ticketIdentity{key: h.SessionKey}
	}

	data, err := h.Sealer.Open(body)
	if err != nil {
		log.WarnContext(ctx, "ticket body could not be opened; falling back to the fixed session key",
			"err", err, "bytes", len(body))
		return ticketIdentity{key: h.SessionKey, expired: errors.Is(err, auth.ErrTicketExpired)}
	}
	return ticketIdentity{key: data.SessionKey, pid: data.PID, opened: true}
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
	// Derived rather than echoed. Quoting the incoming signature sends the
	// client a value it computed for *itself*, which it discards -- and after a
	// server restart it is worse than that: the stored signature is zero, so
	// this used to fall back to the previous process's value and every reply
	// died at the client's first gate, before any timestamp or counter was
	// touched. Indistinguishable from silence, and it looked like a protocol
	// fault in whichever method happened to be in flight.
	signature := h.derivedSignature()
	if signature == 0 {
		signature = p.Signature
	}
	if conn := h.Registry.Lookup(peer); conn != nil {
		// What the handshake stored still wins when it has one: it is what the
		// client actually sent, and the derivation is only as good as the
		// address we were configured to advertise.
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
	h.countOut(peer, len(raw))
	return r.Send(peer, raw)
}

// countOut records an outbound datagram against its connection. Lookup rather
// than Get, so that counting never opens a connection as a side effect.
func (h *Handshake) countOut(peer net.Addr, n int) {
	if c := h.Registry.Lookup(peer); c != nil {
		c.Counters.PacketsOut.Add(1)
		c.Counters.BytesOut.Add(uint64(n))
	}
}
