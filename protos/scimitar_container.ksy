meta:
  id: scimitar_container
  title: Scimitar compressed container
  endian: le

doc: |
  The wrapper around every block of a game settings archive, and around other
  compiled assets in this engine. Each one decompresses to an XML document
  describing a replication class and its members.

  Described separately from cxb_archive.ksy because the format is the engine's
  rather than the archive's, and appears elsewhere.

  Codes 0 and 1 share one decompressor at 0x10c4b70, a textbook
  lzo1x_decompress. Code 3's decompressor is a stub that returns success and
  writes nothing.

  Code 2 is what the archive uses, and the engine's type table calls it LZO2A.
  That name is wrong: the routine at 0x10c6b48 is an LZSS, not any LZO variant.
  The same codec compresses this game's save data, which shares this exact
  container header -- same magic, version, compression byte and chunk size, and
  the same zero-seeded Adler-32.

  internal/scimitar implements both directions and reproduces the reference
  archive byte for byte, so the format is settled in both directions rather than
  merely readable.

seq:
  - id: len_uncompressed
    type: u4
    doc: The total, across every chunk.
  - id: magic
    contents: [0x33, 0xaa, 0xfb, 0x57, 0x99, 0xfa, 0x04, 0x10]
  - id: version
    type: u2
  - id: compression
    type: u1
    enum: compression
  - id: max_chunk_size
    type: u4
    doc: 0x8000 in every archive seen.
  - id: chunks
    type: chunk
    repeat: eos

types:
  chunk:
    seq:
      - id: flag
        type: u1
        doc: |
          Zero selects a STORED payload; any non-zero value means compressed.
          ReadChunkHeader at 0x1074cf4 branches on this byte, and a stored
          chunk's header is five bytes rather than thirteen: the length fields
          below collapse to a single size and there is no checksum on the wire
          at all. The client synthesises a checksum of zero for it and sets the
          compressed length equal to the uncompressed one, then 0x1078e48
          copies the bytes through with no codec.

          This is what makes the archive writable without a compressor.
      - id: len_data
        type: u4
        if: flag != 0
        doc: On a stored chunk this field does not exist; see len_stored.
      - id: len_expanded
        type: u4
        if: flag != 0
        doc: Equal to the maximum chunk size except on the last chunk.
      - id: checksum
        type: u4
        if: flag != 0
        doc: |
          Adler-32 over the compressed bytes, seeded with 0 rather than the
          usual 1. That seed is why it read as none of the obvious candidates.
          Computed at 0x10c6e9c, called from 0x1075728 with r3 = 0, and verified
          against all 37 chunks of the PC 1.05 reference archive (see cxb_archive.ksy's doc block for how to reobtain one).

          The normal decode path does not check it -- the codec is invoked
          without it. An alternative branch guarded by a thread-local at
          0x1078d78 forwards it to a job descriptor, but that variable is in
          .tbss and so zero by default; when it becomes 2, and whether that job
          verifies, is not established.
      - id: len_stored
        type: u4
        if: flag == 0
        doc: The only length a stored chunk carries.
      - id: data
        size: 'flag != 0 ? len_data : len_stored'
        doc: |
          A stored chunk's bytes are the payload verbatim. A compressed one is
          the LZSS above -- NOT LZO2A, whatever the type table calls it -- which
          Kaitai cannot decompress, so it stays opaque here. internal/scimitar
          does it in both directions. Either way the result is an XML document.

          Keep a stored chunk within max_chunk_size: the decode buffer is
          allocated from that value.

enums:
  # The compression byte indexes a four-entry codec table at 0x2351280, built
  # by the initialiser at 0x107e4f8 and indexed with no bounds check. Values of
  # 4 and above read a garbage function pointer.
  compression:
    0: lzo1x_1
    1: lzo1x_999
    2: lzss          # the table calls this LZO2A; it is not LZO
    3: lzx
