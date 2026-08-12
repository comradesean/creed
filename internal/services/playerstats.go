package services

import (
	"fmt"
	"time"

	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

// HermesPlayerStats method IDs.
const (
	MethodSendPlayerStats = 2
	MethodReadPlayerStats = 3
)

// DefaultContainerTag is the value the reference server places at the head of
// every statistics container, taken from recorded traffic.
//
// It is not a constant to be reproduced. The client passes it straight back to
// protocol 0x53, so it behaves as a handle the server mints and is later asked
// to resolve. Making it configurable is what establishes that: send a
// distinctive value and see whether the follow-up call carries it.
const DefaultContainerTag uint32 = 0x2E5FF0

// HermesPlayerStats implements protocol 0x6C.
//
// The client reads a player's multiplayer statistics while bringing up the
// lobby: level, experience, kills and so on. Nothing is stored yet, so every
// statistic reads as zero, which is what a new account would look like anyway.
type HermesPlayerStats struct {
	// ContainerTag heads each statistics container. Zero selects the default.
	ContainerTag uint32
}

// tag returns the container tag to send.
func (h *HermesPlayerStats) tag() uint32 {
	if h.ContainerTag != 0 {
		return h.ContainerTag
	}
	return DefaultContainerTag
}

// Service returns the RMC registration.
func (h *HermesPlayerStats) Service() *rmc.Service {
	return &rmc.Service{
		Protocol: rmc.ProtoHermesPlayerStats,
		Methods: map[uint32]rmc.MethodHandler{
			MethodReadPlayerStats: h.readPlayerStats,
			MethodSendPlayerStats: h.sendPlayerStats,
		},
		Names: map[uint32]string{
			MethodReadPlayerStats: "ReadPlayerStats",
			MethodSendPlayerStats: "SendPlayerStats",
		},
	}
}

// statQuery asks for one statistic and the parts of it the client wants.
type statQuery struct {
	StatID  uint32
	InfoIDs []uint32
}

// readPlayerStats handles
// ReadPlayerStats(qlist<StatQuery> queries, qlist<string> players).
//
// The reply must mirror the shape of the request: one container per player,
// holding one entry per query, holding one entry per requested part. Answering
// with fewer leaves the client reading past the end of what it was given.
func (h *HermesPlayerStats) readPlayerStats(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	r := qtypes.NewReader(req.Body)

	queryCount, err := r.ListLen()
	if err != nil {
		return nil, fmt.Errorf("reading query count: %w", err)
	}
	if queryCount < 0 || queryCount > 256 {
		return nil, fmt.Errorf("implausible query count %d", queryCount)
	}

	queries := make([]statQuery, 0, queryCount)
	for i := 0; i < queryCount; i++ {
		var q statQuery
		if q.StatID, err = r.U32(); err != nil {
			return nil, fmt.Errorf("reading query %d: %w", i, err)
		}
		infoCount, err := r.ListLen()
		if err != nil {
			return nil, fmt.Errorf("reading query %d parts: %w", i, err)
		}
		if infoCount < 0 || infoCount > 256 {
			return nil, fmt.Errorf("implausible part count %d in query %d", infoCount, i)
		}
		for j := 0; j < infoCount; j++ {
			id, err := r.U32()
			if err != nil {
				return nil, fmt.Errorf("reading query %d part %d: %w", i, j, err)
			}
			q.InfoIDs = append(q.InfoIDs, id)
		}
		queries = append(queries, q)
	}

	playerCount, err := r.ListLen()
	if err != nil {
		return nil, fmt.Errorf("reading player count: %w", err)
	}
	if playerCount < 0 || playerCount > 64 {
		return nil, fmt.Errorf("implausible player count %d", playerCount)
	}

	players := make([]string, 0, playerCount)
	for i := 0; i < playerCount; i++ {
		name, err := r.String()
		if err != nil {
			return nil, fmt.Errorf("reading player %d: %w", i, err)
		}
		players = append(players, name)
	}

	// A request naming nobody is asking about the caller.
	if len(players) == 0 {
		name := "Player"
		if ctx.Account != nil && ctx.Account.Name != "" {
			name = ctx.Account.Name
		}
		players = append(players, name)
	}

	ctx.Logger().Info("player statistics read",
		"peer", ctx.Peer, "players", players, "queries", len(queries),
		"containerTag", fmt.Sprintf("%#x", h.tag()))

	now := packDateTime(time.Now().UTC())

	w := qtypes.NewWriter()
	w.ListLen(len(players))
	for _, name := range players {
		w.U32(h.tag())
		w.String(name)

		w.ListLen(len(queries))
		for _, q := range queries {
			w.U32(q.StatID)
			w.U32(0)
			w.U32(0)

			w.ListLen(len(q.InfoIDs))
			for _, id := range q.InfoIDs {
				w.U8(uint8(id))
				writeStatValue(w, statValueFor(uint8(id), uint8(q.StatID)))
				// A one here marks the value as present. Writing zero appears
				// to read as "this player has no statistics", and the client
				// responds by restarting the whole lobby load.
				w.U8(1)
				writeStatValue(w, statValue{522, 722, 28, 1})
				writeStatValue(w, statValue{622, 22, 25, 1})
			}
			w.U64(now)
		}
	}
	return w.Bytes(), nil
}

// sendPlayerStats accepts statistics from the client and discards them.
//
// Nothing persists them yet. Accepting the call is still worthwhile: refusing
// it would make the client treat the end of a match as a failure.
func (h *HermesPlayerStats) sendPlayerStats(ctx *rmc.Context, _ *rmc.Message) ([]byte, error) {
	ctx.Logger().Info("player statistics submitted and discarded", "peer", ctx.Peer)
	return nil, nil
}

// statValue is one reported measurement.
type statValue struct {
	Value uint32
	A, B  uint64
	Flag  uint8
}

func writeStatValue(w *qtypes.Writer, v statValue) {
	w.U32(v.Value)
	w.U64(v.A)
	w.U64(v.B)
	w.String("")
	w.U8(v.Flag)
}

// Identifiers for the parts of a statistic the client asks for. The names come
// from the reference server, which recovered them by observing which figure
// each one moved in the game's own display.
const (
	statExperienceOrTime = 1
	statAllTimeScore     = 2
	statBestSessionScore = 4
	statSessionsPlayed   = 5
	statUnknown6         = 6
	statSessionsWon      = 9
	statKillScore        = 11
	statAllTimeKills     = 13
	statAllTimeDeaths    = 14
	statBestKillDeath    = 15
	statAverageKills     = 16
	statAllTimeStunts    = 17
	statStunsInARow      = 18
	statMaxStunsInARow   = 19
	statMaxKillStreak    = 20
	statChasesWon        = 23
	statChasesTriggered  = 24
	statEscapesWon       = 26
	statEscapesTriggered = 27

	maxStatID = 28
)

// statValueFor returns what to report for one part of a statistic.
//
// These are placeholders taken from the reference server rather than real
// figures: nothing is persisted yet, so there is nothing to report. They are
// non-zero deliberately, because a player whose statistics are all zero appears
// to be treated as having none at all.
func statValueFor(id, statID uint8) statValue {
	if id > maxStatID {
		return statValue{1, 2, 3, 1}
	}

	switch id {
	case statExperienceOrTime:
		// The same part means experience on one statistic and elapsed time on
		// another, distinguished by which statistic is being read.
		if statID == 1 {
			return statValue{650000, 10, 20, 1}
		}
		return statValue{300, 10, 20, 1}
	case statAllTimeScore:
		return statValue{9990, 30, 50, 1}
	case statBestSessionScore:
		return statValue{1000, 30, 50, 1}
	case statSessionsPlayed:
		return statValue{100, 111, 7111, 1}
	case statSessionsWon:
		return statValue{300, 111, 7111, 1}
	case statAllTimeKills:
		return statValue{4, 111, 7111, 1}
	case statAllTimeDeaths:
		return statValue{2, 111, 7111, 1}
	case statBestKillDeath:
		return statValue{212, 111, 7111, 1}
	case statAverageKills:
		return statValue{200, 111, 7111, 1}
	case statAllTimeStunts:
		return statValue{222, 111, 7111, 1}
	case statStunsInARow:
		return statValue{667, 111, 7111, 1}
	case statMaxStunsInARow:
		return statValue{668, 111, 7111, 1}
	case statMaxKillStreak:
		return statValue{669, 111, 7111, 1}
	case statChasesWon:
		return statValue{322, 111, 7111, 1}
	case statChasesTriggered:
		return statValue{333, 111, 7111, 1}
	case statEscapesWon:
		return statValue{24, 10, 90, 1}
	case statEscapesTriggered:
		return statValue{23, 111, 7111, 1}
	case statUnknown6, statKillScore:
		return statValue{26, 48, 26, 1}
	default:
		return statValue{26, 48, 26, 0}
	}
}

// packDateTime encodes a time the way Quazal does: a single 64-bit value with
// the fields bit-packed rather than an epoch offset.
func packDateTime(t time.Time) uint64 {
	return uint64(t.Second()) |
		uint64(t.Minute())<<6 |
		uint64(t.Hour())<<12 |
		uint64(t.Day())<<17 |
		uint64(int(t.Month()))<<22 |
		uint64(t.Year())<<26
}
