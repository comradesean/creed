package services

import (
	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

// TrackingExt method IDs.
const MethodTrackingExtIsSessionActive = 1

// TrackingExt implements protocol 0x6F.
type TrackingExt struct{}

// Service returns the RMC registration.
func (t *TrackingExt) Service() *rmc.Service {
	return &rmc.Service{
		Protocol: rmc.ProtoTrackingExt,
		Methods: map[uint32]rmc.MethodHandler{
			MethodTrackingExtIsSessionActive: t.isTrackingSessionActive,
		},
		Names: map[uint32]string{
			MethodTrackingExtIsSessionActive: "IsTrackingSessionActive",
		},
	}
}

// isTrackingSessionActive reports whether the telemetry session the client
// opened is still live.
//
// The reference server answers yes unconditionally, and that is what is
// reproduced here. Answering no seemed harmless — nothing reads the telemetry —
// but it is the client's own session being described, and telling it the
// session it just opened does not exist is a different statement from telling
// it telemetry is switched off. The statistics we then discard cost nothing.
func (t *TrackingExt) isTrackingSessionActive(ctx *rmc.Context, _ *rmc.Message) ([]byte, error) {
	ctx.Logger().Info("tracking session queried", "peer", ctx.Peer, "active", true)
	return qtypes.NewWriter().Bool(true).Bytes(), nil
}
