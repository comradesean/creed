package services

import (
	"context"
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

	// Stats reads what a principal has recorded, keyed by statistic and part.
	// When nil, or when a player has no row for a part, that part is reported
	// as zero -- which is what a new account genuinely looks like.
	Stats func(ctx context.Context, principal uint32) (map[uint32]map[uint8]uint32, error)

	// Record persists what the client submits at the end of a match.
	Record func(ctx context.Context, principal uint32, stats []RecordedStat) error
}

// RecordedStat is one measurement the client submitted.
type RecordedStat struct {
	Stat  uint32
	Part  uint8
	Value uint32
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
		principal := h.principalFor(ctx, name)

		// What this player has actually recorded. A player with nothing
		// recorded reports zeroes, which is what a new account is; the reply
		// still has to mirror the request's shape either way.
		var recorded map[uint32]map[uint8]uint32
		if h.Stats != nil && principal != noPrincipal {
			var err error
			if recorded, err = h.Stats(ctx.Context(), principal); err != nil {
				ctx.Logger().Error("could not read statistics; reporting zeroes",
					"principal", principal, "err", err)
			}
		}

		w.U32(principal)
		w.String(name)

		w.ListLen(len(queries))
		for _, q := range queries {
			w.U32(q.StatID)

			// A leaderboard ordinal: the 1-based rank of the first row in the
			// page being returned. Read by the accessor at 0x13cd1ac, whose
			// callers are all in the leaderboard UI, where it is the base for
			// the row numbering and the paging arithmetic.
			//
			// ReadPlayerStats itself never calls that accessor, so zero is
			// correct here -- there is no page and no rank. It would be wrong
			// for the leaderboard methods, which we do not implement: zero
			// there collapses the paging maths.
			w.U32(0)

			// A float, not an integer: the client loads it with lfs at
			// 0x13d316c. It is stored to a stack slot and never read again,
			// and the 152-byte runtime record it feeds has no float member to
			// hold it. Zero is a valid 0.0f and nothing consumes it.
			w.Float(0)

			w.ListLen(len(q.InfoIDs))
			for _, id := range q.InfoIDs {
				w.I8(int8(id))
				writeStatValue(w, statValue{Value: recorded[q.StatID][uint8(id)]})

				// A signed byte with no consumer on the receive path. The
				// client sign-extends it into the part record at +0x18 and
				// nothing ever reads that offset. When the client submits
				// statistics of its own it writes 2 here, so 2 is what it
				// considers normal; the value is inert either way.
				w.I8(2)

				// Two further values, decoded into the part record at +0x20
				// and +0x30 and never read. Every one of the 114 variant-getter
				// call sites in the binary reads +8, the first value; none
				// reads either of these. The client's own submission type is
				// the same structure with this pair absent, so they are a
				// server-to-client extension nothing consumes.
				writeStatValue(w, statValue{})
				writeStatValue(w, statValue{})
			}

			// A Quazal DateTime, bit-packed. The client decodes it and copies
			// it to a stack temporary that is never read; the runtime record
			// has no field for it. Sent because the structure requires it.
			w.U64(now)
		}
	}
	return w.Bytes(), nil
}

// sendPlayerStats accepts statistics from the client and discards them.
//
// Nothing persists them yet. Accepting the call is still worthwhile: refusing
// it would make the client treat the end of a match as a failure.
func (h *HermesPlayerStats) sendPlayerStats(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	// The submission's layout is not established. The client's own send type is
	// the read structure with the trailing pair of values absent -- 32 bytes of
	// {id, variant, int32} per part -- but that was read from the runtime
	// record, not from a decoder, and no capture of a real submission has been
	// examined.
	//
	// So the body is logged rather than guessed at. Inventing a parse here
	// would persist whatever the guess produced and make the mistake permanent,
	// which is worse than persisting nothing. Accepting the call still matters:
	// refusing it makes the client treat the end of a match as a failure.
	if h.Record == nil {
		ctx.Logger().Info("player statistics submitted; nothing persists them yet",
			"bytes", len(req.Body))
		return nil, nil
	}

	ctx.Logger().Info("player statistics submitted; the layout is not established, so they are recorded nowhere",
		"bytes", len(req.Body), "body", fmt.Sprintf("%x", req.Body),
		"next", "establish the request layout from this body and a capture, then parse it here")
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

// The parts of a statistic the client asks for.
//
// The identifier SET and its ordering are established from the binary, from
// both directions independently. Reading, 0x24fab0 makes 24 consecutive
// FindPart calls filling a 100-byte struct; writing, 0x23caa0 walks the same
// struct submitting each field with the matching identifier. Both agree:
//
//	valid identifiers are 1-5 and 9-28
//	slot = id-1 for id <= 5, and id-4 for id >= 9
//
// So **6, 7 and 8 do not exist** -- the game neither requests nor submits them,
// and the previous statUnknown6 constant was a phantom. Identifier 21 is the
// opposite case: the client submits it, and allocates a slot for it, but never
// reads it back.
//
// The NAMES are a different matter and remain unconfirmed. They come from the
// reference server's author, who inferred them by watching which figure each
// one moved. No statistic label of any kind exists in this binary: the only
// strings the statistics code touches are assertion paths and one error
// message, and the UI path is entirely index-driven, copying 100 bytes into a
// widget struct. That absence corroborates the belief that labels live in the
// settings archive rather than the executable, but it also means nothing here
// can confirm which figure a given identifier drives.
const (
	statExperienceOrTime = 1
	statAllTimeScore     = 2
	statBestSessionScore = 4
	statSessionsPlayed   = 5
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

	// maxStatID is the highest identifier the game uses. Anything above it is
	// answered with a filler value rather than refused, since the reply has to
	// mirror the request's shape whatever the client asked for.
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
	case statKillScore:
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
