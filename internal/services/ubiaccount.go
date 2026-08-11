package services

import (
	"fmt"
	"strings"

	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

// UbiAccountManagement method IDs.
const MethodGetAccount = 3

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
			MethodGetAccount: u.getAccount,
		},
		Names: map[uint32]string{
			MethodGetAccount: "GetAccount",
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
		ID:                fmt.Sprintf("%d", pid),
		Username:          name,
		Email:             strings.ToLower(name) + "@example.invalid",
		CountryCode:       "US",
		PreferredLanguage: "en-US",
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
