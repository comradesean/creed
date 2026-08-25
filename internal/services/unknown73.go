package services

import (
	"encoding/binary"

	"github.com/comradesean/acb-server/internal/rmc"
)

// Unknown73 method IDs.
const MethodUnknown73Submit = 1

// Unknown73 implements protocol 0x73, an unnamed single-player telemetry
// protocol observed during the post-login sync burst. The wire format is
// identical to AC2RomeLeaderboardProtocol.SubmitStats (0x77 method 1):
//
//	u32 missionType
//	u32 friendIDsCount (always 0 — empty qlist)
//	u32 timeInMilliseconds
//
// The client fires these calls and ignores errors, so this handler simply
// logs the decoded fields and returns success (empty body, matching
// SubmitStats which also returns nothing).
//
// See docs/findings-log.md "Protocol 0x73" for the full investigation.
type Unknown73 struct{}

// Service returns the RMC registration.
func (u *Unknown73) Service() *rmc.Service {
	return &rmc.Service{
		Protocol: rmc.ProtoUnknown73,
		Methods: map[uint32]rmc.MethodHandler{
			MethodUnknown73Submit: u.submit,
		},
		Names: map[uint32]string{
			MethodUnknown73Submit: "Submit",
		},
	}
}

// submit handles the single observed method. The request is 12 bytes:
// missionType (u32), empty qlist count (u32, always 0), timeInMilliseconds (u32).
// The response is empty (same as AC2RomeLeaderboard.SubmitStats).
func (u *Unknown73) submit(ctx *rmc.Context, msg *rmc.Message) ([]byte, error) {
	body := msg.Body
	if len(body) < 12 {
		ctx.Logger().Warn("Unknown73.Submit: short body",
			"len", len(body),
			"expected", 12,
		)
		// Return success anyway — the client ignores errors.
		return nil, nil
	}

	missionType := binary.LittleEndian.Uint32(body[0:4])
	listCount := binary.LittleEndian.Uint32(body[4:8])
	timeMs := binary.LittleEndian.Uint32(body[8:12])

	ctx.Logger().Info("Unknown73.Submit",
		"missionType", missionType,
		"listCount", listCount,
		"timeMs", timeMs,
	)

	// Empty response, same as SubmitStats.
	return nil, nil
}
