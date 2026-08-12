package uplay

import (
	"bytes"
	"fmt"
	"io/fs"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"

	"github.com/comradesean/acb-server/internal/gearbig"
)

// MainPageEntry is the page the overlay starts on. Its compiled-in default is
// StartupPackage "Main" and StartupFeuPage "Main/Main.feu", and neither has a
// command-line switch, so the only way to change what it renders is to change
// what lives at that name.
const MainPageEntry = "Main/Main.feu"

// substitutePage swaps the overlay's start page for another one.
//
// The rest of the archive is left as it came, so anything that goes wrong
// afterwards is attributable to the page rather than to the container. The
// disc's own pages are the interesting candidates: each carries the whole
// ActionScript class library -- the service base, the delegates, the URI
// templates -- because every .feu bundles it, so any of them has the client
// code needed to talk to us.
func substitutePage(pkz, page []byte, assets map[string][]byte) ([]byte, error) {
	a, err := gearbig.Read(pkz)
	if err != nil {
		return nil, fmt.Errorf("uplay: reading the package: %w", err)
	}
	if err := a.Replace(MainPageEntry, page); err != nil {
		return nil, fmt.Errorf("uplay: %w", err)
	}

	// Assets are placed at the paths given, verbatim. A page's references are
	// relative to itself -- Bitmaps/bg.png, ../PS3/X.png -- so a page at
	// Main/Main.feu ought to look under Main/. That is what the real store
	// package does. It did not work for a substituted page, and rather than
	// guess again at the rule, the caller decides where files land and can put
	// the same file at several candidate roots at once.
	// Sorted, because Go randomises map iteration and the order decides the
	// layout, the file list and therefore the compressed length. Serving a
	// package whose length differs from the one the manifest declared is how
	// this went wrong once already.
	names := make([]string, 0, len(assets))
	for name := range assets {
		names = append(names, name)
	}
	sort.Strings(names)

	for _, name := range names {
		data := assets[name]
		entry := name
		if a.Find(entry) != nil {
			if err := a.Replace(entry, data); err != nil {
				return nil, err
			}
			continue
		}
		if err := a.Add(entry, data); err != nil {
			return nil, fmt.Errorf("uplay: adding %s: %w", entry, err)
		}
	}

	a.Relayout()
	return a.Write()
}

var (
	bigFileSizeRE = regexp.MustCompile(`(<BigFile Size=")(\d+)(")`)
	mainFeuSizeRE = regexp.MustCompile(`(<File Size=")(\d+)(">Main\\Main\.feu</File>)`)
)

// retitleManifest brings the manifest into line with a substituted page.
//
// Three things change. The archive's compressed length and the page's own
// length are declared there, and so is every file the package contains -- the
// host enumerates the package from this list, so a file present in the archive
// but missing from the manifest is a file it never sees. That is why a
// substituted page rendered without its background: the art was in the archive
// and unlisted.
//
// Existing entries are left exactly as they are and new ones appended, rather
// than regenerating the list. The naming is idiosyncratic -- "Main\Main.feu",
// "Main\Bitmaps/foo.png", "Main\..\UplayFonts\Arial.ffd", mixing separators
// within one path -- and reproducing it wholesale is more risk than the job
// needs.
func retitleManifest(pkg []byte, archiveSize, pageSize int, assets map[string][]byte) []byte {
	out := bigFileSizeRE.ReplaceAll(pkg, []byte("${1}"+strconv.Itoa(archiveSize)+"${3}"))
	out = mainFeuSizeRE.ReplaceAll(out, []byte("${1}"+strconv.Itoa(pageSize)+"${3}"))
	return listAssets(out, assets)
}

// listAssets adds a manifest entry for each asset the package gained.
func listAssets(pkg []byte, assets map[string][]byte) []byte {
	if len(assets) == 0 {
		return pkg
	}
	closing := bytes.Index(pkg, []byte("</FileList>"))
	if closing < 0 {
		return pkg
	}

	names := make([]string, 0, len(assets))
	for name := range assets {
		names = append(names, name)
	}
	sort.Strings(names)

	var add bytes.Buffer
	for _, name := range names {
		entry := manifestName(name)
		if bytes.Contains(pkg, []byte(">"+entry+"</File>")) {
			continue // already listed; its size is unchanged by us
		}
		fmt.Fprintf(&add, `<File Size="%d">%s</File>`, len(assets[name]), entry)
	}

	out := make([]byte, 0, len(pkg)+add.Len())
	out = append(out, pkg[:closing]...)
	out = append(out, add.Bytes()...)
	out = append(out, pkg[closing:]...)
	return out
}

// LoadPage reads a replacement page from disk.
func LoadPage(path string) ([]byte, error) {
	body, err := os.ReadFile(path)
	if err != nil {
		return nil, fmt.Errorf("uplay: reading the replacement page: %w", err)
	}
	// Every disc page starts with this. Catching a wrong file here is far
	// kinder than watching the overlay fail to render and wondering why.
	if len(body) < 4 || string(body[:3]) != "UEF" {
		return nil, fmt.Errorf("uplay: %s is not a .feu page (no UEF magic)", path)
	}
	return body, nil
}

// LoadPageAssets reads a directory of files to add to the package under Main/.
//
// Paths are kept relative to dir, so a tree laid out as the page expects --
// Bitmaps/whatever.png -- lands where its references point. This is how a
// substituted page gets its own art, and how hand-made replacements for missing
// artwork can be dropped in.
func LoadPageAssets(dir string) (map[string][]byte, error) {
	if dir == "" {
		return nil, nil
	}
	out := map[string][]byte{}
	err := filepath.WalkDir(dir, func(path string, d fs.DirEntry, err error) error {
		if err != nil || d.IsDir() {
			return err
		}
		rel, err := filepath.Rel(dir, path)
		if err != nil {
			return err
		}
		body, err := os.ReadFile(path)
		if err != nil {
			return err
		}
		out[filepath.ToSlash(rel)] = body
		return nil
	})
	if err != nil {
		return nil, fmt.Errorf("uplay: reading page assets: %w", err)
	}
	return out, nil
}

// manifestName converts an archive path to the way the manifest spells it.
//
// The manifest names files as the page refers to them, so everything is
// relative to Main/: an archive entry Main/Bitmaps/foo.png is listed as
// "Main\\Bitmaps/foo.png", and one outside that directory, such as
// UplayFonts/Arial.ffd, as "Main\\..\\UplayFonts\\Arial.ffd". The original
// mixes separators within a single path, and this reproduces that rather than
// tidying it.
func manifestName(archivePath string) string {
	if rest, ok := strings.CutPrefix(archivePath, "Main/"); ok {
		return `Main\` + rest
	}
	return `Main\..\` + strings.ReplaceAll(archivePath, "/", `\`)
}
