package services

import (
	"bytes"
	"context"
	"encoding/binary"
	"encoding/hex"
	"errors"
	"log/slog"
	"strings"
	"testing"

	"github.com/comradesean/acb-server/internal/auth"
	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

// capturedLogin is, but for the invented name, what the retail PS3 game sent on the
// player virtual port, reassembled from a capture:
//
//	size 0x17, protocol 0x0A with the request bit, call 8, method 1,
//	body "playerseven"
const capturedLogin = "170000008a0800000001000000" + "0c00706c61796572736576656e00"

// capturedLoginTracking is the same call on the telemetry port, with call 13
// and body "Tracking".
const capturedLoginTracking = "140000008a0d00000001000000" + "0900547261636b696e6700"

func testContext() *rmc.Context {
	return &rmc.Context{
		Advertise:  "192.168.1.100",
		SecurePort: 21031,
		ServerPID:  0x1000,
	}
}

func newRouter(t *testing.T) *rmc.Router {
	t.Helper()

	sealer, err := auth.NewSealer()
	if err != nil {
		t.Fatalf("NewSealer: %v", err)
	}
	r := rmc.NewRouter()
	r.Register(NewAuthentication(NewAccounts(), sealer).Service())
	return r
}

// Replaying the exact bytes the client sent is the closest thing to a real
// test we can have without the console in the loop.
func TestLoginFromCapturedTraffic(t *testing.T) {
	raw, err := hex.DecodeString(capturedLogin)
	if err != nil {
		t.Fatal(err)
	}

	codec := rmc.NewCodec(binary.LittleEndian)
	req, err := codec.Decode(raw)
	if err != nil {
		t.Fatalf("the captured call did not decode: %v", err)
	}
	if req.Protocol != rmc.ProtoAuthentication || req.MethodID != MethodAuthLogin {
		t.Fatalf("decoded %s method %d, want Authentication.Login", req.Protocol, req.MethodID)
	}

	ctx := testContext()
	body, err := newRouter(t).Dispatch(ctx, req)
	if err != nil {
		t.Fatalf("Dispatch: %v", err)
	}

	if ctx.Account == nil {
		t.Fatal("login did not establish an account")
	}
	if ctx.Account.Name != "playerseven" {
		t.Errorf("account name = %q, want %q", ctx.Account.Name, "playerseven")
	}

	assertLoginResponse(t, ctx, body)
}

func TestTrackingLogin(t *testing.T) {
	raw, err := hex.DecodeString(capturedLoginTracking)
	if err != nil {
		t.Fatal(err)
	}

	req, err := rmc.NewCodec(binary.LittleEndian).Decode(raw)
	if err != nil {
		t.Fatalf("the captured telemetry call did not decode: %v", err)
	}

	ctx := testContext()
	body, err := newRouter(t).Dispatch(ctx, req)
	if err != nil {
		t.Fatalf("Dispatch: %v", err)
	}
	if ctx.Account.Name != TrackingAccount {
		t.Errorf("account name = %q, want %q", ctx.Account.Name, TrackingAccount)
	}
	// Telemetry must never be given a player identity.
	if ctx.Account.PID != 105 {
		t.Errorf("tracking PID = %d, want 105", ctx.Account.PID)
	}
	assertLoginResponse(t, ctx, body)
}

// assertLoginResponse checks the reply layout: result code, principal ID,
// ticket, then the RVConnectionData that tells the client where to go next.
func assertLoginResponse(t *testing.T, ctx *rmc.Context, body []byte) {
	t.Helper()

	r := qtypes.NewReader(body)

	result, err := r.U32()
	if err != nil {
		t.Fatalf("reading result code: %v", err)
	}
	if result != rmc.ResultSuccess {
		t.Errorf("result code = %#08x, want %#08x", result, rmc.ResultSuccess)
	}

	pid, err := r.U32()
	if err != nil {
		t.Fatalf("reading PID: %v", err)
	}
	if pid != ctx.Account.PID {
		t.Errorf("PID = %d, want %d", pid, ctx.Account.PID)
	}

	ticket, err := r.Buffer()
	if err != nil {
		t.Fatalf("reading ticket: %v", err)
	}
	if len(ticket) == 0 {
		t.Error("no ticket issued")
	}
	// The ticket must actually be a ticket for this principal.
	if _, err := auth.Decode(ticket, pid, auth.PasswordPS3NP); err != nil {
		t.Errorf("issued ticket does not verify: %v", err)
	}

	url, err := r.String()
	if err != nil {
		t.Fatalf("reading station URL: %v", err)
	}
	// This URL is the entire point of the response: it is how the client
	// discovers the secure server.
	for _, want := range []string{
		"prudps:/",
		"address=192.168.1.100",
		"port=21031",
		"stream=3",
		"PID=4096",
	} {
		if !strings.Contains(url, want) {
			t.Errorf("station URL %q is missing %q", url, want)
		}
	}

	if n, err := r.ListLen(); err != nil || n != 0 {
		t.Errorf("special protocol list = %d, %v; want 0", n, err)
	}
	if _, err := r.String(); err != nil {
		t.Errorf("reading special protocol URL: %v", err)
	}
	if _, err := r.String(); err != nil {
		t.Errorf("reading server build: %v", err)
	}
	if r.Remaining() != 0 {
		t.Errorf("%d unread bytes at the end of the response", r.Remaining())
	}
}

// A player must keep the same identity across reconnects, otherwise their
// friends list and session membership break every time they log in.
func TestPrincipalIDsAreStable(t *testing.T) {
	a := NewAccounts()

	first := a.Lookup(t.Context(), "playerseven").PID
	if second := a.Lookup(t.Context(), "playerseven").PID; first != second {
		t.Errorf("PID changed between lookups: %d then %d", first, second)
	}
	if a.Lookup(t.Context(), "someoneelse").PID == first {
		t.Error("two different names collided onto one PID")
	}
	// Names are matched case-insensitively so that a differently-cased login
	// is the same player.
	if a.Lookup(t.Context(), "PlayerSeven").PID != first {
		t.Error("PID is case sensitive; it should not be")
	}
	// Telemetry must not be reachable as a player name.
	if a.Lookup(t.Context(), TrackingAccount).PID == first {
		t.Error("the telemetry account collided with a player")
	}
}

func TestRequestTicket(t *testing.T) {
	const source, target = uint32(0x20000), uint32(0x1000)

	body := qtypes.NewWriter().U32(source).U32(target).Bytes()
	req := &rmc.Message{
		Protocol:  rmc.ProtoAuthentication,
		MethodID:  MethodAuthRequestTicket,
		IsRequest: true,
		CallID:    9,
		Body:      body,
	}

	// The connection has to have logged in: a ticket is only issued for the
	// principal that did, which is what makes the sealed value mean anything
	// at the secure port.
	ctx := testContext()
	ctx.Account = &rmc.Account{PID: source}

	out, err := newRouter(t).Dispatch(ctx, req)
	if err != nil {
		t.Fatalf("Dispatch: %v", err)
	}

	r := qtypes.NewReader(out)
	if code, err := r.U32(); err != nil || code != rmc.ResultSuccess {
		t.Errorf("result code = %#08x, %v", code, err)
	}
	ticket, err := r.Buffer()
	if err != nil {
		t.Fatalf("reading ticket: %v", err)
	}

	decoded, err := auth.Decode(ticket, source, auth.PasswordPS3NP)
	if err != nil {
		t.Fatalf("issued ticket does not verify: %v", err)
	}
	if decoded.ServerPID != target {
		t.Errorf("ticket targets %#x, want %#x", decoded.ServerPID, target)
	}
}

// An unknown call must surface as an unimplemented error rather than a generic
// failure, since that is how we discover what to build next.
func TestUnknownMethodIsReportedAsUnimplemented(t *testing.T) {
	req := &rmc.Message{
		Protocol:  rmc.ProtoAuthentication,
		MethodID:  99,
		IsRequest: true,
	}
	_, err := newRouter(t).Dispatch(testContext(), req)
	if err == nil {
		t.Fatal("an unknown method succeeded")
	}
	var unimpl *rmc.ErrUnimplemented
	if !errors.As(err, &unimpl) {
		t.Errorf("error is %T, want *rmc.ErrUnimplemented", err)
	}
}

// A principal must come from the allocator when one is available, so that a
// player keeps one identity and two names that hash alike stay two players.
func TestLookupPrefersTheAllocator(t *testing.T) {
	a := NewAccounts()
	var asked []string
	a.Allocate = func(_ context.Context, name string) (uint32, error) {
		asked = append(asked, name)
		return 0x20000 + uint32(len(asked)), nil
	}

	first := a.Lookup(t.Context(), "playerseven").PID
	if first != 0x20001 {
		t.Errorf("principal %#x, want the allocated 0x20001", first)
	}

	// A second lookup must not allocate again.
	if again := a.Lookup(t.Context(), "playerseven").PID; again != first {
		t.Errorf("principal changed from %#x to %#x", first, again)
	}
	if len(asked) != 1 {
		t.Errorf("allocator was consulted %d times for one name", len(asked))
	}

	// Telemetry is not a player and never reaches the allocator.
	if pid := a.Lookup(t.Context(), TrackingAccount).PID; pid != 105 {
		t.Errorf("telemetry principal is %d, want 105", pid)
	}
	if len(asked) != 1 {
		t.Errorf("telemetry was allocated a principal")
	}
}

// When the allocator fails the hash still answers, and keeps answering the same
// way for the rest of the run -- an identity that changes underneath a player
// mid-session is worse than one that is merely imperfect.
func TestLookupFallsBackConsistently(t *testing.T) {
	a := NewAccounts()
	calls := 0
	a.Allocate = func(context.Context, string) (uint32, error) {
		calls++
		return 0, errors.New("database is unavailable")
	}

	first := a.Lookup(t.Context(), "playerseven").PID
	if first == 0 {
		t.Fatal("no principal was produced")
	}
	if again := a.Lookup(t.Context(), "playerseven").PID; again != first {
		t.Errorf("principal changed from %#x to %#x after a failure", first, again)
	}
	if calls != 1 {
		t.Errorf("the failing allocator was consulted %d times; the fallback should stick", calls)
	}
}

// A ticket is only issued for the principal that logged in on this connection.
//
// This call decides what the secure port later finds sealed in the ticket, so
// sealing whatever the caller named made the comparison there a check of two
// values the same client chose. It was logged-and-issued from 2026-08-25 and
// never fired on a live console, which is the evidence for refusing.
func TestATicketIsOnlyIssuedForTheConnectionsOwnPrincipal(t *testing.T) {
	const target = uint32(0x1000)

	cases := []struct {
		name       string
		loggedInAs uint32
		source     uint32
		refused    bool
		sealedFor  uint32
	}{
		{"its own principal", 0x20000, 0x20000, false, 0x20000},
		{"another principal", 0x20000, 0x20001, true, 0},
		{"never logged in", 0, 0x20001, true, 0},
		{"no source named falls back to the connection's own", 0x20000, 0, false, 0x20000},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			var logged bytes.Buffer
			ctx := testContext()
			ctx.Log = slog.New(slog.NewTextHandler(&logged, &slog.HandlerOptions{Level: slog.LevelWarn}))
			if tc.loggedInAs != 0 {
				ctx.Account = &rmc.Account{PID: tc.loggedInAs}
			}

			req := &rmc.Message{
				Protocol:  rmc.ProtoAuthentication,
				MethodID:  MethodAuthRequestTicket,
				IsRequest: true,
				CallID:    9,
				Body:      qtypes.NewWriter().U32(tc.source).U32(target).Bytes(),
			}
			out, err := newRouter(t).Dispatch(ctx, req)

			if tc.refused {
				var rerr rmc.Error
				if !errors.As(err, &rerr) {
					t.Fatalf("err = %v, want an RMC error", err)
				}
				if rerr.Code() != rmc.ErrCoreAccessDenied {
					t.Errorf("code = %#08x, want %#08x", rerr.Code(), rmc.ErrCoreAccessDenied)
				}
				if logged.Len() == 0 {
					t.Error("a refusal must say why in the log")
				}
				return
			}

			if err != nil {
				t.Fatalf("Dispatch: %v", err)
			}
			r := qtypes.NewReader(out)
			if code, err := r.U32(); err != nil || code != rmc.ResultSuccess {
				t.Fatalf("result code = %#08x, %v", code, err)
			}
			ticket, err := r.Buffer()
			if err != nil {
				t.Fatalf("reading ticket: %v", err)
			}
			// Decode verifies against the principal it was issued to, so this
			// is what proves whose name is sealed inside.
			if _, err := auth.Decode(ticket, tc.sealedFor, auth.PasswordPS3NP); err != nil {
				t.Errorf("ticket does not verify as %#x: %v", tc.sealedFor, err)
			}
		})
	}
}
