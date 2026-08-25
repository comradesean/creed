package services

import "testing"

// The fixture's whole value is that the client accepts what it invents. A
// session the client's own filter would reject never becomes a join attempt,
// and the experiment measures nothing.
func TestInventedSessionsMatchTheQueryThatAskedForThem(t *testing.T) {
	query := []SessionAttribute{
		{ID: AttrGameMode, Value: 12},
		{ID: AttrSessionType, Value: SessionTypePublic},
		{ID: AttrMaxCurrentSlots, Value: 7},
	}

	sessions := fakeSessions(query, 3)
	if len(sessions) != 3 {
		t.Fatalf("invented %d sessions, want 3", len(sessions))
	}

	for _, s := range sessions {
		// The caller's own principal is never one of these, so any real
		// principal passes the "not my own session" rule.
		if !s.matchesQuery(65536, query, false) {
			t.Errorf("session %d does not satisfy the query it was built for: %+v",
				s.SessionID, s.Attributes)
		}
		if mode, _ := s.Attribute(AttrGameMode); mode != 12 {
			t.Errorf("session %d carries mode %d, want the queried 12", s.SessionID, mode)
		}
		if len(s.HostURL) == 0 {
			t.Errorf("session %d publishes no address, so no join could even be attempted", s.SessionID)
		}
	}
}

// Identifiers must not collide with anything real: a log line naming an
// invented host should be recognisable, and an invented session must never be
// confused with one a player created.
func TestInventedSessionsUseIdentifiersNothingRealWillTake(t *testing.T) {
	for _, s := range fakeSessions([]SessionAttribute{{ID: AttrGameMode, Value: 4}}, 5) {
		if s.HostPID < fakeHostPIDBase {
			t.Errorf("host principal %d is inside the range real players are allocated", s.HostPID)
		}
		if s.SessionID < fakeSessionIDBase {
			t.Errorf("session identifier %d is inside the range real sessions take", s.SessionID)
		}
	}
}

// A query with no mode gets nothing. The console has never sent one, and
// picking a mode for it would mean inventing the question as well as the
// answer.
func TestAModelessQueryInventsNothing(t *testing.T) {
	if got := fakeSessions([]SessionAttribute{{ID: AttrSessionType, Value: SessionTypePublic}}, 4); got != nil {
		t.Errorf("invented %d sessions for a query naming no mode, want none", len(got))
	}
}

// Off unless asked for. The fixture makes the server lie, so the default has to
// be silence.
func TestTheFixtureIsOffByDefault(t *testing.T) {
	g := NewGameSessionService(NewSessions(), NewStations())
	if g.FakeSessions != 0 {
		t.Errorf("a fresh service invents %d sessions per search, want 0", g.FakeSessions)
	}
}
