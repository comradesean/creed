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
		httpAddr     = flag.String("http", ":80", "listen address for the online config service and the Uplay web service")
		uplayFile    = flag.String("uplay-catalog", "assets/uplay/catalog.json", "Uplay reward catalog served to the browser overlay; keep this in step with acbserver's -uplay-catalog, since it is the same file")
		uplayCDN     = flag.String("uplay-content", "assets/uplay/content", "local mirror of the Uplay browser's packages and artwork")
		uplayUp      = flag.String("uplay-upstream", uplay.DefaultUpstream, "where to fetch unmirrored Uplay content from; empty serves only what is mirrored")
		uplayProbe   = flag.String("uplay-probe", "uplay-probe", "marker segment in the advertised Uplay web service URL, to tell whether the overlay ever uses it; empty disables")
		uplayPatch   = flag.Bool("uplay-patch-vars", false, "write the overlay's settings into the package's config.xml as it is served, bypassing the host's variable bridge")
		uplayPage    = flag.String("uplay-page", "", "a .feu served in place of the overlay's start page; the disc's own pages are the candidates")
		uplayArt     = flag.String("uplay-page-assets", "", "directory of files added to the package under Main/, so a substituted page finds the art it refers to")
		uplayGrant   = flag.String("uplay-grant", "", "reward codes to grant every known player at startup, comma separated, or \"all\" for the whole catalog")
		uplayUnits   = flag.Int("uplay-units", -1, "Uplay unit balance to set for every known player at startup; negative leaves it alone")
		dbPath       = flag.String("db", "acbserver.sqlite", "player database; empty keeps everything in memory and nothing survives a restart. Shared with acbserver -- point both at the same file")
		envPath      = flag.String("env", ".env", "settings file; missing is fine, and a real environment variable of the same name overrides it. See .env.example")
		logDir       = flag.String("log-dir", "logs", "directory for per-run log files; empty disables writing one")
		logFormat    = flag.String("log-format", "text", "log format: text or json")
		logSource    = flag.Bool("log-source", false, "record the file and line that emitted each log record")
		verbose      = flag.Bool("v", false, "debug logging: the server's decisions in detail")
		trace        = flag.Bool("trace", false, "trace logging: every request (implies -v)")
	)
	flag.Parse()

	format, err := obs.ParseFormat(*logFormat)
	if err != nil {
		return err
	}

	level := slog.LevelInfo
	switch {
	case *trace:
		level = obs.LevelTrace
	case *verbose:
		level = slog.LevelDebug
	}

	stamp := obs.NewStamp()

	logger, err := obs.Setup(obs.Options{
		Level:     level,
		Format:    format,
		Dir:       *logDir,
		Stamp:     stamp,
		AddSource: *logSource,
	})
	if err != nil {
		return err
	}
	defer logger.Close()

	log := logger.Logger
	if logger.Path != "" {
		// Not "level": slog writes the record's own level under that key, and a
		// second one collides with it -- silently in text, and as a duplicate
		// key in JSON, where a parser keeps whichever it saw last.
		log.Info("writing a copy of this log", "file", logger.Path, "format", format, "minLevel", level)
	}

	// Settings come from .env, so this has to happen before anything reads one.
	// Precedence is command line, then a real environment variable, then the
	// file, then the built-in default: the narrowest scope wins.
	envValues, envFound, err := dotenv.Load(*envPath)
	if err != nil {
		return fmt.Errorf("reading %s: %w", *envPath, err)
	}
	if envFound {
		log.Info("settings file read", "path", *envPath, "settings", len(envValues),
			"note", "a real environment variable of the same name overrides the file")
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

	log.Info("starting", "advertise", addr, "http", *httpAddr)

	// The player database. The game server (cmd/acbserver) opens the same
	// file independently -- WAL mode (internal/store) is what makes that safe.
	var db *playerstore.Store
	if *dbPath != "" {
		if db, err = playerstore.Open(ctx, *dbPath); err != nil {
			return err
		}
		defer db.Close()
		log.Info("player database open", "path", *dbPath)
	} else {
		log.Warn("no player database; nobody's Uplay progress will survive a restart",
			"fix", "pass -db")
	}

	// The Uplay reward catalog. The browser overlay reads it over HTTP here;
	// the game reads the same file independently over RMC, in acbserver. It is
	// read-only after load, so no coordination is needed between the two
	// copies.
	//
	// A failure is fatal for the same reason a broken settings archive is: an
	// empty catalog is indistinguishable from a player who owns nothing, so the
	// mistake would only surface as an empty store nobody could explain.
	catalogPath := *uplayFile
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
	if db != nil && (*uplayGrant != "" || *uplayUnits >= 0) {
		principals, err := db.Principals(ctx)
		if err != nil {
			return err
		}
		if len(principals) == 0 {
			log.Warn("nothing to grant to: no player has logged in yet",
				"fix", "start the game once so an account exists, then restart with -uplay-grant")
		}

		codes := strings.Split(*uplayGrant, ",")
		if *uplayGrant == "all" {
			codes = nil
			for _, r := range rewardCatalog.Rewards {
				codes = append(codes, r.Code)
			}
		}

		now := time.Now().Unix()
		for _, p := range principals {
			if *uplayUnits >= 0 {
				account, found, err := db.AccountOf(ctx, p)
				if err != nil {
					return err
				}
				if !found {
					log.Warn("no Uplay account to set units on",
						"principal", p, "fix", "register on the console first; units belong to the account, not the machine")
					continue
				}
				if err := db.UbiSetBalance(ctx, account, uint32(*uplayUnits), now); err != nil {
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
			log.Info("uplay rewards granted", "principal", p, "codes", codes, "units", *uplayUnits,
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
		Probe:     *uplayProbe,
	}, log).Mount(httpSrv.Mux())
	uplay.New(uplay.Config{
		Catalog: rewardCatalog,
		Store:   db,
		Probe:   *uplayProbe,
	}, log).Mount(httpSrv.Mux())

	if *uplayProbe != "" {
		log.Info("uplay web service probe armed",
			"marker", *uplayProbe,
			"watch", "uplay web service base url reached us",
			"means", "a request carrying the marker proves the overlay read our config and built its URL from it")
	}

	// The overlay's own user interface. It is not on the disc -- only a
	// bootstrap shell is -- so it has to be served, and the paths below are the
	// ones the retail service handed out.
	contentDir := *uplayCDN
	if contentDir != "" && !filepath.IsAbs(contentDir) {
		contentDir = filepath.Join(services.ResolveDir(filepath.Dir(contentDir)), filepath.Base(contentDir))
	}
	content := uplay.NewContent(contentDir, *uplayUp, log)
	if *uplayPatch {
		probe := ""
		if *uplayProbe != "" {
			probe = "/" + strings.Trim(*uplayProbe, "/")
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
			"disable", "-uplay-patch-vars=false")
	}
	if *uplayPage != "" {
		page, err := uplay.LoadPage(*uplayPage)
		if err != nil {
			return err
		}
		content.Page = page
		if assets, err := uplay.LoadPageAssets(*uplayArt); err != nil {
			return err
		} else if len(assets) > 0 {
			content.PageAssets = assets
			log.Info("uplay page assets will be added", "dir", *uplayArt, "files", len(assets))
		}
		log.Info("uplay start page will be substituted",
			"file", *uplayPage, "bytes", len(page), "entry", uplay.MainPageEntry,
			"note", "the rest of the package is served as it came, so a failure now is the page's")
	}
	content.Mount(httpSrv.Mux())
	log.Info("uplay content", "mirror", contentDir, "upstream", *uplayUp)

	if err := httpSrv.Serve(ctx, *httpAddr); err != nil {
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
