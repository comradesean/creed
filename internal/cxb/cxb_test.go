package cxb

import (
	"bytes"
	"testing"
)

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
