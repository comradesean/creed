package services

import (
	"context"
	"crypto/rand"
	"fmt"
	"hash/crc32"
	"log/slog"
	"strings"
	"sync"
	"time"

	"github.com/comradesean/acb-server/internal/auth"
	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

// callerPID is the principal a request was made as: the authenticated
// account's PID, or 0 for a connection that never authenticated. That is the
// package's whole nil-account policy -- an unauthenticated caller acts as
// principal 0 wherever a handler needs the caller's identity, in game state
// and in logs alike, rather than being refused.
func callerPID(ctx *rmc.Context) uint32 {
	if ctx.Account == nil {
		return 0
	}
	return ctx.Account.PID
}

// Authentication method IDs.
const (
	MethodAuthLogin         = 1
	MethodAuthLoginEx       = 2
	MethodAuthRequestTicket = 3
)

// TrackingAccount is the pseudo-user the telemetry connection logs in as. It
// is not a player and gets no real identity.
const TrackingAccount = "Tracking"

// Authentication implements protocol 0x0A.
//
// The client calls Login with an account name on both virtual ports: its own
// name on the player port and "Tracking" on the telemetry port. The response
// carries a ticket and, more importantly, the station URL of the secure server
// the client should move on to.
type Authentication struct {
	// Accounts assigns stable principal IDs to names.
	Accounts *Accounts

	// Sealer protects the ticket body, which carries the session key across to
	// the secure server.
	Sealer *auth.Sealer
}

// NewAuthentication builds the service.
func NewAuthentication(accounts *Accounts, sealer *auth.Sealer) *Authentication {
	return &Authentication{Accounts: accounts, Sealer: sealer}
}

// issueTicket builds a ticket introducing a principal to a server.
//
// The session key goes in twice: once in the envelope, which the client reads
// and uses to encrypt its challenge, and once inside the sealed body, which the
// client forwards untouched so the target server can recover the same key.
func (a *Authentication) issueTicket(userPID, serverPID uint32) ([]byte, error) {
	sessionKey, err := newSessionKey()
	if err != nil {
		return nil, err
	}

	body, err := a.Sealer.Seal(&auth.ServiceData{
		PID:        userPID,
		SessionKey: sessionKey,
		Expires:    time.Now().Add(auth.TicketLifetime),
	})
	if err != nil {
		return nil, err
	}

	ticket := &auth.Ticket{
		UserPID:    userPID,
		ServerPID:  serverPID,
		SessionKey: sessionKey,
		Internal:   body,
	}
	return ticket.Encode(auth.PasswordPS3NP)
}

// Service returns the RMC registration.
func (a *Authentication) Service() *rmc.Service {
	return &rmc.Service{
		Protocol: rmc.ProtoAuthentication,
		Methods: map[uint32]rmc.MethodHandler{
			MethodAuthLogin:         a.login,
			MethodAuthLoginEx:       a.loginEx,
			MethodAuthRequestTicket: a.requestTicket,
		},
		Names: map[uint32]string{
			MethodAuthLogin:         "Login",
			MethodAuthLoginEx:       "LoginEx",
			MethodAuthRequestTicket: "RequestTicket",
		},
	}
}

// login handles Login(string username).
func (a *Authentication) login(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	name, err := qtypes.NewReader(req.Body).String()
	if err != nil {
		return nil, fmt.Errorf("reading username: %w", err)
	}

	account := a.Accounts.Lookup(ctx.Context(), name)
	ctx.Account = account

	ctx.Logger().Info("login",
		"peer", ctx.Peer, "vport", ctx.Port,
		"name", name, "principal", account.PID)

	return a.loginResponse(ctx, account)
}

// loginEx handles LoginEx(string username, AnyData customData).
//
// This build never calls it. Both marshallers exist -- Login at 0x141fd18
// writing method 1, LoginEx at 0x141f8e8 writing method 2 -- and which one runs
// is a single branch at 0x13fa8a4 on whether a custom-data object is installed.
// The only construction path that actually runs stores zero there (0x13f3bc8),
// so the branch always takes Login.
//
// The custom data was documented here as UbiAuthenticationLoginCustomData on PC
// and a PlayStation Network ticket on PS3. That is wrong for this title on both
// halves. UbiAuthenticationLoginCustomData is dead: no pointer to the class
// name exists anywhere in the data segment, so no code can reach it, and the
// name survives only as text inside the DDL reflection blob. And the network
// ticket does not ride on login at all -- it arrives on Secure.RegisterEx.
//
// Kept because answering a call the client might make costs nothing, and
// because a client that did send custom data should not be refused.
func (a *Authentication) loginEx(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	r := qtypes.NewReader(req.Body)

	name, err := r.String()
	if err != nil {
		return nil, fmt.Errorf("reading username: %w", err)
	}

	// The custom data is a named structure. Read the name for the log, but do
	// not fail the login if it is shaped unexpectedly.
	className, _ := r.String()

	account := a.Accounts.Lookup(ctx.Context(), name)
	ctx.Account = account

	ctx.Logger().Info("login (extended)",
		"peer", ctx.Peer, "vport", ctx.Port,
		"name", name, "principal", account.PID, "customData", className)

	return a.loginResponse(ctx, account)
}

// loginResponse builds the reply shared by Login and LoginEx.
//
// Layout: result code, the caller's principal ID, the ticket, then an
// RVConnectionData describing where to go next, then a server build string.
func (a *Authentication) loginResponse(ctx *rmc.Context, account *rmc.Account) ([]byte, error) {
	sealed, err := a.issueTicket(account.PID, ctx.ServerPID)
	if err != nil {
		return nil, err
	}

	w := qtypes.NewWriter()
	w.U32(rmc.ResultSuccess)
	w.U32(account.PID)
	w.Buffer(sealed)

	// RVConnectionData, decoded at 0x141d3c4, which reads exactly three fields
	// and returns: a string, a list of bytes, and a second string.
	w.String(SecureStationURL(ctx))

	// Special protocols, a list of single bytes rather than of anything wider.
	// An empty list is a count of zero and no elements.
	w.ListLen(0)
	w.String("") // special protocol URL

	// The return message, and the last field of the response rather than part
	// of RVConnectionData.
	//
	// It is not optional and it is not read for content. Every path consumes it
	// off the wire: when the caller supplies nowhere to put it, 0x1ae783c still
	// builds a temporary string, reads into it and destroys it. Nothing in the
	// login job ever dereferences the result. So the field must be present and
	// its contents are ignored -- a real Quazal banner would be as correct as
	// this empty string.
	w.String("")

	return w.Bytes(), nil
}

// requestTicket handles RequestTicket(uint32 source, uint32 target).
//
// The client asks for a credential to present to another principal, which in
// practice is always the secure server.
func (a *Authentication) requestTicket(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	r := qtypes.NewReader(req.Body)

	source, err := r.U32()
	if err != nil {
		return nil, fmt.Errorf("reading source PID: %w", err)
	}
	target, err := r.U32()
	if err != nil {
		return nil, fmt.Errorf("reading target PID: %w", err)
	}

	// **A ticket is only ever issued for the principal that logged in on this
	// connection.**
	//
	// This is the call that decides what the secure port will later find
	// sealed inside the ticket, and it used to seal whatever principal the
	// caller named. That made the comparison at the far end -- sealed against
	// claimed, in internal/gateway's onConnect -- a check of two values the
	// same client chose: ask here for the identity you mean to claim there and
	// the two agree by construction. Refusing here is what turns the sealed
	// principal into something the server established rather than something it
	// was told, and it is the reason that comparison can ever mean anything.
	//
	// Logged first and refused afterwards. From 2026-08-25 the mismatch was
	// reported and issued anyway, across every live session, and it never once
	// fired: the console asks for a ticket in the name it logged in under.
	//
	// A connection that never logged in is refused too, and for the same
	// reason rather than a stricter one -- there is no identity to check the
	// request against, so sealing anything would be sealing a claim. The
	// account travels with the connection, and a later Login on the same
	// virtual port replaces it, so this reads whoever logged in most recently.
	// A console that signs in twice on one port is the ordinary case, not the
	// suspicious one.
	switch {
	case ctx.Account == nil || ctx.Account.PID == 0:
		ctx.Logger().Warn("refusing a ticket for a connection that has not logged in",
			"peer", ctx.Peer, "source", source, "target", target,
			"note", "nothing here establishes who is asking, so the sealed principal would be the caller's own claim")
		return nil, rmc.Error(rmc.ErrCoreAccessDenied)

	case source != 0 && source != ctx.Account.PID:
		ctx.Logger().Warn("refusing a ticket asked for in another principal's name",
			"peer", ctx.Peer, "loggedInAs", ctx.Account.PID, "source", source, "target", target,
			"note", "the ticket is sealed for the principal this connection logged in as, and this asked for a different one")
		return nil, rmc.Error(rmc.ErrCoreAccessDenied)
	}

	// Zero means the client named nobody, which is answered with the
	// connection's own principal rather than with a ticket for principal zero.
	if source == 0 {
		source = ctx.Account.PID
	}

	sealed, err := a.issueTicket(source, target)
	if err != nil {
		return nil, err
	}

	ctx.Logger().Info("ticket issued", "peer", ctx.Peer, "source", source, "target", target)

	w := qtypes.NewWriter()
	w.U32(rmc.ResultSuccess)
	w.Buffer(sealed)
	return w.Bytes(), nil
}

// SecureStationURL is the address of the secure server, in Quazal's station
// URL syntax.
//
// The stream type is 3, the secure stream that carries RMC, and type 2 marks
// it as a public address.
func SecureStationURL(ctx *rmc.Context) string {
	var b strings.Builder
	fmt.Fprintf(&b, "prudps:/address=%s;port=%d;CID=1;PID=%d;sid=1;stream=3;type=2",
		ctx.Advertise, ctx.SecurePort, ctx.ServerPID)
	return b.String()
}

func newSessionKey() ([]byte, error) {
	key := make([]byte, auth.SessionKeyLen)
	if _, err := rand.Read(key); err != nil {
		return nil, fmt.Errorf("generating session key: %w", err)
	}
	return key, nil
}

// Accounts assigns principal IDs to account names.
//
// IDs must be stable for a given name so that a player keeps the same identity
// across reconnects, and they are derived rather than allocated so that no
// state has to be persisted yet. A later revision backed by a database can
// replace this without changing callers.
type Accounts struct {
	// Base is the lowest principal ID handed out. Quazal reserves low values,
	// so player IDs start well above them.
	Base uint32

	// Allocate returns a player's stored principal, creating it on first
	// sight. When nil the hash below is used instead, which is a stopgap: it
	// is stable but two names that hash alike become one player, and nothing
	// anywhere would report it.
	Allocate func(ctx context.Context, onlineID string) (uint32, error)

	// seen caches what has been allocated this run, so a lookup that cannot
	// reach the database still answers consistently rather than falling back
	// to a hash mid-session and changing a player's identity underneath them.
	mu   sync.Mutex
	seen map[string]uint32
}

// NewAccounts returns an Accounts with sensible defaults.
func NewAccounts() *Accounts { return &Accounts{Base: 0x10000, seen: map[string]uint32{}} }

// PrincipalFor returns a name's principal identifier.
func (a *Accounts) PrincipalFor(name string) (uint32, bool) {
	if name == "" {
		return 0, false
	}
	return a.Lookup(context.Background(), name).PID, true
}

// Lookup returns the account for a name, allocating a principal on first sight.
func (a *Accounts) Lookup(ctx context.Context, name string) *rmc.Account {
	if name == TrackingAccount {
		// Telemetry is not a player. Give it a fixed low ID so it is obvious
		// in logs and can never collide with a real account.
		return &rmc.Account{PID: 105, Name: name}
	}

	a.mu.Lock()
	pid, known := a.seen[name]
	a.mu.Unlock()
	if known {
		return &rmc.Account{PID: pid, Name: name}
	}

	if a.Allocate != nil {
		if pid, err := a.Allocate(ctx, name); err == nil {
			a.mu.Lock()
			a.seen[name] = pid
			a.mu.Unlock()
			return &rmc.Account{PID: pid, Name: name}
		} else {
			slog.Error("could not allocate a principal; falling back to a hash of the name",
				"name", name, "err", err,
				"consequence", "the identifier is stable but can collide, and will differ from any already stored")
		}
	}

	// The fallback. A hash keeps the mapping stable without storing anything,
	// and collisions merge two players' identities.
	pid = a.Base + crc32.ChecksumIEEE([]byte(strings.ToLower(name)))%0x7F000000
	a.mu.Lock()
	a.seen[name] = pid
	a.mu.Unlock()
	return &rmc.Account{PID: pid, Name: name}
}
