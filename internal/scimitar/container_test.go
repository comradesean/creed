package scimitar

import (
	"bytes"
	"encoding/binary"
	"os"
	"testing"

	"github.com/comradesean/acb-server/internal/cxb"
)

const referenceArchive = "../../store/gamesettings_c1380_d873_s6285.cxb"

// Every block of the reference archive must present as a container. This
// validates the framing against real data, which is all we can check without an
// LZO2A decompressor.
func TestReferenceBlocksAreContainers(t *testing.T) {
	data, err := os.ReadFile(referenceArchive)
	if err != nil {
		t.Skipf("reference archive not available: %v", err)
	}
	archive, err := cxb.Parse(data)
	if err != nil {
		t.Fatalf("parsing archive: %v", err)
	}

	for _, e := range archive.Entries {
		c, err := ParseHeader(e.Data)
		if err != nil {
			t.Errorf("block %q: %v", e.Name, err)
			continue
		}
		if c.Header.Version != 1 {
			t.Errorf("block %q: version %d, want 1", e.Name, c.Header.Version)
		}
		if c.Header.Compression != CompressionLZO2A {
			t.Errorf("block %q: compression %d, want LZO2A", e.Name, c.Header.Compression)
		}
		if c.Header.ChunkSize != DefaultChunkSize {
			t.Errorf("block %q: chunk size %#x", e.Name, c.Header.ChunkSize)
		}

		// The chunks must account for the declared total exactly.
		var total uint32
		for _, ch := range c.Chunks {
			total += ch.Size
			if ch.Flag != 1 {
				t.Errorf("block %q: chunk flag %d, expected 1 throughout the reference", e.Name, ch.Flag)
			}
		}
		if total != c.Header.TotalSize {
			t.Errorf("block %q: chunks total %d, header says %d", e.Name, total, c.Header.TotalSize)
		}
	}
}

// Chunking must match the game's, so that a container we build differs from a
// real one only in whether the payload is compressed.
func TestBuildChunking(t *testing.T) {
	payload := bytes.Repeat([]byte("x"), DefaultChunkSize*2+123)

	raw, err := Build(payload, CompressionLZO1X1)
	if err != nil {
		t.Fatalf("Build: %v", err)
	}

	c, err := ParseHeader(raw)
	if err != nil {
		t.Fatalf("ParseHeader: %v", err)
	}
	if c.Header.TotalSize != uint32(len(payload)) {
		t.Errorf("total size = %d, want %d", c.Header.TotalSize, len(payload))
	}
	if len(c.Chunks) != 3 {
		t.Fatalf("built %d chunks, want 3", len(c.Chunks))
	}
	for i, ch := range c.Chunks {
		want := uint32(DefaultChunkSize)
		if i == 2 {
			want = 123
		}
		if ch.Size != want {
			t.Errorf("chunk %d size = %d, want %d", i, ch.Size, want)
		}
	}

	back, err := c.Payload()
	if err != nil {
		t.Fatalf("Payload: %v", err)
	}
	if !bytes.Equal(back, payload) {
		t.Error("payload did not survive the round trip")
	}
}

func TestParseHeaderRejectsForeignData(t *testing.T) {
	if _, err := ParseHeader(bytes.Repeat([]byte{0xAA}, 64)); err == nil {
		t.Error("ParseHeader accepted data with no magic")
	}
	if _, err := ParseHeader(nil); err == nil {
		t.Error("ParseHeader accepted an empty buffer")
	}
}

// A stored chunk's header is five bytes, not thirteen. The client's
// ReadChunkHeader at 0x1074cf4 branches on the flag and reads a single length
// when it is zero, so a writer that emits the compressed header with a zero
// flag hands it a length and a checksum it will consume as payload and then
// runs off the end of the block.
//
// This is worth a test of its own because the mistake is invisible from our
// side: our own parser used to read back what our own writer produced.
func TestStoredChunkHeaderIsFiveBytes(t *testing.T) {
	payload := bytes.Repeat([]byte{0xAB}, 100)

	built, err := Build(payload, CompressionLZO1X1)
	if err != nil {
		t.Fatal(err)
	}

	if got, want := len(built), headerSize+storedChunkHeaderSize+len(payload); got != want {
		t.Errorf("container is %d bytes, want %d -- a stored chunk header is %d bytes",
			got, want, storedChunkHeaderSize)
	}

	// The flag, then the length, then the bytes immediately.
	if built[headerSize] != 0 {
		t.Errorf("chunk flag is %d, want 0 for a stored chunk", built[headerSize])
	}
	if got := binary.LittleEndian.Uint32(built[headerSize+1 : headerSize+5]); got != uint32(len(payload)) {
		t.Errorf("stored length is %d, want %d", got, len(payload))
	}
	if !bytes.Equal(built[headerSize+storedChunkHeaderSize:], payload) {
		t.Error("the payload does not start immediately after the five-byte header")
	}
}

// And the parser must read back what the client would read, not merely what we
// wrote.
func TestStoredChunkRoundTrips(t *testing.T) {
	payload := bytes.Repeat([]byte{0xCD}, 5000)

	built, err := Build(payload, CompressionLZO1X1)
	if err != nil {
		t.Fatal(err)
	}
	c, err := ParseHeader(built)
	if err != nil {
		t.Fatalf("ParseHeader: %v", err)
	}
	if len(c.Chunks) != 1 {
		t.Fatalf("got %d chunks, want 1", len(c.Chunks))
	}
	if c.Chunks[0].Flag != 0 {
		t.Errorf("flag is %d, want 0", c.Chunks[0].Flag)
	}

	got, err := c.Payload()
	if err != nil {
		t.Fatalf("Payload: %v", err)
	}
	if !bytes.Equal(got, payload) {
		t.Errorf("payload round-tripped to %d bytes, want %d", len(got), len(payload))
	}
}
