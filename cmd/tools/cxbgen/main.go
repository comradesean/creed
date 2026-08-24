// Command cxbgen builds game settings archives.
//
// The client asks for an archive whose name encodes its own replication schema
// version, so no archive from another build will be accepted. That experiment
// concluded: the server now assembles the accepted archive itself at startup
// (internal/settings), and this tool remains as the RE apparatus that got
// there (docs/methodology.md) -- kept for regenerating any rung of the ladder
// if the client's acceptance ever needs to be probed again.
//
// The strategies form a ladder from least to most content. Running them in
// order and watching where the client's behaviour changes is what identified
// which part is actually checked.
package main

import (
	"flag"
	"fmt"
	"os"
	"path/filepath"
	"strings"

	"github.com/comradesean/acb-server/internal/cxb"
	"github.com/comradesean/acb-server/internal/scimitar"
)

// blockNames are the settings blocks, in the order the reference archive lists
// them. Every one corresponds to a replication class named in the game binary.
var blockNames = []string{
	"abilitymanagermulti",
	"communityinfo",
	"custommanagermulti",
	"gamemodemanagermulti",
	"gamemodeparams_advwanted",
	"gamemodeparams_teamwanted",
	"gamemodeparams_vip",
	"gamemodeparams_wanted_2",
	"gamemode_advwanted",
	"gamemode_teamwanted",
	"gamemode_vip",
	"gamemode_wanted_2",
	"globalparams",
	"levelxpmanager",
	"mapmanagermulti",
	"scorebonusmanager",
}

// cleanModes are the four game modes this build actually asks for, named by
// gamemodemanagermulti. There is no "free" -- that mode is not in the list, so
// its blocks were never requested and have been removed from the asset tree.
// Four more modes referenced bricks this build lacks and have been dropped
// from the asset tree entirely (they are preserved in TODO/1.05/degraded-modes/),
// and "advteamwanted" was dropped as update-era content the retail 1.0 service
// never offered, so "clean" and "xml" produce the same archive; the distinction
// is kept only because a future build's assets might not be clean.
var cleanModes = []string{
	"advwanted",
	"teamwanted",
	"vip",
	"wanted_2",
}

// isGameModeBlock reports whether a block is one of the hand-authored game mode
// documents, as opposed to a reflection block.
func isGameModeBlock(name string) bool {
	return strings.HasPrefix(name, "gamemode_") || strings.HasPrefix(name, "gamemodeparams_")
}

// keepBlock reports whether a block belongs in a "clean" archive: every
// reflection block, plus only those game modes this build can express.
func keepBlock(name string) bool {
	if !isGameModeBlock(name) {
		return true
	}
	for _, m := range cleanModes {
		if name == "gamemode_"+m || name == "gamemodeparams_"+m {
			return true
		}
	}
	return false
}

func main() {
	var (
		strategy = flag.String("strategy", "names", "empty, names, copy, xml, clean, or trim")
		xmlDir   = flag.String("xml", "", "directory of <block>.xml files, for the xml strategy")
		from     = flag.String("from", "", "archive to copy blocks from, for the copy strategy")
		out      = flag.String("out", "", "output path (required)")
		trailer  = flag.String("trailer", "", "trailer identifier")
		describe = flag.String("describe", "", "describe an existing archive and exit")
	)
	flag.Parse()

	if *describe != "" {
		if err := describeArchive(*describe); err != nil {
			fail(err)
		}
		return
	}
	if *out == "" {
		fail(fmt.Errorf("-out is required"))
	}

	archive, err := build(*strategy, *from, *xmlDir, *trailer)
	if err != nil {
		fail(err)
	}

	data, err := cxb.Build(archive)
	if err != nil {
		fail(err)
	}

	// Round-trip what we produced. An archive the parser cannot read is
	// certainly one the client cannot read.
	if _, err := cxb.Parse(data); err != nil {
		fail(fmt.Errorf("generated archive does not parse: %w", err))
	}

	if err := os.MkdirAll(filepath.Dir(*out), 0o755); err != nil {
		fail(err)
	}
	if err := os.WriteFile(*out, data, 0o644); err != nil {
		fail(err)
	}

	fmt.Printf("wrote %s: %d blocks, %d bytes\n", *out, len(archive.Entries), len(data))
	for _, e := range archive.Entries {
		fmt.Printf("  %-32s %d\n", e.Name, len(e.Data))
	}
}

func build(strategy, from, xmlDir, trailer string) (*cxb.Archive, error) {
	a := &cxb.Archive{TrailerID: trailer}

	switch strategy {
	case "empty":
		// Nothing but a directory terminator. Tests whether the client needs
		// any settings at all, or will fall back to built-in defaults.
		return a, nil

	case "names":
		// Every block present but empty. Tests whether the client checks that
		// the blocks it expects exist, separately from their contents.
		for _, n := range blockNames {
			a.Entries = append(a.Entries, cxb.Entry{Name: n})
		}
		return a, nil

	case "copy":
		// Real blocks from another build's archive under a new name. Tests
		// whether the contents are checked against this build's schema, as
		// opposed to merely being well formed.
		if from == "" {
			return nil, fmt.Errorf("the copy strategy needs -from")
		}
		data, err := os.ReadFile(from)
		if err != nil {
			return nil, err
		}
		src, err := cxb.Parse(data)
		if err != nil {
			return nil, fmt.Errorf("parsing %s: %w", from, err)
		}
		a.Entries = src.Entries
		if trailer == "" {
			a.TrailerID = src.TrailerID
		}
		a.TrailerRest = src.TrailerRest
		return a, nil

	case "trim":
		// The reference archive's own blocks, still compressed exactly as the
		// game shipped them, with only the modes this build cannot express
		// removed.
		//
		// This needs no compressor, because nothing is re-encoded. It is the
		// cheapest way to test the schema conclusion without also changing the
		// container encoding, which the xml strategies necessarily do.
		if from == "" {
			return nil, fmt.Errorf("the trim strategy needs -from")
		}
		data, err := os.ReadFile(from)
		if err != nil {
			return nil, err
		}
		src, err := cxb.Parse(data)
		if err != nil {
			return nil, fmt.Errorf("parsing %s: %w", from, err)
		}
		for _, e := range src.Entries {
			if keepBlock(e.Name) {
				a.Entries = append(a.Entries, e)
			}
		}
		if trailer == "" {
			a.TrailerID = src.TrailerID
		}
		a.TrailerRest = src.TrailerRest
		return a, nil

	case "clean", "xml":
		// clean drops the game modes this build cannot express; xml includes
		// everything.
		// Real settings, authored as XML and wrapped the way the game wraps
		// them. Each block is one XML document in a Scimitar container.
		//
		// The containers are written with stored chunks; the CompressionLZO2A
		// argument only sets the codec the header declares, matching the
		// reference archive. This strategy existed to answer whether the
		// client accepts a stored chunk, and it does -- the server now serves
		// stored chunks in production -- and a compressor exists too
		// (scimitar.BuildCompressed, an LZSS despite the LZO2A label) should
		// compressed candidates ever be needed.
		if xmlDir == "" {
			return nil, fmt.Errorf("the xml strategy needs -xml")
		}
		for _, name := range blockNames {
			if strategy == "clean" && !keepBlock(name) {
				continue
			}
			doc, err := os.ReadFile(filepath.Join(xmlDir, name+".xml"))
			if err != nil {
				return nil, fmt.Errorf("reading block %q: %w", name, err)
			}
			wrapped, err := scimitar.Build(doc, scimitar.CompressionLZO2A)
			if err != nil {
				return nil, fmt.Errorf("wrapping block %q: %w", name, err)
			}
			a.Entries = append(a.Entries, cxb.Entry{Name: name, Data: wrapped})
		}
		return a, nil

	default:
		return nil, fmt.Errorf("unknown strategy %q", strategy)
	}
}

func describeArchive(path string) error {
	data, err := os.ReadFile(path)
	if err != nil {
		return err
	}
	a, err := cxb.Parse(data)
	if err != nil {
		return err
	}

	fmt.Printf("%s: %d bytes, %d blocks, trailer %q\n", filepath.Base(path), len(data), len(a.Entries), a.TrailerID)
	for _, e := range a.Entries {
		fmt.Printf("  %-32s offset %-8d size %d\n", e.Name, e.Offset, e.Size)
	}
	return nil
}

func fail(err error) {
	fmt.Fprintln(os.Stderr, "error:", err)
	os.Exit(1)
}
