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
//
// Every strategy works from the inputs it is given -- a source directory of
// XML documents, an existing archive, a brick list -- and the tool is tied to
// no particular client build. Point it at a build's tree and it builds that
// build's archive.
package main

import (
	"flag"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"strings"

	"github.com/comradesean/acb-server/internal/cxb"
	"github.com/comradesean/acb-server/internal/scimitar"
	"github.com/comradesean/acb-server/internal/settings"
)

// The tool holds no list of blocks or modes of its own. What a build contains
// is a property of the source tree or the archive it is handed, and what a
// build can express is a property of that client's brick set, so both are read
// from the inputs. A second list here would name whichever build was current
// when it was written and go quietly wrong for every other one.

// gbrickElement and gameModeName find the two things a strategy has to know
// about a document. These scan rather than parse: the documents declare
// ISO-8859-1, carry a byte order mark and end in a NUL, and every one of those
// is a decoder special case for no gain here. Anything rigorous is the
// validator's job (internal/settings.Validate), which does parse them.
var (
	gbrickElement = regexp.MustCompile(`<(GBrick_\w+)`)
	gameModeName  = regexp.MustCompile(`<GameModeName value="([^"]*)"`)
)

// modeOf returns the game mode a block belongs to, and whether it is a game
// mode block at all as opposed to a reflection block.
func modeOf(block string) (string, bool) {
	for _, prefix := range []string{"gamemode_", "gamemodeparams_"} {
		if strings.HasPrefix(block, prefix) {
			return strings.TrimPrefix(block, prefix), true
		}
	}
	return "", false
}

// degradedModes names the modes in docs that reference a brick this client
// build has no factory for. Such a mode still loads -- the factory lookup at
// 0x1f108 misses and 0x5231f4 skips the element -- so it appears in the menu
// with those behaviours silently absent, which is what "clean" excludes.
//
// bricks may be nil, in which case nothing is degraded and clean == xml.
func degradedModes(docs map[string][]byte, bricks map[string]bool) map[string]bool {
	out := map[string]bool{}
	if bricks == nil {
		return out
	}
	for block, doc := range docs {
		mode, ok := modeOf(block)
		if !ok || !strings.HasPrefix(block, "gamemode_") {
			continue
		}
		for _, m := range gbrickElement.FindAllSubmatch(doc, -1) {
			if !bricks[string(m[1])] {
				out[mode] = true
			}
		}
	}
	return out
}

// warnUnbuildable reports modes that would be dropped while gamemodemanagermulti
// still names them. That combination is the one thing the client refuses
// outright: the loader's counter never reaches zero, the whole settings load
// fails, and the client returns to the menu saying nothing. A candidate archive
// in that state tells an experiment nothing, so it is worth a word here rather
// than an evening spent wondering why the client went quiet.
func warnUnbuildable(manager []byte, dropped map[string]bool) {
	for _, m := range gameModeName.FindAllSubmatch(manager, -1) {
		if mode := string(m[1]); dropped[mode] {
			fmt.Fprintf(os.Stderr,
				"warning: dropping %q, which gamemodemanagermulti still names -- this archive will fail the client's settings load entirely\n",
				mode)
		}
	}
}

// keepBlock reports whether a block belongs in a "clean" archive: every
// reflection block, plus only those game modes this build can express.
func keepBlock(name string, dropped map[string]bool) bool {
	mode, ok := modeOf(name)
	return !ok || !dropped[mode]
}

// payload decompresses one archive block back to its XML document.
func payload(block []byte) ([]byte, error) {
	c, err := scimitar.ParseHeader(block)
	if err != nil {
		return nil, err
	}
	return c.Payload()
}

// blockSet names the blocks of whichever input was given: a source tree, or an
// existing archive to mirror the block set of.
func blockSet(from, xmlDir string) ([]string, error) {
	switch {
	case xmlDir != "":
		return settings.BlockNames(xmlDir)
	case from != "":
		data, err := os.ReadFile(from)
		if err != nil {
			return nil, err
		}
		src, err := cxb.Parse(data)
		if err != nil {
			return nil, fmt.Errorf("parsing %s: %w", from, err)
		}
		return src.Names(), nil
	default:
		return nil, fmt.Errorf("the names strategy needs -xml or -from to say which blocks to write")
	}
}

// loadBricks reads the brick set the "clean" and "trim" strategies judge modes
// against: the source tree's own gamebricks.txt when it has one, so the set
// belongs to the client build the tree is for, and the given list otherwise.
// Only those two strategies need it, and neither can do its job without it --
// a missing list would silently pass every mode as clean.
func loadBricks(strategy, xmlDir, path string) (map[string]bool, error) {
	if strategy != "clean" && strategy != "trim" {
		return nil, nil
	}
	if xmlDir != "" {
		return settings.LoadBricksFor(xmlDir, path)
	}
	return settings.LoadBricks(path)
}

func main() {
	var (
		strategy = flag.String("strategy", "names", "empty, names, copy, xml, clean, or trim")
		xmlDir   = flag.String("xml", "", "directory of <block>.xml files, for the xml, clean and names strategies")
		from     = flag.String("from", "", "archive to read blocks from, for the copy, trim and names strategies")
		out      = flag.String("out", "", "output path (required)")
		trailer  = flag.String("trailer", "", "trailer identifier")
		describe = flag.String("describe", "", "describe an existing archive and exit")
		bricks   = flag.String("bricks", filepath.Join("docs", "client-gamebricks.txt"),
			"brick list to judge modes against, for the clean and trim strategies;"+
				" a source directory's own "+settings.BricksName+" wins over it")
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

	brickSet, err := loadBricks(*strategy, *xmlDir, *bricks)
	if err != nil {
		fail(fmt.Errorf("brick list: %w", err))
	}

	archive, err := build(*strategy, *from, *xmlDir, *trailer, brickSet)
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

func build(strategy, from, xmlDir, trailer string, bricks map[string]bool) (*cxb.Archive, error) {
	a := &cxb.Archive{TrailerID: trailer}

	switch strategy {
	case "empty":
		// Nothing but a directory terminator. Tests whether the client needs
		// any settings at all, or will fall back to built-in defaults.
		return a, nil

	case "names":
		// Every block present but empty. Tests whether the client checks that
		// the blocks it expects exist, separately from their contents.
		//
		// The set of names comes from whichever input was given: a source tree
		// with -xml, or an existing archive with -from.
		names, err := blockSet(from, xmlDir)
		if err != nil {
			return nil, err
		}
		for _, n := range names {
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
		// An existing archive's own blocks, still compressed exactly as the
		// game shipped them, with only the modes the target build cannot
		// express removed.
		//
		// This needs no compressor, because nothing is re-encoded. It is the
		// cheapest way to test the schema conclusion without also changing the
		// container encoding, which the xml strategies necessarily do. The
		// blocks are decompressed only to read which bricks they name.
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
		docs := map[string][]byte{}
		for _, e := range src.Entries {
			doc, err := payload(e.Data)
			if err != nil {
				return nil, fmt.Errorf("decompressing block %q of %s: %w", e.Name, from, err)
			}
			docs[e.Name] = doc
		}
		dropped := degradedModes(docs, bricks)
		warnUnbuildable(docs["gamemodemanagermulti"], dropped)
		for _, e := range src.Entries {
			if keepBlock(e.Name, dropped) {
				a.Entries = append(a.Entries, e)
			}
		}
		if trailer == "" {
			a.TrailerID = src.TrailerID
		}
		a.TrailerRest = src.TrailerRest
		return a, nil

	case "clean", "xml":
		// Real settings, authored as XML and wrapped the way the game wraps
		// them. Each block is one XML document in a Scimitar container, and
		// every document in the directory becomes a block.
		//
		// xml takes the tree as it stands; clean additionally drops the modes
		// that reference bricks the target build lacks. On a tree that has
		// already had those modes removed the two produce the same archive,
		// which is the case for everything shipped today -- the distinction
		// earns its keep on a tree that has not been pruned, such as one
		// freshly decoded from another build's archive.
		//
		// The containers are written with stored chunks; the CompressionLZO2A
		// argument only sets the codec the header declares, matching the
		// reference archive. This strategy existed to answer whether the
		// client accepts a stored chunk, and it does -- the server now serves
		// stored chunks in production -- and a compressor exists too
		// (scimitar.BuildCompressed, an LZSS despite the LZO2A label) should
		// compressed candidates ever be needed.
		if xmlDir == "" {
			return nil, fmt.Errorf("the %s strategy needs -xml", strategy)
		}
		names, err := settings.BlockNames(xmlDir)
		if err != nil {
			return nil, err
		}
		if len(names) == 0 {
			return nil, fmt.Errorf("no %s documents in %s", settings.Ext, xmlDir)
		}
		docs := map[string][]byte{}
		for _, name := range names {
			doc, err := os.ReadFile(filepath.Join(xmlDir, name+settings.Ext))
			if err != nil {
				return nil, fmt.Errorf("reading block %q: %w", name, err)
			}
			docs[name] = doc
		}

		dropped := map[string]bool{}
		if strategy == "clean" {
			dropped = degradedModes(docs, bricks)
			warnUnbuildable(docs["gamemodemanagermulti"], dropped)
		}

		for _, name := range names {
			if !keepBlock(name, dropped) {
				continue
			}
			wrapped, err := scimitar.Build(docs[name], scimitar.CompressionLZO2A)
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
