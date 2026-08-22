package main

import (
	"fmt"
	"math/rand"
	"net/http"
	"net/url"
	"strings"
	"time"
)

// The overlay's user interface is a Flash movie, Main/Main.feu inside the
// package archive, and its logic never touches the network directly. It reaches
// the native host through an injected bridge -- Send(cmd, args...) outbound,
// ExtendedEvents.<Name>.onEvent(...) inbound -- and the host performs the HTTP
// on its behalf.
//
// That makes the Flash page, not the ELF, the authority on the web surface: it
// composes every URL and it decides which replies count. This file replicates
// that half. Its citations are line numbers in the decompiled movie rather than
// addresses in the binary; a check tagged "flash Main.feu.as:NNNN" was read
// there, and the two sources are never mixed.
//
// The outbound bridge calls that carry the web surface:
//
//	UPlayServiceCallGET(serverIPAddress, requestID)
//	UPlayServiceCallPOST(serverIPAddress, xmlRequest, requestID)
//	UPlayServiceCancel(requestID)
//
// and the reply comes back as
//
//	ExtendedEvents.UPlayServiceResponse.onEvent(responseBody, requestID, status)

// flashSrc tags a check read out of the decompiled movie.
func flashSrc(loc string) string { return "flash " + loc }

// requestIDAlphabet is the letter set the movie appends, read from
// Main.feu.as:14498.
const requestIDAlphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"

// newRequestID reproduces Service.connectToBrowser at Main.feu.as:14500:
//
//	_requestID = _requestID + Math.round(Math.random()*10000000) + <letter>
//
// The base is the service's own REQUEST_ID constant, so the value that goes on
// the wire looks like "BootstrapService8342119k". The host is expected to echo
// it back untouched; the movie drops any reply whose identifier differs
// (Main.feu.as:14526), silently and with no error shown, so a host that
// normalises or regenerates the identifier leaves the overlay waiting forever.
//
// Note that a timeout retry calls connectToBrowser again, which appends a
// second suffix rather than replacing the first.
func newRequestID(base string, rng *rand.Rand) string {
	n := rng.Intn(10000001)
	letter := requestIDAlphabet[rng.Intn(len(requestIDAlphabet))]
	return fmt.Sprintf("%s%d%c", base, n, letter)
}

// service is one of the calls the movie makes, with the URL it composes itself.
type service struct {
	// requestIDBase is the REQUEST_ID constant the identifier is built on.
	requestIDBase string
	method        string
	// path is appended to uplay_WebServiceBaseUrl.
	path string
	// source is where in the movie the URL was read from.
	source string
	// purpose says what the overlay does with the answer.
	purpose string
}

// services are the seven calls the movie composes.
//
// "UplayUserId" is a literal path segment: the movie emits it verbatim with no
// substitution of its own (Main.feu.as:21315 and the lines beside it). Whether
// the native host rewrites it before the request leaves the console has not
// been observed, so this tool sends it literally and says so.
var services = map[string]service{
	"bootstrap": {
		requestIDBase: "BootstrapService", method: http.MethodGet,
		path:   "XML/UplayUserId/{platform}/{gameCode}/{culture}/",
		source: "Main.feu.as:21315",
		purpose: "the single document the whole overlay is built from: the game list, " +
			"the action list, the reward list, the history and the player",
	},
	"help": {
		requestIDBase: "HelpService", method: http.MethodGet,
		path: "XML/getHelpSections/", source: "Main.feu.as:14704",
		purpose: "the help pages the overlay offers from its menu",
	},
	"history": {
		requestIDBase: "HistoryService", method: http.MethodGet,
		path:    "XML/UplayUserId/History/{culture}/?pCode={platform}&max={maxRows}&start={startRow}",
		source:  "Main.feu.as:23179",
		purpose: "the player's past purchases and completed actions",
	},
	"secureurl": {
		requestIDBase: "GetSecureUrlService", method: http.MethodGet,
		path: "XML/GetSecureURL/?url={url}", source: "Main.feu.as:23400",
		purpose: "turns a reward's download location into one the console may fetch",
	},
	"profile": {
		requestIDBase: "EditUserProfileService", method: http.MethodPost,
		path: "XML/UplayUserId/Profile", source: "Main.feu.as:22612",
		purpose: "saves the avatar, quote and time zone the player picked",
	},
	"userinfo": {
		requestIDBase: "EditUserInfoService", method: http.MethodPost,
		path: "XML/UplayUserId/UserInfos", source: "Main.feu.as:22854",
		purpose: "saves the player's name, e-mail and opt-in choices",
	},
	"buyreward": {
		requestIDBase: "BuyRewardService", method: http.MethodPost,
		path: "XML/UplayUserId/Rewards/{platform}", source: "Main.feu.as:22993",
		purpose: "spends tokens on a reward",
	},
}

// serviceOrder keeps the report reading in the order the overlay uses them.
var serviceOrder = []string{"bootstrap", "help", "history", "secureurl"}

// resolve fills a service's URL template the way the movie concatenates it.
//
// userID is what the literal "UplayUserId" segment becomes. The movie itself
// substitutes nothing -- it emits that segment verbatim -- so passing an empty
// userID reproduces exactly what leaves the Flash side, and passing the account
// the session logged in as reproduces what the native host is believed, but has
// not been observed, to send on.
func (s service) resolve(base, userID string, o *options) string {
	if !strings.HasSuffix(base, "/") {
		base += "/"
	}
	if userID != "" {
		s.path = strings.Replace(s.path, "UplayUserId", userID, 1)
	}
	r := strings.NewReplacer(
		"{platform}", o.platform,
		"{gameCode}", o.gameCode,
		"{culture}", o.culture,
		"{maxRows}", fmt.Sprint(o.maxRows),
		"{startRow}", fmt.Sprint(o.startRow),
		"{url}", url.QueryEscape(o.secureURL),
	)
	return base + r.Replace(s.path)
}

// ServiceVerdict is what Service.onServiceResponse would have decided.
type ServiceVerdict struct {
	Dropped  bool // the identifier did not match, so no event fired at all
	Accepted bool
	Reason   string
}

// JudgeServiceResponse is Service.onServiceResponse, Main.feu.as:14521.
//
// In order:
//
//	14526  if the echoed requestID is not the one we sent, return -- no event,
//	       no error, no timeout cleared; the overlay simply waits
//	14528  clear the timeout
//	14530  if the status is not the string "200", fail
//	14532  if the body is empty, fail
//	14534  otherwise dispatch COMPLETE
//
// The status is compared as a string, so a host that hands the movie a number
// fails every call. The failure path parses the body for FaultNum and
// FaultDesc (Main.feu.as:14550 onwards), which is why an empty body is a
// failure the player sees as a bare error rather than a message.
func JudgeServiceResponse(sentID, echoedID, status, body string) ServiceVerdict {
	if echoedID != sentID {
		return ServiceVerdict{Dropped: true, Reason: fmt.Sprintf(
			"the reply echoes requestID %q but the movie sent %q; Main.feu.as:14526 returns without firing any event, so the overlay waits forever", echoedID, sentID)}
	}
	if status != "200" {
		return ServiceVerdict{Reason: fmt.Sprintf(
			"the status is %q; Main.feu.as:14530 compares it against the string \"200\" and dispatches FAILED otherwise", status)}
	}
	if body == "" {
		return ServiceVerdict{Reason: "the body is empty; Main.feu.as:14532 dispatches FAILED and hands the empty document to parseError"}
	}
	return ServiceVerdict{Accepted: true, Reason: fmt.Sprintf("the reply is status \"200\" with %d bytes of body, so COMPLETE is dispatched", len(body))}
}

// stepBridgeServices issues the calls the Flash page would ask the host to
// make, with identifiers of the shape the page generates, and judges each
// answer the way the page judges it.
//
// The host is what performs the HTTP, so this tool performs it too; what is
// being tested is whether the answer would survive the page's own checks.
func stepBridgeServices(rep *Report, st *bootState) {
	rep.Step("Flash bridge services")

	base := st.webBase
	if base == "" {
		base = "http://" + st.opts.server + "/UplayServices/UplayFacade/ProfileServicesFacadeRESTXML.svc/REST/"
		rep.Note("uplay_WebServiceBaseUrl was not advertised; using the retail-shaped path %s", base)
	}
	rng := rand.New(rand.NewSource(time.Now().UnixNano()))

	if id := st.userIDForURL(); id != "" {
		rep.Note("the literal \"UplayUserId\" segment is replaced with %q; the movie emits it verbatim (%s) and the host is believed, but not observed, to substitute it",
			id, flashSrc("Main.feu.as:21315"))
	} else {
		rep.Note("the literal \"UplayUserId\" segment is sent verbatim, which is exactly what leaves the Flash side (%s)", flashSrc("Main.feu.as:21315"))
	}

	for _, name := range serviceOrder {
		svc := services[name]
		if name == "secureurl" && st.opts.secureURL == "" {
			rep.Note("%s skipped: no -secure-url was given to look up", name)
			continue
		}

		id := newRequestID(svc.requestIDBase, rng)
		target := svc.resolve(base, st.userIDForURL(), st.opts)
		rep.Note("%s: %s %s (URL composed at %s)", name, svc.method, target, svc.source)
		rep.Note("   requestID %q, which the host must echo untouched (%s)", id, flashSrc("Main.feu.as:14526"))
		rep.Note("   %s", svc.purpose)

		body, status, err := fetchStatus(target, st.opts.timeout)
		if err != nil {
			rep.Fail("%s could not be reached: %v", name, err)
			continue
		}

		// The host echoes the identifier it was handed. A host that did not
		// would be the fault, not the server, so this tool echoes it and says
		// what the movie would do with a mismatch.
		v := JudgeServiceResponse(id, id, fmt.Sprint(status), string(body))
		if !v.Accepted {
			rep.Reject(flashSrc("Main.feu.as:14521"), "%s: %s", name, v.Reason)
			continue
		}
		rep.Accept(flashSrc("Main.feu.as:14521"), "%s: %s", name, v.Reason)

		if name == "bootstrap" {
			st.bootstrap = body
			judgeBootstrap(rep, body, st.opts)
		}
	}

	// The three POST services change state, so they are named rather than
	// fired. A run that exercised them would alter the account it is testing.
	for _, name := range []string{"profile", "userinfo", "buyreward"} {
		svc := services[name]
		rep.Note("%s not exercised: %s %s -- %s (%s)",
			name, svc.method, svc.resolve(base, st.userIDForURL(), st.opts), svc.purpose, flashSrc(svc.source))
	}
}

func fetchStatus(u string, timeout time.Duration) ([]byte, int, error) {
	client := &http.Client{Timeout: timeout}
	resp, err := client.Get(u)
	if err != nil {
		return nil, 0, err
	}
	defer resp.Body.Close()
	body, err := readAll(resp)
	return body, resp.StatusCode, err
}
