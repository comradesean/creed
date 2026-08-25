// Command cxbpeek prints what is actually inside a settings archive.
//
// The blocks are compressed, so grepping an archive for a string finds
// nothing whether the string is there or not. That has now misled this project
// twice, once about the whole rung plan (docs/findings-log.md, 2026-08-25), so
// this exists to make checking cheap: it decompresses every block the way the
// client does and reports the real content.
//
// It takes either a built archive (a .cxb file) or a directory of block
// documents, which it assembles exactly as the server does at startup -- so it
// can answer both "what is in this archive" and "what will we actually serve".
//
//	cxbpeek runtime/assets/gamesettings/gamesettings_C60257_D50041_S6155
//	cxbpeek runtime/assets/gamesettings/gamesettings_c1380_d873_s6285.cxb
//	cxbpeek <archive-or-dir> SearchParams        # only blocks containing it
//
// A block whose decompressed length matches its source document is the
// end-to-end check that the encoder preserved the content, nested elements
// included.
package main

import (
	"bytes"
	"fmt"
	"os"

	"github.com/comradesean/acb-server/internal/cxb"
	"github.com/comradesean/acb-server/internal/scimitar"
	"github.com/comradesean/acb-server/internal/settings"
)

func main() {
	if len(os.Args) < 2 {
		fmt.Fprintln(os.Stderr, "usage: cxbpeek <archive.cxb|blockdir> [substring]")
		os.Exit(2)
	}

	data, err := load(os.Args[1])
	if err != nil {
		fmt.Fprintln(os.Stderr, "cxbpeek:", err)
		os.Exit(1)
	}

	archive, err := cxb.Parse(data)
	if err != nil {
		fmt.Fprintln(os.Stderr, "cxbpeek: parsing archive:", err)
		os.Exit(1)
	}

	var want []byte
	if len(os.Args) > 2 {
		want = []byte(os.Args[2])
	}

	fmt.Printf("%s: %d blocks, trailer %s\n", os.Args[1], len(archive.Entries), archive.TrailerID)
	matched := 0
	for _, e := range archive.Entries {
		body, err := block(e.Data)
		if err != nil {
			fmt.Printf("  %-30s UNREADABLE: %v\n", e.Name, err)
			continue
		}
		if want != nil {
			if !bytes.Contains(body, want) {
				continue
			}
			matched++
		}
		fmt.Printf("  %-30s %6d bytes stored, %6d decompressed\n", e.Name, len(e.Data), len(body))
	}
	if want != nil {
		fmt.Printf("  %d block(s) contain %q\n", matched, want)
	}
}

// load reads an archive, building one from a directory of block documents the
// way the server does if that is what it was given.
func load(path string) ([]byte, error) {
	info, err := os.Stat(path)
	if err != nil {
		return nil, err
	}
	if !info.IsDir() {
		return os.ReadFile(path)
	}
	built, err := settings.BuildCompressed(path)
	if err != nil {
		return nil, err
	}
	return built.Data, nil
}

// block decompresses one stored block into the document the client parses.
func block(stored []byte) ([]byte, error) {
	container, err := scimitar.ParseHeader(stored)
	if err != nil {
		return nil, err
	}
	return container.Payload()
}
