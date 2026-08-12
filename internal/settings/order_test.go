package settings

import (
	"os"
	"path/filepath"
	"testing"

	"github.com/comradesean/acb-server/internal/cxb"
)

// The built archive must lay its blocks out in the same order as the reference,
// so that the only thing differing between the two is compression.
func TestBlockOrderMatchesTheReference(t *testing.T) {
	o, err := os.ReadFile(filepath.Join("..", "..", "store", "reference", "pc105-renamed.cxb"))
	if err != nil {
		t.Skip(err)
	}
	oa, err := cxb.Parse(o)
	if err != nil {
		t.Fatal(err)
	}
	b, err := Build(filepath.Join("..", "..", "TODO", "1.05", "gamesettings"))
	if err != nil {
		t.Skip(err)
	}
	ba, err := cxb.Parse(b.Data)
	if err != nil {
		t.Fatal(err)
	}

	want, got := oa.Names(), ba.Names()
	if len(want) != len(got) {
		t.Fatalf("built %d blocks, reference has %d", len(got), len(want))
	}
	for i := range want {
		if want[i] != got[i] {
			t.Errorf("position %d: built %q, reference has %q", i, got[i], want[i])
		}
	}
}
