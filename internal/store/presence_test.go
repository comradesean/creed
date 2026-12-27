package store

import (
	"bytes"
	"context"
	"log/slog"
	"strings"
	"testing"
	"time"
)

// presenceFor gives a store one account with a known principal, since presence
// references accounts and a session can only be minted for a real one.
func presenceFor(t *testing.T, s *Store, name string) uint32 {
	t.Helper()
	a, err := s.AccountFor(context.Background(), name, 1)
	if err != nil {
		t.Fatal(err)
	}
	return a.Principal
}

// The game server writes presence and the Uplay server reads it back: the two
// processes never speak, so this round trip through the file is the whole
// channel between them.
func TestPresenceIsWrittenAndReadBack(t *testing.T) {
	s := open(t)
	ctx := context.Background()
	pid := presenceFor(t, s, "playerseven")

	if err := s.RecordPresence(ctx, []Presence{{Principal: pid, LastSeen: 1000}}); err != nil {
		t.Fatal(err)
	}

	cases := []struct {
		name  string
		since int64
		want  bool
	}{
		{"seen after the window opened", 900, true},
		{"seen exactly on the boundary", 1000, true},
		{"last seen before the window", 1100, false},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			got, err := s.PresentSince(ctx, pid, tc.since)
			if err != nil {
				t.Fatal(err)
			}
			if got != tc.want {
				t.Errorf("PresentSince(%d) = %v, want %v", tc.since, got, tc.want)
			}
		})
	}
}

// A flush replaces the previous answer rather than accumulating: presence is an
// observation about right now, and the earlier row would say a console that has
// gone quiet is still here.
func TestPresenceIsReplacedNotAccumulated(t *testing.T) {
	s := open(t)
	ctx := context.Background()
	pid := presenceFor(t, s, "playerseven")

	for _, at := range []int64{1000, 2000} {
		if err := s.RecordPresence(ctx, []Presence{{Principal: pid, LastSeen: at}}); err != nil {
			t.Fatal(err)
		}
	}

	var rows int
	if err := s.db.QueryRowContext(ctx, `SELECT COUNT(*) FROM presence WHERE principal = ?`, pid).Scan(&rows); err != nil {
		t.Fatal(err)
	}
	if rows != 1 {
		t.Fatalf("%d presence rows for one principal, want 1", rows)
	}
	if fresh, err := s.PresentSince(ctx, pid, 1500); err != nil || !fresh {
		t.Fatalf("PresentSince(1500) = %v, %v -- the later flush should have replaced the earlier one", fresh, err)
	}
}

// The telemetry pseudo-user is handed a fixed principal and never allocated an
// account row, so a batch containing it must still record everybody else
// rather than failing on the foreign key.
func TestPresenceSkipsAPrincipalWithNoAccount(t *testing.T) {
	s := open(t)
	ctx := context.Background()
	pid := presenceFor(t, s, "playerseven")

	if err := s.RecordPresence(ctx, []Presence{{Principal: 105, LastSeen: 1000}, {Principal: pid, LastSeen: 1000}}); err != nil {
		t.Fatalf("a principal with no account failed the whole batch: %v", err)
	}
	if fresh, err := s.PresentSince(ctx, pid, 900); err != nil || !fresh {
		t.Fatalf("PresentSince = %v, %v -- the real player's presence was lost with the pseudo-user's", fresh, err)
	}
	if fresh, err := s.PresentSince(ctx, 105, 900); err != nil || fresh {
		t.Fatalf("PresentSince(105) = %v, %v -- a principal with no account should not be recorded", fresh, err)
	}
}

// Presence is cleared when the player's last connection goes, so a console
// that said goodbye stops vouching for its token at once instead of ageing out
// of the grace window.
func TestClearPresenceForgetsAPlayer(t *testing.T) {
	s := open(t)
	ctx := context.Background()
	pid := presenceFor(t, s, "playerseven")

	if err := s.RecordPresence(ctx, []Presence{{Principal: pid, LastSeen: 1000}}); err != nil {
		t.Fatal(err)
	}
	if err := s.ClearPresence(ctx, pid); err != nil {
		t.Fatal(err)
	}
	if fresh, err := s.PresentSince(ctx, pid, 900); err != nil || fresh {
		t.Fatalf("PresentSince = %v, %v after ClearPresence, want false", fresh, err)
	}
}

// The whole point of the setting: the same token, the same stale presence, and
// three different answers depending only on how hard the operator asked.
func TestUplaySessionPresenceModes(t *testing.T) {
	// now and stale are Unix seconds far enough apart that the console was
	// last heard from well outside UplayPresenceGrace.
	const now = int64(1_000_000)
	stale := now - int64(UplayPresenceGrace.Seconds()) - 60

	cases := []struct {
		name     string
		mode     UplayPresenceMode
		lastSeen int64 // zero means no presence row at all
		want     bool
	}{
		{"fresh presence is admitted under enforce", UplayPresenceEnforce, now - 1, true},
		{"stale presence is refused under enforce", UplayPresenceEnforce, stale, false},
		{"absent presence is refused under enforce", UplayPresenceEnforce, 0, false},
		{"stale presence is admitted under log", UplayPresenceLog, stale, true},
		{"absent presence is admitted under log", UplayPresenceLog, 0, true},
		{"absent presence is admitted under off", UplayPresenceOff, 0, true},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			s := open(t)
			ctx := context.Background()
			pid := presenceFor(t, s, "playerseven")

			token, err := s.MintUplaySession(ctx, pid, now)
			if err != nil {
				t.Fatal(err)
			}
			if tc.lastSeen != 0 {
				if err := s.RecordPresence(ctx, []Presence{{Principal: pid, LastSeen: tc.lastSeen}}); err != nil {
					t.Fatal(err)
				}
			}
			s.RequireUplaySessionPresence(tc.mode, slog.New(slog.DiscardHandler))

			got, ok, err := s.UplaySessionPrincipal(ctx, token, now)
			if err != nil {
				t.Fatal(err)
			}
			if ok != tc.want {
				t.Fatalf("admitted = %v, want %v", ok, tc.want)
			}
			if ok && got != pid {
				t.Errorf("resolved to principal %d, want %d", got, pid)
			}
			if !ok && got != 0 {
				t.Errorf("a refused token resolved to principal %d, want 0", got)
			}
		})
	}
}

// A Store nobody configured consults presence not at all: the feature is off
// unless it was asked for, and every existing caller keeps the three
// conditions it always had.
func TestUplaySessionIgnoresPresenceUntilAskedFor(t *testing.T) {
	s := open(t)
	ctx := context.Background()
	pid := presenceFor(t, s, "playerseven")

	token, err := s.MintUplaySession(ctx, pid, 1000)
	if err != nil {
		t.Fatal(err)
	}
	if _, ok, err := s.UplaySessionPrincipal(ctx, token, 1000); err != nil || !ok {
		t.Fatalf("admitted = %v, %v with no presence recorded and no mode set, want true", ok, err)
	}
}

// A typo in the setting must not lock players out. Anything unrecognised is
// reported as unrecognised -- the caller fails the start -- and the mode
// handed back is the one that refuses nobody, never enforce.
func TestParseUplayPresenceMode(t *testing.T) {
	cases := []struct {
		raw  string
		want UplayPresenceMode
		ok   bool
	}{
		{"", UplayPresenceLog, true},
		{"log", UplayPresenceLog, true},
		{" LOG ", UplayPresenceLog, true},
		{"off", UplayPresenceOff, true},
		{"enforce", UplayPresenceEnforce, true},
		{"Enforce", UplayPresenceEnforce, true},
		{"yes", UplayPresenceOff, false},
		{"true", UplayPresenceOff, false},
		{"enforced", UplayPresenceOff, false},
		{"1", UplayPresenceOff, false},
	}
	for _, tc := range cases {
		got, ok := ParseUplayPresenceMode(tc.raw)
		if ok != tc.ok {
			t.Errorf("ParseUplayPresenceMode(%q) recognised = %v, want %v", tc.raw, ok, tc.ok)
		}
		if got != tc.want {
			t.Errorf("ParseUplayPresenceMode(%q) = %v, want %v", tc.raw, got, tc.want)
		}
		if !ok && got == UplayPresenceEnforce {
			t.Errorf("ParseUplayPresenceMode(%q) landed on enforce for an unrecognised value", tc.raw)
		}
	}
}

// Under log, the token that would have been refused has to be findable in the
// log -- that line is the entire measurement this mode exists to take -- and
// it must name the session by its short id, never by the token, which is a
// live credential.
func TestUplaySessionPresenceLogsWhatEnforceWouldRefuse(t *testing.T) {
	var buf bytes.Buffer
	s := open(t)
	ctx := context.Background()
	pid := presenceFor(t, s, "playerseven")

	token, err := s.MintUplaySession(ctx, pid, 1_000_000)
	if err != nil {
		t.Fatal(err)
	}
	s.RequireUplaySessionPresence(UplayPresenceLog, slog.New(slog.NewTextHandler(&buf, nil)))

	if _, ok, err := s.UplaySessionPrincipal(ctx, token, 1_000_000); err != nil || !ok {
		t.Fatalf("admitted = %v, %v under log with no presence at all, want true -- log refuses nobody", ok, err)
	}

	line := buf.String()
	switch {
	case !strings.Contains(line, "level=WARN"):
		t.Errorf("logged %q, want a WARN", line)
	case !strings.Contains(line, EnvUplayRequireSession+"=enforce"):
		t.Errorf("logged %q, want the setting that would refuse it named", line)
	case !strings.Contains(line, UplaySessionID(token)):
		t.Errorf("logged %q, want the short session id", line)
	case strings.Contains(line, token):
		t.Fatalf("the session token itself was logged: %q", line)
	}
}

// TestUplaySessionPresenceQueryFailure covers the promise UplayPresenceLog
// makes: it refuses nobody. A broken presence query is how that promise gets
// broken by accident, because internal/uplay turns any error from resolution
// into a refused request -- so the mode meant only to observe would lock every
// player out of the overlay the moment the query failed. Dropping the table
// provokes it here; WAL contention with the game server writing the same file
// is how it would arrive in the field.
func TestUplaySessionPresenceQueryFailure(t *testing.T) {
	cases := []struct {
		name      string
		mode      UplayPresenceMode
		admitted  bool
		wantError bool
	}{
		{"log admits when the query fails", UplayPresenceLog, true, false},
		{"enforce refuses when the query fails", UplayPresenceEnforce, false, true},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			s := open(t)
			ctx := context.Background()
			pid := presenceFor(t, s, "playerseven")

			now := time.Now().Unix()
			token, err := s.MintUplaySession(ctx, pid, now)
			if err != nil {
				t.Fatal(err)
			}
			if _, err := s.db.ExecContext(ctx, `DROP TABLE presence`); err != nil {
				t.Fatal(err)
			}
			s.RequireUplaySessionPresence(tc.mode, slog.New(slog.NewTextHandler(&bytes.Buffer{}, nil)))

			got, ok, err := s.UplaySessionPrincipal(ctx, token, now)
			if tc.wantError && err == nil {
				t.Fatalf("%v: wanted the failed lookup reported, got none", tc.mode)
			}
			if !tc.wantError && err != nil {
				t.Fatalf("%v: wanted the failure absorbed, got %v", tc.mode, err)
			}
			if ok != tc.admitted {
				t.Fatalf("%v: admitted = %v, want %v", tc.mode, ok, tc.admitted)
			}
			if tc.admitted && got != pid {
				t.Fatalf("admitted the wrong player: got %d, want %d", got, pid)
			}
		})
	}
}
