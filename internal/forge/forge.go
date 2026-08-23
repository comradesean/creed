// Package forge reads the Scimitar .forge archives that hold the game data.
//
// The layout below was recovered by inspecting the Assassin's Creed
// Brotherhood PS3 discs. All fields are little endian, even on PS3.
//
// File header, at offset 0:
//
//	 0  char   magic[8]      "scimitar"
//	 8  byte   _             always 0, terminating the magic
//	 9  uint32 version       25 on Brotherhood
//	13  uint64 indexOffset   where the index starts, 0x416 on every disc file
//	21  uint64 dataOffset    where the payload region starts, 0x1000
//	29  uint32 _             always 1
//
// The index is a pair of chained descriptors followed by the entry table.
// Relative to indexOffset:
//
//	0x00  uint32 count       number of entries
//	0x04  uint32 _           1
//	0x08  uint64 _           0
//	0x10  uint64 _           ~0
//	0x18  uint32 capacity    5000
//	0x1c  uint32 _           1
//	0x20  uint64 next        points at indexOffset+0x28
//	0x28  uint32 count       the count again
//	0x2c  uint32 _           1
//	0x30  uint64 table       points at indexOffset+0x58, the entry table
//	0x38  uint64 _           ~0
//
// Each entry in the table is 16 bytes:
//
//	0  uint64 offset   where the entry's block starts in the file
//	8  uint32 key      the file's 32-bit identifier
//	12 uint32 size     the raw size of the block, header included
//
// The block at that offset opens with the ASCII magic "FILEDATA" followed by
// a NUL-terminated name, then a fixed-size record and the payload, which is
// compressed. Names are stored in the clear, so listing an archive needs no
// decompression at all.
package forge

import (
	"encoding/binary"
	"errors"
	"fmt"
	"io"
	"os"
)

const (
	// Magic opens every archive.
	Magic = "scimitar"

	// BlockMagic opens every entry's block.
	BlockMagic = "FILEDATA"

	headerLen    = 33
	entryLen     = 16
	entryTableAt = 0x58
	maxNameLen   = 128
)

// ErrMalformed means the file is not a Scimitar archive.
var ErrMalformed = errors.New("forge: malformed archive")

// Entry is one file in the archive.
type Entry struct {
	// Offset is where the entry's block starts in the file.
	Offset int64

	// Name is the block's own name, read from its FILEDATA header. It is
	// empty for the few blocks that do not carry one.
	Name string

	// Key is the file's 32-bit identifier.
	Key uint32

	// Size is the block's raw size in bytes, FILEDATA header included.
	Size uint32
}

// Archive is an opened .forge file. Close it when done.
type Archive struct {
	// Version is the format version, 25 on Brotherhood.
	Version uint32

	// IndexOffset and DataOffset come from the file header.
	IndexOffset, DataOffset uint64

	// Entries are the files, in index order.
	Entries []Entry

	f    *os.File
	size int64
}

// Open reads an archive's header and index. Payloads are left on disk.
func Open(path string) (*Archive, error) {
	f, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	a, err := newArchive(f)
	if err != nil {
		f.Close()
		return nil, err
	}
	return a, nil
}

// Close releases the underlying file.
func (a *Archive) Close() error { return a.f.Close() }

// Size is the archive's length in bytes.
func (a *Archive) Size() int64 { return a.size }

func newArchive(f *os.File) (*Archive, error) {
	info, err := f.Stat()
	if err != nil {
		return nil, err
	}

	var head [headerLen]byte
	if _, err := io.ReadFull(io.NewSectionReader(f, 0, headerLen), head[:]); err != nil {
		return nil, fmt.Errorf("%w: short header: %v", ErrMalformed, err)
	}
	if string(head[:8]) != Magic {
		return nil, fmt.Errorf("%w: magic is %q, want %q", ErrMalformed, head[:8], Magic)
	}

	a := &Archive{
		Version:     binary.LittleEndian.Uint32(head[9:]),
		IndexOffset: binary.LittleEndian.Uint64(head[13:]),
		DataOffset:  binary.LittleEndian.Uint64(head[21:]),
		f:           f,
		size:        info.Size(),
	}
	if a.IndexOffset >= uint64(a.size) {
		return nil, fmt.Errorf("%w: index offset %#x past end of file", ErrMalformed, a.IndexOffset)
	}

	var idx [0x40]byte
	if _, err := f.ReadAt(idx[:], int64(a.IndexOffset)); err != nil {
		return nil, fmt.Errorf("%w: short index: %v", ErrMalformed, err)
	}
	count := binary.LittleEndian.Uint32(idx[0:])
	table := binary.LittleEndian.Uint64(idx[0x30:])

	// The table pointer is absolute and has always been indexOffset+0x58. The
	// two ways it can disagree are treated differently: a pointer outside the
	// file is plainly garbage and is silently replaced with the known offset,
	// but an in-range pointer that still differs describes a layout this
	// reader has never seen, and it refuses rather than guess.
	if table < a.IndexOffset || table >= uint64(a.size) {
		table = a.IndexOffset + entryTableAt
	}
	if want := a.IndexOffset + entryTableAt; table != want {
		return nil, fmt.Errorf("%w: entry table at %#x, want %#x", ErrMalformed, table, want)
	}
	if int64(table)+int64(count)*entryLen > a.size {
		return nil, fmt.Errorf("%w: %d entries do not fit", ErrMalformed, count)
	}

	raw := make([]byte, int(count)*entryLen)
	if _, err := f.ReadAt(raw, int64(table)); err != nil {
		return nil, fmt.Errorf("%w: short entry table: %v", ErrMalformed, err)
	}
	a.Entries = make([]Entry, count)
	for i := range a.Entries {
		r := raw[i*entryLen:]
		a.Entries[i] = Entry{
			Offset: int64(binary.LittleEndian.Uint64(r)),
			Key:    binary.LittleEndian.Uint32(r[8:]),
			Size:   binary.LittleEndian.Uint32(r[12:]),
		}
	}
	return a, nil
}

// ReadNames fills in every entry's Name from its block header.
func (a *Archive) ReadNames() error {
	buf := make([]byte, len(BlockMagic)+maxNameLen)
	for i := range a.Entries {
		e := &a.Entries[i]
		if e.Offset < 0 || e.Offset+int64(len(buf)) > a.size {
			continue
		}
		if _, err := a.f.ReadAt(buf, e.Offset); err != nil {
			return err
		}
		if string(buf[:len(BlockMagic)]) != BlockMagic {
			continue
		}
		e.Name = cstring(buf[len(BlockMagic):])
	}
	return nil
}

// Block returns an entry's raw bytes, which run to the start of the next
// entry, or to the end of the file for the last one. The payload inside is
// compressed; this is the container, not the file.
func (a *Archive) Block(i int) ([]byte, error) {
	if i < 0 || i >= len(a.Entries) {
		return nil, fmt.Errorf("forge: entry %d out of range", i)
	}
	start := a.Entries[i].Offset
	end := a.size
	if i+1 < len(a.Entries) && a.Entries[i+1].Offset > start {
		end = a.Entries[i+1].Offset
	}
	if start < 0 || end > a.size || end < start {
		return nil, fmt.Errorf("%w: entry %d spans %#x..%#x", ErrMalformed, i, start, end)
	}
	b := make([]byte, end-start)
	if _, err := a.f.ReadAt(b, start); err != nil {
		return nil, err
	}
	return b, nil
}

func cstring(b []byte) string {
	for i, c := range b {
		if c == 0 {
			return string(b[:i])
		}
		if c < 0x20 || c > 0x7e {
			return string(b[:i])
		}
	}
	return string(b)
}
