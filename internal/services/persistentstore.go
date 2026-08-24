package services

import (
	"fmt"
	"os"
	"path/filepath"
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

	// built is an archive assembled at startup from source documents. When
	// present it answers every request for a settings archive, ahead of
	// anything on disk.
	//
	// Serving what was just built from the sources beats serving a file
	// somebody generated earlier: the settings are rules people edit, and a
	// stale archive on disk is indistinguishable from a current one until a
	// client tells you otherwise.
	built     []byte
	builtFrom string

	mu     sync.Mutex
	warned map[string]bool
}

// SetBuilt installs an archive assembled at startup. from is recorded for the
// log so it is obvious which sources produced what is being served.
func (p *PersistentStore) SetBuilt(data []byte, from string) {
	p.mu.Lock()
	defer p.mu.Unlock()
	p.built, p.builtFrom = data, from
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

// NewPersistentStore builds the service backed by a directory.
//
// A relative directory is resolved against the working directory first and
// then against the executable's own directory and its parent. Running the
// server from a different directory is otherwise indistinguishable from having
// no settings archive at all, and the client's only symptom is being dropped
// back to the menu.
func NewPersistentStore(dir string) *PersistentStore {
	return &PersistentStore{Dir: resolveDir(dir), warned: map[string]bool{}}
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
// to work than none at all.
//
// ok reports whether the item exists at all; source is a human-readable label
// for the log saying where the content came from, and nothing branches on its
// wording.
func (p *PersistentStore) load(ctx *rmc.Context, name string) (content []byte, source string, ok bool) {
	p.mu.Lock()
	built, builtFrom := p.built, p.builtFrom
	p.mu.Unlock()

	if built != nil && isSettingsArchive(name) {
		return built, "built from " + builtFrom, true
	}

	if p.Dir == "" {
		return nil, "no store directory configured", false
	}

	// Refuse anything that would escape the directory. The name comes off the
	// network.
	clean := filepath.Base(filepath.Clean("/" + name))
	if clean == "." || clean == string(filepath.Separator) {
		return nil, "rejected item name", false
	}

	if data, err := os.ReadFile(filepath.Join(p.Dir, clean)); err == nil {
		return data, "exact match", true
	}

	if !strings.HasSuffix(strings.ToLower(clean), ".cxb") {
		p.warnOnce(ctx, name, "item not found and no fallback applies")
		return nil, "not found", false
	}

	matches, _ := filepath.Glob(filepath.Join(p.Dir, "*.cxb"))
	if len(matches) == 0 {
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
