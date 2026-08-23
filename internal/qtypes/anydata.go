package qtypes

import "fmt"

// AnyData is Quazal's tagged union: a named class and its encoded contents.
//
// It appears wherever a call takes something whose type varies by platform,
// such as the login credentials, which are a Ubisoft account on PC and a
// PlayStation Network ticket on PS3.
type AnyData struct {
	// ClassName identifies the structure, for example "SonyNPTicket".
	ClassName string

	// Data is the encoded structure, left opaque here because its shape
	// depends entirely on the class.
	Data []byte
}

// AnyData reads a tagged union.
func (r *Reader) AnyData() (*AnyData, error) {
	name, err := r.String()
	if err != nil {
		return nil, fmt.Errorf("qtypes: reading AnyData class name: %w", err)
	}
	data, err := r.Buffer()
	if err != nil {
		return nil, fmt.Errorf("qtypes: reading AnyData %q contents: %w", name, err)
	}
	return &AnyData{ClassName: name, Data: data}, nil
}

// AnyData writes a tagged union.
func (w *Writer) AnyData(d *AnyData) *Writer {
	return w.String(d.ClassName).Buffer(d.Data)
}
