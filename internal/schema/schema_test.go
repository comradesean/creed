package schema

import (
	"path/filepath"
	"testing"
)

func load(t *testing.T) *Schema {
	t.Helper()

	s, err := Load(filepath.Join("..", "..", "docs", "client-schema.txt"))
	if err != nil {
		t.Skipf("schema not available: %v", err)
	}
	return s
}

// The member hash is the whole reason this package exists: the client resolves
// a field by hashing its name, so a validator that cannot reproduce the hash
// cannot tell a real field from a misspelt one.
//
// Checking our own hash against every recovered member is a strong test,
// because the recovery worked the other way round -- it hashed names out of the
// reference archive until they matched the CRCs in the table. If our rule
// disagrees anywhere, one of the two is wrong.
func TestMemberCRCMatchesEveryRecoveredName(t *testing.T) {
	s := load(t)

	var checked, mismatched int
	for _, name := range []string{"CommunityInfo", "GlobalParameters", "LevelXPManager"} {
		c, ok := s.Class(name)
		if !ok {
			t.Errorf("class %s is missing from the schema", name)
			continue
		}
		for _, m := range c.Members {
			if !m.Named() {
				continue
			}
			checked++
			if got := MemberCRC(m.Name); got != m.CRC {
				mismatched++
				t.Errorf("%s.%s: MemberCRC = %08x, table says %08x", name, m.Name, got, m.CRC)
			}
		}
	}
	if checked == 0 {
		t.Fatal("no named members were checked")
	}
	t.Logf("checked %d member names, %d mismatched", checked, mismatched)
}

// CommunityInfo is the worked example in docs/game-data.md, so its members are
// independently attested and make a good anchor.
func TestCommunityInfoMatchesTheDocumentedExample(t *testing.T) {
	s := load(t)

	c, ok := s.Class("CommunityInfo")
	if !ok {
		t.Fatal("CommunityInfo is missing")
	}

	want := []struct {
		name   string
		crc    uint32
		typ    Type
		offset uint32
	}{
		{"Version", 0x70a1ea5f, TypeU32, 0x08},
		{"MergeSystem", 0xe343be9d, TypeS32, 0x0c},
		{"TrackingActivation", 0xcecf0a05, TypeU16, 0x10},
		{"PingLimit", 0xedf2d66b, TypeU16, 0x12},
		{"LevelIncrease", 0x9fb2691f, TypeU8, 0x14},
		{"RegionActivate", 0xed2e8ed9, TypeU8, 0x15},
		{"LanguageActivate", 0x88aa2baf, TypeU8, 0x16},
	}

	for _, w := range want {
		m, ok := c.Member(w.name)
		if !ok {
			t.Errorf("CommunityInfo has no member %q", w.name)
			continue
		}
		if m.CRC != w.crc {
			t.Errorf("%s: crc %08x, want %08x", w.name, m.CRC, w.crc)
		}
		if m.Type != w.typ {
			t.Errorf("%s: type %s, want %s", w.name, m.Type, w.typ)
		}
		if m.Offset != w.offset {
			t.Errorf("%s: offset %#x, want %#x", w.name, m.Offset, w.offset)
		}
	}
}

// A block's name is its class name lowercased, and the loader compares
// case-insensitively, so this is the lookup a validator performs for real.
func TestClassForBlockIsCaseInsensitive(t *testing.T) {
	s := load(t)

	for _, block := range []string{"communityinfo", "levelxpmanager", "mapmanagermulti"} {
		if _, ok := s.ClassForBlock(block); !ok {
			t.Errorf("block %q resolves to no class", block)
		}
	}
	if _, ok := s.ClassForBlock("nosuchblock"); ok {
		t.Error("an unknown block name resolved to a class")
	}
}

// The m_ prefix appears on the array headers in a settings document and has to
// be stripped before hashing, or every array in the archive fails to resolve.
func TestMemberCRCStripsTheArrayPrefix(t *testing.T) {
	if MemberCRC("m_Elements") != MemberCRC("Elements") {
		t.Error("m_Elements and Elements should hash alike")
	}
}

// GamemodeParameters was missing from the recovered table even though nine
// blocks in the archive are instances of it. It was not missing from the
// binary: the class record is at 0x21d7f24 with 37 members at 0x20e3cd8, and
// every one of those member hashes resolves against a field name the archive
// itself uses. Whatever produced the dump simply skipped it.
//
// It is checked here specifically because it was the one class a validator
// could not reach, and because 37 of 37 resolving is what makes it trustworthy.
func TestGamemodeParametersWasRecovered(t *testing.T) {
	s := load(t)

	c, ok := s.Class("GamemodeParameters")
	if !ok {
		t.Fatal("GamemodeParameters is missing from the schema")
	}
	if got, want := c.Size, uint32(152); got != want {
		t.Errorf("instance size %d, want %d", got, want)
	}
	if got, want := len(c.Members), 37; got != want {
		t.Errorf("%d members, want %d", got, want)
	}
	for _, m := range c.Members {
		if !m.Named() {
			t.Errorf("member at offset %#x has no name", m.Offset)
			continue
		}
		if got := MemberCRC(m.Name); got != m.CRC {
			t.Errorf("%s: MemberCRC = %08x, table says %08x", m.Name, got, m.CRC)
		}
	}

	// The string member is the one that is not a float or a bool, and it is
	// what ties a params block to its mode.
	if m, ok := c.Member("GameModeEngineName"); !ok {
		t.Error("GameModeEngineName is missing")
	} else if m.Type != TypeString {
		t.Errorf("GameModeEngineName is %s, want %s", m.Type, TypeString)
	}
}
