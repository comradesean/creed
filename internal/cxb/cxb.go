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
// The directory has no count. It ends at the first record whose name is not a
// name, which in practice is the trailer, whose name field holds a number.
package cxb

import (
	"errors"
	"fmt"
	"strconv"
	"strings"
)

const (
	nameLen  = 32
	sizeLen  = 8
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

	// TrailerID is the identifier that terminates the directory. Its meaning
	// is not established; it is a decimal number and is preserved so the file
	// can be rebuilt.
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

		// The directory ends where a record stops looking like one. The
		// trailer gives itself away by having a numeric name.
		if name == "" || isNumeric(name) {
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

	trailerID := a.TrailerID
	if trailerID == "" {
		// The directory ends at the first record whose name is numeric, so the
		// trailer must have one even when we have nothing meaningful to put
		// there.
		trailerID = "0"
	}
	out = appendField(out, trailerID, nameLen)

	rest := a.TrailerRest
	if len(rest) > sizeLen {
		rest = rest[:sizeLen]
	}
	out = append(out, rest...)
	out = append(out, make([]byte, sizeLen-len(rest))...)

	for _, e := range a.Entries {
		out = append(out, e.Data...)
	}
	return out, nil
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
