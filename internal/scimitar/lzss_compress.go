package scimitar

// Compression, ported from an implementation that reproduces this game's own
// compressor byte for byte on its save data. That implementation is an earlier
// project of this server's author.
//
// The token format is fixed by the decoder, but which token gets emitted where
// is not: wherever several encodings are valid, the original made particular
// choices, and reproducing them is what byte-identity means. Every constant and
// every comparison below is load-bearing for that reason -- the hash multiplier,
// the chain depth, the quick-rejection tests, the lazy-match adjustments and the
// cost model all steer which match wins. Changing any of them still produces a
// stream that decodes correctly, and no longer produces the same bytes.
const (
	// hashSize is a 14-bit table, and chainDepth bounds how far back a chain
	// is walked. goodEnough stops the search once a match is long enough.
	hashSize   = 16384
	chainDepth = 2048
	goodEnough = 2048

	// maxMatch bounds a single match.
	maxMatch = 2048

	// minMatch is the shortest run worth encoding.
	minMatch = 2

	// maxDistance is the largest distance the 13-bit offset field can hold.
	maxDistance = 8191

	// shortDistance and shortMaxLen bound what a short token can express.
	shortDistance = 256
	shortMaxLen   = 5

	// prefixLen is the two zero bytes prepended before compressing.
	//
	// Real data therefore starts at index 2, and no match is allowed to
	// reference a position below it, so the prefix is never reproduced and the
	// decoder needs no matching prefix of its own. It exists so that the first
	// real byte has somewhere to compute offsets from.
	prefixLen = 2
)

// matchFinder locates repeats with a hash chain over a three-byte window.
type matchFinder struct {
	data []byte
	head [hashSize]int32
	next []int32
	at   int
}

func newMatchFinder(data []byte) *matchFinder {
	m := &matchFinder{data: data, next: make([]int32, len(data))}
	for i := range m.head {
		m.head[i] = -1
	}
	for i := range m.next {
		m.next[i] = -1
	}
	return m
}

func (m *matchFinder) hash(pos int) uint32 {
	if pos+2 >= len(m.data) {
		return 0
	}
	h := uint32(m.data[pos])<<5 ^ uint32(m.data[pos+1])
	h = h<<5 ^ uint32(m.data[pos+2])
	h = (h * 0x9f5f) >> 5
	return h & 0x3fff
}

// advanceTo inserts every position up to pos into the chains.
func (m *matchFinder) advanceTo(pos int) {
	for m.at < pos {
		if m.at+2 < len(m.data) {
			h := m.hash(m.at)
			m.next[m.at] = m.head[h]
			m.head[h] = int32(m.at)
		}
		m.at++
	}
}

// find returns the best match at pos.
func (m *matchFinder) find(pos int) (length, offset int) {
	m.advanceTo(pos)
	if pos < prefixLen {
		return 0, 0
	}

	n := len(m.data)
	maxLen := maxMatch
	if r := n - pos; r < maxLen {
		maxLen = r
	}

	candidate := m.head[m.hash(pos)]
	for depth := 0; candidate >= 0 && depth < chainDepth; depth++ {
		off := pos - int(candidate)
		// 8191, not 8192. A distance of 8192 has a zero low field and a zero
		// high byte, which the decoder reads as the end of stream -- the
		// remainder of the chunk is silently lost. The source this was ported
		// from allows 8192; its save data never reaches that far back, so the
		// case is latent there. This archive does reach it, on three chunks,
		// and the game's own compressor plainly avoided it.
		if off <= 0 || off > maxDistance || candidate < prefixLen {
			candidate = m.next[candidate]
			continue
		}

		// Quick rejections, in the original's order. They decide which
		// candidate survives to be measured, so they change the outcome and not
		// merely the speed.
		ok := true
		if length >= minMatch {
			if m.data[int(candidate)+length-1] != m.data[pos+length-1] {
				ok = false
			} else if int(candidate)+length < n && pos+length < n {
				if m.data[int(candidate)+length] != m.data[pos+length] {
					ok = false
				}
			}
		}
		if ok {
			if pos+1 >= n || int(candidate)+1 >= n {
				ok = false
			} else if m.data[candidate] != m.data[pos] || m.data[int(candidate)+1] != m.data[pos+1] {
				ok = false
			}
		}

		if ok {
			l := 2
			for l < maxLen && pos+l < n && int(candidate)+l < n && m.data[int(candidate)+l] == m.data[pos+l] {
				l++
			}
			if l > length {
				length, offset = l, off
				if length >= maxLen || length >= goodEnough {
					break
				}
			}
		}
		candidate = m.next[candidate]
	}

	// Only when the chain found nothing does a two-byte repeat get looked for,
	// and the nearest one wins.
	if length < minMatch && pos+1 < n {
		b0, b1 := m.data[pos], m.data[pos+1]
		maxScan := pos - prefixLen
		if maxScan > shortDistance {
			maxScan = shortDistance
		}
		for off := 1; off <= maxScan; off++ {
			at := pos - off
			if at < prefixLen {
				break
			}
			if m.data[at] == b0 && m.data[at+1] == b1 {
				l := 2
				for l < maxLen && pos+l < n && at+l < n && m.data[at+l] == m.data[pos+l] {
					l++
				}
				if l > length {
					length, offset = l, off
				}
				break
			}
		}
	}
	return length, offset
}

// short reports whether a match fits a short token.
func short(length, offset int) bool {
	return length >= minMatch && length <= shortMaxLen && offset <= shortDistance
}

// matchCost is what a match costs in bits, against nine bits per literal.
func matchCost(length, offset int) int {
	switch {
	case short(length, offset):
		return 12
	case length < 10:
		return 18
	default:
		return 18 + ((length-9+254)/255)*8
	}
}

// lzssWriter emits LSB-first flag bits interleaved with data bytes.
//
// The flag byte is reserved only when a bit needs one, because that is when the
// decoder fetches it. Reserving it as soon as the previous byte filled puts the
// placeholder ahead of the operand bytes of the token that filled it.
type lzssWriter struct {
	out     []byte
	accum   uint32
	count   int
	flagPos int
}

func (w *lzssWriter) bit(v uint32) {
	old := w.count
	if w.count == 0 {
		w.flagPos = len(w.out)
		w.out = append(w.out, 0)
	}
	w.count++
	w.accum |= (v & 1) << uint(old&0x1f)

	if w.count > 7 {
		w.out[w.flagPos] = byte(w.accum)
		w.accum >>= 8
		w.count -= 8
		if w.count > 0 {
			w.flagPos = len(w.out)
			w.out = append(w.out, 0)
		}
	}
}

func (w *lzssWriter) put(b byte) { w.out = append(w.out, b) }

// Compress encodes a payload into the codec the container's compression byte 2
// selects.
func Compress(data []byte) []byte {
	buf := make([]byte, 0, len(data)+prefixLen)
	buf = append(buf, make([]byte, prefixLen)...)
	buf = append(buf, data...)

	m := newMatchFinder(buf)
	w := &lzssWriter{}

	for pos := prefixLen; pos < len(buf); {
		length, offset := m.find(pos)

		// The first real byte is always a literal; there is nothing behind it
		// but the prefix, which no match may reference.
		if pos == prefixLen {
			length = 0
		}

		// Lazy matching: take the literal if a longer match starts one byte
		// later. How much longer it must be depends on which of the two would
		// need the more expensive token.
		if length >= minMatch && pos+1 < len(buf) {
			nextLen, nextOff := m.find(pos + 1)

			currShort, nextShort := short(length, offset), short(nextLen, nextOff)

			adjust := 1
			if currShort {
				adjust = 2
			}
			if currShort && !nextShort && nextLen >= minMatch {
				adjust += 2
			}
			if nextShort && !currShort {
				adjust--
			}
			if adjust < 1 {
				adjust = 1
			}
			if currShort && nextShort {
				adjust = 1
			}

			if nextLen >= length+adjust {
				length = 0
			}
		}

		// And take the literals if the match does not actually pay.
		if length >= minMatch && matchCost(length, offset) >= 9*length {
			length = 0
		}

		if length < minMatch {
			w.bit(0)
			w.put(buf[pos])
			pos++
			continue
		}

		w.bit(1)
		if short(length, offset) {
			w.bit(0)
			lenBits := uint32(length - 2)
			w.bit(lenBits)
			w.bit(lenBits >> 1)
			w.put(byte(offset - 1))
		} else {
			w.bit(1)
			if length < 10 {
				w.put(byte((length-2)<<5) | byte(offset&0x1f))
				w.put(byte(offset >> 5))
			} else {
				w.put(byte(offset & 0x1f))
				w.put(byte(offset >> 5))
				// Strictly greater, not greater-or-equal. The decoder adds 255
				// for each 0x00 and then adds the first non-zero byte, so the
				// final byte must never be zero -- it would be read as another
				// 255 and the length would run away. A remainder of exactly
				// 255 is one byte 0xFF, not 0x00 0x00.
				remaining := length - 9
				for remaining > 0xFF {
					w.put(0)
					remaining -= 0xFF
				}
				w.put(byte(remaining))
			}
		}
		pos += length
	}

	// A long match with a zero distance ends the stream.
	w.bit(1)
	w.bit(1)
	w.put(eosMarker[0])
	w.put(eosMarker[1])

	if w.count > 0 {
		w.out[w.flagPos] = byte(((1 << uint(w.count)) - 1) & w.accum)
	}
	return w.out
}
