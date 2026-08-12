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
  - id: len_buffer
    type: u2
    doc: |
      Named separately from the ticket size above, which is a distinct field.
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
