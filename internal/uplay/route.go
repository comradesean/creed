// Routing for the overlay REST surface: mounting on the mux, splitting the
// path into segments, and matching those segments to a handler. The handlers
// themselves live in service.go.

package uplay

import (
	"github.com/comradesean/acb-server/internal/store"
	"net/http"
	"strings"
)

// Mount registers the service on a shared mux.
//
// One route takes everything under the prefix and the path is matched by hand
// below. ServeMux patterns cannot express this template set: the user
// identifier is the first segment of most templates but some begin with a
// literal instead, so "{userId}/Accounts/" and "Platforms/{cultureName}/"
// overlap without either being more specific, and registering both panics.
func (s *Service) Mount(mux *http.ServeMux) {
	for _, p := range s.mountPoints() {
		mux.HandleFunc(p, s.dispatch)
	}
}

// prefixes lists the mounted paths, longest first so that matching picks the
// marked one when both would fit.
// mountPoints lists the paths registered on the mux.
//
// It is deliberately wider than prefixes: a request carrying a session token
// arrives under SessionPrefix and would never match the service path, so the
// mux has to accept it and let dispatch strip the token before matching. The
// token itself varies per console, so the fixed part in front of it is all
// there is to register.
func (s *Service) mountPoints() []string {
	out := append([]string{}, s.prefixes()...)
	out = append(out, SessionPrefix)
	if s.cfg.Probe != "" {
		out = append(out, "/"+strings.Trim(s.cfg.Probe, "/")+SessionPrefix)
	}
	return out
}

func (s *Service) prefixes() []string {
	if s.cfg.Probe == "" {
		return []string{Prefix}
	}
	return []string{"/" + strings.Trim(s.cfg.Probe, "/") + Prefix, Prefix}
}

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
	// Take the session token off first, so prefix matching sees the path the
	// overlay would have built without one.
	//
	// This has to happen here and nowhere else. The token is a bearer
	// credential -- whoever holds it is treated as that player -- and every log
	// line below prints a URI. Stripping it centrally keeps it out of all of
	// them, and out of the upstream content fetcher, which would otherwise put
	// it in a GET line to Ubisoft's CDN.
	token, path := splitSessionToken(r.URL.Path)
	if token != "" {
		r = requestWithSession(r, token)
	}

	rest := path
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
			"uri", redactSession(r.RequestURI),
			"session", store.UplaySessionID(token),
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
		"method", r.Method, "uri", redactSession(r.RequestURI))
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
