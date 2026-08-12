package services

import (
	"fmt"

	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

// MethodResolveHandles is method 1 of the unidentified protocol 0x53.
const MethodResolveHandles = 1

// StatsFollowUp implements protocol 0x53, whose purpose is not yet established.
//
// What is known, from observation rather than from the binary:
//
//   - It does not exist in the PC community server. That registry runs 0x01 to
//     0x32 and then 0x65 upward, so this is specific to this build.
//   - The client calls method 1 immediately after ReadPlayerStats, and repeats
//     the pair when the call is refused.
//   - The argument is a list of the container handles the statistics response
//     assigned. Confirmed by changing the handle and watching this call carry
//     the new value.
//
// So the client is asking the server to resolve something it named. What the
// answer should contain is unknown, and the response shape here is a guess
// being tested rather than an implementation.
type StatsFollowUp struct {
	// Reply selects which candidate response to send, so shapes can be tried
	// against the client without a rebuild.
	Reply string
}

// Service returns the RMC registration.
func (s *StatsFollowUp) Service() *rmc.Service {
	return &rmc.Service{
		Protocol: rmc.ProtoStatsFollowUp,
		Methods: map[uint32]rmc.MethodHandler{
			MethodResolveHandles: s.resolveHandles,
		},
		Names: map[uint32]string{
			MethodResolveHandles: "ResolveHandles",
		},
	}
}

func (s *StatsFollowUp) resolveHandles(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	r := qtypes.NewReader(req.Body)

	count, err := r.ListLen()
	if err != nil {
		return nil, fmt.Errorf("reading handle count: %w", err)
	}
	if count < 0 || count > 64 {
		return nil, fmt.Errorf("implausible handle count %d", count)
	}

	handles := make([]uint32, 0, count)
	for i := 0; i < count; i++ {
		h, err := r.U32()
		if err != nil {
			return nil, fmt.Errorf("reading handle %d: %w", i, err)
		}
		handles = append(handles, h)
	}

	ctx.Logger().Info("handles to resolve",
		"peer", ctx.Peer, "handles", fmt.Sprintf("%#x", handles),
		"trailing", r.Remaining(), "reply", s.Reply)

	w := qtypes.NewWriter()
	switch s.Reply {
	case "empty":
		// Nothing to report, expressed as a list of no elements.
		w.ListLen(0)

	case "echo":
		// One result per handle, each just the handle back.
		w.ListLen(len(handles))
		for _, h := range handles {
			w.U32(h)
		}

	case "none":
		// No body at all, as a call that only acknowledges would return.

	default:
		// A result per handle carrying a handle and a zeroed value, which is
		// the commonest shape for a resolve in this protocol family.
		w.ListLen(len(handles))
		for _, h := range handles {
			w.U32(h)
			w.U32(0)
		}
	}
	return w.Bytes(), nil
}
