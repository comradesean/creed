package gateway

import (
	"context"
	"testing"
	"time"
)

// collectPresence wires a recorder that keeps the last flush, which is what
// the player database would have been handed.
func collectPresence(h *Handshake) *[]Presence {
	var last []Presence
	h.OnPresence = func(_ context.Context, seen []Presence) { last = seen }
	return &last
}

// A flush reports one entry per identified connection: this is the signal the
// Uplay server reads to tell a token from a console that is switched on from a
// token that leaked into a log.
func TestFlushPresenceReportsConnectedPlayers(t *testing.T) {
	h, _ := newTestHandshake()
	last := collectPresence(h)

	now := time.Now()
	connectAs(h, peerAt(40101), 65536, "player-one", now)
	connectAs(h, peerAt(40102), 65537, "player-two", now.Add(-5*time.Second))

	h.flushPresence(context.Background())

	if len(*last) != 2 {
		t.Fatalf("flush reported %d players, want 2", len(*last))
	}
	for _, p := range *last {
		if p.Principal != 65536 && p.Principal != 65537 {
			t.Errorf("flush reported principal %d, which is not connected", p.Principal)
		}
		if p.LastSeen.IsZero() {
			t.Errorf("principal %d reported with no last-seen time", p.Principal)
		}
	}
}

// A connection that has not said who it is yet has no identity to record, and
// presence keyed on nobody would be presence for principal zero.
func TestFlushPresenceIgnoresAnUnidentifiedConnection(t *testing.T) {
	h, _ := newTestHandshake()
	last := collectPresence(h)

	conn := h.Registry.Get(peerAt(40103))
	conn.lastIn.Store(time.Now().UnixNano())

	h.flushPresence(context.Background())

	if len(*last) != 0 {
		t.Fatalf("flush reported %v for a connection that has not connected", *last)
	}
}

// A client that restarted holds a live connection under the same principal
// while its orphaned entry goes silent. The latest of them is the answer: the
// older one would report a player who is sitting in the game as long gone.
func TestFlushPresenceTakesTheLatestOfAPrincipalsConnections(t *testing.T) {
	h, _ := newTestHandshake()
	last := collectPresence(h)

	now := time.Now()
	connectAs(h, peerAt(40104), 65536, "restarted", now.Add(-45*time.Second))
	connectAs(h, peerAt(40105), 65536, "restarted", now)

	h.flushPresence(context.Background())

	if len(*last) != 1 {
		t.Fatalf("flush reported %d entries for one principal, want 1", len(*last))
	}
	if idle := now.Sub((*last)[0].LastSeen); idle > time.Second {
		t.Errorf("reported last seen %v ago, want the live connection's stamp, not the orphan's", idle.Round(time.Second))
	}
}

// A nil recorder is the default and every existing caller's case: nothing is
// collected and the loop does not run.
func TestRunPresenceDoesNothingWithoutARecorder(t *testing.T) {
	h, _ := newTestHandshake()
	connectAs(h, peerAt(40106), 65536, "player", time.Now())

	done := make(chan struct{})
	go func() { h.RunPresence(context.Background()); close(done) }()
	select {
	case <-done:
	case <-time.After(time.Second):
		t.Fatal("RunPresence kept running with no recorder wired")
	}

	// And the flush itself is guarded too, so "presence is off" is a property
	// of the flush rather than of who remembers to check.
	h.flushPresence(context.Background())
}

// Both departure paths converge on principalGone, so presence is cleared
// whether the client said goodbye or simply stopped existing -- here, the
// silence reap.
func TestPresenceIsClearedWhenAConnectionIsReaped(t *testing.T) {
	h, _ := newTestHandshake()

	var cleared []uint32
	h.OnPresenceGone = func(_ context.Context, pid uint32) { cleared = append(cleared, pid) }

	now := time.Now()
	connectAs(h, peerAt(40107), 65536, "ghost", now.Add(-2*time.Minute))

	h.reapSilent(context.Background(), now)

	if len(cleared) != 1 || cleared[0] != 65536 {
		t.Fatalf("OnPresenceGone reported %v, want [65536]", cleared)
	}
}

// The same reconnect check that protects a restarted client's sessions
// protects its presence: an orphaned entry going away must not report a player
// who is still connected as gone.
func TestPresenceSurvivesTheReapOfAnOrphanedConnection(t *testing.T) {
	h, _ := newTestHandshake()

	var cleared []uint32
	h.OnPresenceGone = func(_ context.Context, pid uint32) { cleared = append(cleared, pid) }

	now := time.Now()
	connectAs(h, peerAt(40108), 65536, "restarted", now.Add(-2*time.Minute))
	connectAs(h, peerAt(40109), 65536, "restarted", now)

	h.reapSilent(context.Background(), now)

	if len(cleared) != 0 {
		t.Fatalf("OnPresenceGone reported %v while the principal still holds a live connection", cleared)
	}
}
