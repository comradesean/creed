package services

import (
	"encoding/hex"
	"testing"

	"github.com/comradesean/acb-server/internal/rmc"
)

// The bodies below are the first and last calls of the burst captured in
// runtime/logs/acbserver-20260813-211956.log, copied verbatim. They pin the
// decode to real bytes: read big-endian, the first would be mission
// 117440512, and the two-band structure the log actually shows -- low mission
// numbers with multi-second times, high ones with sub-second times -- would
// disappear into noise.
func TestSubmitStatsDecodesCapturedBodies(t *testing.T) {
	cases := []struct {
		body        string
		missionType uint32
		friends     uint32
		timeMS      uint32
	}{
		{"0700000000000000071c0000", 7, 0, 7175},
		{"1f000000000000006c0f0000", 31, 0, 3948},
		{"67000000000000002a000000", 103, 0, 42},
		{"6b0000000000000009030000", 107, 0, 777},
	}

	for _, c := range cases {
		body, err := hex.DecodeString(c.body)
		if err != nil {
			t.Fatalf("decode %s: %v", c.body, err)
		}

		mission, friends, timeMS, err := decodeSubmitStats(body)
		if err != nil {
			t.Fatalf("%s: %v", c.body, err)
		}
		if mission != c.missionType || friends != c.friends || timeMS != c.timeMS {
			t.Errorf("%s: got mission=%d friends=%d timeMS=%d, want %d/%d/%d",
				c.body, mission, friends, timeMS, c.missionType, c.friends, c.timeMS)
		}
	}
}

// The DDL declares no return value for SubmitStats, so a reply body would be
// wrong -- and the client's willingness to ignore this call's outcome
// entirely is what that declaration predicts.
func TestSubmitStatsAnswersWithNoBody(t *testing.T) {
	body, err := hex.DecodeString("0700000000000000071c0000")
	if err != nil {
		t.Fatal(err)
	}

	router := rmc.NewRouter()
	router.Register((&AC2RomeLeaderboard{}).Service())

	out, err := router.Dispatch(&rmc.Context{}, &rmc.Message{
		Protocol:  rmc.ProtoAC2RomeLeaderboard,
		MethodID:  MethodAC2RomeSubmitStats,
		IsRequest: true,
		CallID:    1,
		Body:      body,
	})
	if err != nil {
		t.Fatalf("Dispatch: %v", err)
	}
	if len(out) != 0 {
		t.Errorf("replied with %d bytes, want none", len(out))
	}
}

// The protocol id is the whole finding: this build registers
// AC2RomeLeaderboardProtocol as 115, not the 119 the PC community server uses.
func TestAC2RomeLeaderboardIsProtocol73(t *testing.T) {
	if got := rmc.ProtoAC2RomeLeaderboard; got != 0x73 {
		t.Errorf("AC2RomeLeaderboard = %#x, want 0x73", uint16(got))
	}
	if got := rmc.ProtoAC2RomeLeaderboard.String(); got != "AC2RomeLeaderboard" {
		t.Errorf("name = %q", got)
	}
}
