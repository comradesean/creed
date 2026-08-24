package services

import (
	"context"

	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

// Privileges method IDs.
const MethodPrivilegesGet = 1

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

	// 1000 and 1001 unlock the Templar Lairs at Trajan's Market and the
	// Aqueducts, per Animus Project Update 3.0 / The Da Vinci Disappearance --
	// cross-checked against the DLC's own naming, not just the reference
	// server's paraphrase ("Trajan Market Map" / "Aqueduct Map").
	{1000, "Trajan's Market", true},
	{1001, "the Aqueducts", true},

	{1002, "Lair of Romulus map", false},
	{1003, "Lair of Romulus map", false},

	// The armor's real name has no "Ezio's" prefix and no "Skin" suffix --
	// both are ours, not the DLC's.
	{1004, "Helmschmied Drachen Armor", true},

	// Harlequin and Officer are two of the six multiplayer characters Animus
	// Project Update 3.0 added; the other four (Dama Rossa, Knight, Marquis,
	// Pariah) are not in this catalogue because nothing has identified which
	// identifiers, if any, they hold.
	{1005, "Harlequin -- male multiplayer character", true},
	{1006, "Officer -- multiplayer character", true},

	{1007, "Multiplayer character skin", false},
	{1008, "Uplay", false},
}

// GrantOnRegister names the settings that grant one privilege to every newly
// registered account, in .env or the environment. No command-line flag; see
// EnvPrivacy in cmd/acbserver.
//
// Each is boolean and defaults to false: a new account starts with nothing,
// same as it always has (there being no row for a principal in the privileges
// table already means "not granted"; these settings are the only way that
// changes at registration time -- there is no other way to grant a privilege
// to an account from outside the game).
var GrantOnRegister = []struct {
	Env string
	ID  uint32
}{
	{"ACB_GRANT_ONLINE_PASS", 1},
	{"ACB_GRANT_TRAJANS_MARKET", 1000},
	{"ACB_GRANT_AQUEDUCTS", 1001},
	{"ACB_GRANT_HELMSCHMIED_ARMOR", 1004},
	{"ACB_GRANT_HARLEQUIN", 1005},
	{"ACB_GRANT_OFFICER", 1006},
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
			MethodPrivilegesGet: p.getPrivileges,
		},
		Names: map[uint32]string{
			MethodPrivilegesGet: "GetPrivileges",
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
