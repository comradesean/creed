meta:
  id: cxb_archive
  title: Assassin's Creed Brotherhood game settings archive
  file-extension: cxb
  endian: le

doc: |
  The multiplayer configuration the client downloads before the lobby opens,
  over PersistentStore.GetItem after looking its name up through
  GameInfo.GetFileListOnGameStorage.

  The name encodes the client's network replication schema version, built from
  the format string `gamesettings_C%d_D%d_S%d.cxb` in netproxyclass.cpp, so it
  differs per build:

    PS3 BLUS30537 v1.0   gamesettings_C50049_D50041_S6155.cxb
    PC v1.05             gamesettings_c1380_d873_s6285.cxb

  The archive is a directory followed by the blocks it describes, concatenated
  in the same order. There is no element count: the directory ends at the first
  record whose SIZE field is an empty string. The client's parser at 0x46e064
  walks records taking strlen of the size and stops when it is zero.

  That is not the same as "the first name that is not a name", which is what
  this file used to say -- a block recording a size of "0" would not terminate
  the directory.

  The trailer's identifier is a CRC-32 of the entire file with its own
  thirty-two bytes zeroed, and the client verifies it: it zeroes them in place
  at 0x46e768, hashes the whole archive at 0x46e7f4, and rejects the file at
  0x46e7fc on a mismatch, so the settings never load. Any archive built by hand
  has to recompute it. The check is skipped only when the field's first byte is
  NUL or the parsed value is zero.

  Each block is a scimitar_container wrapping an XML document that describes one
  replication class and its members.

  What the archive is FOR: it is the multiplayer ruleset and content
  catalogue. The executable holds no game modes, no maps, no ability tuning,
  no XP curve and no scoring table -- all of it arrives here, so a client that
  does not load this archive has zero modes and zero maps. That is why the
  size advertised in GameInfo's file list (see rmc_bodies.ksy) and the trailer
  CRC below are both hard failures rather than warnings.

doc-ref: |
  Verified by parsing the reference archive and rebuilding it byte for byte:
  28 blocks totalling 57324 bytes in a 58484-byte file, whose trailer
  identifier 781866825 is the CRC-32 of itself with bytes 0x460..0x47f zeroed.

  That reference is the PC 1.05 archive, not shipped at a fixed path in this repo -- point
  ACB_CXB_REFERENCE (see internal/settings/reference_test.go) at a copy, such as the one already in
  ref/acb-rdv, to re-verify. The archive this server now builds is
  a 1.0-native one of 18 blocks (five modes with their parameter blocks, plus
  eight managers) assembled from runtime/assets/gamesettings; the 1.05-only documents
  are parked under TODO/1.05. Both are the same format.

seq:
  - id: directory
    type: directory

types:
  directory:
    doc: |
      Kaitai cannot express "read records until one stops looking like a
      record", so the terminating condition is written as a repeat-until on the
      entry's own view of whether it is the trailer.
    seq:
      - id: entries
        type: entry
        repeat: until
        repeat-until: _.is_trailer

  entry:
    seq:
      - id: name_raw
        size: 32
        doc: NUL-padded ASCII.
      - id: size_raw
        size: 8
        doc: |
          NUL-padded ASCII decimal on a real entry, and EMPTY on the trailer --
          which is what ends the directory.

          The trailer's eight bytes are never interpreted; the client derives
          where the blocks start arithmetically. They are still covered by the
          trailer CRC, because only the thirty-two identifier bytes are zeroed
          before hashing, so they must be present and reproduced exactly. They
          are zero in the PC 1.05 reference archive (see the cxb_archive.ksy doc block for how to reobtain one).
    instances:
      name:
        value: 'name_raw.to_s("ASCII")'
      is_trailer:
        value: 'size_raw[0] == 0'
        doc: |
          An empty size field, which is the client's own terminating condition
          at 0x46e064. The trailer also happens to carry a decimal identifier
          where a name would be, but that is not what stops the walk.
      trailer_id:
        value: 'name_raw.to_s("ASCII")'
        if: is_trailer
        doc: |
          The CRC-32 described at the top of this file, in decimal.

  block:
    doc: |
      One settings block. Not reachable by parsing from the top level, because
      the blocks follow the whole directory rather than each entry, and their
      offsets depend on the sum of every preceding size. Reaching them requires
      the directory to have been read first, which is done in code.
    seq:
      - id: container
        type: scimitar_container

  scimitar_container:
    doc: |
      The compressed container each block is wrapped in. See
      scimitar_container.ksy for the full description; it is repeated here so
      this file can stand alone.
    seq:
      - id: uncompressed_size
        type: u4
      - id: magic
        contents: [0x33, 0xaa, 0xfb, 0x57, 0x99, 0xfa, 0x04, 0x10]
      - id: version
        type: u2
      - id: compression
        type: u1
        enum: compression
      - id: max_chunk_size
        type: u4
      - id: chunks
        type: chunk
        repeat: eos

  chunk:
    doc: |
      A chunk header is thirteen bytes when compressed and FIVE when stored.
      ReadChunkHeader at 0x1074cf4 branches on the leading byte and, for a
      stored chunk, reads a single size and synthesises the rest. Writing the
      long header for a stored chunk desynchronises the parser immediately.
    seq:
      - id: flag
        type: u1
        doc: Zero selects a stored payload; non-zero means compressed.
      - id: len_data
        type: u4
        if: flag != 0
      - id: len_expanded
        type: u4
        if: flag != 0
        doc: The maximum chunk size except on the last chunk.
      - id: checksum
        type: u4
        if: flag != 0
        doc: |
          Adler-32 over the compressed bytes, seeded with 0 rather than the
          usual 1. Computed at 0x10c6e9c, called from 0x1075728 with r3 = 0,
          and verified against all 37 chunks of the PC 1.05 reference archive (see the cxb_archive.ksy doc block).

          Recorded here for a long time as "not CRC-32, not Adler-32, and not a
          byte sum": the unusual seed is why none of the obvious candidates
          matched. The normal decode path does not check it.
      - id: len_stored
        type: u4
        if: flag == 0
        doc: The only length a stored chunk carries.
      - id: data
        size: 'flag != 0 ? len_data : len_stored'
        doc: |
          Kaitai still cannot decompress this, but Go can: internal/scimitar
          implements the codec in both directions and reproduces the PC 1.05
          reference archive byte for byte. Note the engine's own type table names codec 2
          LZO2A and that name is wrong -- the routine at 0x10c6b48 is an LZSS.

enums:
  # Full table and the addresses behind it are in scimitar_container.ksy.
  compression:
    0: lzo1x_1
    1: lzo1x_999
    2: lzss          # the engine's type table calls this LZO2A; it is not LZO
    3: lzx
