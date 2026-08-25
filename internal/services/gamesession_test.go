package services

import (
	"errors"
	"strings"
	"testing"

	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

// TestInvitationRoundTrip sends an invitation from one principal to another,
// checks the recipient can see it through GetInvitationsReceived, and that
// accepting it clears it.
func TestInvitationRoundTrip(t *testing.T) {
	svc := NewGameSessionService(NewSessions(), nil)
	router := rmc.NewRouter()
	router.Register(svc.Service())

	const (
		sender    = 100
		recipient = 200
		typeID    = 1
		sessionID = 42
	)

	// SendInvitation(GameSessionInvitation{Key, Recipients, Message})
	sendBody := qtypes.NewWriter().
		U32(typeID).U32(sessionID).
		ListLen(1).U32(recipient).
		String("join pls").
		Bytes()

	if _, err := router.Dispatch(&rmc.Context{Account: &rmc.Account{PID: sender}}, &rmc.Message{
		Protocol:  rmc.ProtoGameSession,
		MethodID:  MethodGameSessionSendInvitation,
		IsRequest: true,
		CallID:    1,
		Body:      sendBody,
	}); err != nil {
		t.Fatalf("SendInvitation: %v", err)
	}

	// GetInvitationsReceived(sessionType=0, ResultRange{0, 0}) as the recipient.
	getBody := qtypes.NewWriter().U32(0).U32(0).U32(0).Bytes()

	out, err := router.Dispatch(&rmc.Context{Account: &rmc.Account{PID: recipient}}, &rmc.Message{
		Protocol:  rmc.ProtoGameSession,
		MethodID:  MethodGameSessionGetInvitationsReceived,
		IsRequest: true,
		CallID:    2,
		Body:      getBody,
	})
	if err != nil {
		t.Fatalf("GetInvitationsReceived: %v", err)
	}

	r := qtypes.NewReader(out)
	n, err := r.ListLen()
	if err != nil {
		t.Fatalf("reading invitation count: %v", err)
	}
	if n != 1 {
		t.Fatalf("invitations = %d, want 1", n)
	}

	gotType, _ := r.U32()
	gotSession, _ := r.U32()
	gotSender, _ := r.U32()
	gotMessage, err := r.String()
	if err != nil {
		t.Fatalf("reading message: %v", err)
	}
	if _, err := r.U64(); err != nil {
		t.Fatalf("reading creation time: %v", err)
	}
	if gotType != typeID || gotSession != sessionID || gotSender != sender || gotMessage != "join pls" {
		t.Fatalf("got {type=%d session=%d sender=%d msg=%q}, want {type=%d session=%d sender=%d msg=%q}",
			gotType, gotSession, gotSender, gotMessage, typeID, sessionID, sender, "join pls")
	}
	if r.Remaining() != 0 {
		t.Errorf("%d unread bytes at the end of the response", r.Remaining())
	}

	// AcceptInvitation(GameSessionInvitationReceived{SessionKey, SenderPid, Message, CreationTime})
	acceptBody := qtypes.NewWriter().
		U32(gotType).U32(gotSession).U32(gotSender).String(gotMessage).U64(0).
		Bytes()

	if _, err := router.Dispatch(&rmc.Context{Account: &rmc.Account{PID: recipient}}, &rmc.Message{
		Protocol:  rmc.ProtoGameSession,
		MethodID:  MethodGameSessionAcceptInvitation,
		IsRequest: true,
		CallID:    3,
		Body:      acceptBody,
	}); err != nil {
		t.Fatalf("AcceptInvitation: %v", err)
	}

	if pending := svc.Invitations.For(recipient); len(pending) != 0 {
		t.Errorf("%d invitations still pending after accept, want 0", len(pending))
	}
}

// TestSearchAndGetSession hosts a session with one principal and finds and
// fetches it with another, the way SearchSessions -> GetSession is meant to
// be used to join somebody else's game.
func TestSearchAndGetSession(t *testing.T) {
	svc := NewGameSessionService(NewSessions(), nil)
	router := rmc.NewRouter()
	router.Register(svc.Service())

	const (
		host   = 65536
		seeker = 65537
	)

	// CreateSession(GameSession{TypeID, Attributes}): a public session with 8
	// max public slots, game mode 4, session type 1 -- matching the shape
	// captured from a real client (see docs/services.md's attribute table).
	createBody := qtypes.NewWriter().
		U32(1). // type identifier
		ListLen(3).
		U32(AttrMaxPublicSlots).U32(8).
		U32(AttrGameMode).U32(4).
		U32(AttrSessionType).U32(1).
		Bytes()

	out, err := router.Dispatch(&rmc.Context{Account: &rmc.Account{PID: host}}, &rmc.Message{
		Protocol: rmc.ProtoGameSession, MethodID: MethodGameSessionCreate, IsRequest: true, CallID: 1,
		Body: createBody,
	})
	if err != nil {
		t.Fatalf("CreateSession: %v", err)
	}
	sessionID, _ := qtypes.NewReader(out[4:]).U32() // skip the type identifier

	// A query matching the session. AttrMaxCurrentSlots is what a solo player
	// sends into an 8-slot mode: capacity less its own party size, i.e. the
	// most players the target may already hold. The empty session is well
	// under it, so this must match.
	matchingQuery := qtypes.NewWriter().
		U32(1).U32(1). // header, query mode
		ListLen(3).
		U32(AttrGameMode).U32(4).
		U32(AttrSessionType).U32(1).
		U32(AttrMaxCurrentSlots).U32(7).
		Bytes()

	out, err = router.Dispatch(&rmc.Context{Account: &rmc.Account{PID: seeker}}, &rmc.Message{
		Protocol: rmc.ProtoGameSession, MethodID: MethodGameSessionSearch, IsRequest: true, CallID: 2,
		Body: matchingQuery,
	})
	if err != nil {
		t.Fatalf("SearchSessions: %v", err)
	}
	r := qtypes.NewReader(out)
	n, _ := r.ListLen()
	if n != 1 {
		t.Fatalf("matching search: results = %d, want 1", n)
	}

	// The same query from the host itself must not return its own session.
	out, err = router.Dispatch(&rmc.Context{Account: &rmc.Account{PID: host}}, &rmc.Message{
		Protocol: rmc.ProtoGameSession, MethodID: MethodGameSessionSearch, IsRequest: true, CallID: 3,
		Body: matchingQuery,
	})
	if err != nil {
		t.Fatalf("SearchSessions (self): %v", err)
	}
	n, _ = qtypes.NewReader(out).ListLen()
	if n != 0 {
		t.Fatalf("self search: results = %d, want 0", n)
	}

	// Seat three players, then search again. A session that is already busier
	// than the query's ceiling must drop out, and one that is exactly at it
	// must stay -- the comparison is "no fuller than", not "emptier than".
	addBody := qtypes.NewWriter().
		U32(1).U32(sessionID).
		ListLen(3).U32(host).U32(70000).U32(70001).
		ListLen(0).
		Bytes()
	if _, err := router.Dispatch(&rmc.Context{Account: &rmc.Account{PID: host}}, &rmc.Message{
		Protocol: rmc.ProtoGameSession, MethodID: MethodGameSessionAddParticipants, IsRequest: true, CallID: 4,
		Body: addBody,
	}); err != nil {
		t.Fatalf("AddParticipants: %v", err)
	}

	for _, tc := range []struct {
		name    string
		ceiling uint32
		want    int
	}{
		// The bug this replaces read 0x6D as a free-slot minimum, which made
		// this case -- a solo player meeting a session that already holds
		// three of eight -- the one that wrongly returned nothing, so no
		// session could ever grow past two.
		{"room to spare", 7, 1},
		{"exactly at the ceiling", 3, 1},
		{"already too full", 2, 0},
	} {
		query := qtypes.NewWriter().
			U32(1).U32(1).
			ListLen(1).
			U32(AttrMaxCurrentSlots).U32(tc.ceiling).
			Bytes()
		out, err := router.Dispatch(&rmc.Context{Account: &rmc.Account{PID: seeker}}, &rmc.Message{
			Protocol: rmc.ProtoGameSession, MethodID: MethodGameSessionSearch, IsRequest: true, CallID: 5,
			Body: query,
		})
		if err != nil {
			t.Fatalf("SearchSessions (%s): %v", tc.name, err)
		}
		got, _ := qtypes.NewReader(out).ListLen()
		if got != tc.want {
			t.Errorf("%s (ceiling %d): results = %d, want %d", tc.name, tc.ceiling, got, tc.want)
		}
	}

	// GetSession(GameSessionKey{TypeID, SessionID}) fetches the same session
	// by key, which is the next step a client takes after finding it.
	getBody := qtypes.NewWriter().U32(1).U32(sessionID).Bytes()
	out, err = router.Dispatch(&rmc.Context{Account: &rmc.Account{PID: seeker}}, &rmc.Message{
		Protocol: rmc.ProtoGameSession, MethodID: MethodGameSessionGet, IsRequest: true, CallID: 5,
		Body: getBody,
	})
	if err != nil {
		t.Fatalf("GetSession: %v", err)
	}
	r = qtypes.NewReader(out)
	gotType, _ := r.U32()
	gotSession, _ := r.U32()
	gotHost, _ := r.U32()
	if gotType != 1 || gotSession != sessionID || gotHost != host {
		t.Fatalf("GetSession = {type=%d session=%d host=%d}, want {type=1 session=%d host=%d}",
			gotType, gotSession, gotHost, sessionID, host)
	}
}

// TestMigrateSessionSurvivesTheHostLeaving reproduces the ordering captured on
// 2026-08-23 at 09:03:07: a joined player calls MigrateSession on the session it
// is in, and the host abandons that same session half a second later. The
// session has to be left standing, with the caller hosting it.
func TestMigrateSessionSurvivesTheHostLeaving(t *testing.T) {
	svc := NewGameSessionService(NewSessions(), nil)
	router := rmc.NewRouter()
	router.Register(svc.Service())

	const (
		host   = 65537
		joiner = 65536
		typeID = 1
	)

	createBody := qtypes.NewWriter().
		U32(typeID).
		ListLen(1).
		U32(AttrMaxPublicSlots).U32(8).
		Bytes()

	out, err := router.Dispatch(&rmc.Context{Account: &rmc.Account{PID: host}}, &rmc.Message{
		Protocol: rmc.ProtoGameSession, MethodID: MethodGameSessionCreate, IsRequest: true, CallID: 1,
		Body: createBody,
	})
	if err != nil {
		t.Fatalf("CreateSession: %v", err)
	}
	sessionID, _ := qtypes.NewReader(out[4:]).U32()

	addBody := qtypes.NewWriter().
		U32(typeID).U32(sessionID).
		ListLen(2).U32(host).U32(joiner).
		ListLen(0).
		Bytes()
	if _, err := router.Dispatch(&rmc.Context{Account: &rmc.Account{PID: host}}, &rmc.Message{
		Protocol: rmc.ProtoGameSession, MethodID: MethodGameSessionAddParticipants, IsRequest: true, CallID: 2,
		Body: addBody,
	}); err != nil {
		t.Fatalf("AddParticipants: %v", err)
	}

	key := qtypes.NewWriter().U32(typeID).U32(sessionID).Bytes()
	out, err = router.Dispatch(&rmc.Context{Account: &rmc.Account{PID: joiner}}, &rmc.Message{
		Protocol: rmc.ProtoGameSession, MethodID: MethodGameSessionMigrate, IsRequest: true, CallID: 3,
		Body: key,
	})
	if err != nil {
		t.Fatalf("MigrateSession: %v", err)
	}

	r := qtypes.NewReader(out)
	gotType, _ := r.U32()
	gotSession, _ := r.U32()
	if gotType != typeID || gotSession != sessionID {
		t.Fatalf("MigrateSession = {type=%d session=%d}, want {type=%d session=%d}",
			gotType, gotSession, typeID, sessionID)
	}
	if r.Remaining() != 0 {
		t.Errorf("%d unread bytes at the end of the response", r.Remaining())
	}

	session, ok := svc.Sessions.Get(sessionID)
	if !ok {
		t.Fatalf("session %d is gone after the migration", sessionID)
	}
	if session.HostPID != joiner {
		t.Fatalf("host after migration = %d, want %d", session.HostPID, joiner)
	}

	// The outgoing host abandons the session it no longer hosts. That must read
	// as one participant leaving, not as the session ending.
	if _, err := router.Dispatch(&rmc.Context{Account: &rmc.Account{PID: host}}, &rmc.Message{
		Protocol: rmc.ProtoGameSession, MethodID: MethodGameSessionAbandon, IsRequest: true, CallID: 4,
		Body: key,
	}); err != nil {
		t.Fatalf("AbandonSession: %v", err)
	}
	if _, ok := svc.Sessions.Get(sessionID); !ok {
		t.Fatalf("session %d was destroyed when the old host left", sessionID)
	}
}

// TestMigrateSessionWithoutAParticipantAwaitsRegisterURLs covers the ordering
// the capture did not show: the caller is not in the session, so the server
// cannot name the new host and has to wait for one to publish addresses.
func TestMigrateSessionWithoutAParticipantAwaitsRegisterURLs(t *testing.T) {
	sessions := NewSessions()
	svc := NewGameSessionService(sessions, nil)
	router := rmc.NewRouter()
	router.Register(svc.Service())

	const (
		host      = 65537
		joiner    = 65536
		outsider  = 70000
		typeID    = 1
		sessionID = 1
	)

	session := sessions.Create(&Session{TypeID: typeID, HostPID: host, Public: []uint32{joiner}})

	key := qtypes.NewWriter().U32(typeID).U32(session.SessionID).Bytes()
	if _, err := router.Dispatch(&rmc.Context{Account: &rmc.Account{PID: outsider}}, &rmc.Message{
		Protocol: rmc.ProtoGameSession, MethodID: MethodGameSessionMigrate, IsRequest: true, CallID: 1,
		Body: key,
	}); err != nil {
		t.Fatalf("MigrateSession: %v", err)
	}
	if session.HostPID != host {
		t.Fatalf("host = %d after a migration by a non-participant, want %d unchanged", session.HostPID, host)
	}
	if !session.Migrating {
		t.Fatal("the session is not marked as awaiting a host")
	}

	// The host leaves before a new one is settled on. The session must stand.
	if _, err := router.Dispatch(&rmc.Context{Account: &rmc.Account{PID: host}}, &rmc.Message{
		Protocol: rmc.ProtoGameSession, MethodID: MethodGameSessionLeave, IsRequest: true, CallID: 2,
		Body: key,
	}); err != nil {
		t.Fatalf("LeaveSession: %v", err)
	}
	if _, ok := sessions.Get(session.SessionID); !ok {
		t.Fatal("the session was destroyed while it was awaiting a new host")
	}

	// The remaining participant publishes its addresses and takes the session.
	urls := qtypes.NewWriter().
		ListLen(1).
		String("prudp:/address=192.168.1.121;port=3659;PID=65536;RVCID=1").
		Bytes()
	if _, err := router.Dispatch(&rmc.Context{Account: &rmc.Account{PID: joiner}}, &rmc.Message{
		Protocol: rmc.ProtoGameSession, MethodID: MethodGameSessionRegisterURLs, IsRequest: true, CallID: 3,
		Body: urls,
	}); err != nil {
		t.Fatalf("RegisterURLs: %v", err)
	}
	if session.HostPID != joiner {
		t.Fatalf("host after RegisterURLs = %d, want %d", session.HostPID, joiner)
	}
	if session.Migrating {
		t.Error("the session is still marked as awaiting a host")
	}
	if len(session.HostURL) != 1 {
		t.Fatalf("host URLs = %d, want 1", len(session.HostURL))
	}
}

// TestMigrateSessionOfAnUnknownSessionIsRefused: an unknown key must come back
// as a GameSession error rather than a silent success, matching what every
// other keyed call on this protocol does.
func TestMigrateSessionOfAnUnknownSessionIsRefused(t *testing.T) {
	svc := NewGameSessionService(NewSessions(), nil)
	router := rmc.NewRouter()
	router.Register(svc.Service())

	key := qtypes.NewWriter().U32(1).U32(99).Bytes()
	_, err := router.Dispatch(&rmc.Context{Account: &rmc.Account{PID: 65536}}, &rmc.Message{
		Protocol: rmc.ProtoGameSession, MethodID: MethodGameSessionMigrate, IsRequest: true, CallID: 1,
		Body: key,
	})
	if err == nil {
		t.Fatal("MigrateSession accepted an unknown session key")
	}
	var rmcErr rmc.Error
	if !errors.As(err, &rmcErr) || rmcErr.Code() != rmc.ErrGameSessionInvalidSessionKey {
		t.Fatalf("MigrateSession error = %v, want %#08x", err, uint32(rmc.ErrGameSessionInvalidSessionKey))
	}
}

// TestUpdateSessionRefusesAnImplausibleAttributeCount checks that
// UpdateSession applies the same cap to its property list as readSession
// does, so an inflated count is refused before any pair is applied rather
// than being walked until the body runs out.
func TestUpdateSessionRefusesAnImplausibleAttributeCount(t *testing.T) {
	svc := NewGameSessionService(NewSessions(), nil)
	router := rmc.NewRouter()
	router.Register(svc.Service())

	createBody := qtypes.NewWriter().
		U32(1). // type identifier
		ListLen(1).
		U32(AttrGameMode).U32(4).
		Bytes()
	out, err := router.Dispatch(&rmc.Context{Account: &rmc.Account{PID: 100}}, &rmc.Message{
		Protocol: rmc.ProtoGameSession, MethodID: MethodGameSessionCreate, IsRequest: true, CallID: 1,
		Body: createBody,
	})
	if err != nil {
		t.Fatalf("CreateSession: %v", err)
	}
	sessionID, _ := qtypes.NewReader(out[4:]).U32() // skip the type identifier

	// A count over the cap, followed by one well-formed pair that must not be
	// applied.
	updateBody := qtypes.NewWriter().
		U32(1).U32(sessionID).
		ListLen(257).
		U32(AttrGameMode).U32(9).
		Bytes()
	_, err = router.Dispatch(&rmc.Context{Account: &rmc.Account{PID: 100}}, &rmc.Message{
		Protocol: rmc.ProtoGameSession, MethodID: MethodGameSessionUpdate, IsRequest: true, CallID: 2,
		Body: updateBody,
	})
	if err == nil {
		t.Fatal("UpdateSession accepted an attribute count of 257")
	}
	if !strings.Contains(err.Error(), "implausible attribute count 257") {
		t.Fatalf("UpdateSession error = %v, want an implausible attribute count", err)
	}

	session, ok := svc.Sessions.Get(sessionID)
	if !ok {
		t.Fatal("session vanished")
	}
	if got, _ := session.Attribute(AttrGameMode); got != 4 {
		t.Errorf("game mode = %d after a refused update, want 4 (unchanged)", got)
	}
}

// TestMatchesQueryCountsTheSessionsOwnPool checks the two things the slot
// arithmetic in matchesQuery decides on its own, neither of which the query
// states: that a session with no room left is never offered, and that which
// pool "no room left" is counted in follows the session's declared type.
//
// The private half is not reachable from a real client today -- no captured
// query has ever asked for session type 2 -- so it is here to pin the
// behaviour, not because a live flow depends on it.
func TestMatchesQueryCountsTheSessionsOwnPool(t *testing.T) {
	const seeker = 65537

	public := func(max, cur uint32) *Session {
		s := &Session{TypeID: 1, HostPID: 65536}
		s.SetAttribute(AttrSessionType, SessionTypePublic)
		s.SetAttribute(AttrMaxPublicSlots, max)
		s.SetAttribute(AttrCurrentPublicSlots, cur)
		s.SetAttribute(AttrMaxPrivateSlots, 0)
		s.SetAttribute(AttrCurrentPrivateSlots, 0)
		return s
	}
	private := func(max, cur uint32) *Session {
		s := &Session{TypeID: 1, HostPID: 65536}
		s.SetAttribute(AttrSessionType, SessionTypePrivate)
		s.SetAttribute(AttrMaxPublicSlots, 0)
		s.SetAttribute(AttrCurrentPublicSlots, 0)
		s.SetAttribute(AttrMaxPrivateSlots, max)
		s.SetAttribute(AttrCurrentPrivateSlots, cur)
		return s
	}
	query := func(sessionType, ceiling uint32) []SessionAttribute {
		return []SessionAttribute{
			{ID: AttrSessionType, Value: sessionType},
			{ID: AttrMaxCurrentSlots, Value: ceiling},
		}
	}

	for _, tc := range []struct {
		name    string
		session *Session
		params  []SessionAttribute
		want    bool
	}{
		{"public with room", public(8, 3), query(SessionTypePublic, 7), true},
		{"public full", public(8, 8), query(SessionTypePublic, 8), false},
		{"private counts its private pool", private(8, 3), query(SessionTypePrivate, 7), true},
		{"private full", private(8, 8), query(SessionTypePrivate, 8), false},
		// The private session is kept out of an ordinary search by its type,
		// not by having no public capacity.
		{"private hidden from a public search", private(8, 1), query(SessionTypePublic, 7), false},
	} {
		if got := tc.session.matchesQuery(seeker, tc.params, false); got != tc.want {
			t.Errorf("%s: matchesQuery = %v, want %v", tc.name, got, tc.want)
		}
	}
}

// Cross-mode matchmaking drops one rule and only that one. A player who drew a
// different mode is the whole point; a full session, a private one, or the
// caller's own must still be rejected, or the setting stops being a relaxation
// and becomes a hole.
func TestCrossModeDropsTheModeCheckAndNothingElse(t *testing.T) {
	const seeker = 65536

	session := &Session{
		HostPID: 65537,
		Attributes: []SessionAttribute{
			{ID: AttrMaxPublicSlots, Value: 8},
			{ID: AttrCurrentPublicSlots, Value: 1},
			{ID: AttrGameMode, Value: 12},
			{ID: AttrSessionType, Value: SessionTypePublic},
		},
	}
	query := []SessionAttribute{
		{ID: AttrGameMode, Value: 4}, // a mode this session is not running
		{ID: AttrSessionType, Value: SessionTypePublic},
		{ID: AttrMaxCurrentSlots, Value: 7},
	}

	if session.matchesQuery(seeker, query, false) {
		t.Error("a different mode matched with cross-mode off, which is the default behaviour")
	}
	if !session.matchesQuery(seeker, query, true) {
		t.Error("a different mode did not match with cross-mode on, which is the whole point")
	}

	// The session type is a different rule and stays.
	ranked := append([]SessionAttribute{}, query...)
	ranked[1] = SessionAttribute{ID: AttrSessionType, Value: SessionTypeRanked}
	if session.matchesQuery(seeker, ranked, true) {
		t.Error("a public session answered a ranked search; cross-mode must not touch the session type")
	}

	// A full session is still no use to anybody.
	full := &Session{HostPID: 65537, Attributes: []SessionAttribute{
		{ID: AttrMaxPublicSlots, Value: 8},
		{ID: AttrCurrentPublicSlots, Value: 8},
		{ID: AttrGameMode, Value: 12},
		{ID: AttrSessionType, Value: SessionTypePublic},
	}}
	if full.matchesQuery(seeker, query, true) {
		t.Error("a full session matched with cross-mode on")
	}

	// And the caller's own session never matches, whatever else is relaxed.
	own := *session
	own.HostPID = seeker
	if own.matchesQuery(seeker, query, true) {
		t.Error("the caller's own session matched with cross-mode on")
	}
}

// TestDropPrincipalEndsAHostedSession is the observed leak: a host's client
// restarts without AbandonSession, and the session must not stay in the
// registry as live and joinable -- a joiner would spend one of its five
// MaxSessionToTry attempts probing a host that no longer exists.
func TestDropPrincipalEndsAHostedSession(t *testing.T) {
	const host = 65536

	sessions := NewSessions()
	created := sessions.Create(&Session{TypeID: 1, HostPID: host,
		Public: []uint32{host}})

	gone := sessions.DropPrincipal(host)

	if len(gone.Ended) != 1 || gone.Ended[0] != created.SessionID {
		t.Fatalf("Ended = %v, want [%d]", gone.Ended, created.SessionID)
	}
	if len(gone.Left) != 0 {
		t.Fatalf("Left = %v, want none", gone.Left)
	}
	if _, ok := sessions.Get(created.SessionID); ok {
		t.Fatal("the hosted session is still registered after its host vanished")
	}
}

// TestDropPrincipalCorrectsOccupancy covers the participant leak: a joiner who
// vanishes leaves the occupancy inflated, and matchesQuery refuses a session
// with no room -- so a ghost can make a live session unjoinable outright.
func TestDropPrincipalCorrectsOccupancy(t *testing.T) {
	const (
		host   = 65536
		ghost  = 65537
		seeker = 65538
	)

	sessions := NewSessions()
	session := sessions.Create(&Session{TypeID: 1, HostPID: host,
		Public: []uint32{host, ghost},
		Attributes: []SessionAttribute{
			{ID: AttrMaxPublicSlots, Value: 2},
			{ID: AttrSessionType, Value: SessionTypePublic},
		}})
	session.setOccupancy()

	if session.matchesQuery(seeker, nil, false) {
		t.Fatal("the session matched while full; the premise of this test is wrong")
	}

	gone := sessions.DropPrincipal(ghost)

	if len(gone.Left) != 1 || gone.Left[0] != session.SessionID {
		t.Fatalf("Left = %v, want [%d]", gone.Left, session.SessionID)
	}
	if len(gone.Ended) != 0 {
		t.Fatalf("Ended = %v, want none -- the ghost was not the host", gone.Ended)
	}
	if cur, _ := session.Attribute(AttrCurrentPublicSlots); cur != 1 {
		t.Fatalf("occupancy = %d after the ghost left, want 1", cur)
	}
	if !session.matchesQuery(seeker, nil, false) {
		t.Fatal("the session still cannot be joined after the ghost was removed")
	}
}

// TestDropPrincipalHonoursMigration: MigrateSession's flag exists so a session
// survives its host leaving while a new host is settled on, and the reaper
// must honour it the way leaveSession does -- the vanished host is removed
// from the slot pools but the session is kept for whoever publishes addresses
// for it next.
func TestDropPrincipalHonoursMigration(t *testing.T) {
	const (
		host     = 65536
		survivor = 65537
	)

	sessions := NewSessions()
	session := sessions.Create(&Session{TypeID: 1, HostPID: host,
		Public:    []uint32{host, survivor},
		Migrating: true})
	session.setOccupancy()

	gone := sessions.DropPrincipal(host)

	if len(gone.Ended) != 0 {
		t.Fatalf("Ended = %v; a migrating session with a survivor must not be destroyed", gone.Ended)
	}
	if _, ok := sessions.Get(session.SessionID); !ok {
		t.Fatal("the migrating session is gone; the survivor it was migrated for is stranded")
	}
	if _, ok := sessions.ByMigratingParticipant(survivor); !ok {
		t.Fatal("the survivor can no longer adopt the session through RegisterURLs")
	}
	if cur, _ := session.Attribute(AttrCurrentPublicSlots); cur != 1 {
		t.Fatalf("occupancy = %d after the host was removed from the pools, want 1", cur)
	}

	// Once the survivor vanishes too, nobody is left who could ever adopt it
	// (registerURLs adopts via ByMigratingParticipant, which requires
	// membership), so keeping it would recreate exactly the phantom this
	// cleanup exists to remove... except the recorded host is still the first
	// vanished player, so the session ends only when *their* claim lapses.
	if gone := sessions.DropPrincipal(survivor); len(gone.Left) != 1 {
		t.Fatalf("Left = %v for the vanishing survivor, want [%d]", gone.Left, session.SessionID)
	}
	if gone := sessions.DropPrincipal(host); len(gone.Ended) != 1 {
		t.Fatalf("Ended = %v when the migrating session's last claim lapsed, want [%d]",
			gone.Ended, session.SessionID)
	}
	if _, ok := sessions.Get(session.SessionID); ok {
		t.Fatal("an unadoptable migrating session was kept; that is the phantom the reaper exists to remove")
	}
}
