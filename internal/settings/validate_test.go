package settings

import (
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/comradesean/acb-server/internal/schema"
)

func loadSchema(t *testing.T) (*schema.Schema, map[string]bool) {
	t.Helper()
	s, err := schema.Load(filepath.Join("..", "..", "docs", "client-schema.txt"))
	if err != nil {
		t.Skipf("schema not available: %v", err)
	}
	b, err := LoadBricks(filepath.Join("..", "..", "docs", "client-gamebricks.txt"))
	if err != nil {
		t.Skipf("brick list not available: %v", err)
	}
	return s, b
}

// Every per-build tree we actually ship must validate clean against the brick
// set of the client build its directory names, or the validator is telling us
// something we are ignoring.
func TestShippedTreesValidateClean(t *testing.T) {
	s, _ := loadSchema(t)
	defaultBricks := filepath.Join("..", "..", "docs", "client-gamebricks.txt")

	root := filepath.Join("..", "..", "runtime", "assets", "gamesettings")
	entries, err := os.ReadDir(root)
	if err != nil {
		t.Fatal(err)
	}
	validated := 0
	for _, e := range entries {
		if !e.IsDir() {
			continue
		}
		dir := filepath.Join(root, e.Name())
		bricks, err := LoadBricksFor(dir, defaultBricks)
		if err != nil {
			t.Fatalf("%s: %v", e.Name(), err)
		}
		r, err := Validate(dir, s, bricks)
		if err != nil {
			t.Fatal(err)
		}
		for _, d := range r.Diagnostics {
			t.Errorf("%s: %s", e.Name(), d)
		}
		if r.Blocks == 0 {
			t.Errorf("%s: no blocks were validated", e.Name())
		}
		validated++
	}
	if validated == 0 {
		t.Fatal("no build directories were validated")
	}
}

// copyTree makes an editable copy of the 1.0 build so a test can break one
// thing.
func copyTree(t *testing.T) string {
	t.Helper()
	src := filepath.Join("..", "..", "runtime", "assets", "gamesettings",
		"gamesettings_C50049_D50041_S6155")
	dst := t.TempDir()

	entries, err := os.ReadDir(src)
	if err != nil {
		t.Skipf("sources not available: %v", err)
	}
	for _, e := range entries {
		b, err := os.ReadFile(filepath.Join(src, e.Name()))
		if err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(filepath.Join(dst, e.Name()), b, 0o644); err != nil {
			t.Fatal(err)
		}
	}
	return dst
}

// find reports whether any diagnostic of the given severity mentions text.
func find(r *Report, sev Severity, text string) bool {
	for _, d := range r.Diagnostics {
		if d.Severity == sev && strings.Contains(d.Message, text) {
			return true
		}
	}
	return false
}

// The one rule the client enforces outright: a mode named in the manager whose
// block is missing fails the ENTIRE settings load, and the client drops to the
// menu with nothing to say why. Catching this is the validator's whole reason
// for existing.
func TestMissingModeBlockIsAnError(t *testing.T) {
	dir := copyTree(t)
	s, bricks := loadSchema(t)

	if err := os.Remove(filepath.Join(dir, "gamemode_vip.xml")); err != nil {
		t.Fatal(err)
	}
	r, err := Validate(dir, s, bricks)
	if err != nil {
		t.Fatal(err)
	}
	if !find(r, Error, "gamemode_vip.xml is missing") {
		t.Errorf("a missing mode block was not reported as an error:\n%v", r.Diagnostics)
	}
}

// A misspelt field binds to a hash that matches nothing and is dropped in
// silence, so nothing downstream will ever mention it.
func TestUnknownFieldIsAnError(t *testing.T) {
	dir := copyTree(t)
	s, bricks := loadSchema(t)

	path := filepath.Join(dir, "communityinfo.xml")
	b, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	broken := strings.Replace(string(b), "<PingLimit ", "<PingLimitt ", 1)
	if err := os.WriteFile(path, []byte(broken), 0o644); err != nil {
		t.Fatal(err)
	}

	r, err := Validate(dir, s, bricks)
	if err != nil {
		t.Fatal(err)
	}
	if !find(r, Error, `has no member "PingLimitt"`) {
		t.Errorf("a misspelt field was not reported:\n%v", r.Diagnostics)
	}
}

// A value outside its field's range is silently truncated by the deserialiser.
func TestOutOfRangeValueIsAnError(t *testing.T) {
	dir := copyTree(t)
	s, bricks := loadSchema(t)

	path := filepath.Join(dir, "communityinfo.xml")
	b, _ := os.ReadFile(path)
	// PingLimit is a u16; 70000 does not fit.
	broken := strings.Replace(string(b), `<PingLimit value="400"/>`, `<PingLimit value="70000"/>`, 1)
	if err := os.WriteFile(path, []byte(broken), 0o644); err != nil {
		t.Fatal(err)
	}

	r, err := Validate(dir, s, bricks)
	if err != nil {
		t.Fatal(err)
	}
	if !find(r, Error, "exceeds the field's range") {
		t.Errorf("an out-of-range value was not reported:\n%v", r.Diagnostics)
	}
}

// The loader keys a mode on EngineName, not on the filename or on Name, so a
// disagreement means the block is never matched to the mode that wants it.
func TestEngineNameMismatchIsAnError(t *testing.T) {
	dir := copyTree(t)
	s, bricks := loadSchema(t)

	path := filepath.Join(dir, "gamemode_vip.xml")
	b, _ := os.ReadFile(path)
	broken := strings.Replace(string(b), `EngineName="vip"`, `EngineName="viip"`, 1)
	if err := os.WriteFile(path, []byte(broken), 0o644); err != nil {
		t.Fatal(err)
	}

	r, err := Validate(dir, s, bricks)
	if err != nil {
		t.Fatal(err)
	}
	if !find(r, Error, "EngineName") {
		t.Errorf("an EngineName mismatch was not reported:\n%v", r.Diagnostics)
	}
}

// An unknown brick is dropped by the factory and the mode still loads, so this
// is a warning and must not stop a build.
func TestUnknownBrickIsOnlyAWarning(t *testing.T) {
	dir := copyTree(t)
	s, bricks := loadSchema(t)

	path := filepath.Join(dir, "gamemode_vip.xml")
	b, _ := os.ReadFile(path)
	// GBrick_ScoreVIP is a real brick name, but only in the 1.05 section of
	// docs/client-gamebricks.txt, which LoadBricks excludes -- so it exercises
	// exactly the case of a plausible brick this build cannot make.
	broken := strings.Replace(string(b), "<GBrick_Respawn ", "<GBrick_ScoreVIP ", 1)
	if err := os.WriteFile(path, []byte(broken), 0o644); err != nil {
		t.Fatal(err)
	}

	r, err := Validate(dir, s, bricks)
	if err != nil {
		t.Fatal(err)
	}
	if !find(r, Warning, "no such brick") {
		t.Errorf("an unknown brick was not reported:\n%v", r.Diagnostics)
	}
	if r.Errors() != 0 {
		t.Errorf("an unknown brick should not be an error: %v", r.Diagnostics)
	}
}
