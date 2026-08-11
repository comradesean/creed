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

	if len(a.Entries) == 0 {
		return nil, fmt.Errorf("%w: no directory entries", ErrMalformed)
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
