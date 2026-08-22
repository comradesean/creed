package gateway

import (
	"bytes"
	"context"
	"encoding/hex"
	"encoding/json"
	"log/slog"
	"net"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/comradesean/acb-server/internal/prudp"
)

// syncBuffer collects log output written from the server's goroutines while the
// test reads it from its own. slog gives no ordering guarantee across
// goroutines, and a plain bytes.Buffer is not safe to share.
type syncBuffer struct {
	mu  sync.Mutex
	buf bytes.Buffer
}

func (b *syncBuffer) Write(p []byte) (int, error) {
	b.mu.Lock()
	defer b.mu.Unlock()
	return b.buf.Write(p)
}

func (b *syncBuffer) String() string {
	b.mu.Lock()
	defer b.mu.Unlock()
	return b.buf.String()
}

// jsonLog captures records as structured data, so a test can assert on the
// attributes rather than on how they happen to be formatted.
func jsonLog() (*slog.Logger, *syncBuffer) {
	buf := &syncBuffer{}
	return slog.New(slog.NewJSONHandler(buf, &slog.HandlerOptions{Level: slog.LevelInfo})), buf
}

// stringer is whatever the test is collecting log output into.
type stringer interface{ String() string }

// records parses every line the logger wrote.
func records(t *testing.T, buf stringer) []map[string]any {
	t.Helper()

	var out []map[string]any
	for _, line := range strings.Split(strings.TrimSpace(buf.String()), "\n") {
		if line == "" {
			continue
		}
		var rec map[string]any
		if err := json.Unmarshal([]byte(line), &rec); err != nil {
			t.Fatalf("log line was not JSON: %v\n%s", err, line)
		}
		out = append(out, rec)
	}
	return out
}

// find returns the first record with the given message.
func find(recs []map[string]any, msg string) map[string]any {
	for _, r := range recs {
		if r["msg"] == msg {
			return r
		}
	}
	return nil
}

// A session that ends should say what happened on it. The cheapest check on a
// misbehaving session is whether anything went unacknowledged, and that should
// be a number the server states rather than something counted by hand out of a
// capture.
//
// This drives the real UDP socket rather than calling the handler directly:
// the counters are incremented across two layers, and a test that called only
// one of them would agree with a version that never counted at all.
func TestSessionSummaryIsLoggedOnDisconnect(t *testing.T) {
	log, buf := jsonLog()
	codec := prudp.NewCodec("HgBfd54p", []byte("CD&ML"))
	h := NewHandshake(codec, log)

	srv := &Server{Name: "test", Codec: codec, Handler: h, Log: log}

	ctx, cancel := context.WithCancel(t.Context())
	defer cancel()

	done := make(chan error, 1)
	go func() { done <- srv.ListenAndServe(ctx, "127.0.0.1:0") }()

	addr := waitForListener(t, srv)

	client, err := net.DialUDP("udp", nil, addr)
	if err != nil {
		t.Fatal(err)
	}
	defer client.Close()

	// Open the connection with the SYN a real client actually sent.
	synBytes, err := hex.DecodeString(realSyn)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := client.Write(synBytes); err != nil {
		t.Fatal(err)
	}

	// Read the answer, which also proves the server got that far.
	client.SetReadDeadline(time.Now().Add(2 * time.Second))
	reply := make([]byte, prudp.MaxDatagram)
	if _, err := client.Read(reply); err != nil {
		t.Fatalf("no answer to the SYN: %v", err)
	}

	// Now say goodbye, the way the client does.
	syn, err := codec.Decode(synBytes)
	if err != nil {
		t.Fatal(err)
	}
	bye, err := codec.Encode(&prudp.Packet{
		Source:    syn.Source,
		Dest:      syn.Dest,
		Type:      prudp.TypeDisconnect,
		Flags:     prudp.FlagNeedAck,
		SessionID: syn.SessionID,
	})
	if err != nil {
		t.Fatal(err)
	}
	if _, err := client.Write(bye); err != nil {
		t.Fatal(err)
	}

	// Wait for the summary to appear rather than sleeping a fixed amount.
	deadline := time.Now().Add(2 * time.Second)
	var summary map[string]any
	for time.Now().Before(deadline) {
		if summary = find(records(t, buf), "client disconnected"); summary != nil {
			break
		}
		time.Sleep(10 * time.Millisecond)
	}
	if summary == nil {
		t.Fatalf("no session summary was logged:\n%s", buf.String())
	}

	// The numbers that matter are the ones that say whether the transport
	// behaved. Two packets in: the SYN and the disconnect.
	if got := summary["packetsIn"]; got != float64(2) {
		t.Errorf("packetsIn = %v, want 2 (the SYN and the disconnect)", got)
	}
	if got := summary["bytesIn"]; got == float64(0) {
		t.Error("bytesIn was not counted")
	}
	if got := summary["packetsOut"]; got == float64(0) {
		t.Error("packetsOut was not counted")
	}
	if got := summary["stillUnacknowledged"]; got != float64(0) {
		t.Errorf("stillUnacknowledged = %v, want 0 on a clean session", got)
	}
	if got := summary["healthy"]; got != true {
		t.Errorf("healthy = %v, want true on a clean session", got)
	}
	// The peer belongs to every line about this connection, without the call
	// site having had to attach it.
	if _, ok := summary["peer"]; !ok {
		t.Error("the summary does not name the peer it concerns")
	}

	cancel()
	if err := <-done; err != nil {
		t.Errorf("ListenAndServe returned %v on a cancelled context, want nil", err)
	}
}

// waitForListener returns the address the server bound, once it has bound one.
func waitForListener(t *testing.T, s *Server) *net.UDPAddr {
	t.Helper()

	deadline := time.Now().Add(2 * time.Second)
	for time.Now().Before(deadline) {
		if addr := s.Addr(); addr != nil {
			return addr.(*net.UDPAddr)
		}
		time.Sleep(5 * time.Millisecond)
	}
	t.Fatal("the server never bound a port")
	return nil
}

// Cancelling the context must stop the server and report success. A clean stop
// that returns an error is indistinguishable in the log from a crash.
func TestCancellationStopsTheServerCleanly(t *testing.T) {
	log, _ := jsonLog()
	codec := prudp.NewCodec("HgBfd54p", []byte("CD&ML"))

	srv := &Server{Name: "test", Codec: codec, Handler: NewHandshake(codec, log), Log: log}

	ctx, cancel := context.WithCancel(t.Context())
	done := make(chan error, 1)
	go func() { done <- srv.ListenAndServe(ctx, "127.0.0.1:0") }()

	waitForListener(t, srv)
	cancel()

	select {
	case err := <-done:
		if err != nil {
			t.Errorf("ListenAndServe returned %v, want nil after cancellation", err)
		}
	case <-time.After(2 * time.Second):
		t.Fatal("the server did not stop when its context was cancelled")
	}
}

// A connection that ends with packets still in flight is a transport fault, and
// must not be reported at the same level as an ordinary goodbye. This is the
// distinction that separates "the client received our data and rejected it"
// from "the client never saw it".
func TestUnfinishedBusinessIsReportedAsAWarning(t *testing.T) {
	conn := &Connection{Peer: testPeer()}
	if !conn.Healthy() {
		t.Error("a connection with nothing outstanding should be healthy")
	}

	conn.trackReliable(15, 1, []byte{1, 2, 3})
	if conn.Healthy() {
		t.Error("a connection with an unacknowledged packet should not be healthy")
	}

	conn.ackReliable(15, 1)
	if !conn.Healthy() {
		t.Error("acknowledging the packet should restore health")
	}

	conn.Counters.Abandoned.Add(1)
	if conn.Healthy() {
		t.Error("a connection that abandoned a packet should not be healthy")
	}
}

// Identity should reach the logger, so that every line after a login names the
// player without each call site having to remember to say so.
func TestIdentityIsFoldedIntoTheConnectionLogger(t *testing.T) {
	var buf bytes.Buffer
	base := slog.New(slog.NewJSONHandler(&buf, nil))

	reg := NewRegistry(base)
	conn := reg.Get(testPeer())

	conn.logger().Info("before")
	conn.identify(0x2E5FF0, "Ezio")
	conn.logger().Info("after")

	recs := records(t, &buf)
	if before := find(recs, "before"); before == nil {
		t.Fatal("the first line was not logged")
	} else if _, ok := before["principal"]; ok {
		t.Error("a principal was reported before the client said who it was")
	}

	after := find(recs, "after")
	if after == nil {
		t.Fatal("the second line was not logged")
	}
	if after["principal"] != float64(0x2E5FF0) {
		t.Errorf("principal = %v, want the one just established", after["principal"])
	}
	if after["player"] != "Ezio" {
		t.Errorf("player = %v, want Ezio", after["player"])
	}
}
