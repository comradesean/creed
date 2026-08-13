package gearbig

import (
	"bytes"
	"compress/zlib"
	"encoding/binary"
	"hash/crc32"
	"sort"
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

// buildHashed makes an archive whose region after the index is the real thing:
// a CRC-32 of each name, ascending, then a byte each. Index order is that hash
// order, and layout order is deliberately different again.
func buildHashed(t *testing.T) []byte {
	t.Helper()

	// Layout order, which the file list follows.
	names := []string{FileListName, "second.bin", "first.bin"}
	data := map[string][]byte{
		FileListName: []byte(FileListName + "\r\nsecond.bin\r\nfirst.bin\r\n"),
		"second.bin": []byte("SECOND"),
		"first.bin":  []byte("FIRST-DATA"),
	}

	// Index order is ascending hash, which is what the reader searches.
	order := append([]string(nil), names...)
	sort.SliceStable(order, func(i, j int) bool {
		return crc32.ChecksumIEEE([]byte(order[i])) < crc32.ChecksumIEEE([]byte(order[j]))
	})

	count := len(names)
	indexEnd := headerSize + count*8 + count*4
	region := make([]byte, count*5)
	for i, n := range order {
		binary.LittleEndian.PutUint32(region[4*i:], crc32.ChecksumIEEE([]byte(n)))
	}

	at := uint64(indexEnd + len(region))
	offset := map[string]uint64{}
	for _, n := range names {
		offset[n] = at
		at += uint64(len(data[n]))
	}

	out := make([]byte, at)
	copy(out, Magic)
	binary.LittleEndian.PutUint32(out[0x10:], 111)
	binary.LittleEndian.PutUint32(out[0x14:], magicWord)
	binary.LittleEndian.PutUint32(out[0x18:], uint32(count))
	binary.LittleEndian.PutUint32(out[0x1C:], 4242)
	for i, n := range order {
		binary.LittleEndian.PutUint64(out[headerSize+8*i:], offset[n])
		binary.LittleEndian.PutUint32(out[headerSize+count*8+4*i:], uint32(len(data[n])))
	}
	copy(out[indexEnd:], region)
	for _, n := range names {
		copy(out[offset[n]:], data[n])
	}
	return out
}

// checkNameTable is the assertion that was missing, and the reason a corrupt
// archive passed every other check: the reader binary-searches the hashes, so
// they must each be the CRC of their own name and they must ascend.
func checkNameTable(t *testing.T, a *Archive) {
	t.Helper()
	if !a.Hashed {
		t.Fatal("archive lost its name table")
	}
	for i, f := range a.Files {
		if want := crc32.ChecksumIEEE([]byte(f.Name)); f.Hash != want {
			t.Errorf("entry %d %q: hash %#08x, want %#08x", i, f.Name, f.Hash, want)
		}
		if i > 0 && f.Hash <= a.Files[i-1].Hash {
			t.Errorf("entry %d %q breaks hash order: %#08x after %#08x",
				i, f.Name, f.Hash, a.Files[i-1].Hash)
		}
	}
}

// The region after the index is read as the name table, not as padding.
func TestNameTableIsParsed(t *testing.T) {
	a, err := Read(buildHashed(t))
	if err != nil {
		t.Fatalf("reading: %v", err)
	}
	if len(a.Padding) != 0 {
		t.Errorf("%d bytes went to Padding; the table should have been parsed", len(a.Padding))
	}
	checkNameTable(t, a)
}

// Adding an entry rebuilds the table. Without this the count and the table
// disagree, every name past the insertion resolves to the wrong file, and
// nothing reports it -- which is exactly how a font atlas page came back as a
// grey rectangle and every glyph on it drew as a solid block.
func TestAddingAFileRebuildsTheNameTable(t *testing.T) {
	a, err := Read(buildHashed(t))
	if err != nil {
		t.Fatalf("reading: %v", err)
	}
	if err := a.Add("third.bin", []byte("THIRD")); err != nil {
		t.Fatalf("adding: %v", err)
	}
	if len(a.Files) != 4 {
		t.Fatalf("%d entries after adding one to three", len(a.Files))
	}
	checkNameTable(t, a)

	// And it survives a write and read back, with every name still on its own
	// bytes.
	out, err := a.Write()
	if err != nil {
		t.Fatalf("writing: %v", err)
	}
	b, err := Read(out)
	if err != nil {
		t.Fatalf("re-reading: %v", err)
	}
	checkNameTable(t, b)
	if f := b.Find("third.bin"); f == nil || string(f.Data) != "THIRD" {
		t.Error("the added entry does not read back as itself")
	}
	if f := b.Find("first.bin"); f == nil || string(f.Data) != "FIRST-DATA" {
		t.Error("an original entry no longer reads back as itself")
	}
}

// Reindexing an untouched archive changes nothing, which is what lets a read
// and write round trip stay byte-exact.
func TestReindexIsIdempotent(t *testing.T) {
	raw := buildHashed(t)
	a, err := Read(raw)
	if err != nil {
		t.Fatalf("reading: %v", err)
	}
	if err := a.ReindexByName(); err != nil {
		t.Fatalf("reindexing: %v", err)
	}
	out, err := a.Write()
	if err != nil {
		t.Fatalf("writing: %v", err)
	}
	if !bytes.Equal(raw, out) {
		t.Error("reindexing an untouched archive changed it")
	}
}

// An added entry goes at the end of the data region, not the front.
//
// Relayout orders by offset, so an entry left at zero sorts first and shifts
// every original along. Nothing in the archive minds -- but Main.pkg lists
// files in layout order and tiles their sizes across the data region, so a
// shifted layout makes the manifest describe an archive that no longer exists.
// On console that showed as text losing glyphs, because the manifest's idea of
// where each file sat was four entries out.
func TestAnAddedFileGoesLast(t *testing.T) {
	a, err := Read(buildHashed(t))
	if err != nil {
		t.Fatalf("reading: %v", err)
	}
	before := make([]string, 0, len(a.Files))
	for _, i := range a.layoutOrder() {
		before = append(before, a.Files[i].Name)
	}
	if err := a.Add("third.bin", []byte("THIRD")); err != nil {
		t.Fatalf("adding: %v", err)
	}
	after := make([]string, 0, len(a.Files))
	for _, i := range a.layoutOrder() {
		after = append(after, a.Files[i].Name)
	}
	if len(after) != len(before)+1 {
		t.Fatalf("layout holds %d entries, want %d", len(after), len(before)+1)
	}
	if after[len(after)-1] != "third.bin" {
		t.Errorf("layout order is %v; the added file should be last", after)
	}
	for i, name := range before {
		if after[i] != name {
			t.Errorf("layout position %d was %s and is now %s; existing files must not move",
				i, name, after[i])
		}
	}
}
