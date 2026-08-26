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
const SessionPrefix = "/s/"

// SessionCookie is the cookie the session token may also arrive in. It must
// match onlineconfig.SessionCookie.
//
// Preferred over the path segment when both are present: a cookie stays out of
// the request path, and so out of logs, out of Referer, and out of every line
// that records a URI.
const SessionCookie = "UplaySession"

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

// sessionToken returns the token this request arrived with, and where it came
// from, if any.
//
// The cookie wins when both are present. It is the better carrier and the one
// the retail service most likely used; the path segment exists because whether
// this client's cookie jar is enabled at all has never been established.
func sessionToken(r *http.Request) (token, from string) {
	if c, err := r.Cookie(SessionCookie); err == nil && store.ValidUplaySessionToken(c.Value) {
		return c.Value, "cookie"
	}
	if token, _ := r.Context().Value(sessionKey{}).(string); token != "" {
		return token, "path"
	}
	return "", ""
}

// RedactSession removes a session token from a URI so it can be logged.
//
// Every log line that prints a request URI goes through this. A token in a log
// file is a live credential in a file that gets pasted into bug reports, and
// the whole surface -- balance, purchases, profile, password -- answers to
// whoever holds one.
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
