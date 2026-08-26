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

  Some field NAMES here are adopted rather than recovered. Where an outside
  documentation set (Phoenix-Assassins/acb-docs, which describes the PC and
  MacOS builds of this title) declares a structure whose field types and order
  match a layout decoded here field for field, its name is taken and the field
  says so. That is a structure match, not a citation: it records what the field
  was called, not that anything in THIS build reads it, and it does not by
  itself lift a field out of "believed to be understood". Where that set and
  these binaries disagree, the binaries win. Names recovered from a binary's own
  embedded DDL tree (docs/ddl/) are a different and stronger thing, and say so
  too.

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
      This build never sends it. Both marshallers exist -- Login at 0x141fd18
      writes method 1, LoginEx at 0x141f8e8 writes method 2 -- and the choice is
      one branch at 0x13fa8a4 on whether a custom-data object is installed. The
      construction path that actually runs stores zero there, so Login always
      wins.

      The custom data was documented as UbiAuthenticationLoginCustomData on PC
      and a PlayStation Network ticket on PS3. Both halves are wrong for this
      title: UbiAuthenticationLoginCustomData is dead code with no pointer to
      its class name anywhere in the data segment, surviving only as text in
      the DDL reflection blob, and the network ticket travels on
      Secure.RegisterEx instead.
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
      # RVConnectionData, decoded at 0x141d3c4, which reads exactly three
      # fields and returns -- there is no fourth hiding in it.
      - id: connection_url
        type: quazal_types::qstring
      - id: num_special_protocols
        type: u4
      - id: special_protocols
        size: 1
        repeat: expr
        repeat-expr: num_special_protocols
        doc: A list of single bytes, not of anything wider.
      - id: special_protocol_url
        type: quazal_types::qstring
      # The last field of the response rather than part of RVConnectionData.
      # Not optional and not read for content: every path consumes it off the
      # wire, and when the caller supplies nowhere to put it, 0x1ae783c still
      # builds a temporary string, reads into it and destroys it. Nothing in
      # the login job ever dereferences the result. Previously called
      # server_build and described as one the client does not require -- it
      # does require it, it just does not care what is in it.
      - id: return_message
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
        doc: |
          Must not be zero. It becomes the client's RVCID, and a non-zero RVCID
          is the sole condition that arms NAT traversal -- the client's probe
          path tests GetRVCID != 0 and does nothing at all when it is zero.
          A random identifier therefore has to reject zero explicitly, or one
          session in four billion loses peer connectivity with no diagnostic.
      - id: public_url
        type: quazal_types::qstring
        doc: |
          The address the server observed. Two things have to be right about it
          beyond the address itself.

          It must carry a stream: a URL with no stream key yields the virtual
          port byte (0 << 4) | sid, and stream 0 is "unused" rather than a
          transport a peer can address. See prudp_packet.ksy.

          It should be the client's own URL with the address and port
          corrected, not one synthesised from scratch. Synthesising it discards
          the scheme the client chose (prudp, not prudps), its sid and its
          stream, all of which the peer that receives this URL will use
          verbatim.

  # ---------------------------------------------------------------- 0x18, 0x71
  # PersistentStore and GameInfo

  get_item_request:
    seq:
      - id: unknown
        type: u4
        doc: |
          Structural -- always a constant zero on this build. The request is
          built by a shared PersistentStoreClient dispatcher (mp_scimitar_fin.elf
          0x13da884, which stores its incoming argument to a local and passes it
          by address into the generic method-4 writer at 0x13da310-0x13da334);
          following that argument back to its caller (0x13cbac4-0x13cbae8) shows
          it is not a literal at the call site but a value read straight off the
          calling object's own field at +520 (0x13cbac8, `lwz r5,520(r30)`). The
          only writer of that field anywhere in the PersistentStore/GameInfo
          service cluster is the object's own constructor
          (0x13d71dc, `stw r27,520(r28)` with r27 loaded as `li r27,0` two
          instructions earlier) -- a plain zero-init, never reassigned before
          the call. So the field is a real argument slot, not dead padding, but
          on this build nothing ever puts a nonzero value in it, and the method
          is otherwise unused for the real archive fetch (see get_item_response
          below), so what a nonzero value would select was never exercised.
      - id: name
        type: quazal_types::qstring

  get_item_response:
    doc: The settings archive; see cxb_archive.ksy.
    seq:
      - id: contents
        type: quazal_types::buffer
      - id: success
        type: u1
        doc: |
          Inert on this build. The only GetItem stub hard-codes the out-pointer
          this would land in to NULL (0x13da43c), so the byte is decoded into
          scratch and discarded. Reporting failure here does not stop a load;
          the size field in get_file_list_response is what actually gates it.

  get_file_list_request:
    seq:
      - id: min_elements
        type: u4
        doc: |
          Game logic -- a pagination window's lower bound, always sent as a
          literal 0. Traced from the client's own outermost caller
          (mp_scimitar_fin.elf 0x46eb98, `li r6,0`, in the settings-archive
          filename lookup right next to the `0x4479dc` filename builder from
          binaries.md) through two wrapper layers to the TaskRDV_GetFileList
          constructor (0x13cafec), where it lands at the task object's own
          offset +524. The client never asks for anything but "starting at
          zero" here.
      - id: max_elements
        type: u4
        doc: |
          Game logic -- the pagination window's upper bound, sent as a literal
          50 at the same call site (0x46eb9c, `li r7,50`). The client enforces
          this as a hard cap on itself, independent of what a server sends
          back: the wrapper at 0x13ca1d0 does `cmplwi cr7,r7,50` on the incoming
          value and raises an error if it is ever asked to exceed 50
          (`bl 0x1393354`) before it will even build the request. So this is
          not advisory -- a server implementation must never claim more than
          50 files exist, or the client refuses to ask at all.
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
        doc: |
          The single most load-bearing integer this server sends. It is not
          advisory and it is not a hint for a progress bar.

          The download callback at 0x46367c reads it (0x4638b4), reserves the
          receive buffer to exactly that many bytes (0x4638bc), and then seeds
          the buffer's own length field with it (0x4638c0, stw r29, 4(r27)).
          The archive's trailer CRC-32 check at 0x46e7f4 hashes {ptr, len}
          taken from that buffer and rejects the file at 0x46e7fc when the
          digest disagrees.

          So a size that does not equal the bytes actually delivered does not
          truncate or overflow -- it silently fails the checksum, the settings
          never load, and the failure is indistinguishable from a corrupt
          archive. Never advertise a size for a file the store cannot serve.

          The transfer runs over GameInfo's own TaskRDV_GetFile, not over
          PersistentStore.GetItem, which docs/services.md previously had wrong.

  # ---------------------------------------------------------------- 0x1D
  # UbiAccountManagement. GetAccount takes no arguments.

  ubi_account_response:
    doc: |
      Every field of the account object is decoded and discarded -- no status
      test, no age check, no parse of the identifier. The trailing `exists`
      flag is the exception, and it is the only part of this reply that does
      anything.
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
        doc: |
          Links to accounts on other platforms. We send none, so the element
          shape has never been exercised in either direction.

          It is also disputed. This file reuses account_status; a later reading
          of the decoder puts the element at {u32, string, string} with a
          0x10-byte stride. Neither has been tested against a client because
          the count is always zero. Do not send one of these without settling
          it first.
      - id: exists
        type: u1
        doc: |
          Whether a Ubisoft account is linked to this player, and the single
          most consequential byte the server sends. It is the one field of this
          reply with a consumer, and the consumer is in the other process:
          UPlayBrowser.ppu.elf at 0x13bb0c gates RendezVousOnlineServices on it.

          True sends the boot sequencer down the browser road and the player is
          never asked to sign in. False routes it to the step that launches the
          link app, which is the registration and sign-in UI -- so false is how
          that screen is reached at all, and it is a *success*, not an error:
          the reply is a normal one carrying a different value.

          This was recorded as "must be true", from before the link app was
          reachable. Answering false is now the ordinary case for a console
          that has not registered.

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

  # The registration and sign-in cascade, all on 0x1D and all driven by the
  # link app rather than the game. The console calls them in this order:
  #
  #     6 username free?   7 password acceptable?   8 e-mail free?
  #     5 the privacy statement                     1 create it
  #
  # and 4 on the sign-in page instead. Every one of them answers with a list of
  # *problems*; an empty list means "fine".
  #
  # An empty list is safe on this protocol. An empty *string* is not: three of
  # them on method 5 crashed a console outright, recursing until the stack was
  # gone in the chunker that cuts the document into screen-sized pieces.

  ubi_account_problem:
    doc: |
      One thing wrong with what the player typed.

      **The number is the message and the string is never read.** The client's
      accessor at 0x2FAF7C returns the u32 at +4 and nothing else; that value
      indexes a switch at 0x13AD48-0x13ADAC which picks one of nine keys
      compiled into the overlay and looks it up in its own locale section. The
      string at +8 is touched by exactly one piece of code, the destructor that
      frees the list.

      So a token of our own cannot reach the player, and an unrecognised number
      renders as InvalidParameter rather than as anything we chose.

          0 or 9  the username rules -- 3 to 15 characters, and so on
          2       the password is the wrong format
          3       the e-mail is the wrong format
          5       a generic validation failure
          7       the password contains the username
          8       the username is not available
          10      the e-mail is not available
          other   InvalidParameter

      Code 8 is the only one that consults the suggestion list: 0x13ADB0 falls
      through into a loop appending each alternative to the sentence. Send any
      other code and the suggestions are never looked at.

      This was got backwards for a long time -- every problem went out as code
      0, so whatever the token said, the screen showed the username rules.
    seq:
      - id: code
        type: u4
      - id: description
        type: quazal_types::qstring
        doc: |
          A human-readable reason. Read by nothing on this client, which takes
          the numeric code instead; carried because the structure has the field
          and the decoder reads it whether or not anything consumes it.

          Name adopted 2026-08-25 from acb-docs' ValidationFailureReason, whose
          {u32, string} matches this layout. It was called `token` here before.

  ubi_account_result:
    doc: |
      Methods 1 and 2. A refusal still carries a whole account, zeroed, because
      the client decodes the structure before it reaches the problems -- a short
      body fails the decode, and a failed decode here is fatal.

      A non-empty problem list does **not** fail the operation. The completion
      poll writes success before it examines the list and the problem branch
      never revises it, so the message is shown and the screen advances anyway.
      The list controls what the player is told, not what happens next.
    seq:
      - id: account
        type: ubi_account_response
        doc: Without the trailing exists byte on methods 1 and 2.
      - id: num_problems
        type: u4
      - id: problems
        type: ubi_account_problem
        repeat: expr
        repeat-expr: num_problems

  ubi_signin_request:
    doc: |
      Method 4. The login is matched against username *or* e-mail: the link
      app's field is named email_mc and labelled IGA_Username, so what arrives
      is whichever the player believed it was.

      **The reply is empty, and the emptiness is the success.** There is no
      field in which to say no, so a refusal is an RMC error -- and which error
      matters. 0x80030064 and 0x80030065 render the right sentence but are the
      pair the client registers as tolerated during Connect, and a tolerated
      error is reported to the caller as *success*: the message appears and the
      screen advances behind it. 0x80090004 renders the same sentence, is not
      tolerated, and leaves the sign-in screen where it was.
    seq:
      - id: login
        type: quazal_types::qstring
      - id: password
        type: quazal_types::qstring

  ubi_privacy_request:
    doc: |
      Method 5, called last in the cascade. The page it precedes is headed
      "Ubisoft Online Privacy Statement", so its three reply strings are that
      document, chosen by country and language. It was recorded as terms of use
      until somebody read the heading on screen.
    seq:
      - id: country_code
        type: quazal_types::qstring
      - id: language
        type: quazal_types::qstring
      - id: html_version
        type: u1
        doc: |
          Name adopted 2026-08-25 from acb-docs' GetTOS, whose
          {string, string, u1} matches this request field for field: the byte
          asks for the text as HTML rather than plain. Observed as 0 on every
          call, which is why this server answers with plain text.

          The name is all that is adopted. Nothing in this build has been shown
          to read or vary the byte, and the 2026-08-22 search for a consumer is
          kept so it is not re-walked: no "Privacy" or "TermsOfUse" string
          exists anywhere in EBOOT.elf to search from (the screen heading is
          Flash-side text, not a game-binary literal), so there is no static
          handle to pull a decoder thread from the way news_header's was found.
          Settling what a 1 actually does still needs a live capture with the
          byte varied and the resulting screen watched, per methodology.md
          §2.8.

  ubi_privacy_response:
    doc: |
      Three strings, **none of which may be empty**; see the note above the
      problem type. The middle one is the one the screen renders, established
      here by wording the three distinctly and seeing which appeared. The other
      two now have names (adopted, see the fields) but still no observed effect,
      so this server puts the same document in all three.
    seq:
      - id: locale_code
        type: quazal_types::qstring
        doc: |
          The locale the text is in. Must be non-empty -- an empty string in any
          of these three slots crashed a console outright.

          Name adopted 2026-08-25 from acb-docs' TOS
          (m_localeCode / m_content / m_storingInfoQuestion), whose three
          strings match this reply and whose middle one is the string this
          project had already established as the rendered one. That agreement is
          the check that the mapping is the right way round; it is not a
          consumer for this slot, and none has been found.

          The 2026-08-22 search that failed to find one is kept: no "Privacy"
          string exists in EBOOT.elf to anchor a decoder hunt from (see
          html_version), and a sweep for clusters of three consecutive
          qString-reader calls (0x750670) turned up several candidates in the
          UbiAccountManagement reply family, none of which cleanly matches
          "exactly three strings, nothing else" -- they are shared templated
          per-class readers reused across several reply shapes, and telling them
          apart needs RTTI or vtable recovery, not more static grepping.
      - id: content
        type: quazal_types::qstring
        doc: |
          The text itself, and the one string of the three that is displayed --
          established here by experiment before the name arrived. acb-docs calls
          it TOS.m_content, which is what makes the other two names credible.
      - id: storing_info_question
        type: quazal_types::qstring
        doc: |
          The consent question shown beside the text. Must be non-empty, and no
          consumer has been found for it -- same status as locale_code, and the
          name is adopted on the same TOS structure match.

  ubi_name_request:
    doc: |
      Method 6 sends a username, method 8 an e-mail. Both ask the same
      question -- is this free -- and both answer with problems.
    seq:
      - id: value
        type: quazal_types::qstring

  ubi_availability_response:
    doc: |
      Method 6's reply: alternatives, then problems.

      The alternatives are rendered only when a problem carries code 8; with
      any other code the list is never read. A taken name cannot be made to
      *stop* the registration from here either -- the screen shows the message
      and advances regardless.
    seq:
      - id: num_suggestions
        type: u4
      - id: suggestions
        type: quazal_types::qstring
        repeat: expr
        repeat-expr: num_suggestions
      - id: num_problems
        type: u4
      - id: problems
        type: ubi_account_problem
        repeat: expr
        repeat-expr: num_problems

  ubi_password_request:
    doc: |
      Method 7. Observed live carrying the password first and the username
      second, which is the opposite of the order the field names suggest.
    seq:
      - id: password
        type: quazal_types::qstring
      - id: username
        type: quazal_types::qstring

  ubi_problem_response:
    doc: Methods 7 and 8, which answer with problems and nothing else.
    seq:
      - id: num_problems
        type: u4
      - id: problems
        type: ubi_account_problem
        repeat: expr
        repeat-expr: num_problems

  # ---------------------------------------------------------------- 0x23
  # Privileges. GetPrivileges takes no arguments.

  privileges_response:
    doc: |
      Keyed by identifier, so each entry carries it twice. They are the
      client's own PlayerProgressionManager::KeyIDs enumeration.

      Identifier 1 was described here as the one that permits online play. It
      does not: PLAY_ONLINE is never tested anywhere in either binary. The
      entries that do gate content are 1000 to 1008, and even those are not
      read from this reply -- the code that consults them reads booleans out of
      the local save file. Nothing here has been shown to change what the
      client will let a player do.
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
        doc: |
          Decoded and dropped. No display path reads it, so it exists to
          satisfy the decoder rather than to say anything to the player.

  # ---------------------------------------------------------------- 0x1F
  # News. Read in three steps: UbiNews.GetNewsChannel names a channel by its
  # Gathering identifier, then GetNumberOfNews and GetNewsHeaders ask about a
  # *recipient* carrying that same identifier with type 2. The count gates the
  # rest -- the client's news manager short-circuits to idle when it is zero and
  # never asks for headers at all.
  #
  # This is the title menu's news as well as the multiplayer lobby's. EBOOT.elf
  # registers the protocol at 0x75EEE8, tagged src/Client/NewsClient.cpp.

  news_recipient:
    doc: |
      Type 2 is a Gathering, and every captured request carries it: a news
      channel is a gathering, so the identifier is the channel's.
    seq:
      - id: id
        type: u4
      - id: recipient_type
        type: u4

  result_range:
    seq:
      - id: offset
        type: u4
      - id: size
        type: u4

  number_of_news_request:
    seq:
      - id: recipient
        type: news_recipient

  number_of_news_response:
    seq:
      - id: count
        type: u4

  news_headers_request:
    seq:
      - id: recipient
        type: news_recipient
      - id: range
        type: result_range

  news_headers_response:
    seq:
      - id: num_headers
        type: u4
      - id: headers
        type: news_header
        repeat: expr
        repeat-expr: num_headers

  news_header:
    doc: |
      Read from the client's decoder, not from the PC reference server, and the
      two disagree. EBOOT.elf decodes a header through an inheritance chain --
      0x7483C4 takes the fixed fields and 0x75DF44 appends the last string --
      and every call to the primitive reader at 0x6E7F48 names its own width,
      so these widths are read rather than guessed.

      The reference writes four u32s, a string, then three DateTimes. This build
      wants five u32s, one DateTime, two u32s, then all three strings together.
      A reply in the reference's shape is misread from its fifth field onwards,
      which is what this server sent until it was corrected.

      A sibling class extends this one with a fourth string: the NewsMessage
      that method 9 returns (news_messages_response below). A header carries
      three strings; only the message carries the fourth.
    seq:
      - id: id
        type: u4
      - id: recipient_id
        type: u4
        doc: Quoted back from the request; the client matches on it.
      - id: recipient_type
        type: u4
      - id: parent_id
        type: u4
        doc: |
          The message's parent identifier, not a principal -- the sender is the
          next field. Sent as zero: a news item has no parent.

          Name adopted 2026-08-25 from acb-docs' UserMessage, whose eight fields
          match this header one for one, down to the DateTime sitting in the
          sixth slot. Until then this slot was called `publisher` and carried
          the caller's own principal while the sender slot went out as zero;
          the two are now the right way round. No consumer for either has been
          found in this build.
      - id: sender_principal
        type: u4
        doc: |
          The publishing principal. Sent as zero, which the title menu accepts.

          Name adopted on the same UserMessage match; recorded here as
          `unknown_5` before that. The static search that failed to place it is
          kept, because it covers life_time and flags too and is not worth
          repeating: all three are read by the same generic width-4 primitive as
          id/recipient_id/recipient_type at 0x748434-0x748448 (offsets +20, +28
          and +32 of the decoded object), which distinguishes nothing -- every
          field looks identical at that level. The only consumer found for this
          object at all is the title-menu fill loop at 0x2E3628, which touches
          exactly `text` (0x178d2c8) and `link` (0x15d07ec) and nothing else;
          none of the three offsets is among what it reads. A full-binary sweep
          for another reader of them was never attempted -- too broad to
          conclude anything from without a symbol or a narrower entry point.
      - id: published
        type: quazal_types::datetime
        doc: |
          When the item says it was published, and the screen draws it.
          An item that names no date is backdated a day, so clock skew cannot
          put it in the future -- the reader hides an item it thinks is not
          published yet. An item may instead carry its own date, which is what
          the server's news file authors; those are refused at load if they
          are in the future. Confirmed on console 2026-08-24: three items
          dated 22/08, 23/08 and 24/08 drew those three dates.
      - id: life_time
        type: u4
        doc: |
          How long the item is meant to live. Sent as zero, which the title menu
          accepts; no consumer found in this build. Name adopted on the same
          UserMessage match -- it was `unknown_7` -- and the search recorded
          under sender_principal covers this field too.
      - id: flags
        type: u4
        doc: |
          A flag word. Sent as zero; no consumer found in this build. Name
          adopted on the same UserMessage match -- it was `unknown_8` -- and the
          search recorded under sender_principal covers this field too.
      - id: text
        type: quazal_types::qstring
        doc: |
          **The string the player sees.** The news manager's fill loop at
          0x2E3628 pulls this one and `link` through the accessors at 0x178D2C8
          and 0x15D07EC, and the delegate at 0x125CC50 hands them to Flash as
          DisplayNewsItem(text, "", link). Confirmed on console: the configured
          text appears on the title menu.
      - id: publisher_name
        type: quazal_types::qstring
        doc: |
          Decoded and never read on this screen. The slot cannot be dropped --
          the decoder reads three strings whether or not anything consumes them
          -- and it must not be empty; an empty string in a text slot is what
          crashed this console on UbiAccountManagement method 5.
      - id: link
        type: quazal_types::qstring
        doc: Opened by the title menu's LinkNewsItem event.

  news_messages_request:
    doc: |
      Method 9, issued only by the multiplayer binary, once after every
      GetNewsHeaders that returned an item. Read from the marshaller at
      0x13e82f0 in mp_scimitar_fin.elf (runtime): the one parameter goes
      through the u32-list writer at 0x1ad1fe8 -- count, then values -- and
      the one game call site (0x4c4f80) fills it with the identifiers the
      headers carried. The client asks only for bodies it does not already
      hold: on a three-item feed that replaced a one-item one mid-session it
      asked for ids [2 3], having kept item 1, and an unchanged feed produces
      a request naming none at all.
    seq:
      - id: ids
        type: quazal_types::u4_list

  news_messages_response:
    doc: |
      Read from the response dispatch at 0x13e78b4 (mp_scimitar_fin.elf,
      runtime), which routes method 9 to the list reader at 0x1ad255c;
      EBOOT.elf's dispatch at 0x75e90c reads the same shape via 0x191d970.
    seq:
      - id: num_messages
        type: u4
      - id: messages
        type: news_message
        repeat: expr
        repeat-expr: num_messages

  news_message:
    doc: |
      A NewsHeader with one string appended -- the element reader at 0x13e6c14
      runs the header chain (0x1417378, then 0x13e6bc0 for the third string)
      and adds the fourth string at +52 through the qString reader 0x1494370.
      The class is named NewsMessage in the DDL name pool, and the engine event
      raised when the call completes is OnlineEventGetNewsBodiesFinished. That
      the fourth string is the item's body was inferred from those two signals
      and is now **observed**: on 2026-08-24 a feed whose bodies were worded
      differently from its titles put those bodies on the news screen. The code
      that draws it has still not been located, so what is established is the
      behaviour, not the drawing path.
    seq:
      - id: header
        type: news_header
      - id: body
        type: quazal_types::qstring
        doc: |
          The item's body, shown on the news screen. This server sends the
          news file's `body` for the item, which falls back to the title when
          the file leaves it out. Must not be empty (the UbiAccountManagement
          method-5 crash).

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
    doc: |
      The contents of that buffer. The 36-byte layout matches Sony's own
      SceNpId struct exactly -- confirmed against RPCS3's own reconstruction
      of it (rpcs3/Emu/Cell/Modules/sceNp.h, `struct SceNpId` /
      `struct SceNpOnlineId`, `CHECK_SIZE_ALIGN(SceNpId, 0x24, 1)`), which is
      the same PS3 emulator this project runs the game under, not a
      third-party guess. name+terminator+padding together are Sony's
      SceNpOnlineId::{data,dummy}; unknown_opt and reserved are SceNpId's own
      `opt`/`reserved` tail. This is external corroboration of the byte
      layout and the fields' Sony-assigned roles, not a citation to this
      game's own consuming code -- the client's SonyNP reader (0x13d4d50) only
      ever copies the leading 9 words verbatim and never inspects any of the
      three below individually (see field-semantics.md "SceNpId tail").
    seq:
      - id: name
        size: 16
        type: str
        encoding: ISO-8859-1
      - id: terminator
        size: 1
      - id: padding
        size: 3
        doc: |
          Believed to be understood. Sony's own SceNpOnlineId struct calls
          this `dummy[3]` -- structural alignment padding after the online-ID
          string and its terminator, not a separate semantic field.
      - id: unknown_opt
        size: 8
        doc: |
          Believed to be understood, partially. This is Sony's `opt[8]` field
          on SceNpId. RPCS3's own reconstruction (sceNp.h ~line 1284) unions it
          with `nse_t<u32,1> unk1[2]` and comments "This field (system
          reserved) seems to be combined of two parts. The second is used by
          sceNpUtilSetPlatformType and sceNpUtilGetPlatformType" -- so the
          second four bytes are believed to be a platform-type tag (which kind
          of NP-capable device this identity belongs to), and the first four
          bytes are unresolved even in RPCS3's own reverse-engineering of the
          Sony SDK. Nothing in this game's own binary reads either half.
      - id: reserved
        size: 8
        doc: |
          Still unknown. Sony's own `reserved[8]` on SceNpId; even RPCS3's
          reconstruction carries no further meaning for it beyond the name.
          Reserved-for-future-use by Sony's own convention, not junk -- but
          that is the limit of what is established. Nothing in this game's
          own binary reads it.

  # ---------------------------------------------------------------- 0x65
  # SinglePlayerStats -- PlayerStatisticsProtocol as the SINGLE-PLAYER build
  # registers it (EBOOT.elf, id 101, at 0x3717cc).
  #
  # Same class name as 0x6C, different interface, and they must not be wired to
  # each other: EBOOT.elf's embedded DDL declares exactly one method here, and
  # its dispatcher agrees, comparing the method id against 0x8001 and erroring
  # on anything else (0x333e54). HermesPlayerStats has six.
  #
  # Method and field names are recovered from that DDL
  # (docs/ddl/EBOOT.ddl.md, PlayerStatisticsProtocol), not adopted. The method
  # returns nothing, so the client reads no reply.

  write_player_stats_request:
    doc: |
      WritePlayerStats(int32 boardId, uint32 pid, std_list<Statistic>).

      The layout is confirmed against one captured body of 1020 bytes
      (internal/services/testdata/writeplayerstats.hex): a 12-byte header and
      72 entries of 14, accounting for every byte with none left over, and the
      property ids run 1..72 contiguously.

      The client sends its whole set on every call, as current totals rather
      than as events, which is why this server replaces rather than appends.
    seq:
      - id: board_id
        type: s4
        doc: |
          Which board. Observed as 1 and never anything else; what other values
          exist, or select, is not established.
      - id: pid
        type: u4
        doc: |
          The player the report is about -- observed as the session's own
          principal (65536). It is not what the row is filed under: the
          connection says who is calling, and a request naming someone else is
          logged rather than obeyed.
      - id: num_stats
        type: u4
      - id: stats
        type: sp_statistic
        repeat: expr
        repeat-expr: num_stats

  sp_statistic:
    doc: |
      The DDL's PlayerStatistics::Statistic: fourteen bytes, flat, with no
      structure header -- the same shape every other body on this build uses.

      This is the same declaration stat_part's write_policy cites, and it is
      FLATTER than the Hermes structure the multiplayer binary actually calls:
      one field per value type here, against stat_value's variant repeated three
      times there. A decoder must not share code between the two.
    seq:
      - id: property_id
        type: s1
      - id: value_int
        type: s4
      - id: value_string
        type: quazal_types::qstring
        doc: |
          Never seen filled: every one of the 72 entries in the captured body
          sends an empty string.
      - id: value_float
        type: f4
      - id: type_value
        type: s1
        doc: |
          Constant per property across the whole body: 27 of the 72 properties
          carry 1 and the other 45 carry 0, and no property carries both.

          Which value field it selects is NOT established, but the candidate is
          worth recording. The only two entries of the captured body carrying
          data at all are property 3, whose figure sits in value_float
          (0.1111111, one ninth) under type_value 1, and property 30, whose
          figure sits in value_int (2) under type_value 0. That is consistent
          with 1 meaning "this property is a float" and 0 "this property is an
          integer" -- and it is the OPPOSITE of stat_value.type_tag on 0x6C,
          where 1 is confirmed to mean int32. Two data-bearing samples is not
          enough to settle it, and this server therefore keeps all three value
          fields rather than picking one. See docs/proto-open-questions.md.
      - id: write_policy
        type: s1
        doc: |
          2 on every entry of the captured body. On 0x6C's stat_part the same
          DDL field is read as a merge rule -- 2 replace, 0 add a delta -- and
          that reading is itself an inference. Nothing shows it holds here, so
          this server records the byte and does not act on it.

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
      - id: rank
        type: u4
        doc: |
          A leaderboard ordinal: this row's own 1-based rank on its board.
          (This doc used to say "the rank of the first row in the page"; the
          ME machinery settled it -- every row carries its own.) Read by the
          accessor at 0x13cd1ac / update 0x140a9d4, whose callers are all in
          the leaderboard UI: the screen numbers each row by it, and the ME
          completion reads row 0's to place the received window (0x276e94)
          and the player's own row's to compute the page to scroll to
          (0x276f58).

          ReadPlayerStats itself never calls that accessor, so zero is correct
          in this reply. It would be wrong for the leaderboard methods, where
          zero collapses the paging maths.
      - id: ratio
        type: f4
        doc: |
          A float, not an integer: the client loads it with lfs at 0x13d316c.
          It is stored to a stack slot and never read again, and the 152-byte
          runtime record it feeds has no float member to hold it. Zero happens
          to be a valid 0.0f, which is why writing it as an integer worked.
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
      WHAT WE SEND HERE IS NOT A DISPLAY. It is the seed of a read-modify-write
      loop, and that is the single most important thing about this reply.

      The client memcpys it into two 100-byte blocks (0x2625b8 / 0x2625d8 with
      r5 = 0x64, filled by the reader at 0x24fab0), adds the finished match to
      that copy at 0x238608, and submits the result back at 0x23caa0 as the new
      lifetime total. So a wrong value is not shown wrong once -- the client
      adds a real match to it and writes it back as truth, and nothing ever
      corrects it. Errors here become permanent.

      One useful split: 0x238608 RECOMPUTES every derived part from the block's
      raw counters before submitting, so the derived values we send only affect
      what the screen shows until the next match ends. The raw counters we send
      are what accumulate and persist.

      The identifier set is not one set. The client REQUESTS 27 identifiers at
      0x23d064 -- 1,2,3,4,5,6,7,11,22,9,10,12..28 -- and SUBMITS 25 at 0x23caa0
      -- 1,2,3,4,5,9..28. Only 8 is absent from both. This file used to say 6, 7
      and 8 do not exist; 6 and 7 are requested and must be answerable, they are
      simply never submitted. Identifier 21 is the reverse: submitted, never
      requested.

      Slot arithmetic in the 100-byte block is slot = id-1 below 6 and id-4
      above 8, agreeing in both directions.

      WHAT EACH IDENTIFIER MEANS was recovered by experiment, not from the
      binary: no statistic label of any kind exists in the executable, the UI
      path is index-driven, and the PC reference server calls every field
      UnkInt. Serving each part its own identifier as its value and reading the
      game's own Progression screens is the only source, and it gives:

        statistic 1, part 1  Experience. The figure levelxpmanager's curve
                             turns into a level, which becomes the player's
                             matchmaking band -- so this one decides who a
                             player is matched against.
        1   Time Played                      total
        2   All-Time Score                   total
        4   Best Session Score               maximum
        5   Sessions Played -- the match counter, and the divisor under
            every per-session average the screens compute
        9   Sessions Won                     total
        13  All-Time Kills                   total
        14  All-Time Deaths                  total
        15  Best Kills/Deaths Ratio, x100    maximum
        17  All-Time Stuns                   total
        19  Maximum Stuns In A Row           maximum
        20  Maximum Kills Streak             maximum
        23  All-Time Chases and Escapes Won  total
        24  All-Time Chases and Escapes Triggered   total
        26  Escapes Won                      total
        27  Escapes Triggered                total

      Part 1 means two different things depending on the board: experience on
      statistic 1, elapsed time on 10 and 11. A decoder must never key a part
      on its identifier alone.

      Statistics 10 and 11 are read TOGETHER. Probed with identical values the
      screens showed lifetime figures at 2N and record figures at N, so the
      interface sums the two boards for totals and takes the maximum for bests.
      The doubling is an artefact of the probe, not something the game does to
      real data -- but a server writing the same value to both boards will see
      every lifetime figure display doubled.

      Parts 3, 10, 12, 16, 18, 22, 25 and 28 appear on no screen as sent: they
      are the derived figures and the interface recomputes each one. The
      formulas are recovered from 0x238608, whose constants are 100.0 at
      0x1c6743c and 0.5 at 0x1c67440, so every one is trunc(a*100/b + 0.5) --
      a rounded percentage in hundredths -- EXCEPT part 22:

        3   round(AllTimeScore * 100 / SessionsPlayed)
        10  round(SessionsWon  * 100 / SessionsPlayed)   win percentage
        12  round(Kills        * 100 / Deaths)           lifetime K/D, x100
        15  max of round(matchKills * 100 / matchDeaths) best K/D, x100
        16  round(Kills        * 100 / SessionsPlayed)
        18  round(Stuns        * 100 / SessionsPlayed)
        22  round(part11 / Kills)                        NO x100
        25  round(ChasesWon    * 100 / ChasesTriggered)
        28  round(EscapesWon   * 100 / EscapesTriggered)

      Part 11 is the LIFETIME KILL-SCORE TOTAL: the sum of the points a player
      was awarded for assassinations, and nothing else. The player never sees
      it; its only role is to be the numerator of part 22, "Average Kill
      Score". Established rather than inferred -- 0xa93c1c is the sole write to
      the field among all 146 block-access sites in the binary, it sits inside
      the kill branch under the same guard as the kill counter, and it adds the
      identical value that fed the match score.

      What a kill is worth comes from OUR OWN SETTINGS ARCHIVE: 0xa3edf8 sums
      the scorebonusmanager values named by a bonus mask to produce it. So this
      figure and the archive are coupled.

      That closes the arithmetic that made this part look anomalous: probed,
      part 11 summed to 22 across both boards and kills to 26, and
      trunc(22/26 + 0.5) is 1, which is what the screen showed. It showed a
      bare 1 rather than 0.01 because part 22 is the one formula without x100.

      Part 21 counts AIR ASSASSINATIONS -- kills made from more than two units
      above the victim, which is to say rooftop and ledge drops. Its field has
      one writer (0xa44f5c) with one call site (0x44ab08), at the end of a
      chain of kill-descriptor tests whose last link is geometry rather than a
      flag: fsubs of two world positions against a literal 2.0.

      Two inferences inside that, flagged rather than buried: that the
      component differenced is the vertical axis (argued from the fact that a
      single-component difference against a fixed constant is only meaningful
      on the up axis), and that the first position is the killer's rather than
      the victim's. Reversed, it would mean "killed from below".

      Part 21 is submitted and never requested, so nothing we send for it can
      be read; it is documented because the submission decoder sees it.
    seq:
      - id: part
        type: s1
        doc: |
          Signed. The client sign-extends it with extsb at 0x13d3910.
      - id: value
        type: stat_value
      - id: write_policy
        type: s1
        doc: |
          How the receiver should merge this value: 2 = it is an absolute
          lifetime total, replace what you hold; 0 = it is this match's delta,
          add it.

          The NAME is not ours. docs/ddl/EBOOT.ddl.json, the DDL tree compiled
          into this title's own EBOOT.elf, declares PlayerStatistics::Statistic
          as {int8 propertyId; int32 valueInt; string valueString; float
          valueFloat; int8 typeValue; int8 writePolicy}. Field for field that
          is this structure, with writePolicy immediately after typeValue --
          exactly where this byte sits. Caveat: that declaration is flatter
          than the Hermes protocol the multiplayer binary actually calls, so
          the identification is an inference, though from a name Ubisoft
          compiled into this game. The DDL declares no enum, so 0 and 2 are
          still unnamed values.

          The two producers are both in the routine at 0x26607c and fire back
          to back, which rules out the earlier reading that the byte recorded
          which subsystem submitted. What supports the merge reading: the
          client keeps a lifetime block for statistics 10 and 11 and keeps none
          for statistic 1, so for experience it can only send this match's
          earnings; and the experience getter at 0x3ea198 stamps a consumed
          flag its siblings do not, which is what a value guards itself with
          when the receiver is going to add it.

          Still inference -- the client never reads its own byte back, so
          nothing proves a server is meant to branch on it. The experiment that
          settles it is submitting the same experience figure twice.

          On the RECEIVE path this byte has no consumer at all: it is
          sign-extended into the part record at +0x18 and nothing reads that
          offset. Nor can it round-trip -- all 26 submission call sites pass it
          as a literal, so nothing we send can influence what the client sends
          later. It was called a present flag and then a variant type tag; it
          is neither, since the variant's own tag is the last field of
          stat_value.
      - id: value2
        type: stat_value
        doc: |
          Decoded into the part record at +0x20 and never read. All 114 variant
          getter call sites in the binary read the first value; none reads this
          one or the next. The client's own submission type is this structure
          with the pair absent.
      - id: value3
        type: stat_value
        doc: Decoded into the part record at +0x30 and never read.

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
      - id: string
        type: quazal_types::qstring
      - id: type_tag
        type: u1
        enum: variant_type
        doc: |
          Must be 1 for a value to be read at all. The getter at 0x1397544
          compares against 1 and, on anything else, leaves the destination
          untouched and returns 0 -- so a wrong tag silently keeps whatever was
          already in the slot rather than reporting an error.

  leaderboard_board:
    doc: |
      The (statistic, part) pair every leaderboard call leads with. It IS the
      board: the statistic is the menu the player is in and the part is the
      column being ranked. Observed across every board of both menus,
      2026-08-24 (docs/leaderboards.md, "The leading pair").

      There is no separate board identifier anywhere in these calls -- a
      server ranks whatever it stores under the pair, using the same part
      identifiers ReadPlayerStats speaks.
    seq:
      - id: statistic
        type: u4
        doc: |
          Which menu's boards: 11 for RANKED, 10 for PLAYER LEADERBOARDS, and
          3/13/23/33 for the four TEMPLAR GRADE children (free-for-all, co-op,
          team, all modes -- one statistic per mode class, part 1 of each
          being that grade's primary value).
      - id: part
        type: u4
        doc: |
          The column being ranked, from the same identifier set as
          ReadPlayerStats: 2 all-time score, 3 score per session, 12
          kills/deaths, 4 best session score, 25 chase and escape, 13 kills,
          17 stuns, 1 for the templar boards. Wider than stat_part's s1 on the
          wire; the values never exceed it.

  read_stats_leaderboard_by_range_request:
    doc: |
      Method 4, WORLDWIDE's window fetch: ranks first_rank through
      first_rank+count-1 of one board, best first, 1-based. The observed call
      is (11, 2, 1, 20, 0, 0).
    seq:
      - id: board
        type: leaderboard_board
      - id: first_rank
        type: u4
        doc: |
          1-based first rank wanted. This is the screen broker's fetch window,
          not the visible page: the page is 10 rows and the broker pads it --
          [start-10, start+count+9] floored at 1 (0x265898, 0x26522c) -- which
          is why the observed call asks for 20 rows. Zero never arrives from a
          real client; the paging arithmetic is 1-based throughout.
      - id: count
        type: u4
        doc: |
          Rows wanted. A shorter reply is safe on this method: the broker
          records the window it ASKED for as covered and its copy loop stops
          at the rows it actually has, so a partial page and an overshot page
          both draw correctly.
      - id: unknown_a
        type: s4
        doc: |
          Always zero: the client's wrappers hard-zero it on every path (disc
          0x13cf1b8, 0x13cf3fc). What a non-zero value would mean is not
          determined.
      - id: unknown_b
        type: s4
        doc: Always zero, same wrappers. Meaning not determined.

  read_stats_leaderboard_by_range_for_player_request:
    doc: |
      Method 5, sent in two shapes that want different answers, both
      established (docs/leaderboards.md, "The ME button"):

      count = 1, on every board opening: "give me this player's row" -- their
      rank and figure on the full board. An empty reply for a player not on
      the board is read and safe.

      count > 1, from the ME button: "give me the window of the board around
      this player". The count is the screen's page size plus 20 (the add at
      0x265508; the observed 30 is the 10-row page). This is NOT a count the
      server may satisfy loosely: the client's completion (0x276ddc) records
      the reply as covering rank-of-row-0 through min(rank-of-row-0 + rows-1,
      trailing board_total), then re-enters its request broker (0x2650f0)
      before clearing its own in-flight flag (cleared after, 0x277138) -- so
      if the recorded window does not reach the end of the player's page, the
      broker's refetch is swallowed and the screen hangs on "Update in
      progress..." forever, issuing nothing. The reply must start at or above
      the player's page and cover the page to its end, and the player's own
      row must be present (or their rank already known) for the scroll target
      to exist.

      A board with fewer rows than one page cannot cover the page with real
      rows. What THIS SERVER does about that -- blank placeholder rows through
      the page end, a raised board_total, a named placeholder seat for an
      off-board player -- is a serving convention forced by the client's
      checks, not protocol; it is documented in docs/leaderboards.md and in
      internal/services/playerstats.go, not here.
    seq:
      - id: board
        type: leaderboard_board
      - id: player_name
        type: quazal_types::qstring
        doc: |
          Whose window: the requesting player's own name on every observed
          call. The client scrolls to this player, so the reply is anchored on
          their rank, not on a rank range.
      - id: count
        type: u4
        doc: See the type doc; 1 and 30 are the two observed values.
      - id: unknown_a
        type: s4
        doc: Always zero, hard-zeroed by the client's wrappers. Not determined.
      - id: unknown_b
        type: s4
        doc: Always zero, same wrappers. Meaning not determined.

  read_stats_leaderboard_by_player_names_request:
    doc: |
      Method 6, the FRIENDS filter (and every PLAYER LEADERBOARDS board, which
      has no worldwide view): the client resolves who the player's friends
      are and names them, the player included, and the server ranks only that
      set. Observed 2026-08-24 with one query and three names.
    seq:
      - id: num_queries
        type: u4
        doc: |
          Every observed request carries exactly one. What a multi-board
          request would mean for the single trailing board_total is not
          determined; this server answers the first and logs the rest.
      - id: queries
        type: leaderboard_board
        repeat: expr
        repeat-expr: num_queries
      - id: names
        type: quazal_types::string_list
        doc: |
          The player and their friends, by name. A name with nothing on the
          board gets no row in the reply rather than an invented one, and
          that is established as safe, not assumed: the client's friends
          completion (0x2772ac) never revisits this list -- the rows are
          whatever arrived, and the only name it searches for is the local
          player's own, to learn their position.

  read_stats_leaderboard_response:
    doc: |
      The one reply shape all three leaderboard reads share -- their response
      cases are a single dispatcher case (disc 0x14b2b88, update 0x14f1668),
      and the per-row element is the same container ReadPlayerStats returns,
      decoded by the same reader (disc 0x14b377c, update 0x14f225c).

      This shape is confirmed on the console (2026-08-24): served as described
      below, every board in both menus draws under both filters. Getting there
      took three faults, and each is worth knowing before changing anything
      here -- a missing part crashes the client outright, a reply that does not
      cover the requested page deadlocks its own refetch, and the trailing u32
      means a different thing on method 6 than on 4 and 5.

      Unlike ReadPlayerStats, the rank field of each row's entry and the
      trailing board_total are load-bearing here: the paging arithmetic runs
      on them. Each row must also carry every column part its board's screen
      fetches, not just the ranked one -- a missing part is a null
      dereference and a client crash (docs/leaderboards.md, "The screen
      fetches three parts per row").
    seq:
      - id: num_rows
        type: u4
      - id: rows
        type: stat_container
        repeat: expr
        repeat-expr: num_rows
        doc: |
          One container per row, best first, one entry (the board's
          statistic) per container. The entry's rank field is the row's own
          1-based leaderboard ordinal.

          On methods 4 and 5 the run of rows must be contiguous in rank: the
          ME completion places the received window from row 0's rank plus
          the row COUNT alone (0x276e84-0x276ea8), never reading the other
          rows' rank fields, while the screen numbers each row by its own
          field. A gap between those two makes the screen and the paging
          disagree.

          On method 6 the ranks need not be contiguous but must be non-zero:
          the friends completion sorts the rows by the field itself
          (ascending insertion sort, 0x2773a0) and derives each row's
          position, silently dropping any zero-ranked row (0x277364). Dense
          within the named set and whole-board ranks are therefore both
          structurally sound; the field is the sort key and the number the
          screen prints.
      - id: board_total
        type: u4
        doc: |
          The total number of rows on the board -- on methods 4 and 5.
          Established, upgraded from the earlier proximity inference: it is
          decoded through a pointer into the screen's per-board cache record
          at +156, and the ME completion at 0x276e9c clamps the recorded
          coverage of a by-player reply against it -- so on that reply it
          must be at least the last rank served, or the clamp re-creates the
          hang described on the method 5 request.

          On method 6 it is NOT a total to the client at all: the friends
          completion copies it straight into the cache window's end
          (0x2774c8, the value the broker's serve check at 0x265238 tests
          the visible page against) and then overwrites the +156 total with
          its own count of the rows it kept (0x2774e0). So on that method
          the field is purely a coverage claim -- it must reach the end of
          the deepest 10-row page the rows occupy, or every FRIENDS board
          hangs on the swallowed-refetch trap -- and what the screen shows
          as the total is client-computed and immune to it. Zero is safe
          only alongside zero rows, whose empty path never consults
          coverage.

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
        doc: |
          What the client matches on. It walks its own contact array and
          strcmps each entry's name (0x154ef10, against the buffer the accessor
          at 0xbb4ca8 returns at contact+0xb0); a name it does not already hold
          is simply never found and the entry is dropped. So this must be the
          account name the client knows the contact by, not a display name.
      - id: principal
        type: u4
        doc: |
          Stored straight onto the matched contact object at +0xa8 (0x139f6a4).
          That store sits on the fall-through path BEFORE the gate below, so it
          happens whether or not a session follows -- this is how the client
          learns a friend's principal identifier at all, and it is what it
          later addresses invites and joins to.
      - id: has_session
        type: u1
        doc: |
          "A session follows; import it." Read at 0x139f698 as the byte at +0xc
          of the decoded element:

            0139f698  lbz   r0, 0xc(r31)
            0139f69c  lwz   r9, 8(r31)      ; the principal, taken regardless
            0139f6a0  cmpwi cr7, r0, 0
            0139f6a4  stw   r9, 0xa8(r23)
            0139f6a8  beq   cr7, 0x139f620  ; zero -> next list node

          The branch target is the list-advance, so a false value skips the
          whole session-import block that follows and leaves the contact marked
          as not playing. It is not is-friend, is-online or is-invitable.

          The session below is still written when this is false -- the
          deserialiser runs unconditionally, so omitting it desynchronises the
          rest of the list.
      - id: unknown_flag
        type: u1
        doc: |
          Decoded into the element at +0x0d, copied around by the container,
          and never inspected. The only instruction in the binary that touches
          that offset as a field is the copy inside push_back at 0x1b0eb14. The
          byte must be present; what it was meant to mean is unrecoverable from
          this build.

          The decoded element is {string name at +0x0, u32 principal at +0x8,
          this pair at +0xc and +0xd}, the string object being eight bytes with
          its character pointer at +0x4. That layout is what fixes these two
          bytes as the pair, rather than either of them being something wider.
      - id: session
        type: session_search_result

  session_search_result:
    doc: |
      Decoder 0x14a3608. SHARED WITH 0x2A: this is also what SearchSessions
      and GetSession answer with, one per session.

      Note the properties are two plain u4 each, not the 0x20-byte variant
      records the client uses internally.

      Whatever describes a session to the client -- this, or a contact's
      session -- goes through 0x13aa0f4, which looks up slot identifiers 3, 4,
      5 and 6 and logs a named complaint for each one it cannot find before
      deriving the free counts from them. All four must be present.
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

  # ---------------------------------------------------------------- 0x73
  # AC2RomeLeaderboard -- the single-player leaderboard behind Virtual Training
  # and the other timed challenges.
  #
  # The identifier is read out of EBOOT.elf's own registration site: 0x275abc
  # passes a literal li r5,115 to the registration helper at 0x7410a8, and the
  # constructor it registers (0x70408) tags its operator new with
  # AC2RomeLeaderboardProtocolDDL.h line 119. The dispatcher at 0x705f0 bounds
  # the method id at 0..5 -- six methods, matching the DDL.
  #
  # ref/acb-rdv's RMCP.cs puts this protocol at 0x77. That is wrong for this
  # build: nothing in either binary registers 119, and 0x77 is not a protocol
  # here at all. Method and field names below are recovered from EBOOT.elf's
  # embedded DDL (docs/ddl/EBOOT.ddl.md), not adopted from anywhere.
  #
  # ONLY METHOD 1 HAS EVER BEEN SEEN ON THE WIRE -- a burst of 23 calls just
  # after the Project Legacy sync, on the single-player connection. The five
  # reading methods below are the DDL's declarations laid out under this
  # build's flat convention (a DDL structure is just its fields, a list is a u4
  # count followed by that many elements), which is established on 0x79 and
  # 0x6C but has never been exercised here in either direction. Treat every
  # type below except ac2_rome_submit_stats_request as believed, not confirmed.

  ac2_rome_submit_stats_request:
    doc: |
      Method 1, SubmitStats. Declared as returning nothing, and the client
      behaves that way -- it fires and never looks, with an identical cadence
      whether the call errored or not.

      Every captured call sends an empty friend list, so the observed body is a
      flat 12 bytes and no identifier has ever appeared in one.
    seq:
      - id: mission_type
        type: u4
        doc: |
          Which board. What the values select is not established: there is no
          table of them in the binary and no name for one anywhere.
      - id: friend_ids
        type: quazal_types::u4_list
        doc: |
          Empty in every captured call. What the client would do with a
          non-empty one is unknown -- the reading methods that would care take
          their own list.
      - id: time_in_milliseconds
        type: u4
        doc: |
          The figure being submitted. The DDL's own name for it is the only
          reason this server ranks ascending; whether every mission_type carries
          a time rather than a score has not been checked.

  ac2_rome_statboard_entry:
    doc: |
      The DDL's StatboardEntry -- a player, their name and their figure, flat,
      with no structure header.
    seq:
      - id: player_id
        type: u4
      - id: player_name
        type: quazal_types::qstring
        doc: |
          Must not be empty. The client resolves a row's principal through
          SonyNP (0x53) and formats the row around what comes back; a principal
          it cannot resolve is the crash already recorded against the
          HermesPlayerStats leaderboards, so this server drops nameless rows
          rather than sending them.
      - id: score
        type: u4

  ac2_rome_leaderboard_entry:
    doc: The DDL's LeaderboardEntry -- a rank wrapped around a StatboardEntry.
    seq:
      - id: rank
        type: u4
      - id: entry
        type: ac2_rome_statboard_entry

  ac2_rome_player_list_request:
    doc: |
      Methods 2 (GetFriendScores) and 3 (GetPlayerRanks). The same request,
      answered differently: 2 replies with statboard entries and no ranks, 3
      with ranked ones.
    seq:
      - id: mission_type
        type: u4
      - id: player_ids
        type: quazal_types::u4_list

  ac2_rome_statboard_response:
    doc: Method 2's reply.
    seq:
      - id: num_entries
        type: u4
      - id: entries
        type: ac2_rome_statboard_entry
        repeat: expr
        repeat-expr: num_entries

  ac2_rome_leaderboard_response:
    doc: The reply methods 3, 5 and 6 share.
    seq:
      - id: num_entries
        type: u4
      - id: entries
        type: ac2_rome_leaderboard_entry
        repeat: expr
        repeat-expr: num_entries

  ac2_rome_ranks_count_request:
    doc: Method 4, GetRanksCount.
    seq:
      - id: mission_type
        type: u4

  ac2_rome_ranks_count_response:
    doc: How many players hold a score on the board.
    seq:
      - id: count
        type: u4

  ac2_rome_get_ranks_request:
    doc: |
      Method 5, GetRanks -- one page of a board. The DDL declares the window as
      a ResultRange, which is the {offset, size} pair the News calls already
      use, so result_range above is reused rather than redeclared.
    seq:
      - id: mission_type
        type: u4
      - id: range
        type: result_range

  ac2_rome_ranks_near_player_request:
    doc: |
      Method 6, GetRanksNearPlayer -- a window of the board centred on one
      player. A player with no score on the board gets the head of it from this
      server rather than an empty reply, which is a serving convention, not
      protocol: an empty reply is a blank screen.
    seq:
      - id: mission_type
        type: u4
      - id: player_id
        type: u4
      - id: count
        type: u4

  # ---------------------------------------------------------------- 0x76
  # Virgin -- a per-session report the multiplayer game makes about itself.
  #
  # PRESENT ONLY IN THE 01.05 TITLE UPDATE. The disc build has no trace of it:
  # the update's mp_scimitar_fin.elf carries the source path
  # d:/assassin/147/tu4/.../online/virgin/VirginProtocolDDL.h, "tu4" being the
  # title update, and the disc build does not. The identifier is read the same
  # way as every other: the update's registration helper 0x1445bd4 takes the id
  # in r5 and a thunk at 0x35b3a0 calls it with a literal li r5,118, from its
  # own site outside the sequence that registers the eight stock Hermes
  # protocols. Constructor 0x78b208; dispatcher vtable[23] at 0x78aec0, which
  # compares the method id against 0x8001 and errors on anything else -- one
  # method, matching every call observed.
  #
  # There is NO embedded DDL tree for it, so the method and field names are not
  # recoverable from these binaries; a string search for them across all four
  # comes back empty. The names are adopted from acb-docs. The LAYOUT is this
  # project's own: all 19 captured bodies
  # (internal/services/testdata/virgin_bodies.hex) are exactly 44 bytes and
  # decode under it with nothing left over.
  #
  # There are no reading methods anywhere to pair with it. This is telemetry in
  # the plain sense: nothing in the game consumes what is stored.

  virgin_information_request:
    doc: |
      SendVirginInformation, the protocol's one method. Returns nothing.

      The client sends two of these per session: an OPENING report with `end`
      zero and no outcome, and a CLOSING report repeating the same pid and
      session_id with `end` filled in. That pairing, rather than the field
      widths alone, is what identifies the fields -- a wrong width would still
      parse 44 bytes and would not produce values that agree with each other
      across the pair.
    seq:
      - id: pid
        type: u4
        doc: |
          The caller's own principal -- 65536 from one console and 65537 from
          the other, matching the session each arrived on. Filed under the
          session regardless; a report naming another player is logged as worth
          seeing rather than obeyed.
      - id: session_id
        type: u8
        doc: |
          Which session. Observed as 2, 3, 10 and 20 -- small, sequential
          values, and the same value from both consoles for the same match,
          which is what makes it a server-side session identifier rather than
          anything client-local. Not unique across a server restart: 3 was
          reused hours apart. This server upserts on (principal, session_id) so
          the closing report lands on the opening row.
      - id: begin
        type: quazal_types::datetime
        doc: |
          When the session started. **Confirmed as a packed Quazal datetime**,
          not merely named one: decoding all 19 captured values under
          quazal_types::datetime gives 2026-08-24 21:23 through 2026-08-25
          07:10, which are the capture's own dates and times, and each
          open/close pair is minutes apart in the right direction.

          This server stores the packed word as it arrived rather than a
          converted time: nothing reads it back, and keeping the number that
          was sent leaves the decode reversible.
      - id: end
        type: quazal_types::datetime
        doc: |
          Zero on the opening report, filled on the closing one -- which is how
          this server tells the two apart.
      - id: host
        type: u1
        doc: |
          Whether this console hosted. Observed true for exactly one of the two
          consoles per session, which is the agreement that identifies it.
      - id: has_quit
        type: u1
        doc: |
          Set on a closing report from a player who left early. Observed only on
          closes, never on an open.
      - id: unique_player_max
        type: s4
        doc: |
          How many distinct players the session saw. Observed as 2 on every
          report except the three closes that carry has_quit, where it is 0 --
          see game_mode.
      - id: game_mode
        type: s1
        doc: |
          Which mode. Observed as 2, 7, 8 and 13, preserved between a session's
          opening and closing reports -- EXCEPT on the three closes that carry
          has_quit, where the value becomes 4 and unique_player_max drops to 0
          at the same time. So a quit report either describes a different thing
          in these two fields or blanks them; which is not established, and it
          is the one place the captured bodies do not simply agree with
          themselves. See docs/proto-open-questions.md.
      - id: platform
        type: s1
        doc: |
          Zero on all 19 bodies. The name is adopted and nothing has ever varied
          it, so nothing about it is established beyond the byte being there.
      - id: score
        type: s4
        doc: |
          The player's score for the match. Zero on every opening report and on
          every close that carries has_quit; 3450, 500 and 100 on the finished
          ones.
      - id: kill_number
        type: s4
        doc: |
          Kills for the match, on the same reports that carry a score. Observed
          as 2 and 10.

  # ---------------------------------------------------------------- 0x2A
  # GameSession
  #
  # A session is described to the client by session_search_result, declared
  # under 0x72 below because a contact's session is the same structure and the
  # same client-side decoder. Both this protocol's search and its GetSession
  # answer with it; it is shared, not ContactsExtensions'.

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

  abandon_session_request:
    doc: |
      Method 23. The same body as LeaveSession and served by the same handler:
      what distinguishes the two is who is leaving, not what they send. It is
      the commoner of the pair by a long way -- 70 calls against LeaveSession's
      9 across the captures -- because it is what the client sends when it
      gives up on a session it was hosting or trying to join, which is the
      ordinary end of a PLAY NOW attempt.
    seq:
      - id: key
        type: quazal_types::session_key

  migrate_session_request:
    doc: |
      The session being handed to a new host. It names only the session: the
      caller is the successor, so an outgoing host cannot nominate anyone here.
      Four calls captured, all with a type identifier of 1.
    seq:
      - id: key
        type: quazal_types::session_key

  migrate_session_response:
    doc: |
      The key back, unchanged. NOT MEASURED against the retail server: the one
      captured reply is this server's own, and whether the client reads it at
      all is unsettled -- its response dispatcher at 0x14a3db0 indexes a jump
      table by method - 1, and entry 3 has never been disassembled. The shape
      is ref/acb-rdv's. It is sent rather than left empty because the two
      failure modes are not symmetric: a decoder that reads nothing ignores
      eight trailing bytes, where one that expects a key reads past the end of
      an empty body.
    seq:
      - id: key
        type: quazal_types::session_key

  get_session_request:
    doc: |
      One session by key. NEVER OBSERVED -- not one call in any of the 62 rdv
      captures. A joiner never needs it: the search result it picked already
      carries the host's addresses, so there is nothing left to ask for. The
      layout is the implementation's and ref/acb-rdv's, not a measurement, and
      so is everything the server does with it -- the full-session refusal in
      internal/services/gamesession.go has never run against a real client.
    seq:
      - id: key
        type: quazal_types::session_key

  get_session_response:
    doc: |
      One session described the way a search describes one, through the same
      client-side decoder. Unobserved for the same reason as the request.
    seq:
      - id: session
        type: session_search_result

  search_sessions_request:
    doc: |
      Method 7, and the busiest call in the whole protocol: 2,908 in the
      captures and 16,380 across runtime/logs. A client looking for a game
      sends one of these per rung of its search plan, several times a second,
      and every session it ever joins it found here -- GetSession is never
      sent at all.
    seq:
      - id: type_id
        type: u4
        doc: |
          Which kind of gathering to search, the same identifier CreateSession
          stamps on a session and session_key carries afterwards. Always 1 on
          every call captured, in both directions, so nothing has ever
          distinguished two kinds.
      - id: query_mode
        type: u4
        doc: |
          Attribute 0, lifted out of the parameter list below and into the
          request header by the client itself at 0x13b607c -- see
          quazal_types::session_property, and note the client refuses to search
          while it is still zero, so this word is never 0 on the wire.

          MEASURED AS 1 AND 2 ONLY: 109 and 2,799 of the 2,908 captured calls.
          Its parity is what carries meaning -- odd for a caller that has no
          session yet, even for one that already has -- because the 01.05
          client computes it as `base + 2 * SearchStrategy` from the mode's
          settings document, so a served strategy of 1 would make the same two
          states read 3 and 4. No capture has ever shown a 3 or a 4, which
          says only that the strategy served while these were taken was 0; the
          server must still read the parity rather than compare against
          particular values.
      - id: num_parameters
        type: u4
        doc: |
          Seven to ten, in every call captured. It varies because the search
          RELAXES: the strictest rung emits the language and country filters
          and the loosest drops them.
      - id: parameters
        type: quazal_types::session_property
        repeat: expr
        repeat-expr: num_parameters
        doc: |
          The criteria a session must satisfy, flat {id, value} pairs -- the
          SearchSession container of quazal_types::session_attribute, which is
          almost disjoint from the set a session carries. Measured over 2,908
          calls: 0x6c, 0x6b, 0x6e, 0x64, 0x69, 0x6a and 0x70 on every single
          one; 0x68 (country) on 2,427; 0x67 (language) on 1,004; and 0x6d on
          2,799 -- exactly the calls whose query_mode is 2 and no others, which
          is the first measurement of the "only in query mode 2" rule. Slot
          identifiers 3, 4, 5 and 6 never appear here, and neither does the
          level band 0x66: 0x69 and 0x6a bound the session's 0x66 instead.
    doc-ref: ../docs/play-now-lifecycle.md

  search_sessions_response:
    doc: |
      Every matching session. The bytes measured here are this server's own --
      no retail reply was ever captured -- but the client consumes them through
      its decoder at 0x14a3608 and goes on to join what comes back, so the
      layout is confirmed by acceptance rather than merely asserted. Of 2,653
      captured replies, 1,857 carried no sessions at all, 676 carried one and
      120 carried two; an empty list is the ordinary answer, not a failure, and
      the client simply moves to its next rung.
    seq:
      - id: num_results
        type: u4
      - id: results
        type: session_search_result
        repeat: expr
        repeat-expr: num_results

  remove_participants_request:
    doc: |
      The inverse of AddParticipants, and NOT ITS MIRROR: one list, not the
      public and private pair. Nothing says which pool a principal was in, so
      the server has to drop the named principals from both. Seven calls
      captured, each naming exactly one principal.
    seq:
      - id: key
        type: quazal_types::session_key
      - id: participants
        type: quazal_types::u4_list

  send_invitation_request:
    doc: |
      INFERRED FROM THE IMPLEMENTATION, never seen on the wire: every capture
      this project holds is a PLAY NOW session between two consoles, and
      nothing in one invites anybody. The layout is what
      internal/services/gamesession.go reads and what ref/acb-rdv writes.

      The server holds the invitation rather than pushing it: the recipient
      finds out at its next GetInvitationsReceived.
    seq:
      - id: key
        type: quazal_types::session_key
      - id: recipients
        type: quazal_types::u4_list
      - id: message
        type: quazal_types::qstring

  get_invitations_received_request:
    doc: |
      INFERRED, never captured. A session type to filter on -- 0 meaning any,
      by the same convention the search header uses -- and a paging window,
      which is the {offset, size} ResultRange the News calls already carry, so
      result_range above is reused rather than redeclared.
    seq:
      - id: session_type
        type: u4
      - id: range
        type: result_range

  get_invitations_received_response:
    doc: INFERRED, never captured. Most recent first.
    seq:
      - id: num_invitations
        type: u4
      - id: invitations
        type: invitation_received
        repeat: expr
        repeat-expr: num_invitations

  invitation_received:
    doc: |
      One pending invitation, and the shape AcceptInvitation echoes back whole
      to say which one was taken. INFERRED, never captured in either direction.
    seq:
      - id: key
        type: quazal_types::session_key
      - id: sender_principal
        type: u4
      - id: message
        type: quazal_types::qstring
      - id: created
        type: quazal_types::datetime
        doc: |
          When the invitation was sent, packed the way every other Quazal date
          is. It is what orders the list; nothing else is known to read it.

  accept_invitation_request:
    doc: |
      The invitation being accepted, echoed back in full. INFERRED, never
      captured.

      Accepting only clears the invitation. It does not join the session on the
      caller's behalf -- the host addresses a joiner needs come from a session
      description, and the client has to ask for one itself.
    seq:
      - id: invitation
        type: invitation_received

  # ---------------------------------------------------------------- 0x78
  # UplayWin. The only route by which a purchase reaches the game: the browser
  # overlay buys over HTTP in a separate process and never hands the result
  # back in band, so the game re-asks here at the next start.

  get_rewards_request:
    doc: |
      Recorded here as taking no arguments, which was wrong -- that was read
      off an empty capture of method 11 and attributed to the wrong method.
      GetRewards sends a paging window and two strings.

      There is no DDL tree for UplayWin in any binary, so none of the names
      below is recovered from this game: offset and count are descriptive, and
      the two strings carry names adopted from acb-docs' GetRewards, whose
      {u32, u32, string, string} matches this request.
    seq:
      - id: offset
        type: u4
        doc: Observed as 0.
      - id: count
        type: u4
        doc: Observed as 100.
      - id: sort_expression
        type: quazal_types::qstring
        doc: |
          How the server should order the reply. Observed as the literal "Code"
          on every call, which is what a sort key would look like and is the
          only reason the observed value makes sense. Name adopted from
          GetRewards; it was `kind` here. Never varied, so no server-side
          effect has been observed.
      - id: culture_name
        type: quazal_types::qstring
        doc: |
          The culture to localise the reply into. Name adopted on the same
          GetRewards match -- it was `identifier` -- and the name is all that is
          adopted: this project never characterised the value the field
          actually carries.

          The 2026-08-22 search is kept so it is not re-walked. There is no DDL
          tree for UplayWin in any binary (binaries.md), so there was nothing to
          recover a name from, and no distinct allocation-tag string for a
          GetRewards request builder the way GameInfo's TaskRDV_GetFileList had
          one. A search for the address of the literal "Code" (sort_expression's
          constant) cross-referenced to exactly one lis/addi site, and that site
          sits inside unrelated floating-point constant-table code rather than a
          string load -- almost certainly a coincidental opcode match. Static
          reading is exhausted; a live capture with the value varied is the next
          step, per methodology.md §2.8.

  get_rewards_response:
    seq:
      - id: num_rewards
        type: u4
      - id: rewards
        type: uplay_reward
        repeat: expr
        repeat-expr: num_rewards

  uplay_reward:
    seq:
      - id: code
        type: quazal_types::qstring
      - id: name
        type: quazal_types::qstring
      - id: description
        type: quazal_types::qstring
      - id: value
        type: u4
      - id: reward_type_name
        type: quazal_types::qstring
      - id: game_code
        type: quazal_types::qstring
      - id: num_platforms
        type: u4
      - id: platforms
        type: uplay_reward_platform
        repeat: expr
        repeat-expr: num_platforms

  uplay_reward_platform:
    seq:
      - id: platform_code
        type: quazal_types::qstring
      - id: purchased
        type: u1

  # Method 11 is called at startup, before anything else on this protocol,
  # with an empty body -- so it genuinely takes no arguments. Its RETURN type
  # is not established: no DDL tree names it and the PC reference server never
  # implements it. What is known is that leaving it unanswered is followed by
  # the game reporting the Uplay server unavailable, so it has to be served.
  # internal/services/uplaynews.go keeps the reply selectable for that reason.

  # ---------------------------------------------------------------- 0x79
  # ACBProxyGameProfile -- the Assassin's Creed: Project Legacy link.
  #
  # Method names are recovered from the client's own DDL in EBOOT.elf. This is
  # a *proxy*: the console never speaks to Facebook, it asks Ubisoft's server
  # for the numbers the Project Legacy canvas app owned.
  #
  # Reachable only from "Sync to AC: Project Legacy" on the Animus Facebook
  # page, which title update 01.01 is what makes appear; on 01.00 the menu
  # entry is gated off and none of these is ever sent, though the protocol is
  # registered at connect either way.
  #
  # Everything here is flat: primitives are written straight into the stream
  # (0x6E7F48), a list is a u4 count followed by that many elements with no
  # per-element header (0x15E6060), and a DDL structure is just its fields
  # (ContractType at 0x6033C4 writes two u4s and nothing else).
  #
  # The order the client sends them is fixed by a 17-entry jump table at
  # 0x1D8970, one call in flight at a time, each waiting for its predecessor:
  #
  #     1 (only when the save carries no sgid), 3, 4, 6, 5, 2, then 8 and 7
  #
  # Every returned figure is a LIFETIME TOTAL, never an increment. The game
  # keeps its own copy in the save and acts only on the difference, so a value
  # that does not increase does nothing. See ../docs/facebook.md.

  register_save_game_request:
    doc: |
      Which save file is being linked: its slot, its display name and when it
      was last written, read off the save-slot descriptor at 0x9F2FA8. The
      fields exist so the proxy can tell one save from another; nothing
      client-side decides anything on them.
    seq:
      - id: display_index
        type: s1
      - id: label
        type: quazal_types::qstring
      - id: last_save_time
        type: u4

  register_save_game_response:
    doc: |
      The handle the server assigns to that save. Tested for nothing but being
      non-zero (0x9F2F44, 0xA04814): not range-checked, not an index, never
      interpreted. Zero leaves the page on FacebookNotLinked and no further
      call is ever made.
    seq:
      - id: sgid
        type: u8

  # Methods 2, 5 and 9 echo the handle back. Methods 3, 4 and 6 take no
  # arguments at all.
  acpl_sgid_request:
    seq:
      - id: sgid
        type: u8

  get_acpl_cash_response:
    doc: |
      Florins earned in Project Legacy, as a lifetime total. Commit (0x9DD230)
      carries the increase over the stored figure and either pays it into the
      purse or banks it in the save's persisted CashFacebook field when no
      character is active.
    seq:
      - id: cash
        type: u4

  get_acpl_collections_response:
    doc: |
      Mnemonic sets completed -- and the switch that grants both capes.
      Effectively boolean whatever number is sent: the render at 0xA04868 only
      asks whether it exceeds the stored value and writes the literal 1 when it
      does, after which commit (0x9DD220) calls SetVenetianCape(true) and
      SetMediciCape(true) at 0x9DD638 and 0x9DD644.

      Those two setters have exactly one caller each in the whole executable,
      which is that function: this sync is the only thing in the game that can
      set them. The grant is one-shot per save and cannot be undone from the
      server.
    seq:
      - id: collections
        type: u4

  get_acpl_landmarks_response:
    doc: |
      A bitmask over the game's own landmark table, one bit per entry
      (0xA04CC4 tests 1 << index). A set bit means that landmark was bought in
      Project Legacy; commit (0x9DD284) pays out that entry's own Reward, which
      comes from the shipped game data rather than from the server. This is a
      second and itemised source of florins, independent of get_acpl_cash.
    seq:
      - id: landmarks
        type: u4

  get_acpl_contracts_response:
    doc: |
      The same idea over the contract table. A contract is a Brotherhood
      recruit assignment: commit (0x9DD2C0) splits the entry's XP evenly among
      the recruits assigned to it and adds its Reward to the florins.
    seq:
      - id: contracts
        type: u4

  get_acpl_assassins_response:
    seq:
      - id: num_assassins
        type: u4
      - id: assassins
        type: acpl_assassin
        repeat: expr
        repeat-expr: num_assassins

  acpl_assassin:
    doc: |
      One recruit's standing. The id is matched against
      ACFacebookAssassinEntry.Index in the game's own table (0xA04BC4) and an
      id no entry carries is ignored. The xp is a cumulative total, not an
      increment: commit (0x9DD548) gives the recruit xp minus whatever it has
      already applied, through the game's ordinary experience call, so it
      raises the recruit's level in the Brotherhood roster.
    seq:
      - id: id
        type: u4
      - id: xp
        type: u4

  update_assassins_request:
    doc: |
      The game reporting its own recruits back, built at 0x9DCE60. The reply is
      read by nothing -- the wait state needs only the call to settle.
    seq:
      - id: sgid
        type: u8
      - id: num_assassins
        type: u4
      - id: assassins
        type: assassin_type
        repeat: expr
        repeat-expr: num_assassins

  assassin_type:
    doc: Nine u4s, in this order. Reply ignored.
    seq:
      - id: armor
        type: u4
      - id: id
        type: u4
      - id: gear
        type: u4
      - id: gender
        type: u4
      - id: icon
        type: u4
      - id: level
        type: u4
      - id: name
        type: u4
      - id: weapon
        type: u4
      - id: xp
        type: u4

  update_contracts_request:
    doc: |
      Two bitmasks over the same contract-table indices, built at
      0x9DCDE4-0x9DCE1C: a bit in contract_unlock means the assignment exists,
      a bit in contract_success means its state is 3, completed. Reply ignored.
    seq:
      - id: sgid
        type: u8
      - id: contract_unlock
        type: u4
      - id: contract_success
        type: u4

  update_save_game_request:
    doc: The game saying its save was written again. Reply ignored.
    seq:
      - id: sgid
        type: u8
      - id: last_save_time
        type: u4

enums:
  variant_type:
    0: empty
    1: int32
    2: int64
    3: double
    4: double_alt
    5: string
