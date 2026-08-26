// Package onlineconfig implements Ubisoft's OnlineConfigService, the HTTP
// endpoint the game contacts before anything else.
//
// The client requests:
//
//	GET /OnlineConfigService.svc/GetOnlineConfig?onlineConfigID=<id>&target=client&psnTicket=<ticket>
//	Host: onlineconfigservice.ubi.com
//
// and parses the response with a hand-rolled JSON reader
// (Client/OnlineConfig/JsonParser.cpp) that scans for the literals `"Name":"`
// and `","Values":[`. The reply is therefore an array of name/value-list pairs.
//
// The values include the Quazal station URLs for the authentication server, so
// redirecting this one hostname is enough to bring the whole backend under our
// control -- the client discovers everything else from here.
package onlineconfig

import (
	"context"
	"encoding/json"
	"log/slog"
	"net/http"
	"strconv"
	"strings"
	"time"

	"github.com/comradesean/acb-server/internal/store"
	"github.com/comradesean/acb-server/internal/uplay"
)

// Path is the only route the game ever requests.
const Path = "/OnlineConfigService.svc/GetOnlineConfig"

// Entry is one configuration setting. The client models every setting as a
// name with a list of values, even though in practice each has exactly one.
type Entry struct {
	Name   string   `json:"Name"`
	Values []string `json:"Values"`
}

// Config describes where the client should be pointed.
type Config struct {
	// Advertise is the address the client should use to reach us. This is what
	// gets embedded in the station URLs, so it must be reachable from the
	// client's point of view rather than being a bind address.
	Advertise string

	// AuthPort is the UDP port of the authentication (PRUDP) server.
	AuthPort uint16

	// SessionCarrier selects how the Uplay session token is handed to the
	// overlay: "both" (the default), "cookie", or "path".
	//
	// It exists to settle one question by elimination. The overlay's HTTP
	// client carries libcurl's cookie engine but never returns the cookie, and
	// there are two readings of that: the jar is switched off, or something
	// else swallowed it. Serving "cookie" removes the path segment, so if the
	// overlay still identifies itself the cookie works after all, and if it
	// stops, the jar really is off.
	//
	// Not a knob to leave turned: "cookie" breaks identification outright if
	// the jar is off, and "path" is what this client is known to answer to.
	SessionCarrier string

	// IdentifyUplay resolves the PSN ticket a config request carries into a
	// session token naming the player, or returns false when it cannot.
	//
	// It exists because the Uplay overlay never identifies itself: it sends a
	// compile-time literal where a player id belongs. The token this returns
	// is folded into the web service base URL below, which the overlay does
	// read, so its own requests end up carrying an identity it has no idea it
	// is carrying.
	//
	// Returning false must leave the rest of the configuration intact. The
	// game needs the station URLs whether or not the overlay can be
	// identified, and a config request is not the place to fail a boot.
	IdentifyUplay func(ctx context.Context, psnTicket string) (token string, ok bool)

	// Probe is a marker segment inserted at the front of the Uplay web
	// service path, or empty for none.
	//
	// It exists to answer one question: does the overlay ever use the web
	// service base URL we hand it? The value reaches the Flash layer only by
	// being read back out of this response and passed across the host's
	// variable bridge, so a request carrying the marker proves that whole
	// chain works, and silence localises the fault to it. Nothing else about
	// the URL changes, and the service answers on the marked path as well as
	// the plain one, so serving it costs nothing.
	Probe string
}

// Service serves the online configuration.
type Service struct {
	cfg Config
	log *slog.Logger
}

// SessionPrefix is where a minted Uplay session token sits in the web service
// base URL. The overlay treats the whole base as opaque and prefixes it onto
// every REST call, so the token comes back on each one.
const SessionPrefix = "/s/"

// SessionCookie is the cookie the session token is also offered in. It must
// match uplay.SessionCookie.
const SessionCookie = "UplaySession"

// New builds a Service.
func New(cfg Config, log *slog.Logger) *Service {
	if log == nil {
		log = slog.Default()
	}
	return &Service{cfg: cfg, log: log}
}

// Entries returns the configuration handed to the client.
//
// The PS3 build reads SandboxUrlPS3 and TrackingSandboxURLPS3; the PC build
// reads SandboxUrl and SandboxUrlWS. Both sets are served because the extra
// keys are simply ignored by whichever client is asking, and doing so keeps a
// single response valid for either platform.
func (s *Service) Entries() []Entry { return s.entries("") }

// entries builds the configuration, optionally carrying an Uplay session token.
//
// The token goes into uplay_WebServiceBaseUrl and **nowhere else**. It must not
// reach uplay_PackageBaseUrl or uplay_DynContentBaseUrl: those are served from
// a process-wide cached archive, so a token baked into one would be minted for
// whichever console fetched first and then handed, byte for byte, to every
// other console -- one player's identity served to another. Content URLs are
// the same for everybody by design and must stay that way.
func (s *Service) entries(token string) []Entry {
	var (
		addr    = s.cfg.Advertise
		port    = strconv.Itoa(int(s.cfg.AuthPort))
		station = "prudp:/address=" + addr + ";port=" + port
		base    = "http://" + addr
	)

	return []Entry{
		// PS3 station URLs.
		{Name: "SandboxUrlPS3", Values: []string{station}},
		{Name: "TrackingSandboxURLPS3", Values: []string{station}},

		// PC station URLs, kept for cross-platform parity.
		{Name: "SandboxUrl", Values: []string{station}},
		{Name: "SandboxUrlWS", Values: []string{addr + ":" + port}},

		// Uplay service endpoints, served by us so the client never reaches
		// Ubisoft. The overlay fetches this response itself -- it carries its
		// own copy of the Quazal online config client -- and hands the values
		// to its Flash layer across a variable bridge.
		//
		// The overlay composes each name from a stored "uplay_" prefix and the
		// bare key. Both are in UPlayBrowser.ppu.elf as UTF-16 -- "uplay_",
		// "WebServiceBaseUrl", "PackageBaseUrl", "DynContentBaseUrl",
		// "DynContentSecureBaseUrl" -- alongside the 21 UPlayVar_ names its
		// Flash layer asks for. Searching that binary for ASCII finds none of
		// them and is how this was briefly, wrongly, marked unverified.
		//
		// The browser appends "XML/" to the web service base and resolves its
		// REST templates against the result.
		//
		// The paths are the retail ones and only the host is ours. Retail
		// served the content keys from static8.cdn.ubi.com, which is still up,
		// and the web service from wsuplay.ubi.com, which is not. Keeping the
		// paths means content mirrored from the original host needs no
		// rewriting. See docs/uplay.md.
		//
		// They are spelled from the uplay package's own mount points so the
		// advertised URLs cannot drift from where the service actually answers:
		// the web service base is uplay.Prefix without the "XML/" the browser
		// appends, and the content URLs hang off uplay.ContentPrefix.
		{Name: "uplay_WebServiceBaseUrl", Values: []string{base + s.probe() + s.sessionSegment(token) + strings.TrimSuffix(uplay.Prefix, "XML/")}},
		{Name: "uplay_PackageBaseUrl", Values: []string{base + uplay.ContentPrefix + "Packages/1.0.1/"}},
		{Name: "uplay_DynContentBaseUrl", Values: []string{base + uplay.ContentPrefix}},
		{Name: "uplay_DynContentSecureBaseUrl", Values: []string{base + "/"}},

		// Not referenced by the PS3 build, but read by the PC one. Unknown
		// names are ignored, so serving them keeps one response valid for both.
		//
		// Confirmed rather than assumed: the browser carries exactly four bare
		// key names, composed with the "uplay_" prefix at 0x487EE4 by the config
		// accessor -- WebServiceBaseUrl, PackageBaseUrl, DynContentBaseUrl and
		// DynContentSecureBaseUrl. Neither of the two below occurs anywhere in
		// UPlayBrowser.ppu.elf in any encoding, so nothing on this console can
		// ask for them.
		{Name: "uplay_DownloadServiceUrl", Values: []string{base + "/UplayServices/UplayFacade/DownloadServicesRESTXML.svc/REST/XML/?url="}},
		{Name: "uplay_LinkappBaseUrl", Values: []string{base + "/u/Uplay/Packages/linkapp/1.1/"}},
	}
}

// probe returns the marker as a leading path segment, or empty.
// sessionSegment renders a token as a path segment, or nothing.
//
// The token is checked against its own shape before it is used. It came from a
// mint on this server, so this is belt and braces -- but it is also the last
// point before the value is written into a URL that a client will echo back,
// and a malformed one must never get that far.
func (s *Service) sessionSegment(token string) string {
	if token == "" || !store.ValidUplaySessionToken(token) {
		return ""
	}
	if s.cfg.SessionCarrier == "cookie" {
		return ""
	}
	return strings.TrimSuffix(SessionPrefix, "/") + "/" + token
}

func (s *Service) probe() string {
	if s.cfg.Probe == "" {
		return ""
	}
	return "/" + strings.Trim(s.cfg.Probe, "/")
}

// Mount registers the config route on a shared mux.
//
// The port is shared with the Uplay REST service, so this registers only the
// one path it answers and leaves the catch-all to whoever owns the listener.
func (s *Service) Mount(mux *http.ServeMux) {
	mux.HandleFunc(Path, s.handleGetOnlineConfig)
}

// Handler returns the config service on a mux of its own, for tests and for
// serving it in isolation.
func (s *Service) Handler() http.Handler {
	mux := http.NewServeMux()
	s.Mount(mux)
	return mux
}

func (s *Service) handleGetOnlineConfig(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()

	// Identify the caller from the ticket it brought, and hand the overlay a
	// token naming them. A request without a usable ticket still gets the whole
	// configuration -- the game needs its station URLs regardless -- it just
	// gets one the overlay cannot be identified through, and the Uplay surface
	// then refuses rather than guessing.
	//
	// The ticket is not proof of anything. It is signed by Sony and this server
	// cannot check that signature; under RPCS3 it is issued by RPCN, which
	// anyone can mint. Reading a name out of it is exactly as trustworthy as
	// reading the name a client types into Login, which is what the RMC side
	// already does -- so this inherits that weakness rather than adding one.
	// See docs/accounts.md.
	token := ""
	if s.cfg.IdentifyUplay != nil {
		if minted, ok := s.cfg.IdentifyUplay(r.Context(), q.Get("psnTicket")); ok {
			token = minted
		}
	}

	// Neither the ticket nor the token is logged. The ticket carries an
	// identity and the token *is* one: printing either would put a live
	// credential in a file that gets pasted into bug reports. The short id
	// names the session without granting it.
	s.log.InfoContext(r.Context(), "online config requested",
		"remote", r.RemoteAddr,
		"onlineConfigID", q.Get("onlineConfigID"),
		"target", q.Get("target"),
		"hasPSNTicket", q.Get("psnTicket") != "",
		"uplaySession", store.UplaySessionID(token),
	)

	body, err := json.Marshal(s.entries(token))
	if err != nil {
		s.log.ErrorContext(r.Context(), "encoding online config failed", "err", err)
		http.Error(w, "", http.StatusInternalServerError)
		return
	}

	// Hand the session back as a cookie as well as in the base URL.
	//
	// The overlay's HTTP client carries libcurl's whole cookie engine -- the
	// jar, the parser, the domain matching, the "failed to save cookies"
	// warning -- so a session cookie is very likely how the retail service
	// resolved a caller it had given no identity to. It is also the better
	// place for one: a cookie stays out of the request path, and so out of
	// logs, out of Referer, and out of anything that records a URI.
	//
	// Whether the jar is actually *enabled* is not established -- libcurl only
	// activates it when the application sets a cookie file, which is an enum
	// and leaves no string behind. So this is offered alongside the path
	// segment rather than instead of it, and the REST surface prefers whichever
	// arrives. If the cookie comes back, the segment can go.
	//
	// No Secure attribute: this client has no TLS at all (no SSL_CTX, no
	// openssl, no sceSsl anywhere in its binary), so marking the cookie Secure
	// would stop it ever being sent.
	if token != "" && s.cfg.SessionCarrier != "path" {
		http.SetCookie(w, &http.Cookie{
			Name:     SessionCookie,
			Value:    token,
			Path:     "/",
			HttpOnly: true,
			MaxAge:   int(store.UplaySessionTTL / time.Second),
		})
	}

	// Mimic the original IIS response. The client is not known to care, but
	// matching it costs nothing and removes a variable when debugging.
	h := w.Header()
	h.Set("Cache-Control", "private")
	h.Set("Content-Type", "application/json; charset=utf-8")
	h.Set("Content-Length", strconv.Itoa(len(body)))
	h.Set("Server", "Microsoft-IIS/7.5")
	h.Set("X-AspNet-Version", "2.0.50727")
	h.Set("X-Powered-By", "ASP.NET")

	w.WriteHeader(http.StatusOK)
	if _, err := w.Write(body); err != nil {
		s.log.WarnContext(r.Context(), "writing online config failed", "err", err)
	}
}
