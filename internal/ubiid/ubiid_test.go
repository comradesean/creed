package ubiid

import "testing"

// The whole point of the package: what the RMC side writes, the HTTP side reads
// back as the same player. This is the assertion that was previously nobody's
// job, because the two live in packages that cannot import each other.
func TestParseOfFormatIsTheSamePrincipal(t *testing.T) {
	for _, principal := range []uint32{
		0,
		1,
		105,        // the Tracking principal the game logs in as
		0x10000,    // the first player principal this server hands out
		0x10001,    // the second
		0xFFFFFFFF, // the largest a principal can be
	} {
		id := Format(principal)
		got, ok := Parse(id)
		if !ok {
			t.Errorf("Parse(%q) from principal %d reported no identifier", id, principal)
			continue
		}
		if got != principal {
			t.Errorf("Parse(Format(%d)) = %d, want %d (via %q)", principal, got, principal, id)
		}
	}
}

// The shape is what a client that parses the identifier will check, so it is
// asserted rather than left to the format string.
func TestFormatIsGUIDShaped(t *testing.T) {
	id := Format(0x10000)
	if want := "00010000-0000-4000-8000-000000010000"; id != want {
		t.Errorf("Format(0x10000) = %q, want %q", id, want)
	}
	if len(id) != 36 {
		t.Errorf("length %d, want 36", len(id))
	}
	for _, at := range []int{8, 13, 18, 23} {
		if id[at] != '-' {
			t.Errorf("no hyphen at %d in %q", at, id)
		}
	}
}

func TestParse(t *testing.T) {
	for _, c := range []struct {
		name string
		id   string
		want uint32
		ok   bool
	}{
		{"the identifier we issue", "00010000-0000-4000-8000-000000010000", 0x10000, true},
		{"upper case hex", "0001ABCD-0000-4000-8000-000000000000", 0x1ABCD, true},
		{"a bare decimal", "65536", 65536, true},
		{"zero", "0", 0, true},
		{"empty", "", 0, false},
		{"not a number", "current", 0, false},
		{"a hyphen with no hex before it", "-0000", 0, false},
		{"a leading hyphen", "-", 0, false},
		{"hex too wide for a principal", "1FFFFFFFF-0000-4000-8000-000000000000", 0, false},
		{"decimal too wide for a principal", "4294967296", 0, false},
	} {
		got, ok := Parse(c.id)
		if ok != c.ok {
			t.Errorf("%s: Parse(%q) ok = %v, want %v", c.name, c.id, ok, c.ok)
			continue
		}
		if ok && got != c.want {
			t.Errorf("%s: Parse(%q) = %d, want %d", c.name, c.id, got, c.want)
		}
	}
}
