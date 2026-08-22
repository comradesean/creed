// Command acbserver runs the Assassin's Creed Brotherhood backend.
package main

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"io/fs"
	"log/slog"
	"net"
	"os"
	"os/signal"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"

	"github.com/comradesean/acb-server/internal/auth"
	"github.com/comradesean/acb-server/internal/dotenv"
	"github.com/comradesean/acb-server/internal/gateway"
	"github.com/comradesean/acb-server/internal/obs"
	"github.com/comradesean/acb-server/internal/onlineconfig"
	"github.com/comradesean/acb-server/internal/prudp"
	"github.com/comradesean/acb-server/internal/rmc"
	"github.com/comradesean/acb-server/internal/schema"
	"github.com/comradesean/acb-server/internal/services"
	settingsbuild "github.com/comradesean/acb-server/internal/settings"
	playerstore "github.com/comradesean/acb-server/internal/store"
	"github.com/comradesean/acb-server/internal/uplay"
	"github.com/comradesean/acb-server/internal/web"
)

// accessKey is the Quazal access key for this title, recovered from the game
// binaries as the -rvkey argument. It seeds the packet checksum.
const accessKey = "HgBfd54p"

// serverPID is the principal ID representing the secure server. Clients quote
// it when asking for a ticket to reach us.
const serverPID = 0x1000

// EnvAdvertise names the setting that carries the advertise address, in .env
// or the environment. A command line -advertise still beats both. This is
// what lets a container pass its host's LAN IP in without editing a compose
// command line.
const EnvAdvertise = "ACB_ADVERTISE"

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
		advertise       = flag.String("advertise", "", "address to advertise to clients (defaults to the primary local IP)")
		httpAddr        = flag.String("http", ":80", "listen address for the online config service")
		authPort        = flag.Uint("auth-port", 21030, "UDP port for the authentication server")
		rdvPort         = flag.Uint("rdv-port", 21031, "UDP port for the secure Rendez-Vous server")
		captureTo       = flag.String("capture", "", "directory to record raw datagrams into")
		storeDir        = flag.String("store", "store", "directory holding persistent store items such as the settings archive")
		settings        = flag.String("settings", "assets/gamesettings", "directory of settings block documents to build the archive from; empty serves the store directory instead")
		uplayFile       = flag.String("uplay-catalog", "assets/uplay/catalog.json", "Uplay reward catalog served to the browser overlay")
		uplayM11        = flag.String("uplay-method11", "", "the string UplayWin method 11 answers with; the overlay keeps it, but what it means there is not established")
		newsText        = flag.String("news", services.DefaultNewsText, "the item published to the news channel, shown on the game's title menu; empty publishes none. Usually set as "+services.EnvNewsText+" in .env instead")
		privacyPath     = flag.String("privacy", "privacy.txt", "the document the registration screen shows under \"Ubisoft Online Privacy Statement\"; missing or blank falls back to one line saying this server publishes none")
		uplayCDN        = flag.String("uplay-content", "assets/uplay/content", "local mirror of the Uplay browser's packages and artwork")
		uplayUp         = flag.String("uplay-upstream", uplay.DefaultUpstream, "where to fetch unmirrored Uplay content from; empty serves only what is mirrored")
		uplayProbe      = flag.String("uplay-probe", "uplay-probe", "marker segment in the advertised Uplay web service URL, to tell whether the overlay ever uses it; empty disables")
		uplayPatch      = flag.Bool("uplay-patch-vars", false, "write the overlay's settings into the package's config.xml as it is served, bypassing the host's variable bridge")
		uplayPage       = flag.String("uplay-page", "", "a .feu served in place of the overlay's start page; the disc's own pages are the candidates")
		uplayGrant      = flag.String("uplay-grant", "", "reward codes to grant every known player at startup, comma separated, or \"all\" for the whole catalog")
		signupBonus     = flag.Int("ubi-signup-bonus", 10, "Uplay units credited to a newly registered account")
		signinReject    = flag.Bool("ubi-signin-reject", true, "refuse a wrong password with an RMC error the client does not tolerate, so the sign-in screen shows the failure and stays put; off answers success instead, which makes the console congratulate the player on an account they did not sign in to")
		accountLinked   = flag.String("ubi-account-linked", "auto", "whether to report a Ubisoft account as linked: auto follows whether the player has registered, yes claims one either way, no forces the sign-in overlay")
		grantPrivileges = flag.String("grant-privileges", "", "privilege identifiers to grant every known player at startup, comma separated, or \"all\" for the whole catalogue; these are the multiplayer counterpart of -uplay-grant")
		uplayUnits      = flag.Int("uplay-units", -1, "Uplay unit balance to set for every known player at startup; negative leaves it alone")
		uplayArt        = flag.String("uplay-page-assets", "", "directory of files added to the package under Main/, so a substituted page finds the art it refers to")
		dbPath          = flag.String("db", "acbserver.sqlite", "player database; empty keeps everything in memory and nothing survives a restart")
		envPath         = flag.String("env", ".env", "settings file; missing is fine, and a real environment variable of the same name overrides it. See .env.example")
		rc4Key          = flag.String("rc4-key", "CD&ML", "RC4 key for secure-stream payloads")
		logDir          = flag.String("log-dir", "logs", "directory for per-run log files; empty disables writing one")
		logFormat       = flag.String("log-format", "text", "log format: text or json")
		logSource       = flag.Bool("log-source", false, "record the file and line that emitted each log record")
		fragDelay       = flag.Duration("fragment-delay", 0, "pacing between fragments of a large response; zero uses the default")
		verbose         = flag.Bool("v", false, "debug logging: the server's decisions in detail")
		probeStats      = flag.Bool("probe-stats", false, "report each statistic part as its own identifier, to find out which figure on screen is which part")
		trace           = flag.Bool("trace", false, "trace logging: every packet, including keepalives (implies -v)")
	)
	flag.Parse()

	format, err := obs.ParseFormat(*logFormat)
	if err != nil {
		return err
	}

	// Three tiers, because they answer different questions. Info is what the
	// server decided. Debug is why. Trace is the traffic itself, which is
	// continuous on a live connection and would bury the other two.
	level := slog.LevelInfo
	switch {
	case *trace:
		level = obs.LevelTrace
	case *verbose:
		level = slog.LevelDebug
	}

	// One stamp for the whole run, shared with the captures below. A log and a
	// capture that carry the same stamp are known to be two halves of the same
	// session, which is the thing that makes them worth reading together.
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
	envLookup := dotenv.Lookup(envValues)

	// The news item is a setting rather than a flag now, but -news still wins
	// when it is given. Presence is what is tested rather than emptiness,
	// because an empty news item means "publish none" and is a choice.
	newsSource := "the built-in default"
	switch {
	case flagWasSet("news"):
		newsSource = "-news"
	default:
		if v, ok := os.LookupEnv(services.EnvNewsText); ok {
			*newsText, newsSource = v, "the environment"
		} else if v, ok := envValues[services.EnvNewsText]; ok {
			*newsText, newsSource = v, *envPath
		}
	}

	// The privacy statement the registration screen shows. A missing file is the
	// ordinary case and is silent; one that exists and cannot be read is not,
	// because it was put there to be shown.
	privacyText, err := readPrivacy(*privacyPath)
	if err != nil {
		return err
	}
	if privacyText != "" {
		log.Info("privacy statement loaded", "path", *privacyPath, "chars", len(privacyText))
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

	log.Info("starting",
		"advertise", addr,
		"accessKey", accessKey,
		"checksumBase", fmt.Sprintf("%#02x", prudp.ChecksumBase(accessKey)),
	)
	log.Info("point onlineconfigservice.ubi.com at this address",
		"rpcs3", "Settings > Network > IP swap list: onlineconfigservice.ubi.com="+addr,
		"note", "Internet enabled must be set to Connected")

	// Capturing is cheap and every session is a regression corpus for the
	// protocol work, so it stays available even though the wire format is now
	// settled.
	var capAuth, capRDV *gateway.Capture
	if *captureTo != "" {
		if err := os.MkdirAll(*captureTo, 0o755); err != nil {
			return fmt.Errorf("creating capture directory: %w", err)
		}

		if capAuth, err = gateway.NewCapture(filepath.Join(*captureTo, stamp+"-auth.acbcap")); err != nil {
			return err
		}
		defer capAuth.Close()

		if capRDV, err = gateway.NewCapture(filepath.Join(*captureTo, stamp+"-rdv.acbcap")); err != nil {
			return err
		}
		defer capRDV.Close()

		log.Info("recording datagrams", "dir", *captureTo, "stamp", stamp)
	}

	newCodec := func() *prudp.Codec {
		c := prudp.NewCodec(accessKey, []byte(*rc4Key))
		return c
	}

	// Both endpoints serve the same protocols. The client is handed from one to
	// the other during login, but which services it calls is up to it.
	accounts := services.NewAccounts()

	// The player database. Everything a player accumulates lives here; the
	// settings archive holds the rules and never anybody's progress.
	var db *playerstore.Store
	if *dbPath != "" {
		if db, err = playerstore.Open(ctx, *dbPath); err != nil {
			return err
		}
		defer db.Close()
		log.Info("player database open", "path", *dbPath)
	} else {
		log.Warn("no player database; identities and statistics will not survive a restart",
			"fix", "pass -db")
	}

	// The ticket body carries the session key from the authentication port to
	// the secure port, which have no shared state, so both must use the same
	// sealer.
	//
	// The key is persisted when there is somewhere to persist it. Regenerating
	// it per process invalidates every ticket already in a client's hands, so a
	// restart mid-handover strands whoever was holding one.
	var sealer *auth.Sealer
	if db != nil {
		secret, err := db.ServerKey(ctx, playerstore.KeyTicketSealer, 32, auth.NewSecret)
		if err != nil {
			return err
		}
		if sealer, err = auth.NewSealerWithSecret(secret); err != nil {
			return fmt.Errorf("creating the ticket sealer: %w", err)
		}
		log.Info("ticket sealer key loaded", "source", "database")
	} else {
		if sealer, err = auth.NewSealer(); err != nil {
			return fmt.Errorf("creating the ticket sealer: %w", err)
		}
		log.Warn("ticket sealer key is per-process; a restart invalidates outstanding tickets")
	}

	// Principals come from the database when there is one, so a player keeps
	// one identity and two names that hash alike stay two players.
	if db != nil {
		accounts.Allocate = func(ctx context.Context, onlineID string) (uint32, error) {
			a, err := db.AccountFor(ctx, onlineID, time.Now().Unix())
			if err != nil {
				return 0, err
			}
			return a.Principal, nil
		}
	}

	// The Uplay reward catalog. Both the browser overlay and the game read
	// from it, so it is loaded once here rather than by each. Resolve it the
	// same way the settings directory is, so running the server from elsewhere
	// still finds the assets shipped beside the binary.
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

	// Progress used to hang off the console, because before accounts existed
	// there was nothing else to hang it on. Anyone who has since signed in gets
	// it carried across, once: registering should not cost a player the units
	// they already had. The old rows are left where they are as the evidence
	// that this was needed.
	if db != nil {
		principals, err := db.Principals(ctx)
		if err != nil {
			return err
		}
		now := time.Now().Unix()
		for _, p := range principals {
			account, found, err := db.AccountOf(ctx, p)
			if err != nil {
				return err
			}
			if !found {
				continue
			}
			moved, err := db.MigrateProgressToAccount(ctx, p, account, now)
			if err != nil {
				return err
			}
			if moved > 0 {
				log.Info("carried a console's Uplay progress over to its account",
					"principal", p, "account", account, "rows", moved,
					"note", "units and rewards belong to the account now, not the machine")
			}
		}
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

	// Privileges are granted exactly as rewards are, because they are the same
	// thing carried on a different call. Without this a player holds none, and
	// the game is told they own no downloadable content -- including the online
	// pass, which is what permits multiplayer at all.
	if db != nil && *grantPrivileges != "" {
		principals, err := db.Principals(ctx)
		if err != nil {
			return err
		}
		if len(principals) == 0 {
			log.Warn("nothing to grant to: no player has logged in yet",
				"fix", "start the game once so an account exists, then restart with -grant-privileges")
		}

		var ids []uint32
		if *grantPrivileges == "all" {
			for _, priv := range services.KnownPrivileges {
				ids = append(ids, priv.ID)
			}
		} else {
			for _, field := range strings.Split(*grantPrivileges, ",") {
				field = strings.TrimSpace(field)
				if field == "" {
					continue
				}
				id, err := strconv.ParseUint(field, 10, 32)
				if err != nil {
					return fmt.Errorf("-grant-privileges: %q is not a privilege identifier", field)
				}
				ids = append(ids, uint32(id))
			}
		}

		now := time.Now().Unix()
		for _, p := range principals {
			for _, id := range ids {
				if err := db.GrantPrivilege(ctx, p, id, now); err != nil {
					return err
				}
			}
			log.Info("privileges granted", "principal", p, "ids", ids,
				"note", "the game re-reads these over Privileges.GetPrivileges at every boot")
		}
	}

	stations := services.NewStations()

	router := rmc.NewRouter()
	router.Register(services.NewAuthentication(accounts, sealer).Service())
	router.Register(services.NewSecure(stations).Service())
	store := services.NewPersistentStore(*storeDir)
	router.Register(store.Service())
	router.Register(services.NewGameInfo(store.SizeOf).Service())

	// The lobby cluster. Each is small, and answering them is what lets the
	// multiplayer menu come up.
	// Shared by the two services that between them answer "did this console just
	// register": UbiAccountManagement records it, UplayWin method 7 is asked.
	registrations := &services.NewRegistrations{}

	ubiAccounts := &services.UbiAccountManagement{Privacy: privacyText, Registrations: registrations}
	switch strings.ToLower(*accountLinked) {
	case "auto", "":
		ubiAccounts.AccountLinked = services.LinkedAuto
	case "yes", "true":
		ubiAccounts.AccountLinked = services.LinkedAlways
	case "no", "false":
		ubiAccounts.AccountLinked = services.LinkedNever
	default:
		return fmt.Errorf("-ubi-account-linked: %q is not auto, yes or no", *accountLinked)
	}
	ubiAccounts.RejectBadPassword = *signinReject
	if db != nil {
		ubiAccounts.Registered = func(ctx context.Context, principal uint32) (*services.RegisteredAccount, error) {
			a, found, err := db.UbiAccountForPrincipal(ctx, principal)
			if err != nil || !found {
				return nil, err
			}
			return &services.RegisteredAccount{
				Username: a.Username, Email: a.Email, Status: a.Status,
				DateOfBirth: a.DateOfBirth, CountryCode: a.CountryCode, Language: a.Language,
				OptIn: a.OptIn, ThirdPartyOptIn: a.ThirdPartyOptIn,
			}, nil
		}
		ubiAccounts.NameTaken = db.UbiNamesTaken
		ubiAccounts.Signin = func(ctx context.Context, principal uint32, login, password string) (services.SigninResult, error) {
			acct, found, err := db.UbiAccountByLogin(ctx, login)
			if err != nil {
				return services.SigninFailed, err
			}
			if !found {
				return services.SigninUnknownUser, nil
			}
			ok, err := auth.VerifyPassword(acct.Password, password)
			if err != nil {
				// A record this build cannot read is our problem, not the
				// player's, and it must not read as a wrong password.
				return services.SigninFailed, err
			}
			if !ok {
				return services.SigninBadPassword, nil
			}
			return services.SigninOK, db.LinkUbiAccount(ctx, principal, acct.ID, time.Now().Unix())
		}
		ubiAccounts.Register = func(ctx context.Context, principal uint32, a services.RegisteredAccount, password string) ([]services.UbiAccountProblem, error) {
			hash, err := auth.HashPassword(password)
			if err != nil {
				return nil, err
			}
			created, err := db.CreateUbiAccount(ctx, playerstore.UbiAccount{
				Username: a.Username, Email: a.Email, Password: hash, Status: a.Status,
				DateOfBirth: a.DateOfBirth, CountryCode: a.CountryCode, Language: a.Language,
				OptIn: a.OptIn, ThirdPartyOptIn: a.ThirdPartyOptIn,
			}, time.Now().Unix())
			switch {
			case errors.Is(err, playerstore.ErrUbiUsernameTaken):
				return []services.UbiAccountProblem{services.ProblemUsernameNotAvailable}, nil
			case errors.Is(err, playerstore.ErrUbiEmailTaken):
				return []services.UbiAccountProblem{services.ProblemEmailNotAvailable}, nil
			case err != nil:
				return nil, err
			}
			// Registering signs this console in: the client asks GetAccount
			// again immediately afterwards, and answering "still no account"
			// there is what it reports as a failed initialisation.
			now := time.Now().Unix()
			if err := db.LinkUbiAccount(ctx, principal, created.ID, now); err != nil {
				return nil, err
			}
			// A new account starts with something to spend. Otherwise the store
			// is a list of things the player cannot buy until they complete an
			// action, and there is nothing yet that completes one.
			if *signupBonus > 0 {
				if err := db.UbiCredit(ctx, created.ID, int32(*signupBonus), "registration bonus", now); err != nil {
					return nil, err
				}
				log.Info("credited a registration bonus",
					"account", created.ID, "username", a.Username, "units", *signupBonus)
			}
			return nil, nil
		}
	}
	router.Register(ubiAccounts.Service())
	router.Register((&services.Localization{}).Service())
	privileges := services.NewPrivileges()
	if db != nil {
		privileges.Lookup = db.Privileges
	}
	router.Register(privileges.Service())
	news := services.NewNews()
	news.Text = *newsText
	if len(news.Text) > services.MaxNewsText {
		return fmt.Errorf("the news text is %d bytes and the limit is %d, so that the reply fits one packet",
			len(news.Text), services.MaxNewsText)
	}
	if news.Text == "" {
		log.Info("no news is published, because the text is empty",
			"note", "an empty item is not the same as no item: a zero-length string is what crashed the console on 0x1D")
	} else {
		log.Info("news item published", "text", news.Text, "from", newsSource,
			"note", "shown on the game's title menu")
	}
	router.Register(news.Service())
	router.Register((&services.Messaging{}).Service())
	router.Register((&services.Friends{}).Service())
	// The reward list the game reads at boot comes from the same tables the
	// Uplay browser writes to over HTTP. Without a database it stays empty,
	// which is what a player who has bought nothing would see anyway.
	uplayWin := services.NewUplayWin()
	uplayWin.Registrations = registrations
	uplayWin.Unknown11Value = *uplayM11
	// The action list is the catalog itself, so it can be answered without a
	// database; only who has completed what needs one.
	uplayWin.Actions = uplayActions(rewardCatalog, nil)
	if db != nil {
		// The game asks by principal and knows nothing about Ubisoft accounts,
		// so its reads are resolved through whichever account this console has
		// signed in to. One that has not signed in owns nothing.
		uplayWin.ActionLookup = func(ctx context.Context, principal uint32) ([]services.UplayAction, error) {
			account, found, err := db.AccountOf(ctx, principal)
			if err != nil || !found {
				return uplayActions(rewardCatalog, nil), err
			}
			done, err := db.UbiDoneActions(ctx, account)
			if err != nil {
				return nil, err
			}
			completed := make(map[string]bool, len(done))
			for _, code := range done {
				completed[code] = true
			}
			return uplayActions(rewardCatalog, completed), nil
		}
		uplayWin.Lookup = func(ctx context.Context, principal uint32) ([]services.UplayReward, error) {
			account, found, err := db.AccountOf(ctx, principal)
			if err != nil || !found {
				return nil, err
			}
			owned, err := db.UbiOwnedRewards(ctx, account)
			if err != nil {
				return nil, err
			}
			out := make([]services.UplayReward, 0, len(owned))
			for _, row := range owned {
				entry, found := rewardCatalog.Reward(row.Code)
				if !found {
					// The catalog was edited after the purchase. The code is
					// what the game matches on, so ownership still stands; only
					// the description is lost.
					entry.Code = row.Code
				}
				out = append(out, services.UplayReward{
					Code:           entry.Code,
					Name:           entry.Name,
					Description:    entry.Description,
					Value:          entry.TokenCost,
					RewardTypeName: entry.RewardTypeName,
					GameCode:       entry.GameCode,
					Platforms: []services.UplayRewardPlatform{
						{PlatformCode: row.PlatformCode, Purchased: true},
					},
				})
			}
			return out, nil
		}
	}
	router.Register(uplayWin.Service())
	router.Register((&services.UbiNews{}).Service())
	router.Register((&services.TrackingExt{}).Service())

	// The Project Legacy link. Reachable only from "Sync to AC: Project Legacy"
	// on the Animus Facebook page, which title update 01.01 is what makes
	// appear -- on 01.00 the menu entry is gated off and none of this is ever
	// called, so registering it costs a stock console nothing.
	facebook, err := services.FacebookProfileFromEnv(envLookup)
	if err != nil {
		return fmt.Errorf("project legacy profile: %w", err)
	}
	log.Info("project legacy link ready",
		"sgid", facebook.SGID, "cash", facebook.Cash,
		"collections", facebook.Collections,
		"landmarks", fmt.Sprintf("%#08x", facebook.Landmarks),
		"contracts", fmt.Sprintf("%#08x", facebook.Contracts),
		"assassins", len(facebook.Assassins),
		"note", "every value is a lifetime total; the game pays only the increase over its own save")
	if facebook.Collections > 0 {
		log.Warn("project legacy will grant the Venetian and Medici capes",
			"why", services.EnvFacebookCollections+" is non-zero",
			"note", "the grant is one-shot per save and cannot be undone from this server")
	}
	router.Register((&services.ACBProxyGameProfile{Profile: facebook}).Service())
	stats := &services.HermesPlayerStats{Principals: accounts.PrincipalFor, Probe: *probeStats}
	if *probeStats {
		log.Warn("probing statistics: every part reports its own identifier instead of its value",
			"read", "a figure showing N on screen is part N; statistic 1's parts show 1000+N",
			"note", "do not leave this on, and expect the client to submit these values back as its own totals")
	}
	if db != nil {
		stats.Stats = db.Stats
		stats.Record = func(ctx context.Context, principal uint32, recorded []services.RecordedStat) error {
			// The client sends absolute lifetime totals rather than the match's
			// deltas -- it seeds its own block from the reply we gave it and
			// folds the match into that. So these replace what we hold, and
			// RecordStats replaces rather than accumulates. Adding would
			// double-count from the second match of a session onwards.
			out := make([]playerstore.Stat, len(recorded))
			for i, r := range recorded {
				out[i] = playerstore.Stat{Stat: r.Stat, Part: r.Part, Value: r.Value}
			}
			return db.RecordStats(ctx, principal, out, time.Now().Unix())
		}
	}
	router.Register(stats.Service())
	router.Register((&services.SonyNP{}).Service())
	router.Register((&services.ContactsExtensions{}).Service())

	sessions := services.NewSessions()
	router.Register(services.NewGameSessionService(sessions, stations).Service())

	// Build the archive from its sources at startup rather than serving
	// whatever file happens to be lying in the store. The settings are rules
	// people edit, and a stale archive on disk looks exactly like a current one
	// until a client says otherwise.
	//
	// A failure here is fatal on purpose. Falling back to the store would mean
	// a broken edit silently serves yesterday's rules, which is the failure
	// mode this is meant to remove.
	if *settings != "" {
		dir := services.ResolveDir(*settings)

		// Validate before building. Almost every way of breaking these
		// documents is silent -- a misspelt field binds to a hash matching
		// nothing, an unknown brick is dropped by the factory, a block named
		// for no class is never requested -- so the archive would build and
		// serve and the game would simply behave differently from the file.
		// Resolve the notes the same way the settings and store directories are
		// resolved. A relative path against the working directory alone means
		// running the server from elsewhere silently drops validation, and the
		// only symptom is a warning nobody reads.
		docs := services.ResolveDir("docs")
		if s, err := schema.Load(filepath.Join(docs, "client-schema.txt")); err == nil {
			bricks, _ := settingsbuild.LoadBricks(filepath.Join(docs, "client-gamebricks.txt"))
			report, err := settingsbuild.Validate(dir, s, bricks)
			if err != nil {
				return fmt.Errorf("validating %s: %w", dir, err)
			}
			for _, d := range report.Diagnostics {
				if d.Severity == settingsbuild.Error {
					log.Error("settings", "block", d.Block, "field", d.Field, "problem", d.Message, "why", d.Why)
				} else {
					log.Warn("settings", "block", d.Block, "field", d.Field, "problem", d.Message, "why", d.Why)
				}
			}
			if !report.OK() {
				return fmt.Errorf("%s has %d error(s); refusing to serve settings the client would misread",
					dir, report.Errors())
			}
			log.Info("settings validated", "dir", dir, "blocks", report.Blocks,
				"warnings", len(report.Diagnostics))
		} else {
			log.Warn("settings not validated; the reflection schema could not be read",
				"err", err, "consequence", "a misspelt field or a bad value will be served in silence")
		}

		built, err := settingsbuild.BuildCompressed(dir)
		if err != nil {
			return fmt.Errorf("building the settings archive from %s: %w "+
				"(pass -settings= to serve the store directory instead)", dir, err)
		}
		store.SetBuilt(built.Data, dir)
		log.Info("built the settings archive",
			"from", dir, "blocks", len(built.Blocks),
			"bytes", len(built.Data), "trailer", built.TrailerID)
	}

	if archives := store.Archives(); len(archives) > 0 {
		log.Info("settings archives on disk", "dir", store.Dir, "archives", archives)
	} else if *settings == "" {
		log.Warn("no settings archive found; the client will not reach the lobby",
			"dir", store.Dir,
			"fix", "place a gamesettings_*.cxb there, or pass -store or -settings")
	}

	svcCfg := gateway.ServiceConfig{
		Advertise:  addr,
		SecurePort: uint16(*rdvPort),
		ServerPID:  serverPID,
	}

	// The port is half of the connection signature the client expects on
	// everything we send it -- it derives what it will accept from the address
	// the datagram came from -- so each endpoint has to know its own.
	newHandshake := func(c *prudp.Codec, localPort uint16) *gateway.Handshake {
		h := gateway.NewHandshake(c, log)
		h.FragmentDelay = *fragDelay
		h.Sealer = sealer
		h.Router = router
		h.Config = svcCfg
		h.LocalPort = localPort
		return h
	}

	// Each endpoint runs until the shared context is cancelled. The first one
	// to fail cancels the others, so a server that cannot bind its port stops
	// the whole thing rather than leaving a half-started backend that answers
	// some of the client's calls and not others.
	ctx, cancel := context.WithCancel(ctx)
	defer cancel()

	authCodec := newCodec()
	authSrv := &gateway.Server{
		Name:    "auth",
		Codec:   authCodec,
		Capture: capAuth,
		Handler: newHandshake(authCodec, uint16(*authPort)),
		Log:     log,
	}

	rdvCodec := newCodec()
	rdvSrv := &gateway.Server{
		Name:    "rdv",
		Codec:   rdvCodec,
		Capture: capRDV,
		Handler: newHandshake(rdvCodec, uint16(*rdvPort)),
		Log:     log,
	}

	// One HTTP listener carries both the bootstrap and the Uplay REST surface:
	// the Uplay URLs we advertise carry no port of their own, so they have to
	// arrive on the same one.
	httpSrv := web.New(log)
	onlineconfig.New(onlineconfig.Config{
		Advertise: addr,
		AuthPort:  uint16(*authPort),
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

	endpoints := []struct {
		name string
		run  func() error
	}{
		{"auth", func() error { return authSrv.ListenAndServe(ctx, fmt.Sprintf(":%d", *authPort)) }},
		{"rdv", func() error { return rdvSrv.ListenAndServe(ctx, fmt.Sprintf(":%d", *rdvPort)) }},
		{"http", func() error { return httpSrv.Serve(ctx, *httpAddr) }},
	}

	var wg sync.WaitGroup
	errs := make(chan error, len(endpoints))
	for _, ep := range endpoints {
		wg.Add(1)
		go func() {
			defer wg.Done()
			if err := ep.run(); err != nil {
				errs <- fmt.Errorf("%s: %w", ep.name, err)
				cancel()
			}
		}()
	}

	// Wait for a failure or for the signal that cancels everything.
	<-ctx.Done()
	log.Info("shutting down")
	wg.Wait()
	close(errs)

	// Report the first failure, if there was one. A clean stop leaves the
	// channel empty and returns nil.
	for err := range errs {
		return err
	}
	log.Info("stopped cleanly")
	return nil
}

// uplayActions renders the action catalog for UplayWin method 7, marking the
// codes in completed as done.
//
// The whole catalog goes out every time, completed or not, because the overlay
// asks this to draw the list of what there is to earn. That is the opposite of
// GetRewards, which reports only what the player owns -- there the game is
// checking entitlements, not showing a menu. Both are built from the same
// catalog and the same tables as the REST facade in internal/uplay, so the
// overlay sees one answer whichever way it asks.
func uplayActions(catalog *uplay.Catalog, completed map[string]bool) []services.UplayAction {
	out := make([]services.UplayAction, 0, len(catalog.Actions))
	for _, a := range catalog.Actions {
		out = append(out, services.UplayAction{
			Code:        a.Code,
			Name:        a.Name,
			Description: a.Description,
			Value:       a.Award,
			GameCode:    a.GameCode,
			Platforms: []services.UplayActionPlatform{
				{PlatformCode: uplay.PlatformPS3, Completed: completed[a.Code]},
			},
		})
	}
	return out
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

// readPrivacy reads the privacy statement the registration screen shows.
//
// A missing file is not an error: most servers will publish nothing, and the
// service falls back to one line saying so. A file that exists and cannot be
// read is an error, because somebody put it there to be shown and quietly
// showing the fallback instead would hide that.
func readPrivacy(path string) (string, error) {
	b, err := os.ReadFile(path)
	if errors.Is(err, fs.ErrNotExist) {
		return "", nil
	}
	if err != nil {
		return "", fmt.Errorf("reading the privacy statement from %s: %w", path, err)
	}
	return strings.TrimSpace(string(b)), nil
}
