package services

import (
	"context"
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

// Privilege is one entitlement, and the multiplayer counterpart of a Uplay
// reward.
//
// The two are the same idea reaching the game by different routes. A privilege
// is multiplayer content and arrives on Privileges.GetPrivileges as a numeric
// identifier; a reward is single-player content and arrives on
// UplayWin.GetRewards as an ACBREWARD code. Both are the server asserting what
// a player is entitled to, both are held per principal, and both are granted
// the same way. Which of the two a piece of content uses is a property of the
// content, not of how we treat it.
//
// Note that a character can exist on both paths without the two being the same
// thing: Harlequin is the male multiplayer character, privilege 1005, while
// Hellequin is the female single-player unlock, reward ACBREWARD06.
type Privilege struct {
	ID uint32

	// Description is what the client is told the entitlement is. It is sent on
	// the wire and nothing compares it, so it is a label for the player and for
	// us rather than a key.
	Description string

	// Verified records whether this identifier is attested by something other
	// than us. The six the reference server defines are; the four we added from
	// the client's own enumeration are not, and neither is what they unlock.
	Verified bool
}

// KnownPrivileges is the catalogue: every identifier the game may be told about,
// with what it is believed to unlock. It is a catalogue and not a grant --
// nothing here reaches a player until it is recorded against their principal.
//
// The identifiers are the client's PlayerProgressionManager::KeyIDs enumeration
// at 0x2234b08: PLAY_ONLINE is 1, LGS01 to LGS04 are 1000-1003, SKIN01 to
// SKIN04 are 1004-1007, and UPLAY is 1008.
//
// No comparison against a privilege identifier appears anywhere in the game's
// code, so the gating is data-driven and what most of these unlock is inferred
// from their names rather than established. The descriptions for the six marked
// verified are the reference server's own, character for character; the other
// four are ours, and their labels are guesses from the enumeration.
var KnownPrivileges = []Privilege{
	{1, "Online Pass -- allow to play online", true},
	{1000, "Trajan Market Map", true},
	{1001, "Aqueduct Map", true},
	{1002, "Lair of Romulus map", false},
	{1003, "Lair of Romulus map", false},
	{1004, "Ezio's Helmschmied Drachen Armor Skin", true},
	{1005, "Harlequin -- male multiplayer character", true},
	{1006, "Officer -- multiplayer character", true},
	{1007, "Multiplayer character skin", false},
	{1008, "Uplay", false},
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
	// Catalogue is every identifier we can describe. A privilege the player
	// holds but that is missing here is still sent, with an empty description,
	// because withholding an entitlement over a missing label would be the
	// wrong way round.
	Catalogue []Privilege

	// Lookup returns the identifiers a principal holds. It is nil until a
	// player database is configured, exactly as UplayWin.Lookup is, and the two
	// behave the same on purpose.
	Lookup func(ctx context.Context, principal uint32) ([]uint32, error)
}

// NewPrivileges builds the service with the full catalogue and no lookup, which
// grants nothing until one is supplied.
func NewPrivileges() *Privileges { return &Privileges{Catalogue: KnownPrivileges} }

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

// getPrivileges answers with what this player holds, and nothing else.
//
// A player who has been granted nothing gets an empty list. That is the honest
// answer and the game handles it -- it is the state every account starts in --
// whereas answering with the whole catalogue would mean the table recording who
// owns what was never consulted.
//
// A failed lookup also answers with an empty list rather than an error, for the
// same reason UplayWin.GetRewards does: refusing this call strands the client,
// where an empty list merely understates what the player owns.
func (p *Privileges) getPrivileges(ctx *rmc.Context, _ *rmc.Message) ([]byte, error) {
	var held []uint32
	switch {
	case p.Lookup == nil:
		ctx.Logger().Warn("privileges requested with no player database",
			"peer", ctx.Peer,
			"note", "nothing is granted without one, so the game will believe this player owns no downloadable content")
	case ctx.Account == nil:
		ctx.Logger().Info("privileges requested before login", "peer", ctx.Peer)
	default:
		var err error
		if held, err = p.Lookup(ctx.Context(), ctx.Account.PID); err != nil {
			ctx.Logger().Error("reading privileges failed", "peer", ctx.Peer, "err", err)
			held = nil
		}
	}

	described := make(map[uint32]string, len(p.Catalogue))
	for _, c := range p.Catalogue {
		described[c.ID] = c.Description
	}

	ctx.Logger().Info("privileges requested", "peer", ctx.Peer, "count", len(held), "ids", held)

	w := qtypes.NewWriter()
	w.ListLen(len(held))
	for _, id := range held {
		// The collection is keyed by ID, so each entry carries it twice: once
		// as the key and once inside the value.
		w.U32(id)
		w.U32(id)
		w.String(described[id])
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
