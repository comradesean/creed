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
  record whose name is not a name, which in practice is the trailer, whose name
  field holds a decimal number.

  Each block is a scimitar_container wrapping an XML document that describes one
  replication class and its members.

doc-ref: |
  Verified by parsing the reference archive and rebuilding it byte for byte:
  28 blocks totalling 57324 bytes in a 58484-byte file.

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
          NUL-padded ASCII decimal on a real entry. On the trailer these eight
          bytes are something else and are zero in the reference archive.
    instances:
      name:
        value: 'name_raw.to_s("ASCII")'
      is_trailer:
        value: 'name_raw[0] == 0 or (name_raw[0] >= 0x30 and name_raw[0] <= 0x39)'
        doc: |
          The trailer gives itself away by having a numeric name. A real block
          name never begins with a digit.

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
    seq:
      - id: flag
        type: u1
        doc: |
          One on every chunk of the reference archive. Whether zero selects a
          stored payload is untested.
      - id: len_compressed
        type: u4
      - id: len_uncompressed
        type: u4
        doc: The maximum chunk size except on the last chunk.
      - id: checksum
        type: u4
        doc: |
          Not CRC-32, not Adler-32, and not a byte sum of either form of the
          data. Whether the client verifies it is unknown.
      - id: data
        size: len_compressed
        doc: |
          LZO2A compressed. Kaitai cannot decompress this, and neither can Go:
          no implementation exists in either.

enums:
  compression:
    0: none
    2: lzo2a
