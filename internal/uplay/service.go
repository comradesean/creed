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
	"io"
	"log/slog"
	"net/http"
	"strconv"
	"strings"
	"time"

	"github.com/comradesean/acb-server/internal/auth"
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

// Mount registers the service on a shared mux.
//
// One route takes everything under the prefix and the path is matched by hand
// below. ServeMux patterns cannot express this template set: the user
// identifier is the first segment of most templates but some begin with a
// literal instead, so "{userId}/Accounts/" and "Platforms/{cultureName}/"
// overlap without either being more specific, and registering both panics.
func (s *Service) Mount(mux *http.ServeMux) {
	for _, p := range s.prefixes() {
		mux.HandleFunc(p, s.dispatch)
	}
}

// prefixes lists the mounted paths, longest first so that matching picks the
// marked one when both would fit.
func (s *Service) prefixes() []string {
	if s.cfg.Probe == "" {
		return []string{Prefix}
	}
	return []string{"/" + strings.Trim(s.cfg.Probe, "/") + Prefix, Prefix}
}

// CurrentUserID is the segment the overlay puts where a player identifier would
// go, on every call it makes.
//
// It is a literal, not a template token. The ActionScript builds each URL as
// webServiceBaseUrl + "XML/UplayUserId/" + ... and nothing anywhere in the file
// rewrites it, so the retail service must have read it as "whoever is asking"
// and resolved the identity from the session. This server has no session on
// that connection and resolves it from the most recent login instead; see
// store.CurrentPrincipal.
//
// It was recorded here as a substitution failure once, and a warning said so on
// every request. It never was one: the overlay filled in every variable it had,
// and this segment was never a variable.
const CurrentUserID = "UplayUserId"

// Literal first segments. Anything else in that position is a user identifier.
//
// The overlay has a call for a list scoped to the player and a second for the
// same list across every player, and the only thing telling them apart is
// whether the path starts with an identifier.
var globalRoots = map[string]bool{
	"Platforms":     true,
	"Games":         true,
	"Actions":       true,
	"Rewards":       true,
	"ProfileFields": true,
	"GetSecureURL":  true,

	// The help call leads with its own verb. Without this it is taken for a
	// player identifier, and what follows -- game, platform, culture -- has the
	// same three-segment shape as the bootstrap call, so it was answered with a
	// bootstrap document describing a game called PS3.
	"getHelpSections": true,
}

// dispatch routes a request by the shape of its path.
func (s *Service) dispatch(w http.ResponseWriter, r *http.Request) {
	rest := r.URL.Path
	marked := false
	for _, p := range s.prefixes() {
		if strings.HasPrefix(rest, p) {
			marked = p != Prefix
			rest = strings.TrimPrefix(rest, p)
			break
		}
	}

	// The marker travelled from our online config response, through the
	// overlay's own config client, across the host's variable bridge and into
	// the Flash layer that built this URL. Saying so once per request is worth
	// the noise: it is the single fact the probe exists to establish.
	if marked {
		s.log.InfoContext(r.Context(), "uplay web service base url reached us",
			"uri", r.RequestURI,
			"note", "the overlay used the base URL we advertised")
	}

	rest = strings.Trim(rest, "/")
	var seg []string
	if rest != "" {
		seg = strings.Split(rest, "/")
	}

	// Split the identifier off the front, where there is one, so that the rest
	// of the match reads the same for both forms of every call.
	if len(seg) > 0 && !globalRoots[seg[0]] {
		r.SetPathValue("userId", seg[0])
		seg = seg[1:]
	}

	if h := s.route(r.Method, seg, r); h != nil {
		h(w, r)
		return
	}

	// Unmatched templates are the thing worth knowing about: each one is a
	// call the overlay makes that we have not accounted for.
	s.log.WarnContext(r.Context(), "unhandled uplay request",
		"method", r.Method, "uri", r.RequestURI)
	w.Header().Set("Content-Length", "0")
	w.WriteHeader(http.StatusNotFound)
}

// route picks the handler for a path already split into segments, with the
// user identifier removed. It records the trailing parameters it consumes.
func (s *Service) route(method string, seg []string, r *http.Request) http.HandlerFunc {
	post := method == http.MethodPost
	get := method == http.MethodGet

	if len(seg) == 0 {
		if get {
			return s.handleGetUser
		}
		return nil
	}

	switch {
	case len(seg) == 1 && get && (seg[0] == "Profile" || seg[0] == "UserInfos"):
		return s.handleGetUserProfile

	// The edit pages submit here. Answering these for GET alone is what made
	// every submission 404 with an empty body, which the overlay reports as the
	// Uplay server being unavailable.
	case len(seg) == 1 && post && seg[0] == "Profile":
		return s.handleSetUserProfile
	case len(seg) == 1 && post && seg[0] == "UserInfos":
		return s.handleSetUserInfo
	case len(seg) == 1 && get && seg[0] == "ProfileFields":
		return s.handleGetUserProfileFields
	case len(seg) == 1 && get && seg[0] == "GetSecureURL":
		return s.handleGetSecureURL

	case seg[0] == "Accounts" && get:
		switch {
		case len(seg) == 1:
			return s.handleGetAccounts
		case seg[1] == "Balance":
			return s.handleGetBalance
		case seg[1] == "Id":
			return s.handleGetAccountID
		}

	case seg[0] == "getHelpSections" && get:
		return s.handleHelpSections

	case seg[0] == "Platforms" && get:
		return s.handleGetPlatforms
	case seg[0] == "Games" && get:
		return s.handleGetGames
	case seg[0] == "History" && get:
		return s.handleHistory
	case seg[0] == "WelcomeUser" && get:
		return s.handleWelcomeUser

	case seg[0] == "Actions":
		if post {
			// {userId}/Actions/{platformCode}/{cultureName}
			if len(seg) > 1 {
				r.SetPathValue("platformCode", seg[1])
			}
			return s.handleSetAchievementCompleted
		}
		if !get {
			return nil
		}
		completed := len(seg) > 1 && seg[1] == "Completed"
		if last(seg) == "Count" {
			if completed {
				return s.handleActionsCompletedCount
			}
			return s.handleActionsCount
		}
		if completed {
			return s.handleActionsCompleted
		}
		return s.handleActions

	case seg[0] == "Rewards":
		if post {
			// {userId}/Rewards/{platformCode}
			if len(seg) > 1 {
				r.SetPathValue("platformCode", seg[1])
			}
			return s.handleBuyReward
		}
		if !get {
			return nil
		}
		purchased := len(seg) > 1 && seg[1] == "Purchased"
		if last(seg) == "Count" {
			if purchased {
				return s.handleRewardsPurchasedCount
			}
			return s.handleRewardsCount
		}
		if purchased {
			return s.handleRewardsPurchased
		}
		return s.handleRewards
	}

	// {userId}/{platformCode}/{gameCode}/{cultureName} -- the bootstrap call.
	//
	// It is matched last and by shape alone, because its segments are values
	// rather than literals and would otherwise shadow every template above it.
	// This is the one the overlay blocks on: its reply carries the actions,
	// rewards, games, history and user in a single document, and until it
	// parses, nothing in the interface is drawn.
	if len(seg) == 3 && get && identifies(r.PathValue("userId")) {
		r.SetPathValue("platformCode", seg[0])
		r.SetPathValue("gameCode", seg[1])
		r.SetPathValue("cultureName", seg[2])
		return s.handleBootstrap
	}
	return nil
}

func last(seg []string) string {
	if len(seg) == 0 {
		return ""
	}
	return seg[len(seg)-1]
}

// principal resolves the {userId} path segment to a player.
//
// The REST surface carries no session or token of its own -- see
// store.CurrentPrincipal's own note on why that was ever sound -- so the only
// identity this server can act on is whoever it independently believes is
// the current player. An explicit identifier is therefore never trusted on
// its own: it is only accepted when it names that same player, which is a
// consistency check rather than an authorization one. Trusting it outright
// let any request claim any principal, including ones sequentially
// enumerated from another player's account, and act on their balance or
// rewards -- there was no session to have stolen, because none was ever
// checked.
//
// The identifier the overlay carries is whatever UbiAccountManagement.GetAccount
// handed it over RMC, which is a GUID synthesised from the principal ID with
// the principal in its first field. Both that form and a bare decimal are
// accepted, since the overlay may pass either back; the GUID adds no secrecy
// of its own, since it is derived from the principal in the open, so it must
// not be treated as a credential.
func (s *Service) principal(r *http.Request) (uint32, bool) {
	id := r.PathValue("userId")
	if id == "" {
		return 0, false
	}

	current, found, err := s.currentPrincipal(r.Context())
	if err != nil {
		s.log.ErrorContext(r.Context(), "finding the current Uplay player failed", "err", err)
		return 0, false
	}

	// The overlay names the current player rather than identifying them.
	if id == CurrentUserID {
		if !found {
			// Nobody has ever logged in, so there is no one for the overlay to
			// be asking about. That is a real answer, not a failure.
			s.log.InfoContext(r.Context(), "uplay request for the current player, but nobody has logged in",
				"uri", r.RequestURI)
			return 0, false
		}
		return current, true
	}

	claimed, ok := ubiid.Parse(id)
	if !ok {
		s.log.WarnContext(r.Context(), "unrecognised Uplay user identifier",
			"userId", id, "uri", r.RequestURI,
			"note", "expected the account GUID handed out by UbiAccountManagement.GetAccount")
		return 0, false
	}
	if !found || claimed != current {
		// Refused, not resolved to the current player anyway: silently
		// substituting the real player would make the response look right
		// while quietly ignoring the identifier the request claimed to act
		// on, which is worse than refusing outright.
		s.log.WarnContext(r.Context(), "uplay request claimed a principal that is not the current player",
			"claimed", claimed, "uri", r.RequestURI,
			"note", "refused -- the REST surface has no session of its own, so only the console that just signed in over RMC may be acted on")
		return 0, false
	}
	return current, true
}

// currentPrincipal reports who this server currently believes is the player,
// for the connection-less identity model the whole Uplay REST surface relies
// on -- see store.CurrentPrincipal's own note on why that guess is sound.
func (s *Service) currentPrincipal(ctx context.Context) (uint32, bool, error) {
	if s.cfg.Store == nil {
		return 0, false, nil
	}
	// Whoever last proved a password, before whoever the game last logged in.
	// Both are guesses about who is sitting there, but a sign-in is a
	// deliberate act and a login is not.
	principal, found, err := s.cfg.Store.SignedInPrincipal(ctx)
	if err != nil {
		return 0, false, err
	}
	if !found {
		principal, found, err = s.cfg.Store.CurrentPrincipal(ctx)
		if err != nil {
			return 0, false, err
		}
	}
	return principal, found, nil
}

// write marshals a response.
func (s *Service) write(w http.ResponseWriter, r *http.Request, v any) {
	body, err := xml.Marshal(v)
	if err != nil {
		s.log.ErrorContext(r.Context(), "encoding a Uplay response failed", "uri", r.RequestURI, "err", err)
		http.Error(w, "", http.StatusInternalServerError)
		return
	}
	body = append([]byte(xml.Header), body...)

	h := w.Header()
	h.Set("Content-Type", "application/xml; charset=utf-8")
	h.Set("Content-Length", strconv.Itoa(len(body)))
	w.WriteHeader(http.StatusOK)
	if _, err := w.Write(body); err != nil {
		s.log.WarnContext(r.Context(), "writing a Uplay response failed", "uri", r.RequestURI, "err", err)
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
	avatar, quote := s.profile(r.Context(), principal)

	s.log.InfoContext(r.Context(), "uplay user requested",
		"principal", principal, "username", who.Name, "avatar", avatar,
		"optInUbisoft", who.OptInUbisoft, "optInThirdParty", who.OptInThirdParty)

	s.write(w, r, user{
		NS:       contractNS,
		UserID:   r.PathValue("userId"),
		UserName: who.Name,
		// A first and last name are shown on the profile page. There is no
		// real name behind a console account, so the online ID stands in
		// rather than inventing one.
		FirstName: who.Name,
		LastName:  "",
		Email:     who.Email,
		// A date has to be present and comfortably in the past: the overlay is
		// believed to refuse players it thinks are under age, and this is the
		// one place a date is asked for.
		//
		// It is arbitrary, and it is not the player's. **No real date of birth
		// exists to serve.** The console's registration screen never sends one
		// -- that is the PC branch of the form -- so every stored account has
		// zero in the column, and zero would read as year zero. If the REST
		// profile edit is ever used to set one, this is where it should come
		// from.
		//
		// It used to be described as matching what UbiAccountManagement reports
		// for the same player. That stopped being true when that side stopped
		// inventing a date; this is now the only place the value appears.
		BirthDate: "2001-09-27T00:00:00",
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
			{Field: "Timezone", Value: "UTC"},
			{Field: "Avatar", Value: avatar},
			{Field: "Quote", Value: quote},
		}},
	})
}

func (s *Service) handleGetUserProfile(w http.ResponseWriter, r *http.Request) {
	s.handleGetUser(w, r)
}

// handleGetUserProfileFields lists the editable profile fields. There are none:
// nothing here stores a profile the player could edit.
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
	s.write(w, r, struct {
		XMLName  xml.Name `xml:"ArrayOfAccount"`
		NS       string   `xml:"xmlns,attr"`
		Accounts []struct {
			AccountType string `xml:"AccountType"`
			Balance     uint32 `xml:"Balance"`
		} `xml:"Account"`
	}{
		NS: contractNS,
		Accounts: []struct {
			AccountType string `xml:"AccountType"`
			Balance     uint32 `xml:"Balance"`
		}{{AccountType: AccountTypeUplayPoint, Balance: s.balance(r.Context(), principal)}},
	})
}

func (s *Service) handleGetAccountID(w http.ResponseWriter, r *http.Request) {
	// The account identifier is the player's own: one wallet per player, so
	// there is nothing to distinguish beyond who is asking.
	s.write(w, r, struct {
		XMLName xml.Name `xml:"string"`
		NS      string   `xml:"xmlns,attr"`
		Value   string   `xml:",chardata"`
	}{NS: primitiveNS, Value: r.PathValue("userId")})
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
	s.write(w, r, struct {
		XMLName   xml.Name `xml:"ArrayOfPlatform"`
		NS        string   `xml:"xmlns,attr"`
		Platforms []struct {
			PlatformCode string `xml:"PlatformCode"`
			PlatformName string `xml:"PlatformName"`
		} `xml:"Platform"`
	}{
		NS: contractNS,
		Platforms: []struct {
			PlatformCode string `xml:"PlatformCode"`
			PlatformName string `xml:"PlatformName"`
		}{{PlatformCode: PlatformPS3, PlatformName: "PlayStation 3"}},
	})
}

// handleGetGames lists the titles the player has Uplay data for. Only this one
// exists here, and its code is the one the catalog prices against.
func (s *Service) handleGetGames(w http.ResponseWriter, r *http.Request) {
	gameCode := ""
	if len(s.cfg.Catalog.Rewards) > 0 {
		gameCode = s.cfg.Catalog.Rewards[0].GameCode
	}
	s.write(w, r, struct {
		XMLName xml.Name `xml:"ArrayOfGame"`
		NS      string   `xml:"xmlns,attr"`
		Games   []struct {
			GameCode string `xml:"GameCode"`
			GameName string `xml:"GameName"`
		} `xml:"Game"`
	}{
		NS: contractNS,
		Games: []struct {
			GameCode string `xml:"GameCode"`
			GameName string `xml:"GameName"`
		}{{GameCode: gameCode, GameName: "Assassin's Creed Brotherhood"}},
	})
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

	gameCode := ""
	if len(s.cfg.Catalog.Rewards) > 0 {
		gameCode = s.cfg.Catalog.Rewards[0].GameCode
	}
	entries := s.history(r.Context(), principal, gameCode).Entries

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
	s.write(w, r, struct {
		XMLName xml.Name `xml:"string"`
		NS      string   `xml:"xmlns,attr"`
		Value   string   `xml:",chardata"`
	}{NS: primitiveNS, Value: r.URL.Query().Get("url")})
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
// is checked last because some templates carry their parameters there.
func (s *Service) postParam(r *http.Request, name string) string {
	if v := r.URL.Query().Get(name); v != "" {
		return v
	}

	body, err := readBody(r)
	if err != nil {
		s.log.WarnContext(r.Context(), "reading a Uplay POST body failed", "uri", r.RequestURI, "err", err)
		return ""
	}
	if v := valueFromXML(body, name); v != "" {
		return v
	}
	if v := valueFromForm(body, name); v != "" {
		return v
	}

	s.log.WarnContext(r.Context(), "a Uplay POST parameter was missing",
		"param", name, "uri", r.RequestURI, "body", string(body))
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
	principal, identified := s.principal(r)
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
		"principal", principal, "identified", identified,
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
	avatar, quote := s.profile(ctx, principal)

	return bootstrapUser{
		ID:       strconv.FormatUint(uint64(principal), 10),
		UserName: who.Name,
		// A console player has no Ubisoft profile to draw these from, and
		// nothing gates on them; they are shown on the profile page and
		// nowhere else.
		FirstName:   who.Name,
		LastName:    "",
		Email:       who.Email,
		BirthDate:   "1980-01-01T00:00:00",
		Gender:      "M",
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
			{Field: "avatar", Value: avatar},
			{Field: "quote", Value: quote},
			{Field: "timezone", Value: "0"},
		},
		External: []bootstrapExternalAcc{{Type: "psn"}},
	}
}

// DefaultAvatarIcon is the icon a player has before they choose one.
//
// The value is an identifier into Games/Common/iconList.xml, not a URL: the
// overlay looks it up in the collection it built from that file and takes the
// image address from there. Nine is the Brotherhood Ezio. The retail default in
// this slot was one, which is Major Joe Sheridan from R.U.S.E. -- a real icon,
// correctly resolved, from the wrong game.
const DefaultAvatarIcon = "9"

// profile returns the avatar and quote the player has chosen.
//
// Both are stored by the overlay's own edit pages, and both were previously
// sent as constants, so the quote a player submitted came back empty and their
// icon reverted on every boot. The store already kept them; nothing asked.
//
// A player with no account has nowhere to have stored anything, so they get the
// default icon and no quote -- which is also what a registered player gets
// until they set one.
func (s *Service) profile(ctx context.Context, principal uint32) (avatar, quote string) {
	avatar = DefaultAvatarIcon

	id, ok := s.account(ctx, principal)
	if !ok || s.cfg.Store == nil {
		return avatar, ""
	}

	fields, err := s.cfg.Store.UbiProfile(ctx, id)
	if err != nil {
		s.log.ErrorContext(ctx, "reading the Uplay profile failed",
			"principal", principal, "account", id, "err", err)
		return avatar, ""
	}

	// The edit pages post one field name and the profile page another, and the
	// store keeps whichever arrived, so both spellings are looked for.
	if v := firstOf(fields, "avatar", "Avatar"); v != "" {
		avatar = v
	}
	return avatar, firstOf(fields, "quote", "Quote")
}

// firstOf returns the first key that is present and non-empty.
func firstOf(fields map[string]string, keys ...string) string {
	for _, k := range keys {
		if v := fields[k]; v != "" {
			return v
		}
	}
	return ""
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
		"uri", r.RequestURI,
		"note", "answered with no sections, which keeps the bootstrap chain moving")

	w.Header().Set("Content-Type", "text/xml; charset=utf-8")
	if _, err := w.Write([]byte(xml.Header + "<ArrayOfSectionClient/>\n")); err != nil {
		s.log.ErrorContext(r.Context(), "writing the help sections failed", "err", err)
	}
}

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
	s.log.InfoContext(r.Context(), "uplay profile edit refused", "token", token, "uri", r.RequestURI)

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
	if err := s.readBody(r, &body); err != nil {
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

	if err := s.cfg.Store.UpdateUbiProfile(r.Context(), account, fields, time.Now().Unix()); err != nil {
		s.log.ErrorContext(r.Context(), "saving a profile edit failed", "account", account, "err", err)
		s.writeProfileFault(w, r, "LspError")
		return
	}

	s.log.InfoContext(r.Context(), "uplay profile updated",
		"principal", principal, "account", account, "fields", len(fields))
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
	if err := s.readBody(r, &body); err != nil {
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
		if err := s.cfg.Store.UpdateUbiProfile(r.Context(), account, fields, time.Now().Unix()); err != nil {
			s.log.ErrorContext(r.Context(), "saving a user info edit failed", "account", account, "err", err)
			s.writeProfileFault(w, r, "LspError")
			return
		}
	}

	s.log.InfoContext(r.Context(), "uplay user info updated",
		"principal", principal, "account", account, "fields", len(fields))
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

// readBody decodes a posted document, whichever namespace it carries.
func (s *Service) readBody(r *http.Request, into any) error {
	body, err := io.ReadAll(io.LimitReader(r.Body, 64*1024))
	if err != nil {
		return err
	}
	return xml.Unmarshal(body, into)
}
