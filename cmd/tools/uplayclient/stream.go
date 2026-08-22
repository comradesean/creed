package main

import "fmt"

// This file reimplements the Quazal serialisation stream exactly as
// UPlayBrowser.ppu.elf implements it, so a reply body can be judged the way the
// real overlay judges it.
//
// Every function here names the address in the binary it was read from. Where
// the binary's intent could not be established the comment says so rather than
// guessing; nothing in this file is a plausible-looking check that the ELF does
// not perform.
//
// Reference binary:
//   PS3_GAME/USRDIR/UPlayBrowser.ppu.elf   (BLUS30537, big-endian PPC64)
//
// The stream object is three fields the reads below depend on:
//   +0x00  byte   overrun flag, set when a read asked for more than remains
//   +0x04  ptr    the buffer object, whose +0x0C is the readable length
//   +0x08  u32    the read position
// read from 0x3098e0 and 0x31d8c8.

// Stream is a read cursor over a reply body.
//
// The wire is little-endian while the console is big-endian, so every multi-byte
// value is byte-reversed as it is read; the reversal is at 0x31dac4 (32-bit),
// 0x31dc18 (16-bit) and in the generic path from 0x31d9c0.
type Stream struct {
	buf []byte
	pos int

	// overrun is the sticky flag the ELF stores in the stream's first byte
	// when a read runs past the end (0x309904). It is what distinguishes a
	// body that merely stopped early from one that was fully consumed.
	overrun bool

	// trace records what was read and which address performed the check, so a
	// rejection can be explained in the binary's own terms.
	trace []string
}

// NewStream starts a read over a reply body.
func NewStream(body []byte) *Stream { return &Stream{buf: body} }

// Remaining is the count the bounds check compares against: the buffer's
// readable length less the position (0x3098e0, `subf r0,r11,r0`).
func (s *Stream) Remaining() int { return len(s.buf) - s.pos }

// Pos is how far the client would have consumed.
func (s *Stream) Pos() int { return s.pos }

// Overrun reports whether any read ran past the end of the body.
func (s *Stream) Overrun() bool { return s.overrun }

// Trace is the decode log, one line per step, each citing an address.
func (s *Stream) Trace() []string { return s.trace }

func (s *Stream) note(format string, args ...any) {
	s.trace = append(s.trace, fmt.Sprintf(format, args...))
}

// EnsureAvailable is 0x3098e0.
//
//	r0 = buffer->length - this->position
//	if r0 >= n            return 1
//	this->[0] = 1 ; return 0      (0x3098fc..0x309904)
//
// The flag it sets is the only record the client keeps that a reply was too
// short, so it is the field this tool watches to decide truncation.
func (s *Stream) EnsureAvailable(n int) bool {
	if s.Remaining() >= n {
		return true
	}
	s.overrun = true
	return false
}

// transfer is 0x31d8c8: the byte move behind every read.
//
// It asks EnsureAvailable first. When there is not enough left it does not
// abandon the read -- it clamps the count to what remains, moves that much,
// advances the position and returns failure (0x31d954..0x31d968, then
// 0x31d918..0x31d92c). A caller that ignores the return value therefore reads
// a partly-filled value, which is why a short reply can leave the client
// holding a plausible-looking but wrong field.
func (s *Stream) transfer(n int) ([]byte, bool) {
	ok := s.EnsureAvailable(n)
	if !ok {
		n = s.Remaining()
	}
	out := s.buf[s.pos : s.pos+n]
	s.pos += n
	return out, ok
}

// ReadWrite is 0x31d96c: read count elements of elemSize bytes each, reversing
// the bytes of each element.
//
// Sizes 4, 8 and 2 have their own paths (0x31da78, 0x31db24, 0x31dbdc); any
// other size falls into the generic loop at 0x31d9c0, which moves the element
// one byte at a time into descending addresses -- the same reversal, spelt out.
// Element size 1 therefore reads straight through, which is how string and
// buffer payloads are read.
//
// A count of zero returns success without touching the stream (0x31dc40). The
// loop stops at the first element that fails (0x31da2c).
func (s *Stream) ReadWrite(elemSize, count int) ([][]byte, bool) {
	if count == 0 {
		return nil, true
	}
	out := make([][]byte, 0, count)
	for i := 0; i < count; i++ {
		raw, ok := s.transfer(elemSize)
		el := make([]byte, len(raw))
		for j := range raw {
			el[len(raw)-1-j] = raw[j]
		}
		out = append(out, el)
		if !ok {
			return out, false
		}
	}
	return out, true
}

// U16 reads one 16-bit value, the size the string length is read at (0x3046f4
// calls ReadWrite with elemSize 2, count 1).
func (s *Stream) U16() (uint16, bool) {
	els, ok := s.ReadWrite(2, 1)
	if !ok || len(els) == 0 || len(els[0]) < 2 {
		return 0, false
	}
	return uint16(els[0][0])<<8 | uint16(els[0][1]), true
}

// U32 reads one 32-bit value. The response dispatcher reads its selector this
// way (0x2e8a14 calls ReadWrite with elemSize 4, count 1).
func (s *Stream) U32() (uint32, bool) {
	els, ok := s.ReadWrite(4, 1)
	if !ok || len(els) == 0 || len(els[0]) < 4 {
		return 0, false
	}
	e := els[0]
	return uint32(e[0])<<24 | uint32(e[1])<<16 | uint32(e[2])<<8 | uint32(e[3]), true
}

// StringResult is what the string codec at 0x3046c0 decided, split into the
// value it produced and the return code it handed back.
type StringResult struct {
	Value string

	// Accepted is the codec's own return value. It is 0 only on the
	// out-of-room path at 0x30474c; note that a body too short to hold even
	// the two length bytes returns 1 (0x304704 branches away, 0x304708 loads
	// 1), so this alone does not mean the body was well formed.
	Accepted bool

	// LengthRead is the u16 that came off the wire, which counts the
	// terminating NUL as well as the characters.
	LengthRead uint16

	// LengthTruncated records that the two length bytes themselves ran past
	// the end of the body.
	LengthTruncated bool
}

// ReadString is 0x3046c0, the codec every String parameter goes through.
//
// In order:
//
//	0x3046f4  read a u16 length
//	0x304704  if that read failed, return 1 without consuming anything
//	0x304738  EnsureAvailable(length)
//	0x30474c  if there is not that much left, return 0 -- the one hard reject
//	0x304754  a length of 0 finishes here, consuming no payload
//	0x30475c  reserve length+1 bytes, so the length counts the NUL
//	0x3047d4  read exactly length bytes at element size 1
//
// The client reserves one byte more than it reads, which is what makes the
// length inclusive of the terminator. Nothing at these addresses compares the
// final byte against zero, so this tool reports an unterminated string rather
// than rejecting it.
func (s *Stream) ReadString() StringResult {
	n, ok := s.U16()
	if !ok {
		s.note("0x3046f4: reading the string length ran past the end of the body (overrun flag set at 0x309904)")
		return StringResult{Accepted: true, LengthTruncated: true}
	}
	s.note("0x3046f4: string length %d, which counts the terminating NUL (0x30475c reserves length+1)", n)

	if !s.EnsureAvailable(int(n)) {
		s.note("0x304738: the body has %d bytes left but the string claims %d; 0x30474c returns failure", s.Remaining(), n)
		return StringResult{Accepted: false, LengthRead: n}
	}
	if n == 0 {
		s.note("0x304754: a zero length finishes the string with no payload read")
		return StringResult{Accepted: true, LengthRead: 0}
	}

	els, _ := s.ReadWrite(1, int(n))
	raw := make([]byte, 0, n)
	for _, e := range els {
		raw = append(raw, e...)
	}
	s.note("0x3047d4: read %d payload bytes", len(raw))
	return StringResult{Value: string(raw), Accepted: true, LengthRead: n}
}
