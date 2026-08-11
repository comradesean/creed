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
	"fmt"
	"log/slog"
	"net"
	"net/http"
	"strconv"
	"time"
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
		// Ubisoft. These four are the keys the PS3 Uplay browser actually
		// reads; it builds each setting name by concatenating the "uplay_"
		// prefix with the bare key.
		//
		// The browser appends "XML/" to the web service base and resolves its
		// REST templates against the result.
		{Name: "uplay_WebServiceBaseUrl", Values: []string{base + "/UplayServices/UplayFacade/ProfileServicesFacadeRESTXML.svc/REST/"}},
		{Name: "uplay_PackageBaseUrl", Values: []string{base + "/u/Uplay/Packages/1.0.1/"}},
		{Name: "uplay_DynContentBaseUrl", Values: []string{base + "/u/Uplay/"}},
		{Name: "uplay_DynContentSecureBaseUrl", Values: []string{base + "/"}},

		// Not referenced by the PS3 build, but read by the PC one. Unknown
		// names are ignored, so serving them keeps one response valid for both.
		{Name: "uplay_DownloadServiceUrl", Values: []string{base + "/UplayServices/UplayFacade/DownloadServicesRESTXML.svc/REST/XML/?url="}},
		{Name: "uplay_LinkappBaseUrl", Values: []string{base + "/u/Uplay/Packages/linkapp/1.1/"}},
	}
}

// Handler returns the HTTP handler for the config service.
func (s *Service) Handler() http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc(Path, s.handleGetOnlineConfig)
	mux.HandleFunc("/", s.handleNotFound)
	return mux
}

func (s *Service) handleGetOnlineConfig(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()

	// The PS3 build sends its PSN ticket here. We do not validate it: the
	// ticket is signed by Sony and we have no way to verify it, nor any need
	// to -- identity is established later over RMC.
	s.log.Info("online config requested",
		"remote", r.RemoteAddr,
		"onlineConfigID", q.Get("onlineConfigID"),
		"target", q.Get("target"),
		"hasPSNTicket", q.Get("psnTicket") != "",
	)

	body, err := json.Marshal(s.Entries())
	if err != nil {
		s.log.Error("encoding online config failed", "err", err)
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
		s.log.Warn("writing online config failed", "err", err)
	}
}

func (s *Service) handleNotFound(w http.ResponseWriter, r *http.Request) {
	// Log these loudly: an unexpected request is usually the client asking for
	// a service we have not implemented yet, which is exactly what we want to
	// find out about.
	s.log.Warn("unhandled request", "remote", r.RemoteAddr, "method", r.Method, "uri", r.RequestURI)
	w.Header().Set("Content-Length", "0")
	w.WriteHeader(http.StatusNotFound)
}

// Serve listens on addr and serves the config service until the listener fails.
func (s *Service) Serve(addr string) error {
	ln, err := net.Listen("tcp", addr)
	if err != nil {
		return fmt.Errorf("listen %s: %w", addr, err)
	}
	return s.ServeListener(ln)
}

// ServeListener serves on an existing listener.
func (s *Service) ServeListener(ln net.Listener) error {
	srv := &http.Server{
		Handler: s.Handler(),
		// The client opens a connection per request and can be slow to send it.
		ReadHeaderTimeout: 30 * time.Second,
		IdleTimeout:       60 * time.Second,
	}
	s.log.Info("online config service listening", "addr", ln.Addr().String(), "advertise", s.cfg.Advertise)
	return srv.Serve(ln)
}
