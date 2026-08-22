package main

import (
	"os"
	"path/filepath"
	"testing"

	"github.com/comradesean/acb-server/internal/gearbig"
)

// fixture writes a small archive, extracts it, and returns the directory.
//
// It is built through the library rather than by hand so that the test is about
// pack's behaviour and not about the container format, which gearbig's own
// tests already cover.
func fixture(t *testing.T) (dir, archive string) {
	t.Helper()

	a := &gearbig.Archive{Version: 111, ID: 4242, Files: []gearbig.File{
		{Name: gearbig.FileListName, Data: []byte("FileList.txt\r\nfirst.bin\r\nsub/second.bin\r\n")},
		{Name: "first.bin", Data: []byte("FIRST")},
		{Name: "sub/second.bin", Data: []byte("SECOND")},
	}}
	for i := range a.Files {
		a.Files[i].Size = uint32(len(a.Files[i].Data))
	}
	a.Relayout()

	raw, err := a.Write()
	if err != nil {
		t.Fatalf("writing the fixture: %v", err)
	}

	base := t.TempDir()
	archive = filepath.Join(base, "in.big")
	if err := os.WriteFile(archive, raw, 0o644); err != nil {
		t.Fatal(err)
	}
	dir = filepath.Join(base, "out")
	if err := extract(archive, dir); err != nil {
		t.Fatalf("extract: %v", err)
	}
	return dir, archive
}

// names reads an archive back and returns what each entry is called.
func names(t *testing.T, path string) map[string]string {
	t.Helper()

	a, _, err := read(path)
	if err != nil {
		t.Fatalf("reading %s: %v", path, err)
	}
	out := map[string]string{}
	for _, f := range a.Files {
		if f.Name == "" {
			t.Errorf("an entry came back unnamed, so the file list does not match the entries")
			continue
		}
		out[f.Name] = string(f.Data)
	}
	return out
}

// A file dropped into an extracted directory has to end up in the archive.
//
// Appending it to the entries is not enough on its own: the list of names is
// itself an entry, so it has to be rewritten, and that changes its length and
// moves everything after it. Getting that wrong produces an archive that still
// reads -- every entry present, every entry anonymous -- which is why this
// checks the names rather than the count.
func TestPackAddsFilesTheIndexDoesNotList(t *testing.T) {
	dir, _ := fixture(t)

	if err := os.WriteFile(filepath.Join(dir, "added.bin"), []byte("NEW"), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(filepath.Join(dir, "deep"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, "deep", "nested.bin"), []byte("NESTED"), 0o644); err != nil {
		t.Fatal(err)
	}

	out := filepath.Join(t.TempDir(), "out.big")
	if err := pack(dir, out); err != nil {
		t.Fatalf("pack: %v", err)
	}

	got := names(t, out)
	want := map[string]string{
		gearbig.FileListName: "",
		"first.bin":          "FIRST",
		"sub/second.bin":     "SECOND",
		"added.bin":          "NEW",
		"deep/nested.bin":    "NESTED",
	}
	if len(got) != len(want) {
		t.Fatalf("archive holds %d named entries, want %d: %v", len(got), len(want), got)
	}
	for name, data := range want {
		body, ok := got[name]
		if !ok {
			t.Errorf("%s is missing from the repacked archive", name)
			continue
		}
		if name != gearbig.FileListName && body != data {
			t.Errorf("%s = %q, want %q", name, body, data)
		}
	}
}

// The bookkeeping file extract leaves behind describes the archive; it is not
// part of it. Packing it in would add an entry that grows every time.
func TestPackDoesNotAddItsOwnIndex(t *testing.T) {
	dir, _ := fixture(t)

	out := filepath.Join(t.TempDir(), "out.big")
	if err := pack(dir, out); err != nil {
		t.Fatalf("pack: %v", err)
	}
	if _, found := names(t, out)[indexName]; found {
		t.Errorf("%s was packed into the archive", indexName)
	}
}

// Adding nothing must still reproduce the archive exactly. This is the property
// that makes the tool safe to run on something we cannot re-download.
func TestPackWithoutAdditionsIsUnchanged(t *testing.T) {
	dir, archive := fixture(t)

	before, err := os.ReadFile(archive)
	if err != nil {
		t.Fatal(err)
	}
	out := filepath.Join(t.TempDir(), "out.big")
	if err := pack(dir, out); err != nil {
		t.Fatalf("pack: %v", err)
	}
	after, err := os.ReadFile(out)
	if err != nil {
		t.Fatal(err)
	}
	if string(before) != string(after) {
		t.Errorf("repacking an untouched directory changed the archive (%d -> %d bytes)",
			len(before), len(after))
	}
}
