package services

import (
	"errors"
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
		MethodID:  MethodSendInvitation,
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
		MethodID:  MethodGetInvitationsReceived,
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
		MethodID:  MethodAcceptInvitation,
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
		Protocol: rmc.ProtoGameSession, MethodID: MethodCreateSession, IsRequest: true, CallID: 1,
		Body: createBody,
	})
	if err != nil {
		t.Fatalf("CreateSession: %v", err)
	}
	sessionID, _ := qtypes.NewReader(out[4:]).U32() // skip the type identifier

	// A query matching the session, with a required-free-slots minimum well
	// under the 8 available -- this must match.
	matchingQuery := qtypes.NewWriter().
		U32(1).U32(1). // header, query mode
		ListLen(3).
		U32(AttrGameMode).U32(4).
		U32(AttrSessionType).U32(1).
		U32(AttrRequiredFreeSlots).U32(2).
		Bytes()

	out, err = router.Dispatch(&rmc.Context{Account: &rmc.Account{PID: seeker}}, &rmc.Message{
		Protocol: rmc.ProtoGameSession, MethodID: MethodSearchSessions, IsRequest: true, CallID: 2,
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
		Protocol: rmc.ProtoGameSession, MethodID: MethodSearchSessions, IsRequest: true, CallID: 3,
		Body: matchingQuery,
	})
	if err != nil {
		t.Fatalf("SearchSessions (self): %v", err)
	}
	n, _ = qtypes.NewReader(out).ListLen()
	if n != 0 {
		t.Fatalf("self search: results = %d, want 0", n)
	}

	// A query asking for more free slots than the session has left must not
	// match.
	tooManyQuery := qtypes.NewWriter().
		U32(1).U32(1).
		ListLen(1).
		U32(AttrRequiredFreeSlots).U32(9).
		Bytes()
	out, err = router.Dispatch(&rmc.Context{Account: &rmc.Account{PID: seeker}}, &rmc.Message{
		Protocol: rmc.ProtoGameSession, MethodID: MethodSearchSessions, IsRequest: true, CallID: 4,
		Body: tooManyQuery,
	})
	if err != nil {
		t.Fatalf("SearchSessions (too many): %v", err)
	}
	n, _ = qtypes.NewReader(out).ListLen()
	if n != 0 {
		t.Fatalf("over-capacity search: results = %d, want 0", n)
	}

	// GetSession(GameSessionKey{TypeID, SessionID}) fetches the same session
	// by key, which is the next step a client takes after finding it.
	getBody := qtypes.NewWriter().U32(1).U32(sessionID).Bytes()
	out, err = router.Dispatch(&rmc.Context{Account: &rmc.Account{PID: seeker}}, &rmc.Message{
		Protocol: rmc.ProtoGameSession, MethodID: MethodGetSession, IsRequest: true, CallID: 5,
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
		Protocol: rmc.ProtoGameSession, MethodID: MethodCreateSession, IsRequest: true, CallID: 1,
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
		Protocol: rmc.ProtoGameSession, MethodID: MethodAddParticipants, IsRequest: true, CallID: 2,
		Body: addBody,
	}); err != nil {
		t.Fatalf("AddParticipants: %v", err)
	}

	key := qtypes.NewWriter().U32(typeID).U32(sessionID).Bytes()
	out, err = router.Dispatch(&rmc.Context{Account: &rmc.Account{PID: joiner}}, &rmc.Message{
		Protocol: rmc.ProtoGameSession, MethodID: MethodMigrateSession, IsRequest: true, CallID: 3,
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
		Protocol: rmc.ProtoGameSession, MethodID: MethodAbandonSession, IsRequest: true, CallID: 4,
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
		Protocol: rmc.ProtoGameSession, MethodID: MethodMigrateSession, IsRequest: true, CallID: 1,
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
		Protocol: rmc.ProtoGameSession, MethodID: MethodLeaveSession, IsRequest: true, CallID: 2,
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
		Protocol: rmc.ProtoGameSession, MethodID: MethodRegisterURLs, IsRequest: true, CallID: 3,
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
		Protocol: rmc.ProtoGameSession, MethodID: MethodMigrateSession, IsRequest: true, CallID: 1,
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
