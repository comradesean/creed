// Command gearbig reads, writes and verifies GEAR BigFile archives.
//
//	gearbig list     <archive>             index, offset, size and name of every entry
//	gearbig extract  <archive> <dir>       write every entry, plus the index needed to rebuild
//	gearbig pack     <dir> <archive>       rebuild from a directory produced by extract
//	gearbig verify   <archive>             read and write it back, and report whether it matches
//	gearbig manifest <archive>             rewrite the .pkg beside it to describe the archive
//	gearbig replace  <archive> <entry> <file> <out>  swap one entry's bytes and write the result
//
// The manifest is the .pkg the client reads before the archive, declaring the
// archive's length and every entry's; replace relayouts the archive around the
// new entry, so a swapped file usually needs `gearbig manifest` run on the
// result afterwards.
//
// Archives may be plain or wrapped in zlib, as Main.pkz.cpf is; the wrapper is
// detected on read and reapplied on write.
//
// A note on what "matches" means. The archive itself round-trips byte for byte:
// verify reads one, writes it back and compares. A zlib-wrapped archive is a
// different question, because reproducing a deflate stream exactly needs the
// same encoder the original was made with, and ours is not it. So verify
// compares the archive inside the wrapper, and reports the compressed sizes
// separately rather than pretending they will agree.
package main

import (
	"bytes"
	"crypto/sha1"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"hash/crc32"
	"io/fs"
	"os"
	"path"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"

	"github.com/comradesean/acb-server/internal/gearbig"
)

// indexName holds what extract must remember to rebuild an archive exactly:
// the header fields, the order entries appear in the index, and the padding
// between the index and the data.
const indexName = "gearbig-index.json"

type savedIndex struct {
	Version    uint32   `json:"version"`
	ID         uint32   `json:"id"`
	Compressed bool     `json:"compressed"`
	PaddingHex string   `json:"paddingHex"`
	Order      []string `json:"order"`
	Offsets    []uint64 `json:"offsets"`
	Sizes      []uint32 `json:"sizes"`

	// Hashed says the region after the index is the archive's name table, and
	// Flags is its second half, one byte per entry in index order. The hashes
	// themselves are not stored: they are CRC-32 of the names, so pack
	// recomputes them and re-sorts, which is what keeps the table correct when
	// the entry count changes.
	Hashed bool   `json:"hashed"`
	Flags  []byte `json:"flags,omitempty"`
}

func main() {
	if len(os.Args) < 3 {
		usage()
	}

	var err error
	switch os.Args[1] {
	case "list":
		err = list(os.Args[2])
	case "extract":
		if len(os.Args) < 4 {
			usage()
		}
		err = extract(os.Args[2], os.Args[3])
	case "pack":
		if len(os.Args) < 4 {
			usage()
		}
		err = pack(os.Args[2], os.Args[3])
	case "verify":
		err = verify(os.Args[2])
	case "manifest":
		err = writeManifestFor(os.Args[2])
	case "replace":
		if len(os.Args) < 6 {
			usage()
		}
		err = replace(os.Args[2], os.Args[3], os.Args[4], os.Args[5])
	default:
		usage()
	}

	if err != nil {
		fmt.Fprintln(os.Stderr, "gearbig:", err)
		os.Exit(1)
	}
}

func usage() {
	fmt.Fprintln(os.Stderr, "usage: gearbig list|verify <archive> | extract <archive> <dir> | pack <dir> <archive>\n"+
		"       gearbig manifest <archive>   rewrite the .pkg beside it\n"+
		"       gearbig replace <archive> <entry> <file> <out>")
	os.Exit(2)
}

func read(path string) (*gearbig.Archive, []byte, error) {
	raw, err := os.ReadFile(path)
	if err != nil {
		return nil, nil, err
	}
	a, err := gearbig.Read(raw)
	if err != nil {
		return nil, nil, err
	}
	return a, raw, nil
}

func list(path string) error {
	a, raw, err := read(path)
	if err != nil {
		return err
	}
	fmt.Printf("%s: %d entries, version %d, id %d, %d bytes on disk", filepath.Base(path), len(a.Files), a.Version, a.ID, len(raw))
	if a.Compressed {
		fmt.Print(" (zlib)")
	}
	fmt.Printf("\n%d bytes of padding before the data\n\n", len(a.Padding))

	for i, f := range a.Files {
		name := f.Name
		if name == "" {
			name = "(unnamed)"
		}
		fmt.Printf("%4d  %10d  %9d  %s\n", i, f.Offset, f.Size, name)
	}
	return nil
}

func extract(archive, dir string) error {
	a, _, err := read(archive)
	if err != nil {
		return err
	}

	idx := savedIndex{
		Version:    a.Version,
		ID:         a.ID,
		Compressed: a.Compressed,
		PaddingHex: hex.EncodeToString(a.Padding),
		Hashed:     a.Hashed,
	}
	if a.Hashed {
		idx.Flags = make([]byte, len(a.Files))
		for i, f := range a.Files {
			idx.Flags[i] = f.Flag
		}
	}

	for i, f := range a.Files {
		name := f.Name
		if name == "" {
			name = fmt.Sprintf("unnamed/%04d.bin", i)
		}
		// The names are relative paths using forward slashes; keep the tree.
		out := filepath.Join(dir, filepath.FromSlash(name))
		if !strings.HasPrefix(filepath.Clean(out), filepath.Clean(dir)) {
			return fmt.Errorf("entry %d escapes the output directory: %s", i, name)
		}
		if err := os.MkdirAll(filepath.Dir(out), 0o755); err != nil {
			return err
		}
		if err := os.WriteFile(out, f.Data, 0o644); err != nil {
			return err
		}
		idx.Order = append(idx.Order, name)
		idx.Offsets = append(idx.Offsets, f.Offset)
		idx.Sizes = append(idx.Sizes, f.Size)
	}

	body, err := json.MarshalIndent(idx, "", "  ")
	if err != nil {
		return err
	}
	if err := os.WriteFile(filepath.Join(dir, indexName), body, 0o644); err != nil {
		return err
	}

	fmt.Printf("extracted %d entries to %s\n", len(a.Files), dir)
	return nil
}

func pack(dir, archive string) error {
	body, err := os.ReadFile(filepath.Join(dir, indexName))
	if err != nil {
		return fmt.Errorf("reading %s: %w (was this directory produced by extract?)", indexName, err)
	}
	var idx savedIndex
	if err := json.Unmarshal(body, &idx); err != nil {
		return err
	}
	padding, err := hex.DecodeString(idx.PaddingHex)
	if err != nil {
		return err
	}

	a := &gearbig.Archive{
		Version:    idx.Version,
		ID:         idx.ID,
		Compressed: idx.Compressed,
		Padding:    padding,
		Hashed:     idx.Hashed,
		Files:      make([]gearbig.File, len(idx.Order)),
	}

	changed := false
	for i, name := range idx.Order {
		data, err := os.ReadFile(filepath.Join(dir, filepath.FromSlash(name)))
		if err != nil {
			return err
		}
		if uint32(len(data)) != idx.Sizes[i] {
			changed = true
		}
		var flag byte
		if i < len(idx.Flags) {
			flag = idx.Flags[i]
		}
		a.Files[i] = gearbig.File{
			Name:   name,
			Offset: idx.Offsets[i],
			Size:   uint32(len(data)),
			Flag:   flag,
			Data:   data,
		}
	}

	// A file in the directory that the index does not name is an addition.
	//
	// It cannot simply be appended: the archive's own name list is one of its
	// entries, so adding anything means rewriting that entry, which changes its
	// length and moves everything after it. Add does all of that. Skipping it
	// produces an archive that reads back with every name unresolvable, which
	// is not an error the format reports -- the entries are all still there,
	// just anonymous.
	added, err := addUnindexed(dir, idx.Order, a)
	if err != nil {
		return err
	}
	if len(added) > 0 {
		fmt.Fprintf(os.Stderr, "gearbig: adding %d file(s) the index did not list: %s\n",
			len(added), strings.Join(added, ", "))
	}

	// Only move things when something actually changed length. Leaving the
	// recorded offsets alone is what makes an untouched round trip exact.
	// Adding relaid the archive out already.
	if changed && len(added) == 0 {
		fmt.Fprintln(os.Stderr, "gearbig: a file changed length; recomputing the layout")
		a.Relayout()
	}

	// The name table is what the reader binary-searches, so it has to hold a
	// hash for every entry, in ascending order. This is a no-op on an archive
	// nothing was added to, which is what keeps an untouched round trip exact.
	if err := a.ReindexByName(); err != nil {
		return err
	}

	out, err := a.Write()
	if err != nil {
		return err
	}
	if err := os.WriteFile(archive, out, 0o644); err != nil {
		return err
	}

	fmt.Printf("packed %d entries into %s (%d bytes)\n", len(a.Files), archive, len(out))
	return nil
}

// addUnindexed adds every file under dir that the index does not already name,
// and reports what it added.
//
// The walk is lexical, so the same directory always produces the same archive.
// The index file itself is bookkeeping and never becomes an entry.
func addUnindexed(dir string, indexed []string, a *gearbig.Archive) ([]string, error) {
	known := make(map[string]bool, len(indexed))
	for _, name := range indexed {
		known[name] = true
	}

	var added []string
	err := filepath.WalkDir(dir, func(path string, d fs.DirEntry, err error) error {
		if err != nil || d.IsDir() {
			return err
		}
		rel, err := filepath.Rel(dir, path)
		if err != nil {
			return err
		}
		name := filepath.ToSlash(rel)
		if name == indexName || known[name] {
			return nil
		}
		data, err := os.ReadFile(path)
		if err != nil {
			return err
		}
		if err := a.Add(name, data); err != nil {
			return err
		}
		added = append(added, name)
		return nil
	})
	return added, err
}

// replace swaps one entry's contents and writes a new archive.
//
// This is how a page is substituted: the archive is otherwise the one the
// client already loads, so anything that goes wrong afterwards is attributable
// to the page rather than to the container.
func replace(archive, entry, file, out string) error {
	a, _, err := read(archive)
	if err != nil {
		return err
	}
	data, err := os.ReadFile(file)
	if err != nil {
		return err
	}

	before := a.Find(entry)
	if before == nil {
		return fmt.Errorf("no entry named %s", entry)
	}
	wasSize := before.Size

	if err := a.Replace(entry, data); err != nil {
		return err
	}
	a.Relayout()

	body, err := a.Write()
	if err != nil {
		return err
	}
	if err := os.WriteFile(out, body, 0o644); err != nil {
		return err
	}

	fmt.Printf("%s: %d -> %d bytes\n", entry, wasSize, len(data))
	fmt.Printf("wrote %s (%d bytes)\n", out, len(body))
	return nil
}

func verify(path string) error {
	a, raw, err := read(path)
	if err != nil {
		return err
	}

	// The original archive as the game sees it: the bytes inside any wrapper,
	// read straight from the file rather than reconstructed.
	original, wrapped, err := gearbig.Inflate(raw)
	if err != nil {
		return err
	}

	// Compare the archive itself, which is the part this tool is responsible
	// for. Re-deflating is not expected to reproduce someone else's encoder.
	a.Compressed = false
	rebuilt, err := a.Write()
	if err != nil {
		return err
	}

	fmt.Printf("%s\n", filepath.Base(path))
	fmt.Printf("  entries      %d\n", len(a.Files))
	if wrapped {
		fmt.Printf("  wrapper      zlib, %d bytes on disk\n", len(raw))
	}
	fmt.Printf("  original     %d bytes, sha1 %s\n", len(original), sha(original))
	fmt.Printf("  rebuilt      %d bytes, sha1 %s\n", len(rebuilt), sha(rebuilt))

	if !bytes.Equal(original, rebuilt) {
		return fmt.Errorf("round trip does NOT match")
	}
	fmt.Println("  archive      round trip IDENTICAL")

	if wrapped {
		// And the file as it sits on disk, wrapper included.
		b, err := gearbig.Read(raw)
		if err != nil {
			return err
		}
		whole, err := b.Write()
		if err != nil {
			return err
		}
		fmt.Printf("  file         %d bytes, sha1 %s\n", len(whole), sha(whole))
		if !bytes.Equal(raw, whole) {
			return fmt.Errorf("the compressed file does NOT match: %d bytes out vs %d in", len(whole), len(raw))
		}
		fmt.Println("  file         round trip IDENTICAL")

		// The above can be satisfied by handing back the stream we were given,
		// so it does not on its own show the encoder works. Re-encode from the
		// archive alone and compare that too -- this is the path pack takes,
		// where there is no original stream to return.
		reencoded, err := gearbig.Deflate(original)
		if err != nil {
			return err
		}
		fmt.Printf("  re-encoded   %d bytes, sha1 %s\n", len(reencoded), sha(reencoded))
		if !bytes.Equal(raw, reencoded) {
			return fmt.Errorf("re-encoding does NOT reproduce the original stream")
		}
		fmt.Println("  re-encoded   IDENTICAL (compressor reproduces the original)")
	}

	named := 0
	for _, f := range a.Files {
		if f.Name != "" {
			named++
		}
	}
	fmt.Printf("  named        %d of %d\n", named, len(a.Files))

	// The name table, which nothing above touches.
	//
	// This is the check that matters after an edit, and the one that was
	// missing: an archive whose entry count changed still round-trips, still
	// names every entry, and still hands the reader the wrong file. The table
	// is only correct when every hash is CRC-32 of its own name and the
	// entries are in ascending hash order, because that is what the reader
	// binary-searches.
	if !a.Hashed {
		// A table of the right shape for a different entry count is the
		// signature of an archive that gained or lost a file without being
		// reindexed. Name it precisely rather than shrugging.
		if len(a.Padding)%5 == 0 && len(a.Padding) != 0 {
			return fmt.Errorf("name table holds %d entries but the archive has %d: "+
				"it was not rebuilt when the entry count changed, so names past the "+
				"insertion point resolve to the wrong files",
				len(a.Padding)/5, len(a.Files))
		}
		fmt.Printf("  name table   %d bytes, not %d x 5; a shape this does not parse\n",
			len(a.Padding), len(a.Files))
		return nil
	}
	bad, unsorted := 0, 0
	for i, f := range a.Files {
		if f.Name != "" && f.Hash != crc32.ChecksumIEEE([]byte(f.Name)) {
			bad++
			if bad <= 3 {
				fmt.Printf("  name table   entry %d %q hashes %#08x, table says %#08x\n",
					i, f.Name, crc32.ChecksumIEEE([]byte(f.Name)), f.Hash)
			}
		}
		if i > 0 && f.Hash <= a.Files[i-1].Hash {
			unsorted++
		}
	}
	if bad != 0 || unsorted != 0 {
		return fmt.Errorf("name table is wrong: %d hash mismatches, %d entries out of order -- "+
			"the reader will resolve names to the wrong files", bad, unsorted)
	}
	fmt.Printf("  name table   %d hashes, sorted, every one matches its name\n", len(a.Files))

	// And the manifest beside it, which nothing in the archive can vouch for.
	body, err := os.ReadFile(manifestPath(path))
	if err != nil {
		fmt.Println("  manifest     none beside the archive; not checked")
		return nil
	}
	if problems := manifestCheck(a, body, len(raw)); len(problems) > 0 {
		for i, p := range problems {
			if i == 4 {
				fmt.Printf("  manifest     ... and %d more\n", len(problems)-4)
				break
			}
			fmt.Printf("  manifest     %s\n", p)
		}
		return fmt.Errorf("the manifest does not describe this archive; `gearbig manifest %s` rewrites it", path)
	}
	names, _ := archiveLayout(a)
	fmt.Printf("  manifest     %d files, order and sizes agree\n", len(names))
	return nil
}

func sha(b []byte) string {
	sum := sha1.Sum(b)
	return hex.EncodeToString(sum[:])
}

// The manifest is the .pkg beside the archive: the file the client reads first,
// which declares the archive's length and every entry's, in layout order.
//
// Nothing in the archive points at it and nothing in it points back, so the two
// drift silently. That has cost two builds: an entry whose declared size was
// four bytes stale after config.xml gained ",ps3", and a set of added files that
// packed at the front of the data region and shifted every original entry out
// from under the manifest's ordering. Neither is visible in the archive, which
// is why manifestCheck runs as part of verify.
type manifestEntry struct {
	Size int
	Name string // as written, e.g. `Main\Bitmaps/foo.png`
	At   int    // byte offset of the size digits, for rewriting in place
	Len  int
}

var fileLine = regexp.MustCompile(`<File Size="(\d+)">([^<]+)</File>`)
var bigFileLine = regexp.MustCompile(`<BigFile Size="(\d+)">`)

// manifestName is the archive entry a manifest line refers to.
//
// Paths are written relative to Main: an entry inside it is `Main\rest`, and one
// beside it is `Main\..\Other\rest`. Separators are inconsistent -- the original
// generator emitted whatever its source paths used -- so both are normalised.
func manifestName(written string) string {
	return path.Clean(strings.ReplaceAll(written, `\`, "/"))
}

// manifestWrite is the reverse, for an entry the manifest does not yet list.
func manifestWrite(name string) string {
	if rest, ok := strings.CutPrefix(name, "Main/"); ok {
		return `Main\` + rest
	}
	return `Main\..\` + strings.ReplaceAll(name, "/", `\`)
}

func parseManifest(body []byte) (entries []manifestEntry, big manifestEntry, err error) {
	m := bigFileLine.FindSubmatchIndex(body)
	if m == nil {
		return nil, big, fmt.Errorf("no <BigFile Size=...> in the manifest")
	}
	n, _ := strconv.Atoi(string(body[m[2]:m[3]]))
	big = manifestEntry{Size: n, At: m[2], Len: m[3] - m[2]}

	for _, f := range fileLine.FindAllSubmatchIndex(body, -1) {
		n, _ := strconv.Atoi(string(body[f[2]:f[3]]))
		entries = append(entries, manifestEntry{
			Size: n,
			Name: string(body[f[4]:f[5]]),
			At:   f[2],
			Len:  f[3] - f[2],
		})
	}
	return entries, big, nil
}

// archiveLayout is the order and sizes a manifest has to agree with: the data
// region in offset order, with the name list itself left out because the
// manifest does not list it.
func archiveLayout(a *gearbig.Archive) (names []string, sizes []int) {
	type row struct {
		off  uint64
		size int
		name string
	}
	var rows []row
	for _, f := range a.Files {
		if f.Name == gearbig.FileListName {
			continue
		}
		rows = append(rows, row{f.Offset, len(f.Data), f.Name})
	}
	sort.Slice(rows, func(i, j int) bool { return rows[i].off < rows[j].off })
	for _, r := range rows {
		names = append(names, r.name)
		sizes = append(sizes, r.size)
	}
	return names, sizes
}

// manifestCheck reports every way the manifest disagrees with the archive.
func manifestCheck(a *gearbig.Archive, body []byte, archiveBytes int) []string {
	entries, big, err := parseManifest(body)
	if err != nil {
		return []string{err.Error()}
	}
	var bad []string
	if big.Size != archiveBytes {
		bad = append(bad, fmt.Sprintf("declares the archive as %d bytes; it is %d", big.Size, archiveBytes))
	}
	names, sizes := archiveLayout(a)
	if len(entries) != len(names) {
		bad = append(bad, fmt.Sprintf("lists %d files; the archive holds %d besides %s",
			len(entries), len(names), gearbig.FileListName))
	}
	for i, e := range entries {
		if i >= len(names) {
			bad = append(bad, fmt.Sprintf("[%d] %s is past the end of the archive", i, e.Name))
			continue
		}
		if got := manifestName(e.Name); got != names[i] {
			bad = append(bad, fmt.Sprintf("[%d] lists %s where the archive has %s", i, got, names[i]))
			continue
		}
		if e.Size != sizes[i] {
			bad = append(bad, fmt.Sprintf("[%d] %s declared %d, actually %d", i, names[i], e.Size, sizes[i]))
		}
	}
	return bad
}

// writeManifest rewrites a manifest so it describes the archive.
//
// Sizes and order come from the archive; names already present keep exactly the
// spelling the original generator used, because they are matched by their
// resolved path rather than their text. Only an entry the manifest has never
// seen gets a name derived here.
func writeManifest(a *gearbig.Archive, body []byte, archiveBytes int) ([]byte, error) {
	entries, big, err := parseManifest(body)
	if err != nil {
		return nil, err
	}
	spelling := make(map[string]string, len(entries))
	for _, e := range entries {
		spelling[manifestName(e.Name)] = e.Name
	}

	names, sizes := archiveLayout(a)
	var list strings.Builder
	for i, n := range names {
		written, ok := spelling[n]
		if !ok {
			written = manifestWrite(n)
		}
		fmt.Fprintf(&list, `<File Size="%d">%s</File>`, sizes[i], written)
	}

	// Splice the rebuilt list in, and the archive's length, leaving every other
	// byte of the document alone.
	out := make([]byte, 0, len(body)+len(list.String()))
	first, last := entries[0], entries[len(entries)-1]
	lineStart := bytes.LastIndex(body[:first.At], []byte("<File "))
	lineEnd := last.At + last.Len
	if k := bytes.Index(body[lineEnd:], []byte("</File>")); k >= 0 {
		lineEnd += k + len("</File>")
	}
	out = append(out, body[:lineStart]...)
	out = append(out, list.String()...)
	out = append(out, body[lineEnd:]...)

	// The BigFile size sits before the list, so its offset is still valid.
	out = append(out[:big.At], append([]byte(strconv.Itoa(archiveBytes)), out[big.At+big.Len:]...)...)
	return out, nil
}

// manifestPath is the .pkg beside an archive, by the naming the client uses.
func manifestPath(archive string) string {
	return strings.TrimSuffix(archive, ".pkz.cpf") + ".pkg"
}

// writeManifestFor rewrites the manifest next to an archive.
func writeManifestFor(archive string) error {
	raw, err := os.ReadFile(archive)
	if err != nil {
		return err
	}
	a, err := gearbig.Read(raw)
	if err != nil {
		return err
	}
	p := manifestPath(archive)
	body, err := os.ReadFile(p)
	if err != nil {
		return fmt.Errorf("reading the manifest: %w", err)
	}
	out, err := writeManifest(a, body, len(raw))
	if err != nil {
		return err
	}
	if err := os.WriteFile(p, out, 0o644); err != nil {
		return err
	}
	names, _ := archiveLayout(a)
	fmt.Printf("%s: %d files, archive %d bytes\n", filepath.Base(p), len(names), len(raw))
	if bad := manifestCheck(a, out, len(raw)); len(bad) > 0 {
		return fmt.Errorf("the rewritten manifest still disagrees: %s", bad[0])
	}
	fmt.Println("  agrees with the archive")
	return nil
}
