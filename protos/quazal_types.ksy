meta:
  id: quazal_types
  title: Quazal primitive wire types
  endian: le

doc: |
  The primitives every RMC message is built from. Imported by the per-service
  descriptions rather than parsed on its own.

  All little endian, including on the PlayStation 3. Strings are single-byte
  characters, effectively Latin-1 rather than UTF-8.

types:
  # A length-prefixed string. The length counts the terminating NUL, so an
  # empty string is a length of one followed by that NUL.
  qstring:
    seq:
      - id: len_value
        type: u2
      - id: value
        size: len_value - 1
        type: str
        encoding: ISO-8859-1
      - id: terminator
        contents: [0]

  # A byte buffer with a 32-bit length.
  buffer:
    seq:
      - id: len_data
        type: u4
      - id: data
        size: len_data

  # A byte buffer with a 16-bit length. Used where the payload is known to be
  # small, such as a PlayStation Network identity.
  qbuffer:
    seq:
      - id: len_data
        type: u2
      - id: data
        size: len_data

  # A list of 32-bit values, which is how principal identifiers travel.
  u4_list:
    seq:
      - id: num_entries
        type: u4
      - id: entries
        type: u4
        repeat: expr
        repeat-expr: num_entries

  string_list:
    seq:
      - id: num_entries
        type: u4
      - id: entries
        type: qstring
        repeat: expr
        repeat-expr: num_entries

  # A date, bit-packed rather than an offset from an epoch.
  datetime:
    seq:
      - id: packed
        type: u8
    instances:
      second: { value: 'packed & 0x3f' }
      minute: { value: '(packed >> 6) & 0x3f' }
      hour:   { value: '(packed >> 12) & 0x1f' }
      day:    { value: '(packed >> 17) & 0x1f' }
      month:  { value: '(packed >> 22) & 0x0f' }
      year:   { value: 'packed >> 26' }

  # Quazal's tagged union: a class name and the encoded object. The contents
  # depend entirely on the class, so they stay opaque here.
  #
  # On the PlayStation 3 the login credentials arrive as one of these, with a
  # class name of "SonyNPTicket"; see npticket.ksy for what is inside.
  any_data:
    seq:
      - id: class_name
        type: qstring
      - id: contents
        type: buffer

  # An address, carried as a string of the form
  #   prudps:/address=1.2.3.4;port=21031;sid=15;stream=3;type=3
  # A scheme, then ":/", then semicolon-separated key=value pairs.
  #
  # What it is FOR: this is how one peer learns where to send packets to
  # another. Everything in it is consumed by the sender, so a key that is
  # wrong or missing fails as silence rather than as an error.
  #
  #   address, port  the destination.
  #   sid            the low nibble of the virtual port byte.
  #   stream         the high nibble. REQUIRED. Omitting it yields stream 0,
  #                  which is "unused" and not a transport. See prudp_packet.
  #   type           a bitfield of how the address may be used. 3 is public
  #                  plus behind-NAT, and is correct on the address the server
  #                  observed -- this was briefly recorded as a defect and is
  #                  not one.
  #
  # Unrecognised keys must survive a round trip: a peer's address is
  # republished to other peers verbatim. For the same reason a server should
  # correct the address and port of the URL the client sent rather than build
  # a fresh one, which would silently substitute its own scheme, sid and
  # stream for the client's.
  station_url:
    seq:
      - id: url
        type: qstring

  station_url_list:
    seq:
      - id: num_entries
        type: u4
      - id: entries
        type: station_url
        repeat: expr
        repeat-expr: num_entries

  # Quazal's base type for anything players congregate around: a news channel,
  # a chat room, or a game session.
  gathering:
    seq:
      - id: id
        type: u4
      - id: owner_principal
        type: u4
      - id: host_principal
        type: u4
      - id: min_participants
        type: u2
      - id: max_participants
        type: u2
      - id: participation_policy
        type: u4
        enum: participation_policy
      # The layout of this structure is established -- decoder 0x13d79a0, with
      # its exact mirror encoder at 0x13d7af0. The four fields below are not.
      # Nothing in the binary tests any of them, and no participation policy
      # enum exists in the executable at all, so the names in that enum are the
      # reference server's and cannot be corroborated here. Two values are at
      # least what the client itself writes: SetDefaults at 0x13d7774 stores
      # policy 1, and NewsChannel::Reset at 0x13e6e8c overrides it to 9 and
      # sets flags bit 0.
      - id: policy_argument
        type: u4
      - id: flags
        type: u4
      - id: state
        type: u4
      - id: description
        type: qstring

  # One numbered property of a session. Sessions carry no named fields; these
  # identifiers are the whole vocabulary of matchmaking.
  session_property:
    seq:
      - id: id
        type: u4
        enum: session_attribute
        doc: |
          Identifier 0 is reserved and must never appear on a session. The
          client writes it into its search parameters and then lifts it out at
          0x13b607c into the request header, where it becomes the second word
          of a SearchSessions call; it refuses to search while that word is
          still zero.
      - id: value
        type: u4
        doc: |
          Levels are bands, not levels. Identifiers 0x66, 0x69 and 0x6a carry an
          index into the table at 0x20d1520: band 0 is levels 0-5, 1 is 6-10,
          2 is 11-20, 3 is 21-40, 4 is 41-50, 5 is 51-1000, and 6 is above every
          range. A search with no level restriction emits the span 0 to 6, so
          those are the values a session must carry when the client omits them.
          A plausible-looking level range such as 1 to 50 would match nothing.

  session_key:
    seq:
      - id: type_id
        type: u4
      - id: session_id
        type: u4

enums:
  participation_policy:
    1: open
    2: group
    3: on_invitation
    4: password_protected
    5: capability_based
    9: news_channel_default

  # The client's own vocabulary, recovered by enumerating every call site of
  # its addAttribute helper at 0x15bd208 and reading back the identifier each
  # one passes. Three identifiers previously listed here -- 7 "is private",
  # 0x62 "current slots" and 0x72 "NAT type" -- appear at no write site and in
  # no read loop. They came from the PC community server. 0x72 is almost
  # certainly ContactsExtensions' protocol id misread as an attribute.
  #
  # There is no privacy flag. Privacy is the slot split: a private session puts
  # its capacity in the private pool and leaves the public one at zero. The
  # client's writer has PUBLIC, RANKED and PRIVATE branches differing only in
  # whether the count goes to identifier 3 or 4.
  session_attribute:
    0: query_mode
    3: max_public_slots
    4: max_private_slots
    5: current_public_slots
    6: current_private_slots
    0x32: free_public_slots
    0x33: free_private_slots
    # Named settings_archive_checksum here on the theory that it kept peers on
    # mismatched rulesets apart. It does not. The value is read straight out of
    # the caller's session configuration at +0x54 and none of the archive
    # trailer-getter's call sites ever writes that field, so it is an opaque
    # u32 chosen by whoever creates the session. Echo what the client sent.
    0x64: opaque_caller_value
    0x65: map

    0x66: level_band
    0x67: unnamed_0x67
    0x68: country_index
    0x69: level_band_minimum
    0x6a: level_band_maximum
    0x6b: constant_one
    0x6c: game_mode
    0x6d: required_free_slots
    0x6e: session_type
    0x6f: hermes_boolean
    0x70: unnamed_0x70
