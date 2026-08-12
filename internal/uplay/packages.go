package uplay

import (
	"context"
	"fmt"
	"io"
	"log/slog"
	"net/http"
	"os"
	"path"
	"path/filepath"
	"strings"
	"time"
)

// ContentPrefix is where the overlay fetches its own user interface.
//
// The overlay ships only a bootstrap shell on disc -- splash, connecting,
// loading and the account-linking page. The store front end is downloaded:
// StartupPackage is "Main", so it asks for Main.pkg under the package base,
// reads the manifest, and fetches the BigFile the manifest names.
//
// This prefix, and the "Packages/1.0.1/" below it, are the paths the retail
// service handed out. Keeping them means a mirror taken from the original
// content host drops straight in.
const ContentPrefix = "/u/Uplay/"

// DefaultUpstream is where the retail content still lives.
//
// Ubisoft's CDN outlived the game services and continues to serve the console
// overlay's packages. Fetching through to it is a convenience for the first
// run; the files are cached on disk afterwards so that the overlay keeps
// working when that stops being true, which it eventually will.
const DefaultUpstream = "http://static8.cdn.ubi.com/u/Uplay/"

// maxContentBytes bounds a fetched file. The largest thing the overlay asks
// for is a few megabytes of packed user interface.
const maxContentBytes = 64 << 20

// Content serves the overlay's packages and artwork.
type Content struct {
	// Dir is the local mirror. Files are served from here when present.
	Dir string

	// Upstream is fetched from when a file is not mirrored, and the result is
	// written into Dir. Empty disables fetching, which is the right setting
	// for a server that must not reach the internet.
	Upstream string

	log    *slog.Logger
	client *http.Client
}

// NewContent builds the content server.
func NewContent(dir, upstream string, log *slog.Logger) *Content {
	if log == nil {
		log = slog.Default()
	}
	return &Content{
		Dir:      dir,
		Upstream: upstream,
		log:      log,
		client:   &http.Client{Timeout: 60 * time.Second},
	}
}

// Mount registers the content routes.
func (c *Content) Mount(mux *http.ServeMux) {
	mux.HandleFunc("GET "+ContentPrefix, c.handle)
}

func (c *Content) handle(w http.ResponseWriter, r *http.Request) {
	rel, ok := contentPath(r.URL.Path)
	if !ok {
		c.log.WarnContext(r.Context(), "rejected a uplay content path", "uri", r.RequestURI)
		http.Error(w, "", http.StatusBadRequest)
		return
	}

	// A service call that lands here is a service call whose base URL was
	// empty: the Flash layer resolved a relative URL against wherever it was
	// loaded from, which is this tree. Say so, and do not go upstream -- the
	// content host has no idea what this is either, and fetching would bury
	// the finding in a failed request.
	if looksLikeServiceCall(rel) {
		c.log.WarnContext(r.Context(), "a uplay service call arrived on the content path",
			"path", rel, "uri", r.RequestURI,
			"note", "the web service base URL was empty, so the client resolved a relative URL against the package base")
		http.Error(w, "", http.StatusNotFound)
		return
	}

	local := filepath.Join(c.Dir, filepath.FromSlash(rel))
	if body, err := os.ReadFile(local); err == nil {
		c.log.InfoContext(r.Context(), "uplay content served", "path", rel, "bytes", len(body), "from", "mirror")
		c.write(w, r, rel, body)
		return
	}

	if c.Upstream == "" {
		c.log.WarnContext(r.Context(), "uplay content is not mirrored and fetching is disabled",
			"path", rel, "dir", c.Dir,
			"fix", "mirror the file or pass -uplay-upstream")
		http.Error(w, "", http.StatusNotFound)
		return
	}

	body, err := c.fetch(r.Context(), rel)
	if err != nil {
		c.log.ErrorContext(r.Context(), "fetching uplay content failed",
			"path", rel, "upstream", c.Upstream, "err", err)
		http.Error(w, "", http.StatusNotFound)
		return
	}

	// Cache before serving. The overlay retries, and a file that had to be
	// fetched once should not have to be fetched again -- least of all when
	// the point of mirroring is to stop depending on someone else's CDN.
	if err := writeMirror(local, body); err != nil {
		c.log.WarnContext(r.Context(), "could not mirror uplay content", "path", rel, "err", err)
	}

	c.log.InfoContext(r.Context(), "uplay content served", "path", rel, "bytes", len(body), "from", "upstream")
	c.write(w, r, rel, body)
}

func (c *Content) write(w http.ResponseWriter, r *http.Request, rel string, body []byte) {
	h := w.Header()
	h.Set("Content-Type", contentType(rel))
	h.Set("Content-Length", fmt.Sprint(len(body)))
	w.WriteHeader(http.StatusOK)
	if _, err := w.Write(body); err != nil {
		c.log.WarnContext(r.Context(), "writing uplay content failed", "path", rel, "err", err)
	}
}

func (c *Content) fetch(ctx context.Context, rel string) ([]byte, error) {
	url := strings.TrimSuffix(c.Upstream, "/") + "/" + rel

	req, err := http.NewRequestWithContext(ctx, http.MethodGet, url, nil)
	if err != nil {
		return nil, err
	}
	resp, err := c.client.Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()

	if resp.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("%s: %s", url, resp.Status)
	}
	return io.ReadAll(io.LimitReader(resp.Body, maxContentBytes))
}

// contentPath turns a request path into a clean relative path under the
// content prefix, refusing anything that escapes it.
func contentPath(p string) (string, bool) {
	rel := strings.TrimPrefix(p, ContentPrefix)
	if rel == "" || rel == p {
		return "", false
	}

	// Refuse any traversal outright rather than resolving it. Cleaning would
	// silently rewrite "../../etc/passwd" to "etc/passwd" and serve that,
	// which stays inside the mirror but answers a question nobody asked -- and
	// with fetching on it would put the result into the tree under a name the
	// overlay never requested. The overlay only ever asks for literal paths.
	for _, seg := range strings.Split(rel, "/") {
		if seg == ".." {
			return "", false
		}
	}

	rel = path.Clean("/" + rel)[1:]
	if rel == "" || rel == "." {
		return "", false
	}
	return rel, true
}

// looksLikeServiceCall reports whether a content path is really a profile
// services request that lost its host.
//
// The markers are the ones the client's own URL template is built from: the
// XML/ format segment it appends to the web service base, and the variable
// token it substitutes into the path.
func looksLikeServiceCall(rel string) bool {
	return strings.Contains(rel, "XML/") || strings.Contains(rel, "UplayUserId")
}

func writeMirror(local string, body []byte) error {
	if err := os.MkdirAll(filepath.Dir(local), 0o755); err != nil {
		return err
	}
	return os.WriteFile(local, body, 0o644)
}

// contentType labels the handful of kinds the overlay fetches. The manifest is
// XML and everything else is opaque to us.
func contentType(rel string) string {
	switch strings.ToLower(path.Ext(rel)) {
	case ".xml", ".pkg":
		return "text/xml; charset=utf-8"
	case ".jpg", ".jpeg":
		return "image/jpeg"
	case ".png":
		return "image/png"
	default:
		return "application/octet-stream"
	}
}
