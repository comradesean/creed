package services

import (
	"fmt"
	"strconv"
	"strings"

	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

// ACBProxyGameProfile method IDs.
//
// Names are from the client's own DDL in EBOOT.elf, so these are read rather
// than invented. ACPL is *Assassin's Creed: Project Legacy*, the Facebook canvas
// app the console never spoke to directly -- it asked Ubisoft's proxy, which is
// this protocol, for the numbers the canvas app owned.
const (
	MethodGameProfileRegisterSaveGame   = 1
	MethodGameProfileGetACPLAssassins   = 2
	MethodGameProfileGetACPLCash        = 3
	MethodGameProfileGetACPLCollections = 4
	MethodGameProfileGetACPLContracts   = 5
	MethodGameProfileGetACPLLandmarks   = 6
	MethodGameProfileUpdateAssassins    = 7
	MethodGameProfileUpdateContracts    = 8
	MethodGameProfileUpdateSaveGame     = 9
)

// FacebookAssassin is one recruit's standing in Project Legacy.
type FacebookAssassin struct {
	// ID is matched against ACFacebookAssassinEntry.Index in the game's own
	// table (0xA04BC4). An ID no entry carries is ignored.
	ID uint32

	// XP is the recruit's **cumulative total**, not an increment. The commit at
	// 0x9DD548 gives the recruit XP minus whatever it already applied, so
	// sending the same number twice pays it once. It goes through the game's
	// ordinary experience call, so it raises the recruit's level in the
	// Brotherhood roster rather than only appearing on the sync page.
	XP uint32
}

// FacebookProfile is the Project Legacy standing this server reports for every
// player. One profile serves everybody: we are recreating the *linking*, not
// Project Legacy itself, so there is no per-player state to draw on -- the
// canvas app that owned these numbers is gone.
//
// **Every value is a lifetime total, never a delta.** The game keeps its own
// copy of each in the save and acts only on the difference, so a number that
// does not increase does nothing at all. Raising one is how a reward is granted;
// lowering one is ignored.
type FacebookProfile struct {
	// SGID is the handle this server assigns to a save file so later calls can
	// say which save they mean. The client tests it for nothing but being
	// non-zero (0x9F2F44, 0xA04814): it is not range-checked, not an index, and
	// never interpreted. Zero leaves the page on FacebookNotLinked forever, so
	// this must not be zero for anything else to happen.
	SGID uint64

	// Cash is the florin total earned in Project Legacy. Commit (0x9DD230)
	// carries the increase over the stored figure and either pays it straight
	// into the purse or, if no character is active, banks it in the save's
	// persisted CashFacebook field.
	//
	// So 500 pays 500 once. To pay another 100 afterwards this has to become
	// 600, not 100.
	Cash uint32

	// Collections is the mnemonic sets completed -- and it is the switch that
	// grants both capes.
	//
	// It behaves as a boolean whatever number is put in it: the render at
	// 0xA04868 only asks whether it exceeds the stored value, and stores the
	// literal 1 when it does. Commit (0x9DD220) then calls SetVenetianCape(true)
	// and SetMediciCape(true) at 0x9DD638 and 0x9DD644 -- and those two setters
	// have exactly one caller each in the whole executable, which is that
	// function. This sync is the only thing in the game that can set them.
	//
	// **One-shot and irreversible.** Once the save carries a non-zero
	// Collections the capes are granted and no later value re-triggers anything,
	// and nothing this server sends can take them back. That is why it defaults
	// to zero: granting the capes should be a decision, not the by-product of a
	// first sync.
	Collections uint32

	// Landmarks is a bitmask over the game's own landmark table, one bit per
	// entry (0xA04CC4 tests 1<<index). A set bit means that landmark was bought
	// in Project Legacy, and commit (0x9DD284) pays out that entry's own Reward
	// figure -- which comes from the shipped game data, not from us. This is a
	// second and itemised source of florins, independent of Cash.
	//
	// **The table has 13 entries**, read out of dataps3.forge; 0x1FFF is all of
	// them and comes to 174,750 florins. Bits past 12 are never examined,
	// because the loop is bounded by the array count at 0xA04900.
	//
	// Its gate (0xA048D8) is that the landmark's object is in the loaded world,
	// which in Rome it is -- so this is the field most likely to work.
	Landmarks uint32

	// Contracts is the same idea over the game's contract table. A contract here
	// is a Brotherhood recruit assignment: commit (0x9DD2C0) resolves each newly
	// set bit, splits that entry's XP evenly among the recruits assigned to it,
	// and adds its Reward to the florins.
	//
	// **The table has 25 entries**; 0x01FFFFFF is all of them, 36,000 florins
	// and 27,900 XP.
	//
	// It is gated twice, which is why a real index can still do nothing. The
	// render pass (0xA049A8) drops any contract whose assignment the player has
	// not unlocked, before the bit is tested; and the XP is divided among the
	// recruits assigned to it (0x9DD448), so with nobody assigned only the
	// florins are paid.
	Contracts uint32

	// Assassins is the per-recruit experience list. Empty is valid, and for a
	// server with one profile it is the only correct value.
	//
	// **There is no table to aim at.** These entries are save state rather than
	// shipped data: the field carries the 0x00000000 descriptor tag where every
	// sibling carries 0x02000001, ACFacebookAssassinEntry appears nowhere in any
	// of the 38 disc archives, and commit resolves each Index against the
	// player's live recruit roster (0x9DD570), granting nothing on a miss.
	//
	// So no id can be known in advance. The only source is the console, which
	// reports its roster back on UpdateAssassins -- which is why that handler
	// decodes and logs what it receives.
	Assassins []FacebookAssassin
}

// Settings, one per field, read from the .env file beside the binary or from
// the real environment. See .env.example.
//
// Settings rather than flags because these are content rather than wiring: what
// a player is given, which is the thing most likely to be changed between runs
// and the thing a future per-player implementation would replace wholesale.
const (
	EnvFacebookSGID        = "ACB_FACEBOOK_SGID"
	EnvFacebookCash        = "ACB_FACEBOOK_CASH"
	EnvFacebookCollections = "ACB_FACEBOOK_COLLECTIONS"
	EnvFacebookLandmarks   = "ACB_FACEBOOK_LANDMARKS"
	EnvFacebookContracts   = "ACB_FACEBOOK_CONTRACTS"
	EnvFacebookAssassins   = "ACB_FACEBOOK_ASSASSINS"
)

// DefaultFacebookSGID is any non-zero value. 1 is used because nothing reads it.
const DefaultFacebookSGID = 1

// DefaultFacebookProfile is what an unconfigured server reports: a link that
// works, and no rewards.
//
// Every reward defaults to nothing on purpose. The sequence can then be watched
// end to end -- the page should reach FacebookRefresh rather than
// FacebookNotLinked -- without granting anything irreversible on the first
// sync. See FacebookProfile.Collections for why that matters.
func DefaultFacebookProfile() FacebookProfile {
	return FacebookProfile{SGID: DefaultFacebookSGID}
}

// FacebookProfileFromEnv reads the profile from a settings lookup, falling back
// to DefaultFacebookProfile for anything unset.
//
// getenv is a parameter rather than os.Getenv so the caller decides where
// settings come from -- in practice dotenv.Lookup, which reads the .env file and
// lets a real environment variable override it. Numbers accept 0x and 0b
// prefixes, which is worth having for the two bitmasks.
func FacebookProfileFromEnv(getenv func(string) string) (FacebookProfile, error) {
	p := DefaultFacebookProfile()

	u64 := func(name string, dst *uint64) error {
		raw := strings.TrimSpace(getenv(name))
		if raw == "" {
			return nil
		}
		v, err := strconv.ParseUint(raw, 0, 64)
		if err != nil {
			return fmt.Errorf("%s: %q is not a number", name, raw)
		}
		*dst = v
		return nil
	}
	u32 := func(name string, dst *uint32) error {
		var v uint64
		if err := u64(name, &v); err != nil {
			return err
		}
		if v > 0xFFFFFFFF {
			return fmt.Errorf("%s: %d does not fit in 32 bits", name, v)
		}
		if v != 0 {
			*dst = uint32(v)
		}
		return nil
	}

	if err := u64(EnvFacebookSGID, &p.SGID); err != nil {
		return p, err
	}
	for _, f := range []struct {
		name string
		dst  *uint32
	}{
		{EnvFacebookCash, &p.Cash},
		{EnvFacebookCollections, &p.Collections},
		{EnvFacebookLandmarks, &p.Landmarks},
		{EnvFacebookContracts, &p.Contracts},
	} {
		if err := u32(f.name, f.dst); err != nil {
			return p, err
		}
	}

	// "id:xp,id:xp". Chosen over JSON because it is short enough to type into a
	// shell without quoting gymnastics, which is the whole point of putting
	// these in the environment.
	if raw := strings.TrimSpace(getenv(EnvFacebookAssassins)); raw != "" {
		for _, entry := range strings.Split(raw, ",") {
			entry = strings.TrimSpace(entry)
			if entry == "" {
				continue
			}
			id, xp, ok := strings.Cut(entry, ":")
			if !ok {
				return p, fmt.Errorf("%s: %q is not id:xp", EnvFacebookAssassins, entry)
			}
			n, err := strconv.ParseUint(strings.TrimSpace(id), 0, 32)
			if err != nil {
				return p, fmt.Errorf("%s: %q is not a recruit id", EnvFacebookAssassins, id)
			}
			x, err := strconv.ParseUint(strings.TrimSpace(xp), 0, 32)
			if err != nil {
				return p, fmt.Errorf("%s: %q is not an experience total", EnvFacebookAssassins, xp)
			}
			p.Assassins = append(p.Assassins, FacebookAssassin{ID: uint32(n), XP: uint32(x)})
		}
	}

	if p.SGID == 0 {
		return p, fmt.Errorf("%s: zero leaves the page on FacebookNotLinked and no other call is ever made", EnvFacebookSGID)
	}
	return p, nil
}

// ACBProxyGameProfile implements protocol 0x79, the Project Legacy link.
//
// The console reaches this only through "Sync to AC: Project Legacy" on the
// Animus Facebook page, which title update 01.01 is what makes appear -- on
// 01.00 the menu entry is gated off and this protocol, though registered at
// connect, is never called.
//
// **Answering wrongly is safe.** Every wait state treats an error, a malformed
// reply or a sixty-second silence the same way: it zeroes that one result, shows
// FacebookServerUnavailable, stops the chain and returns to idle. Nothing here
// touches the sequencer and nothing tears down the session. The single thing
// worth being careful about is not raising Collections by accident, because that
// grants the capes and cannot be undone from this side.
type ACBProxyGameProfile struct {
	// Profile is what every player is told their Project Legacy standing is.
	Profile FacebookProfile
}

// Service returns the RMC registration.
func (f *ACBProxyGameProfile) Service() *rmc.Service {
	return &rmc.Service{
		Protocol: rmc.ProtoACBProxyGameProfile,
		Methods: map[uint32]rmc.MethodHandler{
			MethodGameProfileRegisterSaveGame:   f.registerSaveGame,
			MethodGameProfileGetACPLAssassins:   f.getAssassins,
			MethodGameProfileGetACPLCash:        f.getCash,
			MethodGameProfileGetACPLCollections: f.getCollections,
			MethodGameProfileGetACPLContracts:   f.getContracts,
			MethodGameProfileGetACPLLandmarks:   f.getLandmarks,
			MethodGameProfileUpdateAssassins:    f.updateAssassins,
			MethodGameProfileUpdateContracts:    f.updateContracts,
			MethodGameProfileUpdateSaveGame:     f.updateSaveGame,
		},
		Names: map[uint32]string{
			MethodGameProfileRegisterSaveGame:   "RegisterSaveGame",
			MethodGameProfileGetACPLAssassins:   "GetACPLAssassins",
			MethodGameProfileGetACPLCash:        "GetACPLCash",
			MethodGameProfileGetACPLCollections: "GetACPLCollections",
			MethodGameProfileGetACPLContracts:   "GetACPLContracts",
			MethodGameProfileGetACPLLandmarks:   "GetACPLLandmarks",
			MethodGameProfileUpdateAssassins:    "UpdateAssassins",
			MethodGameProfileUpdateContracts:    "UpdateContracts",
			MethodGameProfileUpdateSaveGame:     "UpdateSaveGame",
		},
	}
}

// registerSaveGame handles method 1, the first call the page makes and the only
// one it can skip: a save that already carries an sgid goes straight to the
// getters.
//
// The three arguments describe *which* save is being linked -- its slot, its
// display name and when it was last written, read off the save-slot descriptor
// at 0x9F2FA8. They exist so the proxy could tell one save from another and so
// Project Legacy could show which was linked. Nothing client-side decides
// anything on them, and with one profile for every player neither do we, so they
// are logged and not stored.
func (f *ACBProxyGameProfile) registerSaveGame(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	r := qtypes.NewReader(req.Body)
	displayIndex, _ := r.U8()
	label, _ := r.String()
	lastSaveTime, _ := r.U32()

	ctx.Logger().Info("project legacy save registered",
		"peer", ctx.Peer, "slot", int8(displayIndex), "label", label,
		"lastSaveTime", lastSaveTime, "sgid", f.Profile.SGID,
		"note", "the client tests this handle for nothing but being non-zero")

	return qtypes.NewWriter().U64(f.Profile.SGID).Bytes(), nil
}

// getCash handles method 3, the first of the five getters and the one that
// carries the florin total. It takes no arguments.
func (f *ACBProxyGameProfile) getCash(ctx *rmc.Context, _ *rmc.Message) ([]byte, error) {
	ctx.Logger().Info("project legacy cash requested",
		"peer", ctx.Peer, "cash", f.Profile.Cash,
		"note", "a lifetime total; the game pays the increase over what its save already holds")
	return qtypes.NewWriter().U32(f.Profile.Cash).Bytes(), nil
}

// getCollections handles method 4 -- the call that grants the Venetian and
// Medici capes. It takes no arguments.
//
// The log says plainly when a grant is being offered, because it is the one
// irreversible thing this protocol does.
func (f *ACBProxyGameProfile) getCollections(ctx *rmc.Context, _ *rmc.Message) ([]byte, error) {
	note := "zero grants nothing"
	if f.Profile.Collections > 0 {
		note = "non-zero: the game will grant the Venetian and Medici capes if this save has not had them, which cannot be undone from here"
	}
	ctx.Logger().Info("project legacy collections requested",
		"peer", ctx.Peer, "collections", f.Profile.Collections, "note", note)
	return qtypes.NewWriter().U32(f.Profile.Collections).Bytes(), nil
}

// getLandmarks handles method 6, a bitmask over the game's own landmark table.
// It takes no arguments.
func (f *ACBProxyGameProfile) getLandmarks(ctx *rmc.Context, _ *rmc.Message) ([]byte, error) {
	ctx.Logger().Info("project legacy landmarks requested",
		"peer", ctx.Peer, "landmarks", fmt.Sprintf("%#08x", f.Profile.Landmarks),
		"note", "one bit per entry of the game's landmark table; each pays that entry's own reward")
	return qtypes.NewWriter().U32(f.Profile.Landmarks).Bytes(), nil
}

// getContracts handles method 5. It carries the sgid we handed out, which is
// read to keep the reader honest about the layout and then discarded -- there is
// one profile, so there is nothing to look up.
func (f *ACBProxyGameProfile) getContracts(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	sgid, _ := qtypes.NewReader(req.Body).U64()
	ctx.Logger().Info("project legacy contracts requested",
		"peer", ctx.Peer, "sgid", sgid,
		"contracts", fmt.Sprintf("%#08x", f.Profile.Contracts),
		"note", "one bit per contract; each pays its recruits and the purse")
	return qtypes.NewWriter().U32(f.Profile.Contracts).Bytes(), nil
}

// getAssassins handles method 2, the last call of the chain: a count followed by
// that many {id, xp} pairs, with no per-element header.
func (f *ACBProxyGameProfile) getAssassins(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	sgid, _ := qtypes.NewReader(req.Body).U64()

	ctx.Logger().Info("project legacy assassins requested",
		"peer", ctx.Peer, "sgid", sgid, "count", len(f.Profile.Assassins),
		"note", "each xp is a cumulative total; the game applies the difference and it raises the recruit's real level")

	w := qtypes.NewWriter()
	w.ListLen(len(f.Profile.Assassins))
	for _, a := range f.Profile.Assassins {
		w.U32(a.ID)
		w.U32(a.XP)
	}
	return w.Bytes(), nil
}

// updateAssassins handles method 7, the game reporting its recruits back.
//
// This and the two below are the client's half of the sync, and their replies
// are read by nothing: the wait states need only the call to settle. We decode
// what arrives so it reaches the log -- this is the only view we have of the
// player's actual roster, and it is what a per-player implementation would need.
func (f *ACBProxyGameProfile) updateAssassins(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	r := qtypes.NewReader(req.Body)
	sgid, _ := r.U64()
	n, err := r.ListLen()
	if err != nil {
		ctx.Logger().Warn("project legacy recruit list did not decode",
			"peer", ctx.Peer, "sgid", sgid, "err", err)
		return nil, nil
	}

	// Nine u32s each: armor, id, gear, gender, icon, level, name, weapon, xp.
	const fields = 9
	type recruit struct{ ID, Level, XP uint32 }
	var recruits []recruit
	for i := 0; i < n; i++ {
		var v [fields]uint32
		for j := range v {
			if v[j], err = r.U32(); err != nil {
				break
			}
		}
		if err != nil {
			break
		}
		recruits = append(recruits, recruit{ID: v[1], Level: v[5], XP: v[8]})
	}

	ctx.Logger().Info("project legacy recruits reported",
		"peer", ctx.Peer, "sgid", sgid, "declared", n, "decoded", len(recruits),
		"recruits", fmt.Sprintf("%+v", recruits),
		"note", "the client reads no reply to this")
	return nil, nil
}

// updateContracts handles method 8: two bitmasks over the contract table, one
// for assignments that exist and one for those that have completed.
func (f *ACBProxyGameProfile) updateContracts(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	r := qtypes.NewReader(req.Body)
	sgid, _ := r.U64()
	unlocked, _ := r.U32()
	succeeded, _ := r.U32()

	ctx.Logger().Info("project legacy contracts reported",
		"peer", ctx.Peer, "sgid", sgid,
		"unlocked", fmt.Sprintf("%#08x", unlocked),
		"succeeded", fmt.Sprintf("%#08x", succeeded),
		"note", "the client reads no reply to this")
	return nil, nil
}

// updateSaveGame handles method 9, the game saying its save was written again.
func (f *ACBProxyGameProfile) updateSaveGame(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	r := qtypes.NewReader(req.Body)
	sgid, _ := r.U64()
	lastSaveTime, _ := r.U32()

	ctx.Logger().Info("project legacy save timestamp reported",
		"peer", ctx.Peer, "sgid", sgid, "lastSaveTime", lastSaveTime,
		"note", "the client reads no reply to this")
	return nil, nil
}
