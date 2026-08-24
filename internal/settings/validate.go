package settings

import (
	"encoding/xml"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"

	"github.com/comradesean/acb-server/internal/schema"
)

// Validation exists because none of these mistakes announce themselves.
//
// The client resolves a settings field by hashing its name, so a misspelt field
// is not an error to it -- it is a hash matching nothing, and the value is
// silently dropped. An unknown game brick is skipped by the factory without a
// word. A block whose name matches no class is simply never asked for. Every
// one of those produces an archive that loads, and a game that quietly behaves
// differently from the file you edited.
//
// One mistake is not quiet, and it is the one worth failing hardest on: a mode
// named in gamemodemanagermulti whose gamemode_ block is missing. The loader
// counts modes down as it consumes them and fails the ENTIRE settings load if
// any remain, so a client drops back to the menu with nothing to say why.

// Severity distinguishes what will break from what is merely suspect.
type Severity int

const (
	// Warning is something worth knowing that the client tolerates.
	Warning Severity = iota

	// Error is something that changes what the client does, or stops it.
	Error
)

func (s Severity) String() string {
	if s == Error {
		return "error"
	}
	return "warning"
}

// Diagnostic is one finding.
type Diagnostic struct {
	Block    string
	Field    string
	Severity Severity
	Message  string

	// Why names the evidence for the rule, so a diagnostic can be argued with
	// rather than merely obeyed.
	Why string
}

func (d Diagnostic) String() string {
	where := d.Block
	if d.Field != "" {
		where += "." + d.Field
	}
	out := fmt.Sprintf("%-7s %s: %s", d.Severity, where, d.Message)
	if d.Why != "" {
		out += "\n            " + d.Why
	}
	return out
}

// Report is the result of validating a directory.
type Report struct {
	Diagnostics []Diagnostic
	Blocks      int
}

// Errors reports how many diagnostics are errors.
func (r *Report) Errors() int {
	n := 0
	for _, d := range r.Diagnostics {
		if d.Severity == Error {
			n++
		}
	}
	return n
}

// OK reports whether the directory is safe to build.
func (r *Report) OK() bool { return r.Errors() == 0 }

func (r *Report) add(d Diagnostic) { r.Diagnostics = append(r.Diagnostics, d) }

// Validate checks every document in dir against the client's reflection schema
// and its game brick set.
//
// bricks may be nil, in which case brick names are not checked.
func Validate(dir string, s *schema.Schema, bricks map[string]bool) (*Report, error) {
	names, err := blockNames(dir)
	if err != nil {
		return nil, err
	}
	r := &Report{Blocks: len(names)}
	if len(names) == 0 {
		r.add(Diagnostic{Block: filepath.Base(dir), Severity: Error,
			Message: "no block documents found"})
		return r, nil
	}

	present := make(map[string]bool, len(names))
	for _, n := range names {
		present[n] = true
	}

	for _, name := range names {
		doc, err := readDocument(filepath.Join(dir, name+Ext))
		if err != nil {
			r.add(Diagnostic{Block: name, Severity: Error, Message: err.Error()})
			continue
		}

		if strings.HasPrefix(name, "gamemode_") {
			validateGameMode(r, name, doc, bricks)
			continue
		}
		validateReflection(r, name, doc, s)
	}

	validateModeList(r, dir, present)
	return r, nil
}

// readDocument reads a block document, stripping the byte order mark and the
// trailing NUL that every block payload carries.
func readDocument(path string) ([]byte, error) {
	raw, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}
	body := []byte(strings.TrimRight(string(raw), "\x00"))
	if len(body) >= 3 && body[0] == 0xEF && body[1] == 0xBB && body[2] == 0xBF {
		body = body[3:]
	}
	return body, nil
}

// decoder returns an XML decoder that tolerates the declared encodings. The
// documents declare ISO-8859-1, whose bytes map one to one onto runes.
func decoder(doc []byte) *xml.Decoder {
	d := xml.NewDecoder(strings.NewReader(string(doc)))
	d.CharsetReader = func(_ string, in io.Reader) (io.Reader, error) {
		b, err := io.ReadAll(in)
		if err != nil {
			return nil, err
		}
		runes := make([]rune, len(b))
		for i, c := range b {
			runes[i] = rune(c)
		}
		return strings.NewReader(string(runes)), nil
	}
	return d
}

// validateReflection checks a document against the class it names.
func validateReflection(r *Report, block string, doc []byte, s *schema.Schema) {
	d := decoder(doc)

	var class *schema.Class
	var className string
	depth := 0

	for {
		tok, err := d.Token()
		if err == io.EOF {
			break
		}
		if err != nil {
			r.add(Diagnostic{Block: block, Severity: Error,
				Message: "not well-formed XML: " + err.Error()})
			return
		}

		if _, ok := tok.(xml.EndElement); ok {
			// Depth has to come back down, including for self-closing
			// elements, which the decoder reports as a start and an end. Not
			// decrementing leaves every field after the first at a depth the
			// checks below never match, so they are simply never examined.
			depth--
			continue
		}

		start, ok := tok.(xml.StartElement)
		if !ok {
			continue
		}
		depth++

		// <root> then the class element, which names itself.
		if depth == 2 {
			className = start.Name.Local
			c, found := s.Class(className)
			if !found {
				r.add(Diagnostic{Block: block, Severity: Error,
					Message: fmt.Sprintf("names class %q, which is not in the reflection schema", className),
					Why:     "docs/client-schema.txt is a subset of the 9691 class records; the class may exist and be missing from it"})
				return
			}
			class = c

			// The block name is the class name lowercased -- but only for the
			// blocks the component loop at 0x46e144 resolves that way.
			//
			// Two kinds are named otherwise and must not be judged by this
			// rule. globalparams is special-cased outside the loop at 0x46e2f0
			// against a literal string, and each gamemodeparams_ block is named
			// from its mode by the gamemode loop, not from its class -- which
			// is why five documents of class GamemodeParameters can coexist.
			if namedByClass(block) && !strings.EqualFold(block, className) {
				r.add(Diagnostic{Block: block, Severity: Error,
					Message: fmt.Sprintf("holds class %q, so the block should be named %q", className, strings.ToLower(className)),
					Why:     "the loader at 0x46e144 looks a block up by its component's name; a mismatch is never requested"})
			}
			continue
		}

		if class == nil || depth != 3 {
			continue
		}

		// A scalar field carries a value attribute. Anything else is a nested
		// structure, which this pass does not descend into.
		var value string
		hasValue := false
		for _, a := range start.Attr {
			if a.Name.Local == "value" {
				value, hasValue = a.Value, true
			}
		}
		if !hasValue {
			continue
		}

		field := start.Name.Local
		m, found := class.Member(field)
		if !found {
			r.add(Diagnostic{Block: block, Field: field, Severity: Error,
				Message: fmt.Sprintf("%s has no member %q", className, field),
				Why:     "fields bind by crc32 of the name; one that matches nothing is dropped in silence"})
			continue
		}
		if why := checkValue(m.Type, value); why != "" {
			r.add(Diagnostic{Block: block, Field: field, Severity: Error,
				Message: fmt.Sprintf("%s: %s", m.Type, why)})
		}
	}

	if class == nil {
		r.add(Diagnostic{Block: block, Severity: Error,
			Message: "no class element found under <root>"})
	}
}

// namedByClass reports whether a block is one the component loop resolves by
// its class name, as opposed to one the loader names some other way.
func namedByClass(block string) bool {
	return block != "globalparams" && !strings.HasPrefix(block, "gamemodeparams_")
}

// checkValue reports why a value does not fit its declared type, or "".
func checkValue(t schema.Type, v string) string {
	switch t {
	case schema.TypeBool:
		if v != "true" && v != "false" {
			return fmt.Sprintf("%q is not true or false", v)
		}
	case schema.TypeFloat:
		if _, err := strconv.ParseFloat(strings.TrimSuffix(v, "f"), 32); err != nil {
			return fmt.Sprintf("%q is not a number", v)
		}
	case schema.TypeS8, schema.TypeS16, schema.TypeS32, schema.TypeS64:
		if _, err := strconv.ParseInt(v, 10, 64); err != nil {
			return fmt.Sprintf("%q is not an integer", v)
		}
	case schema.TypeU8, schema.TypeU16, schema.TypeU32, schema.TypeU64, schema.TypeChar:
		n, err := strconv.ParseInt(v, 10, 64)
		if err != nil {
			return fmt.Sprintf("%q is not an integer", v)
		}
		if n < 0 {
			return fmt.Sprintf("%q is negative", v)
		}
		if max, ok := unsignedMax(t); ok && uint64(n) > max {
			return fmt.Sprintf("%s exceeds the field's range of %d", v, max)
		}
	}
	return ""
}

func unsignedMax(t schema.Type) (uint64, bool) {
	switch t {
	case schema.TypeU8, schema.TypeChar:
		return 0xFF, true
	case schema.TypeU16:
		return 0xFFFF, true
	case schema.TypeU32:
		return 0xFFFFFFFF, true
	}
	return 0, false
}

// validateGameMode checks a mode document and its bricks.
func validateGameMode(r *Report, block string, doc []byte, bricks map[string]bool) {
	d := decoder(doc)
	want := strings.TrimPrefix(block, "gamemode_")

	first := true
	seen := map[string]bool{}
	for {
		tok, err := d.Token()
		if err == io.EOF {
			break
		}
		if err != nil {
			r.add(Diagnostic{Block: block, Severity: Error,
				Message: "not well-formed XML: " + err.Error()})
			return
		}
		start, ok := tok.(xml.StartElement)
		if !ok {
			continue
		}

		if first {
			first = false
			if start.Name.Local != "GameMode" {
				r.add(Diagnostic{Block: block, Severity: Error,
					Message: fmt.Sprintf("root element is <%s>, not <GameMode>", start.Name.Local),
					Why:     "0x523320 checks the root tag and returns -1 on a mismatch; the mode is destroyed"})
				return
			}
			engine := ""
			for _, a := range start.Attr {
				if a.Name.Local == "EngineName" {
					engine = a.Value
				}
			}
			if engine != want {
				r.add(Diagnostic{Block: block, Severity: Error,
					Message: fmt.Sprintf("EngineName is %q but the block is named for %q", engine, want),
					Why:     "the loader builds the block name from the mode's EngineName, not from Name"})
			}
			continue
		}

		if !strings.HasPrefix(start.Name.Local, "GBrick_") || bricks == nil {
			continue
		}
		if !bricks[start.Name.Local] && !seen[start.Name.Local] {
			seen[start.Name.Local] = true
			r.add(Diagnostic{Block: block, Field: start.Name.Local, Severity: Warning,
				Message: "this build has no such brick; the element will be dropped",
				Why:     "the factory at 0x1f108 returns nothing and 0x5231f4 skips it, so the mode still loads"})
		}
	}
}

// validateModeList checks the one rule the client enforces outright.
func validateModeList(r *Report, dir string, present map[string]bool) {
	const manager = "gamemodemanagermulti"
	if !present[manager] {
		r.add(Diagnostic{Block: manager, Severity: Error,
			Message: "missing; without it the client has no game modes at all"})
		return
	}

	doc, err := readDocument(filepath.Join(dir, manager+Ext))
	if err != nil {
		return
	}

	named := regexp.MustCompile(`<GameModeName value="([^"]+)"`).FindAllStringSubmatch(string(doc), -1)
	listed := make(map[string]bool, len(named))
	for _, m := range named {
		mode := m[1]
		listed[mode] = true

		if !present["gamemode_"+mode] {
			r.add(Diagnostic{Block: manager, Field: mode, Severity: Error,
				Message: fmt.Sprintf("names mode %q but gamemode_%s%s is missing", mode, mode, Ext),
				Why:     "0x46e6b0 fails the ENTIRE settings load if any named mode lacks its block"})
		}
		if !present["gamemodeparams_"+mode] {
			r.add(Diagnostic{Block: manager, Field: mode, Severity: Warning,
				Message: fmt.Sprintf("names mode %q with no gamemodeparams_%s%s", mode, mode, Ext),
				Why:     "the params are null-checked at every use and fall back to zeroes, so the mode loads untuned"})
		}
	}

	// And the other direction: a mode nothing asks for is shipped for nothing.
	var orphans []string
	for name := range present {
		mode, ok := strings.CutPrefix(name, "gamemode_")
		if !ok || listed[mode] {
			continue
		}
		orphans = append(orphans, mode)
	}
	sort.Strings(orphans)
	for _, mode := range orphans {
		r.add(Diagnostic{Block: "gamemode_" + mode, Severity: Warning,
			Message: fmt.Sprintf("no mode named %q is listed, so this block is never requested", mode),
			Why:     "the loader asks only for the modes in " + manager + "'s ReferenceList"})
	}
}

// LoadBricks reads the game brick names a client build knows. Two file shapes
// are accepted: docs/client-gamebricks.txt, whose prose headings "Brick names
// present in 1.0" and "Brick names the 1.05" scope the read to the 1.0
// client's own section, and a plain list of GBrick_ names -- the per-build
// gamebricks.txt a source directory can carry for the client build it serves.
// A brick outside the loaded set is one that client's factory cannot build.
func LoadBricks(path string) (map[string]bool, error) {
	raw, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}
	text := string(raw)

	// The 1.0 notes file lists the client's bricks in one section and the
	// bricks it lacks in another, so only its own section may be read. A file
	// without the headings is a plain list -- the per-build layout's own
	// gamebricks.txt -- and every name in it counts.
	start := strings.Index(text, "Brick names present in 1.0")
	end := strings.Index(text, "Brick names the 1.05")
	if start < 0 || end < 0 || end < start {
		start, end = 0, len(text)
	}

	out := map[string]bool{}
	for _, m := range regexp.MustCompile(`GBrick_\w+`).FindAllString(text[start:end], -1) {
		out[m] = true
	}
	if len(out) == 0 {
		return nil, fmt.Errorf("settings: no brick names found in %s", path)
	}
	return out, nil
}

// BricksName is the per-build brick list a source directory can carry.
const BricksName = "gamebricks.txt"

// LoadBricksFor loads the brick set for one source directory: the directory's
// own gamebricks.txt when it has one, the default list otherwise. The brick
// set belongs to the client build an archive is served to, which is exactly
// what a per-build directory's name encodes, so the list rides in the
// directory rather than in a lookup table somewhere else.
func LoadBricksFor(dir, defaultPath string) (map[string]bool, error) {
	own := filepath.Join(dir, BricksName)
	if _, err := os.Stat(own); err == nil {
		return LoadBricks(own)
	}
	return LoadBricks(defaultPath)
}
