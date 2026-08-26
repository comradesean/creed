package services

import (
	"context"
	"encoding/hex"
	"errors"
	"io"
	"log/slog"
	"net"
	"strings"
	"testing"

	"github.com/comradesean/acb-server/internal/npticket"
	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

// capturedRegisterExBody is the RegisterEx request body the retail PS3 game
// sent, taken from a capture. It is one station URL followed by a SonyNPTicket.
//
// The ticket is truncated here: only enough is kept to prove the framing parses
// and the class name is read, since its contents are opaque to us anyway.
const capturedRegisterExBody = "01000000" + // one station URL
	"2e00" + "70727564703a2f616464726573733d3139322e3136382e312e3130303b706f72743d333635383b7369643d3135" + "00" +
	"0d00" + "536f6e794e505469636b6574" + "00" + // "SonyNPTicket"
	"04000000" + "deadbeef" // a short stand-in for the ticket contents

func testStationContext(t *testing.T) *rmc.Context {
	t.Helper()
	return &rmc.Context{
		Peer:       &net.UDPAddr{IP: net.IPv4(192, 168, 1, 100), Port: 3658},
		Account:    &rmc.Account{PID: 0x12345, Name: "comradesean"},
		Advertise:  "192.168.1.50",
		SecurePort: 21031,
		ServerPID:  0x1000,
	}
}

func TestRegisterExFromCapturedTraffic(t *testing.T) {
	body, err := hex.DecodeString(capturedRegisterExBody)
	if err != nil {
		t.Fatal(err)
	}

	stations := NewStations()
	secure := NewSecure(stations)
	secure.PeerPort = RPCS3PeerPortRemap
	router := rmc.NewRouter()
	router.Register(secure.Service())

	ctx := testStationContext(t)
	req := &rmc.Message{
		Protocol:  rmc.ProtoSecure,
		MethodID:  MethodSecureRegisterEx,
		IsRequest: true,
		CallID:    16,
		Body:      body,
	}

	out, err := router.Dispatch(ctx, req)
	if err != nil {
		t.Fatalf("Dispatch: %v", err)
	}

	r := qtypes.NewReader(out)

	if code, err := r.U32(); err != nil || code != rmc.ResultSuccess {
		t.Errorf("result code = %#08x, %v", code, err)
	}
	connectionID, err := r.U32()
	if err != nil {
		t.Fatalf("reading connection ID: %v", err)
	}
	if connectionID == 0 {
		t.Error("connection ID is zero; peers use it to refer to each other")
	}

	// The reported URL must be the address we observed, not the one the client
	// claimed. A client behind NAT cannot know its own public address, and
	// echoing its private one back would make it unreachable to peers.
	public, err := r.StationURL()
	if err != nil {
		t.Fatalf("reading public station URL: %v", err)
	}
	if public.Address() != "192.168.1.100" {
		t.Errorf("public address = %q, want the observed peer address", public.Address())
	}
	if public.Port() != 3658 {
		t.Errorf("public port = %d, want 3658", public.Port())
	}
	if r.Remaining() != 0 {
		t.Errorf("%d unread bytes at the end of the response", r.Remaining())
	}

	// The station must be findable by principal, which is how peers are later
	// introduced to each other.
	station, ok := stations.ByPID(0x12345)
	if !ok {
		t.Fatal("station was not recorded against its principal")
	}
	if len(station.URLs) != 1 {
		t.Fatalf("recorded %d URLs, want 1", len(station.URLs))
	}
	if got := station.URLs[0].Address(); got != "192.168.1.100" {
		t.Errorf("recorded URL address = %q", got)
	}
	// 3659, not the 3658 the client published: the recorded URL is what gets
	// republished to peers, and under RPCS3 the game's socket is on 3659 even
	// though the game believes it is on 3658. See PeerPortRemap.
	if got := station.URLs[0].Port(); got != 3659 {
		t.Errorf("recorded URL port = %d, want the corrected 3659", got)
	}
}

// The correction has to be the only thing that changes. Everything else in a
// station URL is the client's own statement about how it wants to be reached,
// and a peer is handed it verbatim.
func TestPeerPortRemapCorrectsOnlyTheMatchingPort(t *testing.T) {
	for _, tc := range []struct {
		name  string
		remap PeerPortRemap
		in    string
		want  string
	}{{
		name:  "the RPCS3 correction, keys and order untouched",
		remap: RPCS3PeerPortRemap,
		in:    "prudp:/address=192.168.1.100;port=3658;sid=15;PID=65536;RVCID=1234",
		want:  "prudp:/address=192.168.1.100;port=3659;sid=15;PID=65536;RVCID=1234",
	}, {
		name:  "a port we were not asked to correct is left alone",
		remap: RPCS3PeerPortRemap,
		in:    "prudp:/address=192.168.1.100;port=9100;sid=15",
		want:  "prudp:/address=192.168.1.100;port=9100;sid=15",
	}, {
		name:  "disabled leaves the claim as published",
		remap: PeerPortRemap{},
		in:    "prudp:/address=192.168.1.100;port=3658;sid=15",
		want:  "prudp:/address=192.168.1.100;port=3658;sid=15",
	}} {
		t.Run(tc.name, func(t *testing.T) {
			u, err := qtypes.ParseStationURL(tc.in)
			if err != nil {
				t.Fatal(err)
			}
			tc.remap.Apply(u)
			if got := u.String(); got != tc.want {
				t.Errorf("got  %q\nwant %q", got, tc.want)
			}
		})
	}
}

func TestParsePeerPortRemap(t *testing.T) {
	for _, tc := range []struct {
		in      string
		want    PeerPortRemap
		wantErr bool
	}{
		{in: "", want: PeerPortRemap{}},
		{in: "off", want: PeerPortRemap{}},
		{in: "None", want: PeerPortRemap{}},
		{in: "0", want: PeerPortRemap{}},
		{in: "3658:3659", want: PeerPortRemap{From: 3658, To: 3659}},
		{in: " 3658:3659 ", want: PeerPortRemap{From: 3658, To: 3659}},
		{in: "3658", wantErr: true},
		{in: "3658:", wantErr: true},
		{in: "x:3659", wantErr: true},
		{in: "3658:99999", wantErr: true},
	} {
		got, err := ParsePeerPortRemap(tc.in)
		if tc.wantErr {
			if err == nil {
				t.Errorf("ParsePeerPortRemap(%q) = %v, want an error", tc.in, got)
			}
			continue
		}
		if err != nil {
			t.Errorf("ParsePeerPortRemap(%q): %v", tc.in, err)
			continue
		}
		if got != tc.want {
			t.Errorf("ParsePeerPortRemap(%q) = %v, want %v", tc.in, got, tc.want)
		}
	}
}

// What a joining player is actually sent: GameSession.RegisterURLs publishes
// the host's addresses, and those are the ones the searcher probes.
func TestRegisterURLsCorrectsThePublishedPort(t *testing.T) {
	svc := NewGameSessionService(NewSessions(), nil)
	svc.PeerPort = RPCS3PeerPortRemap
	svc.Sessions.Create(&Session{TypeID: 1, HostPID: 0x12345})

	body := qtypes.NewWriter().
		ListLen(1).
		String("prudp:/address=192.168.1.100;port=3658;PID=74565;RVCID=1234").
		Bytes()

	router := rmc.NewRouter()
	router.Register(svc.Service())

	if _, err := router.Dispatch(testStationContext(t), &rmc.Message{
		Protocol:  rmc.ProtoGameSession,
		MethodID:  MethodGameSessionRegisterURLs,
		IsRequest: true,
		CallID:    1,
		Body:      body,
	}); err != nil {
		t.Fatalf("Dispatch: %v", err)
	}

	session, ok := svc.Sessions.ByHost(0x12345)
	if !ok {
		t.Fatal("no session for the host")
	}
	if len(session.HostURL) != 1 {
		t.Fatalf("published %d URLs, want 1", len(session.HostURL))
	}
	if got := session.HostURL[0].Port(); got != 3659 {
		t.Errorf("published port = %d, want the corrected 3659", got)
	}
}

// The station URL parser has to survive a round trip, because a peer's URL is
// republished to other peers and must not be altered in transit.
func TestStationURLRoundTrip(t *testing.T) {
	const original = "prudp:/address=192.168.1.100;port=3658;sid=15"

	u, err := qtypes.ParseStationURL(original)
	if err != nil {
		t.Fatalf("ParseStationURL: %v", err)
	}
	if got := u.String(); got != original {
		t.Errorf("round trip = %q, want %q", got, original)
	}
	if u.Scheme != "prudp" {
		t.Errorf("scheme = %q", u.Scheme)
	}
	if u.Address() != "192.168.1.100" || u.Port() != 3658 {
		t.Errorf("address/port = %s/%d", u.Address(), u.Port())
	}
	if u.Int(qtypes.ParamSID) != 15 {
		t.Errorf("sid = %d, want 15", u.Int(qtypes.ParamSID))
	}
}

// Unknown parameters must survive, since we republish peer URLs verbatim and
// do not know every key the game uses.
func TestStationURLPreservesUnknownParams(t *testing.T) {
	const original = "prudps:/address=10.0.0.1;port=1;natm=2;natf=3;upnp=1;pmp=0;probeinit=7"

	u, err := qtypes.ParseStationURL(original)
	if err != nil {
		t.Fatal(err)
	}
	if got := u.String(); got != original {
		t.Errorf("round trip lost or reordered parameters:\n got %q\nwant %q", got, original)
	}
}

func TestRegisterExRejectsImplausibleURLCount(t *testing.T) {
	body := qtypes.NewWriter().U32(0xFFFFFFFF).Bytes()

	router := rmc.NewRouter()
	router.Register(NewSecure(NewStations()).Service())

	_, err := router.Dispatch(testStationContext(t), &rmc.Message{
		Protocol:  rmc.ProtoSecure,
		MethodID:  MethodSecureRegisterEx,
		IsRequest: true,
		Body:      body,
	})
	if err == nil {
		t.Fatal("a nonsense URL count was accepted")
	}
	if !strings.Contains(err.Error(), "implausible") {
		t.Errorf("error = %v, want it to name the implausible count", err)
	}
}

// A zero connection identifier disables NAT traversal silently, so the minting
// function has to exclude it. This cannot catch a regression by luck -- it
// would take four billion draws -- so it stands as a statement of the
// requirement rather than as a probabilistic check.
func TestConnectionIDIsNeverZero(t *testing.T) {
	for i := 0; i < 100000; i++ {
		if newConnectionID() == 0 {
			t.Fatal("minted a zero connection ID; NAT traversal would never arm")
		}
	}
}

// The public URL must correct the client's own rather than replace it: a URL
// we invent substitutes our guesses for the scheme, sid, stream and any key we
// do not recognise, all of which the peer receiving it uses verbatim.
func TestPublicStationURLCorrectsRatherThanRebuilds(t *testing.T) {
	published, err := qtypes.ParseStationURL(
		"prudp:/address=192.168.1.5;port=30000;sid=15;stream=3;type=3;RVCID=7;custom=keep")
	if err != nil {
		t.Fatal(err)
	}

	peer := &net.UDPAddr{IP: net.ParseIP("203.0.113.9"), Port: 51234}
	got := publicStationURL(peer, []*qtypes.StationURL{published})

	if got.Address() != "203.0.113.9" || got.Port() != 51234 {
		t.Errorf("address not corrected to what we observed: %s", got)
	}
	if got.Scheme != "prudp" {
		t.Errorf("scheme %q; the client's own scheme must survive", got.Scheme)
	}
	if got.Get(qtypes.ParamStream) != "3" {
		t.Errorf("stream %q; the client's stream must survive", got.Get(qtypes.ParamStream))
	}
	if got.Get(qtypes.ParamSID) != "15" {
		t.Errorf("sid %q; the client's sid must survive", got.Get(qtypes.ParamSID))
	}
	if got.Get("custom") != "keep" {
		t.Error("an unrecognised key was dropped; peers republish these verbatim")
	}
	// Amending a copy must not disturb what the client registered.
	if published.Address() != "192.168.1.5" {
		t.Error("the client's own URL was mutated")
	}
}

// A client that published nothing still needs a usable address, and above all
// a stream: with none, the virtual port resolves to stream 0, which is not a
// transport a peer can send to.
func TestPublicStationURLAlwaysCarriesAStream(t *testing.T) {
	peer := &net.UDPAddr{IP: net.ParseIP("203.0.113.9"), Port: 51234}
	got := publicStationURL(peer, nil)

	if got.Get(qtypes.ParamStream) != "3" {
		t.Errorf("stream %q; a URL with no stream resolves to stream 0", got.Get(qtypes.ParamStream))
	}
	if got.Get(qtypes.ParamType) != "3" {
		t.Errorf("type %q; want 3, public plus behind-NAT", got.Get(qtypes.ParamType))
	}
}

// The registration ticket is the only place the network account identifier is
// ever offered, and until this was wired it was decoded for the log and then
// dropped -- leaving every accounts row with a null np_account.
func TestNetworkAccountIdentifierIsRecorded(t *testing.T) {
	var got struct {
		principal uint32
		npAccount uint64
		calls     int
	}

	s := NewSecure(NewStations())
	s.LinkNPAccount = func(_ context.Context, principal uint32, npAccount uint64) error {
		got.principal, got.npAccount = principal, npAccount
		got.calls++
		return nil
	}

	ctx := &rmc.Context{Account: &rmc.Account{PID: 0x10000, Name: "comradesean"}}
	s.recordNPAccount(ctx, 0x10000, &npticket.Ticket{OnlineID: "comradesean", AccountID: 334697})

	if got.calls != 1 {
		t.Fatalf("LinkNPAccount called %d times, want once", got.calls)
	}
	if got.principal != 0x10000 || got.npAccount != 334697 {
		t.Errorf("recorded %d/%d, want 0x10000/334697", got.principal, got.npAccount)
	}
}

// A ticket naming someone else must not attach their stable identifier to this
// account: everything keyed on it afterwards would follow the mistake.
func TestAMismatchedTicketIsNotRecorded(t *testing.T) {
	calls := 0
	s := NewSecure(NewStations())
	s.LinkNPAccount = func(context.Context, uint32, uint64) error { calls++; return nil }

	ctx := &rmc.Context{Account: &rmc.Account{PID: 0x10000, Name: "comradesean"}}
	s.recordNPAccount(ctx, 0x10000, &npticket.Ticket{OnlineID: "someone-else", AccountID: 999})

	if calls != 0 {
		t.Errorf("recorded a mismatched ticket %d times, want none", calls)
	}
}

// A registration without a readable ticket -- the truncated one in the capture
// above, or none at all -- must not blow up or record a zero.
func TestNoTicketRecordsNothing(t *testing.T) {
	calls := 0
	s := NewSecure(NewStations())
	s.LinkNPAccount = func(context.Context, uint32, uint64) error { calls++; return nil }

	ctx := &rmc.Context{Account: &rmc.Account{PID: 0x10000, Name: "comradesean"}}
	s.recordNPAccount(ctx, 0x10000, nil)
	s.recordNPAccount(ctx, 0x10000, &npticket.Ticket{OnlineID: "comradesean"}) // no account id

	if calls != 0 {
		t.Errorf("recorded %d times, want none", calls)
	}
}

// A principal is held to the network account it was first seen with.
//
// This is the one attack signature checking cannot catch. Nothing is forged:
// the holder logs in under a name that is not theirs -- which Login has no way
// to refuse, since the name is unauthenticated -- and presents their own
// entirely genuine, correctly signed ticket. Only the account id in that
// ticket gives them away, and only if something compares it.
func TestAPrincipalIsHeldToItsNetworkAccount(t *testing.T) {
	const (
		pid   = uint32(0x10000)
		bound = uint64(334697)
	)

	cases := []struct {
		name    string
		mode    IdentityMode
		boundTo uint64
		ticket  *npticket.Ticket
		refused bool
	}{
		{
			name:    "the same player",
			mode:    IdentityEnforce,
			boundTo: bound,
			ticket:  &npticket.Ticket{OnlineID: "comradesean", AccountID: bound},
		},
		{
			name:    "somebody else's genuine ticket",
			mode:    IdentityEnforce,
			boundTo: bound,
			ticket:  &npticket.Ticket{OnlineID: "someone-else", AccountID: 999},
			refused: true,
		},
		{
			name:    "somebody else's genuine ticket, only logged",
			mode:    IdentityLog,
			boundTo: bound,
			ticket:  &npticket.Ticket{OnlineID: "someone-else", AccountID: 999},
		},
		{
			name:    "off does not look",
			mode:    IdentityOff,
			boundTo: bound,
			ticket:  &npticket.Ticket{OnlineID: "someone-else", AccountID: 999},
		},
		{
			// The way around the check, if it were not covered: send none.
			name:    "a bound principal with no usable ticket",
			mode:    IdentityEnforce,
			boundTo: bound,
			ticket:  nil,
			refused: true,
		},
		{
			// Trust on first use: there is nothing to hold it to yet.
			name:    "an unbound principal binds rather than refuses",
			mode:    IdentityEnforce,
			boundTo: 0,
			ticket:  &npticket.Ticket{OnlineID: "comradesean", AccountID: bound},
		},
		{
			name:    "an unbound principal with no ticket",
			mode:    IdentityEnforce,
			boundTo: 0,
			ticket:  nil,
		},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			s := NewSecure(NewStations())
			s.Identities = tc.mode
			s.NPAccountFor = func(context.Context, uint32) (uint64, error) { return tc.boundTo, nil }

			ctx := &rmc.Context{
				Account: &rmc.Account{PID: pid, Name: "comradesean"},
				Log:     slog.New(slog.NewTextHandler(io.Discard, nil)),
			}
			err := s.holdToIdentity(ctx, pid, tc.ticket)

			if tc.refused {
				var rerr rmc.Error
				if !errors.As(err, &rerr) || rerr.Code() != rmc.ErrCoreAccessDenied {
					t.Fatalf("err = %v, want access denied", err)
				}
				return
			}
			if err != nil {
				t.Fatalf("refused a registration it should have admitted: %v", err)
			}
		})
	}
}

// A lookup this server could not run is not evidence that anybody is an
// impostor, so it refuses nobody -- the same rule the Uplay presence check
// follows.
func TestAFailedIdentityLookupAdmits(t *testing.T) {
	s := NewSecure(NewStations())
	s.Identities = IdentityEnforce
	s.NPAccountFor = func(context.Context, uint32) (uint64, error) {
		return 0, errors.New("the database is unreachable")
	}

	ctx := &rmc.Context{
		Account: &rmc.Account{PID: 0x10000, Name: "comradesean"},
		Log:     slog.New(slog.NewTextHandler(io.Discard, nil)),
	}
	if err := s.holdToIdentity(ctx, 0x10000, &npticket.Ticket{AccountID: 999}); err != nil {
		t.Fatalf("a failed lookup refused a player: %v", err)
	}
}
