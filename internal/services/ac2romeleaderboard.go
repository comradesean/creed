package services

import (
	"context"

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

// LeaderboardEntry is one ranked row.
//
// It carries both halves of the DDL's nested pair: LeaderboardEntry is a rank
// wrapped around a StatboardEntry, and StatboardEntry is the player, their
// name and their figure. Keeping them in one struct rather than two mirrors
// how every caller here uses them, and the two writers below put the right
// subset on the wire.
type LeaderboardEntry struct {
	Rank      uint32
	Principal uint32
	Name      string
	Score     uint32
}

// AC2RomeLeaderboard implements protocol 0x73, the single-player leaderboard
// service behind Virtual Training and the other timed challenges.
type AC2RomeLeaderboard struct {
	// Record persists one SubmitStats call. When nil the submission is logged
	// and dropped, which is what a server running without a player database
	// does with everything else it is told.
	Record func(ctx context.Context, principal, mission, timeMS, friends uint32) error

	// Board returns a whole board, best first, with ranks already assigned.
	//
	// When nil every board is empty. That is deliberately not an error: an RMC
	// failure here is what paints "server is not available" over the screen,
	// whereas an empty board is a state the game is built to render -- it is
	// what every board genuinely looks like before anyone has played.
	Board func(ctx context.Context, mission uint32) ([]LeaderboardEntry, error)

	// Count is how many players hold a score on a board. When nil the answer
	// is zero, for the same reason Board's nil answer is empty.
	Count func(ctx context.Context, mission uint32) (int, error)
}

// Service returns the RMC registration.
func (l *AC2RomeLeaderboard) Service() *rmc.Service {
	return &rmc.Service{
		Protocol: rmc.ProtoAC2RomeLeaderboard,
		Methods: map[uint32]rmc.MethodHandler{
			MethodAC2RomeSubmitStats:        l.submitStats,
			MethodAC2RomeGetFriendScores:    l.getFriendScores,
			MethodAC2RomeGetPlayerRanks:     l.getPlayerRanks,
			MethodAC2RomeGetRanksCount:      l.getRanksCount,
			MethodAC2RomeGetRanks:           l.getRanks,
			MethodAC2RomeGetRanksNearPlayer: l.getRanksNearPlayer,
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

// submitStats records one result.
//
// The DDL declares no return value at all, which is why the client neither
// reads a reply nor minded that this server used to refuse the call outright:
// it fires and moves on. Nothing here can be reported back to the player, so a
// storage failure is logged and swallowed rather than returned -- an RMC error
// would be read by nobody.
func (l *AC2RomeLeaderboard) submitStats(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	mission, friends, timeMS, err := decodeSubmitStats(req.Body)
	if err != nil {
		ctx.Logger().Warn("leaderboard submission did not decode",
			"peer", ctx.Peer, "bytes", len(req.Body), "err", err)
		return nil, nil
	}

	principal := uint32(0)
	if ctx.Account != nil {
		principal = ctx.Account.PID
	}

	stored := false
	if l.Record != nil && principal != 0 {
		if err := l.Record(ctx.Context(), principal, mission, timeMS, friends); err != nil {
			ctx.Logger().Error("could not store a leaderboard submission",
				"peer", ctx.Peer, "principal", principal, "mission", mission, "err", err)
		} else {
			stored = true
		}
	}

	ctx.Logger().Info("leaderboard submission",
		"peer", ctx.Peer, "principal", principal, "mission", mission,
		"friends", friends, "timeMS", timeMS, "stored", stored)

	return nil, nil
}

// decodeSubmitStats reads the three fields of a SubmitStats request.
//
// The friend list is returned as its length alone: every captured call sends it
// empty, so there has never been an identifier in one, and the reading methods
// that would care take their own list.
func decodeSubmitStats(body []byte) (mission, friends, timeMS uint32, err error) {
	r := qtypes.NewReader(body)
	if mission, err = r.U32(); err != nil {
		return 0, 0, 0, err
	}
	if friends, err = r.U32(); err != nil {
		return 0, 0, 0, err
	}
	if timeMS, err = r.U32(); err != nil {
		return 0, 0, 0, err
	}
	return mission, friends, timeMS, nil
}

// getFriendScores answers with the named players' figures, unranked.
func (l *AC2RomeLeaderboard) getFriendScores(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	r := qtypes.NewReader(req.Body)
	mission, err := r.U32()
	if err != nil {
		return nil, err
	}
	wanted, err := readPrincipalList(r)
	if err != nil {
		return nil, err
	}

	rows := pickPrincipals(l.board(ctx, mission), wanted)

	w := qtypes.NewWriter()
	w.ListLen(len(rows))
	for _, e := range rows {
		writeStatboardEntry(w, e)
	}
	ctx.Logger().Info("leaderboard friend scores",
		"peer", ctx.Peer, "mission", mission, "asked", len(wanted), "sent", len(rows))
	return w.Bytes(), nil
}

// getPlayerRanks answers with the named players' rows, ranked.
func (l *AC2RomeLeaderboard) getPlayerRanks(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	r := qtypes.NewReader(req.Body)
	mission, err := r.U32()
	if err != nil {
		return nil, err
	}
	wanted, err := readPrincipalList(r)
	if err != nil {
		return nil, err
	}

	rows := pickPrincipals(l.board(ctx, mission), wanted)

	ctx.Logger().Info("leaderboard player ranks",
		"peer", ctx.Peer, "mission", mission, "asked", len(wanted), "sent", len(rows))
	return writeLeaderboardEntries(rows), nil
}

// getRanksCount answers with how many players hold a score on a board.
func (l *AC2RomeLeaderboard) getRanksCount(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	mission, err := qtypes.NewReader(req.Body).U32()
	if err != nil {
		return nil, err
	}

	n := 0
	if l.Count != nil {
		if n, err = l.Count(ctx.Context(), mission); err != nil {
			ctx.Logger().Error("could not count a leaderboard",
				"peer", ctx.Peer, "mission", mission, "err", err)
			n = 0
		}
	}

	ctx.Logger().Info("leaderboard size queried",
		"peer", ctx.Peer, "mission", mission, "count", n)
	return qtypes.NewWriter().U32(uint32(n)).Bytes(), nil
}

// getRanks answers with one page of a board.
func (l *AC2RomeLeaderboard) getRanks(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	r := qtypes.NewReader(req.Body)
	mission, err := r.U32()
	if err != nil {
		return nil, err
	}
	offset, err := r.U32()
	if err != nil {
		return nil, err
	}
	size, err := r.U32()
	if err != nil {
		return nil, err
	}

	rows := pageEntries(l.board(ctx, mission), offset, size)

	ctx.Logger().Info("leaderboard page",
		"peer", ctx.Peer, "mission", mission,
		"offset", offset, "size", size, "sent", len(rows))
	return writeLeaderboardEntries(rows), nil
}

// getRanksNearPlayer answers with a window of the board centred on one player.
//
// A player with no score on this board gets the top of it instead of nothing:
// the request is the screen asking "show me where I am", and the head of the
// board is the honest answer to that for someone who is not on it, where an
// empty reply is a blank screen.
func (l *AC2RomeLeaderboard) getRanksNearPlayer(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	r := qtypes.NewReader(req.Body)
	mission, err := r.U32()
	if err != nil {
		return nil, err
	}
	principal, err := r.U32()
	if err != nil {
		return nil, err
	}
	count, err := r.U32()
	if err != nil {
		return nil, err
	}

	board := l.board(ctx, mission)
	rows := windowAround(board, principal, count)

	ctx.Logger().Info("leaderboard window",
		"peer", ctx.Peer, "mission", mission, "principal", principal,
		"count", count, "sent", len(rows))
	return writeLeaderboardEntries(rows), nil
}

// board fetches a whole ranked board, and turns every failure into an empty
// one. See the Board field's comment for why that is the safe answer.
//
// Rows without a name are dropped. The client resolves the principals in a
// reply through SonyNP (0x53) and formats a row around what comes back; a
// principal that cannot be resolved is a known crash, recorded against the
// HermesPlayerStats leaderboards in cmd/acbserver. A nameless row cannot
// resolve, so it must not be sent. Ranks are left as they were: the dropped
// player really does hold that place, and renumbering around them would
// misreport everyone below.
func (l *AC2RomeLeaderboard) board(ctx *rmc.Context, mission uint32) []LeaderboardEntry {
	if l.Board == nil {
		return nil
	}
	rows, err := l.Board(ctx.Context(), mission)
	if err != nil {
		ctx.Logger().Error("could not read a leaderboard",
			"peer", ctx.Peer, "mission", mission, "err", err)
		return nil
	}

	out := rows[:0:0]
	for _, e := range rows {
		if e.Name == "" {
			ctx.Logger().Warn("dropping a nameless leaderboard row",
				"mission", mission, "principal", e.Principal, "rank", e.Rank,
				"why", "the client resolves row principals through SonyNP and cannot format one it fails to resolve")
			continue
		}
		out = append(out, e)
	}
	return out
}

// readPrincipalList reads a qlist<uint32> of player identifiers.
func readPrincipalList(r *qtypes.Reader) ([]uint32, error) {
	n, err := r.ListLen()
	if err != nil {
		return nil, err
	}
	out := make([]uint32, 0, n)
	for i := 0; i < n; i++ {
		v, err := r.U32()
		if err != nil {
			return nil, err
		}
		out = append(out, v)
	}
	return out, nil
}

// pickPrincipals keeps the board rows belonging to the requested players, in
// board order rather than request order -- the reply is a ranked fragment, and
// listing it out of rank order would be reporting the ranks wrongly.
func pickPrincipals(board []LeaderboardEntry, wanted []uint32) []LeaderboardEntry {
	if len(wanted) == 0 {
		return nil
	}
	want := make(map[uint32]struct{}, len(wanted))
	for _, p := range wanted {
		want[p] = struct{}{}
	}

	var out []LeaderboardEntry
	for _, e := range board {
		if _, ok := want[e.Principal]; ok {
			out = append(out, e)
		}
	}
	return out
}

// pageEntries takes one window of a board by offset and size.
func pageEntries(board []LeaderboardEntry, offset, size uint32) []LeaderboardEntry {
	if offset >= uint32(len(board)) {
		return nil
	}
	board = board[offset:]
	if size < uint32(len(board)) {
		board = board[:size]
	}
	return board
}

// windowAround takes count rows centred on one player, sliding the window to
// stay inside the board so that a player near either end still gets a full one.
func windowAround(board []LeaderboardEntry, principal, count uint32) []LeaderboardEntry {
	if count == 0 || len(board) == 0 {
		return nil
	}
	if count > uint32(len(board)) {
		count = uint32(len(board))
	}

	at := -1
	for i, e := range board {
		if e.Principal == principal {
			at = i
			break
		}
	}
	if at < 0 {
		return board[:count]
	}

	start := at - int(count)/2
	if start < 0 {
		start = 0
	}
	if start+int(count) > len(board) {
		start = len(board) - int(count)
	}
	return board[start : start+int(count)]
}

// writeStatboardEntry writes the DDL's StatboardEntry: the player, their name
// and their figure, flat, with no structure header -- the same shape the
// HermesPlayerStats replies use and the console accepts.
func writeStatboardEntry(w *qtypes.Writer, e LeaderboardEntry) {
	w.U32(e.Principal)
	w.String(e.Name)
	w.U32(e.Score)
}

// writeLeaderboardEntries writes a qlist<LeaderboardEntry>: each row is its
// rank followed by its StatboardEntry.
func writeLeaderboardEntries(rows []LeaderboardEntry) []byte {
	w := qtypes.NewWriter()
	w.ListLen(len(rows))
	for _, e := range rows {
		w.U32(e.Rank)
		writeStatboardEntry(w, e)
	}
	return w.Bytes()
}
