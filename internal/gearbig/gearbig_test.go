package gearbig

import (
	"bytes"
	"compress/zlib"
	"encoding/binary"
	"strings"
	"testing"
)

// build makes a small archive by hand, laying the data out in a different order
// from the index so that the two orders cannot be confused for one another.
func build(t *testing.T) []byte {
	t.Helper()

	// Layout order, which is what the file list follows.
	payload := [][]byte{
		[]byte("FileList.txt\r\nsecond.bin\r\nfirst.bin\r\n"),
		[]byte("SECOND"),
		[]byte("FIRST-DATA"),
	}

	// Index order deliberately reversed against layout order.
	indexOf := []int{2, 1, 0}

	const count = 3
	indexEnd := headerSize + count*8 + count*4
	padding := []byte{0xAA, 0xBB, 0xCC}

	at := uint64(indexEnd + len(padding))
	layoutOffset := make([]uint64, count)
	for k := range payload {
		layoutOffset[k] = at
		at += uint64(len(payload[k]))
	}

	out := make([]byte, at)
	copy(out, Magic)
	binary.LittleEndian.PutUint32(out[0x10:], 111)
	binary.LittleEndian.PutUint32(out[0x14:], magicWord)
	binary.LittleEndian.PutUint32(out[0x18:], count)
	binary.LittleEndian.PutUint32(out[0x1C:], 4242)

	for i := 0; i < count; i++ {
		k := indexOf[i]
		off := layoutOffset[k]
		binary.LittleEndian.PutUint64(out[headerSize+8*i:], off)
		binary.LittleEndian.PutUint32(out[headerSize+count*8+4*i:], uint32(len(payload[k])))
	}
	copy(out[indexEnd:], padding)
	for k := range payload {
		copy(out[layoutOffset[k]:], payload[k])
	}
	return out
}

// The whole point of the tool: read an archive and write it back unchanged.
func TestRoundTripIsExact(t *testing.T) {
	raw := build(t)

	a, err := Read(raw)
	if err != nil {
		t.Fatalf("Read: %v", err)
	}
	got, err := a.Write()
	if err != nil {
		t.Fatalf("Write: %v", err)
	}
	if !bytes.Equal(raw, got) {
		t.Fatalf("round trip differs: %d bytes in, %d out", len(raw), len(got))
	}
}

// Names come from a list stored as one of the entries, in data layout order
// rather than index order. Reading it in index order would mislabel every file
// in an archive whose two orders differ, which both real archives do.
func TestNamesFollowLayoutOrder(t *testing.T) {
	a, err := Read(build(t))
	if err != nil {
		t.Fatal(err)
	}

	want := map[string]string{"FIRST-DATA": "first.bin", "SECOND": "second.bin"}
	for _, f := range a.Files {
		if w, ok := want[string(f.Data)]; ok && f.Name != w {
			t.Errorf("data %q named %q, want %q", f.Data, f.Name, w)
		}
	}
	if a.Find("FileList.txt") == nil {
		t.Error("the file list itself is not named")
	}
}

// The padding between the index and the first file is preserved rather than
// regenerated, because nothing establishes what belongs there.
func TestPaddingSurvives(t *testing.T) {
	a, err := Read(build(t))
	if err != nil {
		t.Fatal(err)
	}
	if !bytes.Equal(a.Padding, []byte{0xAA, 0xBB, 0xCC}) {
		t.Errorf("padding = %x, want aabbcc", a.Padding)
	}
}

// Editing a file to a different length has to move everything after it. The
// result is a different archive, but it must still be a valid one.
func TestRelayoutAfterAnEdit(t *testing.T) {
	a, err := Read(build(t))
	if err != nil {
		t.Fatal(err)
	}

	f := a.Find("second.bin")
	if f == nil {
		t.Fatal("second.bin missing")
	}
	f.Data = []byte("SECOND-BUT-LONGER")
	a.Relayout()

	got, err := a.Write()
	if err != nil {
		t.Fatalf("Write after Relayout: %v", err)
	}

	b, err := Read(got)
	if err != nil {
		t.Fatalf("re-reading the edited archive: %v", err)
	}
	g := b.Find("second.bin")
	if g == nil {
		t.Fatal("edited file is missing from the rebuilt archive")
	}
	if string(g.Data) != "SECOND-BUT-LONGER" {
		t.Errorf("edited file = %q, want SECOND-BUT-LONGER", g.Data)
	}
	if g := b.Find("first.bin"); g == nil || string(g.Data) != "FIRST-DATA" {
		t.Error("a neighbouring file was corrupted by the relayout")
	}
}

// Writing an archive whose data no longer matches its declared sizes would
// produce a silently corrupt file, so it is refused.
func TestWriteRefusesAStaleLength(t *testing.T) {
	a, err := Read(build(t))
	if err != nil {
		t.Fatal(err)
	}
	a.Files[0].Data = append(a.Files[0].Data, 'X')

	if _, err := a.Write(); err == nil {
		t.Fatal("Write accepted data longer than the declared size")
	} else if !strings.Contains(err.Error(), "Relayout") {
		t.Errorf("error does not say what to do: %v", err)
	}
}

func TestRejectsSomethingElse(t *testing.T) {
	if _, err := Read([]byte("not an archive at all, not even close")); err == nil {
		t.Fatal("accepted a non-archive")
	}
}

// A compressed archive that came back unchanged must be written back as the
// identical file.
//
// This matters because our deflate is not the one the originals were made
// with: they came from stock zlib at level 6, and Go's compress/flate matches
// that at no level. Until an encoder that does exists, returning the stream we
// were handed is the only way an untouched round trip is exact -- and an
// archiver that cannot give back what it was given is hard to trust.
func TestCompressedRoundTripIsExact(t *testing.T) {
	var buf bytes.Buffer
	zw := zlib.NewWriter(&buf)
	if _, err := zw.Write(build(t)); err != nil {
		t.Fatal(err)
	}
	if err := zw.Close(); err != nil {
		t.Fatal(err)
	}
	original := buf.Bytes()

	a, err := Read(original)
	if err != nil {
		t.Fatal(err)
	}
	if !a.Compressed {
		t.Fatal("the wrapper was not noticed")
	}

	got, err := a.Write()
	if err != nil {
		t.Fatal(err)
	}
	if !bytes.Equal(original, got) {
		t.Errorf("compressed round trip differs: %d bytes in, %d out", len(original), len(got))
	}
}

// Once a file changes, the stream has to be re-encoded. The result will not be
// byte-identical to anything, but it must still be a readable archive carrying
// the edit.
func TestEditedArchiveIsReEncodedAndValid(t *testing.T) {
	var buf bytes.Buffer
	zw := zlib.NewWriter(&buf)
	zw.Write(build(t))
	zw.Close()

	a, err := Read(buf.Bytes())
	if err != nil {
		t.Fatal(err)
	}
	a.Find("second.bin").Data = []byte("EDITED")
	a.Relayout()

	got, err := a.Write()
	if err != nil {
		t.Fatal(err)
	}
	if bytes.Equal(got, buf.Bytes()) {
		t.Fatal("an edited archive came back as the original stream")
	}

	b, err := Read(got)
	if err != nil {
		t.Fatalf("the re-encoded archive does not read back: %v", err)
	}
	if f := b.Find("second.bin"); f == nil || string(f.Data) != "EDITED" {
		t.Error("the edit did not survive re-encoding")
	}
}
