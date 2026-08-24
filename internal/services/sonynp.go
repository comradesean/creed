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
}

// Service returns the RMC registration.
func (s *SonyNP) Service() *rmc.Service {
	return &rmc.Service{
		Protocol: rmc.ProtoSonyNP,
		Methods: map[uint32]rmc.MethodHandler{
			MethodSonyNPLookupSceNpIds: s.lookupSceNpIds,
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
