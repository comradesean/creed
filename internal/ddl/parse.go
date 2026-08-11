package ddl

import (
	"errors"
	"fmt"
)

// Tree is a single Quazal DDL binary parse tree.
type Tree struct {
	UnusedByte uint8      `json:"unusedByte"`
	Version    string     `json:"version"`
	NameSpace  *NameSpace `json:"namespace"`
	V2Unknown  *uint32    `json:"unknown_v2,omitempty"`

	Major uint32 `json:"-"`
	Minor uint32 `json:"-"`
	Patch uint32 `json:"-"`
	Build uint32 `json:"-"`

	// Offset is the file offset of the tree's magic number.
	Offset int `json:"-"`
	// Size is the number of bytes the tree occupies, magic included.
	Size int `json:"-"`
}

// File is the root of the JSON output: one scanned binary and its trees.
type File struct {
	Name  string  `json:"file"`
	Trees []*Tree `json:"trees"`
}

// Failure records a magic hit whose tree could not be parsed.
type Failure struct {
	Offset int
	Err    error
}

// Scan walks data looking for the BPT magic on 4-byte boundaries and parses a
// tree at each hit. A tree that fails to parse is reported in the returned
// failure list and the scan resumes just past its magic, so one bad hit never
// aborts the whole file.
func Scan(name string, data []byte) (*File, []Failure) {
	f := &File{Name: name, Trees: []*Tree{}}
	var failures []Failure

	for pos := 0; pos+4 <= len(data); pos += 4 {
		got := uint32(data[pos])<<24 | uint32(data[pos+1])<<16 |
			uint32(data[pos+2])<<8 | uint32(data[pos+3])
		if got != Magic {
			continue
		}
		tree, end, err := ParseTreeAt(data, pos)
		if err != nil {
			failures = append(failures, Failure{Offset: pos, Err: err})
			continue
		}
		f.Trees = append(f.Trees, tree)
		// Resume scanning at the next 4-byte boundary after the tree; the
		// loop's own increment lands us exactly there.
		pos = (end+3)/4*4 - 4
	}
	return f, failures
}

// ParseTreeAt parses the tree whose magic number starts at off. It returns the
// tree and the offset one past its last byte.
func ParseTreeAt(data []byte, off int) (tree *Tree, end int, err error) {
	r := &reader{data: data, pos: off}
	defer func() {
		if rec := recover(); rec != nil {
			var pe *parseError
			if e, ok := rec.(error); ok && errors.As(e, &pe) {
				tree, end, err = nil, 0, e
				return
			}
			panic(rec)
		}
	}()

	if magic := r.u32(); magic != Magic {
		return nil, 0, fmt.Errorf("no BPT magic at 0x%08X", off)
	}

	t := &Tree{Offset: off}
	t.UnusedByte = r.u8()
	t.Major = r.u32()
	t.Minor = r.u32()
	t.Patch = r.u32()
	t.Build = r.u32()
	t.Version = fmt.Sprintf("%d.%d.%d.%d", t.Major, t.Minor, t.Patch, t.Build)

	if t.Major != 1 && t.Major != 2 {
		return nil, 0, fmt.Errorf("unsupported parse tree version %s at 0x%08X", t.Version, off)
	}
	// Only present in v2 before 2.5.7.
	if t.Major == 2 && (t.Minor < 5 || (t.Minor == 5 && t.Patch < 7)) {
		v := r.u32()
		t.V2Unknown = &v
	}
	t.NameSpace = parseNameSpace(r, t.Major)
	r.align4()
	t.Size = r.pos - off
	return t, r.pos, nil
}

func parseNameSpace(r *reader, ver uint32) *NameSpace {
	ns := &NameSpace{}
	ns.Count = r.u32()
	if int(ns.Count) > len(r.data)-r.pos {
		r.fail("implausible namespace count %d", ns.Count)
	}
	ns.Items = make([]Element, 0, ns.Count)
	for i := uint32(0); i < ns.Count; i++ {
		ns.Items = append(ns.Items, parseElement(r, Kind(r.u8()), ver))
	}
	return ns
}

func parseElement(r *reader, k Kind, ver uint32) Element {
	switch k {
	case KindNameSpaceItem:
		return parseNameSpaceItem(r, ver)
	case KindDeclaration:
		return parseDeclaration(r, ver)
	case KindDOClassDeclaration:
		e := &DOClassDeclaration{Type: k, Declaration: parseDeclaration(r, ver)}
		e.ParentDeclNamespace = r.str()
		e.ID = r.u32()
		e.NameSpace = parseNameSpace(r, ver)
		return e
	case KindDatasetDeclaration:
		e := &DatasetDeclaration{Type: k, Declaration: parseDeclaration(r, ver)}
		e.NameSpace = parseNameSpace(r, ver)
		return e
	case KindTypeDeclaration:
		return &TypeDeclaration{Type: k, Declaration: parseDeclaration(r, ver)}
	case KindVariable:
		return parseVariable(r, ver)
	case KindMethodDeclaration:
		return parseMethodDeclaration(r, ver)
	case KindRMC:
		e := &RMC{Type: k, MethodDeclaration: parseMethodDeclaration(r, ver)}
		if ver < 2 {
			e.NameSpace = parseNameSpace(r, ver)
		}
		return e
	case KindAction:
		e := &Action{Type: k, MethodDeclaration: parseMethodDeclaration(r, ver)}
		e.NameSpace = parseNameSpace(r, ver)
		return e
	case KindAdapterDeclaration:
		return &AdapterDeclaration{Type: k, Declaration: parseDeclaration(r, ver)}
	case KindPropertyDeclaration:
		e := &PropertyDeclaration{Type: k, Declaration: parseDeclaration(r, ver)}
		e.CategoryFlags = r.u32()
		e.TargetFlags = r.u32()
		return e
	case KindProtocolDeclaration:
		e := &ProtocolDeclaration{Type: k, Declaration: parseDeclaration(r, ver)}
		e.NameSpace = parseNameSpace(r, ver)
		return e
	case KindParameter:
		e := &Parameter{Type: k, Variable: parseVariable(r, ver)}
		e.DeclUse = parseDeclarationUse(r, Kind(r.u8()), ver)
		e.ArraySize = r.u32()
		if ver == 2 {
			v := r.u32()
			e.V2Unk = &v
		}
		e.Flags = r.u8()
		switch e.Flags & 3 {
		case 1:
			e.Direction = "in"
		case 2:
			e.Direction = "out"
		case 3:
			e.Direction = "in/out"
		}
		return e
	case KindReturnValue:
		e := &ReturnValue{Type: k, Variable: parseVariable(r, ver)}
		e.DeclUse = parseDeclarationUse(r, Kind(r.u8()), ver)
		e.ArraySize = r.u32()
		if ver == 2 {
			v := r.u32()
			e.V2Unk = &v
		}
		return e
	case KindClassDeclaration:
		e := &ClassDeclaration{Type: k, TypeDeclaration: parseDeclaration(r, ver)}
		if ver == 2 {
			b := r.u8()
			e.V2Unk1 = &b
		}
		e.ParentNamespace = r.str()
		if ver == 2 {
			a := r.u32()
			e.V2Unk2 = &a
			b := r.u32()
			e.V2Unk3 = &b
		}
		e.NameSpace = parseNameSpace(r, ver)
		return e
	case KindTemplateDeclaration:
		e := &TemplateDeclaration{Type: k, TypeDeclaration: parseDeclaration(r, ver)}
		e.Unknown = r.u32()
		return e
	case KindSimpleTypeDeclaration:
		e := &SimpleTypeDeclaration{Type: k, Declaration: parseDeclaration(r, ver)}
		e.TypeName = e.Declaration.NsItem.TreeItem
		return e
	case KindTemplateInstance:
		e := &TemplateInstance{Type: k, Declaration: parseDeclaration(r, ver)}
		e.TemplateType = parseTemplateType(r)
		return e
	case KindDDLUnitDeclaration:
		e := &DDLUnitDeclaration{Type: k, Declaration: parseDeclaration(r, ver)}
		e.UnitName = r.str()
		e.UnitDir = r.str()
		if ver == 2 {
			b := r.u8()
			e.V2Unk = &b
		}
		return e
	case KindDupSpaceDeclaration:
		return &DupSpaceDeclaration{Type: k, Declaration: parseDeclaration(r, ver)}
	case KindNameSpaceDeclaration:
		e := &NameSpaceDeclaration{Type: k, Declaration: parseDeclaration(r, ver)}
		e.NameSpace = parseNameSpace(r, ver)
		return e
	case KindConstant:
		e := &Constant{Type: k, Variable: parseVariable(r, ver)}
		e.DeclUse = parseDeclarationUse(r, Kind(r.u8()), ver)
		e.ArraySize = r.u32()
		e.DefaultValue = r.str()
		return e
	case KindEnumDeclaration:
		e := &EnumDeclaration{Type: k, Declaration: parseDeclaration(r, ver)}
		e.VersionCount = r.u32()
		if int(e.VersionCount) > len(r.data)-r.pos {
			r.fail("implausible enum version count %d", e.VersionCount)
		}
		e.Versions = make([]*EnumDeclarationVersion, 0, e.VersionCount)
		for i := uint32(0); i < e.VersionCount; i++ {
			ev := &EnumDeclarationVersion{Version: r.u32()}
			ev.NameSpace = parseNameSpace(r, ver)
			e.Versions = append(e.Versions, ev)
		}
		return e
	case KindEnumerator:
		e := &Enumerator{Type: k, NsItem: parseNameSpaceItem(r, ver)}
		e.Value = r.str()
		return e
	default:
		r.fail("unknown namespace item type %d", uint8(k))
		return nil
	}
}

func parseNameSpaceItem(r *reader, ver uint32) *NameSpaceItem {
	it := &NameSpaceItem{Type: KindNameSpaceItem}
	it.TreeItem = r.str()
	if ver == 2 {
		v := r.u32()
		it.V2Unk1 = &v
	}
	it.NsItemName = r.str()
	if ver == 2 {
		v := r.u32()
		it.V2Unk2 = &v
	}
	return it
}

func parseDeclaration(r *reader, ver uint32) *Declaration {
	d := &Declaration{Type: KindDeclaration}
	d.NsItem = parseNameSpaceItem(r, ver)
	d.NsName = r.str()
	d.NameSpace = parseNameSpace(r, ver)
	return d
}

func parseMethodDeclaration(r *reader, ver uint32) *MethodDeclaration {
	m := &MethodDeclaration{Type: KindMethodDeclaration}
	m.Declaration = parseDeclaration(r, ver)
	if ver == 1 {
		m.NameSpace = parseNameSpace(r, ver)
		return m
	}
	// v2 stores the parameters in two lists of per-overload variants.
	c1 := r.u32()
	m.VariantCount1 = &c1
	v1 := parseVariants(r, c1, ver)
	m.Variants1 = &v1
	c2 := r.u32()
	m.VariantCount2 = &c2
	v2 := parseVariants(r, c2, ver)
	m.Variants2 = &v2
	return m
}

func parseVariants(r *reader, count uint32, ver uint32) []*MethodVariant {
	if int(count) > len(r.data)-r.pos {
		r.fail("implausible method variant count %d", count)
	}
	out := make([]*MethodVariant, 0, count)
	for i := uint32(0); i < count; i++ {
		mv := &MethodVariant{ID: r.u32()}
		mv.Name = r.str()
		mv.NameSpace = parseNameSpace(r, ver)
		out = append(out, mv)
	}
	return out
}

func parseVariable(r *reader, ver uint32) *Variable {
	v := &Variable{Type: KindVariable}
	v.NsItem = parseNameSpaceItem(r, ver)
	v.DeclUse = parseDeclarationUse(r, Kind(r.u8()), ver)
	v.ArraySize = r.u32()
	if ver == 2 {
		u := r.u32()
		v.V2Unk = &u
	}
	return v
}

func parseDeclarationUse(r *reader, k Kind, ver uint32) *DeclarationUse {
	du := &DeclarationUse{}
	if k == KindTemplateInstance {
		du.Template = parseTemplateDeclarationUse(r, ver)
		du.TypeName = du.Template.TypeName
	} else {
		du.TypeName = r.str()
	}
	return du
}

func parseTemplateDeclarationUse(r *reader, ver uint32) *TemplateDeclarationUse {
	// The NameSpaceItem embedded here never carries the extra v2 uints, so it
	// is read as a bare pair of strings in both versions.
	t := &TemplateDeclarationUse{NsItem: &NameSpaceItem{Type: KindNameSpaceItem}}
	t.NsItem.TreeItem = r.str()
	t.NsItem.NsItemName = r.str()
	t.TypeName = t.NsItem.TreeItem
	count := r.u8()
	t.Uses = make([]*DeclarationUse, 0, count)
	for i := uint8(0); i < count; i++ {
		t.Uses = append(t.Uses, parseDeclarationUse(r, Kind(r.u8()), ver))
	}
	return t
}

func parseTemplateType(r *reader) *TemplateType {
	tt := &TemplateType{TypeParams: []string{}}
	tt.GenericType = r.str()
	count := r.u32()
	if int(count) > len(r.data)-r.pos {
		r.fail("implausible template parameter count %d", count)
	}
	for i := uint32(0); i < count; i++ {
		tt.TypeParams = append(tt.TypeParams, r.str())
	}
	return tt
}
