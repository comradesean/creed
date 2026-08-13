package services

import (
	"fmt"
	"strings"
	"time"

	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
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
	MethodCreateUbiAccount = 1
	MethodUbiUnknown2      = 2
	MethodGetAccount       = 3
	MethodUbiSignin        = 4
	MethodUbiUnknown5      = 5

	// MethodUbiUnknown6 is the first call the registration screen makes, and it
	// asks about the username the player typed.
	//
	// Observed live: the create form sent a single string, "sstreight", the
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

// defaultDateOfBirth is the birth date reported for every account, taken from
// the reference server. A date has to be present: a zero one decodes as year
// zero, and the client is entitled to treat an account with no age as one it
// may not let into an online game.
var defaultDateOfBirth = time.Date(2001, time.September, 27, 0, 0, 0, 0, time.UTC)

// accountGUID derives a stable Ubisoft account identifier from a principal ID.
//
// The identifier is a GUID in the retail service, so one is synthesised rather
// than passing the principal ID through as decimal: the client may well parse
// it, and a value of the wrong shape would fail in a way that is hard to see.
// The digits carry no meaning beyond being the same every time for a given
// player.
func accountGUID(pid uint32) string {
	return fmt.Sprintf("%08x-0000-4000-8000-%012x", pid, uint64(pid))
}

// UbiAccountManagement implements protocol 0x1D.
//
// The client asks for its Ubisoft account before it does anything else in the
// lobby, ahead of even looking up the settings archive. Refusing the call stops
// it there.
//
// On a PlayStation 3 the player has no Ubisoft account unless they linked one,
// so the account we return is synthesised from the PlayStation Network identity
// the client already gave us. Nothing downstream depends on it being real.
type UbiAccountManagement struct {
	// AccountLinked is what GetAccount reports about whether this player has a
	// Ubisoft account attached, and it decides which overlay the console shows.
	// See the field's use for what each value does.
	AccountLinked bool
}

// Service returns the RMC registration.
func (u *UbiAccountManagement) Service() *rmc.Service {
	return &rmc.Service{
		Protocol: rmc.ProtoUbiAccountManagement,
		Methods: map[uint32]rmc.MethodHandler{
			MethodCreateUbiAccount: u.createAccount,
			MethodUbiUnknown2:      u.unknown2,
			MethodGetAccount:       u.getAccount,
			MethodUbiSignin:        u.signin,
			MethodUbiUnknown5:      u.unknown5,
			MethodUbiUnknown6:      u.unknown6,
			MethodUbiUnknown7:      u.unknown7,
			MethodUbiUnknown8:      u.unknown8,
			MethodUbiUnknown9:      u.unknown9,
		},
		// Only the three that were recovered are named. The rest fall through
		// to the router's methodN, which is honest about what we know.
		Names: map[uint32]string{
			MethodCreateUbiAccount: "CreateUbiAccount",
			MethodGetAccount:       "GetAccount",
			MethodUbiSignin:        "UbiSignin",
		},
	}
}

// account describes the caller, as this protocol expects to be told about them.
//
// Everything but the name is synthesised: on a PlayStation 3 the player has no
// Ubisoft account unless they linked one, and nothing downstream reads these
// fields for meaning. They are shaped rather than true.
func (u *UbiAccountManagement) account(ctx *rmc.Context) *UbiAccount {
	name := "Player"
	var pid uint32
	if ctx.Account != nil {
		pid = ctx.Account.PID
		if ctx.Account.Name != "" {
			name = ctx.Account.Name
		}
	}

	return &UbiAccount{
		ID:       accountGUID(pid),
		Username: name,
		// A Ubisoft account is identified by a GUID, not by a principal ID, and
		// the status has to say the account is in good standing: the reference
		// server reports 2 here, and zero is a distinct state the client is
		// entitled to act on.
		Status:      UbiAccountStatus{BasicStatus: ubiAccountStatusActive},
		Email:       strings.ToLower(name) + "@example.invalid",
		DateOfBirth: packDateTime(defaultDateOfBirth),
		CountryCode: "US",
		// The reference sends a bare language, not a locale. The locale the
		// client set is carried separately by Localization.SetLocaleCode.
		PreferredLanguage: "en",
	}
}

// getAccount handles GetAccount(), which takes no arguments.
//
// The reply is a UbiAccount followed by a flag saying whether it exists.
func (u *UbiAccountManagement) getAccount(ctx *rmc.Context, _ *rmc.Message) ([]byte, error) {
	account := *u.account(ctx)

	ctx.Logger().Info("ubisoft account requested",
		"peer", ctx.Peer, "username", account.Username, "id", account.ID,
		"linked", u.AccountLinked)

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
	w.Bool(u.AccountLinked)
	return w.Bytes(), nil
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
	user, _ := r.String()
	pass, _ := r.String()

	ctx.Logger().Info("uplay account signin attempted",
		"peer", ctx.Peer, "username", user, "passwordLen", len(pass),
		"body", fmt.Sprintf("%x", req.Body),
		"note", "answered with an empty body, which is this method's whole reply and is what reports success")

	return nil, nil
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
	ctx.Logger().Warn("uplay account creation attempted",
		"peer", ctx.Peer, "bytes", len(req.Body),
		"body", fmt.Sprintf("%x", req.Body),
		"note", "answered with the caller's account and no problems; nothing is stored yet")

	w := qtypes.NewWriter()
	writeAccountResult(w, u.account(ctx), nil)
	return w.Bytes(), nil
}

// UbiAccountProblem is one entry of the {u32, string} list that every
// validating method on this protocol answers with.
//
// The string is a token from the link app's own error table, which sits at
// 0x487F40 in the browser executable and holds exactly the vocabulary this
// screen can render: UsernameNotAvailable, EmailNotAvailable,
// PasswordWrongFormat, PasswordWithinUsername and the rest. That these pairs
// are how a validation failure is reported is **inferred** from that table
// existing next to this protocol's code, not read.
//
// What the number means is **not established**. It is sent as zero, on the
// reasoning that the link app renders every message it shows by looking the
// string up in its locale table, so the token is the payload and the number is
// decoration. One look at the popup settles it: a translated sentence means the
// token is being used, a raw token or an empty box means it is not.
type UbiAccountProblem struct {
	Code  uint32
	Token string
}

// The tokens the link app has strings for. Anything outside this set will
// render as itself or as nothing.
const (
	TokenUsernameNotAvailable   = "UsernameNotAvailable"
	TokenEmailNotAvailable      = "EmailNotAvailable"
	TokenEmailWrongFormat       = "EmailWrongFormat"
	TokenPasswordWrongFormat    = "PasswordWrongFormat"
	TokenPasswordWithinUsername = "PasswordWithinUsername"
	TokenUbiAccountNotFound     = "UbiAccountNotFound"
	TokenInvalidParameter       = "InvalidParameter"
	TokenMissingParameter       = "MissingParameter"
)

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
// password and e-mail checks, with ("US", "en", 0) -- and the page it is about
// to show is the terms of use. So these are near certainly legal text chosen by
// country and language.
//
// **They must not be empty.** Answering with three empty strings crashed the
// console: it faulted writing 0xd0000fe0 on a `stdu r1,-0x80(r1)` -- a function
// prologue reserving a stack frame at the bottom of the stack -- immediately
// after this reply. That is a function recursing until the stack is gone, not a
// buffer overrun, and the obvious candidate is the chunker that cuts the terms
// into the 2000-character pieces the link app is handed: given nothing to
// consume it never finishes. An empty *list* on this protocol is safe, because
// it is only a count. An empty *string* is not.
//
// The three are worded distinctly so that whichever appears on screen says what
// the slot is for. Nothing here is recovered; only their number is.
func (u *UbiAccountManagement) unknown5(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	r := qtypes.NewReader(req.Body)
	country, _ := r.String()
	language, _ := r.String()
	flag, _ := r.U8()

	ctx.Logger().Warn("uplay account method 5 called",
		"peer", ctx.Peer, "country", country, "language", language, "flag", flag,
		"body", fmt.Sprintf("%x", req.Body),
		"note", "answered with three placeholder strings; empty ones crash the console")

	w := qtypes.NewWriter()
	w.String("This server publishes no terms of use. [first]")
	w.String("This server publishes no terms of use. [second]")
	w.String("This server publishes no terms of use. [third]")
	return w.Bytes(), nil
}

// unknown6 answers the registration screen's availability check.
//
// Two empty lists mean "nothing to suggest, nothing wrong", which is what a
// free username looks like. Once there is a credential store this consults it
// and returns UsernameNotAvailable for one that is taken.
func (u *UbiAccountManagement) unknown6(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	name, _ := qtypes.NewReader(req.Body).String()

	ctx.Logger().Info("uplay account name checked",
		"peer", ctx.Peer, "name", name,
		"note", "answered available; the registration screen asks this before it creates anything")

	w := qtypes.NewWriter()
	// Suggested alternatives, of which there are none.
	w.ListLen(0)
	writeProblems(w, nil)
	return w.Bytes(), nil
}

// unknown7 answers method 7, two strings in and a problem list out. It is most
// likely the two-field version of the check method 6 makes.
func (u *UbiAccountManagement) unknown7(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	r := qtypes.NewReader(req.Body)
	first, _ := r.String()
	second, _ := r.String()

	ctx.Logger().Info("uplay account method 7 called",
		"peer", ctx.Peer, "first", first, "second", second,
		"note", "answered with no problems")

	w := qtypes.NewWriter()
	writeProblems(w, nil)
	return w.Bytes(), nil
}

// unknown8 answers method 8, one string in and a problem list out.
func (u *UbiAccountManagement) unknown8(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	value, _ := qtypes.NewReader(req.Body).String()

	ctx.Logger().Info("uplay account method 8 called",
		"peer", ctx.Peer, "value", value, "note", "answered with no problems")

	w := qtypes.NewWriter()
	writeProblems(w, nil)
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
