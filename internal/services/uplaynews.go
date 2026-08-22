package services

import (
	"context"
	"fmt"

	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

// UplayWin method IDs.
const (
	MethodGetRewards = 5

	// MethodUnknown11 is called at startup, before anything else on this
	// protocol, with an empty request body -- so it takes no arguments.
	//
	// Its name is not recovered -- UplayWin has no DDL tree in any binary and
	// the PC reference server never implements it -- but its reply type is:
	// **exactly one string, and nothing else**. The overlay's decoder makes a
	// single string read with a loop bound of one, and the string reader
	// validates nothing beyond having enough bytes left, so any well-formed
	// string is accepted, including an empty one. The value is kept on the
	// RendezVous services object; what it means there is still unknown.
	//
	// That retires a long and wrong theory. Several replies were judged
	// "rejected" because the overlay fell silent afterwards, and a wedged state
	// word was blamed. The silence was normal: the login page makes no network
	// call of its own, so quiet after a reply says nothing about whether the
	// reply was liked. Two of the shapes that were doubted are ones the decoder
	// demonstrably accepts.
	MethodUnknown11 = 11

	// MethodUnknown7 is asked by the overlay. Its request stub at 0x13fb84
	// writes the method id and then one string and nothing else, and the
	// facade's matching REST template is Actions/{cultureName}/, so the string
	// is a culture name and the question is "every action, in this language".
	//
	// Its reply type was read from the decoder arm at 0x13f610, through
	// 0x3fa2e4 and 0x3f898c to the element reader at 0x170710. It is a list of
	// the same structure GetRewards returns, minus RewardTypeName and with a
	// third string on each platform entry:
	//
	//	u32 count
	//	    per action: string code, string name, string description,
	//	                u32 value, string gameCode,
	//	                u32 platformCount,
	//	                per platform: string code, bool completed, string ?
	//
	// The layout is read. The field meanings are inferred, from the structure
	// matching GetRewards field for field and the browser facade's own
	// achievement type carrying the same names in the same order. The third
	// string on the platform entry matches nothing we serve over REST; see
	// UplayActionPlatform.Unknown.
	//
	// This is how the overlay learns which actions the player has completed,
	// which is what its Uplay unit balance is earned from, which is what buys
	// the rewards GetRewards then reports to the game.
	MethodUnknown7 = 7

	// MethodUnknown9 is asked by the game rather than the overlay, on the
	// secure port during the boot sequence, between Privileges.GetPrivileges
	// and GetRewards. It is routine: every session since it was first noticed
	// has made the call, on the same save, with no reward granted in any of
	// them. Neither a grant nor a fresh save summons it, though both were
	// claimed to at different points.
	//
	// Its body decodes exactly, with no bytes left over:
	//
	//	01000000            a list of one
	//	0200 3100           "1"
	//	0600 656e2d5553 00  "en-US"
	//
	// so the signature is a list of codes and a culture name. That pairing is
	// the browser facade's own -- its REST templates take ?gCode= and
	// {cultureName} together -- and the call sits directly before GetRewards,
	// which is how the facade pairs actions with the rewards they unlock.
	//
	// Its reply shape is no longer a guess. The arm at 0x13f638 reaches
	// 0x3f898c, the same list reader method 7 uses, so it returns the same list
	// of actions -- which is why it is now answered with the same list rather
	// than the empty one it used to get. It is a read, not a report: nothing
	// about it tells the server anything.
	//
	// The codes it asks with remain unexplained. The one observed was "1",
	// which matches neither the content game code nor the catalog's, so they
	// are logged and not filtered on.
	MethodUnknown9 = 9
)

// Unknown11Reply selects what method 11 answers with.
//
// The return type is unknown, so this exists to be varied against a live
// client rather than guessed at once. Every option below is a plausible
// encoding of "nothing is wrong": the RMC header carries success separately,
// so the body is purely the return value and an empty one is a valid void.
type Unknown11Reply string

const (
	// Unknown11Empty answers with no body: a method returning void.
	Unknown11Empty Unknown11Reply = "empty"

	// Unknown11Zero answers with a zero uint32. That is also an empty list,
	// since a list is a count followed by its elements.
	Unknown11Zero Unknown11Reply = "zero"

	// Unknown11Success answers with Quazal's generic success code, for a
	// method returning qresult.
	Unknown11Success Unknown11Reply = "success"

	// Unknown11True and Unknown11False answer with a single bool.
	Unknown11True  Unknown11Reply = "true"
	Unknown11False Unknown11Reply = "false"

	// Unknown11String answers with an empty string, the remaining shape a
	// single output value can take.
	Unknown11String Unknown11Reply = "string"
)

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
// Nothing in the binary tests ParticipationPolicy, UnknownPolicyArgument,
// UnknownFlags or UnknownState -- there is no comparison against any of them,
// and no participation policy enum exists in the executable at all. The
// values we send come from the PC reference server and cannot be verified
// here; they work because they are never inspected. Two are at least
// corroborated as what the client itself would write: SetDefaults at
// 0x13d7774 stores policy 1, and NewsChannel::Reset at 0x13e6e8c overrides it
// to 9 and sets flags bit 0 at 0x13e6e78.
type Gathering struct {
	ID                    uint32
	OwnerPID              uint32
	HostPID               uint32
	MinParticipants       uint16
	MaxParticipants       uint16
	ParticipationPolicy   uint32
	UnknownPolicyArgument uint32
	UnknownFlags          uint32
	UnknownState          uint32
	Description           string
}

func (g *Gathering) write(w *qtypes.Writer) {
	w.U32(g.ID)
	w.U32(g.OwnerPID)
	w.U32(g.HostPID)
	w.U16(g.MinParticipants)
	w.U16(g.MaxParticipants)
	w.U32(g.ParticipationPolicy)
	w.U32(g.UnknownPolicyArgument)
	w.U32(g.UnknownFlags)
	w.U32(g.UnknownState)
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

	// Actions is the whole action catalog with nothing marked completed. It is
	// served when there is no ActionLookup, and to callers we cannot identify.
	//
	// Unlike Rewards, an empty list here is not the honest answer for a player
	// we know nothing about: which actions exist is content, not progress, and
	// a player who has completed none of them should still be shown the list of
	// what there is to do.
	Actions []UplayAction

	// ActionLookup returns the catalog with a principal's completions marked.
	// It is nil until a player database is configured.
	ActionLookup func(ctx context.Context, principal uint32) ([]UplayAction, error)

	// Registrations is where UbiAccountManagement records a console that has
	// just created an account. Method 7 is the only reader: its reply's length
	// is what tells the link app's welcome page whether to congratulate the
	// player on a new account or welcome them back. Nil answers method 7 with
	// the catalog as it always did, which reads as "new account" every time.
	Registrations *NewRegistrations

	// Unknown11 selected the encoding method 11 answered with, back when the
	// type was unknown. It is kept so an old command line still runs.
	Unknown11 Unknown11Reply

	// Unknown11Value is the string method 11 answers with. The type is settled;
	// the meaning of the value is not, so it is left open to vary.
	Unknown11Value string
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

// UplayAction is one thing a player can do to earn Uplay units.
//
// This is the reward structure with the reward's type name removed. The names
// below are the browser facade's own, taken from the REST achievement type the
// overlay reads over HTTP; the wire layout they are attached to was read from
// the decoder. See MethodUnknown7.
type UplayAction struct {
	Code        string
	Name        string
	Description string

	// Value is what completing the action pays, in Uplay units. The overlay
	// shows it beside the action so the player can see what a purchase is
	// worth working towards.
	Value uint32

	GameCode  string
	Platforms []UplayActionPlatform
}

// UplayActionPlatform records whether an action was completed on a platform.
type UplayActionPlatform struct {
	PlatformCode string
	Completed    bool

	// Unknown is a third string the decoder reads after Completed, which the
	// reward's platform entry does not have and nothing we serve over REST
	// corresponds to. What the overlay does with it is not established, so it
	// is sent empty: an empty string decodes exactly as well as any other, and
	// filling it with a value chosen to look plausible would put a guess where
	// the overlay might be reading a date or a key.
	Unknown string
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
			MethodUnknown7:   u.unknown7,
			MethodUnknown9:   u.unknown9,
			MethodUnknown11:  u.unknown11,
		},
		Names: map[uint32]string{
			MethodGetRewards: "GetRewards",
			MethodUnknown7:   "Unknown7",
			MethodUnknown9:   "Unknown9",
			// Named for what it is rather than what it might do. Calling it
			// something plausible would make the logs read as though the
			// method were understood.
			MethodUnknown11: "Unknown11",
		},
	}
}

// unknown7 answers method 7, which only the link app asks, and answers it with
// the action catalog when this console has just registered and with nothing when
// it has not.
//
// **The count is the whole answer.** The link app issues this once, from its
// registration tail and its sign-in tail, and the completion callback at
// 0x13EF94 stores `count != 0` into the controller at +0x6C and frees the list
// without reading an element. That byte picks the welcome page's text: non-empty
// gives "Congratulations, you now have your very own Ubisoft account!" over
// "you've just earned 10 Uplay Units", empty gives the returning player's
// "Thanks for playing with us!". Since the client asks the identical question
// from both paths, the server is the only thing that can tell them apart, which
// is what NewRegistrations is for.
//
// It was recorded here as the call the overlay learns its completed actions
// from. It is not: across eleven captured sessions method 7 appears only in the
// two where the link app ran, and never in the nine without, while method 9 --
// which answers with the same list -- appears in every one. So emptying this
// costs the overlay nothing.
//
// The culture name is decoded and logged rather than acted on. There is one
// catalog and it is written in one language, so translating on it would mean
// inventing text; recording what was asked for at least says whether the
// overlay ever asks for anything but en-US.
func (u *UplayWin) unknown7(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	culture, _ := qtypes.NewReader(req.Body).String()

	// Without somewhere to have recorded it, the two cases cannot be told apart,
	// so the catalog goes out as it always did. That reads as "new account"
	// every time, which is the behaviour this replaced -- wrong, but no more
	// wrong than before, and better than telling a genuinely new player their
	// account is old.
	registered := u.Registrations == nil
	if u.Registrations != nil && ctx.Account != nil {
		registered = u.Registrations.Take(ctx.Account.PID)
	}

	var actions []UplayAction
	if registered {
		actions = u.actions(ctx)
	}

	ctx.Logger().Info("uplay actions requested",
		"peer", ctx.Peer, "culture", culture, "count", len(actions),
		"justRegistered", registered,
		"note", "only the link app asks this, and only the count is read: it picks the new-account welcome text over the returning one")

	return writeUplayActions(actions), nil
}

// actions is the catalog with this player's completions marked, or the plain
// catalog when there is nobody to mark it for.
func (u *UplayWin) actions(ctx *rmc.Context) []UplayAction {
	if u.ActionLookup == nil || ctx.Account == nil {
		return u.Actions
	}
	completed, err := u.ActionLookup(ctx.Context(), ctx.Account.PID)
	if err != nil {
		// Fall back to the catalog with nothing marked, for the reason
		// getRewards answers with nothing: understating a player's progress is
		// recoverable at the next call, and an error reply to a startup call
		// may not be.
		ctx.Logger().Error("reading completed uplay actions failed", "peer", ctx.Peer, "err", err)
		return u.Actions
	}
	return completed
}

// writeUplayActions writes the action list methods 7 and 9 share.
func writeUplayActions(actions []UplayAction) []byte {
	w := qtypes.NewWriter()
	w.ListLen(len(actions))
	for _, a := range actions {
		w.String(a.Code)
		w.String(a.Name)
		w.String(a.Description)
		w.U32(a.Value)
		w.String(a.GameCode)
		w.ListLen(len(a.Platforms))
		for _, p := range a.Platforms {
			w.String(p.PlatformCode)
			w.Bool(p.Completed)
			w.String(p.Unknown)
		}
	}
	return w.Bytes()
}

// unknown9 answers method 9.
//
// The arguments are decoded and logged rather than acted on, because what the
// call is for is not established. Answering an empty list is a guess; the
// justification is only that the previous behaviour was an error reply, and an
// error is very unlikely to be right.
func (u *UplayWin) unknown9(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	r := qtypes.NewReader(req.Body)
	n, _ := r.ListLen()
	codes := make([]string, 0, n)
	for range n {
		code, err := r.String()
		if err != nil {
			break
		}
		codes = append(codes, code)
	}
	culture, _ := r.String()

	// The same list method 7 answers with. Which of the codes were asked for is
	// logged rather than filtered on: they do not match the game code anything
	// else here uses -- the one observed was "1" -- so filtering by them would
	// be filtering by a value whose meaning is not established, and an empty
	// list is a worse answer than a complete one.
	actions := u.actions(ctx)

	ctx.Logger().Info("uplay method 9 asked",
		"peer", ctx.Peer, "codes", codes, "culture", culture, "answered", len(actions),
		"note", "answered with the action list, which is the shape its reply reader expects")

	return writeUplayActions(actions), nil
}

// unknown11 answers method 11.
//
// The request body is logged whole. It has been empty every time so far, and a
// day when it is not is the day we learn the method takes arguments.
func (u *UplayWin) unknown11(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	reply := u.Unknown11
	if reply == "" {
		reply = Unknown11Empty
	}

	// Every mode below the string is kept only so an old command line still
	// runs; the type is settled and a string is the answer. They are logged as
	// what they are so a run made with one is not mistaken for a fair test.
	w := qtypes.NewWriter()
	switch reply {
	case Unknown11String, Unknown11Empty:
		w.String(string(u.Unknown11Value))
	default:
		w.String("")
	}
	body := w.Bytes()

	ctx.Logger().Info("uplay method 11 answered",
		"peer", ctx.Peer,
		"value", u.Unknown11Value,
		"requestBody", fmt.Sprintf("%x", req.Body),
		"responseBody", fmt.Sprintf("%x", body),
		"note", "one string, which the overlay keeps but whose meaning is not established")
	return body, nil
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

// NewsChannelID is the Gathering identifier the news channel is published
// under, and the value the reference server uses.
//
// It is not decoration: the client quotes it straight back as the recipient
// identifier on News.GetNumberOfNews and News.GetNewsHeaders, which is what
// joins the two protocols. Publishing 1 here made the client ask about
// recipient 1; publishing 2 makes it ask about 2.
const NewsChannelID = 2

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
		ID:                  NewsChannelID,
		OwnerPID:            pid,
		MaxParticipants:     64,
		ParticipationPolicy: participationPolicyNewsChannel,
		UnknownFlags:        1,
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
