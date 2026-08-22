package settings

import (
	"bytes"
	"os"
	"path/filepath"
	"strconv"
	"testing"

	"github.com/comradesean/acb-server/internal/cxb"
	"github.com/comradesean/acb-server/internal/scimitar"
)

// EnvReference names what these tests validate against: either a single .cxb
// archive, or a directory of already-extracted block documents. There is
// nothing checked into this repository at a fixed path any more (see the
// commit that removed store/reference/pc105-renamed.cxb) -- these tests are
// generic validators of the FORMAT and the SCHEMA, not a comparison against
// one hardcoded external file. Point this at whatever you have; a copy of the
// PC 1.05 archive already lives at ref/acb-rdv, unrelated to this repo's own
// build, if you want one to test against.
const EnvReference = "ACB_CXB_REFERENCE"

// resolveReference finds what ACB_CXB_REFERENCE points at, or skips.
func resolveReference(t *testing.T) (path string, isDir bool) {
	t.Helper()
	v := os.Getenv(EnvReference)
	if v == "" {
		t.Skipf("%s not set; nothing to validate against", EnvReference)
	}
	info, err := os.Stat(v)
	if err != nil {
		t.Skipf("%s=%s: %v", EnvReference, v, err)
	}
	return v, info.IsDir()
}

func trailerIDUint(t *testing.T, s string) (uint32, bool) {
	t.Helper()
	if s == "" {
		return 0, false
	}
	n, err := strconv.ParseUint(s, 10, 32)
	if err != nil {
		t.Fatalf("trailer id %q is not numeric: %v", s, err)
	}
	return uint32(n), true
}

// validateAgainstSchema runs the same reflection-schema check the server runs
// at startup over a directory of block documents, and fails the test on any
// error-severity diagnostic.
func validateAgainstSchema(t *testing.T, dir string) {
	t.Helper()
	s, bricks := loadSchema(t)
	report, err := Validate(dir, s, bricks)
	if err != nil {
		t.Fatalf("Validate: %v", err)
	}
	for _, d := range report.Diagnostics {
		t.Logf("%s block=%s field=%s: %s (%s)", d.Severity, d.Block, d.Field, d.Message, d.Why)
	}
	if !report.OK() {
		t.Errorf("%s has %d error(s) against the reflection schema", dir, report.Errors())
	}
}

// TestReferenceFolderValidatesAgainstSchema checks ACB_CXB_REFERENCE, pointed
// at a DIRECTORY of extracted block documents, two ways: the documents
// themselves must pass the same reflection-schema check the server runs at
// startup, and an archive built from them must parse back with every block's
// payload unchanged from its source document.
//
// This cannot prove byte-identity to any known-good compressed archive --
// a plain directory carries no compressed ground truth to compare against.
// What it proves is that the documents are well-formed and the builder is
// self-consistent.
func TestReferenceFolderValidatesAgainstSchema(t *testing.T) {
	dir, isDir := resolveReference(t)
	if !isDir {
		t.Skipf("%s=%s is a file, not a directory", EnvReference, dir)
	}

	validateAgainstSchema(t, dir)

	built, err := BuildCompressed(dir)
	if err != nil {
		t.Fatalf("BuildCompressed: %v", err)
	}
	archive, err := cxb.Parse(built.Data)
	if err != nil {
		t.Fatalf("the archive we built does not parse: %v", err)
	}
	for _, e := range archive.Entries {
		doc, err := os.ReadFile(filepath.Join(dir, e.Name+Ext))
		if err != nil {
			t.Errorf("block %q: %v", e.Name, err)
			continue
		}
		c, err := scimitar.ParseHeader(e.Data)
		if err != nil {
			t.Errorf("block %q: container does not parse: %v", e.Name, err)
			continue
		}
		payload, err := c.Payload()
		if err != nil {
			t.Errorf("block %q: payload unreadable: %v", e.Name, err)
			continue
		}
		if !bytes.Equal(payload, doc) {
			t.Errorf("block %q: built payload does not match the source document (%d vs %d bytes)",
				e.Name, len(payload), len(doc))
		}
	}
}

// TestReferenceCXBRoundTripsAndValidates checks ACB_CXB_REFERENCE, pointed at
// a single .cxb FILE, against the format itself rather than against any
// hardcoded value:
//
//   - the trailer identifier is a CRC-32 the file can be checked against
//     itself (recomputed CRC over the file with the identifier zeroed must
//     equal what the file's own trailer states);
//   - every block is a well-formed scimitar container whose declared chunk
//     sizes sum to its total, and whose compressed chunks carry a correct
//     Adler-32;
//   - every block decompresses, and rebuilding an archive from exactly what
//     was decompressed reproduces the original file byte for byte -- the
//     strongest proof the codec is faithful;
//   - every decompressed block passes the same reflection-schema check the
//     server runs at startup.
func TestReferenceCXBRoundTripsAndValidates(t *testing.T) {
	path, isDir := resolveReference(t)
	if isDir {
		t.Skipf("%s=%s is a directory, not a file", EnvReference, path)
	}

	data, err := os.ReadFile(path)
	if err != nil {
		t.Fatalf("reading %s: %v", path, err)
	}

	archive, err := cxb.Parse(data)
	if err != nil {
		t.Fatalf("Parse: %v", err)
	}

	if stated, ok := trailerIDUint(t, archive.TrailerID); ok {
		if recomputed := cxb.TrailerCRC(data); recomputed != stated {
			t.Errorf("trailer id %d does not match the file's own recomputed CRC-32 %d", stated, recomputed)
		}
	}

	tmpDir := t.TempDir()
	var rebuiltEntries []cxb.Entry
	for _, e := range archive.Entries {
		c, err := scimitar.ParseHeader(e.Data)
		if err != nil {
			t.Fatalf("block %q: container does not parse: %v", e.Name, err)
		}

		var total uint32
		for i, ch := range c.Chunks {
			total += ch.Size
			if ch.Flag != 0 {
				if got := scimitar.Adler32(ch.Data); got != ch.Checksum {
					t.Errorf("block %q chunk %d: Adler32 = %08x, container says %08x", e.Name, i, got, ch.Checksum)
				}
			}
		}
		if total != c.Header.TotalSize {
			t.Errorf("block %q: chunks total %d, header declares %d", e.Name, total, c.Header.TotalSize)
		}

		payload, err := c.Payload()
		if err != nil {
			t.Fatalf("block %q: does not decompress: %v", e.Name, err)
		}
		if err := os.WriteFile(filepath.Join(tmpDir, e.Name+Ext), payload, 0o644); err != nil {
			t.Fatalf("block %q: writing extracted payload: %v", e.Name, err)
		}

		rebuiltBlock, err := scimitar.BuildCompressed(payload)
		if err != nil {
			t.Fatalf("block %q: rebuilding: %v", e.Name, err)
		}
		rebuiltEntries = append(rebuiltEntries, cxb.Entry{Name: e.Name, Data: rebuiltBlock})
	}

	rebuilt, err := cxb.Build(&cxb.Archive{Entries: rebuiltEntries, TrailerRest: archive.TrailerRest})
	if err != nil {
		t.Fatalf("Build: %v", err)
	}
	if !bytes.Equal(rebuilt, data) {
		offset := -1
		for i := range rebuilt {
			if i >= len(data) || rebuilt[i] != data[i] {
				offset = i
				break
			}
		}
		t.Errorf("rebuilt archive differs from %s at byte offset %d (%d vs %d bytes)",
			path, offset, len(rebuilt), len(data))
	}

	validateAgainstSchema(t, tmpDir)
}
