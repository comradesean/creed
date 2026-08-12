package services

import (
	"fmt"
	"strings"
	"time"

	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

// UbiAccountManagement method IDs.
//
// Only GetAccount is recovered from the client's own DDL, because this protocol
// has none embedded -- the client for it is hand-written. Methods 1 and 4 were
// recovered by disassembling the Uplay browser's account screen: its
// "Create account" button reaches 0x2fe3e0, which sets protocol 0x1D method 1,
// and its "Login" button reaches 0x2fdb04, which sets method 4 and writes two
// strings.
const (
	MethodCreateUbiAccount = 1
	MethodGetAccount       = 3
	MethodUbiSignin        = 4
)

// ubiAccountStatusActive is the basic status of an account in good standing.
// The reference server reports it for every account it serves.
const ubiAccountStatusActive = 2

// defaultDateOfBirth is the birth date reported for every account, taken from
// the reference server. A date has to be present: a zero one decodes as year
// zero, and the client is entitled to treat an account with no age as one it
// may not let into an online game.
var defaultDateOfBirth = time.Date(2001, time.September, 27, 0, 0, 0, 0, time.UTC)

// accountGUID derives a stable Ubisoft account identifier from a principal ID.
//
// The identifier is a GUID in the retail service, so one is synthesised rather
// than passing the principal ID through as decimal: the client may well parse
// it, and a value of the wrong shape would fail in a way that is hard to see.
// The digits carry no meaning beyond being the same every time for a given
// player.
func accountGUID(pid uint32) string {
	return fmt.Sprintf("%08x-0000-4000-8000-%012x", pid, uint64(pid))
}

// UbiAccountManagement implements protocol 0x1D.
//
// The client asks for its Ubisoft account before it does anything else in the
// lobby, ahead of even looking up the settings archive. Refusing the call stops
// it there.
//
// On a PlayStation 3 the player has no Ubisoft account unless they linked one,
// so the account we return is synthesised from the PlayStation Network identity
// the client already gave us. Nothing downstream depends on it being real.
type UbiAccountManagement struct{}

// Service returns the RMC registration.
func (u *UbiAccountManagement) Service() *rmc.Service {
	return &rmc.Service{
		Protocol: rmc.ProtoUbiAccountManagement,
		Methods: map[uint32]rmc.MethodHandler{
			MethodCreateUbiAccount: u.createAccount,
			MethodGetAccount:       u.getAccount,
			MethodUbiSignin:        u.signin,
		},
		Names: map[uint32]string{
			MethodCreateUbiAccount: "CreateUbiAccount",
			MethodGetAccount:       "GetAccount",
			MethodUbiSignin:        "UbiSignin",
		},
	}
}

// getAccount handles GetAccount(), which takes no arguments.
//
// The reply is a UbiAccount followed by a flag saying whether it exists.
func (u *UbiAccountManagement) getAccount(ctx *rmc.Context, _ *rmc.Message) ([]byte, error) {
	name := "Player"
	var pid uint32
	if ctx.Account != nil {
		pid = ctx.Account.PID
		if ctx.Account.Name != "" {
			name = ctx.Account.Name
		}
	}

	account := UbiAccount{
		ID:       accountGUID(pid),
		Username: name,
		// A Ubisoft account is identified by a GUID, not by a principal ID, and
		// the status has to say the account is in good standing: the reference
		// server reports 2 here, and zero is a distinct state the client is
		// entitled to act on.
		Status:      UbiAccountStatus{BasicStatus: ubiAccountStatusActive},
		Email:       strings.ToLower(name) + "@example.invalid",
		DateOfBirth: packDateTime(defaultDateOfBirth),
		CountryCode: "US",
		// The reference sends a bare language, not a locale. The locale the
		// client set is carried separately by Localization.SetLocaleCode.
		PreferredLanguage: "en",
	}

	ctx.Logger().Info("ubisoft account requested",
		"peer", ctx.Peer, "username", account.Username, "id", account.ID)

	w := qtypes.NewWriter()
	account.write(w)
	// The account exists. Reporting otherwise sends the client into the
	// account-creation flow, which has nowhere to go here.
	w.Bool(true)
	return w.Bytes(), nil
}

// UbiAccount is a Ubisoft account as the client expects it.
type UbiAccount struct {
	ID       string
	Username string

	// Password is never sent back populated; the field exists in the structure
	// and is written empty.
	Password string

	Status UbiAccountStatus

	Email string

	// DateOfBirth is a packed Quazal timestamp. Zero reads as unset.
	DateOfBirth uint64

	Gender uint32

	CountryCode string

	OptIn           bool
	ThirdPartyOptIn bool

	FirstName         string
	LastName          string
	PreferredLanguage string

	// ExternalAccounts links to other platforms. None are reported: on PS3 the
	// PlayStation Network identity arrives separately, and claiming a link the
	// player never made would be wrong.
	ExternalAccounts []UbiAccountStatus
}

func (a *UbiAccount) write(w *qtypes.Writer) {
	w.String(a.ID)
	w.String(a.Username)
	w.String(a.Password)
	a.Status.write(w)
	w.String(a.Email)
	w.U64(a.DateOfBirth)
	w.U32(a.Gender)
	w.String(a.CountryCode)
	w.Bool(a.OptIn)
	w.Bool(a.ThirdPartyOptIn)
	w.String(a.FirstName)
	w.String(a.LastName)
	w.String(a.PreferredLanguage)

	w.ListLen(len(a.ExternalAccounts))
	for i := range a.ExternalAccounts {
		a.ExternalAccounts[i].write(w)
	}
}

// UbiAccountStatus describes the account's standing.
type UbiAccountStatus struct {
	BasicStatus uint32

	// MissingRequiredInformation being set would send the client off to
	// complete a profile, so it stays clear.
	MissingRequiredInformation bool

	RecoveringPassword  bool
	PendingDeactivation bool
}

func (s *UbiAccountStatus) write(w *qtypes.Writer) {
	w.U32(s.BasicStatus)
	w.Bool(s.MissingRequiredInformation)
	w.Bool(s.RecoveringPassword)
	w.Bool(s.PendingDeactivation)
}

// signin handles method 4, the account screen's Login button.
//
// It takes two strings, a username and a password. Whether it can ever arrive
// is another matter: the overlay's own handler checks a flag on its
// RendezVousOnlineServices object before building the call, and that byte is
// written in exactly two places in the binary, both to zero -- the constructor
// and the teardown. Nothing sets it. So on this build Login reports
// UplayLinkAppError("Unknown") without touching the network, and this handler
// exists to be certain of that rather than to assume it.
//
// If it ever does fire, the body is logged whole, because the reply shape is
// not established and guessing one would be worse than answering nothing.
func (u *UbiAccountManagement) signin(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	r := qtypes.NewReader(req.Body)
	user, _ := r.String()
	pass, _ := r.String()

	ctx.Logger().Warn("uplay account signin attempted",
		"peer", ctx.Peer, "username", user, "passwordLen", len(pass),
		"body", fmt.Sprintf("%x", req.Body),
		"note", "this was believed unreachable; the client's own gate should have stopped it")

	return nil, nil
}

// createAccount handles method 1, the account screen's Create button.
//
// Unlike signin this is not gated, so it is the half of that screen which can
// actually reach us. Its three arguments are not written as strings -- the
// client makes no WriteString call for them -- so the encoding is unknown, and
// the body is logged whole for exactly that reason: the client is a better
// source for it than further disassembly.
func (u *UbiAccountManagement) createAccount(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	ctx.Logger().Warn("uplay account creation attempted",
		"peer", ctx.Peer, "bytes", len(req.Body),
		"body", fmt.Sprintf("%x", req.Body),
		"note", "parameter encoding is unrecovered; this body is the evidence for it")

	return nil, nil
}
