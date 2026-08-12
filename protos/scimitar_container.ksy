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
          One on every chunk of the reference archive. Whether zero selects a
          stored payload was never confirmed, and it matters: no
          implementation of LZO2A exists in Go, so a stored form would be the
          only way to write these.
      - id: len_compressed
        type: u4
      - id: len_uncompressed
        type: u4
        doc: Equal to the maximum chunk size except on the last chunk.
      - id: checksum
        type: u4
        doc: |
          Not CRC-32, not Adler-32, and not a byte sum of either form of the
          data. Whether the client verifies it is unknown.
      - id: data
        size: len_compressed
        doc: |
          Kaitai cannot decompress LZO2A, so this stays opaque. The result is
          an XML document.

enums:
  compression:
    0: none
    2: lzo2a
