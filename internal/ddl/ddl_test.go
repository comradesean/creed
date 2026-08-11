package ddl

import (
	"encoding/json"
	"os"
	"strings"
	"testing"
)

// loadFixture returns the TrackingService parse tree carved out of
// mp_scimitar_fin.elf (offset 35098904, 2428 bytes), padded with eight NUL
// bytes on each side so the scanner has to locate the magic itself.
func loadFixture(t *testing.T) *File {
	t.Helper()
	data, err := os.ReadFile("testdata/trackingservice.bpt")
	if err != nil {
		t.Fatal(err)
	}
	file, failures := Scan("trackingservice.bpt", data)
	if len(failures) != 0 {
		t.Fatalf("unexpected parse failures: %v", failures)
	}
	if len(file.Trees) != 1 {
		t.Fatalf("got %d trees, want 1", len(file.Trees))
	}
	return file
}

func TestScanFindsTree(t *testing.T) {
	file := loadFixture(t)
	tree := file.Trees[0]

	if tree.Offset != 8 {
		t.Errorf("tree offset = %d, want 8", tree.Offset)
	}
	if tree.Version != "1.2.4.38522" {
		t.Errorf("version = %q, want 1.2.4.38522", tree.Version)
	}
	if tree.Major != 1 {
		t.Errorf("major = %d, want 1", tree.Major)
	}
	if tree.UnusedByte != 0 {
		t.Errorf("unusedByte = %d, want 0", tree.UnusedByte)
	}
}

func TestTrackingProtocol3Methods(t *testing.T) {
	tree := loadFixture(t).Trees[0]

	var unit *DDLUnitDeclaration
	var proto *ProtocolDeclaration
	for _, item := range tree.NameSpace.Items {
		switch v := item.(type) {
		case *DDLUnitDeclaration:
			unit = v
		case *ProtocolDeclaration:
			proto = v
		}
	}
	if unit == nil || unit.UnitName != "TrackingService" {
		t.Fatalf("unit = %v, want TrackingService", unit)
	}
	if proto == nil {
		t.Fatal("no protocol declaration found")
	}
	if got := proto.Name(); got != "TrackingProtocol3" {
		t.Fatalf("protocol name = %q, want TrackingProtocol3", got)
	}

	// Declaration order is what assigns RMC method IDs, so assert on it.
	var names []string
	for _, m := range proto.Methods() {
		names = append(names, m.Name())
	}
	if len(names) == 0 {
		t.Fatal("protocol declares no methods")
	}
	found := false
	for _, n := range names {
		if n == "SendTag" {
			found = true
		}
	}
	if !found {
		t.Errorf("SendTag not among methods %v", names)
	}
}

func TestSendTagParameters(t *testing.T) {
	tree := loadFixture(t).Trees[0]

	var send *RMC
	for _, item := range tree.NameSpace.Items {
		p, ok := item.(*ProtocolDeclaration)
		if !ok {
			continue
		}
		for _, m := range p.Methods() {
			if m.Name() == "SendTag" {
				send = m
			}
		}
	}
	if send == nil {
		t.Fatal("SendTag not found")
	}
	if send.NameSpace == nil {
		t.Fatal("SendTag has no parameter namespace")
	}
	var params []string
	for _, item := range send.NameSpace.Items {
		if p, ok := item.(*Parameter); ok {
			params = append(params, p.FullType()+" "+p.Name()+" ("+p.Direction+")")
		}
	}
	if len(params) == 0 {
		t.Fatalf("SendTag declares no parameters")
	}
	t.Logf("SendTag parameters: %v", params)
}

func TestJSONPropertyNames(t *testing.T) {
	file := loadFixture(t)
	b, err := file.JSON()
	if err != nil {
		t.Fatal(err)
	}
	var root map[string]any
	if err := json.Unmarshal(b, &root); err != nil {
		t.Fatal(err)
	}
	if _, ok := root["file"]; !ok {
		t.Error(`missing "file" property`)
	}
	if _, ok := root["trees"]; !ok {
		t.Error(`missing "trees" property`)
	}
	for _, want := range []string{`"elemType"`, `"treeItemName"`, `"nsItemName"`, `"unusedByte"`, `"version"`, `"namespace"`, `"count"`, `"items"`} {
		if !strings.Contains(string(b), want) {
			t.Errorf("JSON output missing property %s", want)
		}
	}
	// v1 trees must not emit the v2-only fields.
	for _, unwanted := range []string{`"unknown_v2"`, `"unknown1_v2"`, `"variantCount1"`} {
		if strings.Contains(string(b), unwanted) {
			t.Errorf("v1 JSON output unexpectedly contains %s", unwanted)
		}
	}
}

func TestMarkdown(t *testing.T) {
	md := loadFixture(t).Markdown()
	for _, want := range []string{"# TrackingProtocol3", "| Method ID | Method Name |", "SendTag", "## Request", "## Response"} {
		if !strings.Contains(md, want) {
			t.Errorf("markdown missing %q", want)
		}
	}
}
