package services

import (
	"context"
	"encoding/hex"
	"os"
	"strings"
	"testing"

	"github.com/comradesean/acb-server/internal/rmc"
)

// capturedWritePlayerStats is a real WritePlayerStats body, taken verbatim from
// runtime/logs. It is the whole request, so decoding it with nothing left over
// is the test that the Statistic layout is right -- a wrong field width would
// still parse but would not land on the end.
func capturedWritePlayerStats(t *testing.T) []byte {
	t.Helper()
	raw, err := os.ReadFile("testdata/writeplayerstats.hex")
	if err != nil {
		t.Fatalf("reading the captured body: %v", err)
	}
	body, err := hex.DecodeString(strings.TrimSpace(string(raw)))
	if err != nil {
		t.Fatalf("decoding the captured body: %v", err)
	}
	return body
}

func TestWritePlayerStatsDecodesTheCapturedBody(t *testing.T) {
	body := capturedWritePlayerStats(t)

	board, pid, stats, err := decodeWritePlayerStats(body)
	if err != nil {
		t.Fatalf("decode: %v", err)
	}

	if board != 1 {
		t.Errorf("board = %d, want 1", board)
	}
	// The request names the caller: this capture is playerseven, principal
	// 65536, which is what the session carried on the same connection.
	if pid != 0x10000 {
		t.Errorf("pid = %#x, want 0x10000", pid)
	}
	if len(stats) != 0x48 {
		t.Fatalf("got %d properties, want 72", len(stats))
	}

	// The layout is proven by arithmetic, not just by parsing: a 12-byte
	// header and 72 entries of exactly 14 bytes account for every byte of the
	// captured request. A wrong field width would still decode 72 entries and
	// would not land here.
	if want := 12 + 0x48*14; len(body) != want {
		t.Errorf("captured body is %d bytes; the layout accounts for %d", len(body), want)
	}

	// Properties are numbered from 1 and contiguous, which is what makes the
	// 14-byte stride readable at all.
	for i, st := range stats {
		if int(st.Property) != i+1 {
			t.Fatalf("property %d of the list is numbered %d", i, st.Property)
		}
	}

	// Property 3 is the one that carries a float rather than an integer, and
	// is the reason every value field is kept rather than just valueInt.
	third := stats[2]
	if third.ValueInt != 0 {
		t.Errorf("property 3 valueInt = %d, want 0", third.ValueInt)
	}
	if third.ValueFloat < 0.111 || third.ValueFloat > 0.112 {
		t.Errorf("property 3 valueFloat = %v, want about 0.1113", third.ValueFloat)
	}

	// Property 30 carries an integer, on the same board, in the same call.
	if got := stats[29]; got.ValueInt != 2 {
		t.Errorf("property 30 valueInt = %d, want 2", got.ValueInt)
	}

	// Nothing has ever been seen in the string field.
	for _, st := range stats {
		if st.ValueString != "" {
			t.Errorf("property %d carried a string %q", st.Property, st.ValueString)
		}
	}
}

// A short body must not take the server down, and must still answer -- the
// client reads no reply either way.
func TestWritePlayerStatsSurvivesAShortBody(t *testing.T) {
	s := &SinglePlayerStats{}
	router := rmc.NewRouter()
	router.Register(s.Service())

	out, err := router.Dispatch(&rmc.Context{Account: &rmc.Account{PID: 0x10000}}, &rmc.Message{
		Protocol: rmc.ProtoSinglePlayerStats, MethodID: MethodSinglePlayerStatsWrite,
		IsRequest: true, CallID: 1, Body: []byte{1, 2, 3},
	})
	if err != nil {
		t.Fatalf("Dispatch: %v", err)
	}
	if len(out) != 0 {
		t.Errorf("replied with %d bytes, want none", len(out))
	}
}

// The report is filed under the session, and the DDL declares no return value.
func TestWritePlayerStatsIsFiledUnderTheSession(t *testing.T) {
	var got struct {
		principal uint32
		board     int32
		count     int
		calls     int
	}
	s := &SinglePlayerStats{
		Record: func(_ context.Context, principal uint32, board int32, stats []SPStat) error {
			got.principal, got.board, got.count = principal, board, len(stats)
			got.calls++
			return nil
		},
	}

	router := rmc.NewRouter()
	router.Register(s.Service())
	out, err := router.Dispatch(&rmc.Context{Account: &rmc.Account{PID: 0x10000}}, &rmc.Message{
		Protocol: rmc.ProtoSinglePlayerStats, MethodID: MethodSinglePlayerStatsWrite,
		IsRequest: true, CallID: 1, Body: capturedWritePlayerStats(t),
	})
	if err != nil {
		t.Fatalf("Dispatch: %v", err)
	}
	if len(out) != 0 {
		t.Errorf("replied with %d bytes, want none", len(out))
	}
	if got.calls != 1 || got.principal != 0x10000 || got.board != 1 || got.count != 0x48 {
		t.Errorf("recorded %+v, want one call for 0x10000 board 1 with 72 properties", got)
	}
}

// 0x65 is the single-player build's PlayerStatistics and declares one method;
// 0x6C is the multiplayer build's, and declares six. Same class name, different
// interface -- so they must not be wired to each other.
func TestSinglePlayerStatsDeclaresOneMethod(t *testing.T) {
	svc := (&SinglePlayerStats{}).Service()
	if svc.Protocol != rmc.ProtoSinglePlayerStats {
		t.Errorf("protocol = %#x, want 0x65", uint16(svc.Protocol))
	}
	if len(svc.Methods) != 1 {
		t.Errorf("%d methods registered, want 1", len(svc.Methods))
	}
}
