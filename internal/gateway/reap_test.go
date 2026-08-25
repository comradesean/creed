package gateway

import (
	"bytes"
	"context"
	"log/slog"
	"net"
	"strings"
	"testing"
	"time"

	"github.com/comradesean/acb-server/internal/prudp"
)

// peerAt builds a distinct peer address, since the registry keys by it.
func peerAt(port int) net.Addr {
	return &net.UDPAddr{IP: net.IPv4(127, 0, 0, 1), Port: port}
}

// connectAs opens a registry entry the way real traffic does -- created,
// identified, and stamped as heard from at the given moment.
func connectAs(h *Handshake, peer net.Addr, pid uint32, name string, heard time.Time) *Connection {
	conn := h.Registry.Get(peer)
	conn.identify(pid, name)
	conn.lastIn.Store(heard.UnixNano())
	return conn
}

// TestReapSilentDropsAVanishedClient is the observed bug: a client restarted
// without a DISCONNECT, so nothing ever removed its connection, and the
// session its principal hosted stayed joinable forever. The sweep must remove
// the connection and report the principal gone.
func TestReapSilentDropsAVanishedClient(t *testing.T) {
	h, _ := newTestHandshake()

	var gone []uint32
	h.OnPrincipalGone = func(pid uint32) bool { gone = append(gone, pid); return true }

	now := time.Now()
	connectAs(h, peerAt(40001), 65536, "ghost", now.Add(-2*time.Minute))

	h.reapSilent(context.Background(), now)

	if h.Registry.Len() != 0 {
		t.Fatalf("registry holds %d connections after the sweep, want 0", h.Registry.Len())
	}
	if len(gone) != 1 || gone[0] != 65536 {
		t.Fatalf("OnPrincipalGone reported %v, want [65536]", gone)
	}
}

// TestReapSilentKeepsAQuietConnection: the client keepalives every ten
// seconds, so a connection last heard from twenty seconds ago -- the longest
// silence any live connection has shown in a capture -- is quiet, not dead.
func TestReapSilentKeepsAQuietConnection(t *testing.T) {
	h, _ := newTestHandshake()

	var gone []uint32
	h.OnPrincipalGone = func(pid uint32) bool { gone = append(gone, pid); return true }

	now := time.Now()
	connectAs(h, peerAt(40002), 65536, "quiet", now.Add(-20*time.Second))

	h.reapSilent(context.Background(), now)

	if h.Registry.Len() != 1 {
		t.Fatalf("registry holds %d connections, want 1 -- a quiet connection was reaped", h.Registry.Len())
	}
	if len(gone) != 0 {
		t.Fatalf("OnPrincipalGone reported %v for a connection within the threshold", gone)
	}
}

// TestReapSilentSparesAReconnectedPrincipal: a client restart leaves the old
// entry silent while a fresh connection carries the same principal (observed,
// see ByPID's comment). Reaping the orphan must not tear the sessions out from
// under the live connection.
func TestReapSilentSparesAReconnectedPrincipal(t *testing.T) {
	h, _ := newTestHandshake()

	var gone []uint32
	h.OnPrincipalGone = func(pid uint32) bool { gone = append(gone, pid); return true }

	now := time.Now()
	connectAs(h, peerAt(40003), 65536, "orphan", now.Add(-2*time.Minute))
	connectAs(h, peerAt(40004), 65536, "orphan", now.Add(-time.Second))

	h.reapSilent(context.Background(), now)

	if h.Registry.Len() != 1 {
		t.Fatalf("registry holds %d connections, want just the live one", h.Registry.Len())
	}
	if len(gone) != 0 {
		t.Fatalf("OnPrincipalGone reported %v while the principal still holds a live connection", gone)
	}
}

// TestReapDisabledByNegativeThreshold: ACB_REAP_AFTER=off maps to a negative
// ReapAfter, and the operator asking for that must actually get it.
func TestReapDisabledByNegativeThreshold(t *testing.T) {
	h, _ := newTestHandshake()
	h.ReapAfter = -1

	var gone []uint32
	h.OnPrincipalGone = func(pid uint32) bool { gone = append(gone, pid); return true }

	now := time.Now()
	connectAs(h, peerAt(40005), 65536, "kept", now.Add(-time.Hour))

	// Both layers must refuse: RunReaper returns without ever ticking, and the
	// sweep itself is inert even if called directly.
	done := make(chan struct{})
	go func() { h.RunReaper(context.Background()); close(done) }()
	select {
	case <-done:
	case <-time.After(time.Second):
		t.Fatal("RunReaper kept running with reaping disabled")
	}
	h.reapSilent(context.Background(), time.Now())
	if h.Registry.Len() != 1 || len(gone) != 0 {
		t.Fatalf("disabled reaper still removed something: len=%d gone=%v", h.Registry.Len(), gone)
	}
}

// TestGracefulDisconnectReportsThePrincipalGone: the two removal paths must
// converge -- a DISCONNECT runs the same principal-gone cleanup the silence
// reap does, so a client that says goodbye without abandoning its session
// still gets it cleaned up.
func TestGracefulDisconnectReportsThePrincipalGone(t *testing.T) {
	h, _ := newTestHandshake()

	var gone []uint32
	h.OnPrincipalGone = func(pid uint32) bool { gone = append(gone, pid); return true }

	peer := peerAt(40006)
	connectAs(h, peer, 65536, "leaver", time.Now())

	rec := &recorder{}
	err := h.HandlePacket(context.Background(), rec, peer, &prudp.Packet{
		Source: prudp.VPort{Type: prudp.StreamRVSec, Port: 15},
		Dest:   prudp.VPort{Type: prudp.StreamRVSec, Port: 1},
		Type:   prudp.TypeDisconnect,
		Flags:  prudp.FlagNeedAck,
	})
	if err != nil {
		t.Fatalf("HandlePacket(DISCONNECT): %v", err)
	}

	if len(rec.sent) != 1 {
		t.Fatalf("the goodbye went unacknowledged: %d packets sent", len(rec.sent))
	}
	if h.Registry.Len() != 0 {
		t.Fatalf("registry holds %d connections after DISCONNECT, want 0", h.Registry.Len())
	}
	if len(gone) != 1 || gone[0] != 65536 {
		t.Fatalf("OnPrincipalGone reported %v, want [65536]", gone)
	}
}

// TestReapLogLevelFollowsTheCost: the client re-runs its Tracking telemetry
// login on a cycle, each a few packets that never say DISCONNECT, so reaps of
// connections that owned nothing recur forever and must not be warnings -- an
// operator taught to skim past them will skim past the reap that stranded a
// session. Warn is reserved for a reap the principal-gone cleanup reports as
// having removed something.
func TestReapLogLevelFollowsTheCost(t *testing.T) {
	reapLine := func(t *testing.T, costly bool) string {
		t.Helper()

		var buf bytes.Buffer
		log := slog.New(slog.NewTextHandler(&buf, nil))
		codec := prudp.NewCodec("HgBfd54p", []byte("CD&ML"))
		h := NewHandshake(codec, log)
		h.OnPrincipalGone = func(pid uint32) bool { return costly }

		now := time.Now()
		connectAs(h, peerAt(40007), 105, "Tracking", now.Add(-2*time.Minute))
		h.reapSilent(context.Background(), now)

		for _, line := range strings.Split(buf.String(), "\n") {
			if strings.Contains(line, "reaped") {
				return line
			}
		}
		t.Fatal("no reap line was logged at all")
		return ""
	}

	routine := reapLine(t, false)
	if !strings.Contains(routine, "level=INFO") {
		t.Errorf("a reap that removed nothing logged as %q, want level=INFO", routine)
	}

	costly := reapLine(t, true)
	if !strings.Contains(costly, "level=WARN") || !strings.Contains(costly, "sessions still registered") {
		t.Errorf("a reap that removed sessions logged as %q, want a WARN naming the registered sessions", costly)
	}
}
