package services

import (
	"context"
	"fmt"
	"strings"

	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
	"github.com/comradesean/acb-server/internal/ubiid"
)

// UbiAccountManagement method IDs.
//
// Only GetAccount is recovered from the client's own DDL, because this protocol
// has none embedded -- the client for it is hand-written. Methods 1 and 4 were
// recovered by disassembling the Uplay browser's account screen: its
// "Create account" button reaches 0x2fe3e0, which sets protocol 0x1D method 1,
// and its "Login" button reaches 0x2fdb04, which sets method 4 and writes two
// strings.
//
// The rest keep numeric names on purpose. Naming them would put a guess in the
// source dressed as a reading, and the client carries no method names for this
// protocol at all.
const (
	MethodUbiCreateAccount = 1
	MethodUbiUnknown2      = 2
	MethodUbiGetAccount    = 3
	MethodUbiSignin        = 4
	MethodUbiUnknown5      = 5

	// MethodUbiUnknown6 is the first call the registration screen makes, and it
	// asks about the username the player typed.
	//
	// Observed live: the create form sent a single string, "playertwo", the
	// moment the form was submitted, and the screen went no further because
	// this method was unimplemented -- an unanswered call on this protocol is
	// fatal, so that is what a failed registration looks like. Its reply is a
	// list of strings followed by a list of {u32, string} pairs, which reads as
	// "alternatives, and problems": the link app carries UsernameNotAvailable
	// and IGA_Creation_UsernameFormat in its own error table, and this is the
	// call that would produce them.
	//
	// So: an availability check. Two empty lists mean the name is free.
	MethodUbiUnknown6 = 6

	MethodUbiUnknown7 = 7
	MethodUbiUnknown8 = 8
	MethodUbiUnknown9 = 9
)

// ubiAccountStatusActive is the basic status of an account in good standing.
// The reference server reports it for every account it serves.
const ubiAccountStatusActive = 2

// accountGUID derives a stable Ubisoft account identifier from a principal ID.
//
// The format lives in internal/ubiid because internal/uplay has to read back
// what this writes -- the console is handed this identifier here and gives it
// straight back as the {userId} of every Uplay web request -- and the two
// packages cannot import each other.
func accountGUID(pid uint32) string { return ubiid.Format(pid) }

// UbiAccountManagement implements protocol 0x1D.
//
// The client asks for its Ubisoft account before it does anything else in the
// lobby, ahead of even looking up the settings archive. Refusing the call stops
// it there.
//
// On a PlayStation 3 the player has no Ubisoft account unless they register
// one, and this reports that plainly: a registered player is described by what
// they registered, and everybody else gets an account with nothing in it. It
// used to invent a plausible one instead -- a name, an e-mail at
// example.invalid, a date of birth and a country, none of it true -- and report
// it alongside a flag saying no account was linked. Registering is the way to
// have an account here.
type UbiAccountManagement struct {
	// AccountLinked forces what GetAccount reports about whether this player
	// has a Ubisoft account attached, and it decides which overlay the console
	// shows. See the field's use for what each value does.
	//
	// LinkedAuto is the honest answer and the one that lets registration
	// finish; the other two are overrides kept because the game executable
	// asks this question too and what a false does to it was never determined.
	AccountLinked LinkedPolicy

	// Registered reports the account this principal is signed in to. It is nil
	// until a player database is configured, exactly as UplayWin.Lookup is.
	Registered func(ctx context.Context, principal uint32) (*RegisteredAccount, error)

	// Register creates an account and signs this principal in to it. The
	// problems it returns are what the registration screen renders; an empty
	// list is a success.
	Register func(ctx context.Context, principal uint32, a RegisteredAccount, password string) ([]UbiAccountProblem, error)

	// NameTaken reports whether a username or an e-mail is already spoken for,
	// which is what the registration screen asks before it creates anything.
	NameTaken func(ctx context.Context, username, email string) (user, mail bool, err error)

	// Signin checks a credential and, when it holds, signs this console in to
	// the account. Nil means no database, and then every sign-in is accepted
	// and nothing is recorded -- which is what this server did before accounts
	// existed.
	Signin func(ctx context.Context, principal uint32, login, password string) (SigninResult, error)

	// Privacy is the document the registration screen shows on the page headed
	// "Ubisoft Online Privacy Statement", which the player accepts before the
	// account is created. Read from a file at startup; blank falls back to
	// DefaultPrivacy. See the privacy method for why it must never reach the
	// client empty.
	Privacy string

	// Registrations is where a successful registration is recorded, so that the
	// welcome page shown moments later says the player just signed up rather
	// than welcoming them back. Shared with UplayWin, which answers the call
	// that asks. Nil simply means nobody is told.
	Registrations *NewRegistrations

	// RejectBadPassword decides what a failed sign-in puts on the wire.
	//
	// Method 4's whole reply is its emptiness, so there is no field in which to
	// say no; the only way to refuse is an RMC error. This was left off by
	// default while it was unknown whether the client tolerates one here, and
	// the cost of that caution turned out to be worse than the risk: answering
	// success tells the console the sign-in worked, and it congratulates the
	// player on an account they did not sign in to. A wrong password and a
	// username that does not exist both produced that.
	//
	// A refusal is survivable -- an error here does not kill the sequencer the
	// way one on method 3 does, because methods 1, 4, 5 and 6 belong to the
	// link app controller rather than the boot sequencer, and its Update
	// (0x14844C in UPlayBrowser.ppu.elf, runtime) branches on the failure
	// state explicitly in every step it owns.
	//
	// **What was got wrong for a long time is which error to send.** The
	// tolerated pair {0x80030064, 0x80030065} is registered on the online
	// services instance during Connect (0x13614C) and consulted by the generic
	// completion poll (0x13ABC8), so it does cover this method -- that much was
	// the open question and the answer is yes. But "tolerated" does not mean
	// "the step never completes", which is what this comment claimed and what
	// the behaviour was built on. The filter's success arm at 0x13ACD4 writes
	// +0x84 = 2, the *success* value. The message is shown and the screen
	// advances behind it, which is why a wrong password still reached the
	// welcome frame and its "Congratulations, you now have your very own
	// Ubisoft account!" title.
	//
	// So the refusal is sent as rmc.ErrUbiAccountNotFound, which renders the
	// same sentence and is not on the tolerated list. See its documentation.
	//
	// Setting this false answers success instead, which never signed anybody in
	// either -- it only lied about it.
	RejectBadPassword bool
}

// SigninResult is what a credential check concluded.
type SigninResult int

const (
	SigninOK SigninResult = iota
	SigninUnknownUser
	SigninBadPassword

	// SigninFailed is our fault rather than the player's -- an unreadable
	// record or a database error -- and is never reported as a bad password.
	SigninFailed
)

// LinkedPolicy decides what GetAccount says about this player having an
// account.
type LinkedPolicy int

const (
	// LinkedAuto answers with the truth: linked when this principal has signed
	// in to an account, and not otherwise. A console that has never registered
	// is sent to the sign-in screen, and one that has goes straight to the
	// browser.
	LinkedAuto LinkedPolicy = iota

	// LinkedAlways claims a link the player may never have made. It is what
	// this server did before accounts existed, and it is the retreat if
	// anything about the sign-in road misbehaves: it puts the console back on
	// the browser road exactly as before.
	LinkedAlways

	// LinkedNever forces the sign-in screen even for a player who has already
	// registered, which is how that screen is reached deliberately.
	LinkedNever
)

// RegisteredAccount is a stored Ubisoft account, as this protocol needs it.
// It is the store's row without the password, which never leaves the store.
type RegisteredAccount struct {
	Username        string
	Email           string
	Status          uint32
	DateOfBirth     uint64
	CountryCode     string
	Language        string
	OptIn           bool
	ThirdPartyOptIn bool

	// FirstName and LastName are the player's own, from the same row the
	// overlay's REST profile is served from, or empty when they have not
	// filled them in. They are here so that the two protocols describe one
	// player the same way.
	//
	// **Gender is deliberately not here.** The store holds it as the letter
	// the overlay's edit page posts -- a live edit sent "M" -- and the field
	// on the wire structure is a u32. No mapping between the two is
	// established, so the RMC field stays zero rather than carrying a number
	// this server invented. A capture of a retail ACCOUNT for a player whose
	// gender is known would settle it, as would the client code that reads
	// the field; neither has been found.
	FirstName string
	LastName  string
}

// Service returns the RMC registration.
func (u *UbiAccountManagement) Service() *rmc.Service {
	return &rmc.Service{
		Protocol: rmc.ProtoUbiAccountManagement,
		Methods: map[uint32]rmc.MethodHandler{
			MethodUbiCreateAccount: u.createAccount,
			MethodUbiUnknown2:      u.unknown2,
			MethodUbiGetAccount:    u.getAccount,
			MethodUbiSignin:        u.signin,
			MethodUbiUnknown5:      u.unknown5,
			MethodUbiUnknown6:      u.unknown6,
			MethodUbiUnknown7:      u.unknown7,
			MethodUbiUnknown8:      u.unknown8,
			MethodUbiUnknown9:      u.unknown9,
		},
		// Only the three that were recovered are named. The rest fall through
		// to the router's methodN, which is honest about what we know.
		// Every method of this service is named, not just the three answered,
		// so an unexpected call identifies itself in the log instead of
		// appearing as a bare number. The names are the ones an outside
		// documentation set declares for this service; those for methods 5, 6
		// and 7 are corroborated here by their request shapes matching field
		// for field (see protos/rmc_bodies.ksy).
		Names: map[uint32]string{
			MethodUbiCreateAccount: "CreateAccount",
			MethodUbiUnknown2:      "UpdateAccount",
			MethodUbiGetAccount:    "GetAccount",
			MethodUbiSignin:        "LinkAccount",
			MethodUbiUnknown5:      "GetTOS",
			MethodUbiUnknown6:      "ValidateUsername",
			MethodUbiUnknown7:      "ValidatePassword",
			MethodUbiUnknown8:      "ValidateEmail",
			MethodUbiUnknown9:      "GetCountryList",
			10:                     "ForgetPassword",
		},
	}
}

// account describes the caller, as this protocol expects to be told about them.
//
// A registered player is described from the one account row the REST surface
// is served from too, names and date included, so the two protocols cannot
// disagree about who somebody is. Gender is the exception and stays zero; see
// RegisteredAccount.
func (u *UbiAccountManagement) account(ctx *rmc.Context) *UbiAccount {
	pid := callerPID(ctx)

	// A registered player is described by what they registered.
	if a, ok := u.registered(ctx); ok {
		return &UbiAccount{
			ID:                accountGUID(pid),
			Username:          a.Username,
			Status:            UbiAccountStatus{BasicStatus: a.Status},
			Email:             a.Email,
			DateOfBirth:       a.DateOfBirth,
			CountryCode:       a.CountryCode,
			OptIn:             a.OptIn,
			ThirdPartyOptIn:   a.ThirdPartyOptIn,
			FirstName:         a.FirstName,
			LastName:          a.LastName,
			PreferredLanguage: a.Language,
			// Gender is left zero on purpose; see RegisteredAccount.
		}
	}

	// Nobody is registered on this console, and that is the answer.
	//
	// This used to invent one: the PlayStation Network name as the username,
	// "<name>@example.invalid" as the e-mail, everyone born on 2001-09-27, a
	// country of US and a status saying the account was in good standing. All of
	// it was fiction, and it was reported alongside a linked flag of false --
	// an account that does not exist, described in detail.
	//
	// The identifier is kept because it is derived rather than invented: it is
	// how this console is addressed, it is what the overlay hands back as
	// {userId}, and it is the same value whether or not anyone has registered.
	// Everything else is left as the zero value, which is what "no account"
	// looks like on the wire.
	//
	// The structure is still written in full. A short body is fatal here --
	// GetAccount belongs to the boot sequencer, which has no failure handling --
	// so this is a complete ACCOUNT whose fields happen to be empty, never a
	// truncated one.
	return &UbiAccount{ID: accountGUID(pid)}
}

// getAccount handles GetAccount(), which takes no arguments.
//
// The reply is a UbiAccount followed by a flag saying whether it exists.
func (u *UbiAccountManagement) getAccount(ctx *rmc.Context, _ *rmc.Message) ([]byte, error) {
	account := *u.account(ctx)

	linked := u.linked(ctx)
	ctx.Logger().Info("ubisoft account requested",
		"peer", ctx.Peer, "username", account.Username, "id", account.ID,
		"linked", linked, "policy", u.AccountLinked)

	w := qtypes.NewWriter()
	account.write(w)

	// Whether a Ubisoft account is linked to this player, and the single most
	// consequential byte this server sends.
	//
	// The client stores it at RendezVousOnlineServices+0x88 -- it passes the
	// address of that byte as the out-parameter of this very call -- and the
	// whole overlay hangs off it. True means "already linked", so the boot
	// sequencer takes the browser road and the player is never asked to sign
	// in; the sign-in handler is then never even registered, which is why the
	// login page's buttons do nothing when that page is forced on screen.
	// False routes the sequencer to the step that launches the link app, which
	// is the actual sign-in UI.
	//
	// Note that false is a *success*: the reply is a normal one carrying a
	// different value, the operation state never reaches its error value, and
	// the Rendez-Vous session stays up so the link app can make its own calls.
	// Refusing this call instead would hang the client, because unlike Login it
	// has no tolerated-error list to fall through.
	w.Bool(linked)
	return w.Bytes(), nil
}

// registered returns the account this caller has signed in to, if any.
func (u *UbiAccountManagement) registered(ctx *rmc.Context) (*RegisteredAccount, bool) {
	if u.Registered == nil || ctx.Account == nil {
		return nil, false
	}
	a, err := u.Registered(ctx.Context(), ctx.Account.PID)
	if err != nil {
		// Answer as though nobody is registered rather than failing the call.
		// A failure here is fatal to the client, and being sent to the sign-in
		// screen is recoverable in a way a dead boot sequencer is not.
		ctx.Logger().Error("reading the registered ubisoft account failed", "peer", ctx.Peer, "err", err)
		return nil, false
	}
	return a, a != nil
}

// taken asks the store whether a name is already spoken for. A failure answers
// "free", because refusing a registration on the strength of a database error
// would be a lie the player cannot act on.
func (u *UbiAccountManagement) taken(ctx *rmc.Context, username, email string) (user, mail bool) {
	if u.NameTaken == nil {
		return false, false
	}
	user, mail, err := u.NameTaken(ctx.Context(), username, email)
	if err != nil {
		ctx.Logger().Error("checking a ubisoft name failed", "peer", ctx.Peer, "err", err)
		return false, false
	}
	return user, mail
}

// linked decides the byte the whole overlay hangs off.
func (u *UbiAccountManagement) linked(ctx *rmc.Context) bool {
	switch u.AccountLinked {
	case LinkedAlways:
		return true
	case LinkedNever:
		return false
	default:
		_, ok := u.registered(ctx)
		return ok
	}
}

// UbiAccount is a Ubisoft account as the client expects it.
type UbiAccount struct {
	ID       string
	Username string

	// Password is never sent back populated; the field exists in the structure
	// and is written empty.
	Password string

	Status UbiAccountStatus

	Email string

	// DateOfBirth is a packed Quazal timestamp. Zero reads as unset.
	DateOfBirth uint64

	Gender uint32

	CountryCode string

	OptIn           bool
	ThirdPartyOptIn bool

	FirstName         string
	LastName          string
	PreferredLanguage string

	// ExternalAccounts links to other platforms. None are reported: on PS3 the
	// PlayStation Network identity arrives separately, and claiming a link the
	// player never made would be wrong.
	ExternalAccounts []UbiAccountStatus
}

func (a *UbiAccount) write(w *qtypes.Writer) {
	w.String(a.ID)
	w.String(a.Username)
	w.String(a.Password)
	a.Status.write(w)
	w.String(a.Email)
	w.U64(a.DateOfBirth)
	w.U32(a.Gender)
	w.String(a.CountryCode)
	w.Bool(a.OptIn)
	w.Bool(a.ThirdPartyOptIn)
	w.String(a.FirstName)
	w.String(a.LastName)
	w.String(a.PreferredLanguage)

	w.ListLen(len(a.ExternalAccounts))
	for i := range a.ExternalAccounts {
		a.ExternalAccounts[i].write(w)
	}
}

// UbiAccountStatus describes the account's standing.
type UbiAccountStatus struct {
	BasicStatus uint32

	// MissingRequiredInformation being set would send the client off to
	// complete a profile, so it stays clear.
	MissingRequiredInformation bool

	RecoveringPassword  bool
	PendingDeactivation bool
}

func (s *UbiAccountStatus) write(w *qtypes.Writer) {
	w.U32(s.BasicStatus)
	w.Bool(s.MissingRequiredInformation)
	w.Bool(s.RecoveringPassword)
	w.Bool(s.PendingDeactivation)
}

// signin handles method 4, the account screen's Login button. It takes two
// strings, a username and a password, and returns nothing at all: the overlay's
// decoder for this protocol is a jump table, and method 4's entry lands on the
// function epilogue without reading a single value. An empty body is therefore
// the whole reply, and it is what marks the call succeeded.
//
// Whether the call can arrive is a separate question, and the answer is not the
// one recorded here before. The overlay checks a byte on its
// RendezVousOnlineServices object first and sends nothing if it is zero, and
// that byte was reported as having no setter anywhere in the binary, which would
// have made login impossible by construction. It does have one: the store is
// indirect, through a pointer the object arms at itself, so a search for a
// direct write missed it. The byte is set when a login job the same object
// starts runs to completion, and what that job asks of us is still unknown.
//
// So a login that never reaches here means the job did not finish, not that the
// client refuses to try.
func (u *UbiAccountManagement) signin(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	r := qtypes.NewReader(req.Body)
	login, _ := r.String()
	pass, _ := r.String()

	// Trimmed for the same reason registration trims: the field arrives with
	// whatever the on-screen keyboard left in it. The password is not, because
	// a space in a password is a character.
	login = strings.TrimSpace(login)

	result := SigninOK
	if u.Signin != nil && ctx.Account != nil {
		var err error
		if result, err = u.Signin(ctx.Context(), ctx.Account.PID, login, pass); err != nil {
			ctx.Logger().Error("checking a ubisoft password failed", "peer", ctx.Peer, "err", err)
			result = SigninFailed
		}
	}

	if result == SigninOK {
		ctx.Logger().Info("uplay account signed in",
			"peer", ctx.Peer, "login", login, "passwordLen", len(pass),
			"note", "the empty body is this method's whole reply and is what reports success")
		return nil, nil
	}

	// The password did not hold. Nothing has been signed in, whichever way this
	// is answered -- the console keeps the identity it arrived with.
	ctx.Logger().Warn("uplay account sign-in refused",
		"peer", ctx.Peer, "login", login, "passwordLen", len(pass),
		"result", result, "rejecting", u.RejectBadPassword,
		"note", "nothing was signed in; see RejectBadPassword for why this may still answer success")

	if !u.RejectBadPassword {
		return nil, nil
	}

	// One code for both, and deliberately. The client renders "The Ubisoft
	// account you entered does not exist. Please double check the username and
	// password, then try again." for either, so distinguishing them on the wire
	// would tell an attacker which half they got right and would change nothing
	// the player sees.
	return nil, rmc.Error(rmc.ErrUbiAccountNotFound)
}

// createAccount handles method 1, the registration screen's Accept button.
//
// Unlike signin this is not gated host-side, so it is the half of that screen
// which can always reach us.
//
// It carries one structure -- the first six fields of the account the client
// already knows how to read, at identical offsets: an identifier, the username,
// the password, the four-field status, the e-mail and a packed date of birth.
// That was recovered from the client's writer at 0x2FB54C. An older comment
// here said the encoding was unknown because the arguments "are not written as
// strings"; that predates the finding and was wrong about a structure whose
// first three members are strings.
//
// Nothing is created yet. The body is still logged whole, because until a
// registration has actually been completed the bytes are better evidence than
// the disassembly, and the reply is the shape the client decodes rather than
// the empty body it used to get -- an empty one fails the decode, and a failed
// decode on this protocol is fatal.
func (u *UbiAccountManagement) createAccount(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	form, err := readUbiAccount(qtypes.NewReader(req.Body))
	if err != nil {
		// A request we cannot read is still answered, because the alternative
		// stops the console rather than telling the player anything.
		ctx.Logger().Error("uplay account creation could not be read",
			"peer", ctx.Peer, "err", err, "body", fmt.Sprintf("%x", req.Body))

		w := qtypes.NewWriter()
		writeAccountResult(w, nil, []UbiAccountProblem{ProblemInvalidParameter})
		return w.Bytes(), nil
	}

	// Trimmed, because the console sends what the on-screen keyboard left in the
	// field and that has included a trailing space: a live registration arrived
	// with the e-mail "player@example.com ". Stored as it came, that is an address
	// the player can never type again -- sign-in matches on the whole string, so
	// the space would have to be reproduced exactly.
	//
	// Our validation would not have caught it either: it checks where the last
	// "@" and "." fall, and a trailing space passes both.
	//
	// **The password is deliberately not trimmed.** Spaces in a password are
	// characters like any other, and trimming here but not at sign-in would lock
	// out anyone who used one.
	wanted := RegisteredAccount{
		Username:        strings.TrimSpace(form.Username),
		Email:           strings.TrimSpace(form.Email),
		Status:          ubiAccountStatusActive,
		DateOfBirth:     form.DateOfBirth,
		CountryCode:     strings.TrimSpace(form.CountryCode),
		Language:        strings.TrimSpace(form.PreferredLanguage),
		OptIn:           form.OptIn,
		ThirdPartyOptIn: form.ThirdPartyOptIn,
	}

	problems := u.validate(wanted, form.Password)
	if len(problems) == 0 {
		problems = u.register(ctx, wanted, form.Password)
	}

	ctx.Logger().Info("uplay account creation attempted",
		"peer", ctx.Peer, "username", form.Username, "email", form.Email,
		"country", form.CountryCode, "passwordLen", len(form.Password),
		"problems", len(problems),
		"note", "the password is hashed before it is stored and is never logged")

	w := qtypes.NewWriter()
	if len(problems) > 0 {
		// A refusal still carries a whole account, because the client decodes
		// the structure before it reaches the problems.
		writeAccountResult(w, nil, problems)
		return w.Bytes(), nil
	}

	// The account exists now. Remember it, because the welcome page the link app
	// is about to show asks whether this console just registered, and it asks in
	// a way that cannot distinguish the two paths itself -- see NewRegistrations.
	if u.Registrations != nil && ctx.Account != nil {
		u.Registrations.Mark(ctx.Account.PID)
	}

	writeAccountResult(w, u.account(ctx), nil)
	return w.Bytes(), nil
}

// register creates the account and signs this console in to it.
func (u *UbiAccountManagement) register(ctx *rmc.Context, a RegisteredAccount, password string) []UbiAccountProblem {
	if u.Register == nil || ctx.Account == nil {
		// Without a database there is nowhere to put it. Saying so beats
		// pretending the account exists and failing at the next sign-in.
		ctx.Logger().Warn("uplay account creation refused, no player database",
			"peer", ctx.Peer, "username", a.Username)
		return []UbiAccountProblem{ProblemLspError}
	}

	problems, err := u.Register(ctx.Context(), ctx.Account.PID, a, password)
	if err != nil {
		ctx.Logger().Error("creating the ubisoft account failed", "peer", ctx.Peer, "err", err)
		return []UbiAccountProblem{ProblemLspError}
	}
	return problems
}

// validate is the server's own check on a registration.
//
// The screen already refuses most of this before it calls, so these rules have
// to be a superset of its own or a refusal would appear from nowhere -- the
// player would be told no about something the form accepted. The screen's rules
// are: username 3 to 15 characters, a password holding at least one digit and
// at least one other character, and an e-mail with an @ and a dot in plausible
// places.
func (u *UbiAccountManagement) validate(a RegisteredAccount, password string) []UbiAccountProblem {
	var problems []UbiAccountProblem

	// An empty username and one of the wrong length are the same rule broken,
	// and the message for it names the rule, so both are answered with it. The
	// alternative, MissingParameter, has no code of its own and would reach the
	// player as InvalidParameter, which tells them nothing.
	if n := len(a.Username); n < 3 || n > 15 {
		problems = append(problems, ProblemUsernameFormat)
	}

	at := strings.LastIndex(a.Email, "@")
	dot := strings.LastIndex(a.Email, ".")
	if len(a.Email) < 5 || at < 1 || dot < 4 || dot < at {
		problems = append(problems, ProblemEmailWrongFormat)
	}

	var digit, other bool
	for _, r := range password {
		if r >= '0' && r <= '9' {
			digit = true
		} else {
			other = true
		}
	}
	if !digit || !other {
		problems = append(problems, ProblemPasswordWrongFormat)
	}
	if a.Username != "" && strings.Contains(strings.ToLower(password), strings.ToLower(a.Username)) {
		problems = append(problems, ProblemPasswordWithinUsername)
	}

	return problems
}

// UbiAccountProblem is one entry of the {u32, string} list that every
// validating method on this protocol answers with.
//
// **The number is the message and the string is never read.** This was believed
// to be the other way round for a long time, and getting it backwards is why
// every problem this server has ever reported rendered as the username-format
// rules regardless of which token it carried.
//
// The client's accessor for a list entry, 0x2FAF7C in UPlayBrowser.ppu.elf
// (runtime), returns the u32 at +4 and nothing else. That value indexes a
// switch at 0x13AD48-0x13ADAC which picks one of nine keys compiled into the
// overlay and looks it up in its own "LinkApp" locale section. The string at
// +8 is touched by exactly one piece of code: the destructor that frees the
// list. So the token cannot reach the player, and an unrecognised number falls
// through to InvalidParameter rather than showing anything of ours.
//
// The Token field is kept because it is what our logs read back, and because it
// records which message was meant.
type UbiAccountProblem struct {
	Code  uint32
	Token string
}

// The problems this screen can be made to show, as the number that selects each
// one. Codes 1, 4, 6 and anything from 11 up are not mapped and render as
// InvalidParameter.
//
// Two of these are worth knowing about:
//
// ProblemUsernameNotAvailable is the only code that consults the qList<String>
// of alternative names -- 0x13ADB0 falls through into a loop at 0x13ADE0 that
// appends each suggestion to the sentence, newline separated. Send any other
// code and the suggestions are never looked at.
//
// ProblemMissingParameter and ProblemLspError have no number of their own: the
// link app has both strings, but only its error formatter can reach them, from
// an RMC error rather than from this list. They are here so a caller can say
// what it meant; on the wire they render as InvalidParameter.
var (
	ProblemUsernameFormat         = UbiAccountProblem{Code: 0, Token: "IGA_Creation_UsernameFormat"}
	ProblemPasswordWrongFormat    = UbiAccountProblem{Code: 2, Token: "PasswordWrongFormat"}
	ProblemEmailWrongFormat       = UbiAccountProblem{Code: 3, Token: "EmailWrongFormat"}
	ProblemFailedValidation       = UbiAccountProblem{Code: 5, Token: "IGA_Error_failedvalidation5_5"}
	ProblemPasswordWithinUsername = UbiAccountProblem{Code: 7, Token: "PasswordWithinUsername"}
	ProblemUsernameNotAvailable   = UbiAccountProblem{Code: 8, Token: "UsernameNotAvailable"}
	ProblemEmailNotAvailable      = UbiAccountProblem{Code: 10, Token: "EmailNotAvailable"}

	ProblemInvalidParameter = UbiAccountProblem{Code: 1, Token: "InvalidParameter"}
	ProblemMissingParameter = UbiAccountProblem{Code: 1, Token: "MissingParameter"}
	ProblemLspError         = UbiAccountProblem{Code: 1, Token: "LspError"}
)

// readUbiAccount reads the structure the registration screen sends.
//
// It is the whole account, not the six-field prefix the notes described: a live
// registration carried 83 bytes and all fourteen fields decoded with none left
// over, ending in an empty external-accounts list. What the console filled in
// was the username, the password, the e-mail, a lower-case country and the two
// opt-in flags; the identifier, names, gender, language and date of birth all
// arrived empty or zero.
func readUbiAccount(r *qtypes.Reader) (UbiAccount, error) {
	var a UbiAccount
	var err error
	str := func(dst *string) {
		if err == nil {
			*dst, err = r.String()
		}
	}
	flag := func(dst *bool) {
		if err == nil {
			*dst, err = r.Bool()
		}
	}

	str(&a.ID)
	str(&a.Username)
	str(&a.Password)
	if err == nil {
		a.Status.BasicStatus, err = r.U32()
	}
	flag(&a.Status.MissingRequiredInformation)
	flag(&a.Status.RecoveringPassword)
	flag(&a.Status.PendingDeactivation)
	str(&a.Email)
	if err == nil {
		a.DateOfBirth, err = r.U64()
	}
	if err == nil {
		a.Gender, err = r.U32()
	}
	str(&a.CountryCode)
	flag(&a.OptIn)
	flag(&a.ThirdPartyOptIn)
	str(&a.FirstName)
	str(&a.LastName)
	str(&a.PreferredLanguage)

	// The external-accounts list is read so the whole request is consumed, but
	// a console has none to report.
	if err == nil {
		var n int
		if n, err = r.ListLen(); err == nil {
			for range n {
				var s UbiAccountStatus
				if s.BasicStatus, err = r.U32(); err != nil {
					break
				}
				flag(&s.MissingRequiredInformation)
				flag(&s.RecoveringPassword)
				flag(&s.PendingDeactivation)
				a.ExternalAccounts = append(a.ExternalAccounts, s)
			}
		}
	}
	return a, err
}

func writeProblems(w *qtypes.Writer, problems []UbiAccountProblem) {
	w.ListLen(len(problems))
	for _, p := range problems {
		w.U32(p.Code)
		w.String(p.Token)
	}
}

// writeAccountResult writes the reply methods 1 and 2 share: a whole account,
// then the problem list.
//
// A failure still writes a complete account, zeroed. The client decodes the
// structure before it ever reaches the problems, so a short body fails the
// decode rather than reporting the failure -- and a failed decode on this
// protocol is fatal, not diverting.
func writeAccountResult(w *qtypes.Writer, account *UbiAccount, problems []UbiAccountProblem) {
	if account == nil {
		account = &UbiAccount{}
	}
	account.write(w)
	writeProblems(w, problems)
}

// unknown2 answers method 2, whose request shape is unrecoverable: the client
// has no stub for it, so nothing in the binary says what it sends. Its reply
// shares method 1's handler in the client, so it shares method 1's shape here.
func (u *UbiAccountManagement) unknown2(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	ctx.Logger().Warn("uplay account method 2 called",
		"peer", ctx.Peer, "body", fmt.Sprintf("%x", req.Body),
		"note", "no client stub exists for this method, so the body is the only evidence of what it asks")

	w := qtypes.NewWriter()
	writeAccountResult(w, u.account(ctx), nil)
	return w.Bytes(), nil
}

// unknown5 answers method 5, which asks with a country and a language and is
// answered with three strings.
//
// Observed live: the registration screen calls it last, after the username,
// password and e-mail checks, with ("US", "en", 0) -- and the page it then shows
// is headed **"Ubisoft Online Privacy Statement"**. So these are the privacy
// document, chosen by country and language. It was described as terms of use
// here until somebody read the heading on screen.
//
// **They must not be empty.** Answering with three empty strings crashed the
// console: it faulted writing 0xd0000fe0 on a `stdu r1,-0x80(r1)` -- a function
// prologue reserving a stack frame at the bottom of the stack -- immediately
// after this reply. That is a function recursing until the stack is gone, not a
// buffer overrun, and the obvious candidate is the chunker that cuts the
// document into the 2000-character pieces the link app is handed: given nothing
// to consume it never finishes. An empty *list* on this protocol is safe,
// because it is only a count. An empty *string* is not.
//
// The three were originally worded distinctly -- "[first]", "[second]",
// "[third]" -- so that whichever appeared on screen would say which slot it
// was. **It is the second**, observed on console. What the other two are for is
// still unknown; they are sent because three are expected, and they carry the
// same document because sending it three times over is harmless and an empty
// string is not.
func (u *UbiAccountManagement) unknown5(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	r := qtypes.NewReader(req.Body)
	country, _ := r.String()
	language, _ := r.String()
	flag, _ := r.U8()

	statement := u.privacy()

	ctx.Logger().Info("uplay privacy statement requested",
		"peer", ctx.Peer, "country", country, "language", language, "flag", flag,
		"chars", len(statement), "authored", u.Privacy != "",
		"note", "the second of the three strings is the one the screen renders")

	w := qtypes.NewWriter()
	w.String(statement)
	w.String(statement)
	w.String(statement)
	return w.Bytes(), nil
}

// DefaultPrivacy is what the registration screen shows when no document is
// configured. It says plainly that there is nothing to read, which is the
// truthful answer for a server that publishes none.
const DefaultPrivacy = "This server publishes no privacy statement."

// EnvPrivacy names the setting that carries the path to the privacy statement
// document, in .env or the environment. There is no command-line flag for
// this on purpose -- it names a path, and paths belong in .env the same way
// ACB_SETTINGS's does, not typed fresh on every invocation.
const EnvPrivacy = "ACB_PRIVACY"

// DefaultUbiSignupBonus is the Uplay unit balance credited to a newly
// registered account when nothing else is configured.
//
// The value is not a guess: the link app's own welcome-page string,
// IGA_Confirmation_textbody, reads "you've just earned 10 Uplay Units" -- see
// docs/accounts.md's "welcome page" section for where that string comes from
// and how the client decides to show it.
const DefaultUbiSignupBonus = 10

// EnvUbiSignupBonus names the setting that carries the signup bonus, in .env
// or the environment. No command-line flag; see EnvPrivacy.
const EnvUbiSignupBonus = "ACB_UBI_SIGNUP_BONUS"

// EnvUbiSigninReject names the setting that decides whether a wrong password
// is refused with an RMC error the client does not tolerate (true, the
// default) or answered with success (false), in .env or the environment. No
// command-line flag; see EnvPrivacy.
const EnvUbiSigninReject = "ACB_UBI_SIGNIN_REJECT"

// EnvUbiAccountLinked names the setting that carries the account-linked
// policy (auto, yes or no), in .env or the environment. No command-line
// flag; see EnvPrivacy.
const EnvUbiAccountLinked = "ACB_UBI_ACCOUNT_LINKED"

// privacy is the document to show, never empty.
//
// Empty is the one answer that must not happen: three empty strings crashed the
// console outright, faulting on a stack frame at the bottom of the stack --
// a function recursing until the stack is gone, and the obvious candidate is
// the chunker that cuts the document into the pieces the link app is handed,
// which given nothing to consume never finishes. So a blank or missing file
// falls back to DefaultPrivacy rather than being passed through.
func (u *UbiAccountManagement) privacy() string {
	if s := strings.TrimSpace(u.Privacy); s != "" {
		return s
	}
	return DefaultPrivacy
}

// unknown6 answers the registration screen's availability check.
//
// Two empty lists mean "nothing to suggest, nothing wrong", which is what a
// free username looks like. Once there is a credential store this consults it
// and returns UsernameNotAvailable for one that is taken.
func (u *UbiAccountManagement) unknown6(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	name, _ := qtypes.NewReader(req.Body).String()
	// Trimmed so this agrees with what registration will actually store;
	// otherwise a name is reported free and then collides.
	name = strings.TrimSpace(name)

	var problems []UbiAccountProblem
	if taken, _ := u.taken(ctx, name, ""); taken {
		problems = append(problems, ProblemUsernameNotAvailable)
	}

	ctx.Logger().Info("uplay account name checked",
		"peer", ctx.Peer, "name", name, "available", len(problems) == 0,
		"note", "the registration screen asks this before it creates anything")

	w := qtypes.NewWriter()
	// Suggested alternatives, of which there are none: inventing names a player
	// did not ask for is worse than telling them the one they chose is gone.
	w.ListLen(0)
	writeProblems(w, problems)
	return w.Bytes(), nil
}

// unknown7 answers method 7. Observed live with the password first and the
// username second, which is what the rule against a password containing the
// username needs, so that is what it is answered as.
func (u *UbiAccountManagement) unknown7(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	r := qtypes.NewReader(req.Body)
	first, _ := r.String()
	second, _ := r.String()

	// Observed live carrying the password and then the username, which is the
	// pair the "password must not contain the username" rule needs.
	var problems []UbiAccountProblem
	if second != "" && strings.Contains(strings.ToLower(first), strings.ToLower(second)) {
		problems = append(problems, ProblemPasswordWithinUsername)
	}

	ctx.Logger().Info("uplay account method 7 called",
		"peer", ctx.Peer, "username", second, "passwordLen", len(first),
		"problems", len(problems))

	w := qtypes.NewWriter()
	writeProblems(w, problems)
	return w.Bytes(), nil
}

// unknown8 answers method 8, observed live carrying the e-mail address.
func (u *UbiAccountManagement) unknown8(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	value, _ := qtypes.NewReader(req.Body).String()
	// Trimmed to agree with registration, as in unknown6.
	value = strings.TrimSpace(value)

	// Observed live carrying the e-mail the player typed, so it is answered as
	// the e-mail half of the same availability question method 6 asks.
	var problems []UbiAccountProblem
	if _, taken := u.taken(ctx, "", value); taken {
		problems = append(problems, ProblemEmailNotAvailable)
	}

	ctx.Logger().Info("uplay account method 8 called",
		"peer", ctx.Peer, "value", value, "available", len(problems) == 0)

	w := qtypes.NewWriter()
	writeProblems(w, problems)
	return w.Bytes(), nil
}

// unknown9 answers method 9, one string in and a list of string pairs out.
func (u *UbiAccountManagement) unknown9(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	value, _ := qtypes.NewReader(req.Body).String()

	ctx.Logger().Info("uplay account method 9 called",
		"peer", ctx.Peer, "value", value, "note", "answered with an empty list")

	w := qtypes.NewWriter()
	w.ListLen(0)
	return w.Bytes(), nil
}
