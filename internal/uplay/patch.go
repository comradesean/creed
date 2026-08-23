package uplay

import (
	"bytes"
	"compress/zlib"
	"fmt"
	"io"
	"regexp"
	"strconv"
	"strings"
)

// The overlay's Flash layer asks the native host for its settings by name,
// through SendToBrowser.getVariable, under a UPlayVar_ prefix. The package
// also ships an alternative: RetrieveUplayVarsCommand branches on
// config.inBrowser and carries the string "We are not running in the browser.
// Uplay vars will be taken from the config file." That config file is
// Main/config.xml, inside the package we serve, so its values are ours to
// supply.
//
// This was written to route around a bridge believed dead. **That belief was
// wrong.** The host implements all 21 UPlayVar_ names, including
// UPlayVar_WebServiceBaseUrl, and carries the "uplay_" prefix and the bare key
// names it composes with. They were invisible because the host stores them as
// UTF-16 -- everything here is Gear::GearBasicString<wchar_t> -- so an ASCII
// search of the binary found nothing and the absence was read as proof.
//
// The lesson is worth more than the code: on this binary, search for wide
// strings before concluding a name is missing.
//
// It is kept, and off by default, because it is a working way to supply the
// settings without the bridge, and because whatever is really stopping the
// service call may yet make that useful. It should not be enabled on the
// theory that the bridge does not work.

// PatchVars are the settings written into the package's config.xml.
type PatchVars struct {
	WebServiceBaseURL string
	DynContentBaseURL string
	Platform          string
	GameLanguage      string
	GameCode          string
	TitleID           string
}

// values maps each config.xml element name to the value written into it.
// Only elements already present in the document are touched, and the order
// the map yields them in is irrelevant: each replacement targets a distinct
// empty element, so no write can affect another.
func (v PatchVars) values() map[string]string {
	return map[string]string{
		"webServiceBaseUrl": v.WebServiceBaseURL,
		"dynContentBaseUrl": v.DynContentBaseURL,
		"platform":          v.Platform,
		"gameLanguage":      v.GameLanguage,
		"valGameCode":       v.GameCode,
		"titleID":           v.TitleID,
	}
}

// patchPackage rewrites config.xml inside a compressed package.
//
// The archive is a zlib stream wrapping a GEAR BigFile, and the BigFile's index
// is a table of absolute offsets. Rewriting config.xml to a **different** length
// would move every file after it and invalidate the table, so the replacement is
// padded back to exactly the original length. That is why this needs neither the
// index format solved nor a packer written.
func patchPackage(cpf []byte, vars PatchVars) ([]byte, error) {
	zr, err := zlib.NewReader(bytes.NewReader(cpf))
	if err != nil {
		return nil, fmt.Errorf("uplay: package is not a zlib stream: %w", err)
	}
	defer zr.Close()

	big, err := io.ReadAll(zr)
	if err != nil {
		return nil, fmt.Errorf("uplay: inflating the package: %w", err)
	}

	patched, err := patchConfigXML(big, vars)
	if err != nil {
		return nil, err
	}
	if len(patched) != len(big) {
		return nil, fmt.Errorf("uplay: patch changed the archive length by %d bytes", len(patched)-len(big))
	}

	var out bytes.Buffer
	zw, err := zlib.NewWriterLevel(&out, zlib.DefaultCompression)
	if err != nil {
		return nil, err
	}
	if _, err := zw.Write(patched); err != nil {
		return nil, err
	}
	if err := zw.Close(); err != nil {
		return nil, err
	}
	return out.Bytes(), nil
}

// configWindow locates the config document inside the inflated archive.
//
// It is found by content rather than by offset: the archive holds several XML
// documents and this is the one declaring inBrowser.
func configWindow(big []byte) (start, end int, err error) {
	marker := bytes.Index(big, []byte("<inBrowser>"))
	if marker < 0 {
		return 0, 0, fmt.Errorf("uplay: no <inBrowser> element in the package")
	}
	start = bytes.LastIndex(big[:marker], []byte("<?xml"))
	if start < 0 {
		return 0, 0, fmt.Errorf("uplay: no document start before <inBrowser>")
	}
	// The root element is <data>, and the carousel nests more of them --
	// <data>{accomplished_actions}</data> and friends. So the document ends at
	// the *last* </data> before the next document begins, not the first one
	// after <inBrowser>.
	limit := len(big)
	if next := bytes.Index(big[marker:], []byte("<?xml")); next >= 0 {
		limit = marker + next
	}
	closing := bytes.LastIndex(big[marker:limit], []byte("</data>"))
	if closing < 0 {
		return 0, 0, fmt.Errorf("uplay: no </data> after <inBrowser>")
	}
	return start, marker + closing + len("</data>"), nil
}

func patchConfigXML(big []byte, vars PatchVars) ([]byte, error) {
	start, end, err := configWindow(big)
	if err != nil {
		return nil, err
	}
	original := string(big[start:end])
	doc := original

	// Take the config-file branch rather than the bridge. Same length, so this
	// one costs nothing to fit.
	doc = strings.Replace(doc, "<inBrowser>1</inBrowser>", "<inBrowser>0</inBrowser>", 1)

	for name, value := range vars.values() {
		if value == "" {
			continue
		}
		empty := "<" + name + "></" + name + ">"
		if !strings.Contains(doc, empty) {
			// Either already populated or not present in this build. Leaving it
			// alone is right: the point is to supply what the bridge could not,
			// not to overwrite what the package already knows.
			continue
		}
		doc = strings.Replace(doc, empty, "<"+name+">"+escapeXML(value)+"</"+name+">", 1)
	}

	doc, err = fitLength(doc, len(original))
	if err != nil {
		return nil, err
	}

	out := make([]byte, 0, len(big))
	out = append(out, big[:start]...)
	out = append(out, doc...)
	out = append(out, big[end:]...)
	return out, nil
}

// fitLength pads or trims a document to exactly n bytes, touching only the
// whitespace between elements so that no value changes.
func fitLength(doc string, n int) (string, error) {
	switch {
	case len(doc) == n:
		return doc, nil

	case len(doc) < n:
		// Pad after the root element's opening tag. Whitespace between
		// elements is insignificant to any XML reader.
		at := strings.Index(doc, "<data>")
		if at < 0 {
			return "", fmt.Errorf("uplay: cannot pad, no <data> element")
		}
		at += len("<data>")
		return doc[:at] + strings.Repeat(" ", n-len(doc)) + doc[at:], nil

	default:
		// Reclaim the whitespace that sits between elements. It is
		// insignificant to any reader, and the document is generously
		// indented, but it is finite -- so this reports rather than truncates
		// when the values will not fit.
		need := len(doc) - n
		var b strings.Builder
		b.Grow(len(doc))
		for i := 0; i < len(doc); i++ {
			if need > 0 && isInterElementSpace(doc, i) {
				need--
				continue
			}
			b.WriteByte(doc[i])
		}
		if need > 0 {
			return "", fmt.Errorf("uplay: values need %d more bytes than the document has spare whitespace", need)
		}
		return b.String(), nil
	}
}

// isInterElementSpace reports whether the byte at i is whitespace lying between
// a closing angle bracket and the next opening one, where removing it cannot
// change any value.
func isInterElementSpace(doc string, i int) bool {
	switch doc[i] {
	case ' ', '\t', '\r', '\n':
	default:
		return false
	}
	before := strings.LastIndexAny(doc[:i], "<>")
	after := strings.IndexAny(doc[i:], "<>")
	return before >= 0 && doc[before] == '>' && after >= 0 && doc[i+after] == '<'
}

func escapeXML(s string) string {
	return strings.NewReplacer("&", "&amp;", "<", "&lt;", ">", "&gt;").Replace(s)
}

// patchManifest updates the compressed size the manifest declares.
//
// The manifest names the BigFile and its byte count. Re-compressing changes that
// count -- the per-file sizes inside are unaffected, because the patch preserves
// the inflated length exactly.
var bigFileSize = regexp.MustCompile(`(<BigFile Size=")(\d+)(")`)

func patchManifest(pkg []byte, size int) []byte {
	return bigFileSize.ReplaceAll(pkg, []byte("${1}"+strconv.Itoa(size)+"${3}"))
}
