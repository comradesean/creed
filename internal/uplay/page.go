package uplay

import (
	"fmt"
	"io/fs"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"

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

	// A page's asset references are relative to itself -- Bitmaps/bg.png,
	// ../PS3/X.png -- so a page moved to Main/Main.feu looks for its art under
	// Main/. The package already holds the store's bitmaps there, under
	// different names, which is why a substituted page renders without its
	// background.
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
		entry := "Main/" + name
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

// retitleManifest updates the two sizes the manifest declares that a page swap
// changes: the archive's compressed length, and the page's own.
//
// The other per-file sizes are untouched because nothing else moved.
func retitleManifest(pkg []byte, archiveSize, pageSize int) []byte {
	out := bigFileSizeRE.ReplaceAll(pkg, []byte("${1}"+strconv.Itoa(archiveSize)+"${3}"))
	return mainFeuSizeRE.ReplaceAll(out, []byte("${1}"+strconv.Itoa(pageSize)+"${3}"))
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
