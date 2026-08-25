package services

import (
	"testing"
	"time"
)

// The rule this whole file exists to keep: a mode somebody chose is never
// substituted. A PLAYER MATCH queue sends one pre-session search and then hosts,
// so the first search of any burst must be answered exactly.
func TestAPlayerMatchQueueIsNeverWidened(t *testing.T) {
	s := newSearchStreaks()
	now := time.Now()

	// The one search it makes.
	if s.observe(65536, 4, false, now) {
		t.Fatal("the first search of a burst was widened; a chosen mode would have been substituted")
	}
	// Then it hosts, and its merge searches follow.
	for i := range 4 {
		if s.observe(65536, 4, true, now.Add(time.Duration(20+i*13)*time.Second)) {
			t.Errorf("merge search %d was widened for a queue that never ran a second rung", i+1)
		}
	}
}

// A PLAY NOW queue runs its whole ladder, so it widens from the second rung --
// and stays widened afterwards, so the merge searches its own session makes can
// find a host who drew a different mode.
func TestAPlayNowLadderWidensFromTheSecondRung(t *testing.T) {
	s := newSearchStreaks()
	now := time.Now()

	got := make([]bool, 0, 4)
	for i := range 4 {
		got = append(got, s.observe(65536, 6, false, now.Add(time.Duration(i)*170*time.Millisecond)))
	}
	want := []bool{false, true, true, true}
	for i := range want {
		if got[i] != want[i] {
			t.Errorf("rung %d widened=%v, want %v", i+1, got[i], want[i])
		}
	}

	// It creates a session; the merge searches that follow stay widened.
	if !s.observe(65536, 6, true, now.Add(21*time.Second)) {
		t.Error("the merge search after a widened burst was not widened, so two hosts who drew differently could never merge")
	}
}

// Backing out of PLAY NOW and into PLAYER MATCH must not carry the verdict
// over. The tell is a pre-session search arriving after the caller has been
// hosting: the queue ended and another began.
func TestLeavingASessionStartsAFreshBurst(t *testing.T) {
	s := newSearchStreaks()
	now := time.Now()

	s.observe(65536, 6, false, now)                           // PLAY NOW rung 1
	s.observe(65536, 6, false, now.Add(200*time.Millisecond)) // rung 2: widened
	s.observe(65536, 6, true, now.Add(21*time.Second))        // hosting

	// Now they abandon that session and enter PLAYER MATCH, choosing a mode.
	if s.observe(65536, 12, false, now.Add(40*time.Second)) {
		t.Error("the first search after leaving a session was widened; a chosen mode would have been substituted")
	}
}

// Changing what is asked for is a new trip through a menu, so the count starts
// again.
func TestADifferentModeStartsAFreshBurst(t *testing.T) {
	s := newSearchStreaks()
	now := time.Now()

	s.observe(65536, 6, false, now)
	s.observe(65536, 6, false, now.Add(170*time.Millisecond)) // widened
	if s.observe(65536, 13, false, now.Add(340*time.Millisecond)) {
		t.Error("a burst asking for a new mode was widened on its first search")
	}
}

// Two players queueing at once must not be counted as one burst. A global
// counter -- how another implementation does this -- reads their interleaved
// searches as a single ladder and widens both from the second search.
func TestBurstsAreCountedPerPlayer(t *testing.T) {
	s := newSearchStreaks()
	now := time.Now()

	// One is running a ladder; the other sends a single PLAYER MATCH search
	// in the middle of it.
	s.observe(65536, 6, false, now)
	if s.observe(65537, 4, false, now.Add(50*time.Millisecond)) {
		t.Fatal("the second player's first search was widened by the first player's ladder")
	}
	if !s.observe(65536, 6, false, now.Add(170*time.Millisecond)) {
		t.Error("the first player's second rung was not widened")
	}
	if s.observe(65537, 4, true, now.Add(1*time.Second)) {
		t.Error("the second player was widened after hosting, having never run a second rung")
	}
}

// A long gap means the burst ended, whatever came before it.
func TestAQuietPlayerStartsAgain(t *testing.T) {
	s := newSearchStreaks()
	now := time.Now()

	s.observe(65536, 6, false, now)
	s.observe(65536, 6, false, now.Add(170*time.Millisecond)) // widened
	if s.observe(65536, 6, false, now.Add(searchStreakIdle+time.Second)) {
		t.Error("a search after a long silence was widened, rather than starting a fresh burst")
	}
}
