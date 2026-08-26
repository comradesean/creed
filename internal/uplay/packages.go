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
	"regexp"
	"strings"
	"sync"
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

	// cached is the rewritten payload, built once so that the manifest can
	// declare the length of exactly the bytes that will be served.
	mu     sync.Mutex
	cached []byte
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
		c.log.WarnContext(r.Context(), "rejected a uplay content path", "uri", redactSession(r.RequestURI))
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
			"path", rel, "uri", redactSession(r.RequestURI),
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
			"fix", "mirror the file or set ACB_UPLAY_UPSTREAM")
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

// transform rewrites the files served copies of which differ from the mirror:
// the package, its manifest, and the locale table.
//
// The mirror on disk is never touched. Rewriting on the way out keeps the
// originals pristine, lets the values follow the advertised address, and makes
// the whole thing revert by restarting without the flags.
//
// The manifest declares the payload's compressed length, so the two must agree.
// They are made to agree by construction: the payload is built once, cached,
// and the manifest reports the length of exactly those bytes. Computing it
// twice is how they came to disagree once already -- the transform is not
// cheap, and it was not even deterministic.
func (c *Content) transform(ctx context.Context, rel string, body []byte) []byte {
	// The locale table is rewritten whether or not the package is, because it
	// is not part of the package and does not depend on any of its settings.
	if isLocaleTable(rel) {
		return c.retextComingSoon(ctx, rel, body)
	}

	if c.Vars == nil && c.Page == nil {
		return body
	}

	switch {
	case strings.HasSuffix(rel, ".pkz.cpf"):
		out, err := c.payload(ctx, rel, body)
		if err != nil {
			c.log.ErrorContext(ctx, "rewriting the uplay package failed; serving it unchanged",
				"path", rel, "err", err)
			return body
		}
		return out

	case strings.HasSuffix(rel, ".pkg"):
		// The manifest is requested before the payload, so this builds the
		// payload early rather than declaring a length nobody has computed.
		sibling := strings.TrimSuffix(rel, ".pkg") + ".pkz.cpf"
		raw, err := c.load(ctx, sibling)
		if err != nil {
			c.log.ErrorContext(ctx, "cannot read the payload to size the manifest", "path", sibling, "err", err)
			return body
		}
		out, err := c.payload(ctx, sibling, raw)
		if err != nil {
			c.log.ErrorContext(ctx, "rewriting the uplay package failed; serving the manifest unchanged",
				"path", rel, "err", err)
			return body
		}

		if c.Page != nil {
			m := amendManifest(body, len(out), len(c.Page), c.PageAssets)
			c.log.InfoContext(ctx, "uplay manifest amended for the substituted page",
				"path", rel, "bigFileSize", len(out), "pageSize", len(c.Page),
				"assetsListed", len(c.PageAssets))
			return m
		}
		m := patchManifest(body, len(out))
		c.log.InfoContext(ctx, "uplay manifest patched", "path", rel, "bigFileSize", len(out))
		return m
	}
	return body
}

// ComingSoonText replaces what Ubisoft wrote for a deactivated carousel panel.
//
// The Shop and Share panels ship deactivated, and the overlay captions a
// deactivated panel with the locale value `Carousel_comingsoon`. In the retail
// table that value is "Visit us at Uplay.com", which is an instruction the
// player cannot follow: there is no Uplay.com to visit, and the panels are not
// coming from anywhere. "Coming Soon" is what the panel means.
//
// Ubisoft evidently thought so too. The very next entry in the same file is
// `Carousel_comingsoon2`, reading exactly "Coming Soon" -- and nothing in
// Main.feu ever asks for it. The string was written and never wired up.
const ComingSoonText = "Coming Soon"

// comingSoonEntry matches the one entry to rewrite, anchored on the closing
// quote of the name so that `Carousel_comingsoon2` beside it is left alone.
var comingSoonEntry = regexp.MustCompile(`(name="Carousel_comingsoon"[^>]*\stext=")[^"]*(")`)

// isLocaleTable reports whether a path is one of the overlay's translation
// files. They live under UPlay10/Localized/ and are named for the locale.
func isLocaleTable(rel string) bool {
	return strings.Contains(rel, "UPlay10/Localized/") && strings.HasSuffix(rel, ".xml")
}

// retextComingSoon rewrites the deactivated-panel caption on the way out.
//
// The mirror on disk is left alone, for the reason the package rewrite is: the
// files under Dir are a cache of somebody else's data, they are re-fetched when
// absent, and an edit made in place is both invisible and impermanent.
//
// A table without the entry is served unchanged. That is not an error -- most
// locales are fetched and never read -- but it is logged, because the entry
// vanishing is also what a changed upstream would look like.
func (c *Content) retextComingSoon(ctx context.Context, rel string, body []byte) []byte {
	out := comingSoonEntry.ReplaceAll(body, []byte("${1}"+ComingSoonText+"${2}"))
	if len(out) == len(body) && string(out) == string(body) {
		c.log.InfoContext(ctx, "uplay locale table served unchanged",
			"path", rel, "note", "no Carousel_comingsoon entry to rewrite")
		return body
	}
	c.log.InfoContext(ctx, "uplay locale table recaptioned",
		"path", rel, "text", ComingSoonText,
		"note", "the retail string tells the player to visit a site that is gone")
	return out
}

// payload returns the rewritten package, building it once.
//
// Everything the overlay is given has to come from this one result, or the
// manifest and the archive can disagree.
func (c *Content) payload(ctx context.Context, rel string, body []byte) ([]byte, error) {
	c.mu.Lock()
	defer c.mu.Unlock()

	if c.cached != nil {
		return c.cached, nil
	}

	out := body
	if c.Vars != nil {
		patched, err := patchPackage(out, *c.Vars)
		if err != nil {
			return nil, fmt.Errorf("patching the settings: %w", err)
		}
		out = patched
		c.log.InfoContext(ctx, "uplay package patched",
			"path", rel, "was", len(body), "now", len(out),
			"note", "config.xml now supplies the settings the host bridge would otherwise provide")
	}

	// The page goes in after the settings: it needs somewhere to send its
	// requests as much as it needs to render.
	if c.Page != nil {
		swapped, err := substitutePage(out, c.Page, c.PageAssets)
		if err != nil {
			return nil, fmt.Errorf("substituting the start page: %w", err)
		}
		c.log.InfoContext(ctx, "uplay start page substituted",
			"path", rel, "entry", MainPageEntry, "pageBytes", len(c.Page),
			"assets", len(c.PageAssets), "archiveWas", len(out), "archiveNow", len(swapped))
		out = swapped
	}

	c.cached = out
	return out, nil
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
	//
	// A literal backslash is refused unconditionally, not just when it forms
	// "..\": below, filepath.FromSlash treats "\" as the separator on
	// Windows, so a path this check let through as one opaque segment (no "/"
	// in it) could still resolve outside c.Dir there. The check runs on every
	// platform regardless of which one is serving, since the request itself
	// carries no reliable signal of the host OS.
	if strings.ContainsRune(rel, '\\') {
		return "", false
	}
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
	if strings.Contains(rel, "XML/") || strings.Contains(rel, "UplayUserId") {
		return true
	}

	// A path still carrying a session token is never content, and must never be
	// fetched upstream: that would put a live credential in a GET line to
	// Ubisoft's CDN. Matched by the marked position rather than by shape --
	// a token and an account GUID are the same 32 characters, and content
	// paths are full of segments that would fail a loose test ("Packages",
	// "Games", "rewards" all contain an "s/").
	if token, _ := splitSessionToken("/" + strings.TrimPrefix(rel, "/")); token != "" {
		return true
	}
	return false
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
