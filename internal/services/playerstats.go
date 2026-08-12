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

// The value heading a statistics container is the subject's **principal
// identifier**, not an opaque tag. The client collects every non-zero one and
// asks SonyNP.LookupSceNpIds to resolve them into PlayStation Network
// identities, so a meaningless constant sends it looking up a principal that
// does not exist.
//
// Zero is meaningful: the client skips it when gathering, so a container headed
// with zero suppresses the lookup for that player entirely.
const noPrincipal uint32 = 0

// HermesPlayerStats implements protocol 0x6C.
//
// The client reads a player's multiplayer statistics while bringing up the
// lobby: level, experience, kills and so on. Nothing is stored yet, so every
// statistic reads as zero, which is what a new account would look like anyway.
type HermesPlayerStats struct {
	// Principals resolves a player name to their principal identifier, so each
	// container can be headed with the right one. When nil, containers are
	// headed with zero, which suppresses the network identity lookup.
	Principals func(name string) (uint32, bool)
}

// principalFor returns the identifier to head a container with.
func (h *HermesPlayerStats) principalFor(ctx *rmc.Context, name string) uint32 {
	if h.Principals != nil {
		if pid, ok := h.Principals(name); ok {
			return pid
		}
	}
	if ctx.Account != nil && ctx.Account.Name == name {
		return ctx.Account.PID
	}
	return noPrincipal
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
		"peer", ctx.Peer, "players", players, "queries", len(queries))

	now := packDateTime(time.Now().UTC())

	w := qtypes.NewWriter()
	w.ListLen(len(players))
	for _, name := range players {
		w.U32(h.principalFor(ctx, name))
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
				w.U8(1)
				// The two further values are read the same way as the first.
				// Nothing distinguishes them that could be established.
				writeStatValue(w, statValue{Value: 522})
				writeStatValue(w, statValue{Value: 622})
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

// Variant type tags. The byte trailing a value says how to read it, and the
// client switches on it through a six-entry jump table. It is not a flag saying
// whether a value is present, which is what it was first taken for.
const (
	variantEmpty  = 0
	variantInt32  = 1
	variantInt64  = 2
	variantDouble = 3
	variantString = 5
)

// statValue is one reported measurement.
//
// Only Value is ever read, because we tag every value as a 32-bit integer. The
// wider fields exist because the structure is a variant: a different tag would
// have the client read the same bytes as a 64-bit integer or a double.
type statValue struct {
	Value uint32
	A, B  uint64
}

func writeStatValue(w *qtypes.Writer, v statValue) {
	w.U32(v.Value)
	w.U64(v.A)
	w.U64(v.B)
	w.String("")
	w.U8(variantInt32)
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
// figures: nothing is persisted yet, so there is nothing to report.
//
// The part names below come from the reference server's author and could not be
// confirmed. No statistic label of any kind exists in the game binary -- they
// live in the settings archive -- so which figure each part drives is not
// established, and eight are unnamed even in the reference.
func statValueFor(id, statID uint8) statValue {
	if id > maxStatID {
		return statValue{1, 2, 3}
	}

	switch id {
	case statExperienceOrTime:
		// The same part means experience on one statistic and elapsed time on
		// another, distinguished by which statistic is being read.
		if statID == 1 {
			return statValue{650000, 10, 20}
		}
		return statValue{300, 10, 20}
	case statAllTimeScore:
		return statValue{9990, 30, 50}
	case statBestSessionScore:
		return statValue{1000, 30, 50}
	case statSessionsPlayed:
		return statValue{100, 111, 7111}
	case statSessionsWon:
		return statValue{300, 111, 7111}
	case statAllTimeKills:
		return statValue{4, 111, 7111}
	case statAllTimeDeaths:
		return statValue{2, 111, 7111}
	case statBestKillDeath:
		return statValue{212, 111, 7111}
	case statAverageKills:
		return statValue{200, 111, 7111}
	case statAllTimeStunts:
		return statValue{222, 111, 7111}
	case statStunsInARow:
		return statValue{667, 111, 7111}
	case statMaxStunsInARow:
		return statValue{668, 111, 7111}
	case statMaxKillStreak:
		return statValue{669, 111, 7111}
	case statChasesWon:
		return statValue{322, 111, 7111}
	case statChasesTriggered:
		return statValue{333, 111, 7111}
	case statEscapesWon:
		return statValue{24, 10, 90}
	case statEscapesTriggered:
		return statValue{23, 111, 7111}
	case statUnknown6, statKillScore:
		return statValue{26, 48, 26}
	default:
		return statValue{26, 48, 26}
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
