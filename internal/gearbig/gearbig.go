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
	"io"
	"sort"
	"strings"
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

	Data []byte
}

// Archive is a parsed BigFile.
type Archive struct {
	Version uint32
	ID      uint32

	// Files are in index order, which is not the order their data appears in.
	Files []File

	// Padding is whatever lies between the end of the index and the first
	// file. It is preserved rather than regenerated, because nothing here
	// establishes what the original writer put there.
	Padding []byte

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

// Deflate wraps an archive in a zlib stream.
//
// The archives shipped with this title were produced by stock zlib at level 6,
// its default: compressing the downloaded package with C zlib at that level
// reproduces the original file byte for byte, sha1 and all. Go's
// compress/flate is a different implementation and matches it at no level, so
// this cannot currently regenerate an original stream -- only an equivalent
// one.
//
// It is a variable so that a byte-faithful encoder can replace it without
// touching anything else here.
var Deflate = func(archive []byte) ([]byte, error) {
	var buf bytes.Buffer
	// DefaultCompression is level 6, which is what the originals used. It will
	// not match byte for byte, but it is the right thing to aim at.
	zw, err := zlib.NewWriterLevel(&buf, zlib.DefaultCompression)
	if err != nil {
		return nil, err
	}
	if _, err := zw.Write(archive); err != nil {
		return nil, err
	}
	if err := zw.Close(); err != nil {
		return nil, err
	}
	return buf.Bytes(), nil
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
	a.Padding = raw[indexEnd:first]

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

	total := indexEnd + len(a.Padding)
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
	copy(out[indexEnd:], a.Padding)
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
	next := uint64(headerSize + len(a.Files)*8 + len(a.Files)*4 + len(a.Padding))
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
