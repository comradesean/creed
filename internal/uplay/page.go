package uplay

import (
	"fmt"
	"os"
	"regexp"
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
func substitutePage(pkz, page []byte) ([]byte, error) {
	a, err := gearbig.Read(pkz)
	if err != nil {
		return nil, fmt.Errorf("uplay: reading the package: %w", err)
	}
	if err := a.Replace(MainPageEntry, page); err != nil {
		return nil, fmt.Errorf("uplay: %w", err)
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
