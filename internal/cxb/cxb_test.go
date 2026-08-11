package cxb

import (
	"bytes"
	"os"
	"testing"
)

// The reference PC server ships a real settings archive. Parsing it is the
// only way to check the layout against something the retail client accepted.
const referenceArchive = "../../ref/acb-rdv/acb-rdv/ACB RDV/bin/x86/Release/gamesettings_c1380_d873_s6285.cxb"

func TestParseReferenceArchive(t *testing.T) {
	data, err := os.ReadFile(referenceArchive)
	if err != nil {
		t.Skipf("reference archive not available: %v", err)
	}

	a, err := Parse(data)
	if err != nil {
		t.Fatalf("Parse: %v", err)
	}

	if len(a.Entries) != 28 {
		t.Errorf("parsed %d entries, want 28", len(a.Entries))
	}

	// The blocks must tile the file exactly; Parse enforces this, so reaching
	// here already proves the directory sizes and the payload agree.
	var total int
	for _, e := range a.Entries {
		if e.Size != len(e.Data) {
			t.Errorf("entry %q: size %d but %d bytes of data", e.Name, e.Size, len(e.Data))
		}
		total += e.Size
	}
	if total != 57324 {
		t.Errorf("blocks total %d bytes, want 57324", total)
	}

	for _, want := range []string{
		"abilitymanagermulti",
		"gamemodemanagermulti",
		"mapmanagermulti",
		"scorebonusmanager",
	} {
		if _, ok := a.Lookup(want); !ok {
			t.Errorf("missing expected block %q", want)
		}
	}

	if a.TrailerID == "" {
		t.Error("trailer identifier not captured")
	}
}

func TestParseRejectsGarbage(t *testing.T) {
	for name, data := range map[string][]byte{
		"empty":        nil,
		"short":        bytes.Repeat([]byte{1}, 10),
		"no directory": bytes.Repeat([]byte{0}, 128),
	} {
		if _, err := Parse(data); err == nil {
			t.Errorf("%s: Parse accepted invalid data", name)
		}
	}
}

// Rebuilding the reference archive byte for byte is the strongest check on the
// writer: it proves the directory layout, the field padding, the trailer and
// the block ordering are all understood, not merely parsed leniently.
func TestBuildReproducesReferenceArchive(t *testing.T) {
	original, err := os.ReadFile(referenceArchive)
	if err != nil {
		t.Skipf("reference archive not available: %v", err)
	}

	a, err := Parse(original)
	if err != nil {
		t.Fatalf("Parse: %v", err)
	}

	rebuilt, err := Build(a)
	if err != nil {
		t.Fatalf("Build: %v", err)
	}

	if !bytes.Equal(rebuilt, original) {
		t.Errorf("rebuilt archive differs: %d bytes vs %d", len(rebuilt), len(original))
		for i := range rebuilt {
			if i >= len(original) || rebuilt[i] != original[i] {
				t.Errorf("first difference at offset %d", i)
				break
			}
		}
	}
}

func TestBuildRejectsOversizedFields(t *testing.T) {
	long := ""
	for len(long) < 40 {
		long += "x"
	}
	if _, err := Build(&Archive{Entries: []Entry{{Name: long}}}); err == nil {
		t.Error("Build accepted a name that does not fit the field")
	}
	if _, err := Build(&Archive{TrailerID: long}); err == nil {
		t.Error("Build accepted a trailer identifier that does not fit")
	}
}

// An archive with no blocks still needs a trailer, or the directory has no end.
func TestBuildEmptyArchiveHasATrailer(t *testing.T) {
	data, err := Build(&Archive{})
	if err != nil {
		t.Fatalf("Build: %v", err)
	}
	if len(data) != entryLen {
		t.Errorf("empty archive is %d bytes, want %d", len(data), entryLen)
	}
}
