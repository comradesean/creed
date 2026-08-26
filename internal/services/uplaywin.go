package services

import (
	"context"
	"fmt"

	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

// UplayWin method IDs.
const (
	MethodUplayWinGetRewards = 5

	// MethodUplayWinGetUserToken is called at startup, before anything else on
	// this protocol, with an empty request body -- so it takes no arguments --
	// and its reply type is **exactly one string, and nothing else**.
	//
	// The name is adopted from an outside documentation set, which describes a
	// method of this service taking no parameters and returning a single
	// string token. That is precisely the shape recovered here independently,
	// from the client's own decoder, which is why it is used: no DDL tree for
	// UplayWin exists in any of the four binaries and no method-name string for
	// it does either, so the shape is all this project can confirm -- and the
	// shape matches exactly. The overlay's decoder makes a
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
	MethodUplayWinGetUserToken = 11

	// MethodUplayWinUnknown7 is asked by the overlay. Its request stub at
	// 0x13fb84 writes the method id and then one string and nothing else, and
	// the facade's matching REST template is Actions/{cultureName}/, so the
	// string is a culture name and the question is "every action, in this
	// language".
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
	MethodUplayWinUnknown7 = 7

	// MethodUplayWinSetActionCompleted is the game reporting one action the
	// player has just finished, the moment it happens.
	//
	// Observed for the first time on 2026-08-25, when a player completed a
	// first-time Uplay action during single player. Until then this server had
	// never seen a completion arrive at all, and docs/uplay.md said so: the
	// report existed in this service family and had simply never been provoked.
	// This is it.
	//
	// The body is two strings and nothing else:
	//
	//	0200 3100           "1"
	//	0600 656e2d5553 00  "en-US"
	//
	// -- an action code and a culture. One code, not a list, which is what
	// separates it from SetActionsCompleted (9): that one re-announces the
	// whole completed set at every login, this one reports a single new
	// completion as it is earned.
	//
	// **It is answered with the action, not with nothing.** The reply reader
	// wants one UplayAction; this server returned an RMC error for it until
	// now, which is the shape a client is least likely to handle on a call it
	// makes at the moment of an unlock.
	MethodUplayWinSetActionCompleted = 8

	// MethodUplayWinSetActionsCompleted is how the game tells the server which
	// Uplay actions the player has already completed. It is asked by the game
	// rather than the overlay, on the secure port during the boot sequence,
	// between Privileges.GetPrivileges and GetRewards.
	//
	// Its body decodes exactly, with no bytes left over:
	//
	//	01000000            a list of one
	//	0200 3100           "1"
	//	0600 656e2d5553 00  "en-US"
	//
	// so the signature is a list of action codes and a culture name.
	//
	// **The codes are the literal strings "1", "2", "3" and "4"**, and that is
	// read out of the game's own binary rather than guessed. EBOOT.elf builds
	// the command line it launches the Uplay overlay with out of a run of
	// adjacent string constants at 0x1c6ab20:
	//
	//	"1" "2" "3" "4" "-actionscompleted=\"" "," "\"" " -lng=%s"
	//	" -gameid=%s" "d2f9d73de80e4e10971ff979e9d25649" " -gamecode=%s" "ACB"
	//
	// -- four action codes, a separator and quotes to join them with, and the
	// language. That is the same pair this method carries, which is what says
	// the list is completed actions and not something else that happens to be
	// a list of strings. Four codes is also exactly how many Uplay actions this
	// title has.
	//
	// **It is a report, and this was previously recorded here as a read.** The
	// grounds for that were that the call fires on every boot, in the same
	// place, on a save where nothing new had been completed, always with the
	// same code -- none of which distinguishes a read from a catch-up sync. A
	// client that lets you complete actions offline has to re-announce the
	// whole completed set at every login, and re-announcing an unchanged set is
	// exactly what it would look like.
	//
	// The reply is the action list: the arm at 0x13f638 reaches 0x3f898c, the
	// same list reader method 7 uses.
	MethodUplayWinSetActionsCompleted = 9
)

// Unknown11Reply selected what method 11 answered with, back when its return
// type was unknown and had to be varied against a live client.
//
// The question is settled -- the method returns exactly one string (see
// MethodUplayWinGetUserToken) -- so the constants below no longer select an
// encoding: unknown11 answers with a string whichever one is set. The type is
// retained only so an old command line still runs.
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
	// CompleteActions records the actions the game reports as finished and
	// returns how many of them this call was the first to credit.
	//
	// The game re-reports its whole completed set at every login, so this is
	// called with the same codes repeatedly and must be idempotent. When nil
	// the report is logged and dropped.
	CompleteActions func(ctx context.Context, account *rmc.Account, codes []string) (int, error)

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
// the decoder. See MethodUplayWinUnknown7.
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
			MethodUplayWinGetRewards:          u.getRewards,
			MethodUplayWinUnknown7:            u.unknown7,
			MethodUplayWinSetActionCompleted:  u.setActionCompleted,
			MethodUplayWinSetActionsCompleted: u.setActionsCompleted,
			MethodUplayWinGetUserToken:        u.unknown11,
		},
		Names: map[uint32]string{
			MethodUplayWinGetRewards:          "GetRewards",
			MethodUplayWinUnknown7:            "Unknown7",
			MethodUplayWinSetActionsCompleted: "Unknown9",
			// Named for what it is rather than what it might do. Calling it
			// something plausible would make the logs read as though the
			// method were understood.
			MethodUplayWinGetUserToken: "GetUserToken",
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

// setActionCompleted records one action the player has just earned and answers
// with that action.
//
// The reply is a single UplayAction -- the same element the list methods write,
// without the list header. Answering with the action the client just named,
// marked completed, is the reply its reader is shaped for.
//
// An unknown code is still answered rather than refused. The catalogue this
// server serves is not authoritative -- its action names are invented, and only
// the codes are recovered -- so a code we do not recognise is more likely to be
// a gap here than a fault in the client, and an error reply to the call a
// player makes at the moment of an unlock is the worst time to find out.
func (u *UplayWin) setActionCompleted(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	r := qtypes.NewReader(req.Body)
	code, err := r.String()
	if err != nil {
		return nil, fmt.Errorf("reading the action code: %w", err)
	}
	culture, _ := r.String()

	credited := 0
	if u.CompleteActions != nil && code != "" {
		if credited, err = u.CompleteActions(ctx.Context(), ctx.Account, []string{code}); err != nil {
			ctx.Logger().Error("could not record a completed uplay action",
				"peer", ctx.Peer, "code", code, "err", err)
			credited = 0
		}
	}

	// Answer with the catalogue's entry for that code, marked completed. A code
	// with no entry is answered with the bare code, which is still a
	// well-formed action.
	answer := UplayAction{Code: code, Platforms: []UplayActionPlatform{{
		PlatformCode: "PS3", Completed: true,
	}}}
	known := false
	for _, a := range u.actions(ctx) {
		if a.Code == code {
			answer = a
			known = true
			for i := range answer.Platforms {
				answer.Platforms[i].Completed = true
			}
			if len(answer.Platforms) == 0 {
				answer.Platforms = []UplayActionPlatform{{PlatformCode: "PS3", Completed: true}}
			}
			break
		}
	}

	ctx.Logger().Info("uplay action completed",
		"peer", ctx.Peer, "code", code, "culture", culture,
		"known", known, "newlyCredited", credited, "name", answer.Name)

	return writeUplayAction(answer), nil
}

// writeUplayAction writes one action, the element the list methods repeat.
func writeUplayAction(a UplayAction) []byte {
	w := qtypes.NewWriter()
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
	return w.Bytes()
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
func (u *UplayWin) setActionsCompleted(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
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

	// Record what the client says it has finished. Each code is reported on
	// every login, so completing one twice must be harmless -- the store makes
	// the grant once and says whether this call was the one that made it.
	credited := 0
	if u.CompleteActions != nil && len(codes) > 0 {
		first, err := u.CompleteActions(ctx.Context(), ctx.Account, codes)
		if err != nil {
			ctx.Logger().Error("could not record completed uplay actions",
				"peer", ctx.Peer, "codes", codes, "err", err)
		} else {
			credited = first
		}
	}

	// The reply is the action list, which is the shape its reply reader
	// expects. It is not filtered by the codes: the client is telling us what
	// it has done, not asking about those specific actions.
	actions := u.actions(ctx)

	ctx.Logger().Info("uplay actions reported complete",
		"peer", ctx.Peer, "codes", codes, "culture", culture,
		"newlyCredited", credited, "answered", len(actions))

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
		w.String(u.Unknown11Value)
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
