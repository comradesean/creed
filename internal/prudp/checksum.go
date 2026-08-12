package prudp

import "encoding/binary"

// ChecksumBase derives the checksum constant for a title from its access key.
//
// Quazal mixes a per-title constant into the packet checksum so that traffic
// for one title cannot be replayed against another. The constant is the sum of
// the access key's bytes, truncated to eight bits.
//
// For Assassin's Creed Brotherhood on PS3 the access key is "HgBfd54p", which
// the game passes to the Uplay browser as -rvkey and embeds in its default
// command line as /onlineconfig:<id>,<key>.
func ChecksumBase(accessKey string) byte {
	var sum uint32
	for i := 0; i < len(accessKey); i++ {
		sum += uint32(accessKey[i])
	}
	return byte(sum)
}

// setting returns the constant mixed into the checksum for a given stream.
//
// Only the secure stream contributes the title constant; the observed streams
// on the PC build use zero. This mirrors Quazal's per-protocol settings table.
func (c *Codec) setting(stream StreamType) byte {
	if stream == StreamOldRVSec {
		return c.ChecksumBase
	}
	return 0
}

// Checksum computes the trailing checksum byte over a packet's bytes, which
// must be everything from the first virtual port up to but excluding the
// checksum itself.
//
// The algorithm sums the buffer as 32-bit words, folds the four bytes of that
// sum together, and adds any trailing bytes plus the per-stream constant. All
// arithmetic is deliberately truncating.
//
// Folding the word sum into a single byte makes this a sum modulo 255, so it
// cannot tell a 0x00 byte from a 0xFF one. That is a weakness of Quazal's
// design; it is reproduced faithfully because the client computes the same
// value and will reject anything else.
func (c *Codec) Checksum(data []byte) byte {
	if len(data) == 0 {
		return 0
	}
	return c.checksumWith(data, c.setting(DecodeVPort(data[0]).Type))
}

// checksumWith computes the checksum using an explicit base, which lets the
// analysis code solve for an unknown base rather than search for one.
func (c *Codec) checksumWith(data []byte, base byte) byte {
	if len(data) == 0 {
		return 0
	}

	// Little-endian regardless of what the codec's byte order is set to.
	//
	// The client assembles each word from four individually loaded bytes with
	// explicit shifts of 8, 16 and 24 (0x1424d54 onward), which is byte-order-
	// independent code that always produces a little-endian word -- even on
	// this big-endian CPU. Reading c.ByteOrder here would agree today, because
	// it is little-endian, and would silently break the checksum for every
	// packet the moment anyone flipped it to chase a header-layout theory.
	var sum uint32
	words := len(data) / 4
	for i := 0; i < words; i++ {
		sum += binary.LittleEndian.Uint32(data[i*4 : i*4+4])
	}

	leftover := len(data) & 3
	pos := len(data) - leftover

	var trailing uint32
	var consumed int
	if leftover >= 2 {
		trailing += uint32(data[pos]) + uint32(data[pos+1])
		pos += 2
		consumed = 2
	}

	// The final byte is folded in together with the per-stream constant; when
	// there is no odd byte left the constant stands alone.
	last := base
	if consumed < leftover {
		last += data[pos]
	}

	folded := byte(sum>>24) + byte(sum>>16) + byte(sum>>8) + byte(sum)
	return folded + byte(trailing) + last
}
