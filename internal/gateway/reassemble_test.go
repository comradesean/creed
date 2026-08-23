package gateway

import (
	"bytes"
	"testing"

	"github.com/comradesean/acb-server/internal/prudp"
)

// frag builds the minimal packet reassemble looks at: a part number and a
// payload.
func frag(part uint8, payload []byte) *prudp.Packet {
	return &prudp.Packet{PartNumber: part, Payload: payload}
}

// A part-zero packet with nothing in progress is an ordinary whole message and
// comes back untouched.
func TestWholeMessagePassesThrough(t *testing.T) {
	c := &Connection{}
	payload := []byte("whole")
	got, err := c.reassemble(1, frag(0, payload))
	if err != nil {
		t.Fatalf("reassemble: %v", err)
	}
	if !bytes.Equal(got, payload) {
		t.Errorf("got %q, want %q", got, payload)
	}
}

// The client numbers fragments from one and marks the last with zero. The
// two-fragment case is the exact shape the server logs recorded failing for
// every fragmented request: part 1 buffered, then the part-0 terminator
// rejected as out of order because the order check had no exemption for zero.
func TestTwoFragmentMessageReassembles(t *testing.T) {
	c := &Connection{}
	if got, err := c.reassemble(1, frag(1, []byte("first "))); err != nil || got != nil {
		t.Fatalf("part 1: got %q, err %v; want buffered", got, err)
	}
	got, err := c.reassemble(1, frag(0, []byte("second")))
	if err != nil {
		t.Fatalf("part 0: %v", err)
	}
	if want := []byte("first second"); !bytes.Equal(got, want) {
		t.Errorf("got %q, want %q", got, want)
	}
}

// A longer run: parts 1..3 then the zero terminator, concatenated in order.
func TestManyFragmentMessageReassembles(t *testing.T) {
	c := &Connection{}
	var want []byte
	for part := uint8(1); part <= 3; part++ {
		piece := bytes.Repeat([]byte{part}, 4)
		want = append(want, piece...)
		if got, err := c.reassemble(9, frag(part, piece)); err != nil || got != nil {
			t.Fatalf("part %d: got %q, err %v; want buffered", part, got, err)
		}
	}
	tail := []byte("tail")
	want = append(want, tail...)
	got, err := c.reassemble(9, frag(0, tail))
	if err != nil {
		t.Fatalf("part 0: %v", err)
	}
	if !bytes.Equal(got, want) {
		t.Errorf("got %q, want %q", got, want)
	}
}

// A message must start at part 1; anything else with nothing in progress is a
// gap and is refused.
func TestMessageMustStartAtOne(t *testing.T) {
	c := &Connection{}
	if _, err := c.reassemble(1, frag(2, []byte("x"))); err == nil {
		t.Error("part 2 with nothing in progress was accepted")
	}
}

// A skipped part discards the buffer, and the port recovers for the next
// message.
func TestGapDiscardsAndPortRecovers(t *testing.T) {
	c := &Connection{}
	if _, err := c.reassemble(1, frag(1, []byte("a"))); err != nil {
		t.Fatalf("part 1: %v", err)
	}
	if _, err := c.reassemble(1, frag(3, []byte("c"))); err == nil {
		t.Fatal("part 3 after part 1 was accepted")
	}
	// The discarded message must not bleed into the next one.
	got, err := c.reassemble(1, frag(0, []byte("fresh")))
	if err != nil {
		t.Fatalf("whole message after discard: %v", err)
	}
	if want := []byte("fresh"); !bytes.Equal(got, want) {
		t.Errorf("got %q, want %q", got, want)
	}
}

// Fragments accumulate per virtual port, so interleaved messages on two ports
// stay separate.
func TestPortsReassembleIndependently(t *testing.T) {
	c := &Connection{}
	if _, err := c.reassemble(1, frag(1, []byte("A1"))); err != nil {
		t.Fatalf("port 1 part 1: %v", err)
	}
	if _, err := c.reassemble(2, frag(1, []byte("B1"))); err != nil {
		t.Fatalf("port 2 part 1: %v", err)
	}
	got, err := c.reassemble(1, frag(0, []byte("A2")))
	if err != nil {
		t.Fatalf("port 1 part 0: %v", err)
	}
	if want := []byte("A1A2"); !bytes.Equal(got, want) {
		t.Errorf("port 1 got %q, want %q", got, want)
	}
	got, err = c.reassemble(2, frag(0, []byte("B2")))
	if err != nil {
		t.Fatalf("port 2 part 0: %v", err)
	}
	if want := []byte("B1B2"); !bytes.Equal(got, want) {
		t.Errorf("port 2 got %q, want %q", got, want)
	}
}

// A SYN restarts the port: whatever was half-assembled belongs to the session
// that ended and must not prepend itself to the next message.
func TestDropReassemblyClearsThePort(t *testing.T) {
	c := &Connection{}
	if _, err := c.reassemble(1, frag(1, []byte("stale"))); err != nil {
		t.Fatalf("part 1: %v", err)
	}
	c.dropReassembly(1)
	got, err := c.reassemble(1, frag(0, []byte("clean")))
	if err != nil {
		t.Fatalf("after drop: %v", err)
	}
	if want := []byte("clean"); !bytes.Equal(got, want) {
		t.Errorf("got %q, want %q", got, want)
	}
}

// The buffer is bounded; a message that grows past the cap is refused rather
// than held.
func TestReassemblyIsBounded(t *testing.T) {
	c := &Connection{}
	big := make([]byte, maxReassembly)
	if _, err := c.reassemble(1, frag(1, big)); err != nil {
		t.Fatalf("first fragment at the cap: %v", err)
	}
	if _, err := c.reassemble(1, frag(2, []byte("overflow"))); err == nil {
		t.Error("message past the cap was accepted")
	}
}
