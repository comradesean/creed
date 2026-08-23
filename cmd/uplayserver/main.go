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
	"net"
	"os"
	"os/signal"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"time"

	"github.com/comradesean/acb-server/internal/dotenv"
	"github.com/comradesean/acb-server/internal/obs"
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
// fresh per invocation. EnvUplayCatalog, EnvDB, EnvLogDir and EnvLogFormat are
// the same names and the same values cmd/acbserver uses for its own copies of
// these settings -- keep them in step, the way the two -uplay-catalog flags
// used to have to be kept in step by hand before both moved to ACB_UPLAY_CATALOG.
const (
	EnvUplayCatalog    = "ACB_UPLAY_CATALOG"
	EnvUplayContent    = "ACB_UPLAY_CONTENT"
	EnvUplayUpstream   = "ACB_UPLAY_UPSTREAM"
	EnvUplayProbe      = "ACB_UPLAY_PROBE"
	EnvUplayPatchVars  = "ACB_UPLAY_PATCH_VARS"
	EnvUplayPage       = "ACB_UPLAY_PAGE"
	EnvUplayPageAssets = "ACB_UPLAY_PAGE_ASSETS"
	EnvUplayGrant      = "ACB_UPLAY_GRANT"
	EnvUplayUnits      = "ACB_UPLAY_UNITS"
	EnvDB              = "ACB_DB"
	EnvLogDir          = "ACB_LOG_DIR"
	EnvLogFormat       = "ACB_LOG_FORMAT"
)

const (
	DefaultUplayCatalog = "runtime/assets/uplay/catalog.json"
	DefaultUplayContent = "runtime/assets/uplay/content"
	DefaultUplayProbe   = "uplay-probe"
	DefaultDB           = "runtime/data/acbserver.sqlite"
	DefaultLogDir       = "runtime/logs"
	DefaultLogFormat    = "text"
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

	// Settings come from .env, so this has to happen before anything reads
	// one -- including the logger below, since ACB_LOG_DIR and
	// ACB_LOG_FORMAT are two of the things it reads.
	envValues, envFound, err := dotenv.Load(*envPath)
	if err != nil {
		return fmt.Errorf("reading %s: %w", *envPath, err)
	}
	envLookup := dotenv.Lookup(envValues)

	// No command-line flag on either -- see the const block above EnvDB.
	// resolveOptional, not envLookup: an explicit empty ACB_LOG_DIR disables
	// file logging, which has to stay distinguishable from being unset.
	logDir, _ := resolveOptional(EnvLogDir, DefaultLogDir, envValues, *envPath)
	logFormat, _ := resolveOptional(EnvLogFormat, DefaultLogFormat, envValues, *envPath)

	logger, err := obs.SetupFromFlags(logDir, logFormat, *logSource, *verbose, *trace, "uplayserver")
	if err != nil {
		return err
	}
	defer logger.Close()

	log := logger.Logger

	if envFound {
		log.Info("settings file read", "path", *envPath, "settings", len(envValues),
			"note", "a real environment variable of the same name overrides the file")
	}

	// -http still exists and still wins when given; ACB_HTTP is for the
	// docker-compose case, the same reasoning -advertise/ACB_ADVERTISE
	// already follows.
	httpAddrVal, httpAddrSource, err := resolveString("http", *httpAddr, EnvHTTP, envValues, *envPath)
	if err != nil {
		return err
	}
	log.Info("http listen address resolved", "addr", httpAddrVal, "from", httpAddrSource)

	// No command-line flag on the settings below -- each names a path or a
	// long-lived policy value; see the const block above EnvDB. These five use
	// resolveOptional rather than envLookup because an explicit empty value is
	// meaningful for each -- no persistence, no catalog, no local mirror, no
	// upstream fetch, no probe marker -- and has to stay distinguishable from
	// being unset.
	dbPath, dbPathSource := resolveOptional(EnvDB, DefaultDB, envValues, *envPath)
	uplayCatalogPath, _ := resolveOptional(EnvUplayCatalog, DefaultUplayCatalog, envValues, *envPath)
	uplayContentPath, _ := resolveOptional(EnvUplayContent, DefaultUplayContent, envValues, *envPath)
	uplayUpstream, _ := resolveOptional(EnvUplayUpstream, uplay.DefaultUpstream, envValues, *envPath)
	uplayProbe, _ := resolveOptional(EnvUplayProbe, DefaultUplayProbe, envValues, *envPath)
	uplayPatch, err := parseBoolEnv(EnvUplayPatchVars, envLookup(EnvUplayPatchVars), false)
	if err != nil {
		return err
	}
	uplayPage := envLookup(EnvUplayPage)
	uplayArt := envLookup(EnvUplayPageAssets)
	uplayGrant := envLookup(EnvUplayGrant)
	uplayUnits := -1
	if v := envLookup(EnvUplayUnits); v != "" {
		if uplayUnits, err = strconv.Atoi(v); err != nil {
			return fmt.Errorf("%s: %q is not a number", EnvUplayUnits, v)
		}
	}

	addr := *advertise
	addrSource := "-advertise"
	if addr == "" {
		if v, ok := os.LookupEnv(EnvAdvertise); ok {
			addr, addrSource = v, "the environment"
		} else if v, ok := envValues[EnvAdvertise]; ok {
			addr, addrSource = v, *envPath
		}
	}
	if addr == "" {
		if addr, err = primaryIP(); err != nil {
			return fmt.Errorf("determining advertise address: %w (pass -advertise, or set %s)", err, EnvAdvertise)
		}
		log.Info("auto-detected advertise address", "addr", addr)
	} else {
		log.Info("advertise address set", "addr", addr, "from", addrSource)
	}

	// The game server's auth port. Only worth resolving from .env/environment
	// when it was not typed explicitly, same precedence as the advertise
	// address -- and worth logging only when it came from somewhere other than
	// the default, since the default is right for the common one-host setup.
	authPort := *gameAuthPort
	authPortSource := "-game-auth-port"
	if !flagWasSet("game-auth-port") {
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

	// Granting is how the game gets asked what it does with a reward it owns.
	// The overlay's store is the intended way to acquire one and does not
	// currently work, so without this there is no way to exercise the half of
	// the feature that runs inside the game.
	if db != nil && (uplayGrant != "" || uplayUnits >= 0) {
		principals, err := db.Principals(ctx)
		if err != nil {
			return err
		}
		if len(principals) == 0 {
			log.Warn("nothing to grant to: no player has logged in yet",
				"fix", fmt.Sprintf("start the game once so an account exists, then restart with %s set", EnvUplayGrant))
		}

		codes := strings.Split(uplayGrant, ",")
		if uplayGrant == "all" {
			codes = nil
			for _, r := range rewardCatalog.Rewards {
				codes = append(codes, r.Code)
			}
		}

		now := time.Now().Unix()
		for _, p := range principals {
			if uplayUnits >= 0 {
				account, found, err := db.AccountOf(ctx, p)
				if err != nil {
					return err
				}
				if !found {
					log.Warn("no Uplay account to set units on",
						"principal", p, "fix", "register on the console first; units belong to the account, not the machine")
					continue
				}
				if err := db.UbiSetBalance(ctx, account, uint32(uplayUnits), now); err != nil {
					return err
				}
			}
			for _, code := range codes {
				if code = strings.TrimSpace(code); code == "" {
					continue
				}
				if _, known := rewardCatalog.Reward(code); !known {
					log.Warn("granting a reward the catalog does not describe",
						"code", code, "note", "the game matches on the code alone, so this may still work")
				}
				account, found, err := db.AccountOf(ctx, p)
				if err != nil {
					return err
				}
				if !found {
					log.Warn("no Uplay account to grant a reward to",
						"principal", p, "code", code, "fix", "register on the console first")
					continue
				}
				if err := db.UbiGrantReward(ctx, account, code, uplay.PlatformPS3, now); err != nil {
					return err
				}
			}
			log.Info("uplay rewards granted", "principal", p, "codes", codes, "units", uplayUnits,
				"note", "the game re-reads ownership over UplayWin.GetRewards at every boot")
		}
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

// primaryIP reports the local address that would be used to reach the outside
// world. No traffic is sent; connecting a UDP socket only selects a route.
func primaryIP() (string, error) {
	conn, err := net.Dial("udp", "192.0.2.1:9")
	if err != nil {
		return "", err
	}
	defer conn.Close()

	host, _, err := net.SplitHostPort(conn.LocalAddr().String())
	if err != nil {
		return "", err
	}
	return host, nil
}

// resolveString applies the precedence every dual flag+env setting in this
// binary follows: the flag wins if given explicitly, then a real environment
// variable, then the .env file, then the flag's own default (flagDefault, its
// value when not explicitly set).
// resolveOptional is for a setting whose empty value means something specific
// -- "disabled", "none of it" -- distinct from being unset. dotenv.Lookup
// (envLookup elsewhere in this file) cannot make that distinction: a real
// environment variable explicitly set to "" and one that was never set both
// read back as "", so a deliberate opt-out would be indistinguishable from
// never having been configured and would silently fall through to the
// default instead. os.LookupEnv's second return value is what tells the two
// apart.
func resolveOptional(envName, def string, envValues map[string]string, envPath string) (string, string) {
	if v, ok := os.LookupEnv(envName); ok {
		return v, "the environment"
	}
	if v, ok := envValues[envName]; ok {
		return v, envPath
	}
	return def, "the built-in default"
}

func resolveString(flagName, flagDefault, envName string, envValues map[string]string, envPath string) (string, string, error) {
	if flagWasSet(flagName) {
		return flagDefault, "-" + flagName, nil
	}
	if v, ok := os.LookupEnv(envName); ok {
		return v, "the environment", nil
	}
	if v, ok := envValues[envName]; ok {
		return v, envPath, nil
	}
	return flagDefault, "the built-in default", nil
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

// flagWasSet reports whether a flag was given on the command line, as opposed
// to sitting at its default. It is what lets a setting file supply a value
// without overriding one typed explicitly.
func flagWasSet(name string) bool {
	var set bool
	flag.Visit(func(f *flag.Flag) {
		if f.Name == name {
			set = true
		}
	})
	return set
}
