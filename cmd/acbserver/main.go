// Command acbserver runs the Assassin's Creed Brotherhood backend.
package main

import (
	"errors"
	"flag"
	"fmt"
	"io"
	"log/slog"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"time"

	"github.com/comradesean/acb-server/internal/auth"
	"github.com/comradesean/acb-server/internal/gateway"
	"github.com/comradesean/acb-server/internal/onlineconfig"
	"github.com/comradesean/acb-server/internal/prudp"
	"github.com/comradesean/acb-server/internal/rmc"
	"github.com/comradesean/acb-server/internal/services"
)

// accessKey is the Quazal access key for this title, recovered from the game
// binaries as the -rvkey argument. It seeds the packet checksum.
const accessKey = "HgBfd54p"

// serverPID is the principal ID representing the secure server. Clients quote
// it when asking for a ticket to reach us.
const serverPID = 0x1000

func main() {
	if err := run(); err != nil {
		slog.Error("fatal", "err", err)
		os.Exit(1)
	}
}

func run() error {
	var (
		advertise = flag.String("advertise", "", "address to advertise to clients (defaults to the primary local IP)")
		httpAddr  = flag.String("http", ":80", "listen address for the online config service")
		authPort  = flag.Uint("auth-port", 21030, "UDP port for the authentication server")
		rdvPort   = flag.Uint("rdv-port", 21031, "UDP port for the secure Rendez-Vous server")
		captureTo = flag.String("capture", "", "directory to record raw datagrams into")
		storeDir  = flag.String("store", "store", "directory holding persistent store items such as the settings archive")
		rc4Key    = flag.String("rc4-key", "CD&ML", "RC4 key for secure-stream payloads")
		logFile   = flag.String("log", "acbserver.log", "also write the log here; empty disables")
		fragDelay = flag.Duration("fragment-delay", 0, "pacing between fragments of a large response; zero uses the default")
		followUp  = flag.String("follow-up-reply", "pairs", "candidate response for protocol 0x53: pairs, echo, empty or none")
		statsTag  = flag.Uint("stats-tag", 0, "value heading each statistics container; zero uses the default. The client passes it to protocol 0x53, so changing it identifies what that call refers to")
		verbose   = flag.Bool("v", false, "verbose logging")
	)
	flag.Parse()

	level := slog.LevelInfo
	if *verbose {
		level = slog.LevelDebug
	}
	// Always keep a copy of the log on disk. Diagnosing a session means
	// correlating what the client sent with what we decided, and scrollback in
	// a console window is a poor place to keep the second half of that.
	var out io.Writer = os.Stderr
	if *logFile != "" {
		f, err := os.Create(*logFile)
		if err != nil {
			return fmt.Errorf("creating log file: %w", err)
		}
		defer f.Close()
		out = io.MultiWriter(os.Stderr, f)
	}

	log := slog.New(slog.NewTextHandler(out, &slog.HandlerOptions{Level: level}))
	slog.SetDefault(log)
	if *logFile != "" {
		log.Info("writing a copy of this log", "file", *logFile)
	}

	addr := *advertise
	if addr == "" {
		var err error
		if addr, err = primaryIP(); err != nil {
			return fmt.Errorf("determining advertise address: %w (pass -advertise)", err)
		}
		log.Info("auto-detected advertise address", "addr", addr)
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
		stamp := time.Now().Format("20060102-150405")

		var err error
		if capAuth, err = gateway.NewCapture(filepath.Join(*captureTo, stamp+"-auth.acbcap")); err != nil {
			return err
		}
		defer capAuth.Close()

		if capRDV, err = gateway.NewCapture(filepath.Join(*captureTo, stamp+"-rdv.acbcap")); err != nil {
			return err
		}
		defer capRDV.Close()

		log.Info("recording datagrams", "dir", *captureTo)
	}

	newCodec := func() *prudp.Codec {
		c := prudp.NewCodec(accessKey, []byte(*rc4Key))
		return c
	}

	errs := make(chan error, 3)

	// Both endpoints serve the same protocols. The client is handed from one to
	// the other during login, but which services it calls is up to it.
	accounts := services.NewAccounts()

	// The ticket body carries the session key from the authentication port to
	// the secure port, which have no shared state, so both must use the same
	// sealer.
	sealer, err := auth.NewSealer()
	if err != nil {
		return err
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
	router.Register((&services.UbiAccountManagement{}).Service())
	router.Register((&services.Localization{}).Service())
	router.Register(services.NewPrivileges().Service())
	router.Register((&services.News{}).Service())
	router.Register((&services.Messaging{}).Service())
	router.Register((&services.Friends{}).Service())
	router.Register(services.NewUplayWin().Service())
	router.Register((&services.UbiNews{}).Service())
	router.Register((&services.TrackingExt{}).Service())
	router.Register((&services.HermesPlayerStats{ContainerTag: uint32(*statsTag)}).Service())
	router.Register((&services.StatsFollowUp{Reply: *followUp}).Service())
	router.Register((&services.ContactsExtensions{}).Service())

	sessions := services.NewSessions()
	router.Register(services.NewGameSessionService(sessions, stations).Service())

	// Without a settings archive the client is handed empty settings and drops
	// back to the menu, so say so at startup rather than leaving it to be
	// diagnosed from a capture.
	if archives := store.Archives(); len(archives) > 0 {
		log.Info("settings archives available", "dir", store.Dir, "archives", archives)
	} else {
		log.Warn("no settings archive found; the client will not reach the lobby",
			"dir", store.Dir,
			"fix", "place a gamesettings_*.cxb there, or pass -store")
	}

	svcCfg := gateway.ServiceConfig{
		Advertise:  addr,
		SecurePort: uint16(*rdvPort),
		ServerPID:  serverPID,
	}

	newHandshake := func(c *prudp.Codec) *gateway.Handshake {
		h := gateway.NewHandshake(c, log)
		h.FragmentDelay = *fragDelay
		h.Sealer = sealer
		h.Router = router
		h.Config = svcCfg
		return h
	}

	authCodec := newCodec()
	auth := &gateway.Server{
		Name:    "auth",
		Codec:   authCodec,
		Capture: capAuth,
		Handler: newHandshake(authCodec),
		Log:     log,
	}
	go func() { errs <- auth.ListenAndServe(fmt.Sprintf(":%d", *authPort)) }()

	rdvCodec := newCodec()
	rdv := &gateway.Server{
		Name:    "rdv",
		Codec:   rdvCodec,
		Capture: capRDV,
		Handler: newHandshake(rdvCodec),
		Log:     log,
	}
	go func() { errs <- rdv.ListenAndServe(fmt.Sprintf(":%d", *rdvPort)) }()

	svc := onlineconfig.New(onlineconfig.Config{Advertise: addr, AuthPort: uint16(*authPort)}, log)
	go func() {
		err := svc.Serve(*httpAddr)
		if errors.Is(err, http.ErrServerClosed) {
			err = nil
		}
		errs <- err
	}()

	return <-errs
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
