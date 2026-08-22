package main

import "testing"

// A short reply must fail the bounds check rather than being padded out.
//
// If this breaks, the tool starts accepting truncated replies and stops being
// able to answer the only question it exists to answer.
func TestBoundsCheckRejectsAReplyShorterThanItClaims(t *testing.T) {
	// A string claiming five bytes with only two behind it.
	s := NewStream([]byte{0x05, 0x00, 'h', 'i'})
	res := s.ReadString()
	if res.Accepted {
		t.Fatalf("a string claiming 5 bytes with 2 available was accepted")
	}
	if !s.Overrun() {
		t.Errorf("the overrun flag was not set; 0x3098e0 sets it whenever a read asks for more than remains")
	}
}

// The length is read little-endian even though the console is big-endian.
//
// If this breaks, every length is read byte-swapped and well-formed replies are
// reported as malformed.
func TestLengthIsReadLittleEndian(t *testing.T) {
	body := append([]byte{0x00, 0x01}, make([]byte, 256)...)
	s := NewStream(body)
	res := s.ReadString()
	if !res.Accepted || res.LengthRead != 256 {
		t.Fatalf("length = %d, accepted = %t; want 256 accepted", res.LengthRead, res.Accepted)
	}
}

// A zero length finishes the string without consuming a payload.
//
// If this breaks, the tool demands a terminator byte the binary never reads and
// rejects a reply the client would take.
func TestZeroLengthStringConsumesNoPayload(t *testing.T) {
	s := NewStream([]byte{0x00, 0x00, 0xAA})
	res := s.ReadString()
	if !res.Accepted || res.Value != "" {
		t.Fatalf("value = %q, accepted = %t; want empty accepted", res.Value, res.Accepted)
	}
	if s.Remaining() != 1 {
		t.Errorf("remaining = %d, want 1; a zero length must not consume payload", s.Remaining())
	}
}

// A body too short even for the two length bytes leaves the overrun flag set.
//
// If this breaks, an empty reply looks well formed and the tool stops
// distinguishing "the server said nothing" from "the server said something
// valid".
func TestAnEmptyBodyIsRecordedAsAnOverrun(t *testing.T) {
	s := NewStream(nil)
	res := s.ReadString()
	if !res.LengthTruncated {
		t.Fatalf("an empty body was not recorded as a truncated length")
	}
	if !s.Overrun() {
		t.Errorf("the overrun flag was not set")
	}
}
