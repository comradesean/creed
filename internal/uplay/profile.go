package uplay

import (
	"encoding/xml"
	"fmt"
	"io"
	"net/http"
	"sort"
	"strings"
	"time"

	"github.com/comradesean/acb-server/internal/auth"
)

// The profile pages, which the restored bootstrap made reachable.
//
// Both submit forms POST to a template we only ever answered for GET, so every
// submission 404'd with an empty body -- and that pair is exactly what the
// client treats as a silent failure, or in the quote page's case as LspError,
// "The Uplay server is not available at this time".
//
// Two properties of the client govern the replies below and neither is what you
// would guess:
//
//   - **A bare scalar reading "0" means failure.** The page checks for it and
//     navigates back without touching its model. Anything else is success. So a
//     success must not answer with zero.
//   - **A failure needs a non-200 status AND a non-empty body.** An empty one
//     falls off the end of the client's fault table without a log or an alert,
//     which is how a rejected submission becomes a page that simply does
//     nothing.
const (
	// profileOK is the success reply: any scalar that is not "0".
	profileOK = "1"

	// faultValidation is the fault number that reaches the client's validation
	// table, where the description selects the message. Every other number in
	// that table raises a fatal dialog that exits the browser, so this is the
	// only one worth sending.
	faultValidation = 26
)

// writeProfileFault answers a rejected submission in the form the client reads.
//
// The description is "anything: Token" -- the client splits on the colon and
// drops one character, so exactly one space has to follow it. That spelling
// also satisfies the disc-era client, which matches on the token with its
// leading space still attached.
func (s *Service) writeProfileFault(w http.ResponseWriter, r *http.Request, token string) {
	s.log.InfoContext(r.Context(), "uplay profile edit refused", "fault", token, "uri", redactSession(r.RequestURI))

	w.Header().Set("Content-Type", "text/xml; charset=utf-8")
	w.WriteHeader(http.StatusBadRequest)
	fmt.Fprintf(w, "<Fault><FaultNum>%d</FaultNum><FaultDesc>Uplay: %s</FaultDesc></Fault>",
		faultValidation, token)
}

func (s *Service) writeProfileOK(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Content-Type", "text/xml; charset=utf-8")
	if _, err := io.WriteString(w, xml.Header+"<int>"+profileOK+"</int>\n"); err != nil {
		s.log.ErrorContext(r.Context(), "writing a profile reply failed", "err", err)
	}
}

// describeEdit names the fields an edit carried, and quotes the values of the
// ones that cannot be a credential.
//
// A count alone is not enough to answer the question these edits actually
// raise, which is what the client sent -- an avatar that arrives as "0" when
// the player chose icon 9 is either the client's value or our mangling of it,
// and a bare "fields=1" cannot tell those apart. The e-mail and anything
// password-shaped are named without their values: they are the account's
// recovery address and its credential, and neither belongs in a log file that
// records every request.
func describeEdit(fields map[string]string) []any {
	named := make([]string, 0, len(fields))
	for field, value := range fields {
		switch field {
		case "password", "oldpassword", "currentpassword", "email":
			named = append(named, field+"=<withheld>")
		default:
			named = append(named, fmt.Sprintf("%s=%q", field, value))
		}
	}
	sort.Strings(named)
	return []any{"fields", len(fields), "edit", strings.Join(named, " ")}
}

// reportUnknownFields says what an edit carried that nothing here knows how to
// store.
//
// These used to be filed in a ubi_profile catch-all so an unimplemented page
// could not silently lose what it was already being told. The table is gone
// and this is what replaced it: the value does not survive, but the fact that
// the client sent it does, which is the half that makes anyone look. A name
// here is a page worth implementing, or a spelling worth handling -- an
// unreadable date or opt-in arrives this way too.
func (s *Service) reportUnknownFields(r *http.Request, account int64, unknown []string) {
	if len(unknown) == 0 {
		return
	}
	s.log.WarnContext(r.Context(), "an edit carried fields nothing here stores",
		"account", account, "fields", strings.Join(unknown, " "),
		"note", "not stored -- either a page this server has not implemented, or a value that would not convert (a date or an opt-in that did not parse arrives here too)")
}

// handleSetUserProfile takes the quote and the avatar.
func (s *Service) handleSetUserProfile(w http.ResponseWriter, r *http.Request) {
	principal, ok := s.principal(r)
	account, linked := s.account(r.Context(), principal)
	if !ok || !linked {
		s.writeProfileFault(w, r, "UbiAccountNotFound")
		return
	}

	var body struct {
		Entries []userProfileField `xml:"UserProfileData"`
	}
	if err := s.decodeBody(r, &body); err != nil {
		s.log.ErrorContext(r.Context(), "reading a profile edit failed", "err", err)
		s.writeProfileFault(w, r, "InvalidParameter")
		return
	}

	fields := map[string]string{}
	for _, e := range body.Entries {
		fields[strings.ToLower(e.Field)] = e.Value
	}

	// The page caps the quote at 25 characters and the locale table has a
	// string saying so, so the server enforces the same number rather than a
	// different one.
	if quote, set := fields["quote"]; set && len(quote) > 25 {
		s.writeProfileFault(w, r, "UseOfRestrictedWord")
		return
	}

	unknown, err := s.cfg.Store.UpdateUbiProfile(r.Context(), account, fields, time.Now().Unix())
	if err != nil {
		s.log.ErrorContext(r.Context(), "saving a profile edit failed", "account", account, "err", err)
		s.writeProfileFault(w, r, "LspError")
		return
	}
	s.reportUnknownFields(r, account, unknown)

	s.log.InfoContext(r.Context(), "uplay profile updated",
		append([]any{"principal", principal, "account", account}, describeEdit(fields)...)...)
	s.writeProfileOK(w, r)
}

// handleSetUserInfo takes the e-mail, password, names, birth date, gender and
// the two opt-ins.
func (s *Service) handleSetUserInfo(w http.ResponseWriter, r *http.Request) {
	principal, ok := s.principal(r)
	account, linked := s.account(r.Context(), principal)
	if !ok || !linked {
		s.writeProfileFault(w, r, "UbiAccountNotFound")
		return
	}

	var body struct {
		Entries []struct {
			Key   string `xml:"Key"`
			Value string `xml:"Value"`
		} `xml:"KeyValuePair"`
	}
	if err := s.decodeBody(r, &body); err != nil {
		s.log.ErrorContext(r.Context(), "reading a user info edit failed", "err", err)
		s.writeProfileFault(w, r, "InvalidParameter")
		return
	}

	fields := map[string]string{}
	for _, e := range body.Entries {
		fields[strings.ToLower(e.Key)] = e.Value
	}

	// A password change is a real credential change and is hashed here rather
	// than stored as it arrived. It is taken out of the field set so that the
	// profile update never sees it.
	if password, set := fields["password"]; set {
		delete(fields, "password")

		// If the client ever supplies the current password, it decides.
		// Nothing observed does -- the edit form posts only the new value --
		// so in practice this falls through to the setting below.
		current, offered := fields["oldpassword"]
		if !offered {
			current, offered = fields["currentpassword"]
		}
		delete(fields, "oldpassword")
		delete(fields, "currentpassword")

		switch {
		case offered:
			if !s.passwordMatches(r, principal, current) {
				s.log.WarnContext(r.Context(), "password change refused: the current password did not match",
					"account", account)
				s.writeProfileFault(w, r, "InvalidParameter")
				return
			}
		case !s.cfg.AllowCredentialEdits:
			// Identity here is a bearer token in a URL and the client cannot
			// re-authenticate, so this is account takeover for whoever holds
			// one. Refused unless an operator has deliberately allowed it.
			s.log.WarnContext(r.Context(), "password change refused",
				"account", account,
				"why", "credential edits are off; the overlay cannot supply a current password to check against",
				"note", "set ACB_UPLAY_ALLOW_CREDENTIAL_EDITS=on to permit them")
			s.writeProfileFault(w, r, "NoPrivilege")
			return
		}

		if problem := validateUbiPassword(password); problem != "" {
			s.writeProfileFault(w, r, problem)
			return
		}
		hash, err := auth.HashPassword(password)
		if err != nil {
			s.log.ErrorContext(r.Context(), "hashing a new password failed", "err", err)
			s.writeProfileFault(w, r, "LspError")
			return
		}
		if err := s.cfg.Store.SetUbiPassword(r.Context(), account, hash, time.Now().Unix()); err != nil {
			s.log.ErrorContext(r.Context(), "saving a new password failed", "account", account, "err", err)
			s.writeProfileFault(w, r, "LspError")
			return
		}
		s.log.InfoContext(r.Context(), "uplay password changed",
			"principal", principal, "account", account,
			"note", "hashed before storage; the password itself is never written down")
	}

	// The e-mail is the account's recovery address, so changing it is a
	// credential change in everything but name, and it is refused on the same
	// terms as the password above.
	//
	// **Refused visibly.** This used to drop the field, log a line and fall
	// through to the success reply, so the page reported the address as
	// changed and the account kept the old one -- a player has no way to tell
	// that from a server that lost their edit, and the only record was in a
	// log they cannot see. It is the same mistake the sign-in path made
	// (docs/accounts.md, "Signing in"): refusing and claiming success are two
	// different answers and the client believed the wrong one.
	//
	// The whole submission is refused rather than the one field, which is what
	// the password path does: a fault is the only way to say no here, and it
	// applies to the submission, not to a field within it.
	if _, set := fields["email"]; set && !s.cfg.AllowCredentialEdits {
		s.log.WarnContext(r.Context(), "e-mail change refused",
			"account", account,
			"why", "credential edits are off; the address is what an account is recovered through",
			"note", "set ACB_UPLAY_ALLOW_CREDENTIAL_EDITS=on to permit them")
		s.writeProfileFault(w, r, "NoPrivilege")
		return
	}

	if email, set := fields["email"]; set {
		if _, taken, err := s.cfg.Store.UbiNamesTaken(r.Context(), "", email); err == nil && taken {
			// Somebody else already registered it. The client has a string for
			// exactly this.
			if existing, found, _ := s.cfg.Store.UbiAccountForPrincipal(r.Context(), principal); !found || !strings.EqualFold(existing.Email, email) {
				s.writeProfileFault(w, r, "EmailNotAvailable")
				return
			}
		}
	}

	if len(fields) > 0 {
		unknown, err := s.cfg.Store.UpdateUbiProfile(r.Context(), account, fields, time.Now().Unix())
		if err != nil {
			s.log.ErrorContext(r.Context(), "saving a user info edit failed", "account", account, "err", err)
			s.writeProfileFault(w, r, "LspError")
			return
		}
		s.reportUnknownFields(r, account, unknown)
	}

	s.log.InfoContext(r.Context(), "uplay user info updated",
		append([]any{"principal", principal, "account", account}, describeEdit(fields)...)...)
	s.writeProfileOK(w, r)
}

// validateUbiPassword applies the rule the console's own registration screen
// applies, so a password accepted there is never refused here.
func validateUbiPassword(password string) string {
	var digit, other bool
	for _, r := range password {
		if r >= '0' && r <= '9' {
			digit = true
		} else {
			other = true
		}
	}
	if !digit || !other || len(password) > 16 {
		return "PasswordWrongFormat"
	}
	return ""
}

// decodeBody XML-decodes a posted document into a value, whichever namespace
// it carries. Unlike the package-level readBody it consumes the body without
// restoring it, so it suits a handler that reads the document exactly once.
func (s *Service) decodeBody(r *http.Request, into any) error {
	body, err := io.ReadAll(io.LimitReader(r.Body, 64*1024))
	if err != nil {
		return err
	}
	return xml.Unmarshal(body, into)
}

// passwordMatches checks a supplied current password against the stored hash.
func (s *Service) passwordMatches(r *http.Request, principal uint32, supplied string) bool {
	if supplied == "" || s.cfg.Store == nil {
		return false
	}
	stored, found, err := s.cfg.Store.UbiAccountForPrincipal(r.Context(), principal)
	if err != nil || !found {
		s.log.ErrorContext(r.Context(), "reading an account to check its password failed",
			"principal", principal, "err", err)
		return false
	}
	ok, err := auth.VerifyPassword(stored.Password, supplied)
	return err == nil && ok
}
