// Package cxb reads the game settings archive the client fetches at login.
//
// The file is named gamesettings_C<n>_D<n>_S<n>.cxb, where the numbers are the
// content, data and settings revisions the client was built against, and it
// carries the multiplayer configuration: game modes, abilities, maps, scoring
// and so on.
//
// The layout is a directory of fixed-width records followed by the blocks they
// describe, concatenated in the same order:
//
//	entry[]   { char name[32]; char size[8] }   names and sizes, ASCII, NUL padded
//	trailer   { char id[32];   byte rest[8]  }  ends the directory
//	blocks    the payloads, in directory order
//
// The directory has no count. It ends at the first record whose SIZE field is
// an empty string, which is the trailer: the client's parser at 0x46e064 walks
// records taking strlen of the size field and stops when it is zero. That is
// not the same as "the first name that is not a name" -- a block whose recorded
// size were the string "0" would not terminate it.
package cxb

import (
	"errors"
	"fmt"
	"hash/crc32"
	"strconv"
	"strings"
)

const (
	nameLen = 32
	sizeLen = 8

	// entryLen is one directory record: a name and a size, side by side.
	entryLen = nameLen + sizeLen
)

// ErrMalformed means the file is not a settings archive.
var ErrMalformed = errors.New("cxb: malformed archive")

// Entry is one settings block.
type Entry struct {
	// Name identifies the block, for example "gamemodemanagermulti".
	Name string

	// Size is the block's length in bytes, as recorded in the directory.
	Size int

	// Offset is where the block starts in the file.
	Offset int

	// Data is the block's contents.
	Data []byte
}

// Archive is a decoded settings file.
type Archive struct {
	// Entries are the blocks in directory order.
	Entries []Entry

	// TrailerID is the identifier that terminates the directory, written as a
	// decimal number.
	//
	// It is a CRC-32 of the entire file with its own thirty-two bytes zeroed,
	// and the client verifies it: 0x46e7f4 computes the same CRC over the whole
	// archive and 0x46e7fc rejects the file outright on a mismatch, so the
	// settings never load. Building an archive without recomputing this is a
	// hard failure, not a cosmetic one.
	//
	// Two escape hatches exist. The check is skipped when the field's first
	// byte is NUL (0x46e0a8), and when the parsed value is zero (0x46e0e0).
	TrailerID string

	// TrailerRest is the eight bytes following the trailer identifier.
	TrailerRest []byte
}

// Lookup returns a block by name.
func (a *Archive) Lookup(name string) (Entry, bool) {
	for _, e := range a.Entries {
		if e.Name == name {
			return e, true
		}
	}
	return Entry{}, false
}

// Names lists the block names in order.
func (a *Archive) Names() []string {
	out := make([]string, len(a.Entries))
	for i, e := range a.Entries {
		out[i] = e.Name
	}
	return out
}

func (a *Archive) String() string {
	return fmt.Sprintf("cxb.Archive{%d entries: %s}", len(a.Entries), strings.Join(a.Names(), ", "))
}

// Parse decodes a settings archive.
func Parse(data []byte) (*Archive, error) {
	a := &Archive{}

	pos := 0
	for pos+entryLen <= len(data) {
		name := trimField(data[pos : pos+nameLen])
		size := trimField(data[pos+nameLen : pos+entryLen])

		// The directory ends at the first record with an empty size field.
		if size == "" {
			a.TrailerID = name
			a.TrailerRest = data[pos+nameLen : pos+entryLen]
			pos += entryLen
			break
		}

		n, err := strconv.Atoi(size)
		if err != nil {
			return nil, fmt.Errorf("%w: entry %q has size %q", ErrMalformed, name, size)
		}
		a.Entries = append(a.Entries, Entry{Name: name, Size: n})
		pos += entryLen
	}

	// A directory that reaches its trailer immediately is structurally valid,
	// describing an archive with no blocks. Whether the client accepts one is a
	// separate question, and one worth being able to ask.
	if a.TrailerID == "" && len(a.Entries) == 0 {
		return nil, fmt.Errorf("%w: no directory and no trailer", ErrMalformed)
	}

	// Blocks follow the directory, concatenated in order.
	for i := range a.Entries {
		e := &a.Entries[i]
		if pos+e.Size > len(data) {
			return nil, fmt.Errorf("%w: block %q wants %d bytes but only %d remain",
				ErrMalformed, e.Name, e.Size, len(data)-pos)
		}
		e.Offset = pos
		e.Data = data[pos : pos+e.Size]
		pos += e.Size
	}

	if pos != len(data) {
		return nil, fmt.Errorf("%w: %d trailing bytes after the last block", ErrMalformed, len(data)-pos)
	}
	return a, nil
}

// Build encodes an archive.
//
// Each entry's recorded size is taken from its data rather than its Size field,
// so a caller cannot accidentally produce a directory that disagrees with the
// payload.
func Build(a *Archive) ([]byte, error) {
	for _, e := range a.Entries {
		if len(e.Name) >= nameLen {
			return nil, fmt.Errorf("cxb: entry name %q does not fit in %d bytes", e.Name, nameLen)
		}
		if s := strconv.Itoa(len(e.Data)); len(s) >= sizeLen {
			return nil, fmt.Errorf("cxb: entry %q is too large to record its size", e.Name)
		}
	}
	if len(a.TrailerID) >= nameLen {
		return nil, fmt.Errorf("cxb: trailer identifier %q does not fit", a.TrailerID)
	}

	var out []byte
	for _, e := range a.Entries {
		out = appendField(out, e.Name, nameLen)
		out = appendField(out, strconv.Itoa(len(e.Data)), sizeLen)
	}

	// The identifier is a checksum of the finished file, so the field is laid
	// down empty and filled in once everything after it exists.
	idAt := len(out)
	out = appendField(out, "", nameLen)

	rest := a.TrailerRest
	if len(rest) > sizeLen {
		rest = rest[:sizeLen]
	}
	out = append(out, rest...)
	out = append(out, make([]byte, sizeLen-len(rest))...)

	for _, e := range a.Entries {
		out = append(out, e.Data...)
	}

	copy(out[idAt:idAt+nameLen], strconv.FormatUint(uint64(TrailerCRC(out)), 10))
	return out, nil
}

// TrailerCRC computes the identifier an archive's trailer must carry.
//
// The client zeroes the thirty-two identifier bytes in place (0x46e768 to
// 0x46e7e4) and takes a CRC-32 of the whole file including them, so the value
// covers everything else -- the directory, the trailer's own eight trailing
// bytes, and every block. Any edit to any of that changes it.
//
// The polynomial is the ordinary IEEE one; the client's routine at 0x10a5ffc is
// the byte-swapped-state form of the same function, which is why it does not
// look like a textbook CRC at the call site.
//
// data is expected to be a complete archive. The identifier field is treated as
// zero whatever it currently holds, so this can be called on a file that
// already carries one to check it.
func TrailerCRC(data []byte) uint32 {
	idAt := trailerIDOffset(data)
	if idAt < 0 {
		return 0
	}

	// Zero the identifier without disturbing the caller's buffer.
	scratch := make([]byte, len(data))
	copy(scratch, data)
	for i := idAt; i < idAt+nameLen && i < len(scratch); i++ {
		scratch[i] = 0
	}
	return crc32.ChecksumIEEE(scratch)
}

// trailerIDOffset locates the trailer's identifier field, or -1.
func trailerIDOffset(data []byte) int {
	for off := 0; off+entryLen <= len(data); off += entryLen {
		// The directory ends at the first record whose size field is empty.
		if data[off+nameLen] == 0 {
			return off
		}
	}
	return -1
}

// appendField writes a NUL-padded fixed-width ASCII field.
func appendField(dst []byte, s string, width int) []byte {
	dst = append(dst, s...)
	return append(dst, make([]byte, width-len(s))...)
}

// trimField reads a NUL-padded fixed-width ASCII field.
func trimField(b []byte) string {
	if i := indexZero(b); i >= 0 {
		b = b[:i]
	}
	return string(b)
}

func indexZero(b []byte) int {
	for i, c := range b {
		if c == 0 {
			return i
		}
	}
	return -1
}

func isNumeric(s string) bool {
	if s == "" {
		return false
	}
	for _, r := range s {
		if r < '0' || r > '9' {
			return false
		}
	}
	return true
}
