// Package web owns the HTTP port.
//
// The client reaches more than one service over plain HTTP on the same host and
// port: the online configuration bootstrap, and the REST API the Uplay browser
// overlay talks to. Neither carries a port of its own -- the Uplay URLs we
// advertise are bare "http://<addr>/..." -- so both have to share one listener,
// and something has to own it.
//
// That owner is here rather than in either service, so that neither has to know
// the other exists. Services register their routes on the mux and stay ignorant
// of the lifecycle.
package web

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"net"
	"net/http"
	"time"
)

// Server is the shared HTTP listener.
type Server struct {
	mux *http.ServeMux
	log *slog.Logger
}

// New builds a Server with nothing mounted but the catch-all.
func New(log *slog.Logger) *Server {
	if log == nil {
		log = slog.Default()
	}
	s := &Server{mux: http.NewServeMux(), log: log}
	s.mux.HandleFunc("/", s.handleNotFound)
	return s
}

// Mux returns the mux services register their routes on.
func (s *Server) Mux() *http.ServeMux { return s.mux }

func (s *Server) handleNotFound(w http.ResponseWriter, r *http.Request) {
	// Log these loudly: an unexpected request is usually the client asking for
	// a service we have not implemented yet, which is exactly what we want to
	// find out about. For the Uplay surface in particular this is the primary
	// feedback signal -- each line is a URI template we routed wrong or have
	// not written yet.
	s.log.WarnContext(r.Context(), "unhandled request", "remote", r.RemoteAddr, "method", r.Method, "uri", r.RequestURI)
	w.Header().Set("Content-Length", "0")
	w.WriteHeader(http.StatusNotFound)
}

// shutdownGrace bounds how long a graceful shutdown waits for in-flight
// requests. Every response served here is small and computed locally, so
// anything still running after this is stuck rather than busy.
const shutdownGrace = 5 * time.Second

// Serve listens on addr and serves until ctx is cancelled or the listener fails.
func (s *Server) Serve(ctx context.Context, addr string) error {
	ln, err := net.Listen("tcp", addr)
	if err != nil {
		return fmt.Errorf("listen %s: %w", addr, err)
	}
	return s.ServeListener(ctx, ln)
}

// ServeListener serves on an existing listener until ctx is cancelled.
//
// Cancellation returns nil: being asked to stop is not a failure. The bootstrap
// is the client's first contact with us, so a request in flight when we stop is
// worth finishing rather than cutting off.
func (s *Server) ServeListener(ctx context.Context, ln net.Listener) error {
	srv := &http.Server{
		Handler: s.mux,
		// The client opens a connection per request and can be slow to send it.
		ReadHeaderTimeout: 30 * time.Second,
		IdleTimeout:       60 * time.Second,

		// Give handlers the server's context, so a request that outlives the
		// shutdown can tell that it has.
		BaseContext: func(net.Listener) context.Context { return ctx },
	}

	s.log.InfoContext(ctx, "http service listening", "addr", ln.Addr().String())

	idle := make(chan struct{})
	go func() {
		defer close(idle)
		<-ctx.Done()

		// A fresh context: the one that just expired cannot bound the wait.
		grace, cancel := context.WithTimeout(context.WithoutCancel(ctx), shutdownGrace)
		defer cancel()
		if err := srv.Shutdown(grace); err != nil {
			s.log.Warn("http service did not shut down cleanly", "err", err)
		}
	}()

	err := srv.Serve(ln)
	if errors.Is(err, http.ErrServerClosed) {
		<-idle
		s.log.Info("http service stopped")
		return nil
	}
	return err
}
