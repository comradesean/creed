meta:
  id: rmc_bodies
  title: RMC request and response bodies, per service
  endian: le
  imports:
    - quazal_types

doc: |
  The argument and result layouts for every call this server answers. These are
  the bodies that follow the RMC header described in rmc_message.ksy; the header
  says which protocol and method, and therefore which type below applies.

  Kaitai cannot select among these automatically, because the protocol and
  method live in the enclosing message and a body is only meaningful alongside
  the request that prompted it. Pick the type by hand.

  Where a call returns nothing the type is omitted rather than declared empty.

doc-ref: |
  Layouts confirmed against captured traffic from the retail PlayStation 3
  client. Field *meanings*, and which fields the client actually reads, are in
  ../docs/field-semantics.md.

seq:
  - id: placeholder
    size: 0
    doc: This file is a type library; nothing is parsed from the top level.

types:
  # ---------------------------------------------------------------- 0x0A
  # Authentication

  login_request:
    seq:
      - id: username
        type: quazal_types::qstring

  login_ex_request:
    doc: |
      The custom data names how the player authenticated. On the PlayStation 3
      it is a SonyNPTicket; on PC it is UbiAuthenticationLoginCustomData.
      Neither can be verified by the server.
    seq:
      - id: username
        type: quazal_types::qstring
      - id: custom_data
        type: quazal_types::any_data

  login_response:
    doc: |
      The station URL is the point of this reply: it is how the client
      discovers the secure server it should move to.
    seq:
      - id: result
        type: u4
      - id: principal
        type: u4
      - id: ticket
        type: quazal_types::buffer
      - id: connection_url
        type: quazal_types::qstring
      - id: num_special_protocols
        type: u4
      - id: special_protocols
        size: 1
        repeat: expr
        repeat-expr: num_special_protocols
      - id: special_protocol_url
        type: quazal_types::qstring
      - id: server_build
        type: quazal_types::qstring

  request_ticket_request:
    seq:
      - id: source_principal
        type: u4
      - id: target_principal
        type: u4

  request_ticket_response:
    seq:
      - id: result
        type: u4
      - id: ticket
        type: quazal_types::buffer

  # ---------------------------------------------------------------- 0x0B
  # Secure

  register_ex_request:
    seq:
      - id: urls
        type: quazal_types::station_url_list
      - id: login_data
        type: quazal_types::any_data

  register_response:
    doc: |
      The reported address is the one the server observed, not the one the
      client claimed. A client behind NAT cannot know its own public address.
    seq:
      - id: result
        type: u4
      - id: connection_id
        type: u4
      - id: public_url
        type: quazal_types::qstring

  # ---------------------------------------------------------------- 0x18, 0x71
  # PersistentStore and GameInfo

  get_item_request:
    seq:
      - id: unknown
        type: u4
      - id: name
        type: quazal_types::qstring

  get_item_response:
    doc: The settings archive; see cxb_archive.ksy.
    seq:
      - id: contents
        type: quazal_types::buffer
      - id: success
        type: u1

  get_file_list_request:
    seq:
      - id: min_elements
        type: u4
      - id: max_elements
        type: u4
      - id: name
        type: quazal_types::qstring

  get_file_list_response:
    seq:
      - id: num_files
        type: u4
      - id: files
        type: game_file
        repeat: expr
        repeat-expr: num_files

  game_file:
    seq:
      - id: name
        type: quazal_types::qstring
      - id: size
        type: u4
        doc: Must match what PersistentStore will actually deliver.

  # ---------------------------------------------------------------- 0x1D
  # UbiAccountManagement. GetAccount takes no arguments.

  ubi_account_response:
    doc: |
      The client decodes every field and discards the object. No status test,
      no age check, no parse of the identifier could be found.
    seq:
      - id: account_id
        type: quazal_types::qstring
      - id: username
        type: quazal_types::qstring
      - id: password
        type: quazal_types::qstring
      - id: status
        type: account_status
      - id: email
        type: quazal_types::qstring
      - id: date_of_birth
        type: quazal_types::datetime
      - id: gender
        type: u4
      - id: country_code
        type: quazal_types::qstring
      - id: opt_in
        type: u1
      - id: third_party_opt_in
        type: u1
      - id: first_name
        type: quazal_types::qstring
      - id: last_name
        type: quazal_types::qstring
      - id: preferred_language
        type: quazal_types::qstring
      - id: num_external_accounts
        type: u4
      - id: external_accounts
        type: account_status
        repeat: expr
        repeat-expr: num_external_accounts
      - id: exists
        type: u1

  account_status:
    seq:
      - id: basic
        type: u4
      - id: missing_required_information
        type: u1
      - id: recovering_password
        type: u1
      - id: pending_deactivation
        type: u1

  # ---------------------------------------------------------------- 0x23
  # Privileges. GetPrivileges takes no arguments.

  privileges_response:
    doc: |
      Keyed by identifier, so each entry carries it twice. Identifier 1 permits
      online play; the rest are downloadable content. They are the client's own
      PlayerProgressionManager::KeyIDs enumeration.
    seq:
      - id: num_entries
        type: u4
      - id: entries
        type: privilege
        repeat: expr
        repeat-expr: num_entries

  privilege:
    seq:
      - id: key
        type: u4
      - id: id
        type: u4
      - id: description
        type: quazal_types::qstring

  # ---------------------------------------------------------------- 0x21
  # UbiNews. GetNewsChannel takes no arguments and returns one channel, not a
  # list, so there is no empty answer available.

  news_channel_response:
    seq:
      - id: channel
        type: quazal_types::gathering
      - id: name
        type: quazal_types::qstring
      - id: class_name
        type: quazal_types::qstring
        doc: The client may construct the object from this, so it must be exact.
      - id: locale
        type: quazal_types::qstring
      - id: subscribable
        type: u1

  # ---------------------------------------------------------------- 0x53
  # SonyNP, console only.

  lookup_np_ids_request:
    seq:
      - id: principals
        type: quazal_types::u4_list

  lookup_np_ids_response:
    doc: |
      Omitting a principal is not an error: the client inserts a zeroed
      identity on a miss.
    seq:
      - id: num_entries
        type: u4
      - id: entries
        type: np_id_entry
        repeat: expr
        repeat-expr: num_entries

  np_id_entry:
    seq:
      - id: principal
        type: u4
      - id: identity
        type: quazal_types::qbuffer
        doc: |
          A 36-byte SceNpId. The client copies nine words from it and never
          consults the length, so a shorter buffer is read past.

  sce_np_id:
    doc: The contents of that buffer.
    seq:
      - id: name
        size: 16
        type: str
        encoding: ISO-8859-1
      - id: terminator
        size: 1
      - id: padding
        size: 3
      - id: opt
        size: 8
      - id: reserved
        size: 8

  # ---------------------------------------------------------------- 0x6C
  # HermesPlayerStats

  read_player_stats_request:
    seq:
      - id: num_queries
        type: u4
      - id: queries
        type: stat_query
        repeat: expr
        repeat-expr: num_queries
      - id: players
        type: quazal_types::string_list

  stat_query:
    seq:
      - id: statistic
        type: u4
      - id: parts
        type: quazal_types::u4_list

  read_player_stats_response:
    doc: |
      The reply must mirror the shape of the request: one container per player,
      one entry per query, one value group per requested part. Fewer leaves the
      client reading past the end of what it was given.
    seq:
      - id: num_containers
        type: u4
      - id: containers
        type: stat_container
        repeat: expr
        repeat-expr: num_containers

  stat_container:
    seq:
      - id: principal
        type: u4
        doc: |
          The subject's principal identifier, not an opaque tag. The client
          collects every non-zero one and asks SonyNP to resolve it, so zero
          suppresses that lookup.
      - id: player_name
        type: quazal_types::qstring
      - id: num_statistics
        type: u4
      - id: statistics
        type: stat_entry
        repeat: expr
        repeat-expr: num_statistics

  stat_entry:
    seq:
      - id: statistic
        type: u4
      - id: unknown1
        type: u4
      - id: unknown2
        type: u4
      - id: num_parts
        type: u4
      - id: parts
        type: stat_part
        repeat: expr
        repeat-expr: num_parts
      - id: updated
        type: quazal_types::datetime

  stat_part:
    doc: |
      The 28 part identifiers are not established. No statistic label exists
      anywhere in the game binary; they live in the settings archive.
    seq:
      - id: part
        type: u1
      - id: value
        type: stat_value
      - id: value_type
        type: u1
        enum: variant_type
      - id: value2
        type: stat_value
      - id: value3
        type: stat_value

  stat_value:
    doc: |
      A variant. Which field is read depends on the type tag that follows it,
      so tagging a value as a 32-bit integer makes the wider fields inert.
    seq:
      - id: int32
        type: u4
      - id: int64
        type: u8
      - id: double_bits
        type: u8
      - id: text
        type: quazal_types::qstring
      - id: type_tag
        type: u1
        enum: variant_type

  # ---------------------------------------------------------------- 0x72
  # ContactsExtensions

  contact_sessions_request:
    seq:
      - id: session_type
        type: u4
      - id: names
        type: quazal_types::string_list

  contact_sessions_response:
    doc: |
      Only contacts actually in a session appear, so a reply shorter than the
      request is expected rather than an error.
    seq:
      - id: num_entries
        type: u4
      - id: entries
        type: contact_session
        repeat: expr
        repeat-expr: num_entries

  contact_session:
    seq:
      - id: name
        type: quazal_types::qstring
      - id: principal
        type: u4
      - id: unknown1
        type: u1
      - id: unknown2
        type: u1
      - id: session
        type: session_search_result

  session_search_result:
    seq:
      - id: key
        type: quazal_types::session_key
      - id: host_principal
        type: u4
      - id: urls
        type: quazal_types::string_list
      - id: num_properties
        type: u4
      - id: properties
        type: quazal_types::session_property
        repeat: expr
        repeat-expr: num_properties

  # ---------------------------------------------------------------- 0x2A
  # GameSession

  create_session_request:
    seq:
      - id: type_id
        type: u4
      - id: num_properties
        type: u4
      - id: properties
        type: quazal_types::session_property
        repeat: expr
        repeat-expr: num_properties

  create_session_response:
    seq:
      - id: key
        type: quazal_types::session_key

  update_session_request:
    seq:
      - id: key
        type: quazal_types::session_key
      - id: num_properties
        type: u4
      - id: properties
        type: quazal_types::session_property
        repeat: expr
        repeat-expr: num_properties

  add_participants_request:
    doc: |
      The host calls this immediately after creating a session, to place itself
      in it, so it must not also be added during creation.
    seq:
      - id: key
        type: quazal_types::session_key
      - id: public_participants
        type: quazal_types::u4_list
      - id: private_participants
        type: quazal_types::u4_list

  register_urls_request:
    doc: |
      Carries no session key. The addresses belong to whichever session the
      caller hosts, and this is the last thing the server does before two peers
      talk to each other directly.
    seq:
      - id: urls
        type: quazal_types::station_url_list

  leave_session_request:
    seq:
      - id: key
        type: quazal_types::session_key

enums:
  variant_type:
    0: empty
    1: int32
    2: int64
    3: double
    4: double_alt
    5: string
