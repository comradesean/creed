meta:
  id: npticket
  title: PlayStation Network ticket, as Quazal wraps it
  file-extension: npticket
  endian: le

doc: |
  The ticket the PS3 client presents when it registers with the secure server,
  as the argument to Secure.RegisterEx.

  Two formats are nested. The outer wrapper is Quazal's SonyNPTicket structure
  and is little endian; the ticket inside is Sony's and is big endian.

  The ticket carries the player's real network identity, which is more
  trustworthy than the account name sent at login, though under RPCS3 it is
  issued by RPCN rather than by Sony and so proves nothing: anyone can mint one.

seq:
  - id: len_structure
    type: u4
    doc: Covers everything after this field.
  - id: len_ticket
    type: u4
    doc: |
      m_uiTicketSize in the client's own embedded DDL tree for SonyNPTicket
      (Client/SonyNP/SonyNPTicketDDL.cpp, present in both EBOOT.elf and
      mp_scimitar_fin.elf: docs/ddl/EBOOT.ddl.md:826-833,
      docs/ddl/mp_scimitar_fin.ddl.md:577-584). The type has exactly two DDL
      fields, uint32 m_uiTicketSize then qBuffer m_oBuffer -- so this field
      and len_buffer below are not redundant by accident, they are two
      independently-declared lengths: this one a plain uint32 the DDL names
      as the ticket size, the other qBuffer's own u16 wire-length prefix.
  - id: len_buffer
    type: u2
    doc: |
      qBuffer's own length prefix (m_oBuffer in the DDL tree above), distinct
      from the DDL-declared m_uiTicketSize/len_ticket field it follows.
  - id: ticket
    type: ticket_body
    size: len_buffer

types:
  ticket_body:
    doc: Sony's format is big endian, unlike the Quazal wrapper around it.
    meta:
      endian: be
    seq:
      - id: version
        type: u4
        doc: 0x21010000 is the 2.1 format, which this title uses.
      - id: len_body
        type: u4
      - id: sections
        type: field
        repeat: eos

  field:
    doc: |
      A tag-length-value entry. Sections nest further entries; everything else
      is a leaf whose interpretation follows from its type.
    seq:
      - id: field_type
        type: u2
        enum: field_type
      - id: len_data
        type: u2
      - id: data
        size: len_data
        type:
          switch-on: is_section
          cases:
            true: section
    instances:
      is_section:
        value: >-
          field_type == field_type::section_body
          or field_type == field_type::section_footer

  section:
    seq:
      - id: fields
        type: field
        repeat: eos

enums:
  field_type:
    0x0000: empty
    0x0001: uint32
    0x0002: uint64
    0x0004: string
    0x0007: timestamp
    0x0008: binary
    0x3000: section_body
    0x3002: section_footer

doc-ref: |
  The body section's entries are positional rather than tagged, so their order
  is the specification:

    0  binary     serial
    1  uint32     issuer identifier
    2  timestamp  issued at, milliseconds since the epoch
    3  timestamp  expires at, typically fifteen minutes later
    4  uint64     numeric account identifier; unlike the online ID this never
                  changes, so it is the right key for an account
    5  string     online ID, the visible player name
    6  binary     region, for example "br"
    7  string     domain, for example "un"
    8  binary     service ID, for example "UP0001-BLUS30537_00"
    9  uint32     status; zero for a healthy account

  The footer section holds the issuer name, "np" on a retail console and "RPCN"
  under RPCS3, followed by the signature.

  Strings are fixed width and padded with NULs, so the padding must be trimmed.

  None of these ten positional body fields (serial, issuer, issued-at, region,
  domain, service ID) has a consumer in the client's own code, and that is now
  a checked negative finding rather than an unsearched one: the client's DDL
  tree for SonyNPTicket (Client/SonyNP/SonyNPTicketDDL.cpp, both EBOOT.elf and
  mp_scimitar_fin.elf) declares the whole ticket as a plain qBuffer -- opaque
  bytes, no nested DDL type -- so the client has no reflection-based reader for
  this TLV body at all, and a string search of both binaries for the ticket's
  section markers (0x3000/0x3002) or any per-field parsing turns up nothing.
  The ticket is Sony's own format, produced by the PS3 system software before
  the game ever sees it and forwarded verbatim; the game does not decode it,
  which is exactly what the DDL tree says. A field-by-field purpose for the
  body would have to come from Sony's NP ticket documentation (outside this
  project's sources) or a live capture that correlates a field's value with an
  observed server-side effect -- not from more reading of this game's binary.
