// Command acbserver runs the Assassin's Creed Brotherhood multiplayer
// backend: the PRUDP transport and every RMC service the game itself calls.
//
// The Uplay browser overlay's HTTP surface -- the bootstrap and the REST
// facade -- is a separate process, cmd/uplayserver. The two share nothing in
// memory; they coordinate only through the player database (see
// internal/store's WAL note) and through agreeing on this server's advertise
// address and auth port, which uplayserver needs to hand out in its bootstrap
// replies.
package main

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"io/fs"
	"log/slog"
	"os"
	"os/signal"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"

	"github.com/comradesean/acb-server/internal/auth"
	"github.com/comradesean/acb-server/internal/cxb"
	"github.com/comradesean/acb-server/internal/envflag"
	"github.com/comradesean/acb-server/internal/gateway"
	"github.com/comradesean/acb-server/internal/npticket"
	"github.com/comradesean/acb-server/internal/prudp"
	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
	"github.com/comradesean/acb-server/internal/schema"
	"github.com/comradesean/acb-server/internal/services"
	settingsbuild "github.com/comradesean/acb-server/internal/settings"
	playerstore "github.com/comradesean/acb-server/internal/store"
	"github.com/comradesean/acb-server/internal/uplay"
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

// EnvSettings names the setting that says what to serve as the game settings
// archive: either a directory of block documents to build one from, or a
// single .cxb file to serve as-is. There is deliberately no command-line flag
// for this one -- see the resolution block in run() for why.
const EnvSettings = "ACB_SETTINGS"

// DefaultSettingsPath is what ACB_SETTINGS defaults to when unset.
const DefaultSettingsPath = "runtime/assets/gamesettings"

// DefaultPrivacyPath is what ACB_PRIVACY defaults to when unset.
const DefaultPrivacyPath = "runtime/assets/privacy.txt"

// DefaultNewsPath is what ACB_NEWS_PATH defaults to when unset.
//
// The file is the only place news is configured. No file means no news, which
// is a legitimate thing to want and distinct from an empty item.
const DefaultNewsPath = "runtime/assets/news.json"

// EnvReapAfter names the setting that says how long a client may fall silent
// before its connection, and the sessions its player hosted or joined, are
// reaped. The client keepalives every ten seconds, so silence is meaningful;
// the default of 60s is three times the longest silence any live connection
// has ever shown in a capture (20.02 s -- see reap.go in internal/gateway for
// the measurement). A Go duration ("90s", "2m") changes the threshold; "off"
// or "0" disables reaping, leaving vanished players' sessions in the registry
// until the server restarts, which is the pre-reaper behaviour and poisons
// matchmaking -- see docs/play-now-lifecycle.md.
const EnvReapAfter = "ACB_REAP_AFTER"

// EnvAuthPort and EnvRdvPort name the settings that carry the two port
// numbers, in .env or the environment. The command-line flags still exist and
// still win -- unlike the settings below, a port is exactly the kind of thing
// worth overriding by hand for one run, the same reasoning -advertise's env
// pairing already follows. EnvAuthPort in particular is what
// uplayserver's EnvGameAuthPort is meant to be kept in step with; before this
// there was no way to set this side of that pairing from .env at all.
const (
	EnvAuthPort = "ACB_AUTH_PORT"
	EnvRdvPort  = "ACB_RDV_PORT"
)

// The settings below have no command-line flag, for the same reason
// EnvSettings and services.EnvPrivacy don't: each names a path or a
// long-lived policy value, the kind of thing set once in .env and left alone
// rather than typed fresh per invocation. (The log settings both server
// processes read live in internal/envflag, shared outright.)
const (
	EnvUplayCatalog  = "ACB_UPLAY_CATALOG"
	EnvUplayMethod11 = "ACB_UPLAY_METHOD11"
	EnvDB            = "ACB_DB"
	EnvRC4Key        = "ACB_RC4_KEY"
)

const (
	DefaultUplayCatalog = "runtime/assets/uplay/catalog.json"
	DefaultDB           = "runtime/data/acbserver.sqlite"
	DefaultRC4Key       = "CD&ML"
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
		advertise  = flag.String("advertise", "", "address to advertise to clients (defaults to the primary local IP)")
		authPort   = flag.Uint("auth-port", 21030, "UDP port for the authentication server; "+EnvAuthPort+" in .env also works, this still wins")
		rdvPort    = flag.Uint("rdv-port", 21031, "UDP port for the secure Rendez-Vous server; "+EnvRdvPort+" in .env also works, this still wins")
		captureTo  = flag.String("capture", "", "directory to record raw datagrams into")
		envPath    = flag.String("env", ".env", "settings file; missing is fine, and a real environment variable of the same name overrides it. See .env.example")
		logSource  = flag.Bool("log-source", false, "record the file and line that emitted each log record")
		fragDelay  = flag.Duration("fragment-delay", 0, "pacing between fragments of a large response; zero uses the default")
		verbose    = flag.Bool("v", false, "debug logging: the server's decisions in detail")
		probeStats = flag.Bool("probe-stats", false, "report each statistic part as its own identifier, to find out which figure on screen is which part")
		trace      = flag.Bool("trace", false, "trace logging: every packet, including keepalives (implies -v)")
	)
	flag.Parse()

	// Settings come from .env, read before the logger is built because
	// ACB_LOG_DIR and ACB_LOG_FORMAT are two of the things the logger reads;
	// envflag.Setup is that ordering, shared with cmd/uplayserver.
	envValues, envLookup, logger, err := envflag.Setup(*envPath, "acbserver", *logSource, *verbose, *trace)
	if err != nil {
		return err
	}
	defer logger.Close()

	log := logger.Logger

	// The captures below reuse this run's stamp, so that a log and a capture
	// carrying the same one are known to be two halves of the same session --
	// which is the thing that makes them worth reading together.
	stamp := logger.Stamp

	// -auth-port and -rdv-port still exist and still win when given; ACB_AUTH_PORT
	// and ACB_RDV_PORT are for the docker-compose case, the same reasoning
	// -advertise/ACB_ADVERTISE already follows.
	authPortNum, authPortSource, err := envflag.ResolvePort("auth-port", *authPort, EnvAuthPort, envValues, *envPath)
	if err != nil {
		return err
	}
	rdvPortNum, rdvPortSource, err := envflag.ResolvePort("rdv-port", *rdvPort, EnvRdvPort, envValues, *envPath)
	if err != nil {
		return err
	}
	log.Info("ports resolved",
		"auth", authPortNum, "authFrom", authPortSource,
		"rdv", rdvPortNum, "rdvFrom", rdvPortSource)

	// No command-line flag on the settings below -- each names a path or a
	// long-lived policy value; see the const block above EnvDB. dbPath and
	// uplayCatalogPath use ResolveOptional rather than envLookup because an
	// explicit empty value is meaningful for both -- no persistence, and no
	// catalog loaded -- and has to stay distinguishable from being unset.
	dbPath, dbPathSource := envflag.ResolveOptional(EnvDB, DefaultDB, envValues, *envPath)
	uplayCatalogPath, _ := envflag.ResolveOptional(EnvUplayCatalog, DefaultUplayCatalog, envValues, *envPath)
	rc4Key := DefaultRC4Key
	if v := envLookup(EnvRC4Key); v != "" {
		rc4Key = v
	}
	uplayM11 := envLookup(EnvUplayMethod11)

	// Where the news file lives. A path, so no command-line flag, for the same
	// reason ACB_SETTINGS has none.

	// A retired setting. ACB_NEWS_TEXT published a single item whose title was
	// also its body; the file does that and everything it could not, so it was
	// removed rather than kept as a second way of saying less. Anyone whose
	// .env still carries it should hear that it stopped meaning anything,
	// rather than watch their news quietly not change.
	if v := envLookup("ACB_NEWS_TEXT"); v != "" {
		log.Warn("ACB_NEWS_TEXT is no longer read and was ignored",
			"value", v, "note", "put the item in the news file instead; see "+services.EnvNewsPath)
	}
	newsPath, _ := envflag.ResolveOptional(services.EnvNewsPath, DefaultNewsPath, envValues, *envPath)

	// What to serve as the game settings archive: a directory of block
	// documents to build one from, or a single .cxb file to serve as-is. This
	// has no command-line flag on purpose -- it names a path, and paths belong
	// in .env or the environment the same way -advertise's does, not typed
	// fresh on every invocation.
	settingsPath, settingsSource := envflag.ResolveOptional(EnvSettings, DefaultSettingsPath, envValues, *envPath)

	// Mode is inferred from what the path IS, not a separate setting: a
	// directory is built from, a file is served directly. store.Dir keeps the
	// PersistentStore fallback lookup (for anything requested by a name other
	// than the primary archive) pointed at the right place either way.
	var settingsIsDir bool
	storeDir := ""
	if settingsPath != "" {
		info, statErr := os.Stat(settingsPath)
		if statErr != nil {
			return fmt.Errorf("locating settings at %s (set by %s): %w", settingsPath, settingsSource, statErr)
		}
		settingsIsDir = info.IsDir()
		if settingsIsDir {
			storeDir = settingsPath
		} else {
			storeDir = filepath.Dir(settingsPath)
		}
	}

	// The privacy statement the registration screen shows. No command-line flag
	// on purpose -- it names a path, and paths belong in .env or the
	// environment the same way -advertise's replacement does, not typed fresh
	// on every invocation. A missing file is the ordinary case and is silent;
	// one that exists and cannot be read is not, because it was put there to
	// be shown.
	privacyPath, _ := envflag.ResolveOptional(services.EnvPrivacy, DefaultPrivacyPath, envValues, *envPath)
	privacyText, err := readPrivacy(privacyPath)
	if err != nil {
		return err
	}
	if privacyText != "" {
		log.Info("privacy statement loaded", "path", privacyPath, "chars", len(privacyText))
	}

	// Whether the signature on a registration ticket is checked, and against
	// whose key. Off by default, and LogStartup says so loudly: unchecked, the
	// ticket is a self-declaration.
	// These three were one decision split three ways. Refusing to start beats
	// ignoring them: every one of their defaults is the permissive value, so
	// an operator who had written `enforce` would silently be running without
	// the check.
	if err := envflag.CheckRetired(envLookup,
		envflag.Retired{Name: "ACB_TICKET_SIGNATURES", Replacement: npticket.EnvTicketMode,
			Why: "it now governs every identity check rather than only the signature"},
		envflag.Retired{Name: "ACB_CONNECT_PRINCIPAL", Replacement: npticket.EnvTicketMode,
			Why: "the CONNECT principal check is part of the same decision"},
		envflag.Retired{Name: "ACB_TICKET_IDENTITY", Replacement: npticket.EnvTicketMode,
			Why: "the network-account check is part of the same decision"},
	); err != nil {
		return err
	}

	ticketMode, ok := npticket.ParseMode(envLookup(npticket.EnvTicketMode))
	if !ok {
		return fmt.Errorf("%s: %q is not off, log or enforce", npticket.EnvTicketMode,
			envLookup(npticket.EnvTicketMode))
	}
	ticketKeyPath, _ := envflag.ResolveOptional(npticket.EnvTicketKey, npticket.DefaultKeyPath, envValues, *envPath)
	tickets, err := npticket.LoadVerifier(ticketMode, ticketKeyPath)
	if err != nil {
		return err
	}
	tickets.LogStartup(log, ticketKeyPath)

	// Whether a client may identify itself at CONNECT as a principal its own
	// ticket does not name. Defaults to log, which changes nothing about who a
	// connection is; enforce lets the sealed principal decide, and is only
	// meaningful because RequestTicket refuses to seal another principal's
	// name in the first place.
	// One setting governs every check that decides who a connection is: the
	// signature on a registration ticket, whether a CONNECT may claim a
	// principal its own ticket does not name, and whether a principal is held
	// to the network account it was first seen with. They are three mechanisms
	// answering one question, and an operator who wants one of them wants all
	// three -- splitting them into three settings only invited a deployment
	// that enforced the easy one and logged the rest.
	principals := gateway.PrincipalOff
	identities := services.IdentityOff
	switch ticketMode {
	case npticket.ModeLog:
		principals, identities = gateway.PrincipalLog, services.IdentityLog
	case npticket.ModeEnforce:
		principals, identities = gateway.PrincipalEnforce, services.IdentityEnforce
	}
	if ticketMode == npticket.ModeEnforce {
		log.Info("identity checks are being enforced",
			"setting", npticket.EnvTicketMode, "mode", "enforce",
			"note", "a ticket must verify, a CONNECT is identified by the principal its ticket was sealed for, and a principal is held to the network account it was first seen with")
	}

	addr, err := envflag.ResolveAdvertise(*advertise, EnvAdvertise, envValues, *envPath, log)
	if err != nil {
		return err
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

	// Both endpoints serve the same protocols. The client is handed from one to
	// the other during login, but which services it calls is up to it.
	accounts := services.NewAccounts()

	// The player database. Everything a player accumulates lives here; the
	// settings archive holds the rules and never anybody's progress. The same
	// file is opened independently by uplayserver -- WAL mode (internal/store)
	// is what makes that safe.
	var db *playerstore.Store
	if dbPath != "" {
		if db, err = playerstore.Open(ctx, dbPath); err != nil {
			return err
		}
		defer db.Close()
		log.Info("player database open", "path", dbPath, "from", dbPathSource)
	} else {
		log.Warn("no player database; identities and statistics will not survive a restart",
			"fix", fmt.Sprintf("set %s", EnvDB))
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

	// Starting XP for a newly minted multiplayer principal. No command-line
	// flag on purpose, same reasoning as ACB_UBI_SIGNUP_BONUS: this is an
	// operator policy, not something to be retyped on every invocation.
	rawStartingXP, startingXPSource := envflag.ResolveOptional(services.EnvStartingXP, "0", envValues, *envPath)
	startingXP, err := strconv.ParseUint(rawStartingXP, 0, 32)
	if err != nil {
		return fmt.Errorf("%s: %q is not a number", services.EnvStartingXP, rawStartingXP)
	}
	if startingXP > 0 {
		log.Info("new multiplayer accounts start with experience",
			"xp", startingXP, "source", startingXPSource)
	}

	// Principals come from the database when there is one, so a player keeps
	// one identity and two names that hash alike stay two players.
	if db != nil {
		var seed []playerstore.Stat
		if startingXP > 0 {
			seed = []playerstore.Stat{{Stat: services.StatExperience, Part: services.PartXP, Value: uint32(startingXP)}}
		}
		accounts.Allocate = func(ctx context.Context, onlineID string) (uint32, error) {
			// seed is written in the same transaction as the account, and
			// only when AccountFor is what creates it -- never for one
			// already on record.
			a, err := db.AccountFor(ctx, onlineID, time.Now().Unix(), seed...)
			if err != nil {
				return 0, err
			}
			if a.Created && startingXP > 0 {
				log.Info("new multiplayer account credited with starting experience",
					"principal", a.Principal, "online_id", onlineID, "xp", startingXP)
			}
			return a.Principal, nil
		}
	}

	// The Uplay reward catalog. The game reads it over UplayWin (RMC); the
	// browser overlay reads the same file independently over HTTP, in
	// uplayserver. It is read-only after load, so each process loading its own
	// copy needs no coordination.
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

	stations := services.NewStations()

	// Off unless asked for: see services.EnvPeerPortRemap for why this one
	// setting defaults the opposite way from every other RPCS3-specific
	// convenience here. ACB_PEER_PORT_REMAP=on (or =rpcs3) is the setting for
	// RPCS3; unset is correct for real hardware.
	var peerPort services.PeerPortRemap
	if v := envLookup(services.EnvPeerPortRemap); v != "" {
		if peerPort, err = services.ParsePeerPortRemap(v); err != nil {
			return fmt.Errorf("%s: %w", services.EnvPeerPortRemap, err)
		}
	}
	log.Info("peer port correction", "remap", peerPort.String())

	router := rmc.NewRouter()
	router.Register(services.NewAuthentication(accounts, sealer).Service())

	secure := services.NewSecure(stations)
	secure.PeerPort = peerPort
	secure.Tickets = tickets
	if db != nil {
		// The registration ticket is the only place the network account
		// identifier is ever offered. Recording it is what gives a player an
		// identity that outlives a change of online ID.
		secure.LinkNPAccount = db.LinkNPAccount

		// What that recorded identifier is then held to. The principal itself
		// came from a name the client typed; the account id in a verified
		// ticket did not, so it is the half worth trusting.
		secure.NPAccountFor = func(ctx context.Context, principal uint32) (uint64, error) {
			a, found, err := db.AccountByPrincipal(ctx, principal)
			if err != nil || !found {
				return 0, err
			}
			return a.NPAccount, nil
		}
	}
	secure.Identities = identities
	router.Register(secure.Service())
	store := services.NewPersistentStore(storeDir)
	router.Register(store.Service())
	router.Register(services.NewGameInfo(store.SizeOf).Service())

	// The lobby cluster. Each is small, and answering them is what lets the
	// multiplayer menu come up.
	// Shared by the two services that between them answer "did this console just
	// register": UbiAccountManagement records it, UplayWin method 7 is asked.
	registrations := &services.NewRegistrations{}

	ubiAccounts, err := wireUbiAccounts(db, log, privacyText, registrations, envValues, *envPath, envLookup)
	if err != nil {
		return err
	}
	router.Register(ubiAccounts.Service())
	router.Register((&services.Localization{}).Service())
	privileges := services.NewPrivileges()
	if db != nil {
		privileges.Lookup = db.Privileges
	}
	router.Register(privileges.Service())
	// The invented-sessions fixture. Off unless asked for; see
	// internal/services/fakesessions.go for what it answers and why nothing it
	// reports can be joined.
	fakeSessions := 0
	if v := envLookup(services.EnvFakeSessions); v != "" {
		n, err := strconv.Atoi(v)
		if err != nil || n < 0 {
			return fmt.Errorf("%s is %q, which is not a session count", services.EnvFakeSessions, v)
		}
		fakeSessions = n
	}
	if fakeSessions > services.MaxFakeSessions {
		log.Warn("that many invented sessions would bury the transport, so fewer will be sent",
			"asked", fakeSessions, "sending", services.MaxFakeSessions,
			"why", "each session is about 220 bytes of a 963-byte packet, and the client stops after MaxSessionToTry candidates -- 5 in the served archive")
		fakeSessions = services.MaxFakeSessions
	}
	if fakeSessions > 0 {
		log.Warn("every session search will be answered with invented sessions",
			"count", fakeSessions, "setting", services.EnvFakeSessions,
			"note", "a diagnostic fixture: these sessions do not exist, no join against them can succeed, and no player should meet this server in this state")
	}

	news := services.NewNews()
	if err := wireNews(log, news, newsPath); err != nil {
		return err
	}
	router.Register(news.Service())
	router.Register((&services.Messaging{}).Service())
	router.Register((&services.Friends{}).Service())
	router.Register(wireUplayWin(db, rewardCatalog, registrations, uplayM11).Service())
	router.Register((&services.UbiNews{}).Service())
	router.Register((&services.TrackingExt{}).Service())
	router.Register(wireAC2RomeLeaderboard(db).Service())
	router.Register(wireSinglePlayerStats(db).Service())
	router.Register(wireVirgin(db).Service())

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
		stats.Standings = func(ctx context.Context, stat uint32) ([]services.PlayerStanding, error) {
			rows, err := db.Standings(ctx, stat)
			if err != nil {
				return nil, err
			}
			out := make([]services.PlayerStanding, len(rows))
			for i, r := range rows {
				out[i] = services.PlayerStanding{Principal: r.Principal, Name: r.Name, Parts: r.Parts}
			}
			return out, nil
		}
		stats.Record = func(ctx context.Context, principal uint32, recorded []services.RecordedStat) error {
			// The client sends absolute lifetime totals for every statistic
			// except experience, which it never keeps a lifetime block for --
			// it has only the match's delta to send (see writePolicy in
			// internal/services/playerstats.go). So statistic 1 must be added
			// to what we hold; every other statistic replaces it. Adding the
			// others would double-count from the second match of a session
			// onwards; replacing experience would throw away everything
			// earned before the most recent submission.
			existing, err := db.Stats(ctx, principal)
			if err != nil {
				return fmt.Errorf("reading existing statistics before recording: %w", err)
			}
			out := make([]playerstore.Stat, len(recorded))
			for i, r := range recorded {
				v := r.Value
				if r.Stat == services.StatExperience {
					v += existing[r.Stat][r.Part]
				}
				out[i] = playerstore.Stat{Stat: r.Stat, Part: r.Part, Value: v}
			}
			return db.RecordStats(ctx, principal, out, time.Now().Unix())
		}
	}
	router.Register(stats.Service())
	// The network identity lookup needs a resolver, or every principal the
	// client asks about comes back unresolved. It went unnoticed while nothing
	// asked: the leaderboard reads are the first replies to name principals
	// other than the caller, and the client answered them by asking 0x53 who
	// those players are -- then crashed formatting a row around the identity
	// it did not get.
	sonyNP := &services.SonyNP{}
	if db != nil {
		sonyNP.Names = func(pid uint32) (string, bool) {
			account, ok, err := db.AccountByPrincipal(context.Background(), pid)
			if err != nil || !ok || account.OnlineID == "" {
				return "", false
			}
			return account.OnlineID, true
		}
	}
	router.Register(sonyNP.Service())

	sessions := services.NewSessions()
	gameSession := services.NewGameSessionService(sessions, stations)
	gameSession.FakeSessions = fakeSessions

	// Cross-mode matchmaking: answer a search with sessions of any mode.
	if raw := envLookup(services.EnvCrossMode); raw != "" {
		on, err := strconv.ParseBool(raw)
		if err != nil {
			return fmt.Errorf("%s is %q, which is not true or false", services.EnvCrossMode, raw)
		}
		gameSession.CrossMode = on
		if on {
			log.Warn("searches will be answered with sessions of any game mode",
				"setting", services.EnvCrossMode,
				"note", "players who drew different modes will now meet, and a PLAYER MATCH player who chose a mode may be put into another -- nothing on the wire tells a chosen mode from a drawn one")
		}
	}
	gameSession.PeerPort = peerPort
	router.Register(gameSession.Service())

	// How long a client may be silent before it is treated as gone and its
	// sessions are cleaned up. Zero here means "the measured default" (see
	// internal/gateway/reap.go); negative disables the sweep, and only an
	// operator saying "off" or "0" produces that.
	var reapAfter time.Duration
	if raw := envLookup(EnvReapAfter); raw != "" {
		switch raw {
		case "off", "0":
			reapAfter = -1
			log.Warn("session reaping is disabled",
				"setting", EnvReapAfter,
				"note", "a client that vanishes without a DISCONNECT will leave its sessions in the registry until the server restarts, and searches will keep serving them")
		default:
			d, err := time.ParseDuration(raw)
			if err != nil || d <= 0 {
				return fmt.Errorf("%s is %q, which is not a duration like 90s or 2m (or off)", EnvReapAfter, raw)
			}
			reapAfter = d
			log.Info("session reap threshold changed", "setting", EnvReapAfter, "after", d)
		}
	}

	// What a reap actually removes. The gateway only knows a principal's last
	// connection is gone; the sessions they hosted or joined are this layer's
	// to clean up, and the log line is the operator's evidence that a phantom
	// was removed rather than a player having said goodbye.
	// The report back to the gateway -- did this cost the player anything --
	// is what keeps its own reap line quiet for the routine case; see
	// reapSilent in internal/gateway.
	principalGone := func(pid uint32) bool {
		gone := sessions.DropPrincipal(pid)
		if len(gone.Ended) == 0 && len(gone.Left) == 0 {
			return false
		}
		log.Warn("sessions reaped for a vanished player",
			"principal", pid,
			"ended", gone.Ended, "leftAsParticipant", gone.Left,
			"note", "the player's connection is gone but their sessions were still registered; an ordinary departure abandons them first")
		return true
	}

	// Presence: which consoles this server can currently hear from, written to
	// the player database on an interval so cmd/uplayserver -- a separate
	// process that shares only the file -- can tell an Uplay session token
	// belonging to a console that is switched on from one that leaked into a
	// log. Nil without a database, which turns the flush loop off entirely;
	// see internal/gateway/presence.go and docs/accounts.md.
	//
	// The gateway is handed functions rather than the store because it must
	// not know what a database is (constraint 3 in docs/accounts.md), the same
	// reason Secure.LinkNPAccount is a hook.
	var (
		recordPresence func(context.Context, []gateway.Presence)
		clearPresence  func(context.Context, uint32)
	)
	if db != nil {
		recordPresence = func(ctx context.Context, seen []gateway.Presence) {
			rows := make([]playerstore.Presence, len(seen))
			for i, p := range seen {
				rows[i] = playerstore.Presence{Principal: p.Principal, LastSeen: p.LastSeen.Unix()}
			}
			if err := db.RecordPresence(ctx, rows); err != nil {
				// Not fatal and not the player's problem: presence going
				// unwritten only means the Uplay server cannot see that these
				// consoles are here, which under the default setting costs a
				// log line and nothing else.
				log.Warn("recording which players are connected failed", "players", len(rows), "err", err)
			}
		}
		clearPresence = func(ctx context.Context, pid uint32) {
			if err := db.ClearPresence(ctx, pid); err != nil {
				log.Warn("clearing a departed player's presence failed", "principal", pid, "err", err)
			}
		}
	}

	// Set once the rdv endpoint is built, below; read by NATTraversalRelay's
	// Introduce closure, registered further down but not invoked until real
	// traffic flows, long after both are assigned.
	var (
		rdvHandshake *gateway.Handshake
		rdvResponder gateway.Responder
	)

	// Resolves a contact's session by account name, which is how "join
	// friend" learns whether a contact is reachable at all -- left nil (see
	// ContactsExtensions' own comment) meant nobody was ever reported as
	// playing, no matter what session they were actually in.
	contactSessions := &services.ContactsExtensions{
		Sessions: func(name string) (services.GameSessionSummary, bool) {
			pid, ok := accounts.PrincipalFor(name)
			if !ok {
				return services.GameSessionSummary{}, false
			}
			session, ok := sessions.ByParticipant(pid)
			if !ok {
				return services.GameSessionSummary{}, false
			}
			urls := make([]string, len(session.HostURL))
			for i, u := range session.HostURL {
				urls[i] = u.String()
			}
			return services.GameSessionSummary{
				PID:        pid,
				TypeID:     session.TypeID,
				SessionID:  session.SessionID,
				HostPID:    session.HostPID,
				URLs:       urls,
				Attributes: session.Attributes,
			}, true
		},
	}
	router.Register(contactSessions.Service())

	// Introducing two peers found through GameSession needs a live push into
	// the target's own connection, which only exists once the rdv endpoint
	// below is built -- these are assigned there and read here through the
	// closure, by which point real traffic is flowing and both are long since
	// set. See docs/services.md's NATTraversalRelay section.
	natRelay := &services.NATTraversalRelay{
		Stations: stations,
		Introduce: func(ctx context.Context, targetPID uint32, callerURL string) (bool, error) {
			if rdvHandshake == nil || rdvResponder == nil {
				return false, fmt.Errorf("rdv endpoint is not listening yet")
			}
			body := qtypes.NewWriter().String(callerURL).Bytes()
			return rdvHandshake.PushRequest(ctx, rdvResponder, targetPID,
				rmc.ProtoNATTraversalRelay, services.MethodNATInitiateProbe, body)
		},
	}
	router.Register(natRelay.Service())

	if err := resolveSettingsArchive(settingsPath, settingsIsDir, store, log); err != nil {
		return err
	}

	return startEndpoints(ctx, log, addr, rc4Key, authPortNum, rdvPortNum, *fragDelay,
		sealer, router, capAuth, capRDV, &rdvHandshake, &rdvResponder, reapAfter, principalGone,
		recordPresence, clearPresence, principals)
}

// registeredAccount is the Registered hook: the account row as protocol 0x1D
// needs to be told about it.
//
// A named function rather than a closure in the wiring because it is one half
// of a pair -- internal/uplay serves the other half of this same row over REST
// -- and the two describing one player differently is the defect this is
// written against. The names and the date used to be absent here entirely: the
// fields existed on the wire structure and nothing ever assigned them, so RMC
// reported a player with no name and no birthday while the overlay showed
// both.
//
// Gender is deliberately not carried: the column is the letter the overlay
// posts and the wire field is a u32, with no mapping established. See
// services.RegisteredAccount.
func registeredAccount(db *playerstore.Store) func(context.Context, uint32) (*services.RegisteredAccount, error) {
	return func(ctx context.Context, principal uint32) (*services.RegisteredAccount, error) {
		a, found, err := db.UbiAccountForPrincipal(ctx, principal)
		if err != nil || !found {
			return nil, err
		}
		return &services.RegisteredAccount{
			Username: a.Username, Email: a.Email, Status: a.Status,
			DateOfBirth: a.DateOfBirth, CountryCode: a.CountryCode, Language: a.Language,
			OptIn: a.OptIn, ThirdPartyOptIn: a.ThirdPartyOptIn,
			FirstName: a.FirstName, LastName: a.LastName,
		}, nil
	}
}

// wireUbiAccounts builds the UbiAccountManagement service: the Ubisoft
// account registration and sign-in flow the multiplayer menus put a player
// through before the lobby. The three Ubi account settings it reads have no
// command-line flag on purpose; see services.EnvPrivacy's comment. Without a
// database the service still answers, but nobody's registration or sign-in
// can be looked up or recorded.
func wireUbiAccounts(db *playerstore.Store, log *slog.Logger, privacyText string,
	registrations *services.NewRegistrations, envValues map[string]string, envPath string,
	envLookup func(string) string) (*services.UbiAccountManagement, error) {
	accountLinked, _ := envflag.ResolveOptional(services.EnvUbiAccountLinked, "auto", envValues, envPath)

	rawReject, _ := envflag.ResolveOptional(services.EnvUbiSigninReject, "true", envValues, envPath)
	signinReject, err := strconv.ParseBool(rawReject)
	if err != nil {
		return nil, fmt.Errorf("%s: %q is not true or false", services.EnvUbiSigninReject, rawReject)
	}

	rawBonus, _ := envflag.ResolveOptional(services.EnvUbiSignupBonus, strconv.Itoa(services.DefaultUbiSignupBonus), envValues, envPath)
	signupBonus, err := strconv.Atoi(rawBonus)
	if err != nil {
		return nil, fmt.Errorf("%s: %q is not a number", services.EnvUbiSignupBonus, rawBonus)
	}

	// Privileges granted to every account at the moment it registers, same
	// no-flag-on-purpose reasoning as the settings above. Each is off unless
	// turned on: a new account starts with nothing, same as it always has.
	var grantOnRegister []uint32
	for _, g := range services.GrantOnRegister {
		raw := envLookup(g.Env)
		if raw == "" {
			continue
		}
		on, err := strconv.ParseBool(raw)
		if err != nil {
			return nil, fmt.Errorf("%s: %q is not true or false", g.Env, raw)
		}
		if on {
			grantOnRegister = append(grantOnRegister, g.ID)
		}
	}

	ubiAccounts := &services.UbiAccountManagement{Privacy: privacyText, Registrations: registrations}
	switch strings.ToLower(accountLinked) {
	case "auto", "":
		ubiAccounts.AccountLinked = services.LinkedAuto
	case "yes", "true":
		ubiAccounts.AccountLinked = services.LinkedAlways
	case "no", "false":
		ubiAccounts.AccountLinked = services.LinkedNever
	default:
		return nil, fmt.Errorf("%s: %q is not auto, yes or no", services.EnvUbiAccountLinked, accountLinked)
	}
	ubiAccounts.RejectBadPassword = signinReject
	if db != nil {
		ubiAccounts.Registered = registeredAccount(db)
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
			if signupBonus > 0 {
				if err := db.UbiCredit(ctx, created.ID, int32(signupBonus), "registration bonus", now); err != nil {
					return nil, err
				}
				log.Info("credited a registration bonus",
					"account", created.ID, "username", a.Username, "units", signupBonus)
			}
			// Privileges are keyed by principal, not by Ubi account -- the same
			// table tools/grant.py writes to for an existing account, granted here
			// instead at the moment the console registers one.
			for _, id := range grantOnRegister {
				if err := db.GrantPrivilege(ctx, principal, id, now); err != nil {
					return nil, err
				}
			}
			if len(grantOnRegister) > 0 {
				log.Info("granted privileges at registration",
					"principal", principal, "username", a.Username, "ids", grantOnRegister)
			}
			return nil, nil
		}
	}
	return ubiAccounts, nil
}

// wireUplayWin builds the UplayWin service: the reward list the game reads at
// boot, which comes from the same tables the Uplay browser writes to over
// HTTP, on uplayserver. Without a database it stays empty, which is what a
// player who has bought nothing would see anyway.
// wireVirgin connects the per-session reports (0x76) to the database.
func wireVirgin(db *playerstore.Store) *services.Virgin {
	v := &services.Virgin{}
	if db == nil {
		return v
	}
	v.Record = func(ctx context.Context, s services.VirginSession) error {
		return db.RecordVirginSession(ctx, playerstore.VirginSession{
			Principal:       s.PID,
			SessionID:       s.SessionID,
			Begin:           s.Begin,
			End:             s.End,
			Host:            s.Host,
			HasQuit:         s.HasQuit,
			UniquePlayerMax: s.UniquePlayerMax,
			GameMode:        s.GameMode,
			Platform:        s.Platform,
			Score:           s.Score,
			KillNumber:      s.KillNumber,
		}, time.Now().Unix())
	}
	return v
}

// wireSinglePlayerStats connects PlayerStatistics (0x65) to the database.
//
// Not to be folded into HermesPlayerStats: that answers 0x6C, the multiplayer
// build's protocol of the same class name, which declares six methods. This
// one declares a single WritePlayerStats, and its whole job is to record what
// the single-player build reports about its own progress.
func wireSinglePlayerStats(db *playerstore.Store) *services.SinglePlayerStats {
	stats := &services.SinglePlayerStats{}
	if db == nil {
		return stats
	}

	stats.Record = func(ctx context.Context, principal uint32, board int32, in []services.SPStat) error {
		out := make([]playerstore.SPStatistic, len(in))
		for i, st := range in {
			out[i] = playerstore.SPStatistic{
				Property:    st.Property,
				ValueInt:    st.ValueInt,
				ValueString: st.ValueString,
				ValueFloat:  st.ValueFloat,
				TypeValue:   st.TypeValue,
				WritePolicy: st.WritePolicy,
			}
		}
		return db.RecordSinglePlayerStats(ctx, principal, board, out, time.Now().Unix())
	}
	return stats
}

// wireAC2RomeLeaderboard connects the single-player leaderboards to the player
// database.
//
// Without one the service still answers: submissions are logged and dropped,
// and every board reads back empty. That is the same state a server has before
// anyone has played, and the screens render it -- which is what makes running
// without a database a degraded mode rather than a broken one.
func wireAC2RomeLeaderboard(db *playerstore.Store) *services.AC2RomeLeaderboard {
	board := &services.AC2RomeLeaderboard{}
	if db == nil {
		return board
	}

	board.Record = func(ctx context.Context, principal, mission, timeMS, friends uint32) error {
		return db.RecordLeaderboardScore(ctx, playerstore.LeaderboardSubmission{
			Principal: principal,
			Mission:   mission,
			TimeMS:    timeMS,
			Friends:   friends,
			At:        time.Now().Unix(),
		})
	}
	board.Count = func(ctx context.Context, mission uint32) (int, error) {
		return db.LeaderboardCount(ctx, mission)
	}
	board.Board = func(ctx context.Context, mission uint32) ([]services.LeaderboardEntry, error) {
		rows, err := db.Leaderboard(ctx, mission)
		if err != nil {
			return nil, err
		}
		out := make([]services.LeaderboardEntry, len(rows))
		for i, r := range rows {
			out[i] = services.LeaderboardEntry{
				Rank:      r.Rank,
				Principal: r.Principal,
				Name:      r.Name,
				Score:     r.Score,
			}
		}
		return out, nil
	}
	return board
}

func wireUplayWin(db *playerstore.Store, rewardCatalog *uplay.Catalog,
	registrations *services.NewRegistrations, uplayM11 string) *services.UplayWin {
	uplayWin := services.NewUplayWin()
	uplayWin.Registrations = registrations
	uplayWin.Unknown11Value = uplayM11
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
		// The game re-reports its whole completed set at every login, so this
		// runs with the same codes repeatedly and the store makes each grant
		// once. A code the catalogue does not know is counted as unknown
		// rather than credited -- see docs/uplay.md on the codes.
		uplayWin.CompleteActions = func(ctx context.Context, acct *rmc.Account, codes []string) (int, error) {
			if acct == nil {
				return 0, nil
			}
			account, found, err := db.AccountOf(ctx, acct.PID)
			if err != nil || !found {
				return 0, err
			}
			credited := 0
			for _, code := range codes {
				entry, known := rewardCatalog.Action(code)
				if !known {
					continue
				}
				first, err := db.UbiCompleteAction(ctx, account, code, entry.Award, time.Now().Unix())
				if err != nil {
					return credited, err
				}
				if first {
					credited++
				}
			}
			return credited, nil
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
	return uplayWin
}

// resolveSettingsArchive serves the archive built from its sources at
// startup, or the archive itself if that's what ACB_SETTINGS names, rather
// than serving whatever file happens to be lying in the store. The settings
// are rules people edit, and a stale archive on disk looks exactly like a
// current one until a client says otherwise.
//
// A failure here is fatal on purpose. Falling back to the store would mean a
// broken edit silently serves yesterday's rules, which is the failure mode
// this is meant to remove.
func resolveSettingsArchive(settingsPath string, settingsIsDir bool, store *services.PersistentStore, log *slog.Logger) error {
	switch {
	case settingsPath == "":
		// Explicitly opted out: nothing to build or serve.

	case settingsIsDir:
		dir := services.ResolveDir(settingsPath)

		// A directory of per-build subdirectories, each named for the archive
		// item its client requests (gamesettings_C<n>_D<n>_S<n>, extension
		// optional), builds one archive per name. A directory of bare block
		// documents remains the single anonymous build it always was.
		if builds, err := settingsBuildDirs(dir); err != nil {
			return err
		} else if len(builds) > 0 {
			for _, sub := range builds {
				if err := buildSettingsDir(sub, store, log, filepath.Base(sub)); err != nil {
					return err
				}
			}
			log.Info("built settings archives per client build",
				"from", dir, "archives", store.BuiltNames())
			break
		}

		if err := buildSettingsDir(dir, store, log, ""); err != nil {
			return err
		}

	default:
		// A single file: it is already a finished archive, not something to
		// build. Parsed and served as-is, with no validation against the
		// reflection schema -- there are no source documents here to check a
		// field name or a brick reference against.
		raw, err := os.ReadFile(settingsPath)
		if err != nil {
			return fmt.Errorf("reading settings archive %s: %w", settingsPath, err)
		}
		parsed, err := cxb.Parse(raw)
		if err != nil {
			return fmt.Errorf("%s does not parse as a settings archive: %w "+
				"(set %s to a directory of block documents to build one instead)", settingsPath, err, EnvSettings)
		}
		store.SetBuilt(raw, settingsPath)
		log.Info("serving the settings archive directly",
			"from", settingsPath, "blocks", len(parsed.Entries),
			"bytes", len(raw), "trailer", parsed.TrailerID)
	}

	if archives := store.Archives(); len(archives) > 0 {
		log.Info("settings archives on disk", "dir", store.Dir, "archives", archives)
	} else if settingsPath == "" {
		log.Warn("no settings archive found; the client will not reach the lobby",
			"dir", store.Dir,
			"fix", fmt.Sprintf("set %s to a directory of block documents or a .cxb file", EnvSettings))
	}
	return nil
}

// settingsBuildDirs lists the per-build source directories under dir: the
// subdirectories named like a settings archive item. A directory with none is
// a flat tree of block documents, the layout this server started with.
func settingsBuildDirs(dir string) ([]string, error) {
	entries, err := os.ReadDir(dir)
	if err != nil {
		return nil, fmt.Errorf("reading settings directory %s: %w", dir, err)
	}
	var out []string
	for _, e := range entries {
		if e.IsDir() && services.IsSettingsArchiveName(e.Name()) {
			out = append(out, filepath.Join(dir, e.Name()))
		}
	}
	return out, nil
}

// buildSettingsDir validates and builds one source directory, installing the
// result under name -- or as the anonymous catch-all build when name is empty.
func buildSettingsDir(dir string, store *services.PersistentStore, log *slog.Logger, name string) error {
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
		bricks, _ := settingsbuild.LoadBricksFor(dir, filepath.Join(docs, "client-gamebricks.txt"))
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
			"(set %s to a .cxb file to serve one directly instead)", dir, err, EnvSettings)
	}
	if name == "" {
		store.SetBuilt(built.Data, dir)
	} else {
		store.AddBuilt(name, built.Data, dir)
	}
	log.Info("built the settings archive",
		"from", dir, "serves", nameOrAny(name), "blocks", len(built.Blocks),
		"bytes", len(built.Data), "trailer", built.TrailerID)
	return nil
}

// nameOrAny labels a build for the log: the item name it answers to, or the
// catch-all.
func nameOrAny(name string) string {
	if name == "" {
		return "any settings request"
	}
	return name
}

// startEndpoints runs the auth and rdv endpoints -- the two UDP ports the
// client is handed between during login -- until ctx is cancelled, and
// reports the first failure. The built rdv handshake and responder are
// published through rdvHandshake and rdvResponder before any listener
// starts, because NATTraversalRelay's Introduce closure (registered in run)
// reads them once real traffic flows.
func startEndpoints(ctx context.Context, log *slog.Logger, addr, rc4Key string,
	authPortNum, rdvPortNum uint, fragDelay time.Duration, sealer *auth.Sealer, router *rmc.Router,
	capAuth, capRDV *gateway.Capture, rdvHandshake **gateway.Handshake, rdvResponder *gateway.Responder,
	reapAfter time.Duration, principalGone func(pid uint32) bool,
	recordPresence func(context.Context, []gateway.Presence), clearPresence func(context.Context, uint32),
	principals gateway.PrincipalMode) error {
	newCodec := func() *prudp.Codec {
		c := prudp.NewCodec(accessKey, []byte(rc4Key))
		return c
	}

	svcCfg := gateway.ServiceConfig{
		Advertise:  addr,
		SecurePort: uint16(rdvPortNum),
		ServerPID:  serverPID,
	}

	// The port is half of the connection signature the client expects on
	// everything we send it -- it derives what it will accept from the address
	// the datagram came from -- so each endpoint has to know its own.
	newHandshake := func(c *prudp.Codec, localPort uint16) *gateway.Handshake {
		h := gateway.NewHandshake(c, log)
		h.FragmentDelay = fragDelay
		h.Sealer = sealer
		h.Router = router
		h.Config = svcCfg
		h.LocalPort = localPort
		h.ReapAfter = reapAfter
		h.Principals = principals
		return h
	}

	// Each endpoint runs until the shared context is cancelled. The first one
	// to fail cancels the other, so a server that cannot bind its port stops
	// the whole thing rather than leaving a half-started backend that answers
	// some of the client's calls and not others.
	ctx, cancel := context.WithCancel(ctx)
	defer cancel()

	authCodec := newCodec()
	authSrv := &gateway.Server{
		Name:    "auth",
		Codec:   authCodec,
		Capture: capAuth,
		Handler: newHandshake(authCodec, uint16(authPortNum)),
		Log:     log,
	}

	rdvCodec := newCodec()
	*rdvHandshake = newHandshake(rdvCodec, uint16(rdvPortNum))

	// Session cleanup hangs off the secure endpoint only. Sessions are created
	// and lived on this endpoint; the auth endpoint's connections are used for
	// a login and then abandoned as a matter of course, so a principal
	// vanishing from *that* registry says nothing about whether their game --
	// and the session it hosts -- is still alive on this one. Both endpoints
	// still sweep their own silent connections; only this one tells the
	// session layer about it.
	(*rdvHandshake).OnPrincipalGone = principalGone

	// Presence hangs off the secure endpoint for the same reason, and it is the
	// stronger reason of the two here: this is the connection a console holds
	// for as long as it is playing, where an auth connection is opened for a
	// login and abandoned, so only this one answers "is that console still
	// there". Recording auth presence as well would keep the telemetry
	// pseudo-user's comings and goings in the table and say nothing about any
	// player.
	(*rdvHandshake).OnPresence = recordPresence
	(*rdvHandshake).OnPresenceGone = clearPresence
	rdvSrv := &gateway.Server{
		Name:    "rdv",
		Codec:   rdvCodec,
		Capture: capRDV,
		Handler: *rdvHandshake,
		Log:     log,
	}
	*rdvResponder = rdvSrv

	endpoints := []struct {
		name string
		run  func() error
	}{
		{"auth", func() error { return authSrv.ListenAndServe(ctx, fmt.Sprintf(":%d", authPortNum)) }},
		{"rdv", func() error { return rdvSrv.ListenAndServe(ctx, fmt.Sprintf(":%d", rdvPortNum)) }},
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

// readPrivacy reads the privacy statement the registration screen shows.
//
// A missing file is not an error: most servers will publish nothing, and the
// service falls back to one line saying so. A file that exists and cannot be
// read is an error, because somebody put it there to be shown and quietly
// showing the fallback instead would hide that.
// wireNews decides where the published items come from and says so in the log.
//
// A missing file publishes nothing and says so. A file that exists but cannot
// be read at startup is a hard error rather than a quiet fallback: somebody
// wrote a news file and meant it, and starting up publishing something else
// would hide that. Once running, the same file going bad is *not* fatal -- see
// NewsFile.Items, which keeps serving the last good copy, because by then the
// alternative is the news vanishing mid-session.
func wireNews(log *slog.Logger, news *services.News, path string) error {
	if _, err := os.Stat(path); errors.Is(err, fs.ErrNotExist) {
		// No file is a legitimate answer -- it publishes nothing -- and it is
		// not the same as an empty item. A count of zero is safe because
		// nothing walks it; a zero-length title is read by something that
		// expects to make progress, which is what crashed the console on 0x1D.
		news.Source = services.FixedNews(nil)
		log.Info("no news is published, because there is no news file",
			"path", path, "note", "write that file to publish some; it is re-read without a restart")
		return nil
	} else if err != nil {
		return fmt.Errorf("reading the news file at %s: %w", path, err)
	}

	file := &services.NewsFile{Path: path}
	items, notes := file.Items()
	if len(items) == 0 {
		return fmt.Errorf("the news file at %s published nothing: %s",
			path, strings.Join(notes, "; "))
	}
	news.Source = file
	for _, note := range notes {
		log.Info("news file", "note", note)
	}
	log.Info("news published from a file", "path", path, "items", len(items),
		"first", items[0].Title,
		"note", "edit the file and the change is served without a restart; every screen shows every item, in this order")
	return nil
}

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
