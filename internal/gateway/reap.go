package gateway

import (
	"context"
	"time"
)

// Nothing used to remove a connection except the client's own DISCONNECT, so a
// client that vanished without one -- a crash, a closed emulator, a dropped
// link -- left its entry behind for the life of the process. The entry itself
// is a few kilobytes; what made this a real fault is the sessions hanging off
// its principal. A session whose host no longer exists stays in the registry
// as live and joinable, a later search serves it, and the joiner spends one of
// its MaxSessionToTry attempts -- five, in the served archive -- probing a
// host that will never answer. A handful of phantoms is enough to consume
// every attempt a joiner makes, at which point matchmaking is broken outright.
// Observed 2026-08-25: a client restart mid-session left session 1 joinable
// with no host behind it, and the next PLAY NOW search walked into it.
//
// The reaper closes the silent path, and converges it with the graceful one:
// both end in the same removal and the same principalGone notification, so a
// crash differs from a goodbye only in how it was noticed.

const (
	// reapAfterDefault is how long a connection may be silent before it is
	// treated as gone. Measured, not guessed: across every capture in
	// ref/captures (cmd/tools/pinggap reads them) the client keepalives every
	// 10.03 s at the median, and the longest silence any connection survived
	// was 20.02 s -- one missed ping slot. Every longer gap on record, 31 s
	// and up, ended in a SYN or a DISCONNECT: a restart, not a live
	// connection. Sixty seconds is three times the worst observed live
	// silence, and short enough that a phantom session outlives its host by
	// at most a minute.
	//
	// The binary's own settings table says the ping interval is 1000 ms
	// (0x146ba30, see docs/transport.md); the wire says ten seconds. The
	// measurement wins here, and the discrepancy is recorded in transport.md
	// rather than resolved.
	reapAfterDefault = 60 * time.Second

	// reapInterval is how often the registry is swept. Coarse on purpose: the
	// threshold is a minute, so scanning more often than every ten seconds
	// buys nothing, and the sweep walks every connection.
	reapInterval = 10 * time.Second
)

// reapThreshold returns the configured silence threshold, or the default when
// none was set. Negative means the operator turned reaping off.
func (h *Handshake) reapThreshold() time.Duration {
	if h.ReapAfter == 0 {
		return reapAfterDefault
	}
	return h.ReapAfter
}

// RunReaper drops connections that have been silent past the threshold, until
// ctx is cancelled. It is started by the server that owns this handshake,
// beside the retransmit loop.
func (h *Handshake) RunReaper(ctx context.Context) {
	if h.reapThreshold() < 0 {
		return
	}
	ticker := time.NewTicker(reapInterval)
	defer ticker.Stop()

	for {
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
			h.reapSilent(ctx, time.Now())
		}
	}
}

// reapSilent removes every connection that has been silent past the threshold,
// and runs the same principal-gone cleanup a graceful DISCONNECT does.
//
// The client keepalives every ten seconds for as long as it is running (see
// reapAfterDefault for the measurement), so silence this long is not a quiet
// connection -- it is one whose client no longer exists. The one way to be
// wrong is a client that is alive but unreachable for over a minute, and a
// client that unreachable has already lost its session in every way that
// matters: its own five-second silence detector (0x146b9e0) gave up long ago.
func (h *Handshake) reapSilent(ctx context.Context, now time.Time) {
	threshold := h.reapThreshold()
	if threshold < 0 {
		// Guarded here as well as in RunReaper, so that "reaping is off" is a
		// property of the sweep itself rather than of who remembers to check.
		return
	}
	for _, conn := range h.Registry.snapshot() {
		idle := now.Sub(time.Unix(0, conn.lastIn.Load()))
		if idle < threshold {
			continue
		}

		h.Registry.Remove(conn.Peer)
		costly := h.principalGone(ctx, conn)

		// The level is decided by what the reap removed, not by the reap
		// happening. Most reaps are routine: the client re-runs its Tracking
		// telemetry login on a cycle -- observed every 40 to 100 seconds per
		// console in runtime/logs/acbserver-20260825-025418.log, each a
		// four-packet login on the auth endpoint that never says DISCONNECT,
		// recreated under the same peer key on the next cycle -- so warning
		// on each would put one false alarm in the log per console per
		// minute, forever, and teach an operator to skim past the reap that
		// matters. The dividing line is whether the principal-gone cleanup
		// removed anything, because that is the cost itself: a connection
		// that owned nothing was going to be forgotten anyway, DISCONNECT or
		// no, where a player's sessions dying with their connection is the
		// fault this reaper exists to catch. Judging on identity instead
		// (this is the Tracking pseudo-user) would hardcode a principal
		// number, and judging on health would miss that a healthy connection
		// can still strand a session.
		attrs := append([]any{
			"idle", idle.Round(time.Second),
			"threshold", threshold,
			"healthy", conn.Healthy(),
		}, conn.Summary()...)
		if costly {
			conn.logger().WarnContext(ctx, "connection reaped after silence with sessions still registered", attrs...)
		} else {
			conn.logger().InfoContext(ctx, "connection reaped after silence with no DISCONNECT", attrs...)
		}
	}
}

// principalGone reports that a principal's connection was removed, if that
// removal left them with no connection at all, and returns whether the
// cleanup actually removed anything. Both removal paths -- the graceful
// DISCONNECT and the silence reap -- come through here, so sessions are
// cleaned up the same way however the connection ended, and so does the
// presence a departing console stops vouching for.
//
// The same-principal check is what makes a reconnect safe: a client that
// restarted holds a fresh connection under the same principal while its old
// entry goes silent (see ByPID for the log establishing that), and reaping the
// old entry must not tear the sessions out from under the new one. Presence
// hangs off the same check for the same reason: the departure of an orphaned
// entry must not report a player who is still playing as gone.
func (h *Handshake) principalGone(ctx context.Context, conn *Connection) bool {
	if h.OnPrincipalGone == nil && h.OnPresenceGone == nil {
		return false
	}
	pid := conn.principal()
	if pid == 0 {
		return false
	}
	if _, stillConnected := h.Registry.ByPID(pid); stillConnected {
		return false
	}
	if h.OnPresenceGone != nil {
		h.OnPresenceGone(ctx, pid)
	}
	if h.OnPrincipalGone == nil {
		return false
	}
	return h.OnPrincipalGone(pid)
}

// principal returns who this connection is acting as, or zero before the
// client has proved an identity.
func (c *Connection) principal() uint32 {
	c.mu.Lock()
	defer c.mu.Unlock()
	return c.PrincipalID
}
