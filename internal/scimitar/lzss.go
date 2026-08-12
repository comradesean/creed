package scimitar

import "fmt"

// The codec the container's compression byte 2 selects.
//
// The engine's type-name table calls it "LZO2A", and that label is misleading:
// the routine at 0x10c6b48 is not any LZO variant but an LZSS with the token
// layout below. The name was taken at face value for a long time, which is why
// this was thought to need an LZO implementation nobody had.
//
// Two independent readings agree on every detail -- a transcription of the
// client's decompressor, and a separate implementation written against this
// game's save data that reproduces the game's own compressor byte for byte. The
// save format and the settings archive share the whole stack: the same
// container magic, version, compression byte, 0x8000 chunk size, and an
// Adler-32 seeded with zero over the compressed bytes.
//
// The stream is a sequence of tokens read from an LSB-first bit stream whose
// flag bytes are pulled from the same pointer as the data:
//
//	0        one literal byte follows
//	1 0      two more bits give length-2 (so 2..5), then one byte D;
//	         the match is D+1 bytes back
//	1 1      two bytes b0,b1: length field L = b0>>5,
//	         distance = (b0 & 0x1f) | (b1 << 5), a 13-bit value.
//	         L non-zero means length L+2 (3..9).
//	         L zero means an extended length follows: each 0x00 byte adds
//	         255, and the first non-zero byte is added to a base of 9.
//
// A long match whose distance is zero ends the stream, which the compressor
// emits as the two bytes 0x20 0x00.

// eosMarker ends a compressed stream: a long match with a zero distance.
var eosMarker = []byte{0x20, 0x00}

// ErrCorrupt means a compressed stream could not be decoded.
type ErrCorrupt struct{ Reason string }

func (e *ErrCorrupt) Error() string { return "scimitar: corrupt compressed stream: " + e.Reason }

// bitReader pulls LSB-first flag bits out of a byte stream, taking a fresh
// flag byte from the same stream whenever the current one runs out.
type bitReader struct {
	src []byte
	pos int

	flags uint32
	left  uint8
}

// bit returns the next flag bit.
func (b *bitReader) bit() (uint32, error) {
	if b.left == 0 {
		if b.pos >= len(b.src) {
			return 0, &ErrCorrupt{"ran out of input while reading a flag byte"}
		}
		b.flags = uint32(b.src[b.pos])
		b.pos++
		b.left = 8
	}
	v := b.flags & 1
	b.flags >>= 1
	b.left--
	return v, nil
}

// bits returns the next n flag bits, least significant first.
func (b *bitReader) bits(n int) (uint32, error) {
	var out uint32
	for i := 0; i < n; i++ {
		v, err := b.bit()
		if err != nil {
			return 0, err
		}
		out |= v << uint(i)
	}
	return out, nil
}

// byteAt returns the next literal or operand byte.
func (b *bitReader) byteAt() (byte, error) {
	if b.pos >= len(b.src) {
		return 0, &ErrCorrupt{"ran out of input while reading a byte"}
	}
	v := b.src[b.pos]
	b.pos++
	return v, nil
}

// Decompress expands one compressed chunk.
//
// expected is the decompressed length the container declares. It bounds the
// output rather than terminating it -- the stream says where it ends -- so a
// stream that would overrun is rejected instead of allocating on a length an
// untrusted archive chose.
func Decompress(src []byte, expected int) ([]byte, error) {
	if expected < 0 {
		return nil, &ErrCorrupt{"negative expected length"}
	}

	r := &bitReader{src: src}
	out := make([]byte, 0, expected)

	for {
		first, err := r.bit()
		if err != nil {
			return nil, err
		}

		if first == 0 {
			v, err := r.byteAt()
			if err != nil {
				return nil, err
			}
			if len(out) >= expected {
				return nil, &ErrCorrupt{"literal past the declared length"}
			}
			out = append(out, v)
			continue
		}

		second, err := r.bit()
		if err != nil {
			return nil, err
		}

		var length, distance int
		if second == 0 {
			// Short match: two length bits and a one-byte distance.
			n, err := r.bits(2)
			if err != nil {
				return nil, err
			}
			d, err := r.byteAt()
			if err != nil {
				return nil, err
			}
			length = int(n) + 2
			distance = int(d) + 1
		} else {
			b0, err := r.byteAt()
			if err != nil {
				return nil, err
			}
			b1, err := r.byteAt()
			if err != nil {
				return nil, err
			}

			distance = int(b0&0x1f) | int(b1)<<5
			if distance == 0 {
				// A long match with no distance is the end of the stream.
				return out, nil
			}

			if l := int(b0 >> 5); l != 0 {
				length = l + 2
			} else {
				// Extended length: 0x00 bytes each add 255, and the first
				// non-zero byte is added to a base of 9.
				length = 9
				for {
					v, err := r.byteAt()
					if err != nil {
						return nil, err
					}
					if v != 0 {
						length += int(v)
						break
					}
					length += 255
					if length > expected {
						return nil, &ErrCorrupt{"extended length runs past the declared length"}
					}
				}
			}
		}

		if distance > len(out) {
			return nil, &ErrCorrupt{fmt.Sprintf("match reaches %d bytes back with only %d written", distance, len(out))}
		}
		if len(out)+length > expected {
			return nil, &ErrCorrupt{fmt.Sprintf("match of %d would pass the declared length %d", length, expected)}
		}

		// Copy one byte at a time. The ranges overlap when distance is less
		// than length, which is how a run is encoded, so a bulk copy would be
		// wrong.
		start := len(out) - distance
		for i := 0; i < length; i++ {
			out = append(out, out[start+i])
		}
	}
}
