package ddl

import (
	"encoding/json"
	"fmt"
)

// Kind is the one-byte element tag that prefixes every item inside a
// namespace. The values and names match the EParseTreeElement enum of the
// reference C# parser.
type Kind uint8

const (
	KindParseTreeItem Kind = iota
	KindNameSpaceItem
	KindDeclaration
	KindDOClassDeclaration
	KindDatasetDeclaration
	KindTypeDeclaration
	KindVariable
	KindMethodDeclaration
	KindRMC
	KindAction
	KindAdapterDeclaration
	KindPropertyDeclaration
	KindProtocolDeclaration
	KindParameter
	KindReturnValue
	KindClassDeclaration
	KindTemplateDeclaration
	KindSimpleTypeDeclaration
	KindTemplateInstance
	KindDDLUnitDeclaration
	KindDupSpaceDeclaration

	KindNameSpaceDeclaration Kind = 23
	KindConstant             Kind = 24
	KindEnumDeclaration      Kind = 25
	KindEnumerator           Kind = 26
)

var kindNames = map[Kind]string{
	KindParseTreeItem:         "ParseTreeItem",
	KindNameSpaceItem:         "NameSpaceItem",
	KindDeclaration:           "Declaration",
	KindDOClassDeclaration:    "DOClassDeclaration",
	KindDatasetDeclaration:    "DatasetDeclaration",
	KindTypeDeclaration:       "TypeDeclaration",
	KindVariable:              "Variable",
	KindMethodDeclaration:     "MethodDeclaration",
	KindRMC:                   "RMC",
	KindAction:                "Action",
	KindAdapterDeclaration:    "AdapterDeclaration",
	KindPropertyDeclaration:   "PropertyDeclaration",
	KindProtocolDeclaration:   "ProtocolDeclaration",
	KindParameter:             "Parameter",
	KindReturnValue:           "ReturnValue",
	KindClassDeclaration:      "ClassDeclaration",
	KindTemplateDeclaration:   "TemplateDeclaration",
	KindSimpleTypeDeclaration: "SimpleTypeDeclaration",
	KindTemplateInstance:      "TemplateInstance",
	KindDDLUnitDeclaration:    "DDLUnitDeclaration",
	KindDupSpaceDeclaration:   "DupSpaceDeclaration",
	KindNameSpaceDeclaration:  "NameSpaceDeclaration",
	KindConstant:              "Constant",
	KindEnumDeclaration:       "EnumDeclaration",
	KindEnumerator:            "Enumerator",
}

func (k Kind) String() string {
	if s, ok := kindNames[k]; ok {
		return s
	}
	return fmt.Sprintf("Unknown(%d)", uint8(k))
}

// MarshalJSON writes the element tag as its name, matching the C# tool's
// StringEnumConverter output.
func (k Kind) MarshalJSON() ([]byte, error) {
	return json.Marshal(k.String())
}
