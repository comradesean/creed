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
      - id: unknown_policy_argument
        type: u4
      - id: unknown_flags
        type: u4
      - id: unknown_state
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

          0x69 and 0x6a are BOUNDS, not values. They appear in every search and
          on no session; the matching rule is
          session[0x66] within [criteria[0x69], criteria[0x6a]].

          0x6d is a comparison against free slots rather than an equality, and
          appears only when query mode is 2.

          A MISSING ATTRIBUTE IS NOT A DEFAULT. Every miss in the result readers
          compiles to `li r3,0 / addi r3,r3,8 / bl 0x1397544`, and that getter
          dereferences absolute address 8. So every identifier the reader at
          0x11afd0 looks for -- 5, 0x32, 0x65, 0x66, 0x67, 0x6b, 0x6c, 0x6e --
          must be present on every session we return from a search.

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
  #
  # THIS IS NOT ONE LIST. The client builds four different containers through
  # 0x15bd208, identified by the allocation tag each passes, and they are not
  # interchangeable:
  #
  #   0x14e2xx-0x14e800  TaskRDV2_CreateSession -- what goes ON a session
  #                      we host: 3 or 4, 0x6c, 0x6b, 0x6e, 0x67, 0x70, 0x65,
  #                      0x66, 0x68, 0x64
  #   0x14d000-0x14d4a0  TaskRDV2_SearchSession -- the SEARCH CRITERIA:
  #                      0, 0x6c, 0x6b, 0x6e, 0x64, 0x68, 0x67, 0x69, 0x6a,
  #                      0x70, and 0x6d only in query mode 2
  #   0x14b580-0x14b884  session-info update, mid-session republish
  #   0x13aa0f4          session-description assembly; copies the caller's
  #                      list verbatim, derives 0x32/0x33, appends 0x6f
  #
  # The session set and the search set are ALMOST DISJOINT, which is the trap:
  # a session must satisfy every attribute in the search container, and the
  # level filter crosses between them (0x69/0x6a bound the session's 0x66).
  #
  # The search relaxes through strictness levels loaded at 0x14d030. Level 4
  # emits 0x67 and pins the band to the searcher's own; level 3 widens the band
  # by a delta; levels 1-2 open it to 0-6; level 0 also drops the country.
  session_attribute:
    # It is COMPUTED, not a fixed enum, and the values differ by build.
    #
    # 01.05 (the build that runs): `base + 2 * SearchStrategy`, where base is 1
    # before the client has a session and 2 once it does, and SearchStrategy is
    # a `<GameMode>` attribute THIS SERVER SERVES. Serving 1 on every mode but
    # vip, the wire reads 3 before a session and 4 after. The disc build has no
    # SearchStrategy term and sends a bare 1 or 2.
    #
    # An earlier revision of this comment read "Values 1 or 2 rather than
    # anything arbitrary. 2 is the private/group path and is the only mode that
    # also emits 0x6d." All three claims are wrong: the values are 3 and 4 on
    # this build, 2 marks in-session rather than private/group, and a private
    # session never searches at all. See docs/play-now-lifecycle.md section 3.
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

    # DELIBERATELY UNNAMED. Characterised, not identified. Both writers take it
    # live from a global gameplay registry -- 0xc81010 returns the singleton at
    # 0x2346b30, and 0xc875c0 walks its 0x38-stride array, takes the first
    # entry whose handle at +0x18 is live, and returns that object's +0xc. A
    # sibling accessor 0xc87500 reads the handle at +0x1c instead, so entries
    # reference a pair.
    #
    # **This is the language filter.** Established 2026-08-25 from the rung
    # descriptors the client builds out of the settings archive: each rung
    # carries a `Language` flag at byte +1, and that flag is exactly what gates
    # emitting this attribute (0x15e7bc). The archive's own attribute name is
    # the identification -- see docs/play-now-lifecycle.md, "Where the plan
    # comes from".
    #
    # It has never been seen on a search this project captured, because every
    # <step> in the served archive sets Language="false". It IS emitted on the
    # session a host creates (value 1 observed), so a language-filtering rung
    # would have something to match against.
    #
    # **The value is the PS3 system language id** -- the `CELL_SYSUTIL_LANG_*`
    # space: 0 Japanese, 1 English (US), 2 French, 3 Spanish, 4 German,
    # 5 Italian, and so on. Proven on 2026-08-25 by changing the emulator's
    # system language from English to French and creating a session: the
    # attribute went from 1 to 2, while country (0x68) stayed 17 = "us", so
    # nothing else moved with it. 131 earlier CreateSession calls, all from
    # English consoles, had all read 1.
    #
    # Note that this is a plain id, not a table index like 0x68 -- there is no
    # language table in the executable to read it against, which is why it
    # resisted static identification. It comes from field +0xc of the first
    # live entry in a registry hung off the manager singleton at 0x23AAEB0,
    # reached by 0xcc14ec; a sibling, 0xcc1428, reads the second handle of the
    # same 0x38-byte pair. That class has no allocation tag and no vtable type
    # name, so the id space could only be established by experiment.
    #
    # Its ROLE was established earlier and still holds: a quality-of-match axis
    # beside country and level band, emitted only on the strictest search pass
    # and the first criterion dropped as the search relaxes. The reader at
    # 0x11b490 keeps it on the session summary at +0xb8, so it is retained for
    # match setup rather than merely displayed.
    0x67: language

    # An index into the 111-pointer table at 0x21aa12c ([0] is the empty string;
    # 110 countries): entries [1..110] are ISO-3166 codes, matched by string
    # compare at 0x14d238. Index 0 means no match was found.
    0x68: country_index

    # The level window this search will accept, in bands (six bands, 0-5, from
    # the thresholds at 0x2132DBC: 0-5, 6-10, 11-20, 21-40, 41-50, 51-1000).
    #
    # Both bounds come from the rung the search is on. Each rung is a <step>
    # element of the <SearchParams> block the settings archive carries, and a
    # step either bands or does not:
    #
    #   Level="true"   -> minimum = own band - LevelRangeMinus
    #                     maximum = own band + LevelRangePlus
    #   Level="false"  -> minimum = 0, maximum = 6, both hardcoded
    #
    # A maximum of 6 is therefore "no upper limit" rather than a real band --
    # it is one past the last. The served archive's four steps produce, for a
    # band-4 player, 4/4 then 5/5 (LevelRangeMinus="-1", LevelRangePlus="+1",
    # so the band ABOVE, exactly) then 0/6 twice.
    #
    # These are the SEARCHER's bands, not the session's; a host publishes its
    # own band as 0x66. See docs/play-now-lifecycle.md.
    0x69: level_band_minimum
    0x6a: level_band_maximum

    # Always 1, on both the session and the search, and read back at 0x11b128.
    # The name understates it: this is a live equality filter that happens to
    # have one legal value, so a session missing it matches nothing.
    # Nothing feeds it. Both emit sites build it from a compiled-in literal --
    # `li r4,1` at 0x15d7f0 before the create writes it (0x15d800) and again at
    # 0x15eb74 before every search writes it (0x15eb84). There is no archive
    # value, no runtime state and no registry behind it, so the name is not a
    # placeholder for something unidentified: a constant is all it is. Its ROLE
    # is an equality tag that is never relaxed, which makes it a compatibility
    # gate -- a client that stopped sending it would match nothing.
    0x6b: constant_one

    0x6c: game_mode

    # NAME POSSIBLY INVERTED -- flagged rather than asserted. The value is
    # computed as maxPlayers - N (0x14d4f8, and again at 0x14d63c against
    # gamemode+0x58 & 0x3fff), so if N is the local group size this is a
    # capacity rather than a requirement. Re-derive the sense before a matcher
    # relies on it. Compared against free slots, not matched for equality.
    0x6d: required_free_slots

    # 0 = ranked, 1 = public, 2 = private. Recovered because one register
    # supplies both this value and the public/private slot decision at
    # 0x14b7c8, and the create writer picks the session name string from the
    # same selector -- RANKED, PRIVATE, PUBLIC. Independently confirms that
    # privacy is the slot split.
    0x6e: session_type

    # Was "hermes boolean", which is wrong in kind: the code tests an
    # individual bit, not the whole value. It is a byte-wide flag word the host
    # owns and republishes. 0x13aa0f4 stores it as one byte at session +0x10,
    # and the setter 0x13a3b68 tests bit 0 and broadcasts to the participant
    # list when it is set. Never a search predicate, never read off a search
    # result, so it cannot make a session invisible. What bit 0 means is not
    # established. Echo what the host last sent; absent, it reads as 0.
    0x6f: session_flags

    # The twin of 0x64, and treated identically: a caller-chosen configuration
    # word that rides on the session and is filtered on exactly in every
    # search. It is the sixth word of the client's 0x24-byte session-config
    # record (+0x14), beside 0x64 at +0x10 -- the search task copies both across
    # in one go at 0x15f964 (record +0x14 -> task +0x50, record +0x10 -> task
    # +0x4c), and both the create writer (0x15d880) and the query builder
    # (0x15e2d4) read task +0x50 for this attribute.
    #
    # It also PROPAGATES: on joining, the task walks the session's 32-byte
    # attribute records for key 112 and copies the value into its own +0x50
    # (0x15f7fc-0x15f82c). So everyone in a lobby ends up publishing the same
    # value, which is consistent with it never being relaxed in a search.
    #
    # **It differs by client build**: 0 on the disc build, 4 on 01.05, and that
    # is invariant -- across every game mode, every session and (checked
    # 2026-08-25) the console's language. Because it is a search criterion that
    # is never relaxed, a disc-build client and an 01.05 client can never match
    # each other, whatever the server does.
    #
    # An earlier revision of this comment said "a fresh host sends zero",
    # derived from the disc build where the constructor zeroes the pair and
    # nothing writes it. That is false on 01.05, where a fresh host sends 4;
    # what writes it there was not found.
    #
    # Echo it. Synthesising either this or 0x64 makes every search miss.
    0x70: opaque_caller_value_2
