// Package ddl reads Quazal DDL binary parse trees and renders them as
// protocol documentation.
//
// DDL is Quazal's interface definition language: the protocols, their
// remotely callable methods (RMCs), and the structures those methods exchange
// are declared in DDL and compiled into the game. The compiler leaves its
// whole declaration tree behind as a binary parse tree (BPT) -- a big-endian
// serialisation beginning with [Magic] -- embedded in the client executables.
// The game's EBOOT, mp_scimitar_fin and UPlayBrowser binaries each carry
// several.
//
// [Scan] finds every tree in a binary, and cmd/tools/ddlparse drives it over
// the executables to produce the JSON and Markdown protocol documentation
// under docs/ddl. Those trees are the client's own statement of the wire
// format -- which methods each protocol has, in the order that assigns their
// method IDs, what parameters each takes, and how every structure is laid
// out -- which makes them the authority the server's handlers are checked
// against.
//
// The compatibility target for the output is the reference C# tool
// (DDLParserWV, under ref/acb-rdv): JSON property names and element kind
// names match its serialisation, and the Markdown mirrors its renderer, so
// this package's output can be diffed against the reference tool's.
package ddl
