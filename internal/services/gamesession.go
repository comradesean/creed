package services

import (
	"fmt"
	"sort"
	"sync"
	"time"

	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

// GameSession method IDs.
const (
	MethodGameSessionCreate                 = 1
	MethodGameSessionUpdate                 = 2
	MethodGameSessionMigrate                = 4
	MethodGameSessionLeave                  = 5
	MethodGameSessionGet                    = 6
	MethodGameSessionSearch                 = 7
	MethodGameSessionAddParticipants        = 8
	MethodGameSessionRemoveParticipants     = 9
	MethodGameSessionSendInvitation         = 12
	MethodGameSessionGetInvitationsReceived = 14
	MethodGameSessionAcceptInvitation       = 17
	MethodGameSessionRegisterURLs           = 21
	MethodGameSessionAbandon                = 23
)

// Session attributes. A session is described entirely by numbered properties
// rather than named fields, so these identifiers are the vocabulary of
// matchmaking.
//
// The set below is the client's, recovered by enumerating every call site of
// its addAttribute helper at 0x15bd208 and reading back the identifier each one
// passes. Three identifiers this server used to send are not in that set at all
// and have been removed: 7 ("is private"), 0x62 ("current slots") and 0x72
// ("NAT type"). They came from a PC community server; 0x72 in particular looks
// like a protocol identifier misread as an attribute, since 0x72 is
// ContactsExtensions.
const (
	// Capacity is split into two pools rather than flagged private. A private
	// session puts all of its slots in the private pool and leaves the public
	// one at zero -- that is what "private" means on the wire, and there is no
	// boolean anywhere saying so.
	AttrMaxPublicSlots  = 3
	AttrMaxPrivateSlots = 4

	// Occupancy, one per pool. The client insists on all four of 3, 4, 5 and 6
	// being present: 0x13aa680 scans for each and logs a specific complaint per
	// miss ("max public slot not found" and so on) before deriving the free
	// counts below.
	AttrCurrentPublicSlots  = 5
	AttrCurrentPrivateSlots = 6

	// Free slots, which the CLIENT derives for itself as 3-5 and 4-6 at
	// 0x13aaa5c and 0x13aaaa0. Listed because they appear on the wire; the
	// server does not need to send them.
	AttrFreePublicSlots  = 0x32
	AttrFreePrivateSlots = 0x33

	// Named settings_archive_checksum once, on the theory that it kept peers
	// on mismatched rulesets apart. It does not: the value is read straight
	// out of the caller's session configuration and no archive trailer
	// getter ever writes that field, so it is an opaque u32 chosen by
	// whoever creates the session. Echo what the client sent.
	AttrOpaqueCallerValue = 0x64
	AttrMapID             = 0x65

	// The player's level band, and the bounds a search asks for. NOT raw
	// levels: see the level band note below.
	AttrLevelBand    = 0x66
	AttrLevelBandMin = 0x69
	AttrLevelBandMax = 0x6A

	// The ISO-3166 country index, resolved against the 111-pointer table at
	// 0x21aa12c ([0] is the empty string; 110 countries) by the loop at
	// 0x14e5f4, which stores the index and 0 on miss.
	AttrCountryIndex = 0x68

	AttrGameMode = 0x6C

	// The largest occupancy a session may already have and still be able to
	// seat the caller's party: the mode's capacity less the caller's own party
	// size, computed at 0x14d4f8 as a plain `subf` of the party count (word at
	// +0x3B0 of the object 0x1392d60 returns) from the mode capacity
	// (halfword at +0x8 of the mode configuration), then stored under
	// identifier 0x6D by the addAttribute call at 0x14d51c.
	//
	// It is a ceiling on how full the target already is, not a floor on how
	// empty: `ref/acb-rdv` names the same identifier MaximumCurrentSlot and
	// rejects on `current > value`. Reading it the other way (as a required
	// number of free slots) caps every session at the caller's own party size
	// -- with an 8-slot mode and a solo player it admits only sessions holding
	// exactly one player -- so no session could ever reach three.
	AttrMaxCurrentSlots = 0x6D

	// Session type, and the three values it takes. Privacy is carried here as
	// well as in the slot split: the client stamps 2 on the session it creates
	// for a private match and 0 or 1 on the ones it creates for matchmaking,
	// and every SearchSessions query captured so far asks for 0 or 1, never 2
	// (checked across every capture in ref/captures).
	AttrSessionType = 0x6E

	SessionTypeRanked  = 0
	SessionTypePublic  = 1
	SessionTypePrivate = 2
)

// sessionTypeName labels an AttrSessionType value for the log. All three
// values are established client constants, not guesses, so every one gets a
// name.
func sessionTypeName(v uint32) string {
	switch v {
	case SessionTypeRanked:
		return "Ranked"
	case SessionTypePublic:
		return "Public"
	case SessionTypePrivate:
		return "Private"
	default:
		return ""
	}
}

// gameModeName labels an AttrGameMode value for the log with the mode's engine
// name -- the name the settings archive knows it by, which is also the name of
// the document that defines it.
//
// These are the idGameMode attributes of the gamemode_* documents this server
// serves. That identifier IS the wire value, which was doubted here once: an
// earlier version of this comment held that the archive's numbering was a
// different, unrelated index space. It is not, and four observations pin it --
// 13/advwanted and 3/teamwanted were separately confirmed as Advanced Wanted
// and Alliance by completed matches, and 8/advteamwanted and 12/catsmice by
// the client's own on-screen mode name during queues that emitted them. What
// IS a separate index space is the manager block's Index and objID fields; the
// two were conflated.
//
// Engine names rather than display names because the display name is a
// localised string this server never sees, and because the engine name is what
// lets a log line be matched against the archive it came from. The mapping to
// display names is in docs/matchmaking.md, which only claims the ones actually
// observed on screen.
//
// Both trees served today agree on every identifier they share. A build whose
// archive numbered them differently would make these labels wrong for that
// build -- the value is logged in raw hex regardless, so a mislabel is
// recoverable.
func gameModeName(v uint32) string {
	switch v {
	case 2:
		return "pacman"
	case 3:
		return "teamwanted"
	case 4:
		return "wanted_2"
	case 5:
		return "vip"
	case 6:
		return "assassinate"
	case 7:
		return "teamvip"
	case 8:
		return "advteamwanted"
	case 12:
		return "catsmice"
	case 13:
		return "advwanted"
	default:
		return ""
	}
}

// attrLabel names the readable key/value pair to log alongside an attribute's
// raw hex, for the two identifiers this project has named values for. The hex
// is logged unconditionally by the caller either way -- this only ever adds
// to it, never replaces it. ok is false when the attribute isn't one of these
// two, or its value has no confirmed name.
func attrLabel(id, value uint32) (key, name string, ok bool) {
	switch id {
	case AttrGameMode:
		if name = gameModeName(value); name != "" {
			return "gameMode", name, true
		}
	case AttrSessionType:
		if name = sessionTypeName(value); name != "" {
			return "sessionType", name, true
		}
	}
	return "", "", false
}

// EnvCrossMode names the setting that lets a search be answered with sessions
// of any game mode, not only the one it asked for.
//
// The game does not work that way. A queue draws one mode when the player
// presses PLAY NOW and asks for that mode until they leave the menu, so two
// players who drew differently never see each other -- which on a server with
// few players is most of the time. This makes the server answer the question
// the player probably meant rather than the one their client asked.
//
// It is safe on the client's side and that is established, not hoped: a joiner
// takes the returned session's mode and writes it over its own without ever
// comparing them (0x162c28 on 01.05, 0x155604 on the disc build), and no
// assert anywhere names a mode mismatch.
//
// **A mode a player chose is never substituted.** PLAYER MATCH lets the player
// pick, and nothing in a single query distinguishes a chosen mode from a drawn
// one -- so the scoping is done on the shape of the burst instead: the first
// search of any burst is answered exactly, and only the second and later ones
// are widened. A PLAYER MATCH queue makes one search and then hosts, so it
// never reaches a widened rung. See crossmode.go, which is candid about how
// thin the evidence for that asymmetry is.
//
// What it costs is fidelity: the retail service answered the mode it was asked
// for, every time.
//
// Off unless set. See docs/play-now-lifecycle.md for the flow it changes.
const EnvCrossMode = "ACB_CROSS_MODE_MATCHMAKING"

// SessionAttribute is one property of a session, such as its map or game mode.
type SessionAttribute struct {
	ID    uint32
	Value uint32
}

// attrQueryMode is identifier 0, which is reserved and must never be stored on
// a session or matched against one.
//
// The client writes it into its search parameters (1 at 0x14d130, 2 at
// 0x14d4e8 and 0x14d630) and then lifts it out again at 0x13b607c into the
// request header, where it becomes the second word of a SearchSessions call. It
// refuses to issue the search at all while that word is still zero
// (0x13b49b8). Echoing it back as an ordinary attribute would make a session
// carry a property no query can match.
const attrQueryMode = 0

// Level bands. The client does not search on raw player levels; it searches on
// the index of a band, resolved against the table at 0x020d1520:
//
//	0: 0-5   1: 6-10   2: 11-20   3: 21-40   4: 41-50   5: 51-1000
//
// and 6 for anything above every range (0x14e978). A player asking for no level
// restriction emits the full span 0 to 6 (0x14d730, 0x14d760), which is why
// those are the values a session must carry when the client omits them: filling
// in a plausible level range such as 1 to 50 instead would mean no session ever
// matches any query.
const (
	levelBandMin = 0
	levelBandMax = 6
)

// Session is a game one player is hosting and others may join.
type Session struct {
	TypeID    uint32
	SessionID uint32

	// HostPID is the player hosting. Their addresses are what a joiner is
	// given, which is where the server's involvement ends and peer-to-peer
	// begins.
	HostPID uint32
	HostURL []*qtypes.StationURL

	// Attributes describe the session: its map, mode, slots and so on.
	Attributes []SessionAttribute

	// Public and Private are the participants, by principal.
	Public  []uint32
	Private []uint32

	// Migrating records that MigrateSession named this session and the server
	// could not tell who the new host is yet, so the session must survive its
	// current host leaving. It is cleared as soon as a host is settled on. See
	// (*GameSessionService).migrateSession.
	Migrating bool
}

// HasParticipant reports whether a principal is in the session at all, hosting
// or joined, public or private.
func (s *Session) HasParticipant(pid uint32) bool {
	if s.HostPID == pid {
		return true
	}
	for _, p := range s.Public {
		if p == pid {
			return true
		}
	}
	for _, p := range s.Private {
		if p == pid {
			return true
		}
	}
	return false
}

// Attribute returns a session property.
func (s *Session) Attribute(id uint32) (uint32, bool) {
	for _, a := range s.Attributes {
		if a.ID == id {
			return a.Value, true
		}
	}
	return 0, false
}

// SetAttribute adds or replaces a property.
func (s *Session) SetAttribute(id, value uint32) {
	for i := range s.Attributes {
		if s.Attributes[i].ID == id {
			s.Attributes[i].Value = value
			return
		}
	}
	s.Attributes = append(s.Attributes, SessionAttribute{ID: id, Value: value})
}

// RemoveAttribute drops a property, if it is present.
func (s *Session) RemoveAttribute(id uint32) {
	for i := range s.Attributes {
		if s.Attributes[i].ID == id {
			s.Attributes = append(s.Attributes[:i], s.Attributes[i+1:]...)
			return
		}
	}
}

// WithRequiredSlotAttributes returns attrs with the four slot counts present,
// defaulting any that are missing to zero.
//
// Anywhere a session is described to the client -- a search result, a contact's
// session -- it is turned into a client-side session object by 0x13aa0f4, which
// looks up identifiers 3, 4, 5 and 6 and logs a named complaint for each one it
// cannot find before deriving the free counts from them. A description missing
// any of the four produces a session object with holes in it.
//
// Sessions this server creates always carry all four. This exists for the paths
// that describe a session assembled somewhere else.
func WithRequiredSlotAttributes(attrs []SessionAttribute) []SessionAttribute {
	required := [...]uint32{
		AttrMaxPublicSlots,
		AttrMaxPrivateSlots,
		AttrCurrentPublicSlots,
		AttrCurrentPrivateSlots,
	}

	out := attrs
	for _, id := range required {
		found := false
		for _, a := range out {
			if a.ID == id {
				found = true
				break
			}
		}
		if !found {
			out = append(out, SessionAttribute{ID: id})
		}
	}
	return out
}

// setOccupancy records how many of each pool's slots are taken.
//
// The two pools are counted separately because that is the only thing that
// distinguishes a private session from a public one: privacy is not a flag,
// it is which pool holds the capacity.
func (s *Session) setOccupancy() {
	s.SetAttribute(AttrCurrentPublicSlots, uint32(len(s.Public)))
	s.SetAttribute(AttrCurrentPrivateSlots, uint32(len(s.Private)))
}

// matchesQuery reports whether a session satisfies a SearchSessions query.
//
// The wire format is a flat list of equality pairs with no comparison
// operator (see docs/services.md's "Discovery" section), so what "matches"
// means for anything beyond plain equality is a server-side decision, not
// something recoverable from the client. This follows ref/acb-rdv's
// GameSessionService's own CheckQuery, translated onto this project's own
// (independently established) attribute vocabulary:
//
//   - a session never matches its own host
//   - AttrGameMode and AttrSessionType must match exactly, when the query
//     names them -- unless crossMode is set, which drops the game-mode half;
//     see EnvCrossMode for what that changes and what it costs
//   - AttrMaxCurrentSlots is a ceiling on the session's current occupancy, not
//     a floor on its free slots: see its doc comment for why, and which pool
//     that occupancy is counted in
//   - a session with no room left in that pool never matches, whatever the
//     query asks for. ref/acb-rdv has no such check and would hand back a full
//     session whenever the ceiling was the mode's whole capacity; that is
//     inferred rather than read off the client, but returning a session the
//     joiner cannot be seated in has no useful outcome
//   - AttrLevelBandMin/Max appear in captured queries but their matching
//     semantics are unconfirmed (do they describe the searching player's own
//     band, or an acceptable range?), so they are not filtered on here --
//     a search may return sessions a stricter level match would have excluded
//   - every other parameter is ignored if the session does not carry that
//     attribute at all, rather than treated as a mismatch, since a field this
//     server does not yet stamp on a session should not make it unfindable
//
// Private sessions stay out of search results without a privacy check of their
// own, but through AttrSessionType rather than through the slot arithmetic: a
// private session carries session type 2 and no captured query has ever asked
// for anything but 0 or 1, so the exact-match rule above rejects it.
func (s *Session) matchesQuery(callerPID uint32, params []SessionAttribute, crossMode bool) bool {
	if s.HostPID == callerPID {
		return false
	}

	// Which pool a joiner would be seated in is the session's own business, not
	// the query's -- the query has no field naming a pool. Follow the session's
	// declared type, as ref/acb-rdv's CheckQuery does.
	maxAttr, curAttr := uint32(AttrMaxPublicSlots), uint32(AttrCurrentPublicSlots)
	if t, ok := s.Attribute(AttrSessionType); ok && t == SessionTypePrivate {
		maxAttr, curAttr = AttrMaxPrivateSlots, AttrCurrentPrivateSlots
	}
	maxSlots, _ := s.Attribute(maxAttr)
	curSlots, _ := s.Attribute(curAttr)
	if curSlots >= maxSlots {
		return false
	}

	for _, p := range params {
		switch p.ID {
		case AttrMaxCurrentSlots:
			if curSlots > p.Value {
				return false
			}
		case AttrGameMode:
			// The client asks for one mode and this server answers with that
			// mode, which is what makes a queue hold to what it drew. Dropping
			// the check is safe on the client's side -- the joiner overwrites
			// its own mode with the returned session's and never compares the
			// two (0x162c28 on 01.05, 0x155604 on the disc build) -- but it is
			// a deviation from what the caller asked for, so it happens only
			// when an operator turns it on.
			if crossMode {
				continue
			}
			if value, ok := s.Attribute(p.ID); ok && value != p.Value {
				return false
			}
		case AttrLevelBandMin, AttrLevelBandMax:
			// Unconfirmed semantics; not filtered on, see doc comment above.
		default:
			if value, ok := s.Attribute(p.ID); ok && value != p.Value {
				return false
			}
		}
	}
	return true
}

// Sessions holds every live session.
type Sessions struct {
	mu     sync.Mutex
	byID   map[uint32]*Session
	nextID uint32
}

// NewSessions returns an empty registry.
func NewSessions() *Sessions {
	return &Sessions{byID: make(map[uint32]*Session), nextID: 1}
}

// Create registers a new session and assigns it an identifier.
func (s *Sessions) Create(session *Session) *Session {
	s.mu.Lock()
	defer s.mu.Unlock()

	session.SessionID = s.nextID
	s.nextID++
	s.byID[session.SessionID] = session
	return session
}

// Get returns a session by identifier.
func (s *Sessions) Get(id uint32) (*Session, bool) {
	s.mu.Lock()
	defer s.mu.Unlock()
	session, ok := s.byID[id]
	return session, ok
}

// ByHost returns the session a player is hosting.
func (s *Sessions) ByHost(pid uint32) (*Session, bool) {
	s.mu.Lock()
	defer s.mu.Unlock()

	for _, session := range s.byID {
		if session.HostPID == pid {
			return session, true
		}
	}
	return nil, false
}

// ByParticipant returns the session a player is in, whether hosting or
// joined, public or private.
func (s *Sessions) ByParticipant(pid uint32) (*Session, bool) {
	s.mu.Lock()
	defer s.mu.Unlock()

	for _, session := range s.byID {
		if session.HostPID == pid {
			return session, true
		}
		for _, p := range session.Public {
			if p == pid {
				return session, true
			}
		}
		for _, p := range session.Private {
			if p == pid {
				return session, true
			}
		}
	}
	return nil, false
}

// ByMigratingParticipant returns a session awaiting a new host that the named
// principal is already in.
func (s *Sessions) ByMigratingParticipant(pid uint32) (*Session, bool) {
	s.mu.Lock()
	defer s.mu.Unlock()

	for _, session := range s.byID {
		if session.Migrating && session.HasParticipant(pid) {
			return session, true
		}
	}
	return nil, false
}

// Remove deletes a session.
func (s *Sessions) Remove(id uint32) {
	s.mu.Lock()
	defer s.mu.Unlock()
	delete(s.byID, id)
}

// PrincipalDeparture says what removing a vanished player changed: which
// sessions ended with them, and which they were merely taken out of. The two
// lists are what the caller logs, so an operator can see what a reap removed.
type PrincipalDeparture struct {
	// Ended are the sessions destroyed outright: the ones this player hosted,
	// plus any migrating session their departure left with nobody to adopt it.
	Ended []uint32

	// Left are the sessions the player was removed from as a participant. The
	// session survives with its occupancy corrected -- which matters because
	// matchesQuery refuses a session with no room, so a ghost participant can
	// make a live session unjoinable, not merely overstate it.
	Left []uint32
}

// DropPrincipal removes a vanished player from every session: the ones they
// hosted are destroyed, and the ones they had joined have them removed so the
// occupancy is truthful again. It is the cleanup behind the gateway's
// OnPrincipalGone callback, run when a player's last connection is gone --
// whether by DISCONNECT or by the silence reap -- and it exists because a
// session whose host no longer exists stays live and joinable otherwise,
// consuming the joining client's limited MaxSessionToTry attempts on a host
// that will never answer a probe.
//
// A migrating session is the one shape that must survive its host's departure:
// MigrateSession sets the flag exactly so the session outlives the host while
// a new one is settled on, and leaveSession honours it. This honours it the
// same way -- the departed host is removed from the slot pools and the session
// kept for whoever publishes addresses for it next -- with one addition: if
// the departure leaves a migrating session with nobody in either pool and no
// host but the vanished player, no surviving participant can ever adopt it
// (registerURLs adopts via ByMigratingParticipant, which requires membership),
// so it is ended rather than left as exactly the phantom this cleanup exists
// to remove.
func (s *Sessions) DropPrincipal(pid uint32) PrincipalDeparture {
	s.mu.Lock()
	defer s.mu.Unlock()

	var gone PrincipalDeparture
	for id, session := range s.byID {
		if !session.HasParticipant(pid) {
			continue
		}

		if session.HostPID == pid && !session.Migrating {
			delete(s.byID, id)
			gone.Ended = append(gone.Ended, id)
			continue
		}

		leaving := []uint32{pid}
		session.Public = removeAll(session.Public, leaving)
		session.Private = removeAll(session.Private, leaving)
		session.setOccupancy()

		if session.Migrating && session.HostPID == pid &&
			len(session.Public)+len(session.Private) == 0 {
			delete(s.byID, id)
			gone.Ended = append(gone.Ended, id)
			continue
		}
		gone.Left = append(gone.Left, id)
	}
	return gone
}

// All returns every live session.
func (s *Sessions) All() []*Session {
	s.mu.Lock()
	defer s.mu.Unlock()

	out := make([]*Session, 0, len(s.byID))
	for _, session := range s.byID {
		out = append(out, session)
	}
	return out
}

// Invitation is a pending GameSession invite: who sent it, which session it
// points at, and the message that came with it.
type Invitation struct {
	TypeID    uint32
	SessionID uint32
	SenderPID uint32
	Message   string
	Created   time.Time
}

// Invitations holds pending invites, one list per recipient.
//
// Nothing here pushes an invite to its recipient -- the transport this server
// anticipates for the server calling into a client exists but is unused (see
// docs/services.md's GameSessionService section) -- so an invitation sits
// here until the recipient polls for it with GetInvitationsReceived. This is
// deliberately in-memory rather than in the player database, the same way
// Sessions is: an invite to a session that does not survive a restart is
// meaningless once the session itself is gone.
type Invitations struct {
	mu          sync.Mutex
	byRecipient map[uint32][]Invitation
}

// NewInvitations returns an empty registry.
func NewInvitations() *Invitations {
	return &Invitations{byRecipient: make(map[uint32][]Invitation)}
}

// Add records an invitation for a recipient.
func (i *Invitations) Add(recipient uint32, inv Invitation) {
	i.mu.Lock()
	defer i.mu.Unlock()
	i.byRecipient[recipient] = append(i.byRecipient[recipient], inv)
}

// For returns a recipient's pending invitations.
func (i *Invitations) For(recipient uint32) []Invitation {
	i.mu.Lock()
	defer i.mu.Unlock()
	return append([]Invitation(nil), i.byRecipient[recipient]...)
}

// Remove drops one invitation, matched by session key and sender, and
// reports whether one was found.
func (i *Invitations) Remove(recipient, typeID, sessionID, sender uint32) bool {
	i.mu.Lock()
	defer i.mu.Unlock()

	list := i.byRecipient[recipient]
	for idx, inv := range list {
		if inv.TypeID == typeID && inv.SessionID == sessionID && inv.SenderPID == sender {
			i.byRecipient[recipient] = append(list[:idx], list[idx+1:]...)
			return true
		}
	}
	return false
}

// GameSessionService implements protocol 0x2A.
//
// This is matchmaking. A player creates a session, others search for it and
// join, and the server hands joiners the host's addresses. Gameplay itself is
// peer-to-peer and never passes through here.
type GameSessionService struct {
	Sessions    *Sessions
	Stations    *Stations
	Invitations *Invitations

	// PeerPort corrects the port in the addresses a host publishes for its
	// session, which are the ones a joining player actually sends to. See
	// PeerPortRemap.
	PeerPort PeerPortRemap

	// CrossMode widens a PLAY NOW queue past the mode it drew, from the second
	// search of its burst onward. Off by default; see EnvCrossMode, and
	// crossmode.go for how a PLAY NOW burst is told from a PLAYER MATCH one.
	CrossMode bool

	// streaks is how that telling-apart is done. Always allocated, and inert
	// unless CrossMode is set.
	streaks *searchStreaks

	// FakeSessions makes every search answer with this many invented sessions
	// on top of the real ones. Zero, the default, invents nothing.
	//
	// A diagnostic fixture, not a feature -- see fakesessions.go for what it is
	// for and why the sessions it reports can never be joined.
	FakeSessions int
}

// NewGameSessionService builds the service.
//
// PeerPort defaults off; see EnvPeerPortRemap for why this is opt-in rather
// than assumed. cmd/acbserver sets it explicitly from ACB_PEER_PORT_REMAP
// after construction.
func NewGameSessionService(sessions *Sessions, stations *Stations) *GameSessionService {
	return &GameSessionService{
		Sessions:    sessions,
		Stations:    stations,
		Invitations: NewInvitations(),
		streaks:     newSearchStreaks(),
	}
}

// queryModeInSession reads the client's own account of whether it already has a
// session out of the query-mode word.
//
// That word is `base + 2 × SearchStrategy` on the 01.05 client, where the base
// is 1 before the caller has a session and 2 after, and SearchStrategy is an
// attribute this server serves in the mode's settings document. So the value is
// 1 or 3 for a caller without a session and 2 or 4 for one with, and its
// **parity** carries the meaning whatever strategy is served -- which is why
// this tests the low bit rather than comparing against 3 and 4. The disc build,
// which has no strategy term at all, sends a bare 1 or 2 and reads the same way.
//
// **Only 1 and 2 have ever been seen**: 109 and 2,799 of the 2,908 queries in
// ref/captures, and never a 3 or a 4. That is not evidence the strategy term is
// imaginary -- it says the strategy served while those captures were taken was
// 0, which is the only value that makes base and total coincide. The parity
// rule is what to keep trusting; the 3 and 4 above remain read off the client
// rather than off the wire.
func queryModeInSession(queryMode uint32) bool { return queryMode%2 == 0 }

// Service returns the RMC registration.
func (g *GameSessionService) Service() *rmc.Service {
	return &rmc.Service{
		Protocol: rmc.ProtoGameSession,
		Methods: map[uint32]rmc.MethodHandler{
			MethodGameSessionCreate:                 g.createSession,
			MethodGameSessionMigrate:                g.migrateSession,
			MethodGameSessionGet:                    g.getSession,
			MethodGameSessionSearch:                 g.searchSessions,
			MethodGameSessionAddParticipants:        g.addParticipants,
			MethodGameSessionRemoveParticipants:     g.removeParticipants,
			MethodGameSessionUpdate:                 g.updateSession,
			MethodGameSessionLeave:                  g.leaveSession,
			MethodGameSessionAbandon:                g.leaveSession,
			MethodGameSessionRegisterURLs:           g.registerURLs,
			MethodGameSessionSendInvitation:         g.sendInvitation,
			MethodGameSessionGetInvitationsReceived: g.getInvitationsReceived,
			MethodGameSessionAcceptInvitation:       g.acceptInvitation,
		},
		Names: map[uint32]string{
			MethodGameSessionCreate:                 "CreateSession",
			MethodGameSessionUpdate:                 "UpdateSession",
			MethodGameSessionMigrate:                "MigrateSession",
			MethodGameSessionLeave:                  "LeaveSession",
			MethodGameSessionGet:                    "GetSession",
			MethodGameSessionSearch:                 "SearchSessions",
			MethodGameSessionAddParticipants:        "AddParticipants",
			MethodGameSessionRemoveParticipants:     "RemoveParticipants",
			MethodGameSessionSendInvitation:         "SendInvitation",
			MethodGameSessionGetInvitationsReceived: "GetInvitationsReceived",
			MethodGameSessionAcceptInvitation:       "AcceptInvitation",
			MethodGameSessionRegisterURLs:           "RegisterURLs",
			MethodGameSessionAbandon:                "AbandonSession",
		},
	}
}

// readSession reads a GameSession: a type identifier and a list of properties.
func readSession(r *qtypes.Reader) (uint32, []SessionAttribute, error) {
	typeID, err := r.U32()
	if err != nil {
		return 0, nil, fmt.Errorf("reading session type: %w", err)
	}

	count, err := r.ListLen()
	if err != nil {
		return 0, nil, fmt.Errorf("reading attribute count: %w", err)
	}
	if count < 0 || count > 256 {
		return 0, nil, fmt.Errorf("implausible attribute count %d", count)
	}

	attrs, err := readAttributePairs(r, "attribute", count)
	if err != nil {
		return 0, nil, err
	}
	return typeID, attrs, nil
}

// readAttributePairs reads count {id, value} pairs, the flat form both a
// session's property list and a query's parameter list take on the wire. what
// names the element in errors, matching the name the count was read under.
func readAttributePairs(r *qtypes.Reader, what string, count int) ([]SessionAttribute, error) {
	attrs := make([]SessionAttribute, 0, count)
	for i := 0; i < count; i++ {
		id, err := r.U32()
		if err != nil {
			return nil, fmt.Errorf("reading %s %d: %w", what, i, err)
		}
		value, err := r.U32()
		if err != nil {
			return nil, fmt.Errorf("reading %s %d value: %w", what, i, err)
		}
		attrs = append(attrs, SessionAttribute{ID: id, Value: value})
	}
	return attrs, nil
}

// registeredURLs returns the addresses a principal registered with Secure when
// it connected, which is the best a session can publish for a host that has not
// called RegisterURLs yet.
func (g *GameSessionService) registeredURLs(pid uint32) []*qtypes.StationURL {
	if g.Stations == nil {
		return nil
	}
	station, ok := g.Stations.ByPID(pid)
	if !ok {
		return nil
	}

	urls := append([]*qtypes.StationURL(nil), station.URLs...)
	if station.Public != nil {
		urls = append(urls, station.Public)
	}
	return urls
}

// createSession handles CreateSession(GameSession session) and returns the key
// identifying it.
func (g *GameSessionService) createSession(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	typeID, attrs, err := readSession(qtypes.NewReader(req.Body))
	if err != nil {
		return nil, err
	}

	pid := callerPID(ctx)

	session := &Session{TypeID: typeID, HostPID: pid, Attributes: attrs}

	// Identifier 0 is the query-mode selector and belongs in a search request's
	// header, not on a session. Drop it if the client's property list carried
	// one through.
	session.RemoveAttribute(attrQueryMode)

	// The client searches on level bounds even when it did not set them, so
	// absent ones are filled with the span that means "no restriction". These
	// are band indices, not levels.
	if _, ok := session.Attribute(AttrLevelBandMin); !ok {
		session.SetAttribute(AttrLevelBandMin, levelBandMin)
	}
	if _, ok := session.Attribute(AttrLevelBandMax); !ok {
		session.SetAttribute(AttrLevelBandMax, levelBandMax)
	}

	// All four slot counts must exist or the client complains about each
	// missing one by name and cannot derive the free counts. The capacities
	// come from the client; the occupancies start empty.
	//
	// The host is not placed in the session here. It joins itself immediately
	// afterwards through AddParticipants, and adding it in both places counts
	// it twice and misreports the free slots.
	if _, ok := session.Attribute(AttrMaxPublicSlots); !ok {
		session.SetAttribute(AttrMaxPublicSlots, 0)
	}
	if _, ok := session.Attribute(AttrMaxPrivateSlots); !ok {
		session.SetAttribute(AttrMaxPrivateSlots, 0)
	}
	session.SetAttribute(AttrCurrentPublicSlots, 0)
	session.SetAttribute(AttrCurrentPrivateSlots, 0)

	g.Sessions.Create(session)

	// Adopt whatever addresses the host registered when it connected. It may
	// also publish them explicitly through RegisterURLs.
	session.HostURL = g.registeredURLs(pid)

	attrsLog := make([]any, 0, len(attrs)*2+8)
	attrsLog = append(attrsLog,
		"peer", ctx.Peer, "host", pid,
		"typeID", typeID, "sessionID", session.SessionID,
		"urls", len(session.HostURL))
	for _, a := range attrs {
		attrsLog = append(attrsLog, fmt.Sprintf("attr%#x", a.ID), a.Value)
		if key, name, ok := attrLabel(a.ID, a.Value); ok {
			attrsLog = append(attrsLog, key, name)
		}
	}
	ctx.Logger().Info("session created", attrsLog...)

	w := qtypes.NewWriter()
	w.U32(session.TypeID)
	w.U32(session.SessionID)
	return w.Bytes(), nil
}

// updateSession handles UpdateSession(GameSessionUpdate update), which is a
// session key followed by the properties to change.
func (g *GameSessionService) updateSession(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	r := qtypes.NewReader(req.Body)

	typeID, sessionID, err := readSessionKey(r)
	if err != nil {
		return nil, err
	}

	count, err := r.ListLen()
	if err != nil {
		return nil, fmt.Errorf("reading attribute count: %w", err)
	}
	if count < 0 || count > 256 {
		return nil, fmt.Errorf("implausible attribute count %d", count)
	}

	session, ok := g.Sessions.Get(sessionID)
	if !ok {
		ctx.Logger().Warn("update for an unknown session",
			"peer", ctx.Peer, "sessionID", sessionID)
		return nil, rmc.Error(rmc.ErrGameSessionInvalidSessionKey)
	}

	// The count is capped above, at the same bound readSession applies to a
	// session's property list, so an inflated count is refused before any
	// pair is applied.
	//
	// The pairs are applied as they are read, so this loop stays inline rather
	// than going through readAttributePairs: a malformed list still applies the
	// pairs that decoded before the error, and hoisting the read would change
	// what state such a request leaves behind.
	for i := 0; i < count; i++ {
		id, err := r.U32()
		if err != nil {
			return nil, fmt.Errorf("reading attribute %d: %w", i, err)
		}
		value, err := r.U32()
		if err != nil {
			return nil, fmt.Errorf("reading attribute %d value: %w", i, err)
		}
		session.SetAttribute(id, value)
	}

	ctx.Logger().Info("session updated",
		"peer", ctx.Peer, "typeID", typeID, "sessionID", sessionID, "changed", count)
	return nil, nil
}

// migrateSession handles MigrateSession(GameSessionKey key) and answers with
// the key of the session that survived, so that a session outlives the player
// hosting it.
//
// **The request shape is established from the wire.** All three calls captured
// in the 2026-08-23 two-player session carry eight bytes, `01000000 0N000000`,
// and the leading word is 1 in every one -- the type identifier every
// CreateSession in the same log was answered with -- while the trailing word is
// 1, 3 and 4, each of which is a session this server had minted and had not yet
// removed. That is a GameSessionKey, not a lone identifier.
//
// **The caller is the incoming host, not the outgoing one.** In all three
// captures the principal issuing the call is a *participant* of the named
// session rather than its host, and in two of them the host tore the session
// down within a second afterwards (`AbandonSession` at 09:03:07.834 against the
// migration at 09:03:07.339, and a `LeaveSession` five seconds after the
// 08:07:06 one). So the surviving player asks for the session, and the host
// then departs. Handing the session to the caller here, rather than waiting for
// its RegisterURLs, is what makes that ordering safe: by the time the old host
// leaves it is no longer the host, so leaveSession's "a session nobody hosts is
// over" branch does not fire.
//
// The old host's addresses go with the old host. They are replaced with
// whatever the new host registered with Secure, and are replaced again the
// moment it publishes its own through RegisterURLs -- serving a departed host's
// addresses to a joiner is strictly worse than serving none.
//
// **The response shape is inferred**, from `ref/acb-rdv`'s
// `GameSessionService.cs` case 4, which answers with the same key it was given
// (`RMCPacketResponseGameSessionService_MigrateSession`). Nothing on the PS3
// side corroborates it: the client's response dispatcher at 0x14a3db0 indexes
// its jump table at 0x014a3e44 by method - 1, so entry 3 is what would settle
// whether this reply is read at all, and no disassembly of it has been done.
// The key is sent rather than an empty body because the two failure modes are
// not symmetric -- a decoder that reads nothing ignores a trailing eight bytes,
// where a decoder that reads a key from an empty body reads past the end.
//
// A caller that is not in the session is not made its host. The session is
// flagged instead, and registerURLs adopts whoever publishes addresses for it
// next; that is the path ref/acb-rdv takes for every migration, and it is kept
// here for the orderings this capture did not show.
func (g *GameSessionService) migrateSession(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	typeID, sessionID, err := readSessionKey(qtypes.NewReader(req.Body))
	if err != nil {
		return nil, err
	}

	pid := callerPID(ctx)

	session, ok := g.Sessions.Get(sessionID)
	if !ok {
		ctx.Logger().Warn("migration of an unknown session",
			"peer", ctx.Peer, "principal", pid, "sessionID", sessionID)
		return nil, rmc.Error(rmc.ErrGameSessionInvalidSessionKey)
	}

	previous := session.HostPID
	if session.HasParticipant(pid) {
		session.HostPID = pid
		session.HostURL = g.registeredURLs(pid)
		session.Migrating = false
	} else {
		session.Migrating = true
	}

	ctx.Logger().Info("session migrated",
		"peer", ctx.Peer, "typeID", typeID, "sessionID", sessionID,
		"previousHost", previous, "host", session.HostPID,
		"awaitingHost", session.Migrating, "urls", len(session.HostURL))

	w := qtypes.NewWriter()
	w.U32(session.TypeID)
	w.U32(session.SessionID)
	return w.Bytes(), nil
}

// registerURLs handles RegisterURLs(qlist<StationURL> urls).
//
// It carries no session key: the addresses belong to whichever session the
// caller is hosting. This publishes what a joining player is eventually handed,
// so it is the last thing the server does before the two peers talk directly.
func (g *GameSessionService) registerURLs(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	urls, err := readStationURLs(qtypes.NewReader(req.Body), g.PeerPort)
	if err != nil {
		return nil, err
	}

	pid := callerPID(ctx)

	session, ok := g.Sessions.ByHost(pid)
	if !ok {
		// A session left waiting for a host by MigrateSession takes whoever
		// publishes addresses for it next, which is ref/acb-rdv's whole
		// migration mechanism (its case 21 reads the new host out of the first
		// URL's PID field and clears the flag). Reached only when migrateSession
		// could not name the new host itself.
		session, ok = g.Sessions.ByMigratingParticipant(pid)
		if !ok {
			ctx.Logger().Warn("addresses published by a player hosting nothing",
				"peer", ctx.Peer, "principal", pid)
			return nil, nil
		}
		session.HostPID = pid
		session.Migrating = false
		ctx.Logger().Info("session host migrated",
			"peer", ctx.Peer, "sessionID", session.SessionID, "host", pid)
	}
	session.HostURL = urls

	attrs := []any{"peer", ctx.Peer, "sessionID", session.SessionID}
	for i, u := range urls {
		attrs = append(attrs, fmt.Sprintf("url%d", i), u.String())
	}
	ctx.Logger().Info("session addresses published", attrs...)
	return nil, nil
}

// readSessionKey reads a GameSessionKey: a type identifier and a session
// identifier.
func readSessionKey(r *qtypes.Reader) (typeID, sessionID uint32, err error) {
	if typeID, err = r.U32(); err != nil {
		return 0, 0, fmt.Errorf("reading session type: %w", err)
	}
	if sessionID, err = r.U32(); err != nil {
		return 0, 0, fmt.Errorf("reading session identifier: %w", err)
	}
	return typeID, sessionID, nil
}

// readQuery reads a SearchSessions query: two header words, then a flat list
// of equality pairs.
//
// The first word is **the gathering type id** -- the same identifier
// CreateSession stamps on a session and the session key carries afterwards --
// and not "a constant", which is what this said until the captures were parsed
// against protos/rmc_bodies.ksy. It is 1 on all 2,908 captured calls, which is
// why calling it a constant cost nothing and why nobody noticed. It is
// discarded because this server serves one kind of gathering; a server that
// ever served two would be throwing away the discriminator between them.
//
// The second is the query mode: attribute 0, lifted out of the parameter list
// on the client's own side (see docs/services.md's GameSession section).
func readQuery(r *qtypes.Reader) (mode uint32, params []SessionAttribute, err error) {
	if _, err = r.U32(); err != nil {
		return 0, nil, fmt.Errorf("reading the query's gathering type: %w", err)
	}
	if mode, err = r.U32(); err != nil {
		return 0, nil, fmt.Errorf("reading query mode: %w", err)
	}

	count, err := r.ListLen()
	if err != nil {
		return 0, nil, fmt.Errorf("reading query parameter count: %w", err)
	}
	if count < 0 || count > 64 {
		return 0, nil, fmt.Errorf("implausible query parameter count %d", count)
	}

	if params, err = readAttributePairs(r, "query parameter", count); err != nil {
		return 0, nil, err
	}
	return mode, params, nil
}

// writeSearchResult writes a session the way both GetSession and
// SearchSessions describe one: the shape recovered from the client's own
// decoder at 0x14a3608 (see docs/services.md).
func writeSearchResult(w *qtypes.Writer, s *Session) {
	w.U32(s.TypeID)
	w.U32(s.SessionID)
	w.U32(s.HostPID)
	w.ListLen(len(s.HostURL))
	for _, u := range s.HostURL {
		w.String(u.String())
	}
	attrs := WithRequiredSlotAttributes(s.Attributes)
	w.ListLen(len(attrs))
	for _, a := range attrs {
		w.U32(a.ID)
		w.U32(a.Value)
	}
}

// getSession handles GetSession(GameSessionKey key) and answers with one
// search result, or a GameSession error if the session is gone or full.
func (g *GameSessionService) getSession(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	_, sessionID, err := readSessionKey(qtypes.NewReader(req.Body))
	if err != nil {
		return nil, err
	}

	session, ok := g.Sessions.Get(sessionID)
	if !ok {
		ctx.Logger().Warn("GetSession for an unknown session",
			"peer", ctx.Peer, "sessionID", sessionID)
		return nil, rmc.Error(rmc.ErrGameSessionInvalidSessionKey)
	}

	maxPublic, _ := session.Attribute(AttrMaxPublicSlots)
	curPublic, _ := session.Attribute(AttrCurrentPublicSlots)
	maxPrivate, _ := session.Attribute(AttrMaxPrivateSlots)
	curPrivate, _ := session.Attribute(AttrCurrentPrivateSlots)

	if curPublic >= maxPublic && curPrivate >= maxPrivate {
		// Privacy is the slot split (see AttrMaxPublicSlots' doc comment): a
		// session with capacity only in the private pool is a private one, and
		// the reverse. Which of the two errors to send when both are full is
		// therefore inferred from that shape, not from a signal the request
		// carries -- GetSession has no field saying which pool the caller
		// wanted.
		respErr := rmc.Error(rmc.ErrGameSessionNoPublicSlotLeft)
		if maxPrivate > 0 && maxPublic == 0 {
			respErr = rmc.Error(rmc.ErrGameSessionNoPrivateSlotLeft)
		}
		ctx.Logger().Info("GetSession: session full",
			"peer", ctx.Peer, "sessionID", sessionID)
		return nil, respErr
	}

	ctx.Logger().Info("session found",
		"peer", ctx.Peer, "sessionID", sessionID, "host", session.HostPID)

	w := qtypes.NewWriter()
	writeSearchResult(w, session)
	return w.Bytes(), nil
}

// searchSessions handles SearchSessions(GameSessionQuery query) and answers
// with every live session that matches -- see (*Session).matchesQuery for
// what "matches" means here.
func (g *GameSessionService) searchSessions(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	queryMode, params, err := readQuery(qtypes.NewReader(req.Body))
	if err != nil {
		return nil, err
	}

	pid := callerPID(ctx)

	// Whether this particular search may be answered with other modes. Only a
	// burst that has run past its first rung qualifies, which is what keeps a
	// chosen PLAYER MATCH mode exact -- see crossmode.go.
	widen := false
	if g.CrossMode {
		mode, _ := attrValue(params, AttrGameMode)
		widen = g.streaks.observe(pid, mode, queryModeInSession(queryMode), time.Now())
	}

	var matched []*Session
	if g.FakeSessions > 0 {
		// Ahead of the real ones, so the client walks invented candidates
		// first and its attempt machinery is what gets exercised. That is the
		// point of the fixture, and it is what makes the count meaningful:
		// the client attempts only MaxSessionToTry candidates -- five, in the
		// served archive -- so four phantoms leave exactly one attempt for a
		// real session, and more than four crowd a real player out.
		matched = append(matched, fakeSessions(params, g.FakeSessions)...)
		logFakeSessions(ctx, len(matched), params)
	}
	for _, session := range g.Sessions.All() {
		if session.matchesQuery(pid, params, widen) {
			matched = append(matched, session)
		}
	}

	// The attribute IDs and values themselves, not just the count -- this is
	// the only way to tell, after the fact, whether a search that came back
	// empty was actually filtering on something (e.g. AttrGameMode) or was
	// genuinely open and just found nothing live.
	paramsLog := make([]any, 0, len(params)*2)
	for _, p := range params {
		paramsLog = append(paramsLog, fmt.Sprintf("param%#x", p.ID), p.Value)
		if key, name, ok := attrLabel(p.ID, p.Value); ok {
			paramsLog = append(paramsLog, key, name)
		}
	}
	// queryMode is logged because it was read and thrown away, and another
	// implementation of this protocol branches on it -- treating one value as
	// "the caller is not in a session yet" and another as "the caller already
	// is", which is not a distinction anything here has ever recorded. What
	// this build actually sends, and whether it differs between PLAY NOW and
	// PLAYER MATCH, is unobserved: every value below is the first evidence.
	logArgs := append([]any{"peer", ctx.Peer, "principal", pid,
		"queryMode", queryMode,
		"params", len(params), "matched", len(matched)}, paramsLog...)

	// How many of those matched only because the mode check was dropped. It is
	// the one number that says whether the setting is doing anything, and it
	// distinguishes "cross-mode is on" from "cross-mode is working".
	if g.CrossMode {
		crossed := 0
		if want, ok := attrValue(params, AttrGameMode); ok {
			for _, s := range matched {
				if mode, ok := s.Attribute(AttrGameMode); ok && mode != want {
					crossed++
				}
			}
		}
		// widened says whether this search was allowed other modes at all --
		// the answer to "is it treating me as PLAY NOW?" -- and otherModes says
		// whether that made any difference to what went back.
		logArgs = append(logArgs, "widened", widen, "otherModes", crossed)
	}
	ctx.Logger().Info("sessions searched", logArgs...)

	w := qtypes.NewWriter()
	w.ListLen(len(matched))
	for _, session := range matched {
		writeSearchResult(w, session)
	}
	return w.Bytes(), nil
}

// readPIDList reads a list of principal identifiers.
func readPIDList(r *qtypes.Reader, what string) ([]uint32, error) {
	count, err := r.ListLen()
	if err != nil {
		return nil, fmt.Errorf("reading %s count: %w", what, err)
	}
	if count < 0 || count > 64 {
		return nil, fmt.Errorf("implausible %s count %d", what, count)
	}

	out := make([]uint32, 0, count)
	for i := 0; i < count; i++ {
		pid, err := r.U32()
		if err != nil {
			return nil, fmt.Errorf("reading %s %d: %w", what, i, err)
		}
		out = append(out, pid)
	}
	return out, nil
}

// addParticipants handles
// AddParticipants(GameSessionKey key, qlist<u32> public, qlist<u32> private).
//
// The host calls it immediately after creating a session, to place itself in
// it. Refusing the call makes the client abandon the session it just made.
func (g *GameSessionService) addParticipants(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	r := qtypes.NewReader(req.Body)

	_, sessionID, err := readSessionKey(r)
	if err != nil {
		return nil, err
	}
	public, err := readPIDList(r, "public participant")
	if err != nil {
		return nil, err
	}
	private, err := readPIDList(r, "private participant")
	if err != nil {
		return nil, err
	}

	session, ok := g.Sessions.Get(sessionID)
	if !ok {
		ctx.Logger().Warn("participants added to an unknown session",
			"peer", ctx.Peer, "sessionID", sessionID)
		return nil, rmc.Error(rmc.ErrGameSessionInvalidSessionKey)
	}

	session.Public = addMissing(session.Public, public)
	session.Private = addMissing(session.Private, private)
	session.setOccupancy()

	ctx.Logger().Info("participants added",
		"peer", ctx.Peer, "sessionID", sessionID,
		"public", public, "private", private,
		"nowInSession", len(session.Public)+len(session.Private))
	return nil, nil
}

// removeParticipants is the inverse.
func (g *GameSessionService) removeParticipants(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	r := qtypes.NewReader(req.Body)

	_, sessionID, err := readSessionKey(r)
	if err != nil {
		return nil, err
	}
	leaving, err := readPIDList(r, "participant")
	if err != nil {
		return nil, err
	}

	session, ok := g.Sessions.Get(sessionID)
	if !ok {
		return nil, nil
	}

	session.Public = removeAll(session.Public, leaving)
	session.Private = removeAll(session.Private, leaving)
	session.setOccupancy()

	ctx.Logger().Info("participants removed",
		"peer", ctx.Peer, "sessionID", sessionID, "removed", leaving)
	return nil, nil
}

// addMissing appends the principals not already present.
func addMissing(existing, adding []uint32) []uint32 {
	for _, pid := range adding {
		found := false
		for _, have := range existing {
			if have == pid {
				found = true
				break
			}
		}
		if !found {
			existing = append(existing, pid)
		}
	}
	return existing
}

// removeAll drops every named principal.
func removeAll(existing, removing []uint32) []uint32 {
	out := existing[:0]
	for _, have := range existing {
		drop := false
		for _, pid := range removing {
			if have == pid {
				drop = true
				break
			}
		}
		if !drop {
			out = append(out, have)
		}
	}
	return out
}

// leaveSession handles both LeaveSession and AbandonSession.
func (g *GameSessionService) leaveSession(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	r := qtypes.NewReader(req.Body)

	_, sessionID, err := readSessionKey(r)
	if err != nil {
		return nil, err
	}

	pid := callerPID(ctx)

	session, ok := g.Sessions.Get(sessionID)
	if !ok {
		return nil, nil
	}

	// A session nobody hosts is over -- unless MigrateSession has named it and
	// no new host has been settled on yet, in which case the departure is the
	// whole point of the migration and destroying the session here would strand
	// the players it was migrated for. Once migrateSession has handed the
	// session to its new host this branch no longer sees the outgoing one as the
	// host at all, so the flag only covers the ordering where the host leaves
	// first.
	if session.HostPID == pid && !session.Migrating {
		g.Sessions.Remove(sessionID)
		ctx.Logger().Info("session ended", "peer", ctx.Peer, "sessionID", sessionID)
		return nil, nil
	}
	if session.HostPID == pid {
		ctx.Logger().Info("host left a session awaiting migration",
			"peer", ctx.Peer, "sessionID", sessionID)
	}

	// Both pools, because AddParticipants puts the host in whichever one the
	// session's capacity lives in -- the private one for a private session --
	// and a departing host left listed there keeps the occupancy wrong for
	// whoever takes the session over.
	leaving := []uint32{pid}
	session.Public = removeAll(session.Public, leaving)
	session.Private = removeAll(session.Private, leaving)
	session.setOccupancy()

	ctx.Logger().Info("participant left",
		"peer", ctx.Peer, "sessionID", sessionID,
		"remaining", len(session.Public)+len(session.Private))
	return nil, nil
}

// readInvitation reads a GameSessionInvitation: a session key, the
// recipients' principal IDs, and a message.
func readInvitation(r *qtypes.Reader) (typeID, sessionID uint32, recipients []uint32, message string, err error) {
	if typeID, sessionID, err = readSessionKey(r); err != nil {
		return 0, 0, nil, "", err
	}
	if recipients, err = readPIDList(r, "invitation recipient"); err != nil {
		return 0, 0, nil, "", err
	}
	if message, err = r.String(); err != nil {
		return 0, 0, nil, "", fmt.Errorf("reading invitation message: %w", err)
	}
	return typeID, sessionID, recipients, message, nil
}

// sendInvitation handles
// SendInvitation(GameSessionInvitation invitation), where the invitation
// carries a session key, the recipients' principal IDs, and a message.
//
// Invitations are held here rather than pushed to the recipient immediately;
// see the Invitations type doc for why. A recipient learns of one the next
// time they call GetInvitationsReceived.
func (g *GameSessionService) sendInvitation(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	typeID, sessionID, recipients, message, err := readInvitation(qtypes.NewReader(req.Body))
	if err != nil {
		return nil, err
	}

	sender := callerPID(ctx)

	now := time.Now()
	for _, recipient := range recipients {
		g.Invitations.Add(recipient, Invitation{
			TypeID:    typeID,
			SessionID: sessionID,
			SenderPID: sender,
			Message:   message,
			Created:   now,
		})
	}

	ctx.Logger().Info("invitation sent",
		"peer", ctx.Peer, "sender", sender, "typeID", typeID, "sessionID", sessionID,
		"recipients", recipients, "message", message)
	return nil, nil
}

// getInvitationsReceived handles
// GetInvitationsReceived(u32 sessionType, ResultRange range) and answers with
// this player's pending invitations, most recent first.
//
// sessionType of 0 is treated as "any type", matching the query-mode
// convention the client's own SearchSessions header uses (see
// attrQueryMode) -- this call's exact filtering behaviour is otherwise
// unconfirmed; see docs/services.md's note on GetInvitationsReceived being
// inferred rather than settled against a capture. A range Size of 0 is
// treated as "no limit" for the same reason.
func (g *GameSessionService) getInvitationsReceived(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	r := qtypes.NewReader(req.Body)

	sessionType, err := r.U32()
	if err != nil {
		return nil, fmt.Errorf("reading session type: %w", err)
	}
	offset, err := r.U32()
	if err != nil {
		return nil, fmt.Errorf("reading result range offset: %w", err)
	}
	size, err := r.U32()
	if err != nil {
		return nil, fmt.Errorf("reading result range size: %w", err)
	}

	pid := callerPID(ctx)

	pending := g.Invitations.For(pid)
	sort.Slice(pending, func(i, j int) bool { return pending[i].Created.After(pending[j].Created) })

	if sessionType != 0 {
		filtered := pending[:0]
		for _, inv := range pending {
			if inv.TypeID == sessionType {
				filtered = append(filtered, inv)
			}
		}
		pending = filtered
	}

	start := int(offset)
	if start > len(pending) {
		start = len(pending)
	}
	end := len(pending)
	if size != 0 && start+int(size) < end {
		end = start + int(size)
	}
	page := pending[start:end]

	ctx.Logger().Info("invitations requested",
		"peer", ctx.Peer, "principal", pid, "sessionType", sessionType,
		"pending", len(pending), "returned", len(page))

	w := qtypes.NewWriter()
	w.ListLen(len(page))
	for _, inv := range page {
		w.U32(inv.TypeID)
		w.U32(inv.SessionID)
		w.U32(inv.SenderPID)
		w.String(inv.Message)
		w.U64(qtypes.PackDateTime(inv.Created))
	}
	return w.Bytes(), nil
}

// acceptInvitation handles
// AcceptInvitation(GameSessionInvitationReceived invitation): the same shape
// GetInvitationsReceived hands back, echoed to say which one was accepted.
//
// This only clears the invitation. It does not join the session on the
// caller's behalf: the host addresses a joiner needs come from GetSession, and
// the client has to ask for them itself.
func (g *GameSessionService) acceptInvitation(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	r := qtypes.NewReader(req.Body)

	typeID, sessionID, err := readSessionKey(r)
	if err != nil {
		return nil, err
	}
	sender, err := r.U32()
	if err != nil {
		return nil, fmt.Errorf("reading invitation sender: %w", err)
	}
	if _, err := r.String(); err != nil {
		return nil, fmt.Errorf("reading invitation message: %w", err)
	}
	if _, err := r.U64(); err != nil {
		return nil, fmt.Errorf("reading invitation creation time: %w", err)
	}

	pid := callerPID(ctx)

	found := g.Invitations.Remove(pid, typeID, sessionID, sender)

	ctx.Logger().Info("invitation accepted",
		"peer", ctx.Peer, "principal", pid, "sender", sender,
		"typeID", typeID, "sessionID", sessionID, "found", found)
	return nil, nil
}
