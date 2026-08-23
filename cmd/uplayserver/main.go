// Command uplayserver runs the Uplay browser overlay's HTTP surface: the
// online config bootstrap the client contacts first, and the Uplay REST
// facade plus browser content the in-game overlay talks to afterwards.
//
// This is deliberately a separate process from cmd/acbserver, which runs the
// PRUDP/RMC multiplayer backend. Uplay was Ubisoft's cross-title platform,
// not something that belongs welded to one game's multiplayer server; the two
// share nothing in memory, only the player database (see internal/store's WAL
// note) and an agreement on the game server's advertise address and auth
// port, which this process needs to hand out in its bootstrap replies.
package main

import (
	"context"
	"flag"
	"fmt"
	"log/slog"
	"os"
	"os/signal"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"

	"github.com/comradesean/acb-server/internal/envflag"
	"github.com/comradesean/acb-server/internal/onlineconfig"
	"github.com/comradesean/acb-server/internal/services"
	playerstore "github.com/comradesean/acb-server/internal/store"
	"github.com/comradesean/acb-server/internal/uplay"
	"github.com/comradesean/acb-server/internal/web"
)

// EnvAdvertise names the setting that carries the advertise address, in .env
// or the environment. A command line -advertise still beats both. Shared with
// cmd/acbserver -- both processes need to agree on this server's address.
const EnvAdvertise = "ACB_ADVERTISE"

// EnvGameAuthPort names the setting that carries the game server's auth port,
// in .env or the environment. A command line -game-auth-port still beats
// both. The default matches cmd/acbserver's own -auth-port default, so the
// common case of one game server and one Uplay server on the same host needs
// no configuration at all -- this only has to be set when acbserver's
// -auth-port is changed from 21030.
const EnvGameAuthPort = "ACB_GAME_AUTH_PORT"

// EnvHTTP names the setting that carries the HTTP listen address, in .env or
// the environment. A command line -http still beats both -- a listen address
// is exactly the kind of thing worth overriding by hand for one run, the same
// reasoning -advertise's env pairing already follows.
const EnvHTTP = "ACB_HTTP"

// The settings below have no command-line flag, for the same reason
// cmd/acbserver's equivalents don't: each names a path or a long-lived policy
// value, the kind of thing set once in .env and left alone rather than typed
// fresh per invocation. EnvUplayCatalog and EnvDB are the same names and the
// same values cmd/acbserver uses for its own copies of these settings -- keep
// them in step, the way the two -uplay-catalog flags used to have to be kept
// in step by hand before both moved to ACB_UPLAY_CATALOG. (The log settings
// both processes read live in internal/envflag, shared outright.)
const (
	EnvUplayCatalog    = "ACB_UPLAY_CATALOG"
	EnvUplayContent    = "ACB_UPLAY_CONTENT"
	EnvUplayUpstream   = "ACB_UPLAY_UPSTREAM"
	EnvUplayProbe      = "ACB_UPLAY_PROBE"
	EnvUplayPatchVars  = "ACB_UPLAY_PATCH_VARS"
	EnvUplayPage       = "ACB_UPLAY_PAGE"
	EnvUplayPageAssets = "ACB_UPLAY_PAGE_ASSETS"
	EnvDB              = "ACB_DB"
)

const (
	DefaultUplayCatalog = "runtime/assets/uplay/catalog.json"
	DefaultUplayContent = "runtime/assets/uplay/content"
	DefaultUplayProbe   = "uplay-probe"
	DefaultDB           = "runtime/data/acbserver.sqlite"
)

func main() {
	// Ctrl-C, or a supervisor stopping the service, cancels this. Everything
	// below is shut down through it rather than by killing the process, so that
	// a transfer in flight is either finished or reported as unfinished.
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	if err := run(ctx); err != nil {
		slog.Error("fatal", "err", err)
		os.Exit(1)
	}
}

func run(ctx context.Context) error {
	var (
		advertise    = flag.String("advertise", "", "address to advertise to clients (defaults to the primary local IP)")
		gameAuthPort = flag.Uint("game-auth-port", 21030, "UDP port of the game server's authentication service (cmd/acbserver's -auth-port); the bootstrap reply hands this out, so it must match")
		httpAddr     = flag.String("http", ":80", "listen address for the online config service and the Uplay web service; "+EnvHTTP+" in .env also works, this still wins")
		envPath      = flag.String("env", ".env", "settings file; missing is fine, and a real environment variable of the same name overrides it. See .env.example")
		logSource    = flag.Bool("log-source", false, "record the file and line that emitted each log record")
		verbose      = flag.Bool("v", false, "debug logging: the server's decisions in detail")
		trace        = flag.Bool("trace", false, "trace logging: every request (implies -v)")
	)
	flag.Parse()

	// Settings come from .env, read before the logger is built because
	// ACB_LOG_DIR and ACB_LOG_FORMAT are two of the things the logger reads;
	// envflag.Setup is that ordering, shared with cmd/acbserver.
	envValues, envLookup, logger, err := envflag.Setup(*envPath, "uplayserver", *logSource, *verbose, *trace)
	if err != nil {
		return err
	}
	defer logger.Close()

	log := logger.Logger

	// -http still exists and still wins when given; ACB_HTTP is for the
	// docker-compose case, the same reasoning -advertise/ACB_ADVERTISE
	// already follows.
	httpAddrVal, httpAddrSource, err := envflag.ResolveString("http", *httpAddr, EnvHTTP, envValues, *envPath)
	if err != nil {
		return err
	}
	log.Info("http listen address resolved", "addr", httpAddrVal, "from", httpAddrSource)

	// No command-line flag on the settings below -- each names a path or a
	// long-lived policy value; see the const block above EnvDB. These five use
	// ResolveOptional rather than envLookup because an explicit empty value is
	// meaningful for each -- no persistence, no catalog, no local mirror, no
	// upstream fetch, no probe marker -- and has to stay distinguishable from
	// being unset.
	dbPath, dbPathSource := envflag.ResolveOptional(EnvDB, DefaultDB, envValues, *envPath)
	uplayCatalogPath, _ := envflag.ResolveOptional(EnvUplayCatalog, DefaultUplayCatalog, envValues, *envPath)
	uplayContentPath, _ := envflag.ResolveOptional(EnvUplayContent, DefaultUplayContent, envValues, *envPath)
	uplayUpstream, _ := envflag.ResolveOptional(EnvUplayUpstream, uplay.DefaultUpstream, envValues, *envPath)
	uplayProbe, _ := envflag.ResolveOptional(EnvUplayProbe, DefaultUplayProbe, envValues, *envPath)
	uplayPatch, err := parseBoolEnv(EnvUplayPatchVars, envLookup(EnvUplayPatchVars), false)
	if err != nil {
		return err
	}
	uplayPage := envLookup(EnvUplayPage)
	uplayArt := envLookup(EnvUplayPageAssets)

	addr, err := envflag.ResolveAdvertise(*advertise, EnvAdvertise, envValues, *envPath, log)
	if err != nil {
		return err
	}

	// The game server's auth port. Only worth resolving from .env/environment
	// when it was not typed explicitly, same precedence as the advertise
	// address -- and worth logging only when it came from somewhere other than
	// the default, since the default is right for the common one-host setup.
	//
	// Deliberately not envflag.ResolvePort: this chain parses with 16-bit
	// bounds, so a value over 65535 is refused here at startup, while
	// ResolvePort (acbserver's ports) parses 32-bit and would accept it.
	// Kept as-is rather than silently changing which values are rejected.
	authPort := *gameAuthPort
	authPortSource := "-game-auth-port"
	if !envflag.FlagWasSet("game-auth-port") {
		if v, ok := os.LookupEnv(EnvGameAuthPort); ok {
			if parsed, err := strconv.ParseUint(v, 10, 16); err == nil {
				authPort, authPortSource = uint(parsed), "the environment"
			} else {
				return fmt.Errorf("%s: %q is not a port number", EnvGameAuthPort, v)
			}
		} else if v, ok := envValues[EnvGameAuthPort]; ok {
			if parsed, err := strconv.ParseUint(v, 10, 16); err == nil {
				authPort, authPortSource = uint(parsed), *envPath
			} else {
				return fmt.Errorf("%s: %q is not a port number", EnvGameAuthPort, v)
			}
		} else {
			authPortSource = "the built-in default"
		}
	}
	log.Info("game server auth port", "port", authPort, "from", authPortSource,
		"note", "must match acbserver's -auth-port, since the bootstrap reply hands this to the client")

	log.Info("starting", "advertise", addr, "http", httpAddrVal)

	// The player database. The game server (cmd/acbserver) opens the same
	// file independently -- WAL mode (internal/store) is what makes that safe.
	var db *playerstore.Store
	if dbPath != "" {
		if db, err = playerstore.Open(ctx, dbPath); err != nil {
			return err
		}
		defer db.Close()
		log.Info("player database open", "path", dbPath, "from", dbPathSource)
	} else {
		log.Warn("no player database; nobody's Uplay progress will survive a restart",
			"fix", fmt.Sprintf("set %s", EnvDB))
	}

	// The Uplay reward catalog. The browser overlay reads it over HTTP here;
	// the game reads the same file independently over RMC, in acbserver. It is
	// read-only after load, so no coordination is needed between the two
	// copies.
	//
	// A failure is fatal for the same reason a broken settings archive is: an
	// empty catalog is indistinguishable from a player who owns nothing, so the
	// mistake would only surface as an empty store nobody could explain.
	catalogPath := uplayCatalogPath
	if catalogPath != "" && !filepath.IsAbs(catalogPath) {
		catalogPath = filepath.Join(services.ResolveDir(filepath.Dir(catalogPath)), filepath.Base(catalogPath))
	}
	rewardCatalog := &uplay.Catalog{}
	if catalogPath != "" {
		loaded, err := uplay.LoadCatalog(catalogPath)
		if err != nil {
			return err
		}
		rewardCatalog = loaded
		log.Info("uplay catalog loaded",
			"path", catalogPath, "rewards", len(rewardCatalog.Rewards), "actions", len(rewardCatalog.Actions))
	}

	// One HTTP listener carries both the bootstrap and the Uplay REST surface:
	// the Uplay URLs we advertise carry no port of their own, so they have to
	// arrive on the same one.
	httpSrv := web.New(log)
	onlineconfig.New(onlineconfig.Config{
		Advertise: addr,
		AuthPort:  uint16(authPort),
		Probe:     uplayProbe,
	}, log).Mount(httpSrv.Mux())
	uplay.New(uplay.Config{
		Catalog: rewardCatalog,
		Store:   db,
		Probe:   uplayProbe,
	}, log).Mount(httpSrv.Mux())

	if uplayProbe != "" {
		log.Info("uplay web service probe armed",
			"marker", uplayProbe,
			"watch", "uplay web service base url reached us",
			"means", "a request carrying the marker proves the overlay read our config and built its URL from it")
	}

	// The overlay's own user interface. It is not on the disc -- only a
	// bootstrap shell is -- so it has to be served, and the paths below are the
	// ones the retail service handed out.
	contentDir := uplayContentPath
	if contentDir != "" && !filepath.IsAbs(contentDir) {
		contentDir = filepath.Join(services.ResolveDir(filepath.Dir(contentDir)), filepath.Base(contentDir))
	}
	content := uplay.NewContent(contentDir, uplayUpstream, log)
	if uplayPatch {
		probe := ""
		if uplayProbe != "" {
			probe = "/" + strings.Trim(uplayProbe, "/")
		}
		base := "http://" + addr
		content.Vars = &uplay.PatchVars{
			WebServiceBaseURL: base + probe + "/UplayServices/UplayFacade/ProfileServicesFacadeRESTXML.svc/REST/",
			DynContentBaseURL: base + uplay.ContentPrefix,
			Platform:          uplay.PlatformPS3,
			GameLanguage:      "en-US",
			// The content host files this title's artwork under ACB, which is
			// what the carousel's Games/{GAME}/ paths resolve against. It is
			// not the game code the RMC side uses.
			GameCode: "ACB",
			TitleID:  "UP0001-BLUS30537_00",
		}
		log.Info("uplay package will be patched as it is served",
			"webServiceBaseUrl", content.Vars.WebServiceBaseURL,
			"why", "the package asks the host for UPlayVar_* settings and the 2010 host has no such bridge",
			"disable", fmt.Sprintf("set %s=false", EnvUplayPatchVars))
	}
	if uplayPage != "" {
		page, err := uplay.LoadPage(uplayPage)
		if err != nil {
			return err
		}
		content.Page = page
		if assets, err := uplay.LoadPageAssets(uplayArt); err != nil {
			return err
		} else if len(assets) > 0 {
			content.PageAssets = assets
			log.Info("uplay page assets will be added", "dir", uplayArt, "files", len(assets))
		}
		log.Info("uplay start page will be substituted",
			"file", uplayPage, "bytes", len(page), "entry", uplay.MainPageEntry,
			"note", "the rest of the package is served as it came, so a failure now is the page's")
	}
	content.Mount(httpSrv.Mux())
	log.Info("uplay content", "mirror", contentDir, "upstream", uplayUpstream)

	if err := httpSrv.Serve(ctx, httpAddrVal); err != nil {
		return fmt.Errorf("http: %w", err)
	}
	log.Info("stopped cleanly")
	return nil
}

// parseBoolEnv parses raw as a bool, or returns def when raw is empty.
func parseBoolEnv(envName, raw string, def bool) (bool, error) {
	if raw == "" {
		return def, nil
	}
	v, err := strconv.ParseBool(raw)
	if err != nil {
		return false, fmt.Errorf("%s: %q is not true or false", envName, raw)
	}
	return v, nil
}
