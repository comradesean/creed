package services

import (
	"context"

	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

// UplayWin method IDs.
const MethodGetRewards = 5

// UbiNews method IDs.
const MethodGetNewsChannel = 1

// TrackingExt method IDs.
const MethodIsTrackingSessionActive = 1

// Gathering is Quazal's base type for anything players congregate around: a
// news channel, a chat room or a game session.
//
// The layout below is established rather than inherited: the client's decoder
// at 0x13d79a0 reads these fields in this order at these widths, and its
// encoder at 0x13d7af0 is the exact mirror.
//
// The four numeric fields after the participant counts are a different matter.
// Nothing in the binary tests ParticipationPolicy, PolicyArgument, Flags or
// State -- there is no comparison against any of them, and no participation
// policy enum exists in the executable at all. The values we send come from the
// PC reference server and cannot be verified here; they work because they are
// never inspected. Two are at least corroborated as what the client itself
// would write: SetDefaults at 0x13d7774 stores policy 1, and NewsChannel::Reset
// at 0x13e6e8c overrides it to 9 and sets flags bit 0 at 0x13e6e78.
type Gathering struct {
	ID                  uint32
	OwnerPID            uint32
	HostPID             uint32
	MinParticipants     uint16
	MaxParticipants     uint16
	ParticipationPolicy uint32
	PolicyArgument      uint32
	Flags               uint32
	State               uint32
	Description         string
}

func (g *Gathering) write(w *qtypes.Writer) {
	w.U32(g.ID)
	w.U32(g.OwnerPID)
	w.U32(g.HostPID)
	w.U16(g.MinParticipants)
	w.U16(g.MaxParticipants)
	w.U32(g.ParticipationPolicy)
	w.U32(g.PolicyArgument)
	w.U32(g.Flags)
	w.U32(g.State)
	w.String(g.Description)
}

// UplayWin implements protocol 0x78.
//
// It reports which Uplay rewards the player owns. The client asks during
// startup and blocks on the answer, so it has to be served.
//
// This is the only way a purchase reaches the game. The browser overlay does
// the buying over HTTP, in a separate process, and never hands the result back
// in band -- the game simply re-asks here the next time it starts. So what this
// returns has to come from the same place the overlay wrote to.
type UplayWin struct {
	// Rewards is served when there is no Lookup, and to players we cannot
	// identify.
	Rewards []UplayReward

	// Lookup returns what a principal owns. It is nil until a player database
	// is configured.
	Lookup func(ctx context.Context, principal uint32) ([]UplayReward, error)
}

// UplayReward is one redeemable item.
type UplayReward struct {
	Code           string
	Name           string
	Description    string
	Value          uint32
	RewardTypeName string
	GameCode       string
	Platforms      []UplayRewardPlatform
}

// UplayRewardPlatform records whether a reward was redeemed on a platform.
type UplayRewardPlatform struct {
	PlatformCode string
	Purchased    bool
}

// NewUplayWin builds the service with no rewards.
//
// An empty list means the player has redeemed nothing, which is accurate for a
// player who has bought nothing and keeps the client moving either way. The
// entitlements that gate multiplayer content are delivered through Privileges
// instead; these five codes gate single-player unlocks.
func NewUplayWin() *UplayWin { return &UplayWin{} }

// Service returns the RMC registration.
func (u *UplayWin) Service() *rmc.Service {
	return &rmc.Service{
		Protocol: rmc.ProtoUplayWin,
		Methods: map[uint32]rmc.MethodHandler{
			MethodGetRewards: u.getRewards,
		},
		Names: map[uint32]string{
			MethodGetRewards: "GetRewards",
		},
	}
}

func (u *UplayWin) getRewards(ctx *rmc.Context, _ *rmc.Message) ([]byte, error) {
	rewards := u.Rewards
	if u.Lookup != nil && ctx.Account != nil {
		owned, err := u.Lookup(ctx.Context(), ctx.Account.PID)
		if err != nil {
			// Answer with nothing rather than failing the call. The client
			// blocks on this during startup, and a player who briefly appears
			// to own nothing recovers at the next boot; one that never gets
			// past the loading screen does not.
			ctx.Logger().Error("reading owned uplay rewards failed", "peer", ctx.Peer, "err", err)
		} else {
			rewards = owned
		}
	}

	ctx.Logger().Info("uplay rewards requested", "peer", ctx.Peer, "count", len(rewards))

	w := qtypes.NewWriter()
	w.ListLen(len(rewards))
	for _, r := range rewards {
		w.String(r.Code)
		w.String(r.Name)
		w.String(r.Description)
		w.U32(r.Value)
		w.String(r.RewardTypeName)
		w.String(r.GameCode)
		w.ListLen(len(r.Platforms))
		for _, p := range r.Platforms {
			w.String(p.PlatformCode)
			w.Bool(p.Purchased)
		}
	}
	return w.Bytes(), nil
}

// UbiNews implements protocol 0x21.
//
// Unlike the other news calls this returns a single channel rather than a list,
// so an empty answer is not available: the structure has to be present even
// when there is nothing to announce.
type UbiNews struct{}

// Service returns the RMC registration.
func (n *UbiNews) Service() *rmc.Service {
	return &rmc.Service{
		Protocol: rmc.ProtoUbiNews,
		Methods: map[uint32]rmc.MethodHandler{
			MethodGetNewsChannel: n.getNewsChannel,
		},
		Names: map[uint32]string{
			MethodGetNewsChannel: "GetNewsChannel",
		},
	}
}

// participationPolicyNewsChannel is the policy a news channel is published
// with. The policies are numbered from one, and this is the last of them.
const participationPolicyNewsChannel = 9

func (n *UbiNews) getNewsChannel(ctx *rmc.Context, _ *rmc.Message) ([]byte, error) {
	var pid uint32
	if ctx.Account != nil {
		pid = ctx.Account.PID
	}
	ctx.Logger().Info("news channel requested", "peer", ctx.Peer, "owner", pid)

	// These values follow the reference server exactly. The channel is
	// described rather than invented because the client may well construct it
	// by class name, and an approximation is no use if it does.
	channel := Gathering{
		ID:                  2,
		OwnerPID:            pid,
		MaxParticipants:     64,
		ParticipationPolicy: participationPolicyNewsChannel,
		Flags:               1,
		Description:         "Description",
	}

	w := qtypes.NewWriter()
	channel.write(w)
	w.String("Name")
	w.String("UbiNews")
	w.String("en-US")
	// Not subscribable: there is nothing to subscribe to, and offering it would
	// invite a call we do not implement.
	w.Bool(false)
	return w.Bytes(), nil
}

// TrackingExt implements protocol 0x6F.
type TrackingExt struct{}

// Service returns the RMC registration.
func (t *TrackingExt) Service() *rmc.Service {
	return &rmc.Service{
		Protocol: rmc.ProtoTrackingExt,
		Methods: map[uint32]rmc.MethodHandler{
			MethodIsTrackingSessionActive: t.isTrackingSessionActive,
		},
		Names: map[uint32]string{
			MethodIsTrackingSessionActive: "IsTrackingSessionActive",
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
