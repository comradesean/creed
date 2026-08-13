// Package ubiid formats and parses the identifier a Ubisoft account is known by.
//
// The identifier is the contract between two surfaces that cannot see each
// other. `UbiAccountManagement.GetAccount` hands it to the console over RMC, and
// the console gives it straight back as the `{userId}` segment of every Uplay
// web request -- so `internal/services` writes it and `internal/uplay` has to
// recognise it, and neither package may import the other.
//
// It lived as a format string in one package and two hand-rolled parsers in the
// other, agreeing by inspection. This package exists so that the agreement is
// enforced by a round-trip test instead of remembered.
//
// The retail service issues a real GUID. We have no account database to draw one
// from, so one is derived from the principal ID: the digits carry no meaning
// beyond being the same every time for a given player, and the principal sits in
// the first field so it can be read back out. The shape matters more than the
// content -- a value that is not GUID-shaped may well be rejected by a client
// that parses it, and would fail in a way that is hard to see.
package ubiid

import (
	"fmt"
	"strconv"
	"strings"
)

// Format derives the account identifier for a principal.
//
// The principal appears twice: as the first field, where Parse reads it, and in
// the last, which pads the value out to a GUID's shape.
func Format(principal uint32) string {
	return fmt.Sprintf("%08x-0000-4000-8000-%012x", principal, uint64(principal))
}

// Parse recovers the principal from an identifier.
//
// Two forms are accepted. The GUID above is what the console is given and what
// it is expected to hand back. A bare decimal is also allowed, because it costs
// nothing and covers the console passing a principal through unchanged -- which
// is a thing it might do and which would otherwise look like an unknown player.
//
// Anything else reports false rather than guessing. An identifier we do not
// recognise means the console is carrying an identity from somewhere we have not
// found, which is worth noticing rather than papering over.
func Parse(id string) (uint32, bool) {
	if hyphen := strings.IndexByte(id, '-'); hyphen > 0 {
		if v, err := strconv.ParseUint(id[:hyphen], 16, 32); err == nil {
			return uint32(v), true
		}
		return 0, false
	}
	if v, err := strconv.ParseUint(id, 10, 32); err == nil {
		return uint32(v), true
	}
	return 0, false
}
