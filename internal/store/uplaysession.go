package store

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"crypto/subtle"
	"database/sql"
	"encoding/base64"
	"encoding/hex"
	"errors"
	"fmt"
	"log/slog"
	"regexp"
	"strings"
	"time"
)

// UplaySessionTTL is the ceiling on how long a minted token stays valid.
//
// A token is normally replaced long before this: one is minted per online
// config fetch and the overlay fetches on every launch. The ceiling is for the
// console that never asks again.
const UplaySessionTTL = 12 * time.Hour

// uplaySessionBytes is the entropy behind a token. 24 bytes is 192 bits, well
// past guessing, and encodes to 32 characters -- short enough to sit in a path
// segment without drawing attention.
const uplaySessionBytes = 24

// UplaySessionPattern is the only shape a token may take.
//
// Anything else is rejected before it is looked up, logged, or joined into a
// path. The token arrives inside a URL from a client this server does not
// control, so it is treated as hostile input until it matches this.
var UplaySessionPattern = regexp.MustCompile(`^[A-Za-z0-9_-]{22,64}$`)

// ValidUplaySessionToken reports whether a string is shaped like a token.
func ValidUplaySessionToken(token string) bool {
	return UplaySessionPattern.MatchString(token)
}

// hashUplaySession is what actually goes in the table.
func hashUplaySession(token string) string {
	sum := sha256.Sum256([]byte(token))
	return hex.EncodeToString(sum[:])
}

// UplaySessionID is a short, non-reversible label for a token, for logs.
//
// Logging the token itself would put a live credential in every file that
// records a URI, which is most of them. This names one without granting it.
func UplaySessionID(token string) string {
	if token == "" {
		return ""
	}
	return hashUplaySession(token)[:8]
}

// MintUplaySession issues a fresh token for a principal and invalidates any
// earlier one.
//
// Replacing rather than accumulating is deliberate: a console has one overlay,
// the overlay fetches its configuration once per launch, and a token that
// outlives the launch it was made for is only useful to somebody who took a
// copy of it.
func (s *Store) MintUplaySession(ctx context.Context, principal uint32, now int64) (string, error) {
	if principal == 0 {
		return "", errors.New("store: minting an Uplay session for no principal")
	}

	raw := make([]byte, uplaySessionBytes)
	if _, err := rand.Read(raw); err != nil {
		return "", fmt.Errorf("store: generating an Uplay session token: %w", err)
	}
	token := base64.RawURLEncoding.EncodeToString(raw)

	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return "", fmt.Errorf("store: minting an Uplay session: %w", err)
	}
	defer tx.Rollback()

	if _, err := tx.ExecContext(ctx,
		`DELETE FROM uplay_sessions WHERE principal = ?`, principal); err != nil {
		return "", fmt.Errorf("store: clearing earlier Uplay sessions: %w", err)
	}
	if _, err := tx.ExecContext(ctx,
		`INSERT INTO uplay_sessions (token_hash, principal, minted, expires) VALUES (?, ?, ?, ?)`,
		hashUplaySession(token), principal, now, now+int64(UplaySessionTTL/time.Second)); err != nil {
		return "", fmt.Errorf("store: recording an Uplay session: %w", err)
	}
	if err := tx.Commit(); err != nil {
		return "", fmt.Errorf("store: committing an Uplay session: %w", err)
	}
	return token, nil
}

// EnvUplayRequireSession names the setting that decides whether a session
// token also has to belong to a console that has lately been connected. The
// name lives here rather than in cmd/uplayserver because this is where the
// condition is applied, and the log line under UplayPresenceLog has to be able
// to tell an operator which setting would have refused the token.
const EnvUplayRequireSession = "ACB_UPLAY_REQUIRE_SESSION"

// UplayPresenceMode is how hard the fourth admission condition is applied.
type UplayPresenceMode int

const (
	// UplayPresenceOff does not consult presence at all: a token is admitted
	// on the three conditions it always was. The zero value, so a Store nobody
	// configured is unchanged.
	UplayPresenceOff UplayPresenceMode = iota

	// UplayPresenceLog consults presence and admits the token anyway, saying
	// in the log that it would have been refused. This is the default the
	// server starts under, and it is the whole discipline of this feature:
	// whether a console keeps its RMC connection alive while the overlay is on
	// screen is unmeasured (docs/accounts.md, "Still open"), so the first
	// deployment has to be able to answer that from its own log without
	// anybody having been locked out to find out.
	UplayPresenceLog

	// UplayPresenceEnforce refuses the token, exactly as an expired or unknown
	// one is refused: it resolves to nobody, and the caller answers nobody.
	UplayPresenceEnforce
)

// ParseUplayPresenceMode reads the setting's value. An empty value is the
// default, UplayPresenceLog; anything unrecognised is reported as such and
// must fail the start.
//
// The failure returns UplayPresenceOff and not the default, so that a caller
// which ignores the second result cannot be handed the one mode that refuses
// players over a typo. Off is the mode that changes nothing.
func ParseUplayPresenceMode(raw string) (UplayPresenceMode, bool) {
	switch strings.ToLower(strings.TrimSpace(raw)) {
	case "":
		return UplayPresenceLog, true
	case "off":
		return UplayPresenceOff, true
	case "log":
		return UplayPresenceLog, true
	case "enforce":
		return UplayPresenceEnforce, true
	default:
		return UplayPresenceOff, false
	}
}

// String names the mode as the setting spells it, for logging.
func (m UplayPresenceMode) String() string {
	switch m {
	case UplayPresenceLog:
		return "log"
	case UplayPresenceEnforce:
		return "enforce"
	default:
		return "off"
	}
}

// UplayPresenceGrace is how long after a console was last heard from its
// session token still resolves.
//
// Deliberately far longer than the reaper's sixty seconds of silence, and the
// generosity is the point rather than an oversight. The overlay is a separate
// process from the game, and **whether the game keeps sending its keepalives
// while the overlay is on screen has not been measured** -- it is an open
// question in docs/accounts.md. If the answer turns out to be "no", presence
// goes stale the moment the player opens the overlay, and a tight window would
// refuse a browse that is still happening: a security nicety turned into a
// broken store page. Fifteen minutes covers a long browse several times over
// and still does the job this exists for, which is turning a token's twelve
// hour ceiling into minutes for anyone who reads it out of a log after the
// console is off.
//
// Tighten this only once that measurement exists.
const UplayPresenceGrace = 15 * time.Minute

// RequireUplaySessionPresence turns on the fourth admission condition, and
// says where a token that fails it should be reported.
//
// Set once at wiring, before anything is served -- cmd/uplayserver does it
// from EnvUplayRequireSession. A nil logger is tolerated and falls back to the
// default one, since a mode that reports nothing would be indistinguishable
// from the feature being off.
func (s *Store) RequireUplaySessionPresence(mode UplayPresenceMode, log *slog.Logger) {
	s.uplayPresence = mode
	s.presenceLog = log
}

// presenceLogger is where this condition reports. A mode that reported nothing
// would be indistinguishable from the feature being off, so a Store nobody
// gave a logger falls back to the default one rather than staying silent.
func (s *Store) presenceLogger() *slog.Logger {
	if s.presenceLog == nil {
		return slog.Default()
	}
	return s.presenceLog
}

// uplaySessionPresent applies the fourth condition, and reports whether the
// token may still be admitted.
//
// The split between deciding and refusing is what makes UplayPresenceLog
// possible: the same query runs in both modes, and only the answer to "does
// this refuse anybody" differs.
//
// **A failed query refuses nobody unless the operator asked for enforcement.**
// The caller turns any error into a refused request, so propagating one from
// here under UplayPresenceLog would lock every player out of the overlay the
// moment the query broke -- from the mode whose entire purpose is to refuse
// nobody while the keepalive question is unmeasured. WAL contention with the
// game server writing the same file is the case that will actually happen.
// Under UplayPresenceEnforce the error is returned, because there the operator
// has said a token unbacked by presence is not to be honoured, and a lookup
// that did not run cannot say it was.
func (s *Store) uplaySessionPresent(ctx context.Context, token string, principal uint32, now int64) (bool, error) {
	if s.uplayPresence == UplayPresenceOff {
		return true, nil
	}
	fresh, err := s.PresentSince(ctx, principal, now-int64(UplayPresenceGrace/time.Second))
	if err != nil {
		if s.uplayPresence == UplayPresenceEnforce {
			return false, err
		}
		s.presenceLogger().ErrorContext(ctx, "could not tell whether an Uplay session's console is connected",
			"session", UplaySessionID(token), "principal", principal, "err", err,
			"note", "admitted anyway -- "+EnvUplayRequireSession+" is not set to enforce, so this condition refuses nobody")
		return true, nil
	}
	if fresh {
		return true, nil
	}
	if s.uplayPresence == UplayPresenceEnforce {
		return false, nil
	}

	s.presenceLogger().WarnContext(ctx, "uplay session admitted though its console has not been heard from",
		"session", UplaySessionID(token), "principal", principal,
		"grace", UplayPresenceGrace, "setting", EnvUplayRequireSession,
		"note", "admitted anyway -- "+EnvUplayRequireSession+"=enforce would refuse it; this line is how to find out whether a real console goes quiet while the overlay is on screen")
	return true, nil
}

// UplaySessionPrincipal resolves a token to the player it was minted for.
//
// A token that is malformed, unknown or past its expiry resolves to nothing.
// There is no fallback: the caller must refuse rather than guess, which is the
// whole point of the token existing.
//
// A fourth condition joins those three when RequireUplaySessionPresence has
// been asked for: that the player's console has lately been seen on a live
// PRUDP connection. It is not authentication -- nothing about that connection's
// identity is verified either -- it only stops a token that leaked into a
// durable record from working long after the console that minted it was
// switched off. See docs/accounts.md.
func (s *Store) UplaySessionPrincipal(ctx context.Context, token string, now int64) (uint32, bool, error) {
	if !ValidUplaySessionToken(token) {
		return 0, false, nil
	}

	var (
		principal uint32
		expires   int64
		stored    string
	)
	want := hashUplaySession(token)
	err := s.db.QueryRowContext(ctx,
		`SELECT token_hash, principal, expires FROM uplay_sessions WHERE token_hash = ?`,
		want).Scan(&stored, &principal, &expires)
	if errors.Is(err, sql.ErrNoRows) {
		return 0, false, nil
	}
	if err != nil {
		return 0, false, fmt.Errorf("store: resolving an Uplay session: %w", err)
	}
	// Costs nothing and removes the question.
	if subtle.ConstantTimeCompare([]byte(stored), []byte(want)) != 1 {
		return 0, false, nil
	}
	if now >= expires {
		return 0, false, nil
	}
	switch present, err := s.uplaySessionPresent(ctx, token, principal, now); {
	case err != nil:
		return 0, false, err
	case !present:
		return 0, false, nil
	}

	if _, err := s.db.ExecContext(ctx,
		`UPDATE uplay_sessions SET last_used = ? WHERE token_hash = ?`, now, want); err != nil {
		return 0, false, fmt.Errorf("store: stamping an Uplay session: %w", err)
	}
	return principal, true, nil
}

// RevokeUplaySessions drops every token a principal holds.
func (s *Store) RevokeUplaySessions(ctx context.Context, principal uint32) error {
	if _, err := s.db.ExecContext(ctx,
		`DELETE FROM uplay_sessions WHERE principal = ?`, principal); err != nil {
		return fmt.Errorf("store: revoking Uplay sessions: %w", err)
	}
	return nil
}

// AccountByNPAccount finds a player by their PlayStation Network account
// identifier, and never creates one.
//
// The distinction matters: AccountFor allocates a principal on first sight,
// and the caller here is an unauthenticated HTTP request. Wiring account
// creation behind it would let anybody who can reach this server mint
// principals at will.
func (s *Store) AccountByNPAccount(ctx context.Context, npAccount uint64) (Account, bool, error) {
	if npAccount == 0 {
		return Account{}, false, nil
	}
	return s.accountRow(ctx,
		`SELECT principal, online_id, np_account FROM accounts WHERE np_account = ?`,
		int64(npAccount))
}

// AccountByOnlineID finds a player by the name they log in with, and never
// creates one. See AccountByNPAccount for why that matters.
func (s *Store) AccountByOnlineID(ctx context.Context, onlineID string) (Account, bool, error) {
	if onlineID == "" {
		return Account{}, false, nil
	}
	return s.accountRow(ctx,
		`SELECT principal, online_id, np_account FROM accounts WHERE online_id = ?`,
		onlineID)
}

func (s *Store) accountRow(ctx context.Context, query string, arg any) (Account, bool, error) {
	var (
		a  Account
		np sql.NullInt64
	)
	err := s.db.QueryRowContext(ctx, query, arg).Scan(&a.Principal, &a.OnlineID, &np)
	if errors.Is(err, sql.ErrNoRows) {
		return Account{}, false, nil
	}
	if err != nil {
		return Account{}, false, fmt.Errorf("store: looking up an account: %w", err)
	}
	a.NPAccount = uint64(np.Int64)
	return a, true, nil
}
