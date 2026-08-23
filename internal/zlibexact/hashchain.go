// updateHashChain is zlib's hash-chain insertion from fill_window: as the
// sliding window advances, each new byte position is hashed and pushed onto
// the chain the match finder walks, so deflate can find earlier occurrences
// of the string starting there. zlib-wasm.go calls it from both of its
// fill_window paths.
//
// Unlike everything in zlib-wasm.go this function is HANDWRITTEN, standing in
// for the upstream amd64 assembly that was dropped (see doc.go). Its results
// feed the compressor's match decisions, so it must stay byte-equivalent to
// that assembly -- the byte-exactness tests are the check.

package zlibexact

import "unsafe"

// masks packs two masks into one register-sized argument, matching the wasm
// calling convention: the low 32 bits are the window mask (w_mask, wraps prev
// indices) and the high 32 bits are the hash mask (hash_mask, keeps the
// rolling hash in table range).
func updateHashChain(memBase unsafe.Pointer, pos, endPos, windowOffset, headOffset, prevOffset int32, masks uint64, shift, hash int32) int32 {
	mem := (*[0x7fffffff]byte)(memBase)
	mem16 := (*[0x3fffffff]uint16)(memBase)
	wMask := int32(masks)
	hMask := int32(masks >> 32)
	for pos < endPos {
		b := int32(mem[windowOffset+pos])
		hash = ((hash << shift) ^ b) & hMask
		oldHead := mem16[(headOffset>>1)+hash]
		mem16[(prevOffset>>1)+(pos&wMask)] = oldHead
		mem16[(headOffset>>1)+hash] = uint16(pos)
		pos++
	}
	return hash
}
