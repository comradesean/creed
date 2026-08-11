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

	"github.com/comradesean/acb-server/internal/onlineconfig"
)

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

	cfg := onlineconfig.Config{
		Advertise: addr,
		AuthPort:  uint16(*authPort),
	}

	log.Info("starting",
		"advertise", addr,
		"hint", "point onlineconfigservice.ubi.com at this address (RPCS3: Network > IP swap list)",
	)

	svc := onlineconfig.New(cfg, log)
	if err := svc.Serve(*httpAddr); err != nil && !errors.Is(err, http.ErrServerClosed) {
		return err
	}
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
