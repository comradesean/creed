package services

import (
	"bytes"
	"os"
	"path/filepath"
	"testing"
)

// TestNamedBuildsAnswerExactly is the version-selection property: each client
// build gets the archive catalogued under the name it asks for, however the
// C/D/S markers are cased.
func TestNamedBuildsAnswerExactly(t *testing.T) {
	p := NewPersistentStore("")
	p.AddBuilt("gamesettings_C50049_D50041_S6155", []byte("ps3-1.0"), "testdir-a")
	p.AddBuilt("gamesettings_c1380_d873_s6285.cxb", []byte("pc-1.05"), "testdir-b")

	cases := []struct {
		request string
		want    string
	}{
		{"gamesettings_C50049_D50041_S6155.cxb", "ps3-1.0"},
		{"gamesettings_c50049_d50041_s6155.cxb", "ps3-1.0"},
		{"gamesettings_c1380_d873_s6285.cxb", "pc-1.05"},
		{"gamesettings_C1380_D873_S6285.cxb", "pc-1.05"},
	}
	for _, c := range cases {
		got, source, ok := p.load(nil, c.request)
		if !ok || !bytes.Equal(got, []byte(c.want)) {
			t.Errorf("load(%q) = %q, %q, %v; want %q", c.request, got, source, ok, c.want)
		}
	}
}

// TestUnknownBuildIsRefused is the no-cross-version rule: a settings name
// catalogued under no build is not served some other build's archive -- the
// request misses, getItem fails the call, and the log carries the name to
// catalogue.
func TestUnknownBuildIsRefused(t *testing.T) {
	p := NewPersistentStore("")
	p.AddBuilt("gamesettings_C50049_D50041_S6155", []byte("ps3-1.0"), "testdir-a")
	p.AddBuilt("gamesettings_c1380_d873_s6285", []byte("pc-1.05"), "testdir-b")

	if got, source, ok := p.load(nil, "gamesettings_C60257_D99999_S9999.cxb"); ok {
		t.Fatalf("unknown build was served %q from %q; want a refusal", got, source)
	}
}

// TestAnonymousBuildStillAnswersEverything preserves the original single-tree
// behaviour: one build, no name, serving whatever settings name is asked.
func TestAnonymousBuildStillAnswersEverything(t *testing.T) {
	p := NewPersistentStore("")
	p.SetBuilt([]byte("only"), "testdir")

	got, _, ok := p.load(nil, "gamesettings_C60257_D1_S1.cxb")
	if !ok || !bytes.Equal(got, []byte("only")) {
		t.Fatalf("anonymous build did not answer: %q, %v", got, ok)
	}
}

// TestFolderBeatsFileAndUnknownIsRefused pins the resolution order for one
// requested name: an extracted source folder (a named build) answers first, a
// .cxb file of the requested name in the settings directory answers when no
// folder was built for it, and a name with neither is refused outright.
func TestFolderBeatsFileAndUnknownIsRefused(t *testing.T) {
	dir := t.TempDir()
	writeFile := func(name, content string) {
		t.Helper()
		if err := os.WriteFile(filepath.Join(dir, name), []byte(content), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	writeFile("gamesettings_C50049_D50041_S6155.cxb", "file-1.0")
	writeFile("gamesettings_C60257_D1_S6285.cxb", "file-1.05")

	p := NewPersistentStore(dir)
	p.AddBuilt("gamesettings_C50049_D50041_S6155", []byte("folder-1.0"), "sources")

	got, _, ok := p.load(nil, "gamesettings_C50049_D50041_S6155.cxb")
	if !ok || !bytes.Equal(got, []byte("folder-1.0")) {
		t.Errorf("folder did not beat the same-named file: got %q, %v", got, ok)
	}

	got, _, ok = p.load(nil, "gamesettings_C60257_D1_S6285.cxb")
	if !ok || !bytes.Equal(got, []byte("file-1.05")) {
		t.Errorf("the requested .cxb file was not served: got %q, %v", got, ok)
	}

	if got, source, ok := p.load(nil, "gamesettings_C99999_D9_S9999.cxb"); ok {
		t.Errorf("unknown name was served %q from %q; want a refusal", got, source)
	}
}

// TestNonSettingsNamesDoNotFallBack keeps the fallbacks scoped to settings
// archives: an arbitrary missing item stays missing.
func TestNonSettingsNamesDoNotFallBack(t *testing.T) {
	p := NewPersistentStore("")
	p.AddBuilt("gamesettings_C50049_D50041_S6155", []byte("ps3-1.0"), "testdir")

	if _, _, ok := p.load(nil, "somethingelse.bin"); ok {
		t.Fatal("a non-settings item was served from the settings builds")
	}
}
