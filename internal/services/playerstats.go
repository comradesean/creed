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

	// Probe reports each part as its own identifier instead of the stored
	// value, so that reading a number off a screen names the part that carries
	// it.
	//
	// This is the only way to learn what these figures mean. The binary holds
	// no statistic label of any kind -- the labels come from the settings
	// archive as numeric localisation identifiers -- and the PC reference
	// server calls every one of them UnkInt, UnkLong1, UnkByte. So the client's
	// own display is the sole remaining source, and this makes it legible:
	// whatever shows 13 on screen is part 13.
	//
	// Statistic 1 part 1 is offset by a thousand, because otherwise it and part
	// 1 of the other boards both read as 1 and could not be told apart.
	Probe bool
}

// probeValue is what a part reports when probing.
func probeValue(stat uint32, part uint8) uint32 {
	if stat == 1 {
		return 1000 + uint32(part)
	}
	return uint32(part)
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
		"peer", ctx.Peer, "players", players, "queries", len(queries), "probe", h.Probe)

	if h.Probe {
		for _, q := range queries {
			ctx.Logger().Info("probing a statistic; each part reports its own identifier",
				"statistic", q.StatID, "parts", q.InfoIDs,
				"read", "whatever the game shows as N is part N; statistic 1 reports 1000+N")
		}
	}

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

				value := recorded[q.StatID][uint8(id)]
				if h.Probe {
					value = probeValue(q.StatID, uint8(id))
				}
				writeStatValue(w, statValue{Value: value})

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

// The parts of a statistic, named by what the game displays for each.
//
// Established by serving every part its own identifier and reading the
// Progression -> Statistics screens. Nothing in the executable could have
// supplied these: it holds no statistic label at all, the labels reach the
// client from the settings archive as numeric localisation identifiers, and the
// PC reference server calls every field UnkInt.
//
// Valid identifiers are 1 to 5 and 9 to 28. Six, seven and eight do not exist.
const (
	// StatExperience is part 1 OF STATISTIC 1 -- experience, which the XP curve
	// in levelxpmanager turns into a level, which becomes the player's
	// matchmaking band.
	//
	// Part 1 of statistics 10 and 11 is elapsed time instead. The same
	// identifier means two different things depending on the board, so a part
	// must never be keyed on its identifier alone.
	StatExperience = 1

	PartTimePlayed       = 1
	PartAllTimeScore     = 2
	PartBestSessionScore = 4

	// PartSessionsPlayed is the match counter, and the divisor under every
	// per-session average the game displays.
	PartSessionsPlayed = 5

	PartSessionsWon = 9

	PartAllTimeKills  = 13
	PartAllTimeDeaths = 14

	// PartBestKillDeathRatio is stored multiplied by a hundred.
	PartBestKillDeathRatio = 15

	PartAllTimeStuns     = 17
	PartMaxStunsInARow   = 19
	PartMaxKillStreak    = 20
	PartChasesWon        = 23
	PartChasesTriggered  = 24
	PartEscapesWon       = 26
	PartEscapesTriggered = 27
)

// The identifiers the game never displays.
//
// Parts 3, 10, 12, 16, 18, 22, 25 and 28 are the derived figures -- averages,
// ratios and percentages. The interface recomputes every one of them from the
// raw counters rather than showing what we send, so nothing we put in them is
// ever read by a player. They still have to be present and consistent, because
// the client folds them into the totals it submits back.
//
// Part 21 is submitted by the client and never requested, so it can appear
// nowhere. Part 11 is the one plain counter still unexplained: the screen's
// "Average Kill Score" fits no pattern the probe established, and guessing it
// is exactly the habit this project keeps being burned by.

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
