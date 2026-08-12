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
const (
	AttrMaxPublicSlots = 3
	AttrIsPrivate      = 7
	AttrCurrentSlots   = 0x62
	AttrCxbChecksum    = 0x64
	AttrMapID          = 0x65
	AttrGamerLevelMin  = 0x69
	AttrGamerLevelMax  = 0x6A
	AttrGameMode       = 0x6C
	AttrSessionType    = 0x6E
	AttrSessionNatType = 0x72
)

// natTypeOpen reports a session as directly reachable.
//
// Nothing probes the actual connectivity yet, and claiming otherwise would stop
// players finding each other. This will need revisiting when peers are brokered
// across real networks rather than a loopback.
const natTypeOpen = 0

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

	// The client searches on level bounds and slot counts even when it did not
	// set them, so absent ones are filled in. Without them its own session
	// never matches its own query.
	if _, ok := session.Attribute(AttrGamerLevelMin); !ok {
		session.SetAttribute(AttrGamerLevelMin, 0)
	}
	if _, ok := session.Attribute(AttrGamerLevelMax); !ok {
		session.SetAttribute(AttrGamerLevelMax, 6)
	}
	session.SetAttribute(AttrSessionNatType, natTypeOpen)

	// The host is not placed in the session here. It joins itself immediately
	// afterwards through AddParticipants, and adding it in both places counts
	// it twice and misreports the free slots.
	session.SetAttribute(AttrCurrentSlots, 0)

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
			"peer", ctx.Peer, "pid", pid)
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
	session.SetAttribute(AttrCurrentSlots, uint32(len(session.Public)+len(session.Private)))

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
	session.SetAttribute(AttrCurrentSlots, uint32(len(session.Public)+len(session.Private)))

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
	session.SetAttribute(AttrCurrentSlots, uint32(len(session.Public)))

	ctx.Logger().Info("participant left",
		"peer", ctx.Peer, "sessionID", sessionID, "remaining", len(session.Public))
	return nil, nil
}
