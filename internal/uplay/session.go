package uplay

import (
	"context"
	"net/http"
	"strings"

	"github.com/comradesean/acb-server/internal/store"
)

// SessionPrefix is where a minted session token sits in the web service base
// URL this server hands the overlay. It must match
// onlineconfig.SessionPrefix.
//
// A path segment is the weakest carrier available and is used because it is
// the *only* one available: the client will not return a cookie, sets no
// headers of its own, and has no TLS. docs/accounts.md records what was tried,
// what a better carrier would be, and why each is blocked by the client rather
// than by this server.
const SessionPrefix = "/s/"

// sessionKey is the context key the stripped token travels under.
type sessionKey struct{}

// splitSessionToken lifts a session token out of a path and returns the path
// without it.
//
// The token is only ever taken from its own marked position, immediately after
// SessionPrefix. Position matters more than shape here: an account GUID is 32
// hex characters and matches a token's charset and length exactly, so a
// shape-only test would swallow the {userId} segment of every request that
// names a player explicitly. The marker is what tells the two apart.
//
// The value is still validated against its own shape before being returned. It
// arrives inside a URL from a client this server does not control, so it is
// hostile input: anything that is not exactly a token is dropped rather than
// carried forward as one.
func splitSessionToken(path string) (token, remainder string) {
	i := strings.Index(path, SessionPrefix)
	if i < 0 {
		return "", path
	}

	head, tail, found := strings.Cut(path[i+len(SessionPrefix):], "/")
	if !store.ValidUplaySessionToken(head) {
		return "", path
	}
	if !found {
		return head, path[:i]
	}
	return head, path[:i] + "/" + tail
}

// requestWithSession carries a validated token down to the handlers.
func requestWithSession(r *http.Request, token string) *http.Request {
	return r.WithContext(context.WithValue(r.Context(), sessionKey{}, token))
}

// sessionToken returns the token this request arrived with, if any.
//
// The path is the only carrier, and a cookie was ruled out rather than
// overlooked. The overlay's HTTP transport is **cellHttp**, the PS3 system
// library, and on PS3 cookies only work if the application initialises that
// subsystem: `cellHttpInitCookie`, the send and receive callbacks, the
// export/import pair. `UPlayBrowser.ppu.elf` references **none** of them,
// while explicitly setting the redirect, proxy, SSL, user-agent and version
// callbacks -- so it configures what it wants, and cookies are not in the list.
//
// Confirmed live on 2026-08-25 by serving the cookie alone: the overlay
// returned nothing and identified nobody. This is not an emulator gap -- a
// real console would behave the same way, because the application never turns
// cookies on.
func sessionToken(r *http.Request) (token, from string) {
	if token, _ := r.Context().Value(sessionKey{}).(string); token != "" {
		return token, "path"
	}
	return "", ""
}

// RedactSession removes a session token from a URI so it can be logged.
//
// Every log line that prints a request URI goes through this. A token in a log
// file is a live credential in a file that gets pasted into bug reports, and
// the whole surface -- balance, purchases, profile -- answers to whoever holds
// one.
func RedactSession(uri string) string {
	i := strings.Index(uri, SessionPrefix)
	if i < 0 {
		return uri
	}
	after := uri[i+len(SessionPrefix):]
	head, tail, found := strings.Cut(after, "/")
	if !store.ValidUplaySessionToken(head) {
		return uri
	}
	if !found {
		return uri[:i] + SessionPrefix + "<session>"
	}
	return uri[:i] + SessionPrefix + "<session>/" + tail
}

// redactSession is the package-internal spelling.
func redactSession(uri string) string { return RedactSession(uri) }
