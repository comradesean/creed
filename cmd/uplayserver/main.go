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
	"encoding/base64"
	"encoding/hex"
	"time"

	"context"
	"flag"
	"fmt"
	"github.com/comradesean/acb-server/internal/npticket"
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
	EnvUplayCredEdits  = "ACB_UPLAY_ALLOW_CREDENTIAL_EDITS"
	EnvUplayPatchVars  = "ACB_UPLAY_PATCH_VARS"
	EnvUplayPage       = "ACB_UPLAY_PAGE"
	EnvUplayPageAssets = "ACB_UPLAY_PAGE_ASSETS"
	EnvDB              = "ACB_DB"
)

// ACB_UPLAY_REQUIRE_SESSION belongs to the same family but its name is
// declared in internal/store, as store.EnvUplayRequireSession: the condition
// it governs is applied inside UplaySessionPrincipal, and the log line that
// names the setting is written there rather than here.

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
	requireSession, ok := playerstore.ParseUplayPresenceMode(envLookup(playerstore.EnvUplayRequireSession))
	if !ok {
		return fmt.Errorf("%s: %q is not off, log or enforce", playerstore.EnvUplayRequireSession,
			envLookup(playerstore.EnvUplayRequireSession))
	}
	// Whether the signature on the ticket a console presents for its online
	// config is checked, and against whose key. This is the more consequential
	// of the two places a ticket is trusted: the answer here is an Uplay
	// session token, so an accepted forgery buys another player's overlay
	// session outright.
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

	uplayPage := envLookup(EnvUplayPage)
	uplayArt := envLookup(EnvUplayPageAssets)

	addr, err := envflag.ResolveAdvertise(*advertise, EnvAdvertise, envValues, *envPath, log)
	if err != nil {
		return err
	}

	// The game server's auth port. Only worth resolving from .env/environment
	// when it was not typed explicitly, same precedence as the advertise
	// address. The default is right for the common one-host setup, so the log
	// line below mostly confirms that.
	authPort, authPortSource, err := envflag.ResolvePort("game-auth-port", *gameAuthPort, EnvGameAuthPort, envValues, *envPath)
	if err != nil {
		return err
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

		// The fourth condition a session token is admitted on: that the game
		// server has lately heard from the console the token was minted for.
		// The two processes never speak, so the game server writes presence
		// into this same file (see internal/store's presence table) and this
		// one reads it. Under the default it refuses nobody and only reports
		// what it would have refused, which is how the unmeasured question --
		// does a console keep its connection alive while the overlay is on
		// screen -- gets answered without stranding a player.
		db.RequireUplaySessionPresence(requireSession, log)
		switch requireSession {
		case playerstore.UplayPresenceEnforce:
			log.Info("uplay session tokens will be refused unless the console is connected",
				"setting", playerstore.EnvUplayRequireSession, "mode", requireSession.String(),
				"grace", playerstore.UplayPresenceGrace,
				"note", "a token whose console the game server has not heard from within the grace names nobody, exactly as an expired one does")
		case playerstore.UplayPresenceLog:
			log.Info("uplay session tokens from a console that is not connected will be reported, not refused",
				"setting", playerstore.EnvUplayRequireSession, "mode", requireSession.String(),
				"grace", playerstore.UplayPresenceGrace,
				"enforce", fmt.Sprintf("set %s=enforce", playerstore.EnvUplayRequireSession))
		}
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
		Advertise:     addr,
		AuthPort:      uint16(authPort),
		Probe:         uplayProbe,
		IdentifyUplay: identifyUplay(db, tickets, log),
	}, log).Mount(httpSrv.Mux())
	uplay.New(uplay.Config{
		Catalog:              rewardCatalog,
		Store:                db,
		Probe:                uplayProbe,
		AllowCredentialEdits: allowCredentialEdits(envLookup, log),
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

// identifyUplay turns the PSN ticket a console presents with its online config
// request into a session token naming that player.
//
// This is the only moment the overlay's identity can be established. The
// overlay itself never says who it is -- it sends a compile-time literal where
// a player id belongs -- but the configuration it reads comes from here, and
// the base URL in it is carried onto every request it makes.
//
// **How far the ticket is proof depends on the operator.** Under RPCS3 it is
// issued by RPCN, which signs with a key it publishes, so tickets is able to
// check it -- and under npticket.ModeEnforce a ticket that does not check out
// names nobody. Left at the default, off, nothing is checked and reading a
// name out of the ticket is exactly as trustworthy as reading the name a
// client types into Login, which is what the RMC side already does. See
// docs/accounts.md.
//
// This is the one worth enforcing first. The RMC side merely records an
// identifier; this side mints the session token the overlay carries on every
// request, so a forged ticket accepted here is another player's overlay
// session.
//
// What it must never do is *create* an account. AccountFor allocates a
// principal on first sight, and this runs behind an unauthenticated HTTP GET:
// wiring creation here would let anybody who can reach this server mint
// principals at will. Lookups only.
func identifyUplay(db *playerstore.Store, tickets *npticket.Verifier, log *slog.Logger) func(context.Context, string) (string, bool) {
	if db == nil {
		return nil
	}
	return func(ctx context.Context, psnTicket string) (string, bool) {
		if psnTicket == "" {
			return "", false
		}

		raw, err := decodeTicket(psnTicket)
		if err != nil {
			log.WarnContext(ctx, "an online config request carried an undecodable ticket", "err", err)
			return "", false
		}
		ticket, err := npticket.Parse(raw)
		if err != nil {
			log.WarnContext(ctx, "an online config request carried an unparseable ticket", "err", err)
			return "", false
		}

		if _, admit := tickets.Admit(log, ticket, "request", "online config"); !admit {
			return "", false
		}

		// Everything the ticket says about itself is checked too: a garbage
		// ticket must not resolve to a real account even where the signature
		// is not being checked.
		switch {
		case ticket.ServiceID != "" && !strings.HasPrefix(ticket.ServiceID, "UP0001-BLUS30537"):
			log.WarnContext(ctx, "ticket names another title", "serviceID", ticket.ServiceID)
			return "", false
		case ticket.Expired(time.Now()):
			log.WarnContext(ctx, "ticket has expired", "expires", ticket.ExpiresAt)
			return "", false
		case ticket.Status != 0:
			log.WarnContext(ctx, "ticket reports an unhealthy account", "status", ticket.Status)
			return "", false
		}

		// Prefer the numeric account identifier: it survives a change of
		// online ID, where the name does not.
		account, found, err := db.AccountByNPAccount(ctx, ticket.AccountID)
		if err != nil {
			log.ErrorContext(ctx, "looking up a player by network account failed", "err", err)
			return "", false
		}
		if !found {
			if account, found, err = db.AccountByOnlineID(ctx, ticket.OnlineID); err != nil {
				log.ErrorContext(ctx, "looking up a player by online ID failed", "err", err)
				return "", false
			}
		}
		if !found {
			// Ordinary on a first boot: the console fetches its configuration
			// before it has ever logged in, so there is no account yet. The
			// overlay launches later, after a login, and by then there is.
			log.InfoContext(ctx, "no account yet for the console asking for configuration",
				"npAccountID", ticket.AccountID)
			return "", false
		}

		token, err := db.MintUplaySession(ctx, account.Principal, time.Now().Unix())
		if err != nil {
			log.ErrorContext(ctx, "minting an Uplay session failed",
				"principal", account.Principal, "err", err)
			return "", false
		}
		log.InfoContext(ctx, "uplay session minted",
			"principal", account.Principal, "player", account.OnlineID,
			"session", playerstore.UplaySessionID(token),
			"note", "the overlay this console launches will carry it on every request")
		return token, true
	}
}

// decodeTicket accepts the encodings the ticket may arrive in on a query
// string. Base64 is what the client sends; hex and raw are accepted so a
// hand-made request while testing does not need to guess.
func decodeTicket(v string) ([]byte, error) {
	if raw, err := base64.StdEncoding.DecodeString(v); err == nil && len(raw) > 8 {
		return raw, nil
	}
	if raw, err := base64.URLEncoding.DecodeString(v); err == nil && len(raw) > 8 {
		return raw, nil
	}
	if raw, err := hex.DecodeString(v); err == nil && len(raw) > 8 {
		return raw, nil
	}
	return nil, fmt.Errorf("not base64 or hex (%d characters)", len(v))
}

// allowCredentialEdits reads the setting that lets the overlay change the
// Ubisoft password and e-mail.
//
// Off unless explicitly asked for. Identity on the Uplay REST surface is a
// bearer token in a URL, and the overlay cannot supply a current password to
// re-authenticate against, so a credential edit is account takeover for
// whoever holds a token. Everything else the surface exposes is bounded
// damage; this is not.
func allowCredentialEdits(envLookup func(string) string, log *slog.Logger) bool {
	switch strings.ToLower(strings.TrimSpace(envLookup(EnvUplayCredEdits))) {
	case "on", "1", "true", "yes":
		log.Warn("the overlay may change the Ubisoft password and e-mail",
			"setting", EnvUplayCredEdits,
			"note", "identity here is a bearer token in a URL and the client cannot re-authenticate, so anyone holding one can take the account")
		return true
	default:
		return false
	}
}
