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

	// Vars, when set, are written into the package's config.xml as it is
	// served, and the package is told to read its settings from there rather
	// than from the host. See patch.go for why that is necessary.
	Vars *PatchVars

	// Page, when set, is a .feu substituted for the overlay's start page as
	// the archive goes out. See page.go.
	Page []byte

	// PageAssets are added to the package under Main/, so that a substituted
	// page finds the art it refers to.
	PageAssets map[string][]byte

	log    *slog.Logger
	client *http.Client

	// patchedSize is the compressed length of the patched payload, and
	// pageSize the length of a substituted page, so the manifest can declare
	// them. Written once and read thereafter.
	patchedSize int
	pageSize    int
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
		body = c.transform(r.Context(), rel, body)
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

	body = c.transform(r.Context(), rel, body)
	c.log.InfoContext(r.Context(), "uplay content served", "path", rel, "bytes", len(body), "from", "upstream")
	c.write(w, r, rel, body)
}

// transform applies the config patch to the two files it affects.
//
// The mirror on disk is never rewritten. Patching on the way out keeps the
// originals pristine, lets the values follow the advertised address, and makes
// the whole experiment reversible by restarting without the flag.
func (c *Content) transform(ctx context.Context, rel string, body []byte) []byte {
	if c.Vars == nil && c.Page == nil {
		return body
	}

	switch {
	case strings.HasSuffix(rel, ".pkz.cpf"):
		if c.Page != nil {
			// Patch the settings first when both are asked for. The page needs
			// somewhere to send its requests as much as it needs to render.
			base := body
			if c.Vars != nil {
				if p, err := patchPackage(body, *c.Vars); err == nil {
					base = p
				} else {
					c.log.WarnContext(ctx, "patching settings alongside the page swap failed", "err", err)
				}
			}
			out, err := substitutePage(base, c.Page, c.PageAssets)
			if err != nil {
				c.log.ErrorContext(ctx, "substituting the uplay start page failed; serving the package unchanged",
					"path", rel, "err", err)
				return body
			}
			c.patchedSize, c.pageSize = len(out), len(c.Page)
			c.log.InfoContext(ctx, "uplay start page substituted",
				"path", rel, "entry", MainPageEntry, "pageBytes", len(c.Page),
				"archiveWas", len(body), "archiveNow", len(out))
			return out
		}
		patched, err := patchPackage(body, *c.Vars)
		if err != nil {
			c.log.ErrorContext(ctx, "patching the uplay package failed; serving it unchanged",
				"path", rel, "err", err)
			return body
		}
		c.patchedSize = len(patched)
		c.log.InfoContext(ctx, "uplay package patched",
			"path", rel, "was", len(body), "now", len(patched),
			"note", "config.xml now supplies the settings the host bridge does not")
		return patched

	case strings.HasSuffix(rel, ".pkg"):
		// The manifest declares the compressed size, which recompression
		// changes. It is requested before the payload, so the size is not known
		// yet on the first run; patch the payload first by doing the work here
		// too rather than serving a stale number.
		if c.patchedSize == 0 {
			if payload, err := c.load(ctx, strings.TrimSuffix(rel, ".pkg")+".pkz.cpf"); err == nil {
				if c.Page != nil {
					base := payload
					if c.Vars != nil {
						if p, err := patchPackage(payload, *c.Vars); err == nil {
							base = p
						}
					}
					if out, err := substitutePage(base, c.Page, c.PageAssets); err == nil {
						c.patchedSize, c.pageSize = len(out), len(c.Page)
					}
				} else if patched, err := patchPackage(payload, *c.Vars); err == nil {
					c.patchedSize = len(patched)
				}
			}
		}
		if c.patchedSize == 0 {
			return body
		}
		if c.pageSize != 0 {
			out := retitleManifest(body, c.patchedSize, c.pageSize)
			c.log.InfoContext(ctx, "uplay manifest retitled for the substituted page",
				"path", rel, "bigFileSize", c.patchedSize, "pageSize", c.pageSize)
			return out
		}
		out := patchManifest(body, c.patchedSize)
		c.log.InfoContext(ctx, "uplay manifest patched", "path", rel, "bigFileSize", c.patchedSize)
		return out
	}
	return body
}

// load reads a mirrored file, fetching it if necessary. It is the same path as
// serving one, without the response.
func (c *Content) load(ctx context.Context, rel string) ([]byte, error) {
	if body, err := os.ReadFile(filepath.Join(c.Dir, filepath.FromSlash(rel))); err == nil {
		return body, nil
	}
	if c.Upstream == "" {
		return nil, fmt.Errorf("uplay: %s is not mirrored", rel)
	}
	return c.fetch(ctx, rel)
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
