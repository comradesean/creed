package main

import (
	"bytes"
	"encoding/xml"
	"fmt"
	"io"
	"path"
	"sort"
	"strings"

	"github.com/comradesean/acb-server/internal/gearbig"
)

// manifest is Main.pkg: an XML description naming one BigFile and listing every
// file inside it with its size. It is not a container itself.
type manifest struct {
	XMLName  xml.Name `xml:"Packages"`
	Packages []struct {
		BigFile struct {
			Size int64  `xml:"Size,attr"`
			Name string `xml:",chardata"`
		} `xml:"BigFile"`
		Files []struct {
			Size int64  `xml:"Size,attr"`
			Name string `xml:",chardata"`
		} `xml:"FileList>File"`
	} `xml:"Package"`
}

// stepManifest fetches and validates the package manifest.
func stepManifest(rep *Report, f *fetcher, st *state) *manifest {
	s := rep.Begin("3. package manifest")

	u := join(st.pkgBase, st.opts.packageName+".pkg")
	resp, err := f.Get(s, u)
	if err != nil {
		s.Fail("the request failed: %v", err)
		return nil
	}
	rep.Dump("manifest", resp.Body)

	if !s.Check(resp.Status == 200, "status is 200") {
		return nil
	}
	resp.CheckLength(s)
	s.Check(strings.Contains(resp.ContentType(), "xml"), "content type is XML, not %q", resp.ContentType())

	var m manifest
	if err := xml.Unmarshal(resp.Body, &m); err != nil {
		s.Fail("the manifest is not well-formed XML: %v", err)
		return nil
	}
	if !s.Check(len(m.Packages) == 1, "the manifest describes exactly one package, and describes %d", len(m.Packages)) {
		return nil
	}

	p := m.Packages[0]
	s.Check(p.BigFile.Name != "", "the manifest names a BigFile: %q", p.BigFile.Name)
	s.Check(p.BigFile.Size > 0, "the BigFile declares a size: %d bytes", p.BigFile.Size)
	s.Check(len(p.Files) > 0, "the file list has %d entries", len(p.Files))

	// The payload's name is derived from the package name by the client, so a
	// manifest naming something else would send it after a file nobody serves.
	want := st.opts.packageName + ".pkz.cpf"
	s.Check(p.BigFile.Name == want, "the BigFile is named %s, as the client will request", want)

	var total int64
	for _, e := range p.Files {
		total += e.Size
	}
	s.Note("declared contents: %d files, %d bytes uncompressed", len(p.Files), total)
	return &m
}

// stepPackage fetches the payload and checks it against the manifest.
//
// This is the pair of files that have disagreed before: the manifest declares
// the payload's compressed length, so a server that rewrites the archive on the
// way out has to declare the length of exactly the bytes it will send.
func stepPackage(rep *Report, f *fetcher, st *state, m *manifest) {
	s := rep.Begin("4. package payload")

	u := join(st.pkgBase, st.opts.packageName+".pkz.cpf")
	resp, err := f.Get(s, u)
	if err != nil {
		s.Fail("the request failed: %v", err)
		return
	}
	if !s.Check(resp.Status == 200, "status is 200") {
		return
	}
	resp.CheckLength(s)

	if m != nil && len(m.Packages) == 1 {
		declared := m.Packages[0].BigFile.Size
		s.Check(int64(len(resp.Body)) == declared,
			"the payload is %d bytes, the length the manifest declared (%d)", len(resp.Body), declared)
	} else {
		s.Warn("no manifest was read, so the declared length could not be checked")
	}

	s.Check(len(resp.Body) > 2 && resp.Body[0] == 0x78,
		"the payload opens with a zlib header")

	inflated, compressed, err := gearbig.Inflate(resp.Body)
	if err != nil {
		s.Fail("the zlib stream does not inflate: %v", err)
		return
	}
	s.Check(compressed, "the payload was zlib wrapped")
	s.Check(bytes.HasPrefix(inflated, []byte(gearbig.Magic)),
		"the inflated payload is a %s, %d bytes", gearbig.Magic, len(inflated))

	archive, err := gearbig.Read(resp.Body)
	if err != nil {
		s.Fail("the archive does not parse: %v", err)
		return
	}
	s.Check(true, "the archive parses: %d entries, version %d, id %d", len(archive.Files), archive.Version, archive.ID)

	named := 0
	byName := map[string]*gearbig.File{}
	for i := range archive.Files {
		e := &archive.Files[i]
		if e.Name != "" {
			named++
			byName[e.Name] = e
		}
	}
	s.Check(named == len(archive.Files),
		"every entry is named by the archive's own file list (%d of %d)", named, len(archive.Files))

	// The index has to agree with itself before it can be compared with
	// anything: an entry whose data overlaps its neighbour would be served
	// intact and read wrong.
	checkLayout(s, archive)

	if m != nil && len(m.Packages) == 1 {
		checkAgainstManifest(s, archive, byName, m.Packages[0].Files)
	}

	checkConfigXML(rep, s, byName)

	// The start page is what StartupFeuPage names; without it the overlay has
	// nothing to run even though everything else validated.
	page := st.opts.packageName + "/" + st.opts.packageName + ".feu"
	if e, ok := byName[page]; ok {
		s.Check(true, "the start page %s is present, %d bytes", page, e.Size)
	} else {
		s.Fail("the start page %s is not in the archive", page)
	}
}

// checkLayout verifies that the data region tiles without overlap. Sizes are
// authoritative rather than derivable, so this checks them against each other
// rather than recomputing them.
func checkLayout(s *Step, a *gearbig.Archive) {
	order := make([]int, len(a.Files))
	for i := range order {
		order[i] = i
	}
	sort.Slice(order, func(x, y int) bool { return a.Files[order[x]].Offset < a.Files[order[y]].Offset })

	overlaps := 0
	var slack uint64
	for k := 1; k < len(order); k++ {
		prev, cur := a.Files[order[k-1]], a.Files[order[k]]
		end := prev.Offset + uint64(prev.Size)
		switch {
		case end > cur.Offset:
			overlaps++
		case end < cur.Offset:
			slack += cur.Offset - end
		}
	}
	s.Check(overlaps == 0, "no entry overlaps another")
	if slack > 0 {
		s.Note("%d bytes of slack between entries", slack)
	}
}

// checkAgainstManifest compares every size the manifest declares with the
// archive's own index. The client trusts the manifest, so a disagreement is the
// client reading the wrong number of bytes for a file.
func checkAgainstManifest(s *Step, a *gearbig.Archive, byName map[string]*gearbig.File, files []struct {
	Size int64  `xml:"Size,attr"`
	Name string `xml:",chardata"`
}) {
	missing, wrong := 0, 0
	listed := map[string]bool{}

	for _, e := range files {
		name := normalizeEntry(e.Name)
		listed[name] = true

		got, ok := byName[name]
		if !ok {
			missing++
			s.Note("manifest lists %s (%d bytes), which the archive does not carry", e.Name, e.Size)
			continue
		}
		if int64(got.Size) != e.Size {
			wrong++
			s.Note("%s: the manifest says %d bytes, the archive index says %d", name, e.Size, got.Size)
		}
	}

	s.Check(missing == 0, "every one of the %d files the manifest lists is in the archive", len(files))
	s.Check(wrong == 0, "every declared size matches the archive's own index")

	// The extra entry is normally just the file list, which names the others
	// and is not itself content. Anything else is worth seeing.
	var extra []string
	for name := range byName {
		if !listed[name] && name != gearbig.FileListName {
			extra = append(extra, name)
		}
	}
	sort.Strings(extra)
	if len(extra) > 0 {
		s.Note("the archive carries %d entries the manifest does not list: %s", len(extra), strings.Join(extra, ", "))
	}
}

// normalizeEntry turns a manifest path into the name the archive uses.
//
// The manifest mixes separators within a single entry -- "Main\Bitmaps/bg.png"
// -- and reaches out of the package directory with "Main\..\UplayFonts\x.png",
// which the archive stores resolved as "UplayFonts/x.png".
func normalizeEntry(name string) string {
	name = strings.ReplaceAll(strings.TrimSpace(name), `\`, "/")
	return path.Clean(name)
}

// checkConfigXML reads the settings block the browser injects at runtime. A
// malformed one stops the overlay at its very first command, before it has
// fetched anything, which on the server side looks like nothing happening at
// all.
func checkConfigXML(rep *Report, s *Step, byName map[string]*gearbig.File) {
	var entry *gearbig.File
	for name, f := range byName {
		if strings.HasSuffix(name, "/config.xml") {
			entry = f
			break
		}
	}
	if entry == nil {
		s.Fail("the archive carries no config.xml")
		return
	}

	if !s.Check(wellFormed(entry.Data) == nil, "config.xml is well-formed XML (%d bytes)", len(entry.Data)) {
		s.Note("parse error: %v", wellFormed(entry.Data))
		return
	}
	rep.Dump("config.xml", entry.Data)

	// The <config> block is the list of values the browser resolves service
	// URLs against. Which of them are populated is the difference between the
	// overlay taking its settings from the host bridge and taking them from
	// the package, so report it rather than judging it.
	var doc struct {
		Config struct {
			Inner []byte `xml:",innerxml"`
		} `xml:"config"`
	}
	if err := xml.Unmarshal(entry.Data, &doc); err != nil {
		s.Note("config.xml has no <config> block this tool could read: %v", err)
		return
	}
	for _, key := range []string{"webServiceBaseUrl", "dynContentBaseUrl", "loginToken", "valGameCode", "platform", "titleID"} {
		if v, ok := elementText(doc.Config.Inner, key); ok {
			if v == "" {
				s.Note("config.xml %s is empty, so the overlay asks the host for it", key)
			} else {
				s.Note("config.xml %s = %s", key, v)
			}
		}
	}
}

// elementText pulls one element's text out of a fragment.
func elementText(fragment []byte, name string) (string, bool) {
	dec := xml.NewDecoder(bytes.NewReader(fragment))
	for {
		tok, err := dec.Token()
		if err != nil {
			return "", false
		}
		start, ok := tok.(xml.StartElement)
		if !ok || start.Name.Local != name {
			continue
		}
		var text string
		if err := dec.DecodeElement(&text, &start); err != nil {
			return "", false
		}
		return strings.TrimSpace(text), true
	}
}

// stepDynamicContent fetches the two files the overlay reads after its config:
// the remote localisation table and the icon list. The server log shows the
// real client stopping just after these, so a failure here would be a different
// fault from the one being investigated -- which is worth knowing.
func stepDynamicContent(rep *Report, f *fetcher, st *state) {
	s := rep.Begin("5. dynamic content")

	for _, rel := range []string{"UPlay10/Localized/en-us.xml", "Games/Common/iconList.xml"} {
		resp, err := f.Get(s, join(st.dynBase, rel))
		if err != nil {
			s.Fail("%s: the request failed: %v", rel, err)
			continue
		}
		if !s.Check(resp.Status == 200, "%s returns 200", rel) {
			continue
		}
		resp.CheckLength(s)

		if err := wellFormed(resp.Body); err != nil {
			s.Fail("%s is not well-formed XML: %v", rel, err)
			continue
		}
		s.Check(true, "%s is well-formed XML, %d bytes", rel, len(resp.Body))

		// en-us.xml declares utf-16 while its bytes are 8-bit. That mismatch
		// was once suspected of causing the question marks on screen and was
		// disproved -- they are a background graphic -- so it is reported and
		// not failed.
		if head := resp.Body[:min(len(resp.Body), 120)]; bytes.Contains(bytes.ToLower(head), []byte("utf-16")) && !bytes.Contains(resp.Body[:min(len(resp.Body), 8)], []byte{0}) {
			s.Note("%s declares utf-16 but its bytes are 8-bit; that is how the file shipped", rel)
		}
	}
}

// wellFormed reports whether a document parses, tolerating a declared encoding
// the bytes do not actually use.
func wellFormed(body []byte) error {
	dec := xml.NewDecoder(bytes.NewReader(body))
	dec.Strict = true
	dec.CharsetReader = func(charset string, input io.Reader) (io.Reader, error) {
		// The only charsets in play are 8-bit, whatever the declaration says.
		return input, nil
	}
	for {
		_, err := dec.Token()
		if err == io.EOF {
			return nil
		}
		if err != nil {
			return fmt.Errorf("%w", err)
		}
	}
}
