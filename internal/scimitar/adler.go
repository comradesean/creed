package scimitar

// Adler32 computes the checksum a chunk header carries.
//
// The seed is zero, not the usual one, which is why the value read as none of
// the obvious candidates for a long time. The client's routine at 0x10c6e9c is
// lzo_adler32 called from 0x1075728 with r3 = 0, and it runs over the
// compressed bytes rather than the expanded ones.
func Adler32(data []byte) uint32 {
	const mod = 65521

	var s1, s2 uint32
	for _, b := range data {
		s1 = (s1 + uint32(b)) % mod
		s2 = (s2 + s1) % mod
	}
	return s2<<16 | s1
}
