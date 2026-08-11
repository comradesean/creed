package ddl

import (
	"fmt"
)

// Magic is the 32-bit tag that marks the start of a Quazal DDL binary parse
// tree (BPT). All integers in a BPT are big-endian.
const Magic uint32 = 0xCD652312

// maxStringLen mirrors the sanity limit used by the reference C# parser: any
// declared string length above this is treated as a sign that we are not
// actually looking at a parse tree.
const maxStringLen = 1000

// parseError is the error type panicked by the reader helpers and recovered by
// ParseTreeAt. Using panic/recover keeps the deeply recursive element parsers
// free of error plumbing, in the style of encoding/json's internal decoder.
type parseError struct {
	Offset int
	Msg    string
}

func (e *parseError) Error() string {
	return fmt.Sprintf("%s (at 0x%08X)", e.Msg, e.Offset)
}

// reader is a big-endian cursor over an in-memory binary.
type reader struct {
	data []byte
	pos  int
}

func (r *reader) fail(format string, args ...any) {
	panic(&parseError{Offset: r.pos, Msg: fmt.Sprintf(format, args...)})
}

func (r *reader) need(n int) {
	if r.pos+n > len(r.data) {
		r.fail("unexpected end of data: want %d byte(s), have %d", n, len(r.data)-r.pos)
	}
}

func (r *reader) u8() uint8 {
	r.need(1)
	b := r.data[r.pos]
	r.pos++
	return b
}

func (r *reader) u32() uint32 {
	r.need(4)
	b := r.data[r.pos : r.pos+4]
	r.pos += 4
	return uint32(b[0])<<24 | uint32(b[1])<<16 | uint32(b[2])<<8 | uint32(b[3])
}

// str reads a u32 length followed by that many bytes. The stored length
// includes the terminating NUL, which is trimmed from the returned value.
func (r *reader) str() string {
	n := r.u32()
	if n > maxStringLen {
		r.fail("implausible string length %d", n)
	}
	r.need(int(n))
	b := r.data[r.pos : r.pos+int(n)]
	r.pos += int(n)
	for len(b) > 0 && b[len(b)-1] == 0 {
		b = b[:len(b)-1]
	}
	return string(b)
}

// align advances the cursor to the next 4-byte boundary.
func (r *reader) align4() {
	for r.pos%4 != 0 && r.pos < len(r.data) {
		r.pos++
	}
}
