package services

import (
	"fmt"

	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

// A diagnostic fixture: sessions that do not exist, answered to a search that
// asked for them.
//
// This exists to answer one question that a two-player server cannot. The
// client's PLAY NOW screen cycles SEARCHING FOR SESSIONS → ATTEMPTING TO JOIN
// SESSION → EXPANDING SEARCH CRITERIA for around thirty seconds against the
// retail service, and for about six hundred milliseconds against this one. The
// binary says why -- those states are driven by search *results*: the client
// walks the returned list one entry at a time, spends up to
// SearchExpirationTime on each, blacklists the failures and re-searches, giving
// up after MaxSessionToTry. With an empty list none of that machinery runs at
// all. Across every log this project has kept, 4,154 searches came from a real
// console and 8 of them had any session in existence to return.
//
// So the explanation is population rather than implementation -- but it had
// never been *tested*, because testing it needs a populated pool. This
// manufactures one.
//
// **The server lies to the client when this is on.** Every session it reports
// is invented, and the joins the client attempts against them cannot succeed:
// the hosts do not exist, so each probe times out, the session is blacklisted
// and the next is tried. That is the point -- failing attempts are what produce
// the cycling. What it cannot test is a join that works, which still needs a
// second console.
//
// It is off unless ACB_FAKE_SESSIONS is set, it is never on by accident, and it
// belongs in a diagnostic session rather than in anything a player touches.
//
// **The invented sessions are served ahead of the real ones.** That is the
// point -- the client's attempt machinery is what this exercises, so the
// phantoms must be what it walks -- and it makes the count load-bearing rather
// than cosmetic: the client attempts only MaxSessionToTry candidates, five in
// the served archive, so four phantoms leave exactly one attempt for a genuine
// session and five or more crowd a real player out entirely.

// EnvFakeSessions names the setting that turns the fixture on and says how many
// sessions to invent per search. Unset or zero disables it entirely.
const EnvFakeSessions = "ACB_FAKE_SESSIONS"

// MaxFakeSessions is the most this fixture will invent, whatever it is asked
// for.
//
// Five hundred costs about 100 KB across some 107 fragments per reply, four
// replies to a burst. That is roughly twice the settings archive this transport
// already delivers on every connection -- the largest thing it is known to
// carry -- so it is past proven ground rather than inside it. It is allowed
// because a real service answered with pages of this order and the point of the
// fixture is to look like one; if a burst of this size misbehaves, the reply
// size is the first thing to suspect and lowering the number is the test.
//
// The cap exists because the arithmetic runs away fast. Each session is roughly
// 205 bytes against a 963-byte MaxRMCPayload, so the fragment count climbs with
// the session count, four searches to a burst. Asked for 8000 once, this built
// a reply near 1.7 MB -- some 1,800 fragments for a single search -- and took
// the connection down with it.
//
// Note that the client will not look at most of them: it stops after
// MaxSessionToTry candidates, which the served archive sets to 5, and these are
// served ahead of any real session. A large list tests the reply's size and the
// client's handling of it -- not more join attempts, and not alongside a real
// player, who would never be reached past five phantoms.
const MaxFakeSessions = 500

// fakeHostPIDBase is where invented host principals start.
//
// Far above anything the allocator hands out, so an invented host can never
// collide with a real player's principal and a log line naming one is
// recognisable on sight.
const fakeHostPIDBase = 0x0FAC0000

// fakeSessionIDBase is the same idea for session identifiers.
const fakeSessionIDBase = 0x0FAC0000

// fakeSessions invents count sessions that satisfy the query the client just
// sent.
//
// They are built to match rather than to be plausible in general: the mode and
// session type are copied from the query, so the client's own filter accepts
// them, and occupancy is one player -- the host -- which clears the
// AttrMaxCurrentSlots ceiling for any party size the client could ask about.
//
// The attribute set is copied from a real CreateSession this server logged,
// not invented. This client crashes on data it expects and does not find --
// twice this project has learned that the hard way -- so an invented session
// carries every attribute a real one does, with only the mode and type varying.
func fakeSessions(params []SessionAttribute, count int) []*Session {
	mode, hasMode := attrValue(params, AttrGameMode)
	sessionType, hasType := attrValue(params, AttrSessionType)
	if !hasMode {
		// A query with no mode is not something the console has ever sent, and
		// inventing a mode for it would be inventing the answer as well as the
		// question.
		return nil
	}
	if !hasType {
		sessionType = SessionTypePublic
	}

	if count > MaxFakeSessions {
		count = MaxFakeSessions
	}

	out := make([]*Session, 0, count)
	for i := range count {
		host := uint32(fakeHostPIDBase + i)

		// A station URL shaped like the ones real hosts publish. It resolves to
		// nowhere, which is what makes the join attempt fail and the client move
		// on to the next candidate.
		url := qtypes.NewStationURL("prudp")
		url.Set("address", fmt.Sprintf("10.99.%d.%d", (i/250)%250+1, i%250+1))
		url.Set("port", "3659")
		url.SetInt(qtypes.ParamPID, int(host))
		url.Set("sid", "15")
		url.Set("type", "3")

		out = append(out, &Session{
			TypeID:    1,
			SessionID: uint32(fakeSessionIDBase + i),
			HostPID:   host,
			HostURL:   []*qtypes.StationURL{url},
			Public:    []uint32{host},
			Attributes: []SessionAttribute{
				{ID: AttrMaxPublicSlots, Value: 8},
				{ID: AttrMaxPrivateSlots, Value: 0},
				{ID: AttrGameMode, Value: mode},
				{ID: 0x6B, Value: 1},
				{ID: AttrSessionType, Value: sessionType},
				{ID: 0x67, Value: 1},
				{ID: 0x70, Value: 4},
				{ID: AttrMapID, Value: 2479111139},
				{ID: AttrLevelBand, Value: 4},
				{ID: AttrCountryIndex, Value: 17},
				{ID: AttrOpaqueCallerValue, Value: 2885267121},
				{ID: 0x72, Value: 2},
				{ID: 0x6F, Value: 0},
			},
		})
	}
	return out
}

// attrValue reads one attribute out of a query's parameter list.
func attrValue(params []SessionAttribute, id uint32) (uint32, bool) {
	for _, p := range params {
		if p.ID == id {
			return p.Value, true
		}
	}
	return 0, false
}

// logFakeSessions reports what was invented, loudly enough that nobody reads a
// log full of matches and believes players arrived.
func logFakeSessions(ctx *rmc.Context, count int, params []SessionAttribute) {
	mode, _ := attrValue(params, AttrGameMode)
	ctx.Logger().Warn("answering with invented sessions",
		"peer", ctx.Peer, "count", count, "gameMode", mode,
		"why", EnvFakeSessions+" is set; these sessions do not exist and no join against them can succeed")
}
