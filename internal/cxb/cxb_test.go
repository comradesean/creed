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
