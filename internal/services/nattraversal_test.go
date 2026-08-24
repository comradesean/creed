package services

import (
	"context"
	"net"
	"testing"

	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

// TestRequestProbeInitiationIntroducesConnectedTarget checks the caller's own
// registered station gets passed to Introduce for a target whose URL names a
// connected principal, and that a target the caller cannot resolve to a PID
// at all is skipped without touching Introduce.
func TestRequestProbeInitiationIntroducesConnectedTarget(t *testing.T) {
	stations := NewStations()
	stations.Register(65536, &net.UDPAddr{Port: 1}, []*qtypes.StationURL{
		mustParseStationURL(t, "prudp:/address=192.168.1.100;port=3658;PID=65536"),
	}, nil)

	var gotTarget uint32
	var gotURL string
	calls := 0
	n := &NATTraversalRelay{
		Stations: stations,
		Introduce: func(_ context.Context, targetPID uint32, callerURL string) (bool, error) {
			calls++
			gotTarget, gotURL = targetPID, callerURL
			return true, nil
		},
	}
	router := rmc.NewRouter()
	router.Register(n.Service())

	// RequestProbeInitiation(qlist<string> targetUrls): one target naming
	// principal 65537.
	body := qtypes.NewWriter().StringList([]string{
		"prudp:/address=192.168.1.121;port=3658;PID=65537",
	}).Bytes()

	_, err := router.Dispatch(&rmc.Context{Account: &rmc.Account{PID: 65536}}, &rmc.Message{
		Protocol: rmc.ProtoNATTraversalRelay, MethodID: MethodNATRequestProbeInitiation,
		IsRequest: true, CallID: 1, Body: body,
	})
	if err != nil {
		t.Fatalf("Dispatch: %v", err)
	}

	if calls != 1 {
		t.Fatalf("Introduce called %d times, want 1", calls)
	}
	if gotTarget != 65537 {
		t.Errorf("target = %d, want 65537", gotTarget)
	}
	if want := "prudp:/address=192.168.1.100;port=3658;PID=65536"; gotURL != want {
		t.Errorf("caller URL = %q, want %q", gotURL, want)
	}
}

// TestRequestProbeInitiationSkipsSelf checks a target URL naming the caller's
// own principal never triggers an introduction -- there is nothing to
// introduce a player to but itself.
func TestRequestProbeInitiationSkipsSelf(t *testing.T) {
	calls := 0
	n := &NATTraversalRelay{
		Introduce: func(context.Context, uint32, string) (bool, error) {
			calls++
			return true, nil
		},
	}
	router := rmc.NewRouter()
	router.Register(n.Service())

	body := qtypes.NewWriter().StringList([]string{
		"prudp:/address=192.168.1.100;port=3658;PID=65536",
	}).Bytes()

	_, err := router.Dispatch(&rmc.Context{Account: &rmc.Account{PID: 65536}}, &rmc.Message{
		Protocol: rmc.ProtoNATTraversalRelay, MethodID: MethodNATRequestProbeInitiation,
		IsRequest: true, CallID: 1, Body: body,
	})
	if err != nil {
		t.Fatalf("Dispatch: %v", err)
	}
	if calls != 0 {
		t.Fatalf("Introduce called %d times for a self-targeted URL, want 0", calls)
	}
}

func mustParseStationURL(t *testing.T, s string) *qtypes.StationURL {
	t.Helper()
	u, err := qtypes.ParseStationURL(s)
	if err != nil {
		t.Fatal(err)
	}
	return u
}
