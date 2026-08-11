// Command acbserver runs the Assassin's Creed Brotherhood backend.
package main

import (
	"errors"
	"flag"
	"fmt"
	"log/slog"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"time"

	"github.com/comradesean/acb-server/internal/gateway"
	"github.com/comradesean/acb-server/internal/onlineconfig"
	"github.com/comradesean/acb-server/internal/prudp"
)

// accessKey is the Quazal access key for this title, recovered from the game
// binaries as the -rvkey argument. It seeds the packet checksum.
const accessKey = "HgBfd54p"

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
		rc4Key    = flag.String("rc4-key", "CD&ML", "RC4 key for secure-stream payloads (unconfirmed for PS3)")
		verbose   = flag.Bool("v", false, "verbose logging")
	)
	flag.Parse()

	level := slog.LevelInfo
	if *verbose {
		level = slog.LevelDebug
	}
	log := slog.New(slog.NewTextHandler(os.Stderr, &slog.HandlerOptions{Level: level}))
	slog.SetDefault(log)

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

	// Capture is what makes the first run useful: the byte order and the
	// payload key are still unconfirmed for the PS3 build, and the client's
	// opening SYN settles both.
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

	authCodec := newCodec()
	auth := &gateway.Server{
		Name:    "auth",
		Codec:   authCodec,
		Capture: capAuth,
		Handler: gateway.NewHandshake(authCodec, log),
		Log:     log,
	}
	go func() { errs <- auth.ListenAndServe(fmt.Sprintf(":%d", *authPort)) }()

	rdvCodec := newCodec()
	rdv := &gateway.Server{
		Name:    "rdv",
		Codec:   rdvCodec,
		Capture: capRDV,
		Handler: gateway.NewHandshake(rdvCodec, log),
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
