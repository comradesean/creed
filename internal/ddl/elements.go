package ddl

// Element is any item that can appear inside a NameSpace.
type Element interface {
	ElemType() Kind
}

// NameSpace is a counted list of tagged elements.
type NameSpace struct {
	Count uint32    `json:"count"`
	Items []Element `json:"items"`
}

// NameSpaceItem carries the two names every declared entity has: the fully
// qualified tree item name and the short namespace-local name.
type NameSpaceItem struct {
	Type       Kind    `json:"elemType"`
	TreeItem   string  `json:"treeItemName"`
	V2Unk1     *uint32 `json:"unknown1_v2,omitempty"`
	NsItemName string  `json:"nsItemName"`
	V2Unk2     *uint32 `json:"unknown2_v2,omitempty"`
}

func (*NameSpaceItem) ElemType() Kind { return KindNameSpaceItem }

// Declaration is the common prefix of nearly every declaring element.
type Declaration struct {
	Type      Kind           `json:"elemType"`
	NsItem    *NameSpaceItem `json:"nsItem"`
	NsName    string         `json:"nsName"`
	NameSpace *NameSpace     `json:"namespace"`
}

func (*Declaration) ElemType() Kind { return KindDeclaration }

// Name returns the short name of the declared entity.
func (d *Declaration) Name() string {
	if d == nil || d.NsItem == nil {
		return ""
	}
	return d.NsItem.NsItemName
}

// DeclarationUse is a reference to a type, either a plain name or a template
// instantiation.
type DeclarationUse struct {
	TypeName string                  `json:"type"`
	Template *TemplateDeclarationUse `json:"-"`
}

// TemplateDeclarationUse is a use of a generic type together with its
// concrete type arguments.
type TemplateDeclarationUse struct {
	TypeName string            `json:"type"`
	NsItem   *NameSpaceItem    `json:"nsItem"`
	Uses     []*DeclarationUse `json:"declUses"`
}

// TemplateType is the generic type and parameter list of a TemplateInstance.
type TemplateType struct {
	GenericType string   `json:"genericType"`
	TypeParams  []string `json:"typeParams"`
}

// Variable is a named, typed field.
type Variable struct {
	Type      Kind            `json:"elemType"`
	NsItem    *NameSpaceItem  `json:"nsItem"`
	DeclUse   *DeclarationUse `json:"declUse"`
	ArraySize uint32          `json:"arraySize"`
	V2Unk     *uint32         `json:"unknown_v2,omitempty"`
}

func (*Variable) ElemType() Kind { return KindVariable }

// Name returns the variable's short name.
func (v *Variable) Name() string {
	if v == nil || v.NsItem == nil {
		return ""
	}
	return v.NsItem.NsItemName
}

// FullType returns the variable's declared type name.
func (v *Variable) FullType() string {
	if v == nil || v.DeclUse == nil {
		return ""
	}
	return v.DeclUse.TypeName
}

// Parameter is a method parameter with an in/out direction.
type Parameter struct {
	Type      Kind            `json:"elemType"`
	Variable  *Variable       `json:"var"`
	DeclUse   *DeclarationUse `json:"declUse"`
	ArraySize uint32          `json:"arraySize"`
	V2Unk     *uint32         `json:"unknown_v2,omitempty"`
	Flags     uint8           `json:"-"`
	Direction string          `json:"direction"`
}

func (*Parameter) ElemType() Kind { return KindParameter }

// IsRequest reports whether the parameter is sent in the request.
func (p *Parameter) IsRequest() bool { return p.Flags == 1 || p.Flags == 3 }

// IsResponse reports whether the parameter is sent in the response.
func (p *Parameter) IsResponse() bool { return p.Flags == 2 || p.Flags == 3 }

// Name returns the parameter's short name.
func (p *Parameter) Name() string { return p.Variable.Name() }

// FullType returns the parameter's declared type name.
func (p *Parameter) FullType() string {
	if p.DeclUse == nil {
		return ""
	}
	return p.DeclUse.TypeName
}

// ReturnValue is a v1 method's return value.
type ReturnValue struct {
	Type      Kind            `json:"elemType"`
	Variable  *Variable       `json:"var"`
	DeclUse   *DeclarationUse `json:"declUse"`
	ArraySize uint32          `json:"arraySize"`
	V2Unk     *uint32         `json:"unknown_v2,omitempty"`
}

func (*ReturnValue) ElemType() Kind { return KindReturnValue }

// Name returns the return value's short name.
func (r *ReturnValue) Name() string { return r.Variable.Name() }

// FullType returns the return value's declared type name.
func (r *ReturnValue) FullType() string {
	if r.DeclUse == nil {
		return ""
	}
	return r.DeclUse.TypeName
}

// MethodVariant is a v2 overload of a method, with its own parameter list.
type MethodVariant struct {
	ID        uint32     `json:"id"`
	Name      string     `json:"name"`
	NameSpace *NameSpace `json:"namespace"`
}

// MethodDeclaration declares a method. In v1 the parameters live directly in
// NameSpace; in v2 they live in the per-variant namespaces.
//
// A v2 tree stores two variant lists back to back, and what distinguishes
// them is unknown: the reference C# tool reads both (naming both counts
// "RequestVariantCount") but renders only list 1, and every tree in this
// game's binaries is v1, so no local data exercises either. List 1 is the one
// observed to carry the parameters, and it is what RMC.Variants returns.
type MethodDeclaration struct {
	Type          Kind              `json:"elemType"`
	Declaration   *Declaration      `json:"decl"`
	VariantCount1 *uint32           `json:"variantCount1,omitempty"`
	Variants1     *[]*MethodVariant `json:"variants1,omitempty"`
	VariantCount2 *uint32           `json:"variantCount2,omitempty"`
	Variants2     *[]*MethodVariant `json:"variants2,omitempty"`
	NameSpace     *NameSpace        `json:"namespace,omitempty"`
}

func (*MethodDeclaration) ElemType() Kind { return KindMethodDeclaration }

// RMC is a remotely callable method of a protocol.
type RMC struct {
	Type              Kind               `json:"elemType"`
	MethodDeclaration *MethodDeclaration `json:"methodDecl"`
	NameSpace         *NameSpace         `json:"namespace"`
}

func (*RMC) ElemType() Kind { return KindRMC }

// Name returns the method's short name.
func (r *RMC) Name() string { return r.MethodDeclaration.Declaration.Name() }

// Variants returns the v2 method variants, or nil for v1 trees. Of the two
// lists a v2 tree stores it returns only list 1, the one observed to carry
// the parameters and the only one the reference C# tool renders; see
// MethodDeclaration for what little is known of the distinction.
func (r *RMC) Variants() []*MethodVariant {
	if r.MethodDeclaration == nil || r.MethodDeclaration.Variants1 == nil {
		return nil
	}
	return *r.MethodDeclaration.Variants1
}

// Action is a non-remote method with a body namespace.
type Action struct {
	Type              Kind               `json:"elemType"`
	MethodDeclaration *MethodDeclaration `json:"methodDecl"`
	NameSpace         *NameSpace         `json:"namespace"`
}

func (*Action) ElemType() Kind { return KindAction }

// ProtocolDeclaration declares an RMC protocol.
type ProtocolDeclaration struct {
	Type        Kind         `json:"elemType"`
	Declaration *Declaration `json:"decl"`
	NameSpace   *NameSpace   `json:"namespace"`
}

func (*ProtocolDeclaration) ElemType() Kind { return KindProtocolDeclaration }

// Name returns the protocol's fully qualified tree item name.
func (p *ProtocolDeclaration) Name() string {
	if p.Declaration == nil || p.Declaration.NsItem == nil {
		return ""
	}
	return p.Declaration.NsItem.TreeItem
}

// Methods returns the protocol's RMCs in declaration order, which is also the
// order that determines their RMC method IDs.
func (p *ProtocolDeclaration) Methods() []*RMC {
	var out []*RMC
	if p.NameSpace == nil {
		return out
	}
	for _, it := range p.NameSpace.Items {
		if m, ok := it.(*RMC); ok {
			out = append(out, m)
		}
	}
	return out
}

// ClassDeclaration declares a structure type.
type ClassDeclaration struct {
	Type            Kind         `json:"elemType"`
	TypeDeclaration *Declaration `json:"typeDecl"`
	V2Unk1          *uint8       `json:"unknown1_v2,omitempty"`
	ParentNamespace string       `json:"parentNamespace"`
	V2Unk2          *uint32      `json:"unknown2_v2,omitempty"`
	V2Unk3          *uint32      `json:"unknown3_v2,omitempty"`
	NameSpace       *NameSpace   `json:"namespace"`
}

func (*ClassDeclaration) ElemType() Kind { return KindClassDeclaration }

// Name returns the class's short name.
func (c *ClassDeclaration) Name() string { return c.TypeDeclaration.Name() }

// DOClassDeclaration declares a duplicated-object class.
type DOClassDeclaration struct {
	Type                Kind         `json:"elemType"`
	Declaration         *Declaration `json:"decl"`
	ParentDeclNamespace string       `json:"parentDeclNamespace"`
	ID                  uint32       `json:"id"`
	NameSpace           *NameSpace   `json:"namespace"`
}

func (*DOClassDeclaration) ElemType() Kind { return KindDOClassDeclaration }

// DatasetDeclaration declares a dataset.
type DatasetDeclaration struct {
	Type        Kind         `json:"elemType"`
	Declaration *Declaration `json:"decl"`
	NameSpace   *NameSpace   `json:"namespace"`
}

func (*DatasetDeclaration) ElemType() Kind { return KindDatasetDeclaration }

// TypeDeclaration declares a named type.
type TypeDeclaration struct {
	Type        Kind         `json:"elemType"`
	Declaration *Declaration `json:"decl"`
}

func (*TypeDeclaration) ElemType() Kind { return KindTypeDeclaration }

// AdapterDeclaration declares a protocol adapter.
type AdapterDeclaration struct {
	Type        Kind         `json:"elemType"`
	Declaration *Declaration `json:"decl"`
}

func (*AdapterDeclaration) ElemType() Kind { return KindAdapterDeclaration }

// DupSpaceDeclaration declares a duplication space.
type DupSpaceDeclaration struct {
	Type        Kind         `json:"elemType"`
	Declaration *Declaration `json:"decl"`
}

func (*DupSpaceDeclaration) ElemType() Kind { return KindDupSpaceDeclaration }

// PropertyDeclaration declares a property with category and target flags.
type PropertyDeclaration struct {
	Type          Kind         `json:"elemType"`
	Declaration   *Declaration `json:"decl"`
	CategoryFlags uint32       `json:"categoryFlags"`
	TargetFlags   uint32       `json:"targetFlags"`
}

func (*PropertyDeclaration) ElemType() Kind { return KindPropertyDeclaration }

// SimpleTypeDeclaration declares a primitive type alias.
type SimpleTypeDeclaration struct {
	Type        Kind         `json:"elemType"`
	Declaration *Declaration `json:"decl"`
	TypeName    string       `json:"type"`
}

func (*SimpleTypeDeclaration) ElemType() Kind { return KindSimpleTypeDeclaration }

// TemplateDeclaration declares a generic type.
type TemplateDeclaration struct {
	Type            Kind         `json:"elemType"`
	TypeDeclaration *Declaration `json:"typeDecl"`
	Unknown         uint32       `json:"unknown"`
}

func (*TemplateDeclaration) ElemType() Kind { return KindTemplateDeclaration }

// TemplateInstance is a concrete instantiation of a generic type.
type TemplateInstance struct {
	Type         Kind          `json:"elemType"`
	Declaration  *Declaration  `json:"decl"`
	TemplateType *TemplateType `json:"templateType"`
}

func (*TemplateInstance) ElemType() Kind { return KindTemplateInstance }

// DDLUnitDeclaration names the compilation unit the tree was built from.
type DDLUnitDeclaration struct {
	Type        Kind         `json:"elemType"`
	Declaration *Declaration `json:"decl"`
	UnitName    string       `json:"unitName"`
	UnitDir     string       `json:"unitDir"`
	V2Unk       *uint8       `json:"unknown_v2,omitempty"`
}

func (*DDLUnitDeclaration) ElemType() Kind { return KindDDLUnitDeclaration }

// NameSpaceDeclaration declares a nested namespace (v2 only).
type NameSpaceDeclaration struct {
	Type        Kind         `json:"elemType"`
	Declaration *Declaration `json:"decl"`
	NameSpace   *NameSpace   `json:"namespace"`
}

func (*NameSpaceDeclaration) ElemType() Kind { return KindNameSpaceDeclaration }

// Constant declares a named constant (v2 only).
type Constant struct {
	Type         Kind            `json:"elemType"`
	Variable     *Variable       `json:"variable"`
	DeclUse      *DeclarationUse `json:"declUse"`
	ArraySize    uint32          `json:"arraySize"`
	DefaultValue string          `json:"defaultValue"`
}

func (*Constant) ElemType() Kind { return KindConstant }

// EnumDeclarationVersion is one versioned set of enumerators.
type EnumDeclarationVersion struct {
	Version   uint32     `json:"version"`
	NameSpace *NameSpace `json:"namespace"`
}

// EnumDeclaration declares an enum (v2 only). The reference C# tool serializes
// only the version count under "versions"; the enumerator data itself is kept
// here under "versionList" so it survives into the JSON output.
type EnumDeclaration struct {
	Type         Kind                      `json:"elemType"`
	Declaration  *Declaration              `json:"decl"`
	VersionCount uint32                    `json:"versions"`
	Versions     []*EnumDeclarationVersion `json:"versionList"`
}

func (*EnumDeclaration) ElemType() Kind { return KindEnumDeclaration }

// Name returns the enum's short name.
func (e *EnumDeclaration) Name() string { return e.Declaration.Name() }

// Enumerator is a single name/value pair inside an EnumDeclaration.
type Enumerator struct {
	Type   Kind           `json:"elemType"`
	NsItem *NameSpaceItem `json:"nsItem"`
	Value  string         `json:"value"`
}

func (*Enumerator) ElemType() Kind { return KindEnumerator }

// Name returns the enumerator's short name.
func (e *Enumerator) Name() string {
	if e.NsItem == nil {
		return ""
	}
	return e.NsItem.NsItemName
}
