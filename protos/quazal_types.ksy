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
  #   prudps:/address=1.2.3.4;port=21031;sid=15;type=3
  # A scheme, then ":/", then semicolon-separated key=value pairs.
  #
  # Unrecognised keys must survive a round trip: a peer's address is
  # republished to other peers verbatim.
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
      - id: value
        type: u4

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

  session_attribute:
    3: max_public_slots
    7: is_private
    0x62: current_slots
    0x64: settings_archive_checksum
    0x65: map
    0x69: level_minimum
    0x6a: level_maximum
    0x6c: game_mode
    0x6e: session_type
    0x72: nat_type
