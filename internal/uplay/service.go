// Package uplay implements the REST API the Uplay browser overlay talks to.
//
// The game spawns UPlayBrowser.ppu.self as a separate process to show the
// rewards store. That overlay reads its endpoints from the online config we
// already serve: it takes uplay_WebServiceBaseUrl, appends "XML/", and resolves
// a table of URI templates against the result. So the requests arrive on the
// same host and port as the bootstrap, under
//
//	/UplayServices/UplayFacade/ProfileServicesFacadeRESTXML.svc/REST/XML/
//
// The templates were recovered from UPlayBrowserMedia.ubf, which is a GEAR
// BigFile carrying the overlay's ActionScript; docs/uplay.md lists them all and
// records which response fields the client actually reads.
//
// Two clients share the reward state. The overlay buys rewards here over HTTP,
// and the game asks what the player owns over RMC 0x78 at the next boot --
// purchases are never handed back in band. Both therefore read the same tables
// through internal/store, or the overlay would sell content the game refuses to
// honour.
//
// Nothing here authenticates in the sense of a ticket, token or signature: the
// only Authorization strings anywhere in the browser's binary belong to
// libcurl. The overlay is launched by the game on the same console, having
// already authenticated over Rendez-Vous, so there is no second credential to
// check even in principle -- but that does not make the {userId} in the path
// safe to trust on its own. It is only ever accepted when it agrees with who
// this server independently believes the current player is (see
// Service.principal); a request naming a different, sequentially guessable
// principal is refused rather than honoured.
package uplay

import (
	"context"
	"encoding/xml"
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"strconv"
	"strings"
	"time"

	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/store"
	"github.com/comradesean/acb-server/internal/ubiid"
)

// Prefix is where every template resolves. It is the online config's
// uplay_WebServiceBaseUrl with the "XML/" the browser appends.
const Prefix = "/UplayServices/UplayFacade/ProfileServicesFacadeRESTXML.svc/REST/XML/"

// Config describes what the service needs to answer.
type Config struct {
	// Catalog is what may be bought and at what price.
	Catalog *Catalog

	// AllowCredentialEdits lets the overlay change the Ubisoft password and
	// e-mail on the linked account.
	//
	// Off by default, and that is a security decision rather than a
	// conservative default. Identity on this surface is a bearer token in a
	// URL: whoever holds one is treated as that player. Reading a balance or
	// spending units is bounded damage; taking the password is account
	// takeover, and it is the single highest-value thing a leaked token could
	// buy.
	//
	// The overlay offers no current-password field -- the edit form posts only
	// the new value -- so there is nothing to re-authenticate against, and a
	// change cannot be made safe by asking. If one is ever supplied it is
	// verified regardless of this setting.
	AllowCredentialEdits bool

	// Store is the player database. Without one the service still answers --
	// with an empty wallet and nothing owned -- so that the overlay can be
	// exercised before persistence is configured.
	Store *store.Store

	// Probe is the marker segment the online config puts in front of the web
	// service path, or empty for none. The service answers on the marked path
	// as well as the plain one; see onlineconfig.Config.Probe for why.
	Probe string
}

// Service serves the Uplay REST surface.
type Service struct {
	cfg Config
	log *slog.Logger
}

// New builds a Service.
func New(cfg Config, log *slog.Logger) *Service {
	if log == nil {
		log = slog.Default()
	}
	if cfg.Catalog == nil {
		cfg.Catalog = &Catalog{}
	}
	return &Service{cfg: cfg, log: log}
}

// CurrentUserID is the segment the overlay puts where a player identifier would
// go, on every call it makes.
//
// It is a compile-time constant. Decoded from the AS2 bytecode 2026-08-25:
// three writes exist in the whole SWF and all three write this same literal --
// StartupServiceCallManager's class initialiser (`userId = "UplayUserId"`,
// straight-line, unconditional), testing.Main.onStartupServiceCall setting
// BootstrapService.userID, and the BootstrapService constructor storing that
// argument. No fourth write exists: nothing derives it from a response, a host
// variable, or a build flag. BootstrapService.send then concatenates
// baseURL + userID + "/" + platformCode + "/" + gameCode + "/" + culture.
//
// **The overlay was not stubbed.** There is no disabled, short-circuited or
// bypassed identity path -- no conditional to flip and nothing to restore. The
// retail backend resolved the caller from the session its own Rendez-Vous login
// established (JobBackEndServicesLogin::Authenticate, TicketManager,
// KerberosAuthentication in UPlayBrowser.ppu.elf), and the Flash was written
// against that assumption.
//
// Two things this comment used to say, corrected by that decode:
//
// "This segment was never a variable" is wrong. {userId} is a real template
// token in g_uriTemplateList, filled by the same createUriFromTemplate /
// replaceTemplateWithValue machinery that fills {platformCode}, {cultureName}
// and the rest, on every call except the bootstrap one. It is a variable whose
// only assignment happens to be a literal -- which is why this server keeps
// accepting a real id in that position rather than rejecting the path outright.
//
// "The overlay filled in every variable it had" understates it. The overlay
// *had* an identity and threw it away: UplayVarDelegate pulls
// UPlayVar_LoginToken and UPlayVar_UbiPassword from the host into
// UPlayVarObject, and each is written exactly once and read never. The host
// side really does supply a login token -- its launch parameter table maps
// usrtoken to LoginToken -- so the credential arrives and is dropped on the
// floor. There is also no UPlayVar_UserId at all.
const CurrentUserID = "UplayUserId"

// principal resolves the {userId} path segment to a player.
//
// **The session token is the identity, and the {userId} segment is not.**
//
// This comment used to say the REST surface carried no session of its own, and
// that the only identity available was whoever the server independently
// believed was playing. That stopped being true when the token was folded into
// the web service base URL: every request now carries one, and principalFrom
// resolves it. The explicit identifier is still never trusted on its own -- it
// is accepted only when it names the same player the token does, which is a
// consistency check rather than an authorization one.
//
// Why that matters is worth keeping: trusting it outright let any request claim
// any principal, including ones sequentially enumerated from another player's
// account, and act on their balance or rewards. There was no session to have
// stolen, because none was ever checked.
//
// The identifier the overlay carries is whatever UbiAccountManagement.GetAccount
// handed it over RMC, which is a GUID synthesised from the principal ID with
// the principal in its first field. Both that form and a bare decimal are
// accepted, since the overlay may pass either back; the GUID adds no secrecy
// of its own, since it is derived from the principal in the open, so it must
// not be treated as a credential.
func (s *Service) principal(r *http.Request) (uint32, bool) {
	principal, found, _ := s.principalFrom(r)
	return principal, found
}

// principalFrom is principal with how it decided, so a caller can say whether
// the answer came from the console that asked or from a guess about who is
// playing.
func (s *Service) principalFrom(r *http.Request) (uint32, bool, string) {
	id := r.PathValue("userId")
	if id == "" {
		return 0, false, "no user segment"
	}

	// The session token is the only identity this surface accepts.
	//
	// It was minted from the PSN ticket the console presented when it fetched
	// its online configuration, folded into the web service base URL, and
	// carried back here by an overlay that has no idea it is carrying it. Every
	// rule that tried to work out who was asking from server-side state was a
	// guess, and a guess that loses serves one player another player's balance,
	// purchases and profile. There is no fallback on purpose: no token, no
	// identity, no answer.
	token, carrier := sessionToken(r)
	if token == "" || s.cfg.Store == nil {
		s.log.WarnContext(r.Context(), "uplay request carried no session",
			"uri", redactSession(r.RequestURI),
			"note", "refused -- the overlay was configured before this server could identify its console, or without a player database")
		return 0, false, "no session token"
	}

	principal, ok, err := s.cfg.Store.UplaySessionPrincipal(r.Context(), token, time.Now().Unix())
	if err != nil {
		s.log.ErrorContext(r.Context(), "resolving an Uplay session failed",
			"session", store.UplaySessionID(token), "err", err)
		return 0, false, "session lookup failed"
	}
	if !ok {
		// Unknown or expired. Both mean the same thing here: this token names
		// nobody, and answering anyway would be answering for whoever happened
		// to be convenient.
		s.log.WarnContext(r.Context(), "uplay request carried an unusable session",
			"session", store.UplaySessionID(token), "uri", redactSession(r.RequestURI),
			"note", "refused -- expired or unknown; the overlay must be relaunched so it fetches a fresh configuration")
		return 0, false, "unknown or expired session"
	}

	// The overlay names the current player rather than identifying them, which
	// is a compile-time literal and carries no information -- the token above
	// already said who this is.
	if id == CurrentUserID {
		return principal, true, "the session " + carrier
	}

	// An explicit identifier is checked against the token and never trusted on
	// its own. It is a consistency check, not a second way in: principals are
	// handed out sequentially, so a path segment that could name a player would
	// be a path segment that could enumerate them.
	claimed, ok := ubiid.Parse(id)
	if !ok {
		s.log.WarnContext(r.Context(), "unrecognised Uplay user identifier",
			"userId", id, "uri", redactSession(r.RequestURI),
			"note", "expected the account GUID handed out by UbiAccountManagement.GetAccount")
		return 0, false, "unrecognised identifier"
	}
	if claimed != principal {
		s.log.WarnContext(r.Context(), "uplay request claimed a player its session does not name",
			"claimed", claimed, "session", store.UplaySessionID(token),
			"uri", redactSession(r.RequestURI),
			"note", "refused -- resolving to the session's own player would answer a question that was not asked")
		return 0, false, "the named player is not the session's"
	}
	return principal, true, "an explicit identifier, checked against the session " + carrier
}

// write marshals a response.
func (s *Service) write(w http.ResponseWriter, r *http.Request, v any) {
	body, err := xml.Marshal(v)
	if err != nil {
		s.log.ErrorContext(r.Context(), "encoding a Uplay response failed", "uri", redactSession(r.RequestURI), "err", err)
		http.Error(w, "", http.StatusInternalServerError)
		return
	}
	body = append([]byte(xml.Header), body...)

	h := w.Header()
	h.Set("Content-Type", "application/xml; charset=utf-8")
	h.Set("Content-Length", strconv.Itoa(len(body)))
	w.WriteHeader(http.StatusOK)
	if _, err := w.Write(body); err != nil {
		s.log.WarnContext(r.Context(), "writing a Uplay response failed", "uri", redactSession(r.RequestURI), "err", err)
	}
}

// owned reports which rewards the player has bought, on which platforms.
func (s *Service) owned(ctx context.Context, principal uint32) map[string]map[string]bool {
	out := map[string]map[string]bool{}
	if s.cfg.Store == nil {
		return out
	}
	account, ok := s.account(ctx, principal)
	if !ok {
		return nil
	}
	rows, err := s.cfg.Store.UbiOwnedRewards(ctx, account)
	if err != nil {
		s.log.ErrorContext(ctx, "reading Uplay rewards failed", "principal", principal, "err", err)
		return out
	}
	for _, row := range rows {
		if out[row.Code] == nil {
			out[row.Code] = map[string]bool{}
		}
		out[row.Code][row.PlatformCode] = true
	}
	return out
}

// completed reports which actions the player has finished.
func (s *Service) completed(ctx context.Context, principal uint32) map[string]bool {
	out := map[string]bool{}
	if s.cfg.Store == nil {
		return out
	}
	account, ok := s.account(ctx, principal)
	if !ok {
		return out
	}
	codes, err := s.cfg.Store.UbiDoneActions(ctx, account)
	if err != nil {
		s.log.ErrorContext(ctx, "reading Uplay actions failed", "principal", principal, "err", err)
		return out
	}
	for _, code := range codes {
		out[code] = true
	}
	return out
}

// known reports whether the player exists in the database.
//
// Everything written here hangs off an account row, so writing for a principal
// that has never logged in fails on a foreign key -- an internal error for what
// is really a request about somebody we have never met. Checking first turns
// that into an answer. It should not happen: the overlay is launched by a game
// that has already authenticated, so a miss means the identifier in the path is
// not the one we think it is.
func (s *Service) known(ctx context.Context, principal uint32) bool {
	if s.cfg.Store == nil {
		return false
	}
	_, found, err := s.cfg.Store.AccountByPrincipal(ctx, principal)
	if err != nil {
		s.log.ErrorContext(ctx, "looking up a Uplay player failed", "principal", principal, "err", err)
		return false
	}
	return found
}

func (s *Service) balance(ctx context.Context, principal uint32) uint32 {
	if s.cfg.Store == nil {
		return 0
	}
	account, ok := s.account(ctx, principal)
	if !ok {
		return 0
	}
	tokens, err := s.cfg.Store.UbiBalance(ctx, account)
	if err != nil {
		s.log.ErrorContext(ctx, "reading the Uplay wallet failed", "principal", principal, "err", err)
		return 0
	}
	return tokens
}

// rewards builds the reward list, marking what the player owns.
func (s *Service) rewards(ctx context.Context, principal uint32, onlyPurchased bool) []reward {
	owned := s.owned(ctx, principal)

	out := make([]reward, 0, len(s.cfg.Catalog.Rewards))
	for _, c := range s.cfg.Catalog.Rewards {
		purchased := owned[c.Code][PlatformPS3]
		if onlyPurchased && !purchased {
			continue
		}
		out = append(out, reward{
			Code:           c.Code,
			Name:           c.Name,
			Description:    c.Description,
			GameCode:       c.GameCode,
			RewardTypeName: c.RewardTypeName,
			Value:          c.TokenCost,
			Platforms: rewardPlatforms{Entries: []rewardPlatform{
				{PlatformCode: PlatformPS3, Purchased: purchased},
			}},
		})
	}
	return out
}

func (s *Service) actions(ctx context.Context, principal uint32, onlyCompleted bool) []achievement {
	done := s.completed(ctx, principal)

	out := make([]achievement, 0, len(s.cfg.Catalog.Actions))
	for _, a := range s.cfg.Catalog.Actions {
		if onlyCompleted && !done[a.Code] {
			continue
		}
		out = append(out, achievement{
			SpecificKey: a.Code,
			Code:        a.Code,
			Name:        a.Name,
			Description: a.Description,
			GameCode:    a.GameCode,
			Value:       a.Award,
			Platforms: achievementPlatforms{Entries: []achievementPlatform{
				{PlatformCode: PlatformPS3, Completed: done[a.Code]},
			}},
		})
	}
	return out
}

func (s *Service) handleGetUser(w http.ResponseWriter, r *http.Request) {
	principal, ok := s.principal(r)
	if !ok {
		http.Error(w, "", http.StatusBadRequest)
		return
	}

	who := s.identity(r.Context(), principal, true)
	profile := s.profile(r.Context(), principal)

	s.log.InfoContext(r.Context(), "uplay user requested",
		"principal", principal, "username", who.Name, "avatar", profile.Avatar,
		"optInUbisoft", who.OptInUbisoft, "optInThirdParty", who.OptInThirdParty)

	s.write(w, r, user{
		NS:       contractNS,
		UserID:   r.PathValue("userId"),
		UserName: who.Name,
		// The player's own, read back from what the edit page saved. These
		// used to be the online ID and an empty string, on the grounds that
		// no real name existed behind a console account -- true only while
		// nothing could set one. Empty now means the player has not filled
		// it in.
		FirstName: profile.FirstName,
		LastName:  profile.LastName,
		Email:     who.Email,
		// The date the player set, or nothing. It used to be an arbitrary
		// constant chosen to sit comfortably past the overlay's suspected age
		// gate, because the console's registration screen never asks for a
		// date and there was nothing else to send. The REST profile edit does
		// ask, so this is now the player's answer -- and its absence is the
		// player's answer too.
		BirthDate: profile.BirthDate,
		// The registered country, upper-cased by identity because the console
		// registers a lower-case code and the overlay's table is keyed the other
		// way. "US" only when nobody is registered.
		CountryCode: who.Country,
		IsUplayUser: true,
		// The two boxes the player ticked on the registration screen, shown back
		// to them under Account > Notifications. These were hardcoded false, so
		// the page reported both unchecked however they had been answered.
		OptInUbisoft:    who.OptInUbisoft,
		OptInThirdParty: who.OptInThirdParty,
		// The avatar is an identifier into iconList.xml, not an image address,
		// so sending it costs nothing here; the browser resolves it against the
		// collection it already built. An earlier note said it was omitted
		// because no avatar art is mirrored, which was true of the mirror and
		// never true of the reason -- the art is still on Ubisoft's content
		// host and mirrors itself on first request.
		Profile: userProfile{Entries: []userProfileField{
			{Field: "Timezone", Value: profile.Timezone},
			{Field: "Avatar", Value: profile.Avatar},
			{Field: "Quote", Value: profile.Quote},
		}},
	})
}

func (s *Service) handleGetUserProfile(w http.ResponseWriter, r *http.Request) {
	s.handleGetUser(w, r)
}

// handleGetUserProfileFields lists profile fields, and answers with none.
//
// The reason it used to give -- that nothing here stores a profile the player
// could edit -- stopped being true when the edit pages started working and the
// fields got columns of their own. **The empty list is now an empty answer to a
// question nobody has decoded**: the call is `ProfileFields`, unqualified by any
// user, and neither what it is meant to hold nor which page reads it has been
// established. An empty list is safe where an empty string is not, and no
// missing-field symptom has been seen, so it stays empty until something is
// observed asking for entries.
func (s *Service) handleGetUserProfileFields(w http.ResponseWriter, r *http.Request) {
	s.write(w, r, struct {
		XMLName xml.Name `xml:"ArrayOfProfileField"`
		NS      string   `xml:"xmlns,attr"`
	}{NS: contractNS})
}

func (s *Service) handleGetAccounts(w http.ResponseWriter, r *http.Request) {
	principal, ok := s.principal(r)
	if !ok {
		http.Error(w, "", http.StatusBadRequest)
		return
	}
	s.write(w, r, accountList{
		NS:       contractNS,
		Accounts: []account{{AccountType: AccountTypeUplayPoint, Balance: s.balance(r.Context(), principal)}},
	})
}

func (s *Service) handleGetAccountID(w http.ResponseWriter, r *http.Request) {
	// The account identifier is the player's own: one wallet per player, so
	// there is nothing to distinguish beyond who is asking.
	s.write(w, r, newScalarString(r.PathValue("userId")))
}

func (s *Service) handleGetBalance(w http.ResponseWriter, r *http.Request) {
	principal, ok := s.principal(r)
	if !ok {
		http.Error(w, "", http.StatusBadRequest)
		return
	}
	tokens := s.balance(r.Context(), principal)
	s.log.InfoContext(r.Context(), "uplay balance requested", "principal", principal, "tokens", tokens)
	s.write(w, r, newScalarDecimal(tokens))
}

func (s *Service) handleGetPlatforms(w http.ResponseWriter, r *http.Request) {
	s.write(w, r, platformList{
		NS:        contractNS,
		Platforms: []platform{{PlatformCode: PlatformPS3, PlatformName: "PlayStation 3"}},
	})
}

// handleGetGames lists the titles the player has Uplay data for. Only this one
// exists here, and its code is the one the catalog prices against.
func (s *Service) handleGetGames(w http.ResponseWriter, r *http.Request) {
	s.write(w, r, gameList{
		NS:    contractNS,
		Games: []game{{GameCode: s.catalogGameCode(), GameName: "Assassin's Creed Brotherhood"}},
	})
}

// catalogGameCode is the identifier the catalog prices against: the first
// reward's game code, which the older per-list endpoints report. It is a
// different identifier for the same title than the one the bootstrap call is
// asked about -- see handleBootstrap -- and empty when the catalog holds no
// rewards.
func (s *Service) catalogGameCode() string {
	if len(s.cfg.Catalog.Rewards) > 0 {
		return s.cfg.Catalog.Rewards[0].GameCode
	}
	return ""
}

func (s *Service) handleRewards(w http.ResponseWriter, r *http.Request) {
	s.serveRewards(w, r, false)
}

func (s *Service) handleRewardsPurchased(w http.ResponseWriter, r *http.Request) {
	s.serveRewards(w, r, true)
}

func (s *Service) serveRewards(w http.ResponseWriter, r *http.Request, onlyPurchased bool) {
	principal, _ := s.principal(r)
	list := s.rewards(r.Context(), principal, onlyPurchased)
	s.log.InfoContext(r.Context(), "uplay rewards listed",
		"principal", principal, "count", len(list), "purchasedOnly", onlyPurchased)
	s.write(w, r, rewardList{NS: contractNS, Rewards: list})
}

func (s *Service) handleRewardsCount(w http.ResponseWriter, r *http.Request) {
	principal, _ := s.principal(r)
	s.write(w, r, newScalarInt(uint32(len(s.rewards(r.Context(), principal, false)))))
}

func (s *Service) handleRewardsPurchasedCount(w http.ResponseWriter, r *http.Request) {
	principal, _ := s.principal(r)
	s.write(w, r, newScalarInt(uint32(len(s.rewards(r.Context(), principal, true)))))
}

func (s *Service) handleActions(w http.ResponseWriter, r *http.Request) {
	s.serveActions(w, r, false)
}

func (s *Service) handleActionsCompleted(w http.ResponseWriter, r *http.Request) {
	s.serveActions(w, r, true)
}

func (s *Service) serveActions(w http.ResponseWriter, r *http.Request, onlyCompleted bool) {
	principal, _ := s.principal(r)
	list := s.actions(r.Context(), principal, onlyCompleted)
	s.log.InfoContext(r.Context(), "uplay actions listed",
		"principal", principal, "count", len(list), "completedOnly", onlyCompleted)
	s.write(w, r, achievementList{NS: contractNS, Entries: list})
}

func (s *Service) handleActionsCount(w http.ResponseWriter, r *http.Request) {
	principal, _ := s.principal(r)
	s.write(w, r, newScalarInt(uint32(len(s.actions(r.Context(), principal, false)))))
}

func (s *Service) handleActionsCompletedCount(w http.ResponseWriter, r *http.Request) {
	principal, _ := s.principal(r)
	s.write(w, r, newScalarInt(uint32(len(s.actions(r.Context(), principal, true)))))
}

// handleHistory lists what the player has spent and earned. It is the same
// ledger the bootstrap carries, in a bare ArrayOfUserHistory with no wrapper.
//
// **It used to answer empty, and that emptied the page.** The comment here said
// nothing recorded a history yet, which stopped being true when the ledger
// arrived. `BuyRewardCommand.parseHistoryData` clears the client's history
// collection and repopulates it from this response, so after any purchase the
// unit history went blank for the rest of the session and did not come back
// until the next bootstrap rebuilt it.
func (s *Service) handleHistory(w http.ResponseWriter, r *http.Request) {
	principal, _ := s.principal(r)

	entries := s.history(r.Context(), principal, s.catalogGameCode()).Entries

	s.log.InfoContext(r.Context(), "uplay unit history requested",
		"principal", principal, "entries", len(entries))

	s.write(w, r, struct {
		XMLName xml.Name                `xml:"ArrayOfUserHistory"`
		NS      string                  `xml:"xmlns,attr"`
		Entries []bootstrapHistoryEntry `xml:"UserHistory"`
	}{NS: contractNS, Entries: entries})
}

// handleWelcomeUser is the banner shown on entry. An empty list means no
// banner, which is the correct answer when there is nothing to announce.
func (s *Service) handleWelcomeUser(w http.ResponseWriter, r *http.Request) {
	s.write(w, r, struct {
		XMLName xml.Name `xml:"ArrayOfWelcomeMessage"`
		NS      string   `xml:"xmlns,attr"`
	}{NS: contractNS})
}

func (s *Service) handleGetSecureURL(w http.ResponseWriter, r *http.Request) {
	s.write(w, r, newScalarString(r.URL.Query().Get("url")))
}

// handleBuyReward spends the player's units on a reward.
//
// The purchase is not reported back to the game. It re-reads ownership over
// RMC 0x78 the next time it starts, which is why this has to persist rather
// than answer from memory.
func (s *Service) handleBuyReward(w http.ResponseWriter, r *http.Request) {
	principal, ok := s.principal(r)
	if !ok {
		http.Error(w, "", http.StatusBadRequest)
		return
	}

	code := s.postParam(r, "rewardCode")
	platform := r.PathValue("platformCode")
	if platform == "" {
		platform = PlatformPS3
	}

	entry, found := s.cfg.Catalog.Reward(code)
	if !found {
		s.log.WarnContext(r.Context(), "uplay purchase of an unknown reward refused",
			"principal", principal, "code", code)
		http.Error(w, "", http.StatusNotFound)
		return
	}

	if s.cfg.Store == nil {
		s.log.WarnContext(r.Context(), "uplay purchase discarded: no player database",
			"principal", principal, "code", code)
		s.write(w, r, newScalarDecimal(0))
		return
	}
	if !s.known(r.Context(), principal) {
		s.log.WarnContext(r.Context(), "uplay purchase refused: no such player",
			"principal", principal, "userId", r.PathValue("userId"), "code", code,
			"note", "the overlay should only run for a player who has already logged in")
		http.Error(w, "", http.StatusNotFound)
		return
	}

	account, ok := s.account(r.Context(), principal)
	if !ok {
		s.log.WarnContext(r.Context(), "a purchase arrived from a console with no account",
			"principal", principal, "code", code)
		http.Error(w, "", http.StatusForbidden)
		return
	}
	err := s.cfg.Store.UbiPurchaseReward(r.Context(), account, code, platform, entry.TokenCost, time.Now().Unix())
	switch {
	case errors.Is(err, store.ErrInsufficientTokens):
		// Not an error condition on the wire: the browser asked whether the
		// player could afford it by trying, and the answer is no.
		s.log.InfoContext(r.Context(), "uplay purchase refused: not enough units",
			"principal", principal, "code", code, "cost", entry.TokenCost)
		http.Error(w, "", http.StatusPaymentRequired)
		return
	case err != nil:
		s.log.ErrorContext(r.Context(), "uplay purchase failed",
			"principal", principal, "code", code, "err", err)
		http.Error(w, "", http.StatusInternalServerError)
		return
	}

	tokens := s.balance(r.Context(), principal)
	s.log.InfoContext(r.Context(), "uplay reward bought",
		"principal", principal, "code", code, "platform", platform,
		"cost", entry.TokenCost, "balance", tokens)

	// The reply is the new balance: the browser updates its token counter from
	// whatever the purchase returns.
	s.write(w, r, newScalarDecimal(tokens))
}

// handleSetAchievementCompleted marks an action done and credits its award.
func (s *Service) handleSetAchievementCompleted(w http.ResponseWriter, r *http.Request) {
	principal, ok := s.principal(r)
	if !ok {
		http.Error(w, "", http.StatusBadRequest)
		return
	}

	code := s.postParam(r, "achievementCode")
	if code == "" {
		code = s.postParam(r, "specificKey")
	}

	entry, found := s.cfg.Catalog.Action(code)
	if !found {
		s.log.WarnContext(r.Context(), "uplay completion of an unknown action refused",
			"principal", principal, "code", code)
		http.Error(w, "", http.StatusNotFound)
		return
	}
	if s.cfg.Store == nil {
		s.write(w, r, newScalarDecimal(0))
		return
	}
	if !s.known(r.Context(), principal) {
		s.log.WarnContext(r.Context(), "uplay action refused: no such player",
			"principal", principal, "userId", r.PathValue("userId"), "code", code)
		http.Error(w, "", http.StatusNotFound)
		return
	}

	account, ok := s.account(r.Context(), principal)
	if !ok {
		s.log.WarnContext(r.Context(), "an action completion arrived from a console with no account",
			"principal", principal, "code", code)
		http.Error(w, "", http.StatusForbidden)
		return
	}
	first, err := s.cfg.Store.UbiCompleteAction(r.Context(), account, code, entry.Award, time.Now().Unix())
	if err != nil {
		s.log.ErrorContext(r.Context(), "recording a Uplay action failed",
			"principal", principal, "code", code, "err", err)
		http.Error(w, "", http.StatusInternalServerError)
		return
	}

	tokens := s.balance(r.Context(), principal)
	s.log.InfoContext(r.Context(), "uplay action completed",
		"principal", principal, "code", code, "credited", first,
		"award", entry.Award, "balance", tokens)
	s.write(w, r, newScalarDecimal(tokens))
}

// postParam reads a value the browser sent with a POST.
//
// It builds an XML body with one element per parameter, but form encoding is
// accepted too: which of the two goes out has not been confirmed against a
// live request, and reading both removes the need to guess. The query string
// is checked first, because some templates carry their parameters there
// rather than in the body; only when it lacks the name is the body read and
// tried in both encodings. (A comment here claimed the query was checked
// last; the code has checked it first from the beginning.)
func (s *Service) postParam(r *http.Request, name string) string {
	if v := r.URL.Query().Get(name); v != "" {
		return v
	}

	body, err := readBody(r)
	if err != nil {
		s.log.WarnContext(r.Context(), "reading a Uplay POST body failed", "uri", redactSession(r.RequestURI), "err", err)
		return ""
	}
	if v := valueFromXML(body, name); v != "" {
		return v
	}
	if v := valueFromForm(body, name); v != "" {
		return v
	}

	s.log.WarnContext(r.Context(), "a Uplay POST parameter was missing",
		"param", name, "uri", redactSession(r.RequestURI), "body", string(body))
	return ""
}

// handleBootstrap answers the overlay's startup call.
//
// CallGlobalServiceCommand blocks the whole interface on this. It subscribes
// only COMPLETE and ON_TIMEOUT -- never FAILED -- so a non-200 reaches no
// listener at all and the bootstrap chain stops with nothing logged on either
// side. A 200 carrying an empty body does the same. Both are silent, which is
// why this answers with a complete document even for a player we cannot
// identify rather than with a status code.
//
// The culture is logged and not otherwise used, and that is the whole of what
// can be done with it: the client has no key-based path for reward text. It
// assigns Name and Description straight to a text field, so a localised store
// meant a server returning translated text in these same elements. Ours are
// English. See docs/uplay.md, "Reward text has no localised form".
//
// The game code comes from the request rather than from the catalog. The
// overlay asks about the code it was configured with, and the same code has to
// appear on the game, on the ownership entry and on every action and reward, or
// the lists it builds have nothing to belong to and come out empty. The
// catalog's own gameCode is a different identifier for the same title, used by
// the older per-list endpoints, and using it here would empty the interface.
func (s *Service) handleBootstrap(w http.ResponseWriter, r *http.Request) {
	ctx := r.Context()
	principal, identified, how := s.principalFrom(r)
	game := r.PathValue("gameCode")
	platform := r.PathValue("platformCode")

	completed := s.completed(ctx, principal)
	owned := s.owned(ctx, principal)

	doc := bootstrap{
		Balance: s.balance(ctx, principal),
		Catalog: bootstrapGames{Entries: []bootstrapGame{{
			Code:   game,
			Name:   gameName,
			Images: s.gameImages(),
		}}},
		// Saying the player owns the game is what switches on the counters and
		// the lists. They are playing it: it launched us.
		Owned: bootstrapOwned{Entries: []bootstrapOwnedGame{{Code: game}}},
	}

	for _, a := range s.cfg.Catalog.Actions {
		doc.Actions.Entries = append(doc.Actions.Entries, bootstrapAction{
			Code:        a.Code,
			Name:        a.Name,
			Description: a.Description,
			GameCode:    game,
			Value:       a.Award,
			Images:      s.image(a.Image),
			Platforms: []bootstrapActionPlatform{{
				PlatformCode: platform,
				Completed:    completed[a.Code],
				SpecificKey:  a.Code,
			}},
		})
	}

	for _, c := range s.cfg.Catalog.Rewards {
		entry := bootstrapReward{
			Code:           c.Code,
			Name:           c.Name,
			Description:    c.Description,
			GameCode:       game,
			Value:          c.TokenCost,
			RewardTypeName: c.RewardTypeName,
			Images:         s.image(c.Image),
			Platforms: []bootstrapRewardPlatform{{
				PlatformCode: platform,
				Purchased:    owned[c.Code][platform],
			}},
		}
		if c.Download != "" {
			entry.Download = &bootstrapDownload{
				Spec: bootstrapDownloadSpec{Localisation: c.Download},
			}
		}
		doc.Rewards.Entries = append(doc.Rewards.Entries, entry)
	}

	doc.History = s.history(ctx, principal, game)
	doc.UserInfo = s.bootstrapUser(ctx, principal, identified)

	s.log.InfoContext(ctx, "uplay bootstrap served",
		"platform", platform, "gameCode", game, "culture", r.PathValue("cultureName"),
		"principal", principal, "identified", identified, "identifiedBy", how,
		"balance", doc.Balance, "actions", len(doc.Actions.Entries),
		"rewards", len(doc.Rewards.Entries), "history", len(doc.History.Entries),
		"note", "the call the whole interface waits on")

	s.write(w, r, doc)
}

// gameName is what the overlay labels the title. Nothing matches on it.
const gameName = "Assassin's Creed Brotherhood"

// image wraps one mirrored path as the artwork list the overlay expects, or
// returns nothing when there is no artwork for the item.
//
// The path is **relative to the content base**, never absolute. The overlay
// prepends dynContentBaseUrl to whatever it is given, so an absolute URL comes
// back as a request for
//
//	/u/Uplay/http://host/u/Uplay/Games/ACB/rewards/reward1.jpg
//
// which misses the mirror and is then asked of the upstream CDN, where it also
// misses. This was got wrong once on the strength of a comment asserting the
// overlay resolved nothing; the carousel in config.xml had been quietly proving
// otherwise all along, because its imageSrc paths are relative and they load.
//
// The kind is written lower case because the comparison is case-sensitive
// everywhere except on a reward, and "background" is the only kind an action or
// a reward has.
func (s *Service) image(path string) []bootstrapImage {
	if path == "" {
		return nil
	}
	return []bootstrapImage{{Code: "background", URL: path}}
}

// gameImages returns the two pictures a game carries. A game is the only thing
// with a second kind, and the two are read by different screens: "background"
// becomes the game's imageUrl, and "packshot" becomes its thumbUrl, which only
// the game slider on the profile page uses -- the row of tiles under the unit
// balance showing what the player owns.
//
// The slider draws that tile at its natural size behind a 120x130 mask and
// never scales it, so the image has to *be* 120x130 or the player sees its top
// left corner. `logo.jpg` is exactly that size; `boxArt_mobile.jpg`, which this
// pointed at first, is the 464x608 cover and showed a crop of the "A" in
// ASSASSIN'S. Both are still live on Ubisoft's CDN.
func (s *Service) gameImages() []bootstrapImage {
	return []bootstrapImage{
		{Code: "background", URL: "Games/ACB/caroussel/UplayPanel.jpg"},
		{Code: "packshot", URL: "Games/ACB/gameImg/logo.jpg"},
	}
}

// How a grant appears in the unit history.
//
// UPLAY is not ours: it is the client's own sentinel for an entry belonging to
// Uplay rather than to a game, skipped by name in five separate places when
// building the game list, the supported-game list, the profile's game slider,
// the bubble page and the carousel's action counters. Using anything else would
// have a grant claim to come from a game that does not exist.
const (
	uplayGameCode   = "UPLAY"
	uplayGameName   = "Uplay"
	grantCodePrefix = "UPLAYGRANT"
	grantName       = "Uplay units"
)

// history builds the units page from what the player has actually done.
//
// A purchase is written as a negative value because the page reads the sign to
// tell a debit from a credit: `OpenUnitsCommand.execute` prefixes "+" only when
// the value is not negative.
//
// **Every entry must carry a Code, and the reason is not obvious.** The list
// builds each row's drill-in address as "/units/" + Code, and the detail page
// looks the entry back up by that string. An empty <Code> element parses to
// undefined rather than "", because XMLSA.getValue returns nothing at all when
// the element has no text node -- so the address becomes "/units/undefined",
// the lookup misses, and the detail page reads its four fields off a null. That
// is the "undefined, undefined, undefined" a grant used to show: one missing
// code, not three missing fields. The name, description and game name were
// always being sent correctly; the page simply never found the row.
//
// Type is a smaller thing than it looks. It selects which catalogue the detail
// page looks artwork up in and nothing else -- it gates no row, no text and no
// navigation. The two filters that do split on it are dead code with no caller,
// which a comment here used to claim otherwise.
func (s *Service) history(ctx context.Context, principal uint32, game string) bootstrapHistory {
	var out bootstrapHistory
	account, ok := s.account(ctx, principal)
	if !ok {
		return out
	}
	entries, err := s.cfg.Store.UbiLedgerEntries(ctx, account)
	if err != nil {
		s.log.ErrorContext(ctx, "reading the Uplay ledger failed", "principal", principal, "err", err)
		return out
	}

	for _, e := range entries {
		entry := bootstrapHistoryEntry{
			Code:     e.Code,
			Date:     time.Unix(e.At, 0).UTC().Format("2006-01-02T15:04:05"),
			GameCode: game,
			GameName: gameName,
			// The amount is the ledger's, recorded when it moved. Taking it
			// from the catalogue instead -- which is what this did before --
			// meant re-pricing a reward rewrote what the player had already
			// paid for it.
			Value: e.Delta,
			Type:  "Achievement",
		}

		switch e.Kind {
		case store.LedgerReward:
			entry.Type = "Reward"
			if c, found := s.cfg.Catalog.Reward(e.Code); found {
				entry.Name, entry.Description = c.Name, c.Description
			}
		case store.LedgerAction:
			if c, found := s.cfg.Catalog.Action(e.Code); found {
				entry.Name, entry.Description = c.Name, c.Description
			}
		default:
			// A grant: units we gave, from no game and no purchase.
			//
			// It has no catalogue code, so one is derived from the ledger row's
			// own identifier. It only has to be non-empty, stable and unique --
			// stable because it is the address the detail page is reached by,
			// unique because two grants sharing a code would both open the
			// first one.
			entry.Code = fmt.Sprintf("%s%d", grantCodePrefix, e.ID)
			entry.Name = grantName
			entry.Description = e.Note

			// UPLAY is the client's own sentinel for "this is Uplay itself and
			// not a game": five separate places skip a game with that code when
			// building lists, sliders and counters. GameName is free text and is
			// what the player actually sees in the Game column.
			entry.GameCode, entry.GameName = uplayGameCode, uplayGameName

			// Deliberately neither "Achievement" nor "Reward". Those two make
			// the detail page look the code up in the action or reward
			// catalogue, and a miss there does not return nothing -- it returns
			// the *last* entry in the collection, so a grant would be
			// illustrated with some unrelated reward's picture. Any third value
			// takes the default branch Ubisoft wrote, which loads no artwork and
			// draws the text correctly.
			entry.Type = "Grant"
		}

		// The list is drawn without a name, not skipped, so a code we no longer
		// have a catalogue entry for still shows what it cost and when.
		if entry.Name == "" {
			entry.Name = e.Code
		}
		out.Entries = append(out.Entries, entry)
	}
	return out
}

// bootstrapUser describes the player to the overlay's header and profile page.
//
// The PlayStation identity is what the console shows, so the external account
// entry is not decoration: on PS3 the displayed name is taken from the console
// and only when an account of type "psn" is present. UserName is read on PC
// alone and is sent only for completeness.
func (s *Service) bootstrapUser(ctx context.Context, principal uint32, identified bool) bootstrapUser {
	who := s.identity(ctx, principal, identified)
	profile := s.profile(ctx, principal)

	return bootstrapUser{
		ID:       strconv.FormatUint(uint64(principal), 10),
		UserName: who.Name,
		// The player's own, or empty. See handleGetUser: the claim that a
		// console player has no Ubisoft profile to draw these from stopped
		// being true when the REST edit pages started working.
		FirstName: profile.FirstName,
		LastName:  profile.LastName,
		Email:     who.Email,
		// Both the player's own now, or empty. These were two arbitrary
		// constants -- a date chosen to clear the overlay's suspected age
		// gate and a letter chosen for no reason at all -- which differed
		// from the user document's only because they were picked in separate
		// commits. The profile edit sets both, so neither is ours to choose.
		BirthDate:   profile.BirthDate,
		Gender:      profile.Gender,
		CountryCode: who.Country,
		// This is the flag that separates a Uplay member from someone who has
		// only played offline. False sends the overlay to an enrolment flow
		// with nowhere to go.
		IsUplayUser: true,
		// The registration checkboxes. These fields existed here and were never
		// assigned, so they went out false however the player had answered --
		// the same defect as the one on the user document.
		OptInUbisoft:    who.OptInUbisoft,
		OptInThirdParty: who.OptInThirdParty,
		Profile: []userProfileField{
			{Field: "avatar", Value: profile.Avatar},
			{Field: "quote", Value: profile.Quote},
			{Field: "timezone", Value: profile.Timezone},
		},
		External: []bootstrapExternalAcc{{Type: "psn"}},
	}
}

// DefaultAvatarIcon is the icon a player has before they choose one.
//
// DefaultAvatarIcon is the icon a new account is created holding. It is not
// applied here: an account carries its own avatar row from the moment it
// exists, and one that has none has none. See store.seedProfile.
const DefaultAvatarIcon = store.DefaultAvatarIcon

// profile returns the avatar and quote the player has chosen.
//
// Both are stored by the overlay's own edit pages, and both were previously
// sent as constants, so the quote a player submitted came back empty and their
// icon reverted on every boot. The store already kept them; nothing asked.
//
// A player with no account has nowhere to have stored anything, so they get the
// default icon and no quote -- which is also what a registered player gets
// until they set one.
// storedProfile is what the player has actually put on their profile.
//
// Every field here is read back from the account row and nothing is invented. The
// edit pages are live, so a value that is missing is a value the player has
// not set -- not a gap for this server to fill with a plausible-looking one.
// An empty string is the honest answer and is what goes on the wire.
type storedProfile struct {
	// Avatar is an identifier into iconList.xml. It keeps a default because
	// the browser resolves it against a collection and has to be given
	// something that resolves; it is a rendering choice, not a claim about
	// the player.
	Avatar string

	// Quote is the line shown under the player's name, capped at 25
	// characters by the page that sets it.
	Quote string

	// FirstName and LastName are shown on the profile page. They used to be
	// the online ID and an empty string, invented here because no edit page
	// worked yet; both are now the player's own, or empty.
	FirstName string
	LastName  string

	// Gender is stored as the page posts it, a single letter.
	Gender string

	// Timezone is parsed by the overlay out of both documents it reads a user
	// from, and no consumer of the parsed value has been found -- see
	// store.UbiAccount, where it is left empty for that reason. It used to
	// be served as two different constants, "UTC" here and "0" on the
	// bootstrap, which is how a field nobody reads ends up disagreeing with
	// itself.
	Timezone string

	// BirthDate is the profile date in the form the overlay reads,
	// yyyy-mm-ddT00:00:00, unpacked from the Quazal timestamp the account
	// column holds -- the same column the console's registration writes and
	// the RMC ACCOUNT structure carries.
	// Empty when the player has not set one -- which is every account that
	// has never used the REST profile edit, because the console's
	// registration screen does not ask.
	//
	// The overlay is believed to refuse players it reads as under age, and
	// this is the only place a date reaches it, so an empty value here may be
	// what that gate sees. That is the honest reading of an unset field and
	// the behaviour is worth watching rather than papering over.
	BirthDate string
}

// profile reads the player's stored profile.
//
// **Nothing here is invented.** Every field the overlay asks for is written at
// account creation, so a value that is empty is a value the player has not
// set, and a store that cannot be read answers empty rather than furnishing
// somebody's page with defaults that look like real details.
//
// One row, one read. These used to be name/value rows in ubi_profile, which
// meant a second query beside the one identity already makes and two places
// the same player could be described from; they are columns on the account
// now and this is the read of them.
func (s *Service) profile(ctx context.Context, principal uint32) storedProfile {
	var out storedProfile

	// account already answers not-ok when there is no store at all, so no
	// separate nil check is needed before reading from it below.
	id, ok := s.account(ctx, principal)
	if !ok {
		return out
	}

	a, found, err := s.cfg.Store.UbiAccountByID(ctx, id)
	if err != nil {
		s.log.ErrorContext(ctx, "reading the Uplay profile failed",
			"principal", principal, "account", id, "err", err)
		return out
	}
	if !found {
		return out
	}

	return profileOf(a)
}

// profileOf is the account row as the overlay's documents describe it.
//
// Separated from the read so the mapping can be exercised without a database:
// every field is a copy except the date, which is unpacked.
func profileOf(a store.UbiAccount) storedProfile {
	return storedProfile{
		Avatar:    a.Avatar,
		Quote:     a.Quote,
		FirstName: a.FirstName,
		LastName:  a.LastName,
		Gender:    a.Gender,
		Timezone:  a.Timezone,
		BirthDate: birthDateOnTheWire(a.DateOfBirth),
	}
}

// birthDateOnTheWire converts the stored date into the one the overlay reads.
//
// Stored is the packed Quazal timestamp; outbound is yyyy-mm-ddT00:00:00. Zero
// is an unset date and answers empty, which is what an account whose player
// has never been asked for one holds -- the console's registration screen does
// not ask.
func birthDateOnTheWire(packed uint64) string {
	day := qtypes.UnpackDateTime(packed)
	if day.IsZero() {
		return ""
	}
	return day.Format("2006-01-02T15:04:05")
}

// account resolves the caller to the Ubisoft account their progress belongs to.
//
// Everything the store now holds -- units, rewards, completed actions -- hangs
// off the account rather than the console, because that is what a Uplay account
// was: your units followed you, not the machine. A console that has not signed
// in to one owns nothing, and that is the honest answer rather than a missing
// case: it has never been able to reach the store to buy anything.
func (s *Service) account(ctx context.Context, principal uint32) (int64, bool) {
	if s.cfg.Store == nil || principal == 0 {
		return 0, false
	}
	id, found, err := s.cfg.Store.AccountOf(ctx, principal)
	if err != nil {
		s.log.ErrorContext(ctx, "resolving the Uplay account failed", "principal", principal, "err", err)
		return 0, false
	}
	return id, found
}

// identity is what the overlay is told about who is asking.
type identity struct {
	Name    string
	Email   string
	Country string

	// OptInUbisoft and OptInThirdParty are the two checkboxes on the
	// registration screen, shown back to the player under
	// Account > Notifications.
	OptInUbisoft    bool
	OptInThirdParty bool
}

// identity resolves who the overlay should say this player is.
//
// A player who has registered a Ubisoft account is that account -- its username
// and its e-mail -- because that is the identity they chose and the one the
// sign-in screen just took a password for. A player who has not is described by
// the console they are sitting at, which is the only name we have for them.
//
// The two are genuinely different things and it is worth being careful about
// which is which. The console identity is a PlayStation Network online ID,
// created here the first time it logs in and never authenticated; the Ubisoft
// account is registered deliberately and has a password behind it. Reporting
// the first while the player is signed in to the second is what made a
// freshly-registered "sstreight" appear in the overlay as "comradesean".
func (s *Service) identity(ctx context.Context, principal uint32, identified bool) identity {
	who := identity{Name: "Player", Country: "US"}
	if !identified || s.cfg.Store == nil {
		return who
	}

	if a, found, err := s.cfg.Store.UbiAccountForPrincipal(ctx, principal); err != nil {
		s.log.ErrorContext(ctx, "reading the registered Ubisoft account failed",
			"principal", principal, "err", err)
	} else if found {
		who.Name, who.Email = a.Username, a.Email
		if a.CountryCode != "" {
			// The console registers a lower-case country and the overlay looks
			// the code up in a table keyed the other way.
			who.Country = strings.ToUpper(a.CountryCode)
		}
		// The two boxes on the registration screen. They are the player's answer
		// to a question they were asked, so the notifications page has to show
		// back what they said -- it was reporting both unchecked however they
		// were ticked, because these were hardcoded false at both call sites.
		who.OptInUbisoft, who.OptInThirdParty = a.OptIn, a.ThirdPartyOptIn
		return who
	}

	// Not registered: the console it is.
	if acct, found, err := s.cfg.Store.AccountByPrincipal(ctx, principal); err == nil && found && acct.OnlineID != "" {
		who.Name = acct.OnlineID
	}
	return who
}

// identifies reports whether a leading path segment is a player rather than a
// literal.
//
// The bootstrap call is matched by shape alone -- three segments of values --
// so anything else with three trailing segments would be swallowed by it. The
// help call was, and got a bootstrap document naming a game called PS3 in
// reply. Checking that the segment we consumed really was an identifier keeps
// the shape match from claiming templates it was never meant to.
func identifies(id string) bool {
	if id == CurrentUserID {
		return true
	}
	_, ok := ubiid.Parse(id)
	return ok
}

// handleHelpSections answers the help service.
//
// There is no help content to serve and none was recovered, but the answer
// still has to be a 200 with a body. RetrieveHelpRootCommand dispatches only
// from its success path: on an error or a timeout it logs two lines, dispatches
// nothing, and the bootstrap chain stops there -- one link short of the command
// that draws the carousel.
//
// So this returns an empty list of sections. The document deliberately carries
// no section elements, which means none of their names have to be guessed: the
// parser looks for children that are not there, finds none, and reports help as
// available with nothing in it.
func (s *Service) handleHelpSections(w http.ResponseWriter, r *http.Request) {
	s.log.InfoContext(r.Context(), "uplay help sections requested",
		"uri", redactSession(r.RequestURI),
		"note", "answered with no sections, which keeps the bootstrap chain moving")

	w.Header().Set("Content-Type", "text/xml; charset=utf-8")
	if _, err := w.Write([]byte(xml.Header + "<ArrayOfSectionClient/>\n")); err != nil {
		s.log.ErrorContext(r.Context(), "writing the help sections failed", "err", err)
	}
}
