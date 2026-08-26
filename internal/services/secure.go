package services

import (
	"context"
	"fmt"
	"math/rand/v2"
	"net"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/comradesean/acb-server/internal/npticket"
	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

// Secure method IDs.
const (
	MethodSecureRegister   = 1
	MethodSecureRegisterEx = 4
)

// Secure implements protocol 0x0B.
//
// Registration is how a client publishes the addresses other players can reach
// it on. The server records them and reports back the address it actually saw
// the packets arrive from, which is what makes peer-to-peer work across NAT:
// the client cannot know its own public address, but we can.
type Secure struct {
	Stations *Stations

	// LinkNPAccount records the network account identifier carried by the
	// registration ticket against the caller's principal.
	//
	// This is the only place that identifier is ever offered to us: it is in
	// the ticket and nowhere else in the protocol. When nil it is decoded for
	// the log and then lost, which is what this server did until the
	// leaderboards needed an identity that survives an online-ID change.
	LinkNPAccount func(ctx context.Context, principal uint32, npAccount uint64) error

	// Tickets checks the signature on the registration ticket before its
	// identity is believed.
	//
	// It is here because linking np_account to a principal is an identity
	// decision: whatever the ticket says gets written against the caller's
	// account and everything keyed on that identifier afterwards follows it.
	// A nil verifier, or one in npticket.ModeOff, checks nothing -- which is
	// what this server did before there was a checker.
	Tickets *npticket.Verifier

	// NPAccountFor reports the network account a principal is already bound
	// to, or zero when it has none yet.
	//
	// This is what a registration ticket is checked against: the principal
	// came from a typed name and is not proof of anything, while the account
	// id in a verified ticket is. Nil disables the check entirely.
	NPAccountFor func(ctx context.Context, principal uint32) (uint64, error)

	// Identities decides what happens when the two disagree. Zero is
	// IdentityOff, so a Secure nobody configured behaves as before;
	// cmd/acbserver sets it from ACB_TICKET_IDENTITY.
	Identities IdentityMode

	// PeerPort corrects the port in every address the client publishes. See
	// PeerPortRemap.
	PeerPort PeerPortRemap
}

// NewSecure builds the service.
func NewSecure(stations *Stations) *Secure {
	// PeerPort defaults off; see EnvPeerPortRemap for why this is opt-in
	// rather than assumed. cmd/acbserver sets it explicitly from
	// ACB_PEER_PORT_REMAP after construction.
	return &Secure{Stations: stations}
}

// Service returns the RMC registration.
func (s *Secure) Service() *rmc.Service {
	return &rmc.Service{
		Protocol: rmc.ProtoSecure,
		Methods: map[uint32]rmc.MethodHandler{
			MethodSecureRegister:   s.register,
			MethodSecureRegisterEx: s.registerEx,
		},
		Names: map[uint32]string{
			MethodSecureRegister:   "Register",
			MethodSecureRegisterEx: "RegisterEx",
		},
	}
}

// register handles Register(qlist<StationURL> urls).
func (s *Secure) register(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	urls, err := readStationURLs(qtypes.NewReader(req.Body), s.PeerPort)
	if err != nil {
		return nil, err
	}
	return s.registerResponse(ctx, urls, nil)
}

// registerEx handles RegisterEx(qlist<StationURL> urls, AnyData loginData).
//
// The PS3 build sends a SonyNPTicket as the login data. Under RPCS3 it is
// signed by RPCN, whose public key is published, so the signature can be and
// -- depending on Tickets' mode -- is checked before the identity in it is
// recorded.
func (s *Secure) registerEx(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	r := qtypes.NewReader(req.Body)

	urls, err := readStationURLs(r, s.PeerPort)
	if err != nil {
		return nil, err
	}

	// The login data is optional in practice; a client that omits it should
	// still be able to register.
	login, err := r.AnyData()
	if err != nil {
		ctx.Logger().Debug("RegisterEx carried no readable login data", "err", err)
	}

	return s.registerResponse(ctx, urls, login)
}

// registerResponse records the client's addresses and reports back the one we
// observed.
func (s *Secure) registerResponse(ctx *rmc.Context, urls []*qtypes.StationURL, login *qtypes.AnyData) ([]byte, error) {
	pid := callerPID(ctx)

	// The address the packets actually came from, which is the one other peers
	// must use. A client behind NAT reports its private address and cannot know
	// this one.
	public := publicStationURL(ctx.Peer, urls)

	station := s.Stations.Register(pid, ctx.Peer, urls, public)

	attrs := []any{
		"peer", ctx.Peer,
		"principal", pid,
		"connectionID", station.ConnectionID,
		"public", public.String(),
	}
	for i, u := range urls {
		attrs = append(attrs, fmt.Sprintf("url%d", i), u.String())
	}
	var ticket *npticket.Ticket
	if login != nil {
		var described []any
		described, ticket = describeLogin(ctx, login)
		attrs = append(attrs, "loginData", login.ClassName)
		attrs = append(attrs, described...)
	}
	if ticket != nil {
		// A ticket whose signature is refused is dropped rather than
		// corrected: registration still succeeds -- the addresses are the
		// client's own and are what this call is for -- but nothing is
		// recorded from a ticket this server will not vouch for.
		result, admit := s.Tickets.Admit(ctx.Logger(), ticket, "principal", pid, "peer", ctx.Peer)
		attrs = append(attrs, "npSignature", result.String())
		if !admit {
			ticket = nil
		}
	}
	ctx.Logger().Info("station registered", attrs...)

	if err := s.holdToIdentity(ctx, pid, ticket); err != nil {
		return nil, err
	}
	s.recordNPAccount(ctx, pid, ticket)

	w := qtypes.NewWriter()
	w.U32(rmc.ResultSuccess)
	w.U32(station.ConnectionID)
	w.StationURL(public)
	return w.Bytes(), nil
}

// holdToIdentity checks the account in a registration ticket against the one
// this principal already belongs to, and refuses the registration when they
// disagree and the operator has asked for that.
//
// **Compared by account id, not by name.** recordNPAccount compares the
// ticket's online ID against the session name, which is the right check for
// "is this ticket describing this session" but the wrong one for identity: an
// online ID can be changed on RPCN, while the numeric account id is what
// survives it -- and is the reason that column exists at all.
//
// The first ticket a principal presents binds it. There is nothing to check
// against before that, and a console that has been playing since before any of
// this existed has no binding either; both bind on first sight and are held to
// it afterwards. That is trust-on-first-use, and it is worth naming as such:
// it does not establish who the first ticket belonged to, only that everything
// afterwards has to be the same player.
func (s *Secure) holdToIdentity(ctx *rmc.Context, pid uint32, ticket *npticket.Ticket) error {
	if s.Identities == IdentityOff || s.NPAccountFor == nil || pid == 0 {
		return nil
	}

	bound, err := s.NPAccountFor(ctx.Context(), pid)
	if err != nil {
		// A lookup that did not run cannot say anybody is an impostor. This
		// server's own fault refuses nobody, the same rule the Uplay session
		// presence check follows.
		ctx.Logger().Error("could not read the network account a principal is bound to",
			"principal", pid, "err", err,
			"note", "admitted -- a failed lookup is not evidence of anything")
		return nil
	}
	if bound == 0 {
		// Nothing to hold it to yet. recordNPAccount binds it below.
		return nil
	}

	switch {
	case ticket == nil:
		// No ticket, or one whose signature this server would not vouch for.
		// A bound principal arriving without one is how the check would be
		// stepped around, so enforcing it has to cover this too.
		ctx.Logger().Warn("a bound principal registered without a usable ticket",
			"principal", pid, "boundTo", bound, "peer", ctx.Peer,
			"mode", s.Identities.String(),
			"note", "nothing here proves this is the same player; the client has always sent a ticket, so this is unexpected")
		if s.Identities == IdentityEnforce {
			return rmc.Error(rmc.ErrCoreAccessDenied)
		}

	case ticket.AccountID != bound:
		// The interesting one: a genuine, correctly signed ticket for a
		// different player. Signature checking cannot catch this, because
		// nothing is forged -- the holder simply logged in under a name that
		// is not theirs, which Login has no way to refuse.
		ctx.Logger().Warn("a ticket names a different network account than the principal is bound to",
			"principal", pid, "boundTo", bound, "ticketAccount", ticket.AccountID,
			"ticketName", ticket.OnlineID, "peer", ctx.Peer,
			"mode", s.Identities.String(),
			"note", "the principal came from a name the client typed and is not proof; the account id in a verified ticket is")
		if s.Identities == IdentityEnforce {
			return rmc.Error(rmc.ErrCoreAccessDenied)
		}
	}
	return nil
}

// recordNPAccount stores the ticket's network account identifier against the
// principal that presented it.
//
// A ticket naming a different player than the session is logged in as is not
// recorded. The mismatch is already reported as suspicious, and writing it
// would attach one player's stable identifier to another player's account --
// the single worst thing this field could be wrong about, since everything
// keyed on it afterwards would follow the mistake.
func (s *Secure) recordNPAccount(ctx *rmc.Context, pid uint32, ticket *npticket.Ticket) {
	if s.LinkNPAccount == nil || ticket == nil || ticket.AccountID == 0 || pid == 0 {
		return
	}
	if ctx.Account != nil && ctx.Account.Name != "" && ctx.Account.Name != ticket.OnlineID {
		ctx.Logger().Warn("not recording a network account identifier from a mismatched ticket",
			"principal", pid, "sessionName", ctx.Account.Name, "ticketName", ticket.OnlineID)
		return
	}
	if err := s.LinkNPAccount(ctx.Context(), pid, ticket.AccountID); err != nil {
		ctx.Logger().Error("could not record a network account identifier",
			"principal", pid, "npAccountID", ticket.AccountID, "err", err)
	}
}

// describeLogin decodes the credentials attached to a registration.
//
// The PS3 build sends a PlayStation Network ticket, which carries the player's
// real network identity. Decoding it is all this does; whether the identity is
// believed is Secure.Tickets' decision, taken by the caller.
func describeLogin(ctx *rmc.Context, login *qtypes.AnyData) ([]any, *npticket.Ticket) {
	if login.ClassName != "SonyNPTicket" {
		return []any{"loginBytes", len(login.Data)}, nil
	}

	ticket, err := npticket.ParseQuazalTicket(login.Data)
	if err != nil {
		ctx.Logger().Warn("could not decode the PlayStation Network ticket",
			"err", err, "bytes", len(login.Data))
		return []any{"loginBytes", len(login.Data)}, nil
	}

	attrs := []any{
		"npOnlineID", ticket.OnlineID,
		"npAccountID", ticket.AccountID,
		"npServiceID", ticket.ServiceID,
		"npRegion", ticket.Region,
		"npIssuer", ticket.IssuerName,
		"npExpires", ticket.ExpiresAt,
	}

	// A mismatch would mean the client logged in under one name and presented
	// a ticket for another. Harmless here, but worth seeing.
	if ctx.Account != nil && ctx.Account.Name != "" && ctx.Account.Name != ticket.OnlineID {
		attrs = append(attrs, "nameMismatch", ctx.Account.Name)
	}
	if ticket.Expired(time.Now()) {
		attrs = append(attrs, "npExpired", true)
	}
	return attrs, ticket
}

// publicStationURL describes where we saw a client connect from.
//
// It CORRECTS the client's own URL rather than building a fresh one. Everything
// in a station URL is consumed by whichever peer is handed it, and only the
// address and port are things the client got wrong -- a machine behind NAT
// reports its private address and cannot know its public one. The scheme, sid,
// stream and any key we do not recognise are the client's own statement about
// how it wants to be addressed, and a URL we invent silently substitutes our
// guesses for all of them.
//
// The stream matters most. A virtual port byte is (stream << 4) | sid, so a URL
// with no stream key resolves to stream 0, which is "unused" rather than a
// transport a peer can send to. The old version of this function set no stream
// at all.
//
// A URL missing entirely is filled in defensively, but that is a fallback for a
// client that published nothing rather than the normal path.
func publicStationURL(peer net.Addr, published []*qtypes.StationURL) *qtypes.StationURL {
	var u *qtypes.StationURL
	if len(published) > 0 && published[0] != nil {
		u = published[0].Clone()
	} else {
		u = qtypes.NewStationURL("prudp")
		// A guess, and only a guess: the sid is the client's own per-boot
		// choice (14 and 15 both occur, see gateway.Connection's sigs comment),
		// and a client that published no URL gave us nothing to read it from.
		// 15 is merely the value most sessions show.
		u.SetInt(qtypes.ParamSID, 15)
	}

	host, port := "0.0.0.0", 0
	if udp, ok := peer.(*net.UDPAddr); ok {
		host, port = udp.IP.String(), udp.Port
	}
	u.Set(qtypes.ParamAddress, host)
	u.SetInt(qtypes.ParamPort, port)

	// Stream 3 is RVSec, which carries RMC, and it is the stream every virtual
	// port we have ever observed uses. Written as a literal rather than through
	// internal/prudp so that this package does not depend on the transport for
	// one number. Supplied only when the client named no stream, so a client
	// asking for a different one keeps it.
	const streamRVSec = 3
	if u.Get(qtypes.ParamStream) == "" {
		u.SetInt(qtypes.ParamStream, streamRVSec)
	}

	// Reachable publicly and behind NAT. Confirmed correct rather than assumed:
	// this was briefly recorded as a defect and is not one.
	u.SetInt(qtypes.ParamType, 3)
	return u
}

// EnvPeerPortRemap names the setting that turns the port correction below on.
// It defaults off: "on" or "rpcs3" enables the correction described at
// RPCS3PeerPortRemap, and "from:to" enables a specific rule instead. Off
// (unset, "off", "none" or "0") is the only correct setting against real
// hardware -- applying this correction there moves a real console's traffic
// to a port nothing is listening on, which is worse than not correcting
// anything at all. This has to be opt-in for exactly that reason: unlike a
// correction that is merely unnecessary when wrong, this one is actively
// harmful when wrong, so guessing RPCS3 by default is not an acceptable
// default the way it once was here.
const EnvPeerPortRemap = "ACB_PEER_PORT_REMAP"

// PeerPortRemap corrects the UDP port a client claims to be reachable on,
// before that claim is republished to any other player.
//
// A station URL is the client's own statement of where its peers should send
// gameplay traffic, and every other value in it is taken at face value here.
// The port is the one thing this build gets wrong, and it gets it wrong for a
// reason that has nothing to do with the protocol: under RPCS3 the emulator
// reserves UDP 3658 for its own PlayStation Network peer-to-peer emulation
// before the game starts, so when the game asks sys_net to bind Quazal's
// default 3658 the emulator quietly binds host port 3659 instead. The game is
// never told, and publishes 3658. Every peer that believes it therefore sends
// its NAT probes and its session traffic to a socket RPCS3 owns and the game
// cannot read, which RPCS3 reports as
//
//	sys_net: Received a P2P packet with no bound target(dst_vport = 20817)
//
// -- 20817 is 0x5151, the first two bytes of a PRUDP header addressed from
// virtual port 0x51 to virtual port 0x51, stream type 5 (NAT), which is a NAT
// probe. See docs/services.md's NATTraversalRelay section.
//
// This is emulator behaviour, not game behaviour, which is why it is a
// correction applied to the claim rather than a change to what the protocol
// means. On real hardware the claim is right and From should be set to zero.
type PeerPortRemap struct {
	// From is the published port to correct. Zero disables the correction.
	From int

	// To is the port to publish in its place.
	To int
}

// RPCS3PeerPortRemap is the correction described above: Quazal's default 3658
// as the client believes it, 3659 as RPCS3 actually bound it.
var RPCS3PeerPortRemap = PeerPortRemap{From: 3658, To: 3659}

// ParsePeerPortRemap reads an ACB_PEER_PORT_REMAP setting: "on" or "rpcs3"
// for RPCS3PeerPortRemap, "from:to" for a specific rule, or an empty value,
// "off", "none" or "0" to disable the correction.
func ParsePeerPortRemap(s string) (PeerPortRemap, error) {
	switch strings.ToLower(strings.TrimSpace(s)) {
	case "", "off", "none", "0":
		return PeerPortRemap{}, nil
	case "on", "rpcs3":
		return RPCS3PeerPortRemap, nil
	}

	from, to, ok := strings.Cut(strings.TrimSpace(s), ":")
	if !ok {
		return PeerPortRemap{}, fmt.Errorf("%q is not a port remap: want from:to", s)
	}
	f, err := strconv.Atoi(from)
	if err != nil || f <= 0 || f > 65535 {
		return PeerPortRemap{}, fmt.Errorf("%q is not a port remap: bad source port %q", s, from)
	}
	t, err := strconv.Atoi(to)
	if err != nil || t <= 0 || t > 65535 {
		return PeerPortRemap{}, fmt.Errorf("%q is not a port remap: bad destination port %q", s, to)
	}
	return PeerPortRemap{From: f, To: t}, nil
}

// String renders the rule the way ParsePeerPortRemap reads it.
func (p PeerPortRemap) String() string {
	if p.From == 0 {
		return "off"
	}
	return strconv.Itoa(p.From) + ":" + strconv.Itoa(p.To)
}

// Apply corrects u's port in place, reporting whether it changed anything.
func (p PeerPortRemap) Apply(u *qtypes.StationURL) bool {
	if p.From == 0 || u == nil || u.Port() != p.From {
		return false
	}
	u.SetInt(qtypes.ParamPort, p.To)
	return true
}

func readStationURLs(r *qtypes.Reader, remap PeerPortRemap) ([]*qtypes.StationURL, error) {
	n, err := r.ListLen()
	if err != nil {
		return nil, fmt.Errorf("reading station URL count: %w", err)
	}
	if n < 0 || n > 64 {
		return nil, fmt.Errorf("implausible station URL count %d", n)
	}

	urls := make([]*qtypes.StationURL, 0, n)
	for i := 0; i < n; i++ {
		u, err := r.StationURL()
		if err != nil {
			return nil, fmt.Errorf("reading station URL %d: %w", i, err)
		}
		remap.Apply(u)
		urls = append(urls, u)
	}
	return urls, nil
}

// Station is a client's published set of addresses.
type Station struct {
	// PID is the principal that registered.
	PID uint32

	// ConnectionID identifies this registration. Peers refer to each other by
	// it when asking the server to broker a connection.
	ConnectionID uint32

	// URLs are the addresses the client published, in the order it gave them.
	URLs []*qtypes.StationURL

	// Public is the address we observed the client connecting from.
	Public *qtypes.StationURL
}

// newConnectionID mints a station's connection identifier.
//
// It must not be zero. The client keeps this as its RVCID, and a non-zero RVCID
// is the only condition that arms NAT traversal -- the probe path tests
// GetRVCID != 0 and does nothing whatever when it is zero. A plain random word
// would hand out that outcome once in four billion registrations, with no error
// anywhere and no way to tell it from an ordinary connectivity failure.
//
// The value only has to be unique and unguessable enough that peers do not
// collide, so rejecting the one bad value costs nothing.
func newConnectionID() uint32 {
	for {
		if id := rand.Uint32(); id != 0 {
			return id
		}
	}
}

// Stations holds every registered station.
type Stations struct {
	mu sync.Mutex

	byPeer map[string]*Station
	byPID  map[uint32]*Station
}

// NewStations returns an empty registry.
func NewStations() *Stations {
	return &Stations{
		byPeer: make(map[string]*Station),
		byPID:  make(map[uint32]*Station),
	}
}

// Register records a client's addresses, replacing any earlier registration.
func (s *Stations) Register(pid uint32, peer net.Addr, urls []*qtypes.StationURL, public *qtypes.StationURL) *Station {
	s.mu.Lock()
	defer s.mu.Unlock()

	key := peer.String()
	station, ok := s.byPeer[key]
	if !ok {
		station = &Station{ConnectionID: newConnectionID()}
		s.byPeer[key] = station
	}

	station.PID = pid
	station.URLs = urls
	station.Public = public

	if pid != 0 {
		s.byPID[pid] = station
	}
	return station
}

// ByPID returns a principal's station.
func (s *Stations) ByPID(pid uint32) (*Station, bool) {
	s.mu.Lock()
	defer s.mu.Unlock()
	st, ok := s.byPID[pid]
	return st, ok
}

// Len reports how many stations are registered.
func (s *Stations) Len() int {
	s.mu.Lock()
	defer s.mu.Unlock()
	return len(s.byPeer)
}
