package services

import (
	"fmt"

	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

// The services the client calls while bringing up the multiplayer lobby. They
// are grouped here because each is small and none carries state worth its own
// file yet.
//
// Where a call returns a collection and we have nothing to report, the answer
// is an empty list rather than an error. Refusing a lobby call stops the client
// dead, whereas an empty friends list or news feed is a situation the game is
// built to handle.

// Localization method IDs.
const MethodSetLocaleCode = 2

// Privileges method IDs.
const MethodGetPrivileges = 1

// News method IDs.
const (
	MethodGetChannelsByTypes = 2
	MethodGetNewsHeaders     = 8
	MethodGetNumberOfNews    = 10
)

// Messaging method IDs.
const (
	MethodGetMessagesHeaders = 3
	MethodRetrieveMessages   = 5
)

// Friends method IDs.
const (
	MethodGetDetailedList  = 12
	MethodGetRelationships = 13
)

// Privilege is an entitlement the account holds.
type Privilege struct {
	ID          uint32
	Description string
}

// DefaultPrivileges is what every account is granted.
//
// Privilege 1 is what permits online play at all, so it is not optional. The
// rest correspond to downloadable content; granting them makes the maps and
// skins available to everyone, which is the behaviour a private server wants.
// The identifiers are the client's own PlayerProgressionManager::KeyIDs
// enumeration, found at 0x2234b08: PLAY_ONLINE is 1, LGS01 to LGS04 are
// 1000-1003, SKIN01 to SKIN04 are 1004-1007, and UPLAY is 1008. The reference
// server grants only six of the ten.
//
// No comparison against a privilege identifier appears anywhere in the code, so
// gating is data-driven and what each one unlocks is not established. Granting
// all of them is the behaviour a private server wants regardless.
var DefaultPrivileges = []Privilege{
	{1, "Allow to play online"},
	{1000, "Trajan Market Map"},
	{1001, "Aqueduct Map"},
	{1002, "Lair of Romulus"},
	{1003, "Lair of Romulus"},
	{1004, "Ezio's Helmschmied Drachen Armor Skin"},
	{1005, "Harlequin"},
	{1006, "Officer"},
	{1007, "Skin"},
	{1008, "Uplay"},
}

// Localization implements protocol 0x27.
type Localization struct{}

// Service returns the RMC registration.
func (l *Localization) Service() *rmc.Service {
	return &rmc.Service{
		Protocol: rmc.ProtoLocalization,
		Methods: map[uint32]rmc.MethodHandler{
			MethodSetLocaleCode: l.setLocaleCode,
		},
		Names: map[uint32]string{
			MethodSetLocaleCode: "SetLocaleCode",
		},
	}
}

// setLocaleCode handles SetLocaleCode(string locale) and returns nothing.
//
// The locale selects which language the server should use for text it sends
// back, such as privilege descriptions and news.
func (l *Localization) setLocaleCode(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	locale, err := qtypes.NewReader(req.Body).String()
	if err != nil {
		return nil, fmt.Errorf("reading locale: %w", err)
	}
	ctx.Logger().Info("locale set", "peer", ctx.Peer, "locale", locale)
	return nil, nil
}

// Privileges implements protocol 0x23.
type Privileges struct {
	Granted []Privilege
}

// NewPrivileges builds the service granting the default set.
func NewPrivileges() *Privileges { return &Privileges{Granted: DefaultPrivileges} }

// Service returns the RMC registration.
func (p *Privileges) Service() *rmc.Service {
	return &rmc.Service{
		Protocol: rmc.ProtoPrivileges,
		Methods: map[uint32]rmc.MethodHandler{
			MethodGetPrivileges: p.getPrivileges,
		},
		Names: map[uint32]string{
			MethodGetPrivileges: "GetPrivileges",
		},
	}
}

// getPrivileges returns a map of privilege ID to privilege.
func (p *Privileges) getPrivileges(ctx *rmc.Context, _ *rmc.Message) ([]byte, error) {
	ctx.Logger().Info("privileges requested", "peer", ctx.Peer, "count", len(p.Granted))

	w := qtypes.NewWriter()
	w.ListLen(len(p.Granted))
	for _, priv := range p.Granted {
		// The collection is keyed by ID, so each entry carries it twice: once
		// as the key and once inside the value.
		w.U32(priv.ID)
		w.U32(priv.ID)
		w.String(priv.Description)
	}
	return w.Bytes(), nil
}

// News implements protocol 0x1F.
type News struct{}

// Service returns the RMC registration.
func (n *News) Service() *rmc.Service {
	return &rmc.Service{
		Protocol: rmc.ProtoNews,
		Methods: map[uint32]rmc.MethodHandler{
			MethodGetChannelsByTypes: emptyList("channels"),
			MethodGetNewsHeaders:     emptyList("headers"),
			MethodGetNumberOfNews:    countZero,
		},
		Names: map[uint32]string{
			MethodGetChannelsByTypes: "GetChannelsByTypes",
			MethodGetNewsHeaders:     "GetNewsHeaders",
			MethodGetNumberOfNews:    "GetNumberOfNews",
		},
	}
}

// Messaging implements protocol 0x17.
type Messaging struct{}

// Service returns the RMC registration.
func (m *Messaging) Service() *rmc.Service {
	return &rmc.Service{
		Protocol: rmc.ProtoMessaging,
		Methods: map[uint32]rmc.MethodHandler{
			MethodGetMessagesHeaders: emptyList("message headers"),
			MethodRetrieveMessages:   emptyList("messages"),
		},
		Names: map[uint32]string{
			MethodGetMessagesHeaders: "GetMessagesHeaders",
			MethodRetrieveMessages:   "RetrieveMessages",
		},
	}
}

// Friends implements protocol 0x14.
//
// Friend lists are not yet stored, so every player appears to have none. The
// calls still have to be answered, because the lobby will not open otherwise.
type Friends struct{}

// Service returns the RMC registration.
func (f *Friends) Service() *rmc.Service {
	return &rmc.Service{
		Protocol: rmc.ProtoFriends,
		Methods: map[uint32]rmc.MethodHandler{
			MethodGetDetailedList:  emptyList("friends"),
			MethodGetRelationships: emptyList("relationships"),
		},
		Names: map[uint32]string{
			MethodGetDetailedList:  "GetDetailedList",
			MethodGetRelationships: "GetRelationships",
		},
	}
}

// emptyList answers with a collection of no elements.
func emptyList(what string) rmc.MethodHandler {
	return func(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
		ctx.Logger().Info("returning an empty collection", "peer", ctx.Peer, "of", what)
		return qtypes.NewWriter().ListLen(0).Bytes(), nil
	}
}

// countZero answers with a count of zero.
func countZero(ctx *rmc.Context, _ *rmc.Message) ([]byte, error) {
	return qtypes.NewWriter().U32(0).Bytes(), nil
}
