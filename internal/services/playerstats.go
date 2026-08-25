package services

import (
	"context"
	"fmt"
	"sort"
	"time"

	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

// HermesPlayerStats method IDs.
//
// The leaderboard identifiers are established, not assumed: each was pinned by
// walking its TaskRDV_ allocation tag to the marshaller's method-id write --
// `li r4,4` at 0x14b2460, `li r4,5` at 0x14b21b8, `li r4,6` at 0x14b1ee0. See
// docs/leaderboards.md. Method 7's identity is inferred from an unused
// response case and it is apparently dead: no allocation site in either build
// reaches its task class, so it is named here and deliberately not handled.
const (
	MethodPlayerStatsSend                      = 2
	MethodPlayerStatsRead                      = 3
	MethodPlayerStatsLeaderboardByRange        = 4
	MethodPlayerStatsLeaderboardForPlayer      = 5
	MethodPlayerStatsLeaderboardByPlayerNames  = 6
	MethodPlayerStatsLeaderboardFromSlidingTbl = 7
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
// lobby -- level, experience, kills and so on -- submits its lifetime totals
// when a match ends, and asks the PROGRESSION leaderboard screens to rank
// players by one part of one statistic. All of it is served from what
// SendPlayerStats has recorded; a server with nothing recorded answers with
// zeroes and empty boards, which is what a fresh community genuinely is.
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

	// Standings reads everyone who has recorded any part of one statistic,
	// with their names, so a leaderboard can rank them. All parts come back,
	// not just the ranked one, because the derived boards divide one part by
	// another. When nil every board is empty -- a server without a player
	// database has nobody to rank, and an empty board is the safe answer (an
	// RMC error here is what paints "server is not available").
	Standings func(ctx context.Context, stat uint32) ([]PlayerStanding, error)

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

// PlayerStanding is one player as a leaderboard sees them before ranking: the
// principal that heads their container, the name the screen prints, and every
// part they have recorded of the board's statistic.
type PlayerStanding struct {
	Principal uint32
	Name      string
	Parts     map[uint8]uint32
}

// Service returns the RMC registration.
func (h *HermesPlayerStats) Service() *rmc.Service {
	return &rmc.Service{
		Protocol: rmc.ProtoHermesPlayerStats,
		Methods: map[uint32]rmc.MethodHandler{
			MethodPlayerStatsRead:                     h.readPlayerStats,
			MethodPlayerStatsSend:                     h.sendPlayerStats,
			MethodPlayerStatsLeaderboardByRange:       h.readStatsLeaderboardByRange,
			MethodPlayerStatsLeaderboardForPlayer:     h.readStatsLeaderboardByRangeForPlayer,
			MethodPlayerStatsLeaderboardByPlayerNames: h.readStatsLeaderboardByPlayerNames,
		},
		Names: map[uint32]string{
			MethodPlayerStatsRead:                      "ReadPlayerStats",
			MethodPlayerStatsSend:                      "SendPlayerStats",
			MethodPlayerStatsLeaderboardByRange:        "ReadStatsLeaderboardByRange",
			MethodPlayerStatsLeaderboardForPlayer:      "ReadStatsLeaderboardByRangeForPlayer",
			MethodPlayerStatsLeaderboardByPlayerNames:  "ReadStatsLeaderboardForPlayers",
			MethodPlayerStatsLeaderboardFromSlidingTbl: "ReadStatsLeaderboardFromSlidingTable", // named, never called; see the method-ID block
			// The rest of the service, named so an unexpected call says what
			// it is rather than arriving as a bare number. None has ever been
			// observed.
			1:  "SendArbitratedPlayerStats",
			8:  "GetFilter",
			9:  "ActivateFilter",
			10: "DeactivateFilter",
			11: "ReadScoreByIds",
			12: "ReadScoreByRank",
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
			// correct here -- there is no page and no rank. The leaderboard
			// methods populate it; zero there collapses the paging maths.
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

// The leaderboard reads: methods 4, 5 and 6, behind the PROGRESSION ->
// LEADERBOARDS screens. Their request layouts are established from the
// marshallers and their replies reuse the container readPlayerStats already
// writes; docs/leaderboards.md is the full account.
//
// `(statistic, part)` is the board: the statistic is the menu (11 ranked, 10
// player, 3/13/23/33 for the four templar-grade children) and the part is the
// column being ranked. The reply is a qlist of containers -- one per row, best
// first -- and then one u32.
//
// Each row must carry more than the ranked part. The screen prints three
// columns per row, and it fetches each column's part from the row's decoded
// record by identifier, through a lookup (update 0x140aab8) that returns null
// for a part the record does not hold -- and its caller dereferences the
// result without checking (the getter call at update 0x436610, faulting at
// 0x13d55b4 on address 0x8). A row served with only the ranked part therefore
// crashes the client the moment the board is drawn. boardParts is the column
// table, read out of the client's own board-to-parts mapper.
//
// Both fields that were inferred here are now established, read out of the
// update build's ME-button machinery while running down the hang it caused
// (see readStatsLeaderboardByRangeForPlayer and docs/leaderboards.md):
//
//   - The trailing u32 lands at +156 of the screen's per-board record -- the
//     out-pointer both fetch sites pass is that slot (0x2658c8, 0x265988) --
//     and its one found consumer is the scroll-to-me completion at 0x276e9c,
//     which uses it as the ceiling when recording how far down the board the
//     reply reached. It is the total number of rows on the board, and on the
//     by-player read it must not be smaller than the last rank served, or the
//     client clamps its own coverage below the page it wants and hangs.
//   - The per-entry ordinal is the row's rank, consumed by the same
//     completion: row 0's rank is read back (0x276e84) to place the received
//     window, and the player's own row's rank (0x276f58) seeds the page
//     arithmetic that scrolls to them. Zero, or a rank that does not match
//     the row's position, derails that arithmetic.
//
// Under -probe-stats both are made distinctive -- ranks are offset by 40 and
// the total reads 77 -- so a screen can be matched to its fields. Note that
// probing therefore derails the ME button by design: a rank of 41 puts the
// player on page 5 of a board whose reply covers page 1.

// boardRow is one row of an assembled leaderboard: a player, the figure the
// board ranks them by, and everything they have recorded of the board's
// statistic -- kept because the reply must carry each column the screen will
// fetch from the row, not just the ranked figure.
type boardRow struct {
	Principal uint32
	Name      string
	Value     uint32
	Parts     map[uint8]uint32
}

// assembleBoard ranks everyone who has recorded the statistic by the part the
// board displays, best first, dense from rank 1.
//
// A board that cannot be read is served empty rather than errored, the same
// judgement sendPlayerStats makes about a submission it cannot read: the RMC
// error path is exactly what paints "The Assassin's Creed: Brotherhood server
// is not available at this time", and an empty board is the truthful shape of
// what we could read.
func (h *HermesPlayerStats) assembleBoard(ctx *rmc.Context, stat uint32, part uint8) []boardRow {
	if h.Standings == nil {
		return nil
	}
	standings, err := h.Standings(ctx.Context(), stat)
	if err != nil {
		ctx.Logger().Error("could not read the standings; serving an empty board",
			"statistic", stat, "part", part, "err", err)
		return nil
	}

	rows := make([]boardRow, 0, len(standings))
	for _, p := range standings {
		rows = append(rows, boardRow{p.Principal, p.Name, boardValue(part, p.Parts), p.Parts})
	}

	// Best first. Ties break toward the longer-standing account, because the
	// ranks must come out dense and deterministic and nothing observed says
	// how the retail service ordered equals.
	sort.SliceStable(rows, func(i, j int) bool {
		if rows[i].Value != rows[j].Value {
			return rows[i].Value > rows[j].Value
		}
		return rows[i].Principal < rows[j].Principal
	})
	return rows
}

// boardValue is the figure a board ranks a player by -- the same number the
// game displays for that part, so the order on screen and the order we rank in
// cannot disagree.
//
// Most parts are ranked as stored. The derived parts are recomputed here from
// the raw counters, by the client's own formulas (its recompute is at
// 0x238608; see the derived-part block at the end of this file): each is
// trunc(a*100/b + 0.5), a rounded ratio in hundredths, except part 22 which
// has no *100 and is a plain average. Recomputing rather than trusting a
// stored derived row keeps statistic 10 and 11 consistent and survives a
// player whose derived parts were never submitted.
//
// A zero divisor -- a player with no deaths, no sessions, no chases -- ranks
// as zero. What the client's own division does with a zero divisor was not
// established, so the safe value is the one a player with nothing recorded
// would have anyway.
func boardValue(part uint8, parts map[uint8]uint32) uint32 {
	switch part {
	case 3: // score per session
		return hundredths(parts[PartAllTimeScore], parts[PartSessionsPlayed])
	case 10: // sessions won per played
		return hundredths(parts[PartSessionsWon], parts[PartSessionsPlayed])
	case 12: // kills per death, lifetime
		return hundredths(parts[PartAllTimeKills], parts[PartAllTimeDeaths])
	case 16: // kills per session
		return hundredths(parts[PartAllTimeKills], parts[PartSessionsPlayed])
	case 18: // stuns per session
		return hundredths(parts[PartAllTimeStuns], parts[PartSessionsPlayed])
	case 22: // score per kill, the one plain average
		return average(parts[PartKillScore], parts[PartAllTimeKills])
	case 25: // chases won per triggered
		return hundredths(parts[PartChasesWon], parts[PartChasesTriggered])
	case 28: // escapes won per triggered
		return hundredths(parts[PartEscapesWon], parts[PartEscapesTriggered])
	}
	return parts[part]
}

// hundredths is trunc(a*100/b + 0.5): a rounded ratio in hundredths, the
// client's convention for every derived part but one. Zero divisors read as
// zero; see boardValue.
func hundredths(a, b uint32) uint32 {
	if b == 0 {
		return 0
	}
	return uint32((uint64(a)*200 + uint64(b)) / (uint64(b) * 2))
}

// average is trunc(a/b + 0.5), the same rounding without the *100 -- part 22's
// formula, and only its.
func average(a, b uint32) uint32 {
	if b == 0 {
		return 0
	}
	return uint32((uint64(a)*2 + uint64(b)) / (uint64(b) * 2))
}

// boardParts is every part the client will fetch from a row of the board
// ranked by the given part: the columns its screen prints. Serving fewer is
// not a cosmetic gap -- a fetch that misses returns null and the screen
// dereferences it, which kills the client (see the section comment).
//
// The table is the client's own, read from the update build. The board-to-
// parts mapper at 0x246ab8 (jump table 0x246ae0) maps each board index to
// three part identifiers -- the ranked part and its two companion columns --
// and the screen-fill routine at 0x4362c0 overrides the first to part 6 for
// the four templar-grade boards (the stores at 0x436360-0x436364, taken when
// the selected board index is 7 through 10). The mapper is keyed by board
// index, which the server never sees; keying this table by the ranked part
// instead is sound because every board's ranked part is distinct, and the
// same parts serve both menus -- only the statistic differs between them
// (observed on the wire 2026-08-24, docs/leaderboards.md).
//
// The ranked part leads each set so the row remains self-describing even
// where the screen does not fetch it -- the templar boards rank by part 1 and
// print parts 6, 2 and 7.
//
// A part outside this table names a board this client does not have, so
// there is no column set to serve; the ranked part alone is the honest
// answer, and what an unknown screen would fetch is not determined.
func boardParts(part uint8) []uint8 {
	switch part {
	case 2: // ALL-TIME SCORE
		return []uint8{2, 1, 3}
	case 3: // AVERAGE SCORE PER SESSION
		return []uint8{3, 1, 4}
	case 12: // KILLS/DEATHS RATIO
		return []uint8{12, 1, 15}
	case 4: // BEST SESSION SCORE
		return []uint8{4, 5, 13}
	case 25: // CHASE AND ESCAPE
		return []uint8{25, 24, 28}
	case 13: // KILLS
		return []uint8{13, 16, 22}
	case 17: // STUNS
		return []uint8{17, 18, 19}
	case 1: // the four TEMPLAR GRADE boards, statistics 3/13/23/33
		return []uint8{1, 6, 2, 7}
	}
	return []uint8{part}
}

// writeLeaderboard encodes rows as the reply all three leaderboard methods
// share: a qlist of the same container readPlayerStats writes -- one entry
// carrying the board's statistic, the row's rank and every part the screen
// will fetch from it (boardParts) -- then the one u32 the leaderboard methods
// append.
//
// firstRank is the 1-based rank of rows[0]; the rows are contiguous, so each
// subsequent row is one deeper. total is the number of rows on the whole
// board, which is more than len(rows) whenever a page was cut from a longer
// board.
func (h *HermesPlayerStats) writeLeaderboard(rows []boardRow, firstRank int, stat uint32, part uint8, total int) []byte {
	// Backdated a day, for the reason the news items are: our clock and the
	// console's are not synchronised, and a row dated in the client's future is
	// a shape nothing here has reason to send. See the News section of
	// docs/services.md.
	//
	// It was briefly committed with a claim that this fixed the ME button
	// hanging, on the evidence of the client spinning in cellRtcGetDaysInMonth.
	// That was wrong: the same call fires 55,730 times during ordinary play, so
	// it is background noise and not the hang. The backdate stands on the
	// clock-skew reasoning alone.
	//
	// The honest value would be when the statistic was actually recorded, which
	// the store knows and Standings does not yet return. That is worth doing:
	// this backdate makes every row claim the same age.
	now := qtypes.PackDateTime(time.Now().UTC().Add(-24 * time.Hour))
	parts := boardParts(part)

	w := qtypes.NewWriter()
	w.ListLen(len(rows))
	for i, row := range rows {
		// Zero, not the player's real principal.
		//
		// The rows first carried real principals, on a static reading that
		// found no NpId retrieval pass on the leaderboard completions and
		// concluded the two were equally safe. The client disagreed: it
		// answered every such reply with SonyNP.LookupSceNpIds naming exactly
		// those players. A negative from a search is not the same as an
		// absence. (That lookup was not what crashed the screen -- the
		// missing column parts were, see boardParts -- but it is a round trip
		// per page that buys nothing: the container already carries the name
		// the row draws.)
		//
		// The lookup is answerable now (see cmd/acbserver's resolver), so
		// this could carry the real principal again. Zero stays because the
		// principal has no consumer here beyond triggering that lookup.
		w.U32(0)
		w.String(row.Name)

		w.ListLen(1)
		w.U32(stat)

		// The leaderboard ordinal: this row's 1-based rank on the board. It
		// must be populated here -- zero collapses the client's paging
		// arithmetic -- and under Probe it is offset so the screen can show
		// whether the printed row numbers come from this field or are
		// recomputed from the request's range.
		rank := uint32(firstRank + i)
		if h.Probe {
			rank += 40
		}
		w.U32(rank)

		// The float readPlayerStats documents: decoded and never stored.
		w.Float(0)

		// Every column the screen will fetch from this row, the ranked part
		// included. Column values go through boardValue so a derived column
		// -- a ratio or an average -- shows the same figure the client's own
		// recompute would produce from the raw counters.
		w.ListLen(len(parts))
		for _, p := range parts {
			w.I8(int8(p))
			writeStatValue(w, statValue{Value: boardValue(p, row.Parts)})
			w.I8(writePolicy(stat))
			writeStatValue(w, statValue{})
			writeStatValue(w, statValue{})
		}

		w.U64(now)
	}

	// The u32 only the leaderboard methods carry: the total number of rows on
	// the board, read as what "rank X of N" and the page-forward clamp
	// consume. That consumer is inferred from proximity, not established --
	// see the section comment -- so under Probe it reads a distinctive 77:
	// wherever 77 appears on screen is what this field feeds.
	if h.Probe {
		total = 77
	}
	w.ListLen(total)
	return w.Bytes()
}

// readStatsLeaderboardByRange handles
// ReadStatsLeaderboardByRange(u32 statistic, u32 part, u32 firstRank,
// u32 count, i32, i32): one page of a board, ranks firstRank through
// firstRank+count-1, 1-based. This is WORLDWIDE's page fetch; the observed
// call is (11, 2, 1, 20, 0, 0) -- the first twenty rows of All-Time Score.
//
// A range past the end of the board answers with an empty list and the true
// total, never an error: the client's own page stepping computes page starts
// from the total, so an overshoot is its arithmetic against a board that
// shrank, not a fault.
func (h *HermesPlayerStats) readStatsLeaderboardByRange(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	r := qtypes.NewReader(req.Body)
	stat, part, err := readBoardID(r)
	if err != nil {
		return nil, err
	}
	firstRank, err := r.U32()
	if err != nil {
		return nil, fmt.Errorf("reading the first rank: %w", err)
	}
	count, err := r.U32()
	if err != nil {
		return nil, fmt.Errorf("reading the row count: %w", err)
	}
	if count > 256 {
		return nil, fmt.Errorf("implausible row count %d", count)
	}
	if err := readTrailingPair(r); err != nil {
		return nil, err
	}

	// The paging arithmetic is 1-based -- the UI computes page starts as
	// ((N-1)/pageSize)*pageSize + 1 -- so 0 never arrives from a real client.
	// Treat it as the first page rather than as one before it.
	if firstRank < 1 {
		firstRank = 1
	}

	board := h.assembleBoard(ctx, stat, part)
	start := min(int(firstRank)-1, len(board))
	rows := board[start:min(start+int(count), len(board))]

	ctx.Logger().Info("leaderboard page served",
		"peer", ctx.Peer, "statistic", stat, "part", part,
		"firstRank", firstRank, "count", count,
		"rows", len(rows), "total", len(board), "probe", h.Probe)

	return h.writeLeaderboard(rows, int(firstRank), stat, part, len(board)), nil
}

// readStatsLeaderboardByRangeForPlayer handles
// ReadStatsLeaderboardByRangeForPlayer(u32 statistic, u32 part, string name,
// u32 count, i32, i32). The client sends it in two shapes, and they want
// different answers:
//
//   - count 1, on every board opening: "give me this player's row" -- their
//     rank and figure on the full board. The completion (update 0x26d750)
//     copies the one row aside and stores its rank as the player's own, then
//     re-drives the fetch of the visible page. A player not on the board gets
//     an empty list over the true total; that path is read and safe.
//
//   - count > 1, on the ME button: "give me the window of the board around
//     this player", so the screen can scroll to them. This is not a
//     positional guess any more; the whole flow was read out of the update
//     build (docs/leaderboards.md, "The ME button"). The screen's request
//     broker (0x2650f0) adds 20 to the screen's page size before sending --
//     the observed 30 is a 10-row page -- and its completion (0x276ddc)
//     records the received window as rank-of-row-0 through
//     min(rank-of-row-0 + rows - 1, trailing u32), finds the player's own row
//     to learn their rank, and re-enters the broker to serve the page
//     containing that rank from what was just received.
//
// That last step is where a truthful short reply hangs the client forever:
// the re-entered broker serves only if the recorded window covers the
// player's page to its end (the check at 0x265238), otherwise it starts a
// refetch -- which is swallowed, because the completion re-enters the broker
// before clearing its own in-flight flag (cleared at 0x277138, after; checked
// at 0x2651a8), and nothing retries after that. No further call is issued and
// the data-ready event never fires: "Update in progress..." forever. A board
// with fewer rows than one page can never cover the page with real rows, so
// the reply must be padded.
//
// So for count > 1 this server answers with a window that provably satisfies
// the completion:
//
//   - It starts 10 ranks above the player (floored at 1), the client's own
//     window convention -- its by-range prefetch pads 10 up and 9 down
//     (0x265898, 0x265228) -- which keeps the window's first rank at or above
//     the player's page start, as the coverage walk requires (0x276f84).
//   - It runs at least to the end of the player's page, padded past the real
//     board with placeholder rows: empty name, principal 0, every column part
//     at zero (the columns must still be present -- a missing part is the
//     crash documented at boardParts). They draw as blank rows below the real
//     board until the next real fetch replaces them, which is the cost of the
//     client's requirement, not a choice.
//   - The trailing u32 is raised to the window's last rank when the board is
//     smaller, because the completion clamps its coverage to that u32
//     (0x276e9c) and a truthful 2 would undo the padding.
//
// A player not on the board is seated at rank total+1, in a placeholder row
// carrying their name: the completion must find the player's own row (or a
// previously stored rank) to compute the page to scroll to, and its
// no-rank fallback (0x277254) provably cannot terminate -- it wants coverage
// through (last - pageSize/2) + pageSize - 1, past any recordable window.
// The page size behind a count of 20 or less was never observed; 10, this
// build's one screen page, is inferred for that shape.
func (h *HermesPlayerStats) readStatsLeaderboardByRangeForPlayer(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	r := qtypes.NewReader(req.Body)
	stat, part, err := readBoardID(r)
	if err != nil {
		return nil, err
	}
	name, err := r.String()
	if err != nil {
		return nil, fmt.Errorf("reading the player name: %w", err)
	}
	count, err := r.U32()
	if err != nil {
		return nil, fmt.Errorf("reading the row count: %w", err)
	}
	if count > 256 {
		return nil, fmt.Errorf("implausible row count %d", count)
	}
	if err := readTrailingPair(r); err != nil {
		return nil, err
	}

	board := h.assembleBoard(ctx, stat, part)
	total := len(board)

	// The player's 1-based rank; a player not on the board sits just below it.
	rank := total + 1
	onBoard := false
	for i, row := range board {
		if row.Name == name {
			rank, onBoard = i+1, true
			break
		}
	}

	if count <= 1 {
		// The board-opening prefetch: the player's row alone, over the true
		// total. Off the board means no row -- that reply is read and safe.
		var rows []boardRow
		if onBoard {
			rows = board[rank-1 : rank]
		}
		ctx.Logger().Info("leaderboard row served for a player",
			"peer", ctx.Peer, "statistic", stat, "part", part,
			"player", name, "rank", rank, "onBoard", onBoard,
			"count", count, "rows", len(rows), "total", total, "probe", h.Probe)
		return h.writeLeaderboard(rows, rank, stat, part, total), nil
	}

	// The ME window. The page size is what the screen asked for before its
	// broker added 20 (0x265508); a count of 20 or less never came from that
	// path, so this build's 10-row page is inferred for it.
	pageSize := int(count) - 20
	if pageSize <= 0 {
		pageSize = 10
	}
	pageEnd := ((rank-1)/pageSize)*pageSize + pageSize

	winStart := max(rank-10, 1)
	// As many real rows as asked for, and never short of the player's page
	// end -- the coverage the client's completion demands.
	winEnd := max(min(winStart+int(count)-1, total), pageEnd)

	rows := make([]boardRow, 0, winEnd-winStart+1)
	for at := winStart; at <= winEnd; at++ {
		switch {
		case at <= total:
			rows = append(rows, board[at-1])
		case at == rank:
			// The off-board player's placeholder seat, named so the
			// completion's own-row search can find it.
			rows = append(rows, boardRow{Name: name})
		default:
			rows = append(rows, boardRow{})
		}
	}

	// padded and claimedTotal are logged because both are lies the client
	// requires, and a screen showing blank rows or a wrong "of N" should be
	// traceable to the reply that carried them.
	claimedTotal := max(total, winEnd)
	ctx.Logger().Info("leaderboard window served around a player",
		"peer", ctx.Peer, "statistic", stat, "part", part,
		"player", name, "rank", rank, "onBoard", onBoard,
		"count", count, "window", fmt.Sprintf("%d-%d", winStart, winEnd),
		"rows", len(rows), "padded", winEnd-min(winEnd, total),
		"total", total, "claimedTotal", claimedTotal, "probe", h.Probe)

	return h.writeLeaderboard(rows, winStart, stat, part, claimedTotal), nil
}

// readStatsLeaderboardByPlayerNames handles
// ReadStatsLeaderboardByPlayerNames(qlist<(u32 statistic, u32 part)>,
// qlist<string> names): rank only the named players. This is the FRIENDS
// filter -- the client resolves who the player's friends are and names them,
// the player included, and the server ranks that set.
//
// The client's handling of this reply is now read, not guessed (the friends
// branch of the window completion, update 0x2772ac-0x277614;
// docs/leaderboards.md "The FRIENDS reply"). What it establishes:
//
//   - Names with nothing recorded get no row, and that is safe: nothing in
//     the completion revisits the request's name list. The rows are whatever
//     arrived; the only name searched for is the local player's own, to find
//     their position. A friend who never played simply does not appear --
//     which is what a retail server must have answered constantly.
//   - The client sorts the rows by their rank fields itself (ascending,
//     insertion sort at 0x2773a0) and derives each row's position; a row
//     whose rank is zero is silently dropped (0x277364). So ranks must be
//     non-zero, and dense-within-the-set versus whole-board ranks are both
//     structurally sound -- the field is the sort key and the number the
//     screen prints. Dense is served; whether retail carried worldwide ranks
//     is still not observed, but it is now established to be a display
//     difference only.
//   - The trailing u32 is NOT the row count on this method. The completion
//     copies it straight into the cache window's end (+148, at 0x2774c8),
//     hardcodes the window start to 1 (0x2774d4), and REPLACES the board
//     total (+156) with its own count of the rows it kept (0x2774e0) -- so
//     the u32's only function here is "how far down the board this reply
//     covers", and the total the screen paginates on is client-computed and
//     immune to what we claim. Serving the row count (2) is what hung every
//     FRIENDS board: the broker re-entered by the completion demands
//     pageStart+pageSize-1 <= +148 before serving (0x265238), the refetch on
//     that miss is swallowed by the still-set in-flight flag (cleared after,
//     0x277138), and the screen waits on a data-ready event that cannot
//     fire. The same trap as the ME button, reached through a different
//     field.
//
// So the trailing u32 is served as a coverage claim: the row count rounded
// up to the end of its 10-row page (the one screen page of this build,
// established for the ME shape and inferred to govern here too). An empty
// set keeps 0 -- the completion's empty path (0x27722c -> 0x25ea24) fires
// the data-ready event without consulting coverage, so an empty friends
// board draws cleanly.
func (h *HermesPlayerStats) readStatsLeaderboardByPlayerNames(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	r := qtypes.NewReader(req.Body)

	queryCount, err := r.ListLen()
	if err != nil {
		return nil, fmt.Errorf("reading the query count: %w", err)
	}
	if queryCount < 0 || queryCount > 256 {
		return nil, fmt.Errorf("implausible query count %d", queryCount)
	}
	type board struct {
		stat uint32
		part uint8
	}
	boards := make([]board, 0, queryCount)
	for i := 0; i < queryCount; i++ {
		stat, part, err := readBoardID(r)
		if err != nil {
			return nil, fmt.Errorf("reading query %d: %w", i, err)
		}
		boards = append(boards, board{stat, part})
	}

	nameCount, err := r.ListLen()
	if err != nil {
		return nil, fmt.Errorf("reading the name count: %w", err)
	}
	if nameCount < 0 || nameCount > 256 {
		return nil, fmt.Errorf("implausible name count %d", nameCount)
	}
	named := make(map[string]bool, nameCount)
	names := make([]string, 0, nameCount)
	for i := 0; i < nameCount; i++ {
		name, err := r.String()
		if err != nil {
			return nil, fmt.Errorf("reading name %d: %w", i, err)
		}
		named[name] = true
		names = append(names, name)
	}

	// Every observed request carries exactly one query; the container could
	// hold an entry per query, but with the reply's ordering and its trailing
	// total both per-board, what a multi-board request would even mean is not
	// determined. Serve the first and say so if the client ever sends more.
	if len(boards) == 0 {
		ctx.Logger().Warn("leaderboard read named no board; serving an empty one",
			"peer", ctx.Peer, "names", names)
		return h.writeLeaderboard(nil, 1, 0, 0, 0), nil
	}
	if len(boards) > 1 {
		ctx.Logger().Warn("leaderboard read named several boards; only the first is served",
			"peer", ctx.Peer, "boards", len(boards))
	}
	stat, part := boards[0].stat, boards[0].part

	var rows []boardRow
	for _, row := range h.assembleBoard(ctx, stat, part) {
		if named[row.Name] {
			rows = append(rows, row)
		}
	}

	// The coverage claim, not the row count -- see the function comment. The
	// client replaces its own notion of the total with the rows it keeps, so
	// over-claiming costs nothing on screen; under-claiming is the hang.
	claimedTotal := 0
	if len(rows) > 0 {
		claimedTotal = ((len(rows)-1)/10 + 1) * 10
	}

	ctx.Logger().Info("leaderboard served for named players",
		"peer", ctx.Peer, "statistic", stat, "part", part,
		"names", names, "rows", len(rows), "claimedTotal", claimedTotal,
		"probe", h.Probe)

	return h.writeLeaderboard(rows, 1, stat, part, claimedTotal), nil
}

// readBoardID reads the (statistic, part) pair that opens every leaderboard
// request and names the board being asked for.
func readBoardID(r *qtypes.Reader) (uint32, uint8, error) {
	stat, err := r.U32()
	if err != nil {
		return 0, 0, fmt.Errorf("reading the statistic: %w", err)
	}
	part, err := r.U32()
	if err != nil {
		return 0, 0, fmt.Errorf("reading the part: %w", err)
	}
	// The wire carries the part as a u32 but every real one fits the byte the
	// reply encodes it in; a wider value never came from this client.
	if part > 255 {
		return 0, 0, fmt.Errorf("implausible part %d", part)
	}
	return stat, uint8(part), nil
}

// readTrailingPair reads past the two i32s that close methods 4 and 5. They
// are zero on every path in both builds -- the thin wrappers hard-zero them --
// and what a non-zero value would mean is not determined, so they are read to
// keep our place in the body and never acted on.
func readTrailingPair(r *qtypes.Reader) error {
	for i := 0; i < 2; i++ {
		if _, err := r.U32(); err != nil {
			return fmt.Errorf("reading trailing value %d: %w", i, err)
		}
	}
	return nil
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
