// Package qtypes reads and writes Quazal's primitive wire types.
//
// Everything is little endian, including on the PS3, which is a big-endian
// machine. That is confirmed against captured traffic: the client sends a
// string length of 0x000c ahead of an eleven-character name plus terminator.
//
// Strings are the type most easily got wrong. The length prefix is 16 bits and
// counts the terminating NUL, and the bytes are single-byte characters rather
// than UTF-8, so a name outside ASCII round-trips as Latin-1.
package qtypes

import (
	"encoding/binary"
	"errors"
	"fmt"
	"math"
)

// ErrTruncated means a read ran past the end of the buffer.
var ErrTruncated = errors.New("qtypes: buffer truncated")

// Writer builds a Quazal-encoded buffer.
//
// Writes cannot fail, so nothing returns an error; the accumulated bytes come
// out of Bytes.
type Writer struct {
	buf []byte
}

// NewWriter returns an empty Writer.
func NewWriter() *Writer { return &Writer{} }

// Bytes returns the encoded buffer.
func (w *Writer) Bytes() []byte { return w.buf }

// Len reports how many bytes have been written.
func (w *Writer) Len() int { return len(w.buf) }

// U8 writes a byte.
func (w *Writer) U8(v uint8) *Writer {
	w.buf = append(w.buf, v)
	return w
}

// I8 writes a signed byte.
//
// Distinct from U8 because the client sign-extends some single-byte fields as
// it decodes them -- statistic part identifiers among them, with extsb at
// 0x13d3910 -- so the two are not interchangeable for any value above 127.
func (w *Writer) I8(v int8) *Writer {
	return w.U8(uint8(v))
}

// Bool writes a boolean as a single byte.
func (w *Writer) Bool(v bool) *Writer {
	if v {
		return w.U8(1)
	}
	return w.U8(0)
}

// U16 writes a 16-bit value.
func (w *Writer) U16(v uint16) *Writer {
	w.buf = binary.LittleEndian.AppendUint16(w.buf, v)
	return w
}

// U32 writes a 32-bit value.
func (w *Writer) U32(v uint32) *Writer {
	w.buf = binary.LittleEndian.AppendUint32(w.buf, v)
	return w
}

// U64 writes a 64-bit value.
func (w *Writer) U64(v uint64) *Writer {
	w.buf = binary.LittleEndian.AppendUint64(w.buf, v)
	return w
}

// Float writes an IEEE 754 single.
//
// Some fields that look like integers are not: the statistic record's third
// word is loaded with lfs at 0x13d316c, so writing it as an integer is right
// only by the accident that zero has the same bits either way.
func (w *Writer) Float(v float32) *Writer {
	return w.U32(math.Float32bits(v))
}

// Double writes an IEEE 754 double.
func (w *Writer) Double(v float64) *Writer {
	return w.U64(math.Float64bits(v))
}

// Raw appends bytes with no length prefix.
func (w *Writer) Raw(b []byte) *Writer {
	w.buf = append(w.buf, b...)
	return w
}

// String writes a Quazal string: a 16-bit length that includes the terminating
// NUL, then the characters, then the NUL.
//
// An empty string is written as a length of one followed by the terminator,
// which is what the client expects for an absent value.
func (w *Writer) String(s string) *Writer {
	w.U16(uint16(len(s) + 1))
	w.buf = append(w.buf, s...)
	return w.U8(0)
}

// Buffer writes a byte buffer prefixed with a 32-bit length.
func (w *Writer) Buffer(b []byte) *Writer {
	w.U32(uint32(len(b)))
	return w.Raw(b)
}

// QBuffer writes a byte buffer prefixed with a 16-bit length.
func (w *Writer) QBuffer(b []byte) *Writer {
	w.U16(uint16(len(b)))
	return w.Raw(b)
}

// ListLen writes the 32-bit element count that precedes a list.
func (w *Writer) ListLen(n int) *Writer { return w.U32(uint32(n)) }

// StringList writes a list of strings.
func (w *Writer) StringList(items []string) *Writer {
	w.ListLen(len(items))
	for _, s := range items {
		w.String(s)
	}
	return w
}

// Reader decodes a Quazal-encoded buffer.
type Reader struct {
	data []byte
	pos  int
}

// NewReader returns a Reader over data.
func NewReader(data []byte) *Reader { return &Reader{data: data} }

// Remaining reports how many bytes are left.
func (r *Reader) Remaining() int { return len(r.data) - r.pos }

// Rest returns the unread bytes without consuming them.
func (r *Reader) Rest() []byte { return r.data[r.pos:] }

func (r *Reader) take(n int) ([]byte, error) {
	if n < 0 || r.pos+n > len(r.data) {
		return nil, fmt.Errorf("%w: wanted %d bytes at offset %d of %d", ErrTruncated, n, r.pos, len(r.data))
	}
	b := r.data[r.pos : r.pos+n]
	r.pos += n
	return b, nil
}

// U8 reads a byte.
func (r *Reader) U8() (uint8, error) {
	b, err := r.take(1)
	if err != nil {
		return 0, err
	}
	return b[0], nil
}

// Bool reads a single-byte boolean.
func (r *Reader) Bool() (bool, error) {
	v, err := r.U8()
	return v != 0, err
}

// U16 reads a 16-bit value.
func (r *Reader) U16() (uint16, error) {
	b, err := r.take(2)
	if err != nil {
		return 0, err
	}
	return binary.LittleEndian.Uint16(b), nil
}

// U32 reads a 32-bit value.
func (r *Reader) U32() (uint32, error) {
	b, err := r.take(4)
	if err != nil {
		return 0, err
	}
	return binary.LittleEndian.Uint32(b), nil
}

// U64 reads a 64-bit value.
func (r *Reader) U64() (uint64, error) {
	b, err := r.take(8)
	if err != nil {
		return 0, err
	}
	return binary.LittleEndian.Uint64(b), nil
}

// Double reads an IEEE 754 double.
// Float reads a 32-bit IEEE-754 value, the counterpart of Writer.Float.
func (r *Reader) Float() (float32, error) {
	v, err := r.U32()
	return math.Float32frombits(v), err
}

func (r *Reader) Double() (float64, error) {
	v, err := r.U64()
	return math.Float64frombits(v), err
}

// String reads a Quazal string, dropping the terminating NUL.
func (r *Reader) String() (string, error) {
	n, err := r.U16()
	if err != nil {
		return "", err
	}
	if n == 0 {
		// A zero length is malformed: the terminator alone would be one.
		return "", fmt.Errorf("qtypes: string length is zero")
	}
	b, err := r.take(int(n))
	if err != nil {
		return "", err
	}
	return string(b[:n-1]), nil
}

// Buffer reads a byte buffer with a 32-bit length prefix.
func (r *Reader) Buffer() ([]byte, error) {
	n, err := r.U32()
	if err != nil {
		return nil, err
	}
	return r.take(int(n))
}

// QBuffer reads a byte buffer with a 16-bit length prefix.
func (r *Reader) QBuffer() ([]byte, error) {
	n, err := r.U16()
	if err != nil {
		return nil, err
	}
	return r.take(int(n))
}

// ListLen reads the 32-bit element count that precedes a list.
func (r *Reader) ListLen() (int, error) {
	n, err := r.U32()
	return int(n), err
}
