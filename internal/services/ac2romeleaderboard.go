package services

import (
	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

// AC2RomeLeaderboard method IDs, in DDL declaration order (see
// docs/ddl/EBOOT.ddl.md's AC2RomeLeaderboardProtocol section).
const (
	MethodAC2RomeSubmitStats        = 1
	MethodAC2RomeGetFriendScores    = 2
	MethodAC2RomeGetPlayerRanks     = 3
	MethodAC2RomeGetRanksCount      = 4
	MethodAC2RomeGetRanks           = 5
	MethodAC2RomeGetRanksNearPlayer = 6
)

// AC2RomeLeaderboard implements protocol 0x73, the single-player leaderboard
// service. Only SubmitStats has ever been observed on the wire; the five
// reading methods are declared above so an unexpected call names itself in the
// UNIMPLEMENTED log instead of appearing as a bare method number.
type AC2RomeLeaderboard struct{}

// Service returns the RMC registration.
func (l *AC2RomeLeaderboard) Service() *rmc.Service {
	return &rmc.Service{
		Protocol: rmc.ProtoAC2RomeLeaderboard,
		Methods: map[uint32]rmc.MethodHandler{
			MethodAC2RomeSubmitStats: l.submitStats,
		},
		Names: map[uint32]string{
			MethodAC2RomeSubmitStats:        "SubmitStats",
			MethodAC2RomeGetFriendScores:    "GetFriendScores",
			MethodAC2RomeGetPlayerRanks:     "GetPlayerRanks",
			MethodAC2RomeGetRanksCount:      "GetRanksCount",
			MethodAC2RomeGetRanks:           "GetRanks",
			MethodAC2RomeGetRanksNearPlayer: "GetRanksNearPlayer",
		},
	}
}

// submitStats records one leaderboard result.
//
// The DDL request is `uint32 missionType, qlist<uint32> friendIDs, uint32
// timeInMilliseconds`, and every captured body is the 12 bytes that shape
// produces with an empty friend list: the list serialises as its count alone,
// a zero u32. **The DDL declares no return value at all**, which is why the
// client neither reads a reply nor minds that this server used to refuse the
// call outright -- it fires and moves on.
//
// Nothing is persisted yet. The scores would only ever be read back by the
// five GetRanks* methods, which this build has never been seen to call, so
// storing them would be writing to a table with no reader. The decoded fields
// are logged instead, because what missionType indexes is still open: the
// observed values fall into two disjoint bands (7-31 with times of 2.3-9.2 s,
// and 103-107 with times of 35-792 ms), and the mapping from those numbers to
// named content lives in the game's own data -- VRMissionLeaderboard is a
// replication class (name hash 0xF192ABA2, registry entry at 0x222c7a0), so
// its instances are authored in the forge archives, not in the executable.
func (l *AC2RomeLeaderboard) submitStats(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	missionType, friends, timeMS, err := decodeSubmitStats(req.Body)
	if err != nil {
		// Still answered as success: the client reads no reply either way,
		// and a body we cannot decode is our problem, not its error.
		ctx.Logger().Warn("leaderboard submission did not decode",
			"peer", ctx.Peer, "bytes", len(req.Body), "err", err)
		return nil, nil
	}

	ctx.Logger().Info("leaderboard submission",
		"peer", ctx.Peer,
		"missionType", missionType,
		"friends", friends,
		"timeMS", timeMS,
		"stored", false)

	return nil, nil
}

// decodeSubmitStats reads the three fields of a SubmitStats request. The
// friend list is returned as its length alone: every captured call sends it
// empty, and the identifiers would only matter to the reading methods this
// build never calls.
func decodeSubmitStats(body []byte) (missionType, friends, timeMS uint32, err error) {
	r := qtypes.NewReader(body)
	if missionType, err = r.U32(); err != nil {
		return 0, 0, 0, err
	}
	if friends, err = r.U32(); err != nil {
		return 0, 0, 0, err
	}
	if timeMS, err = r.U32(); err != nil {
		return 0, 0, 0, err
	}
	return missionType, friends, timeMS, nil
}
