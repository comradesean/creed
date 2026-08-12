package scimitar

import (
	"bytes"
	"os"
	"path/filepath"
	"testing"

	"github.com/comradesean/acb-server/internal/cxb"
)

// Every block of the reference archive must decompress to exactly the document
// decoded from it. This is ground truth: the archive is the one artefact known
// to be acceptable to a real client, and the documents beside it are what the
// client ends up parsing.
//
// It is twenty-eight independent checks of the token decoding, over real data
// with real matches and real extended lengths, against bytes nobody in this
// repository produced.
func TestReferenceArchiveDecompresses(t *testing.T) {
	archive := filepath.Join("..", "..", "store", "reference", "pc105-renamed.cxb")
	docs := filepath.Join("..", "..", "TODO", "1.05", "gamesettings")

	data, err := os.ReadFile(archive)
	if err != nil {
		t.Skipf("reference archive not available: %v", err)
	}
	a, err := cxb.Parse(data)
	if err != nil {
		t.Fatalf("Parse: %v", err)
	}

	var blocks, chunks int
	for _, e := range a.Entries {
		want, err := os.ReadFile(filepath.Join(docs, e.Name+".xml"))
		if err != nil {
			t.Errorf("%s: no source document: %v", e.Name, err)
			continue
		}

		c, err := ParseHeader(e.Data)
		if err != nil {
			t.Errorf("%s: container: %v", e.Name, err)
			continue
		}

		var got []byte
		bad := false
		for i, ch := range c.Chunks {
			if ch.Flag == 0 {
				got = append(got, ch.Data...)
				continue
			}
			out, err := Decompress(ch.Data, int(ch.Size))
			if err != nil {
				t.Errorf("%s chunk %d: %v", e.Name, i, err)
				bad = true
				break
			}
			if len(out) != int(ch.Size) {
				t.Errorf("%s chunk %d: produced %d bytes, header declares %d", e.Name, i, len(out), ch.Size)
				bad = true
				break
			}
			got = append(got, out...)
			chunks++
		}
		if bad {
			continue
		}

		if !bytes.Equal(got, want) {
			t.Errorf("%s: decompressed %d bytes, source document is %d", e.Name, len(got), len(want))
			continue
		}
		blocks++
	}

	t.Logf("%d blocks and %d chunks decompressed byte-identically", blocks, chunks)
	if blocks != len(a.Entries) {
		t.Errorf("%d of %d blocks matched", blocks, len(a.Entries))
	}
}

// The checksum the container carries must agree with what we compute over the
// compressed bytes, which is a second, independent check that we are reading
// each chunk's extent correctly.
func TestReferenceChunkChecksums(t *testing.T) {
	data, err := os.ReadFile(filepath.Join("..", "..", "store", "reference", "pc105-renamed.cxb"))
	if err != nil {
		t.Skipf("reference archive not available: %v", err)
	}
	a, err := cxb.Parse(data)
	if err != nil {
		t.Fatal(err)
	}

	var checked int
	for _, e := range a.Entries {
		c, err := ParseHeader(e.Data)
		if err != nil {
			continue
		}
		for i, ch := range c.Chunks {
			if ch.Flag == 0 {
				continue
			}
			if got := Adler32(ch.Data); got != ch.Checksum {
				t.Errorf("%s chunk %d: Adler32 = %08x, container says %08x", e.Name, i, got, ch.Checksum)
			}
			checked++
		}
	}
	t.Logf("verified %d chunk checksums", checked)
	if checked == 0 {
		t.Error("no compressed chunks were checked")
	}
}
