package uplay

import (
	"bytes"
	"context"
	"fmt"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"testing"

	"github.com/comradesean/acb-server/internal/gearbig"
)

// samplePackage builds a package shaped like the real one: a config document
// with the settings the overlay reads, a start page, and a file list.
func samplePackage(t *testing.T) []byte {
	t.Helper()

	config := "<?xml version=\"1.0\"?>\r\n<data>\r\n\t<config>\r\n" +
		"\t\t<inBrowser>1</inBrowser>\r\n" +
		"\t\t<webServiceBaseUrl></webServiceBaseUrl>\r\n" +
		"\t\t<dynContentBaseUrl></dynContentBaseUrl>\r\n" +
		"\t</config>\r\n\t<carousel>\r\n\t\t<item>\r\n" +
		"\t\t\t<data>{bought_rewards}</data>\r\n" +
		strings.Repeat("\t\t\t<value></value>\r\n", 30) +
		"\t\t</item>\r\n\t</carousel>\r\n</data>"

	a := &gearbig.Archive{Version: 111, ID: 1, Compressed: true}
	add := func(name string, data []byte) {
		a.Files = append(a.Files, gearbig.File{Name: name, Data: data, Size: uint32(len(data))})
	}
	add(gearbig.FileListName, nil)
	add("Main/config.xml", []byte(config))
	add("Main/Main.feu", append([]byte("UEF\x08"), bytes.Repeat([]byte{0xAB}, 4096)...))
	if err := a.RebuildFileList(); err != nil {
		t.Fatal(err)
	}
	out, err := a.Write()
	if err != nil {
		t.Fatal(err)
	}
	return out
}

// A path that escapes the content prefix must be refused. This handler joins
// the request path onto a directory and, when fetching is on, onto a URL as
// well, so a traversal here would read arbitrary files and mirror arbitrary
// URLs into the tree.
func TestContentPathRefusesEscapes(t *testing.T) {
	bad := []string{
		"/u/Uplay/../../etc/passwd",
		"/u/Uplay/Packages/../../../../etc/passwd",
		"/u/Uplay/",
		"/somewhere/else",
		// Refused even though it would have resolved to somewhere harmless.
		// The overlay never sends one, so accepting it only widens what the
		// handler can be talked into.
		"/u/Uplay/Packages/../Games/x.png",
		// A literal backslash has no "/" in it, so the old check -- splitting
		// only on "/" -- let it through as one opaque segment. filepath.Join
		// treats "\" as a separator on Windows, so this escaped c.Dir there
		// even though nothing here looks like ".." to a slash-only check.
		`/u/Uplay/..\..\..\Windows\System32\config\SAM`,
		`/u/Uplay/Packages\..\..\secrets.txt`,
	}
	for _, p := range bad {
		if rel, ok := contentPath(p); ok {
			t.Errorf("contentPath(%q) = %q, accepted; want refused", p, rel)
		}
	}

	good := map[string]string{
		"/u/Uplay/Packages/1.0.1/Main.pkg":     "Packages/1.0.1/Main.pkg",
		"/u/Uplay/Packages/1.0.1/Main.pkz.cpf": "Packages/1.0.1/Main.pkz.cpf",
		"/u/Uplay/Games/ACB/rewards/r1.jpg":    "Games/ACB/rewards/r1.jpg",
	}
	for p, want := range good {
		rel, ok := contentPath(p)
		if !ok {
			t.Errorf("contentPath(%q) refused; want %q", p, want)
			continue
		}
		if rel != want {
			t.Errorf("contentPath(%q) = %q, want %q", p, rel, want)
		}
	}
}

// A mirrored file is served without reaching upstream. Once the overlay's
// package is on disk the server must not depend on someone else's CDN.
func TestMirroredContentIsServedLocally(t *testing.T) {
	dir := t.TempDir()
	want := []byte("<Packages/>")
	if err := writeMirror(filepath.Join(dir, "Packages/1.0.1/Main.pkg"), want); err != nil {
		t.Fatal(err)
	}

	// An upstream that fails the test if it is consulted.
	upstream := httptest.NewServer(http.HandlerFunc(func(http.ResponseWriter, *http.Request) {
		t.Error("went upstream for a file that is mirrored")
	}))
	defer upstream.Close()

	mux := http.NewServeMux()
	NewContent(dir, upstream.URL, discardLogger()).Mount(mux)

	rec := httptest.NewRecorder()
	mux.ServeHTTP(rec, httptest.NewRequest(http.MethodGet, ContentPrefix+"Packages/1.0.1/Main.pkg", nil))

	if rec.Code != http.StatusOK {
		t.Fatalf("status = %d, want 200", rec.Code)
	}
	if rec.Body.String() != string(want) {
		t.Errorf("body = %q, want %q", rec.Body.String(), want)
	}
}

// A file fetched from upstream is written to the mirror, so the next run works
// without the network.
func TestFetchedContentIsMirrored(t *testing.T) {
	dir := t.TempDir()
	want := []byte("payload")

	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/Packages/1.0.1/Main.pkz.cpf" {
			t.Errorf("upstream asked for %q", r.URL.Path)
		}
		w.Write(want)
	}))
	defer upstream.Close()

	mux := http.NewServeMux()
	NewContent(dir, upstream.URL, discardLogger()).Mount(mux)

	rec := httptest.NewRecorder()
	mux.ServeHTTP(rec, httptest.NewRequest(http.MethodGet, ContentPrefix+"Packages/1.0.1/Main.pkz.cpf", nil))

	if rec.Code != http.StatusOK {
		t.Fatalf("status = %d, want 200", rec.Code)
	}
	got, err := os.ReadFile(filepath.Join(dir, "Packages", "1.0.1", "Main.pkz.cpf"))
	if err != nil {
		t.Fatalf("the fetched file was not mirrored: %v", err)
	}
	if string(got) != string(want) {
		t.Errorf("mirrored %q, want %q", got, want)
	}
}

// With fetching disabled the server must not reach the network at all.
func TestUpstreamCanBeDisabled(t *testing.T) {
	mux := http.NewServeMux()
	NewContent(t.TempDir(), "", discardLogger()).Mount(mux)

	rec := httptest.NewRecorder()
	mux.ServeHTTP(rec, httptest.NewRequest(http.MethodGet, ContentPrefix+"Packages/1.0.1/Main.pkg", nil))

	if rec.Code != http.StatusNotFound {
		t.Errorf("status = %d, want %d", rec.Code, http.StatusNotFound)
	}
}

// The manifest declares the payload's compressed length, so the client is told
// in advance how many bytes to expect. If the two disagree the package is
// rejected, and the symptom is simply that nothing changes -- which is what
// happened when the payload was built twice, from a map whose iteration order
// Go randomises.
func TestManifestAgreesWithThePayloadItDescribes(t *testing.T) {
	dir := t.TempDir()

	pkz := samplePackage(t)
	manifest := []byte(`<Packages><Package><BigFile Size="1">Main.pkz.cpf</BigFile>` +
		`<FileList><File Size="1">Main\Main.feu</File></FileList></Package></Packages>`)

	if err := writeMirror(filepath.Join(dir, "Packages/1.0.1/Main.pkz.cpf"), pkz); err != nil {
		t.Fatal(err)
	}
	if err := writeMirror(filepath.Join(dir, "Packages/1.0.1/Main.pkg"), manifest); err != nil {
		t.Fatal(err)
	}

	c := NewContent(dir, "", discardLogger())
	c.Vars = &PatchVars{WebServiceBaseURL: "http://example.invalid/ws/"}
	// Enough assets that a randomised order would almost certainly differ
	// between two builds.
	c.PageAssets = map[string][]byte{}
	for i := range 12 {
		c.PageAssets[fmt.Sprintf("Bitmaps/asset%02d.png", i)] = bytes.Repeat([]byte{byte(i)}, 64+i)
	}

	mux := http.NewServeMux()
	c.Mount(mux)

	// The manifest is fetched first, exactly as the overlay does it.
	recPkg := httptest.NewRecorder()
	mux.ServeHTTP(recPkg, httptest.NewRequest(http.MethodGet, ContentPrefix+"Packages/1.0.1/Main.pkg", nil))
	recCpf := httptest.NewRecorder()
	mux.ServeHTTP(recCpf, httptest.NewRequest(http.MethodGet, ContentPrefix+"Packages/1.0.1/Main.pkz.cpf", nil))

	declared := regexp.MustCompile(`<BigFile Size="(\d+)"`).FindSubmatch(recPkg.Body.Bytes())
	if declared == nil {
		t.Fatal("no BigFile size in the served manifest")
	}
	want, err := strconv.Atoi(string(declared[1]))
	if err != nil {
		t.Fatal(err)
	}
	if got := recCpf.Body.Len(); got != want {
		t.Errorf("manifest declares %d bytes, payload is %d", want, got)
	}
}

// Two servers given the same inputs must produce the same package.
//
// Caching makes one run self-consistent, which is what stops a client being
// told the wrong length. Determinism is the separate property: without it a
// restart silently changes the bytes, so a package cached or compared against
// an earlier run no longer matches, and the cause -- Go randomising map
// iteration over the asset set -- is invisible from the outside.
func TestPackageBuildIsDeterministic(t *testing.T) {
	pkz := samplePackage(t)

	build := func() []byte {
		dir := t.TempDir()
		if err := writeMirror(filepath.Join(dir, "Packages/1.0.1/Main.pkz.cpf"), pkz); err != nil {
			t.Fatal(err)
		}
		c := NewContent(dir, "", discardLogger())
		c.Vars = &PatchVars{WebServiceBaseURL: "http://example.invalid/ws/"}
		c.PageAssets = map[string][]byte{}
		for i := range 16 {
			c.PageAssets[fmt.Sprintf("Main/Bitmaps/asset%02d.png", i)] = bytes.Repeat([]byte{byte(i)}, 64+i)
		}
		c.Page = append([]byte("UEF\x08"), bytes.Repeat([]byte{0xCD}, 2048)...)

		mux := http.NewServeMux()
		c.Mount(mux)
		rec := httptest.NewRecorder()
		mux.ServeHTTP(rec, httptest.NewRequest(http.MethodGet, ContentPrefix+"Packages/1.0.1/Main.pkz.cpf", nil))
		return rec.Body.Bytes()
	}

	first := build()
	for i := range 5 {
		if got := build(); !bytes.Equal(first, got) {
			t.Fatalf("build %d differs: %d bytes vs %d", i+2, len(got), len(first))
		}
	}
}

// The host enumerates the package from the manifest, so a file present in the
// archive but absent from that list is a file it never sees. Adding art without
// listing it is why a substituted page rendered with no background.
func TestAddedAssetsAreListedInTheManifest(t *testing.T) {
	dir := t.TempDir()
	if err := writeMirror(filepath.Join(dir, "Packages/1.0.1/Main.pkz.cpf"), samplePackage(t)); err != nil {
		t.Fatal(err)
	}
	manifest := []byte(`<Packages><Package><BigFile Size="1">Main.pkz.cpf</BigFile>` +
		`<FileList><File Size="1">Main\Main.feu</File></FileList>` +
		`<MovieList /><Wavebanks /></Package></Packages>`)
	if err := writeMirror(filepath.Join(dir, "Packages/1.0.1/Main.pkg"), manifest); err != nil {
		t.Fatal(err)
	}

	c := NewContent(dir, "", discardLogger())
	c.Page = append([]byte("UEF\x08"), bytes.Repeat([]byte{0xCD}, 512)...)
	// Paths are archive paths, verbatim. One inside the page's directory and
	// one outside, because the manifest spells the two differently.
	c.PageAssets = map[string][]byte{
		"Main/Bitmaps/background.png": bytes.Repeat([]byte{1}, 321),
		"UplayFonts/Arial.ffd":        bytes.Repeat([]byte{2}, 654),
	}

	mux := http.NewServeMux()
	c.Mount(mux)
	rec := httptest.NewRecorder()
	mux.ServeHTTP(rec, httptest.NewRequest(http.MethodGet, ContentPrefix+"Packages/1.0.1/Main.pkg", nil))
	got := rec.Body.String()

	for _, want := range []string{
		`<File Size="321">Main\Bitmaps/background.png</File>`,
		`<File Size="654">Main\..\UplayFonts\Arial.ffd</File>`,
	} {
		if !strings.Contains(got, want) {
			t.Errorf("manifest is missing %s\ngot: %s", want, got)
		}
	}
	// The page's own declared size must track the substitution too.
	if !strings.Contains(got, fmt.Sprintf(`<File Size="%d">Main\Main.feu</File>`, len(c.Page))) {
		t.Errorf("Main.feu size was not updated\ngot: %s", got)
	}
}

// The deactivated-panel caption is recaptioned on the way out, and its
// near-namesake beside it is left alone.
//
// The retail table carries both `Carousel_comingsoon` ("Visit us at Uplay.com")
// and `Carousel_comingsoon2` ("Coming Soon"), one line apart. A pattern anchored
// on the name without its closing quote matches both, and the second one is not
// ours to touch -- so the distinct value below is the point of the test, not
// decoration.
func TestTheComingSoonCaptionIsRewritten(t *testing.T) {
	const table = `<?xml version="1.0" encoding="utf-8"?>
<translations>
        <t id="17" name="Button_Cancel" text="Cancel" />
        <t id="42" name="Carousel_comingsoon" text="Visit us at Uplay.com" />
        <t id="6238" name="Carousel_comingsoon2" text="LEAVE ME ALONE" />
</translations>`

	c := NewContent(t.TempDir(), "", slog.New(slog.DiscardHandler))
	got := string(c.transform(context.Background(), "UPlay10/Localized/en-us.xml", []byte(table)))

	if !strings.Contains(got, `name="Carousel_comingsoon" text="`+ComingSoonText+`"`) {
		t.Errorf("the caption was not rewritten\ngot: %s", got)
	}
	if strings.Contains(got, "Visit us at Uplay.com") {
		t.Error("the retail string survived, so the player is still sent to a site that is gone")
	}
	if !strings.Contains(got, `name="Carousel_comingsoon2" text="LEAVE ME ALONE"`) {
		t.Errorf("Carousel_comingsoon2 was rewritten too\ngot: %s", got)
	}
	if !strings.Contains(got, `name="Button_Cancel" text="Cancel"`) {
		t.Errorf("an unrelated entry was disturbed\ngot: %s", got)
	}
}

// A table without the entry is served exactly as it arrived, and a path that is
// not a locale table is not inspected at all.
func TestOnlyLocaleTablesAreRecaptioned(t *testing.T) {
	c := NewContent(t.TempDir(), "", slog.New(slog.DiscardHandler))

	const other = `<translations><t id="1" name="Hello" text="Hello" /></translations>`
	if got := string(c.transform(context.Background(), "UPlay10/Localized/fr-fr.xml", []byte(other))); got != other {
		t.Errorf("a table without the entry was changed\ngot: %s", got)
	}

	for _, rel := range []string{
		"UPlay10/Localized/readme.txt",
		"Games/AC/config.xml",
		"Packages/1.0.1/Main.pkg",
	} {
		if isLocaleTable(rel) {
			t.Errorf("%s was taken for a locale table", rel)
		}
	}
	for _, rel := range []string{"UPlay10/Localized/en-us.xml", "UPlay10/Localized/en-gb.xml"} {
		if !isLocaleTable(rel) {
			t.Errorf("%s was not recognised as a locale table", rel)
		}
	}
}
