package scimitar

import (
	"bytes"
	"os"
	"path/filepath"
	"testing"

	"github.com/comradesean/acb-server/internal/cxb"
)

// Whatever we compress must come back through our own decompressor unchanged.
// This is correctness, and it is the weaker of the two bars: it says the encoder
// is self-consistent, not that it makes the same choices the game's did.
func TestCompressRoundTripsThroughDecompress(t *testing.T) {
	docs := filepath.Join("..", "..", "TODO", "1.05", "gamesettings")
	entries, err := os.ReadDir(docs)
	if err != nil {
		t.Skipf("sources not available: %v", err)
	}

	var checked int
	for _, e := range entries {
		if e.IsDir() {
			continue
		}
		want, err := os.ReadFile(filepath.Join(docs, e.Name()))
		if err != nil {
			t.Fatal(err)
		}
		for off := 0; off < len(want); off += DefaultChunkSize {
			end := off + DefaultChunkSize
			if end > len(want) {
				end = len(want)
			}
			piece := want[off:end]

			got, err := Decompress(Compress(piece), len(piece))
			if err != nil {
				t.Errorf("%s [%d:%d]: %v", e.Name(), off, end, err)
				continue
			}
			if !bytes.Equal(got, piece) {
				t.Errorf("%s [%d:%d]: round trip differs (%d vs %d bytes)", e.Name(), off, end, len(got), len(piece))
				continue
			}
			checked++
		}
	}
	t.Logf("round-tripped %d chunks", checked)
}

// And the real bar: recompressing the reference archive's own payloads must
// reproduce the reference archive's own compressed bytes. That is what says our
// encoder makes the same choices the game's encoder made.
func TestRecompressMatchesTheReferenceBytes(t *testing.T) {
	data, err := os.ReadFile(filepath.Join("..", "..", "store", "reference", "pc105-renamed.cxb"))
	if err != nil {
		t.Skipf("reference archive not available: %v", err)
	}
	a, err := cxb.Parse(data)
	if err != nil {
		t.Fatal(err)
	}

	var same, differ, totalOurs, totalTheirs int
	for _, e := range a.Entries {
		c, err := ParseHeader(e.Data)
		if err != nil {
			continue
		}
		for i, ch := range c.Chunks {
			if ch.Flag == 0 {
				continue
			}
			plain, err := Decompress(ch.Data, int(ch.Size))
			if err != nil {
				t.Fatalf("%s chunk %d: %v", e.Name, i, err)
			}
			ours := Compress(plain)
			totalOurs += len(ours)
			totalTheirs += len(ch.Data)
			if bytes.Equal(ours, ch.Data) {
				same++
			} else {
				differ++
				if differ <= 3 {
					t.Logf("%s chunk %d: ours %d bytes, theirs %d", e.Name, i, len(ours), len(ch.Data))
				}
			}
		}
	}
	t.Logf("chunks identical: %d, differing: %d", same, differ)
	t.Logf("total compressed: ours %d, theirs %d", totalOurs, totalTheirs)
	if differ != 0 {
		t.Errorf("%d chunks do not reproduce the reference bytes", differ)
	}
}
