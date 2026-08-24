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
	MethodPlayerStatsSend = 2
	MethodPlayerStatsRead = 3
)

// EnvStartingXP names the setting that credits a newly minted multiplayer
// principal with starting experience, once, at the moment its account is
// created -- never to one that already exists. No command-line flag, same
// reasoning as EnvUbiSignupBonus: this is an operator policy, not something a
// player should be able to pass on the command line.
const EnvStartingXP = "ACB_STARTING_XP"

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
			MethodPlayerStatsRead: h.readPlayerStats,
			MethodPlayerStatsSend: h.sendPlayerStats,
		},
		Names: map[uint32]string{
			MethodPlayerStatsRead: "ReadPlayerStats",
			MethodPlayerStatsSend: "SendPlayerStats",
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

	now := qtypes.PackDateTime(time.Now().UTC())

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

				// A signed byte with no consumer on the receive path: the
				// client sign-extends it into the part record at +0x18 and
				// nothing reads that offset, so what we put here cannot
				// change what the game does with this reply.
				//
				// It is not inert in the other direction. The client's two
				// producers pass different values -- the bulk end-of-match
				// writer at 0x23caa0 passes 2 on all twenty-five parts, and
				// the experience submission at 0x266310 passes 0 -- so it
				// separates the two submission paths rather than the parts.
				// Whether that is provenance or a merge policy is not
				// established; see docs/field-semantics.md.
				//
				// We send what the client would send for the same part, on the
				// standing principle that a consumer we have not found should
				// see the value it expects.
				w.I8(writePolicy(q.StatID))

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
// sendPlayerStats handles SendPlayerStats(qlist<Statistic> statistics), which
// the client sends once a match ends.
//
//	u32  statistic count
//	  u32  statistic identifier          -- which board: 1, or 10 or 11
//	  u32  part count
//	    u8   part identifier
//	    ---- one variant ----
//	    i32  the figure                  -- the only field that carries anything
//	    i64  long value                  -- uninitialised; see below
//	    f64  double value                -- uninitialised; see below
//	    str  string value                -- always empty
//	    u8   type tag                    -- always 1, "the int32 is live"
//	    ---- end variant ----
//	    u8   trailing byte               -- 2, or 0 on statistic 1
//
// Nothing else. No principal, no name, no timestamp, no session identifier and
// no checksum: **the caller is implicit**, so the submission belongs to whoever
// is on this connection and there is no way to submit on another player's
// behalf.
//
// **The figures are absolute lifetime totals, not per-match deltas.** The
// client seeds its own block from the reply we gave it to ReadPlayerStats,
// folds the finished match into it, and sends the whole block back. Adding
// these to what we already hold would double-count from the second match of a
// session onwards; they must replace it.
func (h *HermesPlayerStats) sendPlayerStats(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	stats, err := readSubmittedStats(qtypes.NewReader(req.Body))
	if err != nil {
		// A submission we cannot read is worth reporting loudly, but not worth
		// failing: the response body is never looked at, and the end of a match
		// is a bad moment to hand the client an error.
		ctx.Logger().Error("could not read submitted statistics",
			"err", err, "bytes", len(req.Body), "body", fmt.Sprintf("%x", req.Body))
		return nil, nil
	}

	if ctx.Account == nil || ctx.Account.PID == noPrincipal {
		ctx.Logger().Warn("statistics submitted by an unidentified connection; discarding",
			"measurements", len(stats))
		return nil, nil
	}

	if h.Record == nil {
		ctx.Logger().Info("statistics submitted; nothing persists them",
			"principal", ctx.Account.PID, "measurements", len(stats))
		return nil, nil
	}

	if err := h.Record(ctx.Context(), ctx.Account.PID, stats); err != nil {
		ctx.Logger().Error("could not record submitted statistics",
			"principal", ctx.Account.PID, "err", err)
		return nil, nil
	}

	ctx.Logger().Info("statistics recorded",
		"principal", ctx.Account.PID, "measurements", len(stats),
		"sessions", sessionsPlayed(stats))
	return nil, nil
}

// sessionsPlayed pulls the match counter out of a submission, for the log. It
// steps by exactly one per match, so a jump is worth seeing.
func sessionsPlayed(stats []RecordedStat) uint32 {
	for _, s := range stats {
		if s.Part == PartSessionsPlayed && s.Stat != StatExperience {
			return s.Value
		}
	}
	return 0
}

// readSubmittedStats decodes a submission.
//
// Later measurements win over earlier ones for the same statistic and part. The
// client's AddStat appends rather than replaces, and the code that clears its
// vector between matches was never found, so a duplicate is possible and the
// later element is the later call.
func readSubmittedStats(r *qtypes.Reader) ([]RecordedStat, error) {
	statCount, err := r.ListLen()
	if err != nil {
		return nil, fmt.Errorf("reading statistic count: %w", err)
	}
	if statCount < 0 || statCount > 64 {
		return nil, fmt.Errorf("implausible statistic count %d", statCount)
	}

	seen := make(map[[2]uint32]int)
	var out []RecordedStat

	for i := 0; i < statCount; i++ {
		statID, err := r.U32()
		if err != nil {
			return nil, fmt.Errorf("reading statistic %d: %w", i, err)
		}
		partCount, err := r.ListLen()
		if err != nil {
			return nil, fmt.Errorf("reading statistic %d part count: %w", statID, err)
		}
		if partCount < 0 || partCount > 256 {
			return nil, fmt.Errorf("implausible part count %d in statistic %d", partCount, statID)
		}

		for j := 0; j < partCount; j++ {
			partID, err := r.U8()
			if err != nil {
				return nil, fmt.Errorf("reading statistic %d part %d: %w", statID, j, err)
			}

			value, err := readSubmittedValue(r)
			if err != nil {
				return nil, fmt.Errorf("reading statistic %d part %d: %w", statID, partID, err)
			}

			// The trailing byte. Its meaning is not established: nothing on
			// either side reads it, the client writes 2 on the ranked boards
			// and 0 on statistic 1, and the closest naming evidence -- a
			// sibling NEX protocol calling the equivalent field writePolicy --
			// does not survive contact with the rest of the code, because the
			// client has already done all the aggregation itself. Read past it
			// and let it influence nothing.
			if _, err := r.U8(); err != nil {
				return nil, fmt.Errorf("reading statistic %d part %d trailing byte: %w", statID, partID, err)
			}

			key := [2]uint32{statID, uint32(partID)}
			if at, dup := seen[key]; dup {
				out[at].Value = value
				continue
			}
			seen[key] = len(out)
			out = append(out, RecordedStat{Stat: statID, Part: partID, Value: value})
		}
	}
	return out, nil
}

// readSubmittedValue reads one variant and returns the only field that carries
// anything.
//
// The client builds nothing but Variant(int32), so the type tag is always 1 and
// the string is always empty. The 64-bit and floating fields are read past and
// thrown away: the client assembles the value on its stack and writes only the
// integer and the tag, so those sixteen bytes are whatever happened to be in
// the frame. Persisting them would store noise, and comparing two submissions
// byte for byte would never match.
func readSubmittedValue(r *qtypes.Reader) (uint32, error) {
	value, err := r.U32()
	if err != nil {
		return 0, fmt.Errorf("reading the integer: %w", err)
	}
	if _, err := r.U64(); err != nil {
		return 0, fmt.Errorf("reading past the long: %w", err)
	}
	if _, err := r.Double(); err != nil {
		return 0, fmt.Errorf("reading past the double: %w", err)
	}
	if _, err := r.String(); err != nil {
		return 0, fmt.Errorf("reading the string: %w", err)
	}

	tag, err := r.U8()
	if err != nil {
		return 0, fmt.Errorf("reading the type tag: %w", err)
	}
	if tag != variantInt32 {
		// Only the integer is ever live in practice. A different tag means the
		// figure is somewhere we are discarding, so report zero rather than the
		// integer we did not read.
		return 0, nil
	}
	return value, nil
}

// Write policies. The byte after the first value says how the receiver should
// merge it, and the name is the client's own: the DDL tree compiled into this
// title's EBOOT.elf declares PlayerStatistics::Statistic ending in
// "int8 typeValue; int8 writePolicy", which is field for field this structure.
const (
	// policyReplace marks an absolute lifetime total. The client stamps it on
	// all twenty-five parts of the end-of-match block at 0x23caa0, which it
	// builds by adding the match to the block we last sent it -- so the figure
	// it carries supersedes whatever we hold.
	policyReplace = 2

	// policyAccumulate marks a single match's earnings, to be added. The
	// client stamps it on the one measurement it cannot report as a total:
	// experience, at 0x266310. It keeps no lifetime experience block, so it
	// has nothing but the delta to send.
	policyAccumulate = 0
)

// writePolicy returns the policy the client itself would stamp on a statistic.
//
// Nothing reads it in the direction we send, and no byte we send can influence
// one the client sends later -- all twenty-six of its submission call sites
// pass a literal. So this changes nothing today. It costs nothing either, and
// it keeps our reply consistent with the only two examples of the field that
// exist.
func writePolicy(stat uint32) int8 {
	if stat == StatExperience {
		return policyAccumulate
	}
	return policyReplace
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
// The client REQUESTS 27 identifiers (1-7, 11, 22, 9, 10, 12..28) and SUBMITS
// 25 (1-5, 9..28). Only 8 appears in neither. We answer whatever the request
// asks for rather than working from a fixed list, which is what keeps 6 and 7
// from being a problem.
//
// What we return is not a display. The client copies it into a lifetime block,
// adds the finished match to that copy, and submits the result back as the new
// total -- so a wrong figure here is not shown wrong once, it is written back
// as truth and never corrected. See docs/field-semantics.md.
const (
	// StatExperience is part 1 OF STATISTIC 1 -- experience, which the XP curve
	// in levelxpmanager turns into a level, which becomes the player's
	// matchmaking band.
	//
	// Part 1 of statistics 10 and 11 is elapsed time instead. The same
	// identifier means two different things depending on the board, so a part
	// must never be keyed on its identifier alone.
	StatExperience = 1

	// PartXP is the part of StatExperience that carries the XP figure itself.
	PartXP = 1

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

	// PartKillScore is the lifetime total of score awarded for kills. The
	// player never sees it: its only role is to be the numerator of the
	// "Average Kill Score" screen, which the client computes as this divided
	// by PartAllTimeKills.
	//
	// It is a raw counter despite only ever being shown divided -- one writer,
	// accumulated with += at 0x238704, never recomputed. What a single kill
	// contributes is summed by 0xa3edf8 out of the scorebonusmanager block of
	// the settings archive, so this figure is coupled to what we ship there.
	PartKillScore = 11

	// PartAirAssassinations counts kills made from more than two units above
	// the victim -- rooftop, ledge and beam drops. The client submits it and
	// never asks for it back, so nothing we report for it is ever read; it is
	// named because the submission decoder sees it and an unnamed field in a
	// log is not worth having.
	PartAirAssassinations = 21
)

// The identifiers the game never displays as sent.
//
// Parts 3, 10, 12, 16, 18, 22, 25 and 28 are the derived figures. The client
// recomputes all of them at 0x238608 from the block's own raw counters before
// submitting, so what we put in them affects only what the screen shows until
// the next match ends -- the raw counters are what accumulate and persist.
//
// Every formula is trunc(a*100/b + 0.5), a rounded percentage in hundredths,
// except part 22 which has no *100 and is therefore a plain average:
//
//	 3  AllTimeScore / SessionsPlayed        16  Kills / SessionsPlayed
//	10  SessionsWon  / SessionsPlayed        18  Stuns / SessionsPlayed
//	12  Kills / Deaths        (lifetime)     22  PartKillScore / Kills  (no *100)
//	15  Kills / Deaths        (best match)   25  ChasesWon / ChasesTriggered
//	                                         28  EscapesWon / EscapesTriggered
//
// Part 21 is submitted and never requested, so nothing we send for it can be
// read. See PartAirAssassinations for what it counts.
