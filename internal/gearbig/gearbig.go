// Package gearbig reads and writes GEAR BigFile archives.
//
// It is the container Ubisoft's Gear engine packs loose files into, and the
// Uplay browser uses it twice: the disc carries UPlayBrowserMedia.ubf as one,
// and the overlay downloads Main.pkz.cpf, which is the same container inside a
// zlib stream.
//
// The layout, recovered by reading both archives:
//
//	0x00  char[16]        "[ GEAR BigFile ]"
//	0x10  u32             version, 111 in both
//	0x14  u32             magic, 0xAA080004
//	0x18  u32             entry count
//	0x1C  u32             identifier, differs per archive
//	0x20  count × u64 LE  file offsets
//	      count × u32 LE  file sizes
//	      ...             padding to the first file
//	      file data
//
// Everything is little endian despite the PS3 being big endian, which is
// consistent with the rest of this title's data.
//
// Entries are named by a file list stored as one of the entries: a CRLF
// separated list holding exactly count names, itself included. The list is in
// **data layout order** rather than index order, so the k-th name describes the
// k-th entry when entries are sorted by offset. Checking declared extensions
// against file magic confirms this on the disc archive with no mismatches.
//
// Sizes are authoritative rather than derivable. The archives tile their data
// region with no overlap, so a size can usually be inferred from the next
// offset, but the disc archive has one entry followed by slack, which that
// method would silently overstate.
package gearbig

import (
	"bytes"
	"compress/zlib"
	"encoding/binary"
	"fmt"
	"hash/crc32"
	"io"
	"sort"
	"strings"

	"github.com/comradesean/acb-server/internal/zlibexact"
)

// Magic is the 16-byte tag every archive opens with.
const Magic = "[ GEAR BigFile ]"

// magicWord is the constant at 0x14. Its meaning is unknown; it is identical in
// both archives and is checked only to catch a file that is not one of these.
const magicWord uint32 = 0xAA080004

// FileListName is the entry holding the names of all the others.
const FileListName = "FileList.txt"

const headerSize = 0x20

// File is one entry.
type File struct {
	// Name comes from the file list. It is empty when the archive has no
	// list, or fewer names than entries.
	Name string

	// Offset and Size are as recorded in the index, so that an archive can be
	// written back exactly as it was read.
	Offset uint64
	Size   uint32

	// Hash is CRC-32 of Name, as the archive records it, and Flag is the
	// entry's byte from the array that follows the hashes. See Archive.Hashed.
	Hash uint32
	Flag byte

	Data []byte
}

// Archive is a parsed BigFile.
type Archive struct {
	Version uint32
	ID      uint32

	// Files are in index order, which is not the order their data appears in.
	Files []File

	// Padding is whatever lies between the end of the index and the first
	// file, when that region is not the name table described below. It is
	// preserved rather than regenerated.
	Padding []byte

	// Hashed records that the region after the index is the archive's name
	// table, and that File.Hash and File.Flag hold it.
	//
	// That region is not padding. It is `count` little-endian u32s -- CRC-32
	// of each entry's name, exactly as the name appears in FileList.txt --
	// followed by `count` bytes, zero in every archive here. **The index is
	// sorted by that hash**, which is what makes a name lookup a binary
	// search, and it is why index order looks unrelated to layout order.
	//
	// Treating it as opaque is safe only while the entry count and the names
	// never change. Adding an entry without rebuilding it leaves a table of
	// the old length: the reader takes `count` hashes out of a shorter array,
	// every lookup past the insertion point resolves to the wrong entry, and
	// the failure is silent because the wrong entry is still a valid file. One
	// symptom was UplayFonts/Arial_2.png -- a font atlas page -- resolving to
	// a grey rectangle, so every glyph on that page drew as a solid block.
	Hashed bool

	// Compressed records that the archive arrived wrapped in zlib, so that
	// writing it back can wrap it again.
	Compressed bool

	// raw and source are the archive exactly as it arrived: the compressed
	// stream, and the bytes inside it. Keeping both lets an unmodified archive
	// be written back as the identical file rather than re-encoded, which
	// matters because our deflate does not reproduce the original's. See
	// Deflate.
	raw    []byte
	source []byte
}

// DefaultLevel is the zlib level the shipped archives were made with.
//
// It is not a guess: compressing the downloaded package with C zlib at level 6
// reproduces the original file byte for byte, sha1 and all, and no other level
// comes close -- 5 gives 2,095,645 bytes and 7 gives 2,092,047 against the
// original's 2,092,945.
const DefaultLevel = 6

// Deflate wraps an archive in a zlib stream.
//
// It uses internal/zlibexact rather than compress/zlib, because the standard
// library's flate is a different implementation and matches C zlib at no level
// -- its 6 and even its 9 are both larger than zlib's 6. Byte-exactness is what
// lets a repacked archive be indistinguishable from one the original tools
// made.
//
// It is a variable so a caller can substitute a different encoder.
var Deflate = func(archive []byte) ([]byte, error) {
	return zlibexact.Compress(archive, DefaultLevel)
}

// Inflate returns the archive bytes with any zlib wrapper removed, and whether
// there was one.
//
// This is the form a round trip is measured against: the bytes as the game sees
// them, rather than the stream they arrived in.
func Inflate(raw []byte) ([]byte, bool, error) {
	if len(raw) < 2 || raw[0] != 0x78 {
		return raw, false, nil
	}
	zr, err := zlib.NewReader(bytes.NewReader(raw))
	if err != nil {
		return nil, false, fmt.Errorf("gearbig: opening the zlib stream: %w", err)
	}
	defer zr.Close()

	inflated, err := io.ReadAll(zr)
	if err != nil {
		return nil, false, fmt.Errorf("gearbig: inflating: %w", err)
	}
	return inflated, true, nil
}

// Read parses an archive, transparently inflating a zlib-wrapped one.
func Read(raw []byte) (*Archive, error) {
	original := raw
	raw, compressed, err := Inflate(raw)
	if err != nil {
		return nil, err
	}

	if len(raw) < headerSize || string(raw[:16]) != Magic {
		return nil, fmt.Errorf("gearbig: not a GEAR BigFile")
	}
	version := binary.LittleEndian.Uint32(raw[0x10:])
	if got := binary.LittleEndian.Uint32(raw[0x14:]); got != magicWord {
		return nil, fmt.Errorf("gearbig: unexpected magic %#08x, want %#08x", got, magicWord)
	}
	count := binary.LittleEndian.Uint32(raw[0x18:])
	id := binary.LittleEndian.Uint32(raw[0x1C:])

	indexEnd := headerSize + int(count)*8 + int(count)*4
	if indexEnd > len(raw) {
		return nil, fmt.Errorf("gearbig: index of %d entries does not fit in %d bytes", count, len(raw))
	}

	a := &Archive{Version: version, ID: id, Compressed: compressed, Files: make([]File, count)}
	if compressed {
		a.raw, a.source = original, raw
	}
	for i := range a.Files {
		off := binary.LittleEndian.Uint64(raw[headerSize+8*i:])
		size := binary.LittleEndian.Uint32(raw[headerSize+int(count)*8+4*i:])
		if off+uint64(size) > uint64(len(raw)) {
			return nil, fmt.Errorf("gearbig: entry %d runs past the end of the archive", i)
		}
		a.Files[i] = File{Offset: off, Size: size, Data: raw[off : off+uint64(size)]}
	}

	first := firstOffset(a.Files)
	if first < uint64(indexEnd) {
		return nil, fmt.Errorf("gearbig: file data overlaps the index")
	}

	// The region after the index is the name table when it is exactly five
	// bytes per entry: a u32 hash each, then a byte each. Anything else is a
	// shape this does not know, and is carried through untouched.
	region := raw[indexEnd:first]
	if len(region) == int(count)*5 {
		a.Hashed = true
		for i := range a.Files {
			a.Files[i].Hash = binary.LittleEndian.Uint32(region[4*i:])
			a.Files[i].Flag = region[int(count)*4+i]
		}
	} else {
		a.Padding = region
	}

	a.nameFiles()
	return a, nil
}

// nameFiles applies the file list, which is in layout order.
func (a *Archive) nameFiles() {
	list := a.fileList()
	if list == nil {
		return
	}
	names := splitList(list)
	if len(names) != len(a.Files) {
		// A list that does not account for every entry is not one we
		// understand, and guessing an alignment would mislabel files.
		return
	}
	for k, i := range a.layoutOrder() {
		a.Files[i].Name = names[k]
	}
}

// fileList returns the contents of the entry holding the names, or nil.
//
// It is found by content: no field points at it, and it is not at a fixed
// index -- entry 9 in the disc archive, entry 5 in the downloaded one. Nor is
// it at a fixed position within itself, since one archive lists its own name
// last and the other first.
//
// The test is what makes the entry what it is: a text blob of CRLF separated
// names, one per entry including itself, and naming itself among them.
func (a *Archive) fileList() []byte {
	for _, f := range a.Files {
		if !looksTextual(f.Data) {
			continue
		}
		names := splitList(f.Data)
		if len(names) != len(a.Files) {
			continue
		}
		for _, n := range names {
			if n == FileListName {
				return f.Data
			}
		}
	}
	return nil
}

func looksTextual(b []byte) bool {
	limit := min(len(b), 512)
	for _, c := range b[:limit] {
		if c == 0 {
			return false
		}
	}
	return true
}

func splitList(b []byte) []string {
	var out []string
	for _, line := range strings.Split(string(b), "\r\n") {
		if line = strings.TrimSpace(line); line != "" {
			out = append(out, line)
		}
	}
	return out
}

// layoutOrder returns entry indices sorted by where their data sits.
func (a *Archive) layoutOrder() []int {
	order := make([]int, len(a.Files))
	for i := range order {
		order[i] = i
	}
	sort.Slice(order, func(x, y int) bool {
		return a.Files[order[x]].Offset < a.Files[order[y]].Offset
	})
	return order
}

func firstOffset(files []File) uint64 {
	var first uint64 = ^uint64(0)
	for _, f := range files {
		if f.Offset < first {
			first = f.Offset
		}
	}
	if first == ^uint64(0) {
		return 0
	}
	return first
}

// Write serialises the archive.
//
// Offsets are honoured as recorded rather than recomputed, so an archive read
// and written back is byte-identical. A caller that has changed a file's length
// must call Relayout first and accept that the result is a different archive.
func (a *Archive) Write() ([]byte, error) {
	count := len(a.Files)
	indexEnd := headerSize + count*8 + count*4

	region := a.Padding
	if a.Hashed {
		region = make([]byte, count*5)
		for i, f := range a.Files {
			binary.LittleEndian.PutUint32(region[4*i:], f.Hash)
			region[count*4+i] = f.Flag
		}
	}

	total := indexEnd + len(region)
	for _, f := range a.Files {
		if int(f.Size) != len(f.Data) {
			return nil, fmt.Errorf("gearbig: %s declares %d bytes but holds %d; call Relayout", f.Name, f.Size, len(f.Data))
		}
		if end := int(f.Offset) + len(f.Data); end > total {
			total = end
		}
	}

	out := make([]byte, total)
	copy(out, Magic)
	binary.LittleEndian.PutUint32(out[0x10:], a.Version)
	binary.LittleEndian.PutUint32(out[0x14:], magicWord)
	binary.LittleEndian.PutUint32(out[0x18:], uint32(count))
	binary.LittleEndian.PutUint32(out[0x1C:], a.ID)

	for i, f := range a.Files {
		binary.LittleEndian.PutUint64(out[headerSize+8*i:], f.Offset)
		binary.LittleEndian.PutUint32(out[headerSize+count*8+4*i:], f.Size)
	}
	copy(out[indexEnd:], region)
	for _, f := range a.Files {
		copy(out[f.Offset:], f.Data)
	}

	if !a.Compressed {
		return out, nil
	}

	// An archive that came back unchanged is written back as the file it came
	// from. Re-encoding it would produce a valid but different stream, and an
	// archiver that cannot return what it was given is hard to trust.
	if a.raw != nil && bytes.Equal(out, a.source) {
		return a.raw, nil
	}
	return Deflate(out)
}

// Relayout repacks the data region, recomputing every offset and size.
//
// Files keep their layout order, so an archive whose contents are unchanged in
// length comes back byte-identical. One whose contents changed comes back
// valid, which is what makes editing possible at all.
func (a *Archive) Relayout() {
	aux := len(a.Padding)
	if a.Hashed {
		aux = len(a.Files) * 5
	}
	next := uint64(headerSize + len(a.Files)*8 + len(a.Files)*4 + aux)
	for _, i := range a.layoutOrder() {
		a.Files[i].Offset = next
		a.Files[i].Size = uint32(len(a.Files[i].Data))
		next += uint64(len(a.Files[i].Data))
	}
}

// Find returns the entry with a name, or nil.
func (a *Archive) Find(name string) *File {
	for i := range a.Files {
		if a.Files[i].Name == name {
			return &a.Files[i]
		}
	}
	return nil
}

// Replace swaps an entry's contents, keeping its name and position.
//
// The archive must be relaid out afterwards if the length changed, which
// Write will insist on rather than silently corrupt the index.
func (a *Archive) Replace(name string, data []byte) error {
	f := a.Find(name)
	if f == nil {
		return fmt.Errorf("gearbig: no entry named %s", name)
	}
	f.Data = data
	f.Size = uint32(len(data))
	return nil
}

// ReindexByName recomputes every entry's name hash and restores index order.
//
// The archive finds a file by binary-searching the hash table, so the entries
// have to stay sorted by CRC-32 of their names. Adding, removing or renaming
// one invalidates both the hashes and the order, and nothing in the format
// reports it: the count still matches, every entry still holds a real file, and
// the reader simply hands out the wrong one.
//
// Running this on an untouched archive is a no-op, which is what keeps a
// read-then-write round trip byte-exact.
func (a *Archive) ReindexByName() error {
	if !a.Hashed {
		return nil
	}
	for i := range a.Files {
		if a.Files[i].Name == "" {
			return fmt.Errorf("gearbig: entry %d has no name, so its hash cannot be computed", i)
		}
		a.Files[i].Hash = crc32.ChecksumIEEE([]byte(a.Files[i].Name))
	}

	seen := make(map[uint32]string, len(a.Files))
	for _, f := range a.Files {
		if other, dup := seen[f.Hash]; dup {
			return fmt.Errorf("gearbig: %s and %s hash to the same name (%#08x)", other, f.Name, f.Hash)
		}
		seen[f.Hash] = f.Name
	}

	sort.SliceStable(a.Files, func(i, j int) bool { return a.Files[i].Hash < a.Files[j].Hash })
	return nil
}

// Add appends an entry and rebuilds the file list.
//
// The list is one of the entries and has to hold exactly one name per entry
// including itself, so adding a file means rewriting it -- and rewriting it
// changes its own length, which is why this relayouts unconditionally.
func (a *Archive) Add(name string, data []byte) error {
	if a.Find(name) != nil {
		return fmt.Errorf("gearbig: %s is already in the archive", name)
	}
	// Put it after everything already there.
	//
	// Relayout orders the data region by offset, so an entry left at zero sorts
	// to the *front* and pushes every original along. The archive survives that
	// -- its index moves too -- but `Main.pkg` does not: its <File> lines are in
	// layout order and their sizes tile the data region contiguously, so a
	// shifted layout leaves the manifest describing an archive that no longer
	// exists. Appending keeps every existing entry where the manifest says.
	var end uint64
	for _, f := range a.Files {
		if e := f.Offset + uint64(f.Size); e > end {
			end = e
		}
	}
	a.Files = append(a.Files, File{
		Name:   name,
		Offset: end,
		Data:   data,
		Size:   uint32(len(data)),
	})

	if err := a.RebuildFileList(); err != nil {
		return err
	}
	// The list is written in layout order; the index is ordered by name hash.
	// Both have to be right, and only this one can reorder Files, so it runs
	// last -- after which the offsets it disturbed are reassigned.
	if err := a.ReindexByName(); err != nil {
		return err
	}
	a.Relayout()
	return nil
}

// RebuildFileList regenerates the entry holding the names, so that it matches
// the entries actually present.
//
// The list is written in data layout order, which is the order the reader
// expects, so this must run before the final Relayout rather than after.
func (a *Archive) RebuildFileList() error {
	list := a.Find(FileListName)
	if list == nil {
		return fmt.Errorf("gearbig: no %s to rebuild", FileListName)
	}

	// Give the new entries somewhere to sit before ordering by offset: an
	// entry added with no offset would otherwise sort to the front and take
	// the file list's own name with it.
	a.Relayout()

	var b strings.Builder
	for _, i := range a.layoutOrder() {
		b.WriteString(a.Files[i].Name)
		b.WriteString("\r\n")
	}
	list.Data = []byte(b.String())
	list.Size = uint32(len(list.Data))

	a.Relayout()
	return nil
}
