package services

import (
	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

// SonyNP method IDs.
const (
	MethodSonyNPLookupSceNpIds     = 1
	MethodSonyNPLookupPrincipalIds = 2
)

// sceNpIdSize is the size of Sony's SceNpId structure.
//
// The client copies exactly nine words out of each map value and never consults
// a length, so anything shorter is read past.
const sceNpIdSize = 36

// SonyNP implements protocol 0x53, which exists only on the console build.
//
// It translates between Quazal principal identifiers and PlayStation Network
// identities. The client calls it after reading player statistics, to resolve
// the principals that response named.
type SonyNP struct {
	// Names resolves a principal to a PlayStation Network online ID. When nil,
	// or when it reports nothing, the client is given a zeroed identity, which
	// it treats as an absent entry rather than an error.
	Names func(pid uint32) (string, bool)

	// Principals is the reverse: a network online ID to the principal this
	// server allocated for it. When nil, or when it reports nothing, that
	// identity is left out of the reply.
	//
	// This is the direction a client needs before it can ask about anyone but
	// itself. Its own friend list is PlayStation Network identities; every
	// protocol that takes a list of players -- AC2RomeLeaderboard's
	// GetFriendScores and GetPlayerRanks among them -- takes principals. This
	// call is the only bridge between the two.
	Principals func(name string) (uint32, bool)
}

// Service returns the RMC registration.
func (s *SonyNP) Service() *rmc.Service {
	return &rmc.Service{
		Protocol: rmc.ProtoSonyNP,
		Methods: map[uint32]rmc.MethodHandler{
			MethodSonyNPLookupSceNpIds:     s.lookupSceNpIds,
			MethodSonyNPLookupPrincipalIds: s.lookupPrincipalIds,
		},
		Names: map[uint32]string{
			MethodSonyNPLookupSceNpIds:     "LookupSceNpIds",
			MethodSonyNPLookupPrincipalIds: "LookupPrincipalIds",
		},
	}
}

// lookupSceNpIds handles LookupSceNpIds(qlist<u32> pids) and returns a map of
// principal to SceNpId.
//
// Omitting a principal is not an error: the client's map inserts a zeroed entry
// on a miss.
func (s *SonyNP) lookupSceNpIds(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	pids, err := readPIDList(qtypes.NewReader(req.Body), "principal")
	if err != nil {
		return nil, err
	}

	type entry struct {
		pid  uint32
		name string
	}
	var resolved []entry
	for _, pid := range pids {
		name := ""
		if s.Names != nil {
			if n, ok := s.Names(pid); ok {
				name = n
			}
		}
		if name == "" && ctx.Account != nil && ctx.Account.PID == pid {
			name = ctx.Account.Name
		}
		if name != "" {
			resolved = append(resolved, entry{pid, name})
		}
	}

	ctx.Logger().Info("network identities requested",
		"peer", ctx.Peer, "principals", pids, "resolved", len(resolved))

	w := qtypes.NewWriter()
	w.ListLen(len(resolved))
	for _, e := range resolved {
		w.U32(e.pid)
		w.QBuffer(sceNpID(e.name))
	}
	return w.Bytes(), nil
}

// lookupPrincipalIds handles LookupPrincipalIds(std_list<qBuffer> npids) and
// returns a map of SceNpId to principal.
//
// The key is echoed back exactly as it arrived rather than rebuilt from the
// name. The client looks the reply up in its own map by the identity it sent,
// so a key that differs by a single byte -- a padding byte this server does not
// know the meaning of, say -- is a key that never matches, and the lookup
// silently finds nothing.
//
// An identity this server has never seen is left out, the same way an
// unresolvable principal is left out of LookupSceNpIds: a missing entry is a
// player who has not played here, which is an ordinary thing for a friend list
// to contain.
func (s *SonyNP) lookupPrincipalIds(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	r := qtypes.NewReader(req.Body)
	n, err := r.ListLen()
	if err != nil {
		return nil, err
	}

	type entry struct {
		npid []byte
		pid  uint32
	}
	var (
		resolved []entry
		asked    []string
	)
	for i := 0; i < n; i++ {
		npid, err := r.QBuffer()
		if err != nil {
			return nil, err
		}
		name := onlineIDFrom(npid)
		if name == "" {
			continue
		}
		asked = append(asked, name)

		pid := uint32(0)
		if s.Principals != nil {
			if p, ok := s.Principals(name); ok {
				pid = p
			}
		}
		// The caller's own identity is known from the session even when no
		// registry is wired, which is what makes "where do I rank" answerable
		// on a server with nothing else set up.
		if pid == 0 && ctx.Account != nil && ctx.Account.Name == name {
			pid = ctx.Account.PID
		}
		if pid != 0 {
			resolved = append(resolved, entry{npid, pid})
		}
	}

	ctx.Logger().Info("principals requested",
		"peer", ctx.Peer, "names", asked, "resolved", len(resolved))

	w := qtypes.NewWriter()
	w.ListLen(len(resolved))
	for _, e := range resolved {
		w.QBuffer(e.npid)
		w.U32(e.pid)
	}
	return w.Bytes(), nil
}

// onlineIDFrom reads the online ID out of a SceNpId: the leading sixteen bytes,
// cut at the first NUL. A shorter buffer is read as far as it goes rather than
// rejected -- the length is the client's to declare, and this server has no
// reason to insist on 36 bytes when only the name is being read.
func onlineIDFrom(npid []byte) string {
	if len(npid) > 16 {
		npid = npid[:16]
	}
	for i, b := range npid {
		if b == 0 {
			return string(npid[:i])
		}
	}
	return string(npid)
}

// sceNpID builds Sony's SceNpId for an online name.
//
// Layout: a sixteen-byte name, a terminator, three bytes of padding, then
// eight bytes whose purpose is unconfirmed (the .ksy calls them
// unknown_opt rather than asserting "options") and eight reserved, making 36
// in total.
func sceNpID(name string) []byte {
	out := make([]byte, sceNpIdSize)
	if len(name) > 16 {
		name = name[:16]
	}
	copy(out, name)
	return out
}
