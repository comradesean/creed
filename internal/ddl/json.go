package ddl

import "encoding/json"

// JSON renders the file and its trees as indented JSON. Property names match
// the reference C# tool so the output can be diffed against it.
func (f *File) JSON() ([]byte, error) {
	return json.MarshalIndent(f, "", "  ")
}
