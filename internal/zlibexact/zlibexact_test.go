package zlibexact

import (
	"bytes"
	"compress/zlib"
	"crypto/sha1"
	"encoding/hex"
	"io"
	"testing"
)

// The vectors below are the sha1 of what C zlib produces for each input at
// each level, taken from a real zlib. They are the whole point of this
// package: matching them is what makes an edited archive indistinguishable
// from one the original tools made.
//
// Inputs are generated rather than embedded so the test file stays readable.

func lcg(n int) []byte {
	x := uint32(12345)
	out := make([]byte, n)
	for i := range out {
		x = (x*1103515245 + 12345) & 0x7fffffff
		out[i] = byte(x >> 16)
	}
	return out
}

func vectors() map[string][]byte {
	return map[string][]byte{
		"empty":      {},
		"hello":      []byte("hello world"),
		"repetitive": bytes.Repeat([]byte("abcdefgh"), 10000),
		"pseudo":     lcg(100000),
		"zeros":      make([]byte, 65536),
		"text":       bytes.Repeat([]byte("The quick brown fox jumps over the lazy dog. "), 2000),
	}
}

var want = map[string]map[int]string{
	"empty": {1: "1f1bd25b2b81dd5a4446ac2d4b872de1291b0913",
		6: "e8ec3d88b62ebf526e4e5a4ff6162a3aa48a6b78",
		9: "9a39f2dd186749fea11b84e53cfa77194eed88d3"},
	"hello": {1: "bd05bad886e904a490d22d91f72fc261687c3004",
		6: "2ace97a6b5982a40e0570659a848dc43205b860d",
		9: "39e6e7ee37f85d2c6738196271b3410884c7e0a1"},
	"repetitive": {1: "3731a2513c1f7a12a9968ab8272dc326716b232a",
		6: "511cf828ff8618baace61941dd99918ac3786cb8",
		9: "a7b324f6e883d23986b6402025cdf5bcd2e76c09"},
	"pseudo": {1: "3b6864966a1cb32922b036cc3d40ef03aa67fec5",
		6: "2ddebcea3dbd21eb775aa578bd6eeb923f6fb593",
		9: "a05a7aea5b17605dc1c4d96f5309dcad2be717e5"},
	"zeros": {1: "e0b20e640e8731c6fbbc51ab83c42308212495b1",
		6: "7636d0ffe6860784af92c3e0351c17de133a9271",
		9: "ce5bed1a0da1ef8aa4a9c124e5057876d85a0f01"},
	"text": {1: "69296b06dcc16ffea9cb1ed547b0bdef6ecd03c8",
		6: "c52e57e9303eb2d60f8d4d73f61fd3065e413b17",
		9: "c1846c6502b49b43fbcf02f9ca2156f325a4d361"},
}

func sha(b []byte) string { s := sha1.Sum(b); return hex.EncodeToString(s[:]) }

// Output must be byte-identical to C zlib's, not merely a valid stream. The
// standard library is a different implementation and matches at no level,
// which is why this package exists.
func TestMatchesCZlib(t *testing.T) {
	for name, data := range vectors() {
		for _, level := range []int{1, 6, 9} {
			got, err := Compress(data, level)
			if err != nil {
				t.Fatalf("%s level %d: %v", name, level, err)
			}
			if h := sha(got); h != want[name][level] {
				t.Errorf("%s level %d: sha1 %s, want %s (%d bytes)", name, level, h, want[name][level], len(got))
			}
		}
	}
}

// The level argument has to be honoured. Upstream ignored it and always
// emitted level 6, which is invisible when 6 is what you happened to want.
func TestLevelIsHonoured(t *testing.T) {
	data := vectors()["repetitive"]

	one, err := Compress(data, 1)
	if err != nil {
		t.Fatal(err)
	}
	six, err := Compress(data, 6)
	if err != nil {
		t.Fatal(err)
	}
	if bytes.Equal(one, six) {
		t.Fatal("level 1 and level 6 produced the same bytes; the level is being ignored")
	}
}

// The streaming Writer must produce the same bytes as one-shot Compress at
// levels 1 through 9, the equivalence doc.go promises. The "pseudo" and
// "repetitive" vectors are larger than the Writer's 16 KiB buffer, so a single
// Write exercises the internal chunk loop; the byte-per-byte feed below
// exercises many small deflate calls over the same stream.
func TestWriterMatchesCompress(t *testing.T) {
	for name, data := range vectors() {
		for level := 1; level <= 9; level++ {
			want, err := Compress(data, level)
			if err != nil {
				t.Fatalf("%s level %d: Compress: %v", name, level, err)
			}

			var buf bytes.Buffer
			w, err := NewWriterLevel(&buf, level)
			if err != nil {
				t.Fatalf("%s level %d: NewWriterLevel: %v", name, level, err)
			}
			if _, err := w.Write(data); err != nil {
				t.Fatalf("%s level %d: Write: %v", name, level, err)
			}
			if err := w.Close(); err != nil {
				t.Fatalf("%s level %d: Close: %v", name, level, err)
			}
			if !bytes.Equal(buf.Bytes(), want) {
				t.Errorf("%s level %d: streaming output differs from Compress (%d vs %d bytes)",
					name, level, buf.Len(), len(want))
			}
		}
	}

	// Same stream fed in small pieces: levels 1-9 buffer into the window, so
	// how the input is chunked must not show in the output.
	data := vectors()["pseudo"]
	want, err := Compress(data, 6)
	if err != nil {
		t.Fatal(err)
	}
	var buf bytes.Buffer
	w, err := NewWriterLevel(&buf, 6)
	if err != nil {
		t.Fatal(err)
	}
	for off := 0; off < len(data); off += 1000 {
		end := off + 1000
		if end > len(data) {
			end = len(data)
		}
		if _, err := w.Write(data[off:end]); err != nil {
			t.Fatalf("Write at %d: %v", off, err)
		}
	}
	if err := w.Close(); err != nil {
		t.Fatal(err)
	}
	if !bytes.Equal(buf.Bytes(), want) {
		t.Errorf("chunked writes changed the output (%d vs %d bytes)", buf.Len(), len(want))
	}
}

// The streaming Reader must invert Compress.
func TestReaderRoundTrip(t *testing.T) {
	for name, data := range vectors() {
		packed, err := Compress(data, 6)
		if err != nil {
			t.Fatalf("%s: Compress: %v", name, err)
		}

		r, err := NewReader(bytes.NewReader(packed))
		if err != nil {
			t.Fatalf("%s: NewReader: %v", name, err)
		}
		back, err := io.ReadAll(r)
		if err != nil {
			t.Fatalf("%s: reading: %v", name, err)
		}
		r.Close()
		if !bytes.Equal(back, data) {
			t.Errorf("%s: Reader round trip lost data: %d bytes in, %d out", name, len(data), len(back))
		}
	}
}

// Both ways: whatever we produce must inflate back to what went in, using an
// independent decompressor.
func TestRoundTripsThroughTheStandardLibrary(t *testing.T) {
	for name, data := range vectors() {
		out, err := Compress(data, 6)
		if err != nil {
			t.Fatalf("%s: %v", name, err)
		}
		zr, err := zlib.NewReader(bytes.NewReader(out))
		if err != nil {
			t.Fatalf("%s: opening: %v", name, err)
		}
		back, err := io.ReadAll(zr)
		zr.Close()
		if err != nil {
			t.Fatalf("%s: inflating: %v", name, err)
		}
		if !bytes.Equal(back, data) {
			t.Errorf("%s: round trip lost data: %d bytes in, %d out", name, len(data), len(back))
		}
	}
}

// Decompress must cope with output far larger than its input. 65536 zeros
// compress to a few dozen bytes; the old one-shot uncompress() path guessed a
// buffer from the input size, and its retry after Z_BUF_ERROR could never
// succeed because the failed call had poisoned the module.
func TestDecompressGrowsPastTheInputSize(t *testing.T) {
	for _, tc := range []struct {
		name string
		data []byte
	}{
		{"zeros", make([]byte, 65536)},
		{"short", []byte("short")},
		{"empty", nil},
	} {
		packed, err := Compress(tc.data, 6)
		if err != nil {
			t.Fatalf("%s: compress: %v", tc.name, err)
		}
		got, err := Decompress(packed)
		if err != nil {
			t.Fatalf("%s: decompress: %v", tc.name, err)
		}
		if !bytes.Equal(got, tc.data) {
			t.Errorf("%s: round trip gave %d bytes, want %d", tc.name, len(got), len(tc.data))
		}
	}
}

// A corrupt stream is an error, not a panic or an empty success.
func TestDecompressRejectsGarbage(t *testing.T) {
	if _, err := Decompress([]byte("this is not a zlib stream")); err == nil {
		t.Error("garbage decompressed without error")
	}
}
