package prudp

import (
	"bytes"
	"compress/zlib"
	"crypto/rc4"
	"encoding/binary"
	"fmt"
	"io"
)

// This file exists to settle two things that cannot be read out of the game
// binaries: the byte order of the header fields, and the RC4 key protecting
// payloads on the secure stream.
//
// Both are answerable from a single captured datagram, without guessing:
//
//   - The checksum base appears additively in the checksum, so given a packet
//     and its trailing checksum byte the base can be solved for directly.
//   - The byte order is fixed by requiring that the decoded packet lengths
//     tile the datagram exactly. A wrong byte order almost always misreads an
//     explicit payload size and fails to land on the boundary.
//
// The RC4 key still has to be searched, but the search is cheap and self
// verifying: a correct key yields a leading compression byte of zero or a
// payload that inflates as valid zlib.

// Candidate is one possible interpretation of a captured datagram.
type Candidate struct {
	// Order is the header byte order under test.
	Order binary.ByteOrder

	// ChecksumBase is the base implied by the observed checksums. It is only
	// meaningful when SolvedBase is true.
	ChecksumBase byte

	// SolvedBase reports whether at least one secure-stream packet was present
	// to solve the base from.
	SolvedBase bool

	// Packets is how many packets decoded.
	Packets int

	// Tiles reports whether the decoded packet sizes account for the whole
	// datagram exactly, with nothing left over.
	Tiles bool

	// Consistent reports whether every secure-stream packet implied the same
	// checksum base. A mismatch means this interpretation is wrong.
	Consistent bool
}

func (c Candidate) String() string {
	name := "big endian"
	if c.Order == binary.LittleEndian {
		name = "little endian"
	}
	s := fmt.Sprintf("%s: %d packet(s)", name, c.Packets)
	if c.Tiles {
		s += ", tiles exactly"
	} else {
		s += ", DOES NOT tile"
	}
	if c.SolvedBase {
		s += fmt.Sprintf(", checksum base %#02x", c.ChecksumBase)
		if !c.Consistent {
			s += " (INCONSISTENT across packets)"
		}
	} else {
		s += ", no secure-stream packet to solve the base from"
	}
	return s
}

// Plausible reports whether this interpretation is self-consistent enough to
// be believed.
func (c Candidate) Plausible() bool {
	return c.Packets > 0 && c.Tiles && (!c.SolvedBase || c.Consistent)
}

// AnalyzeDatagram interprets a captured datagram under both byte orders and
// reports what each implies. Feed it the very first SYN the client sends: it
// is unencrypted, so it settles the byte order and the checksum base together.
func AnalyzeDatagram(data []byte) []Candidate {
	orders := []binary.ByteOrder{binary.LittleEndian, binary.BigEndian}
	out := make([]Candidate, 0, len(orders))

	for _, order := range orders {
		cand := Candidate{Order: order, Consistent: true}
		c := &Codec{ByteOrder: order}

		offset := 0
		for offset < len(data) {
			p, err := c.Decode(data[offset:])
			if err != nil {
				break
			}
			cand.Packets++

			// Solve for the base: the checksum is linear in it, so subtracting
			// the base-zero checksum from the observed value yields it.
			if p.Source.Type == StreamOldRVSec {
				implied := p.Checksum - c.checksumWith(data[offset:offset+p.Size-1], 0)
				if cand.SolvedBase && implied != cand.ChecksumBase {
					cand.Consistent = false
				}
				cand.ChecksumBase = implied
				cand.SolvedBase = true
			}

			offset += p.Size
		}
		cand.Tiles = cand.Packets > 0 && offset == len(data)
		out = append(out, cand)
	}
	return out
}

// KeyCandidate is a possible RC4 key for the secure stream.
type KeyCandidate struct {
	Key []byte

	// Compressed reports whether the recovered payload was zlib compressed.
	Compressed bool

	// Payload is the recovered plaintext.
	Payload []byte
}

func (k KeyCandidate) String() string {
	form := "stored"
	if k.Compressed {
		form = "zlib"
	}
	return fmt.Sprintf("key %q (%x): %d bytes, %s", string(k.Key), k.Key, len(k.Payload), form)
}

// CandidateKeys are the RC4 keys worth trying first.
//
// "CD&ML" is confirmed: it recovered every encrypted payload in a capture of
// the retail PS3 game. It is the same key the PC build uses, which was not a
// foregone conclusion, since the literal appears nowhere in the PS3 binaries.
var CandidateKeys = [][]byte{
	[]byte("CD&ML"),
	[]byte("HgBfd54p"), // the access key, in case a later title reuses it
}

// TryRC4Keys attempts to recover a secure-stream payload using each candidate
// key, returning those that produce a well-formed result.
//
// The check is meaningful because of the payload's framing: the leading byte
// is a compression count, and it is either zero, meaning the remainder is
// stored verbatim, or non-zero, meaning the remainder must inflate as zlib.
// A wrong key almost never satisfies either.
func TryRC4Keys(rawPayload []byte, keys [][]byte) []KeyCandidate {
	var out []KeyCandidate

	for _, key := range keys {
		cipher, err := rc4.NewCipher(key)
		if err != nil {
			continue
		}
		plain := make([]byte, len(rawPayload))
		cipher.XORKeyStream(plain, rawPayload)

		if len(plain) < 1 {
			continue
		}

		count, body := plain[0], plain[1:]
		if count == 0 {
			// Stored. This is weak evidence on its own, so only accept it when
			// the result is non-empty.
			if len(body) > 0 {
				out = append(out, KeyCandidate{Key: key, Payload: body})
			}
			continue
		}

		r, err := zlib.NewReader(bytes.NewReader(body))
		if err != nil {
			continue
		}
		inflated, err := io.ReadAll(io.LimitReader(r, MaxDatagram*64))
		r.Close()
		if err != nil {
			continue
		}
		out = append(out, KeyCandidate{Key: key, Compressed: true, Payload: inflated})
	}
	return out
}

// SolveChecksumBase returns the checksum base implied by a single packet,
// which must be a complete packet including its trailing checksum byte.
//
// This only works for secure-stream packets; every other stream uses a base of
// zero, so they carry no information about it.
func (c *Codec) SolveChecksumBase(packet []byte) (byte, bool) {
	if len(packet) < headerSize+1 {
		return 0, false
	}
	if DecodeVPort(packet[0]).Type != StreamOldRVSec {
		return 0, false
	}
	observed := packet[len(packet)-1]
	return observed - c.checksumWith(packet[:len(packet)-1], 0), true
}
