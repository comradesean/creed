package scimitar

import (
	"bytes"
	"os"
	"path/filepath"
	"testing"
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
