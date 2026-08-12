package uplay

import (
	"bytes"
	"compress/zlib"
	"io"
	"strings"
	"testing"
)

// buildPackage makes a stand-in archive: some bytes, a config document, more
// bytes. The surrounding bytes stand for the rest of the BigFile, whose offset
// table must not be disturbed.
func buildPackage(t *testing.T, inBrowser string) ([]byte, []byte) {
	t.Helper()

	// Shaped like the real thing: generously indented, and with a nested
	// <data> inside the carousel, which is what makes finding the document's
	// end require the last close rather than the first.
	doc := "<?xml version=\"1.0\" encoding=\"utf-8\" ?>\r\n<data>\r\n" +
		"\t<config>\r\n" +
		"\t\t<inBrowser>" + inBrowser + "</inBrowser>\r\n" +
		"\t\t<webServiceBaseUrl></webServiceBaseUrl>\r\n" +
		"\t\t<dynContentBaseUrl></dynContentBaseUrl>\r\n" +
		"\t\t<platform></platform>\r\n" +
		"\t\t<valGameCode></valGameCode>\r\n" +
		"\t</config>\r\n" +
		"\t<carousel>\r\n\t\t<item>\r\n\t\t\t<id>Menu_Rewards</id>\r\n" +
		"\t\t\t<data>{bought_rewards}</data>\r\n" +
		strings.Repeat("\t\t\t<value></value>\r\n", 20) +
		"\t\t</item>\r\n\t</carousel>\r\n</data>"

	big := append([]byte("[ GEAR BigFile ]PADDINGPADDING"), doc...)
	big = append(big, []byte("TRAILINGTRAILINGTRAILING")...)

	var buf bytes.Buffer
	zw := zlib.NewWriter(&buf)
	if _, err := zw.Write(big); err != nil {
		t.Fatal(err)
	}
	if err := zw.Close(); err != nil {
		t.Fatal(err)
	}
	return buf.Bytes(), big
}

func inflate(t *testing.T, b []byte) []byte {
	t.Helper()
	zr, err := zlib.NewReader(bytes.NewReader(b))
	if err != nil {
		t.Fatal(err)
	}
	defer zr.Close()
	out, err := io.ReadAll(zr)
	if err != nil {
		t.Fatal(err)
	}
	return out
}

// The BigFile's index is a table of absolute offsets, so the inflated archive
// must come back exactly the same length. A patch that grows or shrinks it
// would move every file after config.xml and corrupt the whole package.
func TestPatchPreservesTheArchiveLength(t *testing.T) {
	cpf, original := buildPackage(t, "1")

	patched, err := patchPackage(cpf, PatchVars{
		WebServiceBaseURL: "http://192.168.1.50/uplay-probe/UplayServices/UplayFacade/ProfileServicesFacadeRESTXML.svc/REST/",
		DynContentBaseURL: "http://192.168.1.50/u/Uplay/",
		Platform:          "PS3",
		GameCode:          "ACB",
	})
	if err != nil {
		t.Fatalf("patchPackage: %v", err)
	}

	got := inflate(t, patched)
	if len(got) != len(original) {
		t.Fatalf("inflated length = %d, want %d -- the offset table is now wrong", len(got), len(original))
	}

	// Everything outside the config document is byte-identical.
	if !bytes.HasPrefix(got, []byte("[ GEAR BigFile ]PADDINGPADDING")) {
		t.Error("bytes before the config document changed")
	}
	if !bytes.HasSuffix(got, []byte("TRAILINGTRAILINGTRAILING")) {
		t.Error("bytes after the config document changed")
	}
}

// The whole point: the client must take the config-file branch, and find real
// values there.
func TestPatchSuppliesTheSettings(t *testing.T) {
	cpf, _ := buildPackage(t, "1")

	patched, err := patchPackage(cpf, PatchVars{
		WebServiceBaseURL: "http://10.0.0.1/ws/",
		DynContentBaseURL: "http://10.0.0.1/u/Uplay/",
		Platform:          "PS3",
		GameCode:          "ACB",
	})
	if err != nil {
		t.Fatal(err)
	}
	got := string(inflate(t, patched))

	if !strings.Contains(got, "<inBrowser>0</inBrowser>") {
		t.Error("inBrowser is still 1; the client will ask the host and get nothing")
	}
	for _, want := range []string{
		"<webServiceBaseUrl>http://10.0.0.1/ws/</webServiceBaseUrl>",
		"<dynContentBaseUrl>http://10.0.0.1/u/Uplay/</dynContentBaseUrl>",
		"<platform>PS3</platform>",
		"<valGameCode>ACB</valGameCode>",
	} {
		if !strings.Contains(got, want) {
			t.Errorf("missing %s", want)
		}
	}
}

// The manifest declares the compressed length, which recompression changes.
func TestManifestSizeIsRewritten(t *testing.T) {
	pkg := []byte(`<Packages><Package><BigFile Size="2092945">Main.pkz.cpf</BigFile><FileList><File Size="3307">Main\config.xml</File></FileList></Package></Packages>`)
	got := string(patchManifest(pkg, 123456))

	if !strings.Contains(got, `<BigFile Size="123456">`) {
		t.Error("the BigFile size was not rewritten")
	}
	if !strings.Contains(got, `<File Size="3307">`) {
		t.Error("a per-file size was rewritten; only the archive length changes")
	}
}
