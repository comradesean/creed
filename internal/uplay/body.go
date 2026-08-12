package uplay

import (
	"bytes"
	"encoding/xml"
	"io"
	"net/http"
	"net/url"
	"strings"
)

// maxBody bounds how much of a POST is read. The largest thing the browser
// sends is a handful of short parameters, so anything past this is not a
// request we were going to understand.
const maxBody = 64 << 10

// readBody reads the request body and puts it back, so a handler can look for
// more than one parameter without the second lookup finding an empty stream.
func readBody(r *http.Request) ([]byte, error) {
	if r.Body == nil {
		return nil, nil
	}
	body, err := io.ReadAll(io.LimitReader(r.Body, maxBody))
	r.Body = io.NopCloser(bytes.NewReader(body))
	if err != nil {
		return body, err
	}
	return body, nil
}

// valueFromXML pulls a named element's text out of an XML body.
//
// The browser builds its POST bodies element by element from a parameter list,
// so the value wanted is the character data of the element with that name,
// wherever it sits in the tree. Matching on local name ignores the namespace
// prefixes it wraps them in.
func valueFromXML(body []byte, name string) string {
	dec := xml.NewDecoder(bytes.NewReader(body))
	for {
		tok, err := dec.Token()
		if err != nil {
			return ""
		}
		start, ok := tok.(xml.StartElement)
		if !ok || !strings.EqualFold(start.Name.Local, name) {
			continue
		}
		var text string
		if err := dec.DecodeElement(&text, &start); err != nil {
			return ""
		}
		if text = strings.TrimSpace(text); text != "" {
			return text
		}
	}
}

// valueFromForm pulls a named value out of a form-encoded body.
func valueFromForm(body []byte, name string) string {
	values, err := url.ParseQuery(string(body))
	if err != nil {
		return ""
	}
	return values.Get(name)
}
