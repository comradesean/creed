// Package zlibexact produces zlib (RFC 1950) streams that are byte-identical
// to those of the C zlib library, without cgo.
//
// It is not a reimplementation of deflate. It is the actual C zlib 1.3.x
// sources compiled to WebAssembly and mechanically transpiled to Go, so the
// compressor's every decision -- the hash chains, longest_match tie-breaking,
// deflate_slow's lazy-match rules, the static-vs-dynamic block choice -- is the
// original code rather than a restatement of it. That is why the output
// matches; a hand-written port would have to reproduce all of it exactly.
//
// Compress mirrors compress2(), so Compress(data, 6) reproduces the default
// compression that most callers of the C library get:
//
//	out, err := zlibexact.Compress(data, 6)
//
// NewWriterLevel gives the streaming equivalent, matching a C program that
// calls deflateInit2_ with the default window and memory settings and feeds
// deflate() in chunks.
//
// The package is pure Go and cross-compiles with CGO_ENABLED=0 to every target
// tried, including windows/amd64, windows/386 and windows/arm64. Upstream ships
// amd64 assembly for hash-chain filling; it is removed here in favour of the
// equivalent pure-Go path, which produces identical bytes and keeps go vet
// clean. Compression runs at roughly 14 MB/s, which is ample for packing an
// archive and worth measuring before putting it anywhere hotter.
//
// See LICENSE in this directory for provenance. This is the only code in the
// repository that is not original, and it is here because byte-exactness is not
// otherwise obtainable in pure Go.
//
// It is a candidate for extraction into its own module, to keep this
// repository's licence story simple. Nothing here depends on the rest of the
// project and it imports only the standard library, so a split is: move the
// directory out, publish it, and change the one import in internal/gearbig.
// gearbig.Deflate is a variable, so a caller that would rather not depend on
// this at all can replace it instead.
//
// Two changes were made to the generated code, each verified to leave the
// output byte-identical: upstream's Compress ignored its level argument and
// always emitted level 6, and the generated code held pointers into a Go slice
// as uintptr, which is both a vet finding and a real hazard -- those are now
// unsafe.Pointer with unsafe.Add.
//
// One caveat, inherited from zlib rather than from this port: at level 0
// (stored, no compression) the stored-block boundaries depend on how much input
// each deflate() call sees, so the streaming Writer's output differs from
// one-shot Compress. C zlib fed the same chunks produces the same bytes we do.
// Levels 1 through 9 buffer into the window and are unaffected.
package zlibexact
