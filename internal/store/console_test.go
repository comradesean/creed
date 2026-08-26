package store

import (
	"context"
	"testing"
)

// The overlay never says who it is, so the console it runs on has to. Two
// consoles must resolve to their own players and not to each other's.
func TestConsolePlayersAreKeptApart(t *testing.T) {
	s := open(t)
	ctx := context.Background()

	us, err := s.AccountFor(ctx, "comradesean", 10)
	if err != nil {
		t.Fatal(err)
	}
	them, err := s.AccountFor(ctx, "mgnomad2", 10)
	if err != nil {
		t.Fatal(err)
	}
	if err := s.RecordConsolePlayer(ctx, "192.168.1.100:3659", us.Principal, 10); err != nil {
		t.Fatal(err)
	}
	if err := s.RecordConsolePlayer(ctx, "192.168.1.121:3659", them.Principal, 11); err != nil {
		t.Fatal(err)
	}

	for _, tc := range []struct {
		address string
		want    uint32
	}{
		// A different port, because the overlay's HTTP requests do not come
		// from the port the game's traffic does.
		{"192.168.1.100:51234", us.Principal},
		{"192.168.1.121:51234", them.Principal},
		{"192.168.1.100", us.Principal},
	} {
		got, found, err := s.ConsolePlayer(ctx, tc.address)
		if err != nil {
			t.Fatal(err)
		}
		if !found || got != tc.want {
			t.Errorf("%s resolved to %d (found=%v), want %d", tc.address, got, found, tc.want)
		}
	}

	// An address nobody has played from is not guessed at here; the caller
	// falls back on its own.
	if _, found, err := s.ConsolePlayer(ctx, "10.0.0.5:1234"); err != nil || found {
		t.Errorf("an unknown address resolved to a player (found=%v, err=%v)", found, err)
	}
}

// A console changes hands. The player sitting at it now is the one who should
// be found there.
func TestTheLatestPlayerAtAConsoleWins(t *testing.T) {
	s := open(t)
	ctx := context.Background()

	first, err := s.AccountFor(ctx, "first", 10)
	if err != nil {
		t.Fatal(err)
	}
	second, err := s.AccountFor(ctx, "second", 10)
	if err != nil {
		t.Fatal(err)
	}
	if err := s.RecordConsolePlayer(ctx, "192.168.1.100:3659", first.Principal, 10); err != nil {
		t.Fatal(err)
	}
	if err := s.RecordConsolePlayer(ctx, "192.168.1.100:3659", second.Principal, 20); err != nil {
		t.Fatal(err)
	}

	got, found, err := s.ConsolePlayer(ctx, "192.168.1.100:9999")
	if err != nil || !found {
		t.Fatal(err)
	}
	if got != second.Principal {
		t.Errorf("console resolved to %d, want the player who logged in later (%d)", got, second.Principal)
	}
}
