package web

import (
	"bytes"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

// A panicking handler must not take the process down, and the failure must
// land in this package's own structured log rather than only in net/http's
// unformatted stderr recovery -- that log line is the only record an operator
// would have of what actually broke.
func TestRecoverLogsAndReturns500(t *testing.T) {
	var buf bytes.Buffer
	log := slog.New(slog.NewTextHandler(&buf, nil))

	s := New(log)
	s.mux.HandleFunc("/boom", func(http.ResponseWriter, *http.Request) {
		panic("simulated handler panic")
	})

	rec := httptest.NewRecorder()
	req := httptest.NewRequest(http.MethodGet, "/boom", nil)

	// If the panic escapes s.recover, this call itself panics and fails the
	// test instead of the assertions below ever running -- which is exactly
	// the property being tested.
	s.recover(s.mux).ServeHTTP(rec, req)

	if rec.Code != http.StatusInternalServerError {
		t.Errorf("status = %d, want %d", rec.Code, http.StatusInternalServerError)
	}

	logged := buf.String()
	if !strings.Contains(logged, "panic handling request") {
		t.Errorf("log output missing the panic record: %s", logged)
	}
	if !strings.Contains(logged, "simulated handler panic") {
		t.Errorf("log output missing the recovered value: %s", logged)
	}
}

// A request that never panics is unaffected by the wrapper.
func TestRecoverPassesThroughNormalRequests(t *testing.T) {
	log := slog.New(slog.NewTextHandler(&bytes.Buffer{}, nil))
	s := New(log)
	s.mux.HandleFunc("/ok", func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusTeapot)
	})

	rec := httptest.NewRecorder()
	req := httptest.NewRequest(http.MethodGet, "/ok", nil)
	s.recover(s.mux).ServeHTTP(rec, req)

	if rec.Code != http.StatusTeapot {
		t.Errorf("status = %d, want %d", rec.Code, http.StatusTeapot)
	}
}
