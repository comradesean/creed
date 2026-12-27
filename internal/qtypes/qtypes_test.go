package qtypes

import (
	"bytes"
	"testing"
)

// The string encoding is the easiest thing to get wrong and the client is
// unforgiving about it, so pin the exact bytes. This is the encoding observed
// on the wire: a 16-bit length that counts the terminator, then the
// characters, then the terminator.
func TestStringEncoding(t *testing.T) {
	got := NewWriter().String("playerseven").Bytes()
	want := append([]byte{0x0c, 0x00}, append([]byte("playerseven"), 0x00)...)

	if !bytes.Equal(got, want) {
		t.Errorf("String(%q) = %x, want %x", "playerseven", got, want)
	}
}

// This is a byte sequence of the retail game, with an invented name, which is
// what fixed the byte order question.
func TestStringMatchesCapturedBytes(t *testing.T) {
	captured := []byte{0x0c, 0x00, 'p', 'l', 'a', 'y', 'e', 'r', 's', 'e', 'v', 'e', 'n', 0x00}

	got, err := NewReader(captured).String()
	if err != nil {
		t.Fatalf("String: %v", err)
	}
	if got != "playerseven" {
		t.Errorf("decoded %q, want %q", got, "playerseven")
	}
}

func TestStringRoundTrip(t *testing.T) {
	for _, want := range []string{"", "a", "Tracking", "playerseven", "a longer name with spaces"} {
		raw := NewWriter().String(want).Bytes()
		got, err := NewReader(raw).String()
		if err != nil {
			t.Errorf("String(%q): %v", want, err)
			continue
		}
		if got != want {
			t.Errorf("round trip: got %q, want %q", got, want)
		}
	}
}

func TestIntegerRoundTrip(t *testing.T) {
	w := NewWriter().
		U8(0x12).
		U16(0x3456).
		U32(0x789ABCDE).
		U64(0x0123456789ABCDEF).
		Bool(true).
		Bool(false)

	r := NewReader(w.Bytes())

	if v, err := r.U8(); err != nil || v != 0x12 {
		t.Errorf("U8 = %#x, %v", v, err)
	}
	if v, err := r.U16(); err != nil || v != 0x3456 {
		t.Errorf("U16 = %#x, %v", v, err)
	}
	if v, err := r.U32(); err != nil || v != 0x789ABCDE {
		t.Errorf("U32 = %#x, %v", v, err)
	}
	if v, err := r.U64(); err != nil || v != 0x0123456789ABCDEF {
		t.Errorf("U64 = %#x, %v", v, err)
	}
	if v, err := r.Bool(); err != nil || !v {
		t.Errorf("Bool = %v, %v", v, err)
	}
	if v, err := r.Bool(); err != nil || v {
		t.Errorf("Bool = %v, %v", v, err)
	}
	if r.Remaining() != 0 {
		t.Errorf("%d bytes left unread", r.Remaining())
	}
}

// Integers are little endian even on the big-endian PS3.
func TestIntegersAreLittleEndian(t *testing.T) {
	got := NewWriter().U32(0x11223344).Bytes()
	want := []byte{0x44, 0x33, 0x22, 0x11}
	if !bytes.Equal(got, want) {
		t.Errorf("U32 = %x, want %x", got, want)
	}
}

// Buffers and QBuffers differ only in the width of their length prefix, which
// makes them easy to confuse.
func TestBufferPrefixWidths(t *testing.T) {
	payload := []byte{1, 2, 3}

	if got := NewWriter().Buffer(payload).Bytes(); !bytes.Equal(got, []byte{3, 0, 0, 0, 1, 2, 3}) {
		t.Errorf("Buffer = %x, want a 32-bit prefix", got)
	}
	if got := NewWriter().QBuffer(payload).Bytes(); !bytes.Equal(got, []byte{3, 0, 1, 2, 3}) {
		t.Errorf("QBuffer = %x, want a 16-bit prefix", got)
	}

	back, err := NewReader(NewWriter().Buffer(payload).Bytes()).Buffer()
	if err != nil || !bytes.Equal(back, payload) {
		t.Errorf("Buffer round trip = %x, %v", back, err)
	}
	back, err = NewReader(NewWriter().QBuffer(payload).Bytes()).QBuffer()
	if err != nil || !bytes.Equal(back, payload) {
		t.Errorf("QBuffer round trip = %x, %v", back, err)
	}
}

func TestStringListRoundTrip(t *testing.T) {
	want := []string{"alpha", "beta", "gamma"}
	r := NewReader(NewWriter().StringList(want).Bytes())

	n, err := r.ListLen()
	if err != nil {
		t.Fatalf("ListLen: %v", err)
	}
	if n != len(want) {
		t.Fatalf("ListLen = %d, want %d", n, len(want))
	}
	for i, w := range want {
		got, err := r.String()
		if err != nil {
			t.Fatalf("item %d: %v", i, err)
		}
		if got != w {
			t.Errorf("item %d = %q, want %q", i, got, w)
		}
	}
}

// Reading past the end must fail rather than panic: the input is attacker
// controlled in the sense that it comes off the network.
func TestReadsAreBoundsChecked(t *testing.T) {
	raw := NewWriter().String("hello").U32(1).Bytes()

	for n := 0; n < len(raw); n++ {
		r := NewReader(raw[:n])
		// Whatever the truncation point, this must return an error and not
		// panic or return nonsense.
		if _, err := r.String(); err == nil {
			if _, err := r.U32(); err == nil && n < len(raw) {
				t.Errorf("reads succeeded on %d of %d bytes", n, len(raw))
			}
		}
	}
}

func TestZeroLengthStringIsRejected(t *testing.T) {
	if _, err := NewReader([]byte{0x00, 0x00}).String(); err == nil {
		t.Error("a zero length string should be rejected: the terminator alone is length one")
	}
}
