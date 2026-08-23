package services

import (
	"context"
	"fmt"

	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

// MethodRequestProbeInitiation is NATTraversalRelay's method 1: a client
// asking the server to introduce it to one or more session peers it found
// through GameSession.
const MethodRequestProbeInitiation = 1

// MethodInitiateProbe is method 2: the server-initiated call this pushes into
// the target's own connection. Nothing here decodes it back -- it is built
// with a plain qtypes.Writer at the call site -- this constant exists so the
// method ID is named the same way everywhere it's spelled out.
const MethodInitiateProbe = 2

// NATTraversalRelay implements protocol 0x03: introducing two peers that
// found each other through GameSession, so they can attempt a direct
// connection. See docs/services.md's NATTraversalRelay section for the shape
// this is built from and how confirmed each part of it is.
type NATTraversalRelay struct {
	// Stations resolves a principal to its own registered addresses, which is
	// what gets handed to the target as "here is who's trying to reach you".
	Stations *Stations

	// Introduce pushes InitiateProbe into a currently-connected principal's
	// existing connection, carrying the caller's own station URL, and reports
	// whether that principal was connected at all. It is nil until the
	// gateway wires it up (see cmd/acbserver) -- the same pattern as
	// Privileges.Lookup and friends, except this one reaches into a live
	// connection rather than a database, since introducing a peer who is not
	// connected right now is meaningless.
	Introduce func(ctx context.Context, targetPID uint32, callerURL string) (bool, error)
}

// Service returns the RMC registration.
func (n *NATTraversalRelay) Service() *rmc.Service {
	return &rmc.Service{
		Protocol: rmc.ProtoNATTraversalRelay,
		Methods: map[uint32]rmc.MethodHandler{
			MethodRequestProbeInitiation: n.requestProbeInitiation,
		},
		Names: map[uint32]string{
			MethodRequestProbeInitiation: "RequestProbeInitiation",
		},
	}
}

// requestProbeInitiation handles RequestProbeInitiation(qlist<string>
// targetUrls) and returns nothing.
//
// For every target URL whose PID belongs to a currently connected client, the
// server pushes InitiateProbe to that client carrying the caller's own
// address, so the two clients can attempt to reach each other directly. A
// target that is not connected, or whose introduction fails, is silently
// skipped rather than failing the whole call -- ref/acb-rdv's
// NATTraversalService does the same, since one bad target among several
// should not stop the others from being introduced.
func (n *NATTraversalRelay) requestProbeInitiation(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	r := qtypes.NewReader(req.Body)

	count, err := r.ListLen()
	if err != nil {
		return nil, fmt.Errorf("reading target URL count: %w", err)
	}
	if count < 0 || count > 16 {
		return nil, fmt.Errorf("implausible target URL count %d", count)
	}

	var callerPID uint32
	if ctx.Account != nil {
		callerPID = ctx.Account.PID
	}

	var callerURL string
	if n.Stations != nil {
		if station, ok := n.Stations.ByPID(callerPID); ok {
			switch {
			case len(station.URLs) > 0:
				callerURL = station.URLs[0].String()
			case station.Public != nil:
				callerURL = station.Public.String()
			}
		}
	}

	for i := 0; i < count; i++ {
		target, err := r.StationURL()
		if err != nil {
			return nil, fmt.Errorf("reading target URL %d: %w", i, err)
		}
		targetPID := uint32(target.Int(qtypes.ParamPID))

		log := ctx.Logger().With("peer", ctx.Peer, "caller", callerPID, "target", targetPID)

		if targetPID == 0 || targetPID == callerPID {
			continue
		}
		if n.Introduce == nil {
			log.Warn("cannot introduce peers: no introduction path wired up")
			continue
		}
		if callerURL == "" {
			log.Warn("cannot introduce peers: caller has no registered station")
			continue
		}

		connected, err := n.Introduce(ctx.Context(), targetPID, callerURL)
		if err != nil {
			log.Warn("introduction failed", "err", err)
			continue
		}
		log.Info("probe initiation requested", "targetConnected", connected)
	}

	return nil, nil
}
