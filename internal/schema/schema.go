// Package schema makes the client's reflection table usable as code.
//
// The client resolves a settings block's fields by hashing their names rather
// than comparing strings, so a misspelt field is not an error to it -- it is a
// hash that matches nothing, and the value is silently dropped. Nothing in the
// game will ever tell you. That is what this package exists to catch.
//
// The table itself was recovered from the executable's .data section and is
// recorded in docs/client-schema.txt: every class the reference archive
// touches, with each member's name, hash, type code and offset. Parsing it here
// turns a document into something a validator can consult.
package schema

import (
	"bufio"
	"fmt"
	"hash/crc32"
	"io"
	"os"
	"regexp"
	"strconv"
	"strings"
)

// Type is a member's declared type code.
//
// The table is complete: the engine carries type names at 0x214dcd8, stride
// 0x11, indexed directly by the code and ending at 30.
type Type uint8

// The type codes, in the engine's own order.
const (
	TypeBool Type = iota
	TypeChar
	TypeS8
	TypeU8
	TypeS16
	TypeU16
	TypeS32
	TypeU32
	TypeS64
	TypeU64
	TypeFloat
	TypeVector2
	TypeVector3
	TypeVector4
	TypeQuaternion
	TypeMatrix33
	TypeMatrix44
	TypeObjectID
	TypeHandle
	TypeObject
	TypeObjectPtr
	TypeBaseObjectPtr
	TypeBaseObject
	TypeStaticArray
	TypeBigArray
	TypeEnum
	TypeString
	TypeLString
	TypeReference
	TypeSmallArray
	TypeSloppyHandle
)

var typeNames = [...]string{
	"ubiBool", "ubiChar", "ubiS8", "ubiU8", "ubiS16", "ubiU16", "ubiS32",
	"ubiU32", "ubiS64", "ubiU64", "ubiFloat", "ubiVector2", "ubiVector3",
	"ubiVector4", "ubiQuaternion", "ubiMatrix33", "ubiMatrix44", "ObjectID",
	"Handle", "Object", "ObjectPtr", "BaseObjectPtr", "BaseObject",
	"StaticArray", "BigArray", "Enum", "String", "LString", "Reference",
	"SmallArray", "SloppyHandle",
}

func (t Type) String() string {
	if int(t) < len(typeNames) {
		return typeNames[t]
	}
	return fmt.Sprintf("type(%d)", uint8(t))
}

// Member is one field of a class.
type Member struct {
	// Name is the member as it appears in a settings document. It may be
	// empty: the recovery hashed names out of the reference archive, so a
	// member that archive never writes has no name to recover.
	Name string

	// CRC is what the client actually matches on -- crc32 of the name with any
	// leading "m_" stripped.
	CRC uint32

	Type   Type
	Offset uint32

	// From names the class in the inheritance chain that declares this member,
	// which is worth reporting when a field turns out to be inherited.
	From string
}

// Named reports whether the member's name was recoverable.
func (m Member) Named() bool { return m.Name != "" }

// Class is one reflected type.
type Class struct {
	Name string
	CRC  uint32
	Size uint32

	// Base is the inheritance chain as recorded, nearest ancestor first.
	Base []string

	Members []Member

	byName map[string]int
}

// Member looks a field up by the name a document would use.
func (c *Class) Member(name string) (Member, bool) {
	if i, ok := c.byName[name]; ok {
		return c.Members[i], true
	}
	return Member{}, false
}

// Schema is the whole reflection table.
type Schema struct {
	classes map[string]*Class

	// lowered maps a lowercased class name to its record. The settings loader
	// resolves block names against universe components case-insensitively, and
	// a block's name is its class name lowercased, so this is the lookup a
	// validator actually needs.
	lowered map[string]*Class
}

// Class looks a class up by exact name.
func (s *Schema) Class(name string) (*Class, bool) {
	c, ok := s.classes[name]
	return c, ok
}

// ClassForBlock looks a class up the way the loader does, ignoring case.
func (s *Schema) ClassForBlock(block string) (*Class, bool) {
	c, ok := s.lowered[strings.ToLower(block)]
	return c, ok
}

// Len reports how many classes were parsed.
func (s *Schema) Len() int { return len(s.classes) }

// MemberCRC computes the identity the client matches a field on.
//
// Any leading "m_" is stripped first. That prefix appears on the array headers
// in a settings document -- m_Elements, m_ScoreBonusList -- and stripping it is
// what makes those resolve to the same member as the bare name.
func MemberCRC(name string) uint32 {
	return crc32.ChecksumIEEE([]byte(strings.TrimPrefix(name, "m_")))
}

var (
	classLine  = regexp.MustCompile(`^class (\S+)\s+size=(\d+)\s+crc=([0-9a-f]+)(?:\s+base=(\S+))?`)
	memberLine = regexp.MustCompile(`^\s+(\S+)\s+crc=([0-9a-f]+)\s+type=(\d+)\s+offset=0x([0-9a-f]+)(?:\s+\(from (\S+)\))?`)
	unknownRe  = regexp.MustCompile(`^<unknown:[0-9a-f]+>$`)
)

// Load reads the schema from docs/client-schema.txt.
func Load(path string) (*Schema, error) {
	f, err := os.Open(path)
	if err != nil {
		return nil, fmt.Errorf("opening schema: %w", err)
	}
	defer f.Close()
	return Parse(f)
}

// Parse reads a schema dump.
func Parse(r io.Reader) (*Schema, error) {
	s := &Schema{
		classes: make(map[string]*Class),
		lowered: make(map[string]*Class),
	}

	var current *Class
	sc := bufio.NewScanner(r)
	sc.Buffer(make([]byte, 0, 64*1024), 1024*1024)

	for line := 1; sc.Scan(); line++ {
		text := sc.Text()

		if m := classLine.FindStringSubmatch(text); m != nil {
			size, _ := strconv.ParseUint(m[2], 10, 32)
			crc, _ := strconv.ParseUint(m[3], 16, 32)

			current = &Class{
				Name:   m[1],
				CRC:    uint32(crc),
				Size:   uint32(size),
				byName: make(map[string]int),
			}
			if m[4] != "" {
				current.Base = strings.Split(m[4], "<-")
			}
			s.classes[current.Name] = current
			s.lowered[strings.ToLower(current.Name)] = current
			continue
		}

		if current == nil {
			continue // preamble
		}

		m := memberLine.FindStringSubmatch(text)
		if m == nil {
			continue
		}

		crc, err := strconv.ParseUint(m[2], 16, 32)
		if err != nil {
			return nil, fmt.Errorf("line %d: member crc %q: %w", line, m[2], err)
		}
		typ, _ := strconv.ParseUint(m[3], 10, 8)
		off, _ := strconv.ParseUint(m[4], 16, 32)

		name := m[1]
		if unknownRe.MatchString(name) {
			// A member the reference archive never writes, so no name could be
			// hashed back out of it. Keep the record -- the offset and type are
			// still real -- but leave it unnamed rather than inventing one.
			name = ""
		}

		member := Member{
			Name:   name,
			CRC:    uint32(crc),
			Type:   Type(typ),
			Offset: uint32(off),
			From:   m[5],
		}
		if name != "" {
			current.byName[name] = len(current.Members)
		}
		current.Members = append(current.Members, member)
	}
	if err := sc.Err(); err != nil {
		return nil, fmt.Errorf("reading schema: %w", err)
	}
	if len(s.classes) == 0 {
		return nil, fmt.Errorf("schema contains no classes")
	}
	return s, nil
}
