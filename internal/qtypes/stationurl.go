package qtypes

import (
	"fmt"
	"sort"
	"strconv"
	"strings"
)

// StationURL describes how to reach a station: a server, or a peer for the
// peer-to-peer gameplay traffic.
//
// It travels as a plain Quazal string of the form
//
//	prudp:/address=192.168.1.100;port=3658;sid=15
//
// The scheme is followed by ":/" and then semicolon-separated key=value pairs.
// Which keys appear varies, and unrecognised ones must survive a round trip
// because a peer's URL is republished to other peers verbatim.
type StationURL struct {
	// Scheme is prudp for a plain connection or prudps for a secure one.
	Scheme string

	// Params holds every key in the order it appeared.
	Params map[string]string

	// order preserves the original key order so a parsed URL re-encodes
	// identically.
	order []string
}

// Well-known station URL parameters.
const (
	ParamAddress = "address"
	ParamPort    = "port"
	ParamStream  = "stream"
	ParamType    = "type"
	ParamSID     = "sid"
	ParamCID     = "CID"
	ParamPID     = "PID"
	ParamRVCID   = "RVCID"
)

// NewStationURL builds an empty URL with the given scheme.
func NewStationURL(scheme string) *StationURL {
	return &StationURL{Scheme: scheme, Params: map[string]string{}}
}

// ParseStationURL decodes a station URL.
func ParseStationURL(s string) (*StationURL, error) {
	scheme, rest, ok := strings.Cut(s, ":/")
	if !ok {
		return nil, fmt.Errorf("qtypes: %q is not a station URL", s)
	}

	u := NewStationURL(scheme)
	for _, field := range strings.Split(rest, ";") {
		if field == "" {
			continue
		}
		key, value, _ := strings.Cut(field, "=")
		u.Set(key, value)
	}
	return u, nil
}

// Set assigns a parameter, remembering the order keys were first seen in.
func (u *StationURL) Set(key, value string) *StationURL {
	if _, seen := u.Params[key]; !seen {
		u.order = append(u.order, key)
	}
	u.Params[key] = value
	return u
}

// SetInt assigns a numeric parameter.
func (u *StationURL) SetInt(key string, value int) *StationURL {
	return u.Set(key, strconv.Itoa(value))
}

// Get returns a parameter.
func (u *StationURL) Get(key string) string { return u.Params[key] }

// Int returns a numeric parameter, or zero if absent or malformed.
func (u *StationURL) Int(key string) int {
	n, err := strconv.Atoi(u.Params[key])
	if err != nil {
		return 0
	}
	return n
}

// Address returns the host.
func (u *StationURL) Address() string { return u.Get(ParamAddress) }

// Port returns the UDP port.
func (u *StationURL) Port() int { return u.Int(ParamPort) }

// Clone returns an independent copy, key order included.
//
// This exists so a URL can be corrected rather than rebuilt. A peer's address
// is republished to other peers, and every key in it -- including ones we do
// not recognise -- is the publisher's own statement about how it wants to be
// reached, so amending a copy preserves what building a fresh URL would throw
// away.
func (u *StationURL) Clone() *StationURL {
	c := &StationURL{
		Scheme: u.Scheme,
		Params: make(map[string]string, len(u.Params)),
		order:  append([]string(nil), u.order...),
	}
	for k, v := range u.Params {
		c.Params[k] = v
	}
	return c
}

// String re-encodes the URL, preserving the original parameter order and
// appending any keys added afterwards in a stable order.
func (u *StationURL) String() string {
	var b strings.Builder
	b.WriteString(u.Scheme)
	b.WriteString(":/")

	written := make(map[string]bool, len(u.Params))
	first := true

	write := func(key string) {
		if !first {
			b.WriteByte(';')
		}
		first = false
		b.WriteString(key)
		b.WriteByte('=')
		b.WriteString(u.Params[key])
		written[key] = true
	}

	for _, key := range u.order {
		if _, ok := u.Params[key]; ok && !written[key] {
			write(key)
		}
	}

	// Anything set without going through Set, defensively.
	var extra []string
	for key := range u.Params {
		if !written[key] {
			extra = append(extra, key)
		}
	}
	sort.Strings(extra)
	for _, key := range extra {
		write(key)
	}

	return b.String()
}

// StationURL reads a station URL from the buffer.
func (r *Reader) StationURL() (*StationURL, error) {
	s, err := r.String()
	if err != nil {
		return nil, err
	}
	return ParseStationURL(s)
}

// StationURL writes a station URL.
func (w *Writer) StationURL(u *StationURL) *Writer { return w.String(u.String()) }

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
