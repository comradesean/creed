package cxb

import (
	"bytes"
	"os"
	"path/filepath"
	"testing"
)

// Taking the reference archive apart and putting it back together must produce
// the same bytes. This is the strongest structural check there is: it exercises
// the directory, the block order, the sizes, the trailer's eight bytes and the
// trailer CRC all at once, and it does so against the one artifact known to be
// acceptable to a real client.
//
// It says nothing about compression, because the blocks go back in exactly as
// they came out. That is deliberate -- it isolates the container from the codec,
// so a failure here is a framing bug and never an encoder difference.
func TestReferenceArchiveRepackagesByteIdentically(t *testing.T) {
	path := filepath.Join("..", "..", "store", "reference", "pc105-renamed.cxb")
	data, err := os.ReadFile(path)
	if err != nil {
		t.Skipf("reference archive not available: %v", err)
	}

	a, err := Parse(data)
	if err != nil {
		t.Fatalf("Parse: %v", err)
	}

	out, err := Build(a)
	if err != nil {
		t.Fatalf("Build: %v", err)
	}
	if !bytes.Equal(out, data) {
		t.Fatalf("repackaged archive differs: %d bytes vs %d", len(out), len(data))
	}
}
