meta:
  id: rmc_message
  title: Quazal RMC message (Assassin's Creed Brotherhood, PS3)
  file-extension: rmc
  endian: le

doc: |
  RMC is Quazal's remote method call layer. One message sits inside the
  decrypted payload of a PRUDP DATA packet, or spans several of them when it is
  longer than 963 bytes.

  The call ID lets the client match a response to the request that produced it.
  A response repeats the method ID with bit 15 set, which is what distinguishes
  a method's response from its request.

seq:
  - id: len_body
    type: u4
    doc: Length of everything that follows.
  - id: body
    type: message_body
    size: len_body

types:
  message_body:
    seq:
      - id: protocol_byte
        type: u1
        doc: |
          Bit 7 is set on requests. The low seven bits are the protocol, or
          0x7F meaning a 16-bit protocol identifier follows.

      - id: protocol_extended
        type: u2
        if: is_extended
        doc: Present only when the low seven bits are the 0x7F escape.

      - id: request
        type: request_header
        if: is_request

      - id: response
        type: response_header
        if: not is_request

      - id: parameters
        size-eos: true
        doc: |
          Arguments for a request, results for a successful response, nothing
          for a failed one. The layout depends on the protocol and method; see
          the per-protocol files and docs/ddl for the definitions recovered
          from the game binaries.

    instances:
      is_request:
        value: '(protocol_byte & 0x80) != 0'
      is_extended:
        value: '(protocol_byte & 0x7f) == 0x7f'
      protocol:
        value: 'is_extended ? protocol_extended : (protocol_byte & 0x7f)'
        enum: protocol

  request_header:
    seq:
      - id: call_id
        type: u4
      - id: method_id
        type: u4

  response_header:
    seq:
      - id: success
        type: u1
      - id: ok
        type: response_ok
        if: success != 0
      - id: error
        type: response_error
        if: success == 0

  response_ok:
    seq:
      - id: call_id
        type: u4
      - id: method_id_with_flag
        type: u4
    instances:
      method_id:
        value: 'method_id_with_flag & 0x7fff'
        doc: Bit 15 marks this as a response and is not part of the method ID.

  response_error:
    doc: |
      A failed response carries no results. The call ID is still required, or
      the client cannot fail the pending call and waits for its timeout.
    seq:
      - id: error_code
        type: u4
        enum: result_code
      - id: call_id
        type: u4

enums:
  # Every identifier this build has a name for. They are NOT all callable:
  # docs/protocol-inventory.md sorts them into 29 that the client actually
  # registers, 8 whose class and DDL header are compiled in but which no site
  # ever registers (Health, Monitoring, MatchMaking, Messaging, MessageDelivery,
  # NewsAdmin, LocalizationAdmin, GameSessionAdmin -- implementing one is dead
  # code, not a gap), and 2 that are absent from all four binaries entirely
  # (MatchMakingExt 0x32, ShopRenting 0x7A, both inherited from ref/acb-rdv's
  # enum, which described a different title's build).
  #
  # 0x77 is not in this list. ref/acb-rdv puts AC2RomeLeaderboard there; this
  # build registers it at 0x73, read off EBOOT.elf's own registration site, and
  # nothing anywhere registers 119. That enum was the only source the whole
  # Hermes range ever had, so treat the rest of it as unverified until each one
  # is read out of a binary the same way.
  #
  # 0x76 exists only in the 01.05 title update, and 0x65, 0x6F, 0x73, 0x78 and
  # 0x79 are registered by the single-player executable rather than the
  # multiplayer one.
  protocol:
    0x01: remote_log_device
    0x03: nat_traversal_relay
    0x0a: authentication
    0x0b: secure
    0x0e: global_notification_event
    0x12: health
    0x13: monitoring
    0x14: friends
    0x15: match_making
    0x17: messaging
    0x18: persistent_store
    0x19: account_management
    0x1b: message_delivery
    0x1d: ubi_account_management
    0x1f: news
    0x20: news_admin
    0x21: ubi_news
    0x23: privileges
    0x24: tracking
    0x27: localization
    0x28: localization_admin
    0x2a: game_session
    0x2b: game_session_admin
    0x32: match_making_ext
    0x53: sony_np
    0x65: single_player_stats
    0x6c: hermes_player_stats
    0x6d: rich_presence
    0x6e: clans
    0x6f: tracking_ext
    0x70: meta_session
    0x71: game_info
    0x72: contacts_extensions
    0x73: ac2_rome_leaderboard
    0x74: hermes_achievements
    0x75: social_networks
    0x76: virgin
    0x78: uplay_win
    0x79: acb_proxy_game_profile
    0x7a: shop_renting

  # Failures set the high bit; bits 16-30 identify the facility and the low 16
  # are its own code. Success is a specific non-zero value rather than zero.
  #
  # Two of these are special on the Uplay link app's connection, and the
  # difference is the opposite of what it looks like. The online services object
  # registers 0x80030064 and 0x80030065 into a tolerated-error list during
  # Connect, and a *tolerated* error is reported to the caller as **success** --
  # the message is shown and the screen advances behind it. An error not on that
  # list fails the operation properly and leaves the screen where it was.
  #
  # So 0x80090004 is what refuses a sign-in. It renders the same sentence as the
  # tolerated pair -- "The Ubisoft account you entered does not exist" -- and
  # stops. Facility 9's identity is not established; three of its codes are
  # mapped by the overlay's own error formatter at 0x13BC8C.
  result_code:
    0x00010001: core_success
    0x80010009: core_access_denied
    0x80030063: rendezvous_not_authenticated
    0x80030064: rendezvous_invalid_username
    0x80030065: rendezvous_invalid_password
    0x80090004: ubi_account_not_found
    0x80120003: game_session_invalid_session_key
    0x80120006: game_session_no_public_slot_left
    0x80120007: game_session_no_private_slot_left
    0x8012000a: game_session_not_a_participant
