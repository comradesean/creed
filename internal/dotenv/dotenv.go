// Package dotenv reads a .env file of KEY=VALUE settings.
//
// This is here rather than pulled in as a dependency because the format is
// twenty lines of parsing and the project has exactly one direct dependency so
// far. It follows the usual conventions and no more: no variable expansion, no
// multi-line values, no shell semantics.
package dotenv

import (
	"bufio"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"strings"
)

// Load reads a .env file into a map.
//
// A missing file is not an error: it returns a nil map and false, so a server
// started without one runs on its defaults. Anything else -- unreadable, or a
// line that is not a setting -- is an error, because a settings file that is
// present and wrong should be said out loud rather than half-applied.
func Load(path string) (map[string]string, bool, error) {
	f, err := os.Open(path)
	if errors.Is(err, fs.ErrNotExist) {
		return nil, false, nil
	}
	if err != nil {
		return nil, false, err
	}
	defer f.Close()

	values, err := Parse(f)
	return values, true, err
}

// Parse reads settings from r.
//
// Accepted: blank lines, `#` comments, an optional `export ` prefix, and values
// in single or double quotes. A quoted value keeps its leading and trailing
// spaces; an unquoted one is trimmed and loses any trailing ` #` comment.
func Parse(r io.Reader) (map[string]string, error) {
	values := map[string]string{}
	s := bufio.NewScanner(r)

	for n := 1; s.Scan(); n++ {
		line := strings.TrimSpace(s.Text())
		if line == "" || strings.HasPrefix(line, "#") {
			continue
		}
		line = strings.TrimPrefix(line, "export ")

		key, value, ok := strings.Cut(line, "=")
		if !ok {
			return nil, fmt.Errorf("line %d: %q is not KEY=VALUE", n, line)
		}
		key = strings.TrimSpace(key)
		if key == "" {
			return nil, fmt.Errorf("line %d: no name before the =", n)
		}
		if _, dup := values[key]; dup {
			return nil, fmt.Errorf("line %d: %s is set twice", n, key)
		}

		value = strings.TrimSpace(value)
		switch {
		case len(value) >= 2 && value[0] == '"' && value[len(value)-1] == '"',
			len(value) >= 2 && value[0] == '\'' && value[len(value)-1] == '\'':
			value = value[1 : len(value)-1]
		default:
			// An unquoted value ends at a ` #` comment. The space is required,
			// so a value that is itself a number with a # in it -- or a bare
			// #-prefixed token -- is not silently truncated.
			if i := strings.Index(value, " #"); i >= 0 {
				value = strings.TrimSpace(value[:i])
			}
		}
		values[key] = value
	}
	if err := s.Err(); err != nil {
		return nil, err
	}
	return values, nil
}

// Lookup returns a getenv-shaped function that reads from values, falling back
// to the real environment.
//
// **The real environment wins.** That is the usual convention and it is the
// useful one: a one-off override on the command line should not need the file
// edited and put back.
func Lookup(values map[string]string) func(string) string {
	return func(key string) string {
		if v := os.Getenv(key); v != "" {
			return v
		}
		return values[key]
	}
}
