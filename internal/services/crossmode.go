package services

import (
	"sync"
	"time"
)

// Telling a PLAY NOW queue from a PLAYER MATCH one, which the wire does not do
// for us.
//
// The two menus send byte-identical searches. Same query-mode word, same
// parameter count, same attributes, same values -- only the game mode number
// differs, and a mode a player chose looks exactly like a mode the client drew.
// Compared side by side from one console minutes apart:
//
//	PLAY NOW      queryMode=3 params=8 0x6C=6 0x6B=1 0x6E=1 0x72=2 0x69=4 0x6A=4 0x70=4
//	PLAYER MATCH  queryMode=3 params=8 0x6C=4 0x6B=1 0x6E=1 0x72=2 0x69=4 0x6A=4 0x70=4
//
// They also share a session type: the client separates Ranked (0) and Private
// (2) into their own pools but puts PLAY NOW and PLAYER MATCH both in the
// public one. The separation an operator wants between them exists in the
// menus, not in the protocol.
//
// What does differ is the *shape of the burst*: a PLAY NOW queue runs its whole
// expansion ladder before hosting -- four pre-session searches on this build --
// where a PLAYER MATCH queue searches once and hosts immediately.
//
// **Four because this server says four.** The ladder is the <SearchParams> block
// of gamemode_wanted_2.xml in the served settings archive: one <step> element per
// rung. Cutting that block to a single step would leave a PLAY NOW queue with one
// search too, and crossModeFromRung below would then never be reached -- so cross
// mode matchmaking would quietly stop working. Keep at least two steps.
//
// **That asymmetry has a mechanism, and it is one this server controls.** The
// menu handler writes a search-flavour flag into its request (field +0x60):
// PLAY NOW writes a constant 1 (0x124bd0), PLAYER MATCH writes
// `MergeSystem == 0` (0x122d18). The flag reaches the search task at +0x168,
// and the give-up block re-searches only while it is nonzero (0x163060 on
// 01.05); flavour 0 falls straight through to hosting with passes still on the
// counter. MergeSystem is a field of communityinfo.xml -- which this server
// serves, and both catalogued archives carry 1. See
// docs/play-now-lifecycle.md §4.
//
// **So the guarantee holds while, and only while, MergeSystem is served
// nonzero.** Serve 0 and a PLAYER MATCH queue would exhaust its ladder like
// PLAY NOW, reach a widened rung, and have a chosen mode substituted -- the one
// thing this file exists to prevent. That value also switches merging itself
// off (0x6a6554), so changing it breaks more than this; but if it is ever
// changed, this file has to go with it.
//
// The rule this implements: the mode is answered exactly on the first
// pre-session search of a burst, and only widened from the second onward. A
// PLAYER MATCH player never reaches a second, so a chosen mode is never
// substituted. A PLAY NOW player still lands in the mode they drew whenever a
// session running it exists, and falls back to whatever is live only when it
// does not -- which is what the client's own ladder already does with the level
// band and the country.

// crossModeFromRung is the pre-session search at which the game mode stops
// being matched exactly.
//
// Two, not one: the first search of every burst must be answered strictly,
// because that is the only search a PLAYER MATCH queue makes, and answering it
// loosely would substitute a mode somebody chose.
const crossModeFromRung = 2

// searchStreakIdle is how long a burst can go quiet before the next search is
// treated as a new one.
//
// A burst's rungs arrive milliseconds apart on an empty server and about six
// seconds apart on a busy one; the re-search that follows a created session is
// twenty seconds out. Thirty is comfortably longer than the first and shorter
// than anything that should be counted as a continuation.
const searchStreakIdle = 30 * time.Second

// searchStreak is what one principal's recent searching looks like.
type searchStreak struct {
	// rung counts the consecutive pre-session searches of the current burst.
	rung int

	// mode is what the burst has been asking for. A different mode means the
	// player left the menu and came back, which starts a new burst.
	mode uint32

	// widened latches once a burst has run past the first rung, and stays set
	// for the session that burst goes on to create -- so the merge searches a
	// PLAY NOW host makes afterwards are widened too, which is what lets two
	// hosts who drew differently find each other.
	widened bool

	// inSession records whether the last search said the caller already had a
	// session. A pre-session search arriving after one of those means a queue
	// ended and another began.
	inSession bool

	seen time.Time
}

// searchStreaks tracks bursts per principal.
//
// Keyed by principal rather than counted globally: a global counter, which is
// how another implementation of this does it, misattributes every burst as soon
// as two players queue at once.
type searchStreaks struct {
	mu sync.Mutex
	by map[uint32]*searchStreak
}

func newSearchStreaks() *searchStreaks {
	return &searchStreaks{by: map[uint32]*searchStreak{}}
}

// observe records one search and reports whether the game mode may be widened
// for it.
//
// inSession is the client's own account of its state -- the query-mode word
// says 4 once it is hosting and 3 before that (see docs/play-now-lifecycle.md
// §3). It is the client's word rather than this server's session registry
// because the client is the one that decides, and a session this server has not
// caught up with would otherwise misread the burst.
func (s *searchStreaks) observe(pid uint32, mode uint32, inSession bool, now time.Time) bool {
	s.mu.Lock()
	defer s.mu.Unlock()

	streak, ok := s.by[pid]
	if !ok {
		streak = &searchStreak{}
		s.by[pid] = streak
	}

	// A new burst starts when the player has been away, has changed what they
	// are asking for, or has ended a session and started searching again. Each
	// of those means a fresh trip through a menu, and a fresh menu may be the
	// other one.
	fresh := !ok ||
		now.Sub(streak.seen) > searchStreakIdle ||
		(!inSession && streak.inSession) ||
		(!inSession && mode != streak.mode)
	if fresh {
		streak.rung = 0
		streak.widened = false
		streak.mode = mode
	}

	if !inSession {
		streak.rung++
		if streak.rung >= crossModeFromRung {
			streak.widened = true
		}
	}
	streak.inSession = inSession
	streak.seen = now

	return streak.widened
}

// forget drops a principal's streak. Called when they disconnect, so a long
// running server does not accumulate one entry per player who ever searched.
func (s *searchStreaks) forget(pid uint32) {
	s.mu.Lock()
	defer s.mu.Unlock()
	delete(s.by, pid)
}
