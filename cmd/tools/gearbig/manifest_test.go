package main

import (
	"strings"
	"testing"

	"github.com/comradesean/acb-server/internal/gearbig"
)

// tiny archive: a name list plus two files, laid out in a known order.
func manifestArchive(t *testing.T) *gearbig.Archive {
	t.Helper()
	a := &gearbig.Archive{Version: 111, ID: 1, Hashed: true}
	a.Files = []gearbig.File{
		{Name: gearbig.FileListName, Offset: 100, Data: []byte("x"), Size: 1},
		{Name: "Main/Main.feu", Offset: 200, Data: []byte("feu-data"), Size: 8},
		{Name: "UplayFonts/Arial.ffd", Offset: 300, Data: []byte("font"), Size: 4},
	}
	return a
}

const manifestDoc = `<?xml version="1.0"?><Packages><Package>` +
	`<BigFile Size="999">Main.pkz.cpf</BigFile><FileList>` +
	`<File Size="8">Main\Main.feu</File>` +
	`<File Size="4">Main\..\UplayFonts\Arial.ffd</File>` +
	`</FileList></Package></Packages>`

// A manifest naming the same files, in the same order, at the same sizes.
func TestManifestAgreeing(t *testing.T) {
	a := manifestArchive(t)
	if bad := manifestCheck(a, []byte(manifestDoc), 999); len(bad) != 0 {
		t.Errorf("a correct manifest was rejected: %v", bad)
	}
}

// The two ways it broke in practice: a stale size, and an order that no longer
// matches because entries moved in the data region.
func TestManifestCatchesDrift(t *testing.T) {
	a := manifestArchive(t)

	stale := strings.Replace(manifestDoc, `<File Size="4">`, `<File Size="3">`, 1)
	if bad := manifestCheck(a, []byte(stale), 999); len(bad) == 0 {
		t.Error("a stale declared size was not caught")
	}

	// Move Main.feu behind the font, as an appended entry used to do.
	a.Files[1].Offset = 400
	if bad := manifestCheck(a, []byte(manifestDoc), 999); len(bad) == 0 {
		t.Error("a layout order the manifest does not match was not caught")
	}

	a.Files[1].Offset = 200
	if bad := manifestCheck(a, []byte(manifestDoc), 1000); len(bad) == 0 {
		t.Error("a wrong archive length was not caught")
	}
}

// Rewriting keeps whatever spelling the original generator used, because the
// same file is written `Main\Main.feu` in one place and `Main\..\UplayFonts\...`
// in another, and guessing would churn the document.
func TestManifestRewriteKeepsSpelling(t *testing.T) {
	a := manifestArchive(t)
	out, err := writeManifest(a, []byte(manifestDoc), 999)
	if err != nil {
		t.Fatalf("rewriting: %v", err)
	}
	if string(out) != manifestDoc {
		t.Errorf("rewriting an agreeing manifest changed it:\n got %s\nwant %s", out, manifestDoc)
	}

	// A file the manifest has never seen gets a name derived from the archive's.
	a.Files = append(a.Files, gearbig.File{Name: "PS3/X.png", Offset: 500, Data: []byte("png"), Size: 3})
	out, err = writeManifest(a, []byte(manifestDoc), 999)
	if err != nil {
		t.Fatalf("rewriting with a new entry: %v", err)
	}
	if !strings.Contains(string(out), `<File Size="3">Main\..\PS3\X.png</File>`) {
		t.Errorf("a new entry was not written in the manifest's own convention:\n%s", out)
	}
	if bad := manifestCheck(a, out, 999); len(bad) != 0 {
		t.Errorf("the rewritten manifest does not agree: %v", bad)
	}
}

// The path spellings the manifest uses all have to resolve to archive names.
func TestManifestNameResolution(t *testing.T) {
	for written, want := range map[string]string{
		`Main\Main.feu`:                "Main/Main.feu",
		`Main\Bitmaps/uplay_logo.png`:  "Main/Bitmaps/uplay_logo.png",
		`Main\..\UplayFonts\Arial.ffd`: "UplayFonts/Arial.ffd",
		`PS3/X.png`:                    "PS3/X.png",
	} {
		if got := manifestName(written); got != want {
			t.Errorf("%s resolved to %s, want %s", written, got, want)
		}
	}
}
