package dotenv

import (
	"path/filepath"
	"strings"
	"testing"
)

func TestParse(t *testing.T) {
	got, err := Parse(strings.NewReader(`
# a comment, and the blank line above

ACB_FACEBOOK_SGID=1
export ACB_FACEBOOK_CASH=500          # an export prefix and a trailing comment
ACB_FACEBOOK_LANDMARKS = 0xFF
ACB_FACEBOOK_ASSASSINS="3:1200,7:40"
QUOTED_SPACES='  kept  '
EMPTY=
`))
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}

	for _, c := range []struct{ key, want string }{
		{"ACB_FACEBOOK_SGID", "1"},
		{"ACB_FACEBOOK_CASH", "500"},
		{"ACB_FACEBOOK_LANDMARKS", "0xFF"},
		{"ACB_FACEBOOK_ASSASSINS", "3:1200,7:40"},
		{"QUOTED_SPACES", "  kept  "},
		{"EMPTY", ""},
	} {
		if got[c.key] != c.want {
			t.Errorf("%s = %q, want %q", c.key, got[c.key], c.want)
		}
	}
	if len(got) != 6 {
		t.Errorf("read %d settings, want 6: %v", len(got), got)
	}
}

// A value that contains a # but no " #" keeps it. The space is what starts a
// comment, so a mask or a token is not silently truncated.
func TestParseKeepsAHashInsideAValue(t *testing.T) {
	got, err := Parse(strings.NewReader("COLOUR=#ff8800\n"))
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if got["COLOUR"] != "#ff8800" {
		t.Errorf("COLOUR = %q, want %q", got["COLOUR"], "#ff8800")
	}
}

// A file that is present and malformed is an error rather than a partial
// application: a setting silently dropped is exactly the failure this file
// exists to avoid.
func TestParseRefusesNonsense(t *testing.T) {
	for _, c := range []struct{ name, in string }{
		{"a line with no equals", "ACB_FACEBOOK_SGID 1\n"},
		{"no name before the equals", "=1\n"},
		{"the same key twice", "A=1\nA=2\n"},
	} {
		if _, err := Parse(strings.NewReader(c.in)); err == nil {
			t.Errorf("%s was accepted", c.name)
		}
	}
}

// A missing file is how most people will run this, so it must be silent.
func TestLoadTreatsAMissingFileAsAbsent(t *testing.T) {
	values, found, err := Load(filepath.Join(t.TempDir(), "nope.env"))
	if err != nil {
		t.Fatalf("a missing file was an error: %v", err)
	}
	if found {
		t.Error("reported a file that does not exist as found")
	}
	if len(values) != 0 {
		t.Errorf("read %d settings from nothing", len(values))
	}
}

// The real environment beats the file, so a one-off override does not need the
// file edited and put back.
func TestLookupPrefersTheRealEnvironment(t *testing.T) {
	t.Setenv("ACB_TEST_OVERRIDE", "from-the-shell")

	get := Lookup(map[string]string{
		"ACB_TEST_OVERRIDE":  "from-the-file",
		"ACB_TEST_FILE_ONLY": "from-the-file",
	})

	if got := get("ACB_TEST_OVERRIDE"); got != "from-the-shell" {
		t.Errorf("override = %q, want the shell's value", got)
	}
	if got := get("ACB_TEST_FILE_ONLY"); got != "from-the-file" {
		t.Errorf("file-only = %q, want the file's value", got)
	}
	if got := get("ACB_TEST_ABSENT"); got != "" {
		t.Errorf("absent = %q, want empty", got)
	}
}
