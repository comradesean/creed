package ddl

import (
	"fmt"
	"strings"
)

const typeTableHeader = "\n| Type | Name |\n|------|------|\n"

// Markdown renders every tree in the file as simplified protocol and type
// documentation, mirroring MarkdownRenderer.cs of the reference tool.
func (f *File) Markdown() string {
	var b strings.Builder
	for _, tree := range f.Trees {
		var unit *DDLUnitDeclaration
		var protocols []*ProtocolDeclaration
		var classes []*ClassDeclaration
		if tree.NameSpace != nil {
			for _, item := range tree.NameSpace.Items {
				switch v := item.(type) {
				case *DDLUnitDeclaration:
					unit = v
				case *ProtocolDeclaration:
					protocols = append(protocols, v)
				case *ClassDeclaration:
					classes = append(classes, v)
				}
			}
		}
		for _, p := range protocols {
			b.WriteString(renderProtocol(p, tree.Major))
		}
		if len(protocols) == 0 {
			name := ""
			if unit != nil {
				name = unit.UnitName
			}
			fmt.Fprintf(&b, "# %s\n", name)
		}
		b.WriteString(renderClasses(classes))
	}
	return b.String()
}

func renderProtocol(p *ProtocolDeclaration, ver uint32) string {
	return renderHeader(p, ver) + "\n" + renderMethods(p, ver)
}

func renderHeader(p *ProtocolDeclaration, ver uint32) string {
	var b strings.Builder
	fmt.Fprintf(&b, "# %s\n", p.Name())
	switch ver {
	case 1:
		b.WriteString("\n| Method ID | Method Name |\n|-----------|-------------|\n")
		for i, m := range p.Methods() {
			name := m.Name()
			fmt.Fprintf(&b, "| %d | [%s](#%d-%s) |\n", i+1, name, i+1, strings.ToLower(name))
		}
	case 2:
		b.WriteString("\n| ID | Method | Variant |\n|----|--------|---------|\n")
		for i, m := range p.Methods() {
			name := m.Name()
			for _, v := range m.Variants() {
				anchor := strings.ReplaceAll(strings.ToLower(v.Name), ":", "")
				fmt.Fprintf(&b, "| %d | %s | [%s](#%s) |\n", i+1, name, v.Name, anchor)
			}
		}
	default:
		return fmt.Sprintf("[ERROR] Unsupported header rendering for parse tree v%d", ver)
	}
	return b.String()
}

func renderMethods(p *ProtocolDeclaration, ver uint32) string {
	var b strings.Builder
	for i, m := range p.Methods() {
		b.WriteString(renderMethodDefinition(m, uint32(i+1), ver))
	}
	return b.String()
}

func renderMethodDefinition(m *RMC, index, ver uint32) string {
	switch ver {
	case 1:
		var b strings.Builder
		fmt.Fprintf(&b, "# (%d) %s\n\n", index, m.Name())
		b.WriteString(renderV1Request(m))
		b.WriteString("\n")
		b.WriteString(renderV1Response(m))
		b.WriteString("\n")
		return b.String()
	case 2:
		var b strings.Builder
		fmt.Fprintf(&b, "# (%d) %s\n\n", index, m.Name())
		for _, v := range m.Variants() {
			b.WriteString(renderV2Variant(v))
		}
		return b.String()
	default:
		return fmt.Sprintf("[ERROR] Unsupported rendering for parse tree v%d", ver)
	}
}

func renderV2Variant(v *MethodVariant) string {
	var b strings.Builder
	fmt.Fprintf(&b, "## %s\n\n", v.Name)

	var params []*Parameter
	if v.NameSpace != nil {
		for _, item := range v.NameSpace.Items {
			if p, ok := item.(*Parameter); ok {
				params = append(params, p)
			}
		}
	}
	b.WriteString(renderParamSection("### Request", params, (*Parameter).IsRequest,
		"\nThis method does not take any parameters.\n"))
	b.WriteString("\n")
	b.WriteString(renderParamSection("### Response", params, (*Parameter).IsResponse,
		"\nThis method does not return anything.\n"))
	return b.String() + "\n"
}

func renderParamSection(heading string, params []*Parameter, match func(*Parameter) bool, empty string) string {
	var b strings.Builder
	b.WriteString(heading + "\n")
	n := 0
	for _, p := range params {
		if match(p) {
			n++
		}
	}
	if n == 0 {
		b.WriteString(empty)
		return b.String()
	}
	b.WriteString(typeTableHeader)
	for _, p := range params {
		if match(p) {
			fmt.Fprintf(&b, "| %s | %s |\n", p.FullType(), p.Name())
		}
	}
	return b.String()
}

func renderV1Request(m *RMC) string {
	var params []*Parameter
	if m.NameSpace != nil {
		for _, item := range m.NameSpace.Items {
			if p, ok := item.(*Parameter); ok {
				params = append(params, p)
			}
		}
	}
	return renderParamSection("## Request", params, (*Parameter).IsRequest,
		"This method does not take any parameters.\n")
}

func renderV1Response(m *RMC) string {
	var b strings.Builder
	b.WriteString("## Response\n")

	items := []Element{}
	if m.NameSpace != nil {
		items = m.NameSpace.Items
	}
	n := 0
	for _, item := range items {
		switch v := item.(type) {
		case *ReturnValue:
			n++
		case *Parameter:
			if v.IsResponse() {
				n++
			}
		}
	}
	if n == 0 {
		b.WriteString("This method does not return anything.\n")
		return b.String()
	}
	b.WriteString(typeTableHeader)
	for _, item := range items {
		switch v := item.(type) {
		case *ReturnValue:
			fmt.Fprintf(&b, "| %s | %s |\n", v.FullType(), v.Name())
		case *Parameter:
			if v.IsResponse() {
				fmt.Fprintf(&b, "| %s | %s |\n", v.FullType(), v.Name())
			}
		}
	}
	return b.String()
}

func renderClasses(classes []*ClassDeclaration) string {
	if len(classes) == 0 {
		return ""
	}
	var b strings.Builder
	b.WriteString("# Types\n\n")
	for _, c := range classes {
		b.WriteString(renderClass(c))
	}
	return b.String()
}

func renderClass(c *ClassDeclaration) string {
	var vars []*Variable
	if c.NameSpace != nil {
		for _, item := range c.NameSpace.Items {
			if v, ok := item.(*Variable); ok {
				vars = append(vars, v)
			}
		}
	}

	var b strings.Builder
	fmt.Fprintf(&b, "## %s ([Structure](https://github.com/kinnay/NintendoClients/wiki/NEX-Common-Types#structure))\n", c.Name())
	if c.ParentNamespace != "" {
		fmt.Fprintf(&b, "Extends `%s`.\n", c.ParentNamespace)
		if len(vars) == 0 {
			b.WriteString("\n")
		}
	}
	if len(vars) == 0 {
		b.WriteString("This class does not declare any variables.\n\n")
		return b.String()
	}
	b.WriteString(typeTableHeader)
	for _, v := range vars {
		fmt.Fprintf(&b, "| %s | %s |\n", v.FullType(), v.Name())
	}
	return b.String() + "\n"
}
