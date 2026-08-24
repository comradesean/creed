// Package settings builds a game settings archive from a directory of XML
// documents.
//
// This exists so the server can assemble the archive at startup rather than
// serving a file somebody remembered to generate. The settings are rules people
// edit, and an editing loop that requires a separate build step is one where the
// running server and the files on disk drift apart silently.
//
// BuildCompressed is the entry point, and what the server calls at startup:
// each block goes into the archive compressed the way the game compresses its
// own, so the result differs from a real archive only in content. The client
// would also accept stored chunks -- ReadChunkHeader at 0x1074cf4 branches on a
// flag byte, and a flag of zero means the payload follows verbatim -- but
// nothing here writes them.
package settings

import (
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strings"

	"github.com/comradesean/acb-server/internal/cxb"
	"github.com/comradesean/acb-server/internal/scimitar"
)

// Ext is the extension a block document carries on disk.
const Ext = ".xml"

// Archive is a built settings archive and what went into it.
type Archive struct {
	// Data is the archive, ready to serve.
	Data []byte

	// Blocks are the block names in the order they were written.
	Blocks []string

	// TrailerID is the identifier the client will verify the file against.
	TrailerID string
}

// referenceOrder is the block order of the reference archive.
//
// Sorting the names does NOT reproduce it -- only 7 of 28 blocks land in the
// same position, because gamemode_ sorts before gamemodemanagermulti while the
// original interleaves them. Nothing observed indexes a block positionally (the
// client resolves them by name through FindBlock at 0x4478b8), so this is not
// known to matter. It is matched anyway, because the goal is an archive that
// differs from a known-good one in as few ways as possible, and an unexplained
// difference is one that has to be ruled out later.
var referenceOrder = []string{
	"abilitymanagermulti",
	"communityinfo",
	"custommanagermulti",
	"gamemodemanagermulti",
	"gamemodeparams_advteamwanted",
	"gamemodeparams_advwanted",
	"gamemodeparams_assassinate",
	"gamemodeparams_catsmice",
	"gamemodeparams_free",
	"gamemodeparams_pacman",
	"gamemodeparams_teamvip",
	"gamemodeparams_teamwanted",
	"gamemodeparams_vip",
	"gamemodeparams_wanted_2",
	"gamemode_advteamwanted",
	"gamemode_advwanted",
	"gamemode_assassinate",
	"gamemode_catsmice",
	"gamemode_free",
	"gamemode_pacman",
	"gamemode_teamvip",
	"gamemode_teamwanted",
	"gamemode_vip",
	"gamemode_wanted_2",
	"globalparams",
	"levelxpmanager",
	"mapmanagermulti",
	"scorebonusmanager",
}

// orderBlocks puts names into the reference archive's order, with anything it
// does not name appended alphabetically so a new block is never silently lost.
func orderBlocks(names []string) []string {
	have := make(map[string]bool, len(names))
	for _, n := range names {
		have[n] = true
	}

	out := make([]string, 0, len(names))
	for _, n := range referenceOrder {
		if have[n] {
			out = append(out, n)
			delete(have, n)
		}
	}

	var extra []string
	for n := range have {
		extra = append(extra, n)
	}
	sort.Strings(extra)
	return append(out, extra...)
}

// BlockNames lists the block documents in dir, in the reference archive's
// order.
//
// This is exported so that a tool building an archive from a source directory
// asks the directory what is in it, the way the server does, instead of
// carrying its own list of block names that goes stale the first time a block
// is added or removed.
func BlockNames(dir string) ([]string, error) {
	names, err := blockNames(dir)
	if err != nil {
		return nil, err
	}
	return orderBlocks(names), nil
}

// BuildCompressed assembles an archive from every XML document in dir, with
// each block compressed the way the game compresses them.
//
// Blocks are written in the reference archive's order; see referenceOrder.
func BuildCompressed(dir string) (*Archive, error) {
	names, err := BlockNames(dir)
	if err != nil {
		return nil, err
	}
	if len(names) == 0 {
		return nil, fmt.Errorf("settings: no %s documents in %s", Ext, dir)
	}

	archive := &cxb.Archive{}
	for _, name := range names {
		doc, err := os.ReadFile(filepath.Join(dir, name+Ext))
		if err != nil {
			return nil, fmt.Errorf("settings: reading block %q: %w", name, err)
		}

		// The payload goes in exactly as it is on disk, trailing NUL included.
		// Every block of the reference archive ends with one, and it is inside
		// the compressed payload rather than framing, so it is content.
		block, err := scimitar.BuildCompressed(doc)
		if err != nil {
			return nil, fmt.Errorf("settings: wrapping block %q: %w", name, err)
		}

		archive.Entries = append(archive.Entries, cxb.Entry{Name: name, Data: block})
	}

	data, err := cxb.Build(archive)
	if err != nil {
		return nil, fmt.Errorf("settings: building archive: %w", err)
	}

	// Read it back the way the client will, so a build that produced something
	// unparseable fails here rather than at a client that cannot say why.
	parsed, err := cxb.Parse(data)
	if err != nil {
		return nil, fmt.Errorf("settings: the archive we built does not parse: %w", err)
	}

	return &Archive{Data: data, Blocks: parsed.Names(), TrailerID: parsed.TrailerID}, nil
}

// blockNames lists the block documents in dir, without their extension.
func blockNames(dir string) ([]string, error) {
	entries, err := os.ReadDir(dir)
	if err != nil {
		return nil, fmt.Errorf("settings: reading %s: %w", dir, err)
	}

	var names []string
	for _, e := range entries {
		if e.IsDir() || !strings.HasSuffix(e.Name(), Ext) {
			continue
		}
		names = append(names, strings.TrimSuffix(e.Name(), Ext))
	}
	sort.Strings(names)
	return names, nil
}
