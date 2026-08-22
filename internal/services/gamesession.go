package services

import (
	"fmt"
	"sync"

	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

// GameSession method IDs.
const (
	MethodCreateSession      = 1
	MethodUpdateSession      = 2
	MethodMigrateSession     = 4
	MethodLeaveSession       = 5
	MethodGetSession         = 6
	MethodSearchSessions     = 7
	MethodAddParticipants    = 8
	MethodRemoveParticipants = 9
	MethodRegisterURLs       = 21
	MethodAbandonSession     = 23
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

	// The ISO-3166 country index, resolved against the 110-entry table at
	// 0x021aa12c by the loop at 0x14e5f4, which stores the index and 0 on miss.
	AttrCountryIndex = 0x68

	AttrGameMode = 0x6C

	// Required free public slots: the mode's capacity less the caller's party
	// size, computed at 0x14d4f8.
	AttrRequiredFreeSlots = 0x6D

	AttrSessionType = 0x6E
)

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

// Remove deletes a session.
func (s *Sessions) Remove(id uint32) {
	s.mu.Lock()
	defer s.mu.Unlock()
	delete(s.byID, id)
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

// GameSessionService implements protocol 0x2A.
//
// This is matchmaking. A player creates a session, others search for it and
// join, and the server hands joiners the host's addresses. Gameplay itself is
// peer-to-peer and never passes through here.
type GameSessionService struct {
	Sessions *Sessions
	Stations *Stations
}

// NewGameSessionService builds the service.
func NewGameSessionService(sessions *Sessions, stations *Stations) *GameSessionService {
	return &GameSessionService{Sessions: sessions, Stations: stations}
}

// Service returns the RMC registration.
func (g *GameSessionService) Service() *rmc.Service {
	return &rmc.Service{
		Protocol: rmc.ProtoGameSession,
		Methods: map[uint32]rmc.MethodHandler{
			MethodCreateSession:      g.createSession,
			MethodAddParticipants:    g.addParticipants,
			MethodRemoveParticipants: g.removeParticipants,
			MethodUpdateSession:      g.updateSession,
			MethodLeaveSession:       g.leaveSession,
			MethodAbandonSession:     g.leaveSession,
			MethodRegisterURLs:       g.registerURLs,
		},
		Names: map[uint32]string{
			MethodCreateSession:      "CreateSession",
			MethodUpdateSession:      "UpdateSession",
			MethodMigrateSession:     "MigrateSession",
			MethodLeaveSession:       "LeaveSession",
			MethodGetSession:         "GetSession",
			MethodSearchSessions:     "SearchSessions",
			MethodAddParticipants:    "AddParticipants",
			MethodRemoveParticipants: "RemoveParticipants",
			MethodRegisterURLs:       "RegisterURLs",
			MethodAbandonSession:     "AbandonSession",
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

	attrs := make([]SessionAttribute, 0, count)
	for i := 0; i < count; i++ {
		id, err := r.U32()
		if err != nil {
			return 0, nil, fmt.Errorf("reading attribute %d: %w", i, err)
		}
		value, err := r.U32()
		if err != nil {
			return 0, nil, fmt.Errorf("reading attribute %d value: %w", i, err)
		}
		attrs = append(attrs, SessionAttribute{ID: id, Value: value})
	}
	return typeID, attrs, nil
}

// createSession handles CreateSession(GameSession session) and returns the key
// identifying it.
func (g *GameSessionService) createSession(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	typeID, attrs, err := readSession(qtypes.NewReader(req.Body))
	if err != nil {
		return nil, err
	}

	var pid uint32
	if ctx.Account != nil {
		pid = ctx.Account.PID
	}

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
	if g.Stations != nil {
		if station, ok := g.Stations.ByPID(pid); ok {
			session.HostURL = append([]*qtypes.StationURL(nil), station.URLs...)
			if station.Public != nil {
				session.HostURL = append(session.HostURL, station.Public)
			}
		}
	}

	attrsLog := make([]any, 0, len(attrs)*2+8)
	attrsLog = append(attrsLog,
		"peer", ctx.Peer, "host", pid,
		"typeID", typeID, "sessionID", session.SessionID,
		"urls", len(session.HostURL))
	for _, a := range attrs {
		attrsLog = append(attrsLog, fmt.Sprintf("attr%#x", a.ID), a.Value)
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

	typeID, err := r.U32()
	if err != nil {
		return nil, fmt.Errorf("reading session type: %w", err)
	}
	sessionID, err := r.U32()
	if err != nil {
		return nil, fmt.Errorf("reading session identifier: %w", err)
	}

	count, err := r.ListLen()
	if err != nil {
		return nil, fmt.Errorf("reading attribute count: %w", err)
	}

	session, ok := g.Sessions.Get(sessionID)
	if !ok {
		ctx.Logger().Warn("update for an unknown session",
			"peer", ctx.Peer, "sessionID", sessionID)
		return nil, rmc.Error(rmc.ErrGameSessionInvalidSessionKey)
	}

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

// registerURLs handles RegisterURLs(qlist<StationURL> urls).
//
// It carries no session key: the addresses belong to whichever session the
// caller is hosting. This publishes what a joining player is eventually handed,
// so it is the last thing the server does before the two peers talk directly.
func (g *GameSessionService) registerURLs(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	urls, err := readStationURLs(qtypes.NewReader(req.Body))
	if err != nil {
		return nil, err
	}

	var pid uint32
	if ctx.Account != nil {
		pid = ctx.Account.PID
	}

	session, ok := g.Sessions.ByHost(pid)
	if !ok {
		ctx.Logger().Warn("addresses published by a player hosting nothing",
			"peer", ctx.Peer, "principal", pid)
		return nil, nil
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

	if _, err := r.U32(); err != nil {
		return nil, fmt.Errorf("reading session type: %w", err)
	}
	sessionID, err := r.U32()
	if err != nil {
		return nil, fmt.Errorf("reading session identifier: %w", err)
	}

	var pid uint32
	if ctx.Account != nil {
		pid = ctx.Account.PID
	}

	session, ok := g.Sessions.Get(sessionID)
	if !ok {
		return nil, nil
	}

	// A session nobody hosts is over. Host migration would change this, and is
	// not implemented.
	if session.HostPID == pid {
		g.Sessions.Remove(sessionID)
		ctx.Logger().Info("session ended", "peer", ctx.Peer, "sessionID", sessionID)
		return nil, nil
	}

	remaining := session.Public[:0]
	for _, p := range session.Public {
		if p != pid {
			remaining = append(remaining, p)
		}
	}
	session.Public = remaining
	session.setOccupancy()

	ctx.Logger().Info("participant left",
		"peer", ctx.Peer, "sessionID", sessionID, "remaining", len(session.Public))
	return nil, nil
}
