package services

import (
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
