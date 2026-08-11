package services

import (
	"encoding/hex"
	"net"
	"strings"
	"testing"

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
	router := rmc.NewRouter()
	router.Register(NewSecure(stations).Service())

	ctx := testStationContext(t)
	req := &rmc.Message{
		Protocol:  rmc.ProtoSecure,
		MethodID:  MethodRegisterEx,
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
	if got := station.URLs[0].Port(); got != 3658 {
		t.Errorf("recorded URL port = %d, want 3658", got)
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
		MethodID:  MethodRegisterEx,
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
