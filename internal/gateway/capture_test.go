package gateway

import (
	"bytes"
	"os"
	"path/filepath"
	"testing"
)

// A capture is the only durable record of traffic whose format we do not yet
// understand, so round-tripping it exactly is the whole point.
func TestCaptureRoundTrip(t *testing.T) {
	path := filepath.Join(t.TempDir(), "test.acbcap")

	c, err := NewCapture(path)
	if err != nil {
		t.Fatalf("NewCapture: %v", err)
	}

	want := []struct {
		dir  Direction
		peer string
		data []byte
	}{
		{Inbound, "192.168.1.50:3658", []byte{0x3F, 0x31, 0x00, 0x00}},
		{Outbound, "192.168.1.50:3658", []byte{0x31, 0x3F, 0x08, 0x00, 0xFF}},
		{Inbound, "192.168.1.50:3658", nil},
		{Inbound, "10.0.0.2:1", bytes.Repeat([]byte{0xAB}, 1400)},
	}
	for _, w := range want {
		if err := c.Record(w.dir, w.peer, w.data); err != nil {
			t.Fatalf("Record: %v", err)
		}
	}
	if got := c.Count(); got != uint64(len(want)) {
		t.Errorf("Count = %d, want %d", got, len(want))
	}
	if err := c.Close(); err != nil {
		t.Fatalf("Close: %v", err)
	}

	got, err := ReadCapture(path)
	if err != nil {
		t.Fatalf("ReadCapture: %v", err)
	}
	if len(got) != len(want) {
		t.Fatalf("read %d records, want %d", len(got), len(want))
	}
	for i := range want {
		if got[i].Direction != want[i].dir {
			t.Errorf("record %d: direction = %v, want %v", i, got[i].Direction, want[i].dir)
		}
		if got[i].Peer != want[i].peer {
			t.Errorf("record %d: peer = %q, want %q", i, got[i].Peer, want[i].peer)
		}
		if !bytes.Equal(got[i].Data, want[i].data) {
			t.Errorf("record %d: data = %x, want %x", i, got[i].Data, want[i].data)
		}
		if got[i].Time.IsZero() {
			t.Errorf("record %d: timestamp not recorded", i)
		}
	}
}

// Records are flushed as they are written, because the usual way a capture
// session ends is the emulator or the server being killed.
func TestCaptureIsReadableBeforeClose(t *testing.T) {
	path := filepath.Join(t.TempDir(), "partial.acbcap")

	c, err := NewCapture(path)
	if err != nil {
		t.Fatalf("NewCapture: %v", err)
	}
	defer c.Close()

	if err := c.Record(Inbound, "1.2.3.4:5", []byte{1, 2, 3}); err != nil {
		t.Fatalf("Record: %v", err)
	}

	got, err := ReadCapture(path)
	if err != nil {
		t.Fatalf("ReadCapture before close: %v", err)
	}
	if len(got) != 1 {
		t.Fatalf("read %d records, want 1", len(got))
	}
}

func TestReadCaptureRejectsForeignFile(t *testing.T) {
	path := filepath.Join(t.TempDir(), "junk.bin")
	if err := os.WriteFile(path, []byte("this is not a capture"), 0o644); err != nil {
		t.Fatal(err)
	}
	if _, err := ReadCapture(path); err == nil {
		t.Error("ReadCapture accepted a file that is not a capture")
	}
}
