package uplay

import (
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"testing"
)

// A path that escapes the content prefix must be refused. This handler joins
// the request path onto a directory and, when fetching is on, onto a URL as
// well, so a traversal here would read arbitrary files and mirror arbitrary
// URLs into the tree.
func TestContentPathRefusesEscapes(t *testing.T) {
	bad := []string{
		"/u/Uplay/../../etc/passwd",
		"/u/Uplay/Packages/../../../../etc/passwd",
		"/u/Uplay/",
		"/somewhere/else",
		// Refused even though it would have resolved to somewhere harmless.
		// The overlay never sends one, so accepting it only widens what the
		// handler can be talked into.
		"/u/Uplay/Packages/../Games/x.png",
	}
	for _, p := range bad {
		if rel, ok := contentPath(p); ok {
			t.Errorf("contentPath(%q) = %q, accepted; want refused", p, rel)
		}
	}

	good := map[string]string{
		"/u/Uplay/Packages/1.0.1/Main.pkg":     "Packages/1.0.1/Main.pkg",
		"/u/Uplay/Packages/1.0.1/Main.pkz.cpf": "Packages/1.0.1/Main.pkz.cpf",
		"/u/Uplay/Games/ACB/rewards/r1.jpg":    "Games/ACB/rewards/r1.jpg",
	}
	for p, want := range good {
		rel, ok := contentPath(p)
		if !ok {
			t.Errorf("contentPath(%q) refused; want %q", p, want)
			continue
		}
		if rel != want {
			t.Errorf("contentPath(%q) = %q, want %q", p, rel, want)
		}
	}
}

// A mirrored file is served without reaching upstream. Once the overlay's
// package is on disk the server must not depend on someone else's CDN.
func TestMirroredContentIsServedLocally(t *testing.T) {
	dir := t.TempDir()
	want := []byte("<Packages/>")
	if err := writeMirror(filepath.Join(dir, "Packages/1.0.1/Main.pkg"), want); err != nil {
		t.Fatal(err)
	}

	// An upstream that fails the test if it is consulted.
	upstream := httptest.NewServer(http.HandlerFunc(func(http.ResponseWriter, *http.Request) {
		t.Error("went upstream for a file that is mirrored")
	}))
	defer upstream.Close()

	mux := http.NewServeMux()
	NewContent(dir, upstream.URL, discardLogger()).Mount(mux)

	rec := httptest.NewRecorder()
	mux.ServeHTTP(rec, httptest.NewRequest(http.MethodGet, ContentPrefix+"Packages/1.0.1/Main.pkg", nil))

	if rec.Code != http.StatusOK {
		t.Fatalf("status = %d, want 200", rec.Code)
	}
	if rec.Body.String() != string(want) {
		t.Errorf("body = %q, want %q", rec.Body.String(), want)
	}
}

// A file fetched from upstream is written to the mirror, so the next run works
// without the network.
func TestFetchedContentIsMirrored(t *testing.T) {
	dir := t.TempDir()
	want := []byte("payload")

	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/Packages/1.0.1/Main.pkz.cpf" {
			t.Errorf("upstream asked for %q", r.URL.Path)
		}
		w.Write(want)
	}))
	defer upstream.Close()

	mux := http.NewServeMux()
	NewContent(dir, upstream.URL, discardLogger()).Mount(mux)

	rec := httptest.NewRecorder()
	mux.ServeHTTP(rec, httptest.NewRequest(http.MethodGet, ContentPrefix+"Packages/1.0.1/Main.pkz.cpf", nil))

	if rec.Code != http.StatusOK {
		t.Fatalf("status = %d, want 200", rec.Code)
	}
	got, err := os.ReadFile(filepath.Join(dir, "Packages", "1.0.1", "Main.pkz.cpf"))
	if err != nil {
		t.Fatalf("the fetched file was not mirrored: %v", err)
	}
	if string(got) != string(want) {
		t.Errorf("mirrored %q, want %q", got, want)
	}
}

// With fetching disabled the server must not reach the network at all.
func TestUpstreamCanBeDisabled(t *testing.T) {
	mux := http.NewServeMux()
	NewContent(t.TempDir(), "", discardLogger()).Mount(mux)

	rec := httptest.NewRecorder()
	mux.ServeHTTP(rec, httptest.NewRequest(http.MethodGet, ContentPrefix+"Packages/1.0.1/Main.pkg", nil))

	if rec.Code != http.StatusNotFound {
		t.Errorf("status = %d, want %d", rec.Code, http.StatusNotFound)
	}
}
