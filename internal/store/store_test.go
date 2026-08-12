package store

import (
	"context"
	"path/filepath"
	"testing"
)

func open(t *testing.T) *Store {
	t.Helper()
	s, err := Open(t.Context(), filepath.Join(t.TempDir(), "test.sqlite"))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { s.Close() })
	return s
}

// Principals must be allocated and stored, never derived. They used to be a
// CRC-32 of the account name: stable, but two names that hash alike became one
// player, and nothing would ever have reported it.
func TestPrincipalsAreAllocatedAndStable(t *testing.T) {
	s := open(t)
	ctx := context.Background()

	a, err := s.AccountFor(ctx, "comradesean", 1)
	if err != nil {
		t.Fatal(err)
	}
	b, err := s.AccountFor(ctx, "someone-else", 2)
	if err != nil {
		t.Fatal(err)
	}
	if a.Principal == b.Principal {
		t.Fatalf("two players share principal %d", a.Principal)
	}
	if a.Principal < firstPrincipal {
		t.Errorf("principal %d is below the reserved range", a.Principal)
	}

	again, err := s.AccountFor(ctx, "comradesean", 3)
	if err != nil {
		t.Fatal(err)
	}
	if again.Principal != a.Principal {
		t.Errorf("principal changed between sightings: %d then %d", a.Principal, again.Principal)
	}
}

// The network account identifier arrives on RegisterEx, after the principal was
// minted at Login, so it is reconciled rather than required up front.
func TestNetworkAccountIsLinkedAfterTheFact(t *testing.T) {
	s := open(t)
	ctx := context.Background()

	a, err := s.AccountFor(ctx, "comradesean", 1)
	if err != nil {
		t.Fatal(err)
	}
	if a.NPAccount != 0 {
		t.Errorf("a fresh account should have no network identifier, got %d", a.NPAccount)
	}
	if err := s.LinkNPAccount(ctx, a.Principal, 334697); err != nil {
		t.Fatal(err)
	}

	got, ok, err := s.AccountByPrincipal(ctx, a.Principal)
	if err != nil || !ok {
		t.Fatalf("account not found: %v %v", ok, err)
	}
	if got.NPAccount != 334697 {
		t.Errorf("network account is %d, want 334697", got.NPAccount)
	}
}

func TestStatisticsRoundTripAndReplace(t *testing.T) {
	s := open(t)
	ctx := context.Background()

	a, err := s.AccountFor(ctx, "comradesean", 1)
	if err != nil {
		t.Fatal(err)
	}
	if err := s.RecordStats(ctx, a.Principal, []Stat{
		{Stat: 1, Part: 1, Value: 650000},
		{Stat: 1, Part: 2, Value: 9990},
		{Stat: 10, Part: 28, Value: 7},
	}, 1); err != nil {
		t.Fatal(err)
	}

	got, err := s.Stats(ctx, a.Principal)
	if err != nil {
		t.Fatal(err)
	}
	if got[1][1] != 650000 || got[1][2] != 9990 || got[10][28] != 7 {
		t.Fatalf("statistics came back wrong: %v", got)
	}

	// A later submission replaces rather than accumulates.
	if err := s.RecordStats(ctx, a.Principal, []Stat{{Stat: 1, Part: 1, Value: 651000}}, 2); err != nil {
		t.Fatal(err)
	}
	got, _ = s.Stats(ctx, a.Principal)
	if got[1][1] != 651000 {
		t.Errorf("value is %d, want the replacement 651000", got[1][1])
	}
	if got[1][2] != 9990 {
		t.Errorf("an untouched part changed: %d", got[1][2])
	}
}

// A player with nothing recorded reads as empty rather than as an error, which
// is what lets the reply report zeroes for a new account.
func TestUnknownPrincipalHasNoStatistics(t *testing.T) {
	s := open(t)
	got, err := s.Stats(context.Background(), 999999)
	if err != nil {
		t.Fatal(err)
	}
	if len(got) != 0 {
		t.Errorf("expected nothing, got %v", got)
	}
}

// The sealer's key has to outlive the process, or a restart invalidates every
// ticket already issued.
func TestServerKeyIsStableAcrossOpens(t *testing.T) {
	path := filepath.Join(t.TempDir(), "keys.sqlite")
	gen := func(n int) ([]byte, error) {
		b := make([]byte, n)
		for i := range b {
			b[i] = byte(i + 1)
		}
		return b, nil
	}

	first, err := Open(t.Context(), path)
	if err != nil {
		t.Fatal(err)
	}
	k1, err := first.ServerKey(t.Context(), 1, 32, gen)
	if err != nil {
		t.Fatal(err)
	}
	first.Close()

	second, err := Open(t.Context(), path)
	if err != nil {
		t.Fatal(err)
	}
	defer second.Close()
	k2, err := second.ServerKey(t.Context(), 1, 32, func(int) ([]byte, error) {
		t.Error("a stored key was regenerated instead of read back")
		return gen(32)
	})
	if err != nil {
		t.Fatal(err)
	}
	if string(k1) != string(k2) {
		t.Error("the key changed between opens")
	}
}
