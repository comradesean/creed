// Command ddlparse scans Quazal game binaries for DDL binary parse trees and
// exports them as JSON and/or Markdown documentation.
package main

import (
	"flag"
	"fmt"
	"log"
	"os"
	"path/filepath"
	"strings"

	"github.com/comradesean/acb-server/internal/ddl"
)

func main() {
	log.SetFlags(0)
	outDir := flag.String("out", ".", "directory to write output files into")
	format := flag.String("format", "both", "output format: json, markdown or both")
	flag.Parse()

	if flag.NArg() == 0 {
		fmt.Fprintf(os.Stderr, "usage: ddlparse [-out dir] [-format json|markdown|both] <binary>...\n")
		os.Exit(2)
	}
	wantJSON := *format == "json" || *format == "both"
	wantMD := *format == "markdown" || *format == "both"
	if !wantJSON && !wantMD {
		log.Fatalf("unknown -format %q", *format)
	}
	if err := os.MkdirAll(*outDir, 0o755); err != nil {
		log.Fatal(err)
	}

	exit := 0
	for _, path := range flag.Args() {
		if err := process(path, *outDir, wantJSON, wantMD); err != nil {
			log.Printf("[ERROR] %s: %v", path, err)
			exit = 1
		}
	}
	os.Exit(exit)
}

func process(path, outDir string, wantJSON, wantMD bool) error {
	data, err := os.ReadFile(path)
	if err != nil {
		return err
	}
	base := filepath.Base(path)
	file, failures := ddl.Scan(base, data)

	log.Printf("%s: %d tree(s), %d failed magic hit(s)", base, len(file.Trees), len(failures))
	for _, t := range file.Trees {
		log.Printf("  tree at %d (0x%08X) size %d version %s: %s",
			t.Offset, t.Offset, t.Size, t.Version, treeSummary(t))
	}
	for _, f := range failures {
		log.Printf("  [WARN] magic at %d (0x%08X) did not parse: %v", f.Offset, f.Offset, f.Err)
	}

	stem := strings.TrimSuffix(base, filepath.Ext(base))
	if wantJSON {
		b, err := file.JSON()
		if err != nil {
			return err
		}
		if err := os.WriteFile(filepath.Join(outDir, stem+".ddl.json"), append(b, '\n'), 0o644); err != nil {
			return err
		}
	}
	if wantMD {
		md := file.Markdown()
		if err := os.WriteFile(filepath.Join(outDir, stem+".ddl.md"), []byte(md), 0o644); err != nil {
			return err
		}
	}
	return nil
}

// treeSummary names the tree's DDL unit and its protocols, for the scan log.
func treeSummary(t *ddl.Tree) string {
	var unit string
	var protos []string
	if t.NameSpace != nil {
		for _, item := range t.NameSpace.Items {
			switch v := item.(type) {
			case *ddl.DDLUnitDeclaration:
				unit = v.UnitName
			case *ddl.ProtocolDeclaration:
				protos = append(protos, v.Name())
			}
		}
	}
	if len(protos) == 0 {
		return unit
	}
	return unit + " [" + strings.Join(protos, ", ") + "]"
}
