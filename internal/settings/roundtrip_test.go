package settings

import (
	"bytes"
	"os"
	"path/filepath"
	"testing"

	"github.com/comradesean/acb-server/internal/cxb"
	"github.com/comradesean/acb-server/internal/scimitar"
)

// Building the 1.05 sources back into an archive and comparing block by block
// against the original is the strongest check available on the generator.
//
// It cannot be a byte comparison of whole files: the original compresses its
// blocks with LZO2A and we store them, so the containers differ by construction.
// What must match is the PAYLOAD -- what the client ends up parsing. If every
// block's payload comes back identical, the generator is faithful and any
// remaining difference is the container encoding alone, which is exactly the
// variable a client test then isolates.
func TestBuiltArchiveCarriesTheSamePayloadsAsTheOriginal(t *testing.T) {
	src := filepath.Join("..", "..", "TODO", "1.05", "gamesettings")
	orig := filepath.Join("..", "..", "store", "reference", "pc105-renamed.cxb")

	if _, err := os.Stat(src); err != nil {
		t.Skipf("1.05 sources not available: %v", err)
	}
	origData, err := os.ReadFile(orig)
	if err != nil {
		t.Skipf("reference archive not available: %v", err)
	}

	built, err := Build(src)
	if err != nil {
		t.Fatalf("Build: %v", err)
	}

	origArchive, err := cxb.Parse(origData)
	if err != nil {
		t.Fatalf("parsing the original: %v", err)
	}
	ours, err := cxb.Parse(built.Data)
	if err != nil {
		t.Fatalf("parsing ours: %v", err)
	}

	if len(ours.Entries) != len(origArchive.Entries) {
		t.Errorf("built %d blocks, original has %d", len(ours.Entries), len(origArchive.Entries))
	}

	for _, want := range origArchive.Entries {
		got, ok := ours.Lookup(want.Name)
		if !ok {
			t.Errorf("block %q is missing from the built archive", want.Name)
			continue
		}

		// The source document is the payload, verbatim.
		doc, err := os.ReadFile(filepath.Join(src, want.Name+Ext))
		if err != nil {
			t.Errorf("block %q: %v", want.Name, err)
			continue
		}

		c, err := scimitar.ParseHeader(got.Data)
		if err != nil {
			t.Errorf("block %q: our container does not parse: %v", want.Name, err)
			continue
		}
		payload, err := c.Payload()
		if err != nil {
			t.Errorf("block %q: our payload is unreadable: %v", want.Name, err)
			continue
		}
		if !bytes.Equal(payload, doc) {
			t.Errorf("block %q: payload is %d bytes, source document is %d",
				want.Name, len(payload), len(doc))
			continue
		}

		// And the original's declared uncompressed size must agree with what we
		// are storing, which is what proves the source document really is that
		// block's decompressed content rather than something near it.
		oc, err := scimitar.ParseHeader(want.Data)
		if err != nil {
			t.Errorf("block %q: the original container does not parse: %v", want.Name, err)
			continue
		}
		if int(oc.Header.TotalSize) != len(doc) {
			t.Errorf("block %q: original declares %d uncompressed bytes, source document is %d",
				want.Name, oc.Header.TotalSize, len(doc))
		}
	}
}

// The whole thing: rebuild the reference archive from the documents decoded out
// of it, compressing as the game does, and compare the files.
//
// This is the bar. Every layer has to be right at once -- the directory, the
// block order, the sizes, the trailer CRC, the container headers, the chunk
// splits, the Adler-32 seed, and every parsing decision the compressor makes.
// A single differing byte anywhere fails it.
func TestReferenceArchiveRebuildsByteIdentically(t *testing.T) {
	orig := filepath.Join("..", "..", "store", "reference", "pc105-renamed.cxb")
	want, err := os.ReadFile(orig)
	if err != nil {
		t.Skipf("reference archive not available: %v", err)
	}

	got, err := BuildCompressed(filepath.Join("..", "..", "TODO", "1.05", "gamesettings"))
	if err != nil {
		t.Fatalf("BuildCompressed: %v", err)
	}
	if !bytes.Equal(got.Data, want) {
		t.Fatalf("rebuilt archive differs: %d bytes vs %d", len(got.Data), len(want))
	}
	t.Logf("rebuilt %d bytes identically, %d blocks, trailer %s", len(got.Data), len(got.Blocks), got.TrailerID)
}
