package services

import (
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"sync"

	"github.com/comradesean/acb-server/internal/cxb"
	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

// PersistentStore method IDs.
const MethodPersistentStoreGetItem = 4

// PersistentStore implements protocol 0x18.
//
// The client uses it to fetch the game settings archive whose name it looked up
// through GameInfo. That archive carries the multiplayer configuration, so this
// is the last thing standing between login and the lobby.
type PersistentStore struct {
	// Dir is searched for stored items.
	Dir string

	// built holds the archives assembled at startup from source documents,
	// keyed by the lowercased item name each one answers to. The empty key is
	// the anonymous build: an archive with no name of its own that answers
	// every settings request, which is what a single flat source directory or
	// a raw .cxb file produces.
	//
	// Serving what was just built from the sources beats serving a file
	// somebody generated earlier: the settings are rules people edit, and a
	// stale archive on disk is indistinguishable from a current one until a
	// client tells you otherwise.
	//
	// Named builds exist because the client asks for its archive by a name
	// that encodes its own build (gamesettings_C<code>_D<data>_S<schema>.cxb),
	// so one server facing two client versions must answer each with the
	// archive built for it, not with whichever was built last.
	built map[string]builtArchive

	mu     sync.Mutex
	warned map[string]bool
}

// builtArchive is one archive assembled at startup, and where it came from.
type builtArchive struct {
	data []byte
	from string
}

// SetBuilt installs the anonymous archive assembled at startup: it answers
// every settings request, whatever the name. from is recorded for the log so
// it is obvious which sources produced what is being served.
func (p *PersistentStore) SetBuilt(data []byte, from string) {
	p.mu.Lock()
	defer p.mu.Unlock()
	p.built[""] = builtArchive{data: data, from: from}
}

// AddBuilt installs an archive that answers requests for one item name.
// name may be given with or without the .cxb extension; matching against
// requests is case-insensitive, because the PS3 build capitalises the
// C/D/S markers and the PC build does not.
func (p *PersistentStore) AddBuilt(name string, data []byte, from string) {
	key := strings.ToLower(name)
	if !strings.HasSuffix(key, ".cxb") {
		key += ".cxb"
	}
	p.mu.Lock()
	defer p.mu.Unlock()
	p.built[key] = builtArchive{data: data, from: from}
}

// BuiltNames lists the named builds installed, sorted, for the startup log.
func (p *PersistentStore) BuiltNames() []string {
	p.mu.Lock()
	defer p.mu.Unlock()
	var names []string
	for k := range p.built {
		if k != "" {
			names = append(names, k)
		}
	}
	sort.Strings(names)
	return names
}

// isSettingsArchive reports whether a name asks for the settings archive.
//
// The client builds the name from its own replication schema version, so the
// exact digits differ per build and cannot be predicted here. Matching the
// shape rather than the string is what lets a built archive answer whichever
// build asks -- which is right while we target one build, and is the thing to
// revisit when serving several.
func isSettingsArchive(name string) bool {
	lower := strings.ToLower(name)
	return strings.HasPrefix(lower, "gamesettings_") && strings.HasSuffix(lower, ".cxb")
}

// IsSettingsArchiveName reports whether a name is shaped like a settings
// archive item, with or without the .cxb extension. Exported so the startup
// code recognising per-build source directories applies the same test the
// store applies to requests.
func IsSettingsArchiveName(name string) bool {
	return isSettingsArchive(name) || isSettingsArchive(name+".cxb")
}

// NewPersistentStore builds the service backed by a directory.
//
// A relative directory is resolved against the working directory first and
// then against the executable's own directory and its parent. Running the
// server from a different directory is otherwise indistinguishable from having
// no settings archive at all, and the client's only symptom is being dropped
// back to the menu.
func NewPersistentStore(dir string) *PersistentStore {
	return &PersistentStore{
		Dir:    resolveDir(dir),
		built:  map[string]builtArchive{},
		warned: map[string]bool{},
	}
}

// ResolveDir finds an existing directory among the plausible locations, the
// same way a store directory is resolved. Exported so the settings source
// directory gets the same treatment: running the server from elsewhere should
// not silently change which rules it serves.
func ResolveDir(dir string) string { return resolveDir(dir) }

// resolveDir finds an existing directory among the plausible locations.
func resolveDir(dir string) string {
	if dir == "" || filepath.IsAbs(dir) {
		return dir
	}

	candidates := []string{dir}
	if exe, err := os.Executable(); err == nil {
		exeDir := filepath.Dir(exe)
		candidates = append(candidates,
			filepath.Join(exeDir, dir),
			filepath.Join(filepath.Dir(exeDir), dir),
		)
	}

	for _, c := range candidates {
		if info, err := os.Stat(c); err == nil && info.IsDir() {
			return c
		}
	}
	return dir
}

// Archives lists the settings archives available to serve.
//
// The server reports this at startup: an empty list means the client will be
// handed empty settings and dropped back to the menu, which is worth saying
// before a session rather than after it.
func (p *PersistentStore) Archives() []string {
	matches, _ := filepath.Glob(filepath.Join(p.Dir, "*.cxb"))
	for i, m := range matches {
		matches[i] = filepath.Base(m)
	}
	return matches
}

// SizeOf reports the size of a stored item, so the listing service can
// advertise exactly what will be delivered.
func (p *PersistentStore) SizeOf(name string) (uint32, bool) {
	content, _, ok := p.load(nil, name)
	if !ok {
		return 0, false
	}
	return uint32(len(content)), true
}

// Service returns the RMC registration.
func (p *PersistentStore) Service() *rmc.Service {
	return &rmc.Service{
		Protocol: rmc.ProtoPersistentStore,
		Methods: map[uint32]rmc.MethodHandler{
			MethodPersistentStoreGetItem: p.getItem,
		},
		Names: map[uint32]string{
			MethodPersistentStoreGetItem: "GetItem",
		},
	}
}

// getItem handles GetItem(uint32 unknown, string name).
//
// The reply is the contents followed by a success flag. An item we do not have
// is answered with empty contents and success, because failing the call stops
// the client from proceeding at all, whereas empty settings at least let it
// reach the lobby and show us what it does next.
func (p *PersistentStore) getItem(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	r := qtypes.NewReader(req.Body)

	unknown, err := r.U32()
	if err != nil {
		return nil, fmt.Errorf("reading leading value: %w", err)
	}
	name, err := r.String()
	if err != nil {
		return nil, fmt.Errorf("reading item name: %w", err)
	}

	content, source, _ := p.load(ctx, name)

	attrs := []any{
		"peer", ctx.Peer, "name", name,
		"unknown", unknown, "bytes", len(content), "source", source,
	}
	// Describing the archive proves we served something the client can use,
	// rather than a file that merely has the right name.
	if archive, err := cxb.Parse(content); err == nil {
		attrs = append(attrs, "blocks", len(archive.Entries))
	} else if len(content) > 0 {
		attrs = append(attrs, "parseError", err)
	}
	ctx.Logger().Info("store item requested", attrs...)

	w := qtypes.NewWriter()
	w.Buffer(content)
	w.Bool(true)
	return w.Bytes(), nil
}

// load finds an item, falling back to any settings archive in the directory.
//
// The fallback exists because the archive name encodes the exact build the
// client was compiled from, and a differently versioned archive is more likely
// to work than none at all. A previously uncatalogued client build is expected
// to arrive this way: its first request misses every named build, the fallback
// keeps it alive, and the warning in the log carries the name to catalogue.
//
// ok reports whether the item exists at all; source is a human-readable label
// for the log saying where the content came from, and nothing branches on its
// wording.
func (p *PersistentStore) load(ctx *rmc.Context, name string) (content []byte, source string, ok bool) {
	p.mu.Lock()
	exact, exactOK := p.built[strings.ToLower(name)]
	anon, anonOK := p.built[""]
	fallbackName, fallback, fallbackOK := newestBuild(p.built)
	p.mu.Unlock()

	settings := isSettingsArchive(name)
	if settings {
		if exactOK {
			return exact.data, "built from " + exact.from, true
		}
		if anonOK {
			return anon.data, "built from " + anon.from, true
		}
	}

	if p.Dir != "" {
		// Refuse anything that would escape the directory. The name comes off
		// the network.
		clean := filepath.Base(filepath.Clean("/" + name))
		if clean == "." || clean == string(filepath.Separator) {
			return nil, "rejected item name", false
		}

		if data, err := os.ReadFile(filepath.Join(p.Dir, clean)); err == nil {
			return data, "exact match", true
		}
	}

	if !settings {
		p.warnOnce(ctx, name, "item not found and no fallback applies")
		return nil, "not found", false
	}

	// A settings request nothing matched exactly. A wrong-build archive is
	// more likely to work than none at all, so serve the newest build we
	// have, preferring one assembled from sources over a file lying around.
	if fallbackOK {
		p.warnOnce(ctx, name, fmt.Sprintf(
			"no archive is catalogued under this name; serving %s in its place -- "+
				"if the client accepts it, a source directory under the requested name makes this exact",
			fallbackName))
		return fallback.data, "fallback: built " + fallbackName + " from " + fallback.from, true
	}

	matches, _ := filepath.Glob(filepath.Join(p.Dir, "*.cxb"))
	if p.Dir == "" || len(matches) == 0 {
		p.warnOnce(ctx, name,
			"no settings archive available; serving empty settings, which the lobby may not accept")
		return nil, "not found", false
	}

	data, err := os.ReadFile(matches[0])
	if err != nil {
		return nil, "not found", false
	}
	p.warnOnce(ctx, name, fmt.Sprintf(
		"serving %s in place of the requested archive; it was built for a different revision",
		filepath.Base(matches[0])))
	return data, "fallback: " + filepath.Base(matches[0]), true
}

// newestBuild picks the named build to serve when a settings request matches
// no catalogued name. An unknown name means a client build newer than any we
// have catalogued, so the best guess is the build with the highest schema
// generation -- the S number its name carries. Ties, and names carrying no S
// number, fall back to lexicographic order so the choice is at least stable.
func newestBuild(built map[string]builtArchive) (string, builtArchive, bool) {
	bestName, best := "", builtArchive{}
	bestS := -1
	for name, b := range built {
		if name == "" {
			continue
		}
		s := schemaNumber(name)
		if s > bestS || (s == bestS && name > bestName) {
			bestName, best, bestS = name, b, s
		}
	}
	return bestName, best, bestName != ""
}

// schemaNumber extracts the S number from an archive name, or -1.
func schemaNumber(name string) int {
	i := strings.LastIndex(strings.ToLower(name), "_s")
	if i < 0 {
		return -1
	}
	n := 0
	digits := 0
	for _, c := range name[i+2:] {
		if c < '0' || c > '9' {
			break
		}
		n = n*10 + int(c-'0')
		digits++
	}
	if digits == 0 {
		return -1
	}
	return n
}

// warnOnce reports a substitution a single time per item, since the client
// asks repeatedly.
func (p *PersistentStore) warnOnce(ctx *rmc.Context, name, message string) {
	if ctx == nil {
		return
	}
	p.mu.Lock()
	seen := p.warned[name]
	p.warned[name] = true
	p.mu.Unlock()

	if !seen {
		ctx.Logger().Warn(message, "name", name, "dir", p.Dir)
	}
}
