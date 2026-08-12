// Package settings builds a game settings archive from a directory of XML
// documents.
//
// This exists so the server can assemble the archive at startup rather than
// serving a file somebody remembered to generate. The settings are rules people
// edit, and an editing loop that requires a separate build step is one where the
// running server and the files on disk drift apart silently.
//
// The archive it produces uses stored chunks, so no compressor is needed. The
// client chooses per chunk: ReadChunkHeader at 0x1074cf4 branches on a flag
// byte, and a flag of zero means the payload follows verbatim.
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

// Build assembles an archive from every XML document in dir.
//
// Block order is the directory order of the names, sorted, which is the order
// the reference archive uses. Nothing depends on it -- the client looks blocks
// up by name -- but a stable order makes two builds of the same sources
// byte-identical, which is what lets a change to the output be attributed to a
// change in the input.
func Build(dir string) (*Archive, error) {
	names, err := blockNames(dir)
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
		//
		// The header declares LZO2A because that is what the reference archive
		// declares. Our chunks are all stored and so never reach a codec, but a
		// container that names a codec no chunk uses is inconsistent, and this
		// is the one field where matching the original costs nothing.
		block, err := scimitar.Build(doc, scimitar.CompressionLZO2A)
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
