// Package services implements the Quazal protocols the game calls.
package services

import (
	"crypto/rand"
	"fmt"
	"hash/crc32"
	"strings"
	"time"

	"github.com/comradesean/acb-server/internal/auth"
	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

// Authentication method IDs.
const (
	MethodLogin         = 1
	MethodLoginEx       = 2
	MethodRequestTicket = 3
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
			MethodLogin:         a.login,
			MethodLoginEx:       a.loginEx,
			MethodRequestTicket: a.requestTicket,
		},
		Names: map[uint32]string{
			MethodLogin:         "Login",
			MethodLoginEx:       "LoginEx",
			MethodRequestTicket: "RequestTicket",
		},
	}
}

// login handles Login(string username).
func (a *Authentication) login(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	name, err := qtypes.NewReader(req.Body).String()
	if err != nil {
		return nil, fmt.Errorf("reading username: %w", err)
	}

	account := a.Accounts.Lookup(name)
	ctx.Account = account

	ctx.Logger().Info("login",
		"peer", ctx.Peer, "vport", ctx.VPort,
		"name", name, "pid", account.PID)

	return a.loginResponse(ctx, account)
}

// loginEx handles LoginEx(string username, AnyData customData).
//
// The custom data identifies how the player authenticated: the PC build sends
// UbiAuthenticationLoginCustomData carrying a username and password, and the
// PS3 build sends a PlayStation Network ticket. Neither is verified. We have
// no way to check a Sony signature, and there is nothing to check a Ubisoft
// password against, so identity is taken at face value.
func (a *Authentication) loginEx(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	r := qtypes.NewReader(req.Body)

	name, err := r.String()
	if err != nil {
		return nil, fmt.Errorf("reading username: %w", err)
	}

	// The custom data is a named structure. Read the name for the log, but do
	// not fail the login if it is shaped unexpectedly.
	className, _ := r.String()

	account := a.Accounts.Lookup(name)
	ctx.Account = account

	ctx.Logger().Info("login (extended)",
		"peer", ctx.Peer, "vport", ctx.VPort,
		"name", name, "pid", account.PID, "customData", className)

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

	// RVConnectionData: where the secure services live.
	w.String(SecureStationURL(ctx))
	w.ListLen(0) // special protocols
	w.String("") // special protocol URL
	w.String("") // server build, which the client does not require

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
}

// NewAccounts returns an Accounts with sensible defaults.
func NewAccounts() *Accounts { return &Accounts{Base: 0x10000} }

// PrincipalFor returns a name's principal identifier.
func (a *Accounts) PrincipalFor(name string) (uint32, bool) {
	if name == "" {
		return 0, false
	}
	return a.Lookup(name).PID, true
}

// Lookup returns the account for a name.
func (a *Accounts) Lookup(name string) *rmc.Account {
	if name == TrackingAccount {
		// Telemetry is not a player. Give it a fixed low ID so it is obvious
		// in logs and can never collide with a real account.
		return &rmc.Account{PID: 105, Name: name}
	}
	// A hash keeps the mapping stable without storing anything. Collisions
	// would merge two players' identities, which is why this is a stopgap.
	pid := a.Base + crc32.ChecksumIEEE([]byte(strings.ToLower(name)))%0x7F000000
	return &rmc.Account{PID: pid, Name: name}
}
