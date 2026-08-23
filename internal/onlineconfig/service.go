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
	"encoding/json"
	"log/slog"
	"net/http"
	"strconv"
	"strings"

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
func (s *Service) Entries() []Entry {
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
		{Name: "uplay_WebServiceBaseUrl", Values: []string{base + s.probe() + strings.TrimSuffix(uplay.Prefix, "XML/")}},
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

	// The PS3 build sends its PSN ticket here. We do not validate it: the
	// ticket is signed by Sony and we have no way to verify it, nor any need
	// to -- identity is established later over RMC.
	s.log.InfoContext(r.Context(), "online config requested",
		"remote", r.RemoteAddr,
		"onlineConfigID", q.Get("onlineConfigID"),
		"target", q.Get("target"),
		"hasPSNTicket", q.Get("psnTicket") != "",
	)

	body, err := json.Marshal(s.Entries())
	if err != nil {
		s.log.ErrorContext(r.Context(), "encoding online config failed", "err", err)
		http.Error(w, "", http.StatusInternalServerError)
		return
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
