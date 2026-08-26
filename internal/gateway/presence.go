package gateway

import (
	"context"
	"time"
)

// Presence is one principal and the moment this endpoint last heard a datagram
// from them.
//
// It exists so a second process can answer "is this player's console actually
// connected right now". Nothing in the gateway reads it back: the Uplay
// overlay's HTTP surface runs in cmd/uplayserver, cannot see this registry,
// and today admits a session token on the strength of the token alone -- so a
// token read out of a proxy record weeks later still resolves to its player.
// Presence is what lets that admission be narrowed to while the console is
// there. See docs/accounts.md, "Binding the token to a live RMC session", for
// what that is worth and, more importantly, what it is not: this is not
// authentication, because nothing in the RMC session's identity is verified
// either.
type Presence struct {
	Principal uint32
	LastSeen  time.Time
}

// presenceInterval is how often presence is published.
//
// Deliberately not per packet. A datagram arrives at least every ten seconds
// per connection and far more often while a game is live, and each one would
// otherwise become a database write on a file the Uplay server has open at the
// same time -- WAL takes one writer at a time (see internal/store's note), so
// per-packet writes would put the two processes in each other's way all game
// long to refresh a value that is only ever read against a grace window of
// minutes. The stamp itself is already free: Connection.lastIn is written in
// memory on the receive path for the reaper's benefit, and this loop only
// copies it out.
//
// Matched to reapInterval because the two answer the same question at the same
// resolution -- a sweep that decides a connection is gone, and a flush that
// says the ones left are here.
const presenceInterval = reapInterval

// RunPresence publishes which principals this endpoint has lately heard from,
// on an interval, until ctx is cancelled. It is started by the server that
// owns this handshake, beside the reaper.
//
// A nil OnPresence means nobody is recording presence, which is the default
// and every test's case: the loop does not start and nothing is collected.
func (h *Handshake) RunPresence(ctx context.Context) {
	if h.OnPresence == nil {
		return
	}
	ticker := time.NewTicker(presenceInterval)
	defer ticker.Stop()

	for {
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
			h.flushPresence(ctx)
		}
	}
}

// flushPresence hands the recorder one entry per principal currently in the
// registry.
//
// A principal can hold several connections at once -- a client that restarted
// keeps its old entry until the reaper takes it, and the auth endpoint's
// telemetry logins come and go under their own -- so the latest of them wins.
// Reporting each connection separately would let a silent orphan overwrite a
// live entry with an older timestamp and make a player who is sitting in the
// game look absent.
func (h *Handshake) flushPresence(ctx context.Context) {
	if h.OnPresence == nil {
		return
	}
	latest := map[uint32]time.Time{}
	for _, conn := range h.Registry.snapshot() {
		pid := conn.principal()
		if pid == 0 {
			// Before CONNECT there is no identity to record.
			continue
		}
		seen := time.Unix(0, conn.lastIn.Load())
		if was, ok := latest[pid]; !ok || seen.After(was) {
			latest[pid] = seen
		}
	}
	if len(latest) == 0 {
		return
	}

	seen := make([]Presence, 0, len(latest))
	for pid, at := range latest {
		seen = append(seen, Presence{Principal: pid, LastSeen: at})
	}
	h.OnPresence(ctx, seen)
}
