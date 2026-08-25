package services

import (
	"context"

	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

// SinglePlayerStats method IDs.
const MethodSinglePlayerStatsWrite = 1

// SPStat is one entry of a WritePlayerStats report, matching the DDL's
// Statistic structure field for field.
type SPStat struct {
	Property    int8
	ValueInt    int32
	ValueString string
	ValueFloat  float32
	TypeValue   int8
	WritePolicy int8
}

// SinglePlayerStats implements protocol 0x65.
//
// This is `PlayerStatisticsProtocol` as the **single-player** build registers
// it. The multiplayer binary registers a protocol of the same class name as
// 0x6C, which this server answers separately as HermesPlayerStats -- but the
// two are not interchangeable: EBOOT.elf's embedded DDL declares exactly one
// method here, and its dispatcher agrees, comparing the method id against
// 0x8001 and erroring on anything else (0x333e54). HermesPlayerStats has six.
// Same name, same class, different interface per build.
type SinglePlayerStats struct {
	// Record persists one report. When nil the report is logged and dropped,
	// which is what a server without a player database does with everything.
	Record func(ctx context.Context, principal uint32, board int32, stats []SPStat) error
}

// Service returns the RMC registration.
func (s *SinglePlayerStats) Service() *rmc.Service {
	return &rmc.Service{
		Protocol: rmc.ProtoSinglePlayerStats,
		Methods: map[uint32]rmc.MethodHandler{
			MethodSinglePlayerStatsWrite: s.writePlayerStats,
		},
		Names: map[uint32]string{
			MethodSinglePlayerStatsWrite: "WritePlayerStats",
		},
	}
}

// writePlayerStats records the single-player progress report.
//
// The DDL declares no return value, so the client reads no reply and a storage
// failure is logged rather than returned -- an RMC error would reach nobody.
//
// Unlike the leaderboard submissions, this request carries an explicit `pid`.
// It is not what the row is filed under: the session says who is calling, and a
// request that names someone else is a thing worth seeing rather than obeying.
func (s *SinglePlayerStats) writePlayerStats(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	board, claimed, stats, err := decodeWritePlayerStats(req.Body)
	if err != nil {
		ctx.Logger().Warn("single-player stats did not decode",
			"peer", ctx.Peer, "bytes", len(req.Body), "err", err)
		return nil, nil
	}

	principal := uint32(0)
	if ctx.Account != nil {
		principal = ctx.Account.PID
	}
	if claimed != 0 && principal != 0 && claimed != principal {
		ctx.Logger().Warn("single-player stats name a different player than the session",
			"peer", ctx.Peer, "session", principal, "claimed", claimed,
			"note", "filed under the session")
	}

	stored := false
	if s.Record != nil && principal != 0 {
		if err := s.Record(ctx.Context(), principal, board, stats); err != nil {
			ctx.Logger().Error("could not store single-player stats",
				"peer", ctx.Peer, "principal", principal, "board", board, "err", err)
		} else {
			stored = true
		}
	}

	ctx.Logger().Info("single-player stats written",
		"peer", ctx.Peer, "principal", principal, "board", board,
		"properties", len(stats), "stored", stored)

	return nil, nil
}

// decodeWritePlayerStats reads WritePlayerStats(int32 boardId, uint32 pid,
// std_list<Statistic> playerStats).
//
// Each Statistic is fourteen bytes: int8 propertyId, int32 valueInt, string
// valueString, float valueFloat, int8 typeValue, int8 writePolicy -- flat, with
// no structure header, the same shape the other Hermes bodies use.
func decodeWritePlayerStats(body []byte) (board int32, pid uint32, stats []SPStat, err error) {
	r := qtypes.NewReader(body)

	rawBoard, err := r.U32()
	if err != nil {
		return 0, 0, nil, err
	}
	board = int32(rawBoard)

	if pid, err = r.U32(); err != nil {
		return 0, 0, nil, err
	}

	n, err := r.ListLen()
	if err != nil {
		return 0, 0, nil, err
	}

	stats = make([]SPStat, 0, n)
	for i := 0; i < n; i++ {
		var st SPStat

		property, err := r.U8()
		if err != nil {
			return 0, 0, nil, err
		}
		st.Property = int8(property)

		value, err := r.U32()
		if err != nil {
			return 0, 0, nil, err
		}
		st.ValueInt = int32(value)

		if st.ValueString, err = r.String(); err != nil {
			return 0, 0, nil, err
		}
		if st.ValueFloat, err = r.Float(); err != nil {
			return 0, 0, nil, err
		}

		typeValue, err := r.U8()
		if err != nil {
			return 0, 0, nil, err
		}
		st.TypeValue = int8(typeValue)

		policy, err := r.U8()
		if err != nil {
			return 0, 0, nil, err
		}
		st.WritePolicy = int8(policy)

		stats = append(stats, st)
	}
	return board, pid, stats, nil
}
