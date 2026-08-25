package services

import (
	"context"

	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

// Virgin method IDs.
const MethodVirginSendInformation = 1

// VirginSession is one multiplayer session report.
//
// Begin and End are the packed Quazal datetime words as they arrived. They are
// not decoded here: nothing reads them back, and passing on the number that was
// sent keeps the decision reversible if the packing is later read differently.
type VirginSession struct {
	PID             uint32
	SessionID       uint64
	Begin           uint64
	End             uint64
	Host            bool
	HasQuit         bool
	UniquePlayerMax int32
	GameMode        int8
	Platform        int8
	Score           int32
	KillNumber      int32
}

// Virgin implements protocol 0x76, a per-session report the multiplayer game
// makes about itself.
//
// The protocol exists only in the 01.05 title update -- the disc build has no
// trace of it -- which is why it appeared here only once the update was
// installed. Its single method's dispatcher accepts one method id and errors on
// anything else, matching every call observed.
type Virgin struct {
	// Record persists one report. When nil the report is logged and dropped.
	Record func(ctx context.Context, s VirginSession) error
}

// Service returns the RMC registration.
func (v *Virgin) Service() *rmc.Service {
	return &rmc.Service{
		Protocol: rmc.ProtoVirgin,
		Methods: map[uint32]rmc.MethodHandler{
			MethodVirginSendInformation: v.sendInformation,
		},
		Names: map[uint32]string{
			MethodVirginSendInformation: "SendVirginInformation",
		},
	}
}

// sendInformation records one session report.
//
// Nothing is returned: the client reads no reply, and a storage failure is
// logged rather than raised for the same reason it is on the other write-only
// calls -- an RMC error would reach nobody.
//
// The report carries an explicit pid, and it is not what the row is filed
// under. The session says who is calling; a report naming someone else is
// logged as worth seeing rather than obeyed, the same stance taken on the
// registration ticket and the single-player stats.
func (v *Virgin) sendInformation(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	s, err := decodeVirginSession(req.Body)
	if err != nil {
		ctx.Logger().Warn("session report did not decode",
			"peer", ctx.Peer, "bytes", len(req.Body), "err", err)
		return nil, nil
	}

	principal := uint32(0)
	if ctx.Account != nil {
		principal = ctx.Account.PID
	}
	if s.PID != 0 && principal != 0 && s.PID != principal {
		ctx.Logger().Warn("a session report names a different player than the session",
			"peer", ctx.Peer, "session", principal, "claimed", s.PID,
			"note", "filed under the session")
	}

	stored := false
	if v.Record != nil && principal != 0 {
		filed := s
		filed.PID = principal
		if err := v.Record(ctx.Context(), filed); err != nil {
			ctx.Logger().Error("could not store a session report",
				"peer", ctx.Peer, "principal", principal, "sessionID", s.SessionID, "err", err)
		} else {
			stored = true
		}
	}

	// "open" is the report the client makes when a session starts: end is left
	// zero and the outcome fields are not filled in yet.
	phase := "close"
	if s.End == 0 {
		phase = "open"
	}

	ctx.Logger().Info("session reported",
		"peer", ctx.Peer, "principal", principal, "sessionID", s.SessionID,
		"phase", phase, "host", s.Host, "hasQuit", s.HasQuit,
		"gameMode", s.GameMode, "players", s.UniquePlayerMax,
		"score", s.Score, "kills", s.KillNumber, "stored", stored)

	return nil, nil
}

// decodeVirginSession reads the 44-byte report.
//
// The layout is confirmed against every captured body: each decodes with no
// bytes left over and the fields carry values that agree with each other -- an
// opening report with end zero and no outcome, a closing report for the same
// session id with end filled and hasQuit set, and a finished match carrying a
// score and a kill count.
func decodeVirginSession(body []byte) (VirginSession, error) {
	var s VirginSession
	r := qtypes.NewReader(body)

	var err error
	if s.PID, err = r.U32(); err != nil {
		return s, err
	}
	if s.SessionID, err = r.U64(); err != nil {
		return s, err
	}
	if s.Begin, err = r.U64(); err != nil {
		return s, err
	}
	if s.End, err = r.U64(); err != nil {
		return s, err
	}
	if s.Host, err = r.Bool(); err != nil {
		return s, err
	}
	if s.HasQuit, err = r.Bool(); err != nil {
		return s, err
	}
	v32, err := r.U32()
	if err != nil {
		return s, err
	}
	s.UniquePlayerMax = int32(v32)

	mode, err := r.U8()
	if err != nil {
		return s, err
	}
	s.GameMode = int8(mode)

	platform, err := r.U8()
	if err != nil {
		return s, err
	}
	s.Platform = int8(platform)

	if v32, err = r.U32(); err != nil {
		return s, err
	}
	s.Score = int32(v32)

	if v32, err = r.U32(); err != nil {
		return s, err
	}
	s.KillNumber = int32(v32)

	return s, nil
}
