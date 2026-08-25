# Proto coverage

Every field in every `.ksy` file, sorted into three buckets: **fully understood** (purpose is
stated as game logic, notification or authentication, backed by a binary address or an observed
capture), **believed to be understood** (a purpose is stated, but the evidence is an inference —
from another Quazal title, from the PC community server at `ref/acb-rdv`, or from a plausible
reading of the surrounding code that stops short of a consuming instruction), and **completely
unknown** (the byte layout parses, but no purpose is documented anywhere, or the existing docs say
outright that it is unresolved).

This exists so a question like "which fields have never been looked at" has an answer without
re-reading seven Kaitai files and a dozen `docs/*.md` pages side by side. It is a snapshot, not a
substitute for [`field-semantics.md`](field-semantics.md) — that document is still the primary
source and carries the actual evidence; this one is the index over it, plus the fields
`field-semantics.md` never got to.

Shared primitives (`quazal_types.ksy`) are categorized once at their definition, not re-litigated
at every call site in `rmc_bodies.ksy`. Where a primitive's *wire shape* is solid but its *usage
context* at a given call site is what is unknown — the station-URL round-trip case documented in
[`bootstrap.md`](bootstrap.md) is the running example — that is noted against the primitive rather
than invented as a separate finding per call site.

## Summary

**Recount, 2026-08-22.** The table below was wrong: it claimed 11 `quazal_types.ksy` +
17 `rmc_bodies.ksy` "believed" fields (38 total), but a direct grep of the tier label actually
written on each row of the per-file tables finds 31 "Believed to be understood" rows, not 38 (a
raw `grep -c` of the label says 32, but one of its matches is this summary table's own column
header, not a row). The
numbers below are that direct count, one row of a per-file table = one count, for every category in
every file — not just the column that was known to be wrong — so a stale "fully understood" or
"completely unknown" figure doesn't survive alongside the corrected one. The completely-unknown
column was already right: it summed to 18 at the time, matching the independently-maintained punch list later in
this document, which is the cross-check that this recount is the trustworthy one.

**Re-verified 2026-08-25** and still correct. That day moved two `quazal_types.ksy` rows in
opposite directions — `0x67` from believed to fully understood (its value proven to be the PS3
system language id), `0x70` from fully to believed (what sets its initial value turns out not to be
known) — so the counts below are unchanged: a direct recount of the per-file table still gives 49
rows, 36 / 10 / 3.

| File | Total rows | Fully understood | Believed to be understood | Completely unknown |
|---|---:|---:|---:|---:|
| `prudp_packet.ksy` | 25 | 23 | 2 | 0 |
| `rmc_message.ksy` | 16 | 16 | 0 | 0 |
| `quazal_types.ksy` | 49 | 36 | 10 | 3 |
| `rmc_bodies.ksy` | 147 | 123 | 16 | 8 |
| `npticket.ksy` | 22 | 16 | 5 | 1 |
| `cxb_archive.ksy` | 17 | 16 | 1 | 0 |
| `scimitar_container.ksy` | 10 | 9 | 1 | 0 |
| **Total** | **286** | **239** | **35** | **12** |

**Updated same day, after the recount above.** A binary-reading pass against the completely-unknown
punch list (below) resolved three `rmc_bodies.ksy` fields to fully understood
(`get_item_request.unknown`, `get_file_list_request.min_elements`/`max_elements` — see
`field-semantics.md`) and moved three more to believed to be understood
(`sce_np_id.padding`/`unknown_opt`/`reserved`, on external corroboration from RPCS3's own
`SceNpId` reconstruction). `rmc_bodies.ksy`'s row counts above reflect that: 118→121 fully
understood, 12→15 believed, 14→8 completely unknown. The other files are untouched by this pass.

**Updated 2026-08-23**, when News method 9 (GetNewsMessages) was read out of the multiplayer
binary and implemented (see [services.md](services.md)'s News section): three rows added for
`news_messages_request.ids`, `news_message.header` and `news_message.body`, the first two fully
understood, the body believed to be understood (its purpose is inferred from the class name and
completion event; no drawing consumer found). `rmc_bodies.ksy` 144→147 rows, 121→123 fully
understood, 15→16 believed.

**Updated 2026-08-24.** `news_message.body` moves to fully understood: a multi-item feed whose
bodies were worded differently from their titles put those bodies on the console's news screen, so
the field's purpose is observed rather than inferred. No drawing code was located — this is a
behavioural confirmation, which is what §5 asks for when static reading has run out.
`rmc_bodies.ksy` 123→124 fully understood, 16→15 believed.

**Updated 2026-08-24, later the same day**, when the three leaderboard calls (`HermesPlayerStats`
methods 4, 5 and 6) got their Kaitai bodies after the ME-button hang was run down in the update
binary (see [leaderboards.md](leaderboards.md)). Ten rows added: eight fully understood
(`leaderboard_board`, both requests' ranged fields, method 6's queries and names, and the shared
response's rows and `board_total` — the trailing u32's consumer is now an established address, not
a proximity inference), two completely unknown (each request's hard-zeroed trailing `i32` pair,
punch list #13/#14). One existing row upgraded from believed to fully understood on a consumer
found in the same pass: `stat_container.player_name`, which the ME completion's own-row search
compares against the local profile (`0x276ec8`). `stat_entry.rank`, already fully understood, had
its purpose corrected to the row's *own* ordinal — the old text said "the first row of the page".
`rmc_bodies.ksy` 147→157 rows, 124→133 fully understood, 15→14 believed, 8→10 completely
unknown; 133+14+10 reconciles against a direct row count of the section.

Counts are of table rows, not of underlying wire fields — a row that groups several fields sharing
one piece of evidence (`result_range.offset / size`, an enum's whole named-value set) counts once,
the same way the punch list and the per-file tables already present them. This is a different, more
conservative convention than the one the previous version of this table claimed to use (individual
`seq`/`instances` entries); recomputing under that finer-grained convention was not attempted here
because several of its edge cases (how much an enum value set or a grouped row is worth) were never
written down precisely enough to reproduce, which is itself most of why the old numbers had drifted.
Row count is unambiguous and directly checkable with `grep -c` against each file's table, which is
the property that matters for keeping this table honest going forward.

---

## `prudp_packet.ksy`

Transport layer. Confirmed against captures per `protos/README.md`; `docs/transport.md` is the
primary cross-reference.

| Type | Field | Category | Purpose | Citation |
|---|---|---|---|---|
| `prudp_packet` | `source_vport` | Fully understood | Authentication/routing. Identifies which of the two independent virtual connections (player/telemetry) and stream type the packet belongs to; used to match acks and demux sequence counters. | `transport.md` "Virtual ports"; `.ksy` comment |
| `prudp_packet` | `dest_vport` | Fully understood | Routing. Destination virtual port. | `transport.md` "Virtual ports" |
| `prudp_packet` | `type_and_flags` | Fully understood | Game logic. Packet type (SYN/CONNECT/DATA/...) plus reliability flags; drives client dispatch and retransmission. | `transport.md` "Types"/"Flags"; `0x14569e8` |
| `prudp_packet` | `connection_session_id` | Fully understood | Authentication. Identifies the logical session on a virtual port; a CONNECT with a differing session id is rejected (`0x80050009`) and the connection closed. Unrelated to `quazal_types.ksy`'s `session_key.session_id`, the 4-byte game-session instance id. | `transport.md` "Three gates"; `0x146c3ac` |
| `prudp_packet` | `signature` | Fully understood | Authentication. Connection signature the peer must echo; server derives it from `(udp_port<<16)\|ipv4`, no stored state. | `transport.md` "The connection signature is our own address"; `0x1422410` |
| `prudp_packet` | `sequence_id` | Fully understood | Game logic/reliability. Per-substream sequence number (player/telemetry × reliable/unreliable = four counters) gating delivery order and reassembly. | `transport.md` "Sequence numbering"; `0x146c664`/`0x146c408` |
| `prudp_packet` | `connection_signature` | Fully understood | Authentication. Present on SYN/CONNECT; server's own signature returned at SYN, expected quoted back afterward. | `transport.md` "Connection lifecycle" |
| `prudp_packet` | `part_number` | Fully understood | Game logic. Fragment index of a multi-packet RMC message; numbered from 1, final fragment is 0. | `transport.md` "Fragmentation"; `.ksy` doc |
| `prudp_packet` | `payload_size` | Fully understood | Structural length prefix — explicit payload length when packets share a datagram. | `transport.md` "Packet layout" |
| `prudp_packet` | `payload` | Fully understood (framing; contents opaque by design) | Game logic/authentication. Carries encrypted (secure stream) or plaintext RMC/handshake payload. | `transport.md` "Payload"; `payload_layout` doc comment |
| `prudp_packet` | `checksum` | Fully understood | Integrity. Formula and seed fully reconstructed, confirmed against 219 packets. | `transport.md` "Checksum" |
| `vport` | `stream` (instance) | Fully understood | Routing. High nibble; selects stream type, determines encryption and framing rules. | `transport.md` "Virtual ports"; `0x1443170` |
| `vport` | `port` (instance) | Fully understood | Routing. Low nibble; port 15 is the player connection, 14 telemetry. | `transport.md` "Virtual ports" |
| `payload_layout` | `compression_count` | Fully understood | Game logic. Zero means the remainder is stored, nonzero means one zlib stream follows. | `transport.md` "Payload"; `protos/README.md` "Compression" |
| `payload_layout` | `body` | Fully understood | Carries the (optionally compressed) RMC message or handshake data. | `transport.md` |
| `connect_payload` | `len_ticket_body` | Fully understood | Structural length prefix. | `.ksy` |
| `connect_payload` | `ticket_body` | Fully understood | Authentication. Opaque blob forwarded verbatim from the client's Kerberos ticket. | `.ksy` doc; `transport.md` "The CONNECT challenge" |
| `connect_payload` | `len_sealed` | Fully understood | Structural length prefix (includes the trailing HMAC). | `.ksy` doc |
| `connect_payload` | `ciphertext` | Fully understood | Authentication. RC4-encrypted `connect_challenge` under the session key. | `transport.md` "The CONNECT challenge" |
| `connect_payload` | `hmac` | Believed to be understood | Authentication (presumed). Read as an integrity/authenticity tag by shape; no citation shows it is actually verified, or names the algorithm. | no consumer citation found |
| `connect_challenge` | `principal` | Fully understood | Authentication. Client's account/session principal identifier. | `transport.md` "The CONNECT challenge" |
| `connect_challenge` | `connection_id` | Believed to be understood | Authentication (presumed). Assumed to be a connection/session identifier tied to the ticket; not traced to a consuming instruction. | no address citation found |
| `connect_challenge` | `challenge` | Fully understood | Authentication. Server must reply with `challenge + 1` to prove it holds the session key. | `transport.md` "The CONNECT challenge" |
| enum `packet_type` (8 values) | — | Fully understood | Game logic. Recovered from the client's packet-name jump table. | `.ksy` comment; `0x14569e8`–`0x1456b68` |
| enum `stream_type` (9 values) | — | Fully understood | Routing. Recovered from the client's string table. | `.ksy` comment; `0x1d31408`–`0x1d31468` |

Flag instances (`flag_ack`, `flag_reliable`, `flag_need_ack`, `has_size`, `flag_v`, `is_encrypted`)
are derived bit tests over `type_and_flags`/`dest_vport` rather than separate wire fields; they are
counted in the totals above as part of the fields they read, not listed separately.

## `rmc_message.ksy`

Call framing. Confirmed against captures. Cross-referenced against `docs/rmc.md`.

| Type | Field | Category | Purpose | Citation |
|---|---|---|---|---|
| `rmc_message` | `len_body` | Fully understood | Structural length prefix. | `.ksy` doc |
| `rmc_message` | `body` | Fully understood | Container for the call. | `.ksy` |
| `message_body` | `protocol_byte` | Fully understood | Authentication/game logic. Bit 7 marks a request; low 7 bits select the protocol, or `0x7F` escapes to an extended id. | `rmc.md` "Framing"; `.ksy` doc |
| `message_body` | `protocol_extended` | Fully understood | Game logic. 16-bit protocol id when the escape is used. | `rmc.md` "Framing" |
| `message_body` | `request` (`request_header`) | Fully understood | See `request_header` rows. | — |
| `message_body` | `response` (`response_header`) | Fully understood | See `response_header` rows. | — |
| `message_body` | `parameters` | Fully understood (framing; contents defined per-method in `rmc_bodies.ksy`) | Game logic. Method arguments/results; layout depends on protocol and method. | `rmc.md`; `protos/README.md` |
| `request_header` | `call_id` | Fully understood | Notification/authentication. Matches a response to its request; must be echoed even on failure. | `rmc.md` "Framing" |
| `request_header` | `method_id` | Fully understood | Game logic. Selects which method of the protocol is invoked; 1-based DDL declaration order. | `rmc.md` "Method identifiers" |
| `response_header` | `success` | Fully understood | Notification. Discriminates the ok/error variant. | `rmc.md` "Framing" |
| `response_ok` | `call_id` | Fully understood | Matches the response to its request. | `rmc.md` |
| `response_ok` | `method_id_with_flag` | Fully understood | Game logic. Bit 15 marks a response; masked to recover the method id. | `rmc.md`; `.ksy` doc |
| `response_error` | `error_code` | Fully understood | Notification. Result/error code (facility + code); several specific codes' UI effects are documented. | `rmc.md` "Result codes"; `.ksy` enum comment |
| `response_error` | `call_id` | Fully understood | Required so the client fails the pending call rather than timing out. | `rmc.md` "Framing" |
| enum `protocol` (30 values) | — | Fully understood | Routing. Selects the handling service; recovered from `SetProtocolID` call sites (`0x1413914`) or from embedded DDL. | `rmc.md`; `field-semantics.md` |
| enum `result_code` (per-value, ~10 named codes) | — | Fully understood | Notification. Generic and specific failure codes; several — the two "tolerated" sign-in codes rendered as success-with-message, the one that actually refuses sign-in, the session-join capacity codes — have a documented UI effect. | `rmc.md` "Result codes"/"Facilities"; `.ksy` enum comment |

## `quazal_types.ksy`

Shared primitives: strings, buffers, lists, dates, station URLs, gatherings and session
properties. Every other file's request/response bodies are built from these. Categorized once
here; see the note at the top of this document about not re-litigating usage sites.

| Type | Field | Category | Purpose | Citation |
|---|---|---|---|---|
| `qstring` | `len_value` | Fully understood | Structural length prefix; the length includes the terminating NUL. | `.ksy` comment; `rmc.md` "string" |
| `qstring` | `value` | Fully understood | Carries whatever text the field is for — a name, a message, a URL — resolved at each use site. | `.ksy`; `rmc.md` |
| `qstring` | `terminator` | Fully understood | Structural — fixed NUL byte, mirrors the writer at `0x1494870`. | `field-semantics.md` "Strings" |
| `buffer` | `len_data` | Fully understood | Structural 32-bit length prefix. | `.ksy` |
| `buffer` | `data` | Fully understood | Opaque payload, meaning resolved at each use site (e.g. `any_data.contents`). | `.ksy` |
| `qbuffer` | `len_data` | Fully understood | Structural 16-bit length prefix, used where the payload is known small. | `.ksy` comment |
| `qbuffer` | `data` | Fully understood | Opaque small payload — e.g. the 36-byte `SceNpId`. | `.ksy`; `field-semantics.md` "SonyNP" |
| `u4_list` | `num_entries` | Fully understood | Structural count. | `.ksy` |
| `u4_list` | `entries` | Fully understood | Game logic — this is how principal identifiers travel as a list. | `.ksy` comment |
| `string_list` | `num_entries` / `entries` | Fully understood | Structural list of strings. | `.ksy` |
| `datetime` | `packed` + 6 derived instances (`second`…`year`) | Fully understood | A date, bit-packed rather than epoch-offset; the bit layout itself is the complete finding — game logic/notification depending on which field carries it (e.g. `last_save_time`). | `.ksy`; `rmc.md` "datetime" |
| `any_data` | `class_name` | Fully understood | Authentication/game logic — names the class the following buffer decodes as; on PS3 this is `SonyNPTicket` at login. | `.ksy` doc; `services.md`:54 |
| `any_data` | `contents` | Fully understood | Carries the class-specific encoded object; opaque here by design, decoded per class name (see `npticket.ksy`). | `.ksy`; `authentication.md`:126 |
| `station_url` | `url` | Fully understood | Notification/routing — how one peer learns where to send packets to another; every key inside is consumed by the sender. | `.ksy` comment (full key breakdown); `bootstrap.md` "Station URL syntax" |
| `station_url_list` | `num_entries` / `entries` | Fully understood | Structural list of addresses. | `.ksy` |
| `gathering` | `id` | Fully understood | Game logic — identifies the gathering (news channel, chat room, session). | `.ksy`; `services.md`:197 |
| `gathering` | `owner_principal` | Fully understood | Authentication — the gathering's creator. | `services.md`:197 |
| `gathering` | `host_principal` | Fully understood | Authentication — the gathering's current host. | `services.md`:197 |
| `gathering` | `min_participants` | Fully understood | Game logic — lower capacity bound. | `.ksy` structural; concrete values inferred from `ref/acb-rdv` |
| `gathering` | `max_participants` | Fully understood | Game logic — upper capacity bound. | `.ksy` structural; concrete values inferred from `ref/acb-rdv` |
| `gathering` | `participation_policy` | Believed to be understood | Game logic — how one joins. Names are the reference server's; only values 1 and 9 are confirmed as what the client itself writes (`SetDefaults` at `0x13d7774`, `NewsChannel::Reset` at `0x13e6e8c`), and no policy enum exists in the binary to corroborate the rest. | `.ksy` comment (explicit) |
| `gathering` | `unknown_policy_argument` | **Completely unknown** | No purpose documented. Layout confirmed by the decoder/encoder pair but nothing in the binary tests the value. | `.ksy` comment (explicit: "not established... nothing in the binary tests any of them") |
| `gathering` | `unknown_flags` | **Completely unknown** | Same as `unknown_policy_argument`. | `.ksy` comment |
| `gathering` | `unknown_state` | **Completely unknown** | Same as `unknown_policy_argument`. | `.ksy` comment |
| `gathering` | `description` | Fully understood | Notification/game logic — display text for the gathering. | `.ksy`; `services.md`:197 |
| `session_property` | `id` | Fully understood | Game logic — selects which of the ~20 matchmaking attributes this is; see `session_attribute` below. | `.ksy` extensive comment |
| `session_property` | `value` | Fully understood | Game logic — its meaning is entirely determined by `id`; that dependency, and what each `id` does with it, is the documented finding. | `.ksy` extensive comment |
| `session_key` | `type_id` | Fully understood | Game logic/routing — the session's type. | `services.md`; `rmc_bodies.ksy` usage (`session_search_result.key` etc.) |
| `session_key` | `session_id` | Fully understood | Authentication/routing — the session instance (the 4-byte game-session instance id; not `prudp_packet`'s `connection_session_id`, an unrelated 1-byte transport substream id). | `services.md` |
| enum `session_attribute` `0x00 query_mode` | — | Fully understood | Game logic — gates whether a search request is valid at all; the client refuses to search while this word is zero. | `.ksy` comment; `0x13b607c` |
| enum `session_attribute` `0x03 max_public_slots` | — | Fully understood | Game logic — capacity; the PUBLIC/RANKED/PRIVATE writer branches differ only in whether the slot count goes to id 3 or 4. | `.ksy` comment |
| enum `session_attribute` `0x04 max_private_slots` | — | Fully understood | Game logic — capacity, private pool. | `.ksy` comment |
| enum `session_attribute` `0x05 current_public_slots` | — | Believed to be understood | Game logic — required on every session a search returns (missing it dereferences absolute address 8 and likely crashes the reader); "current" vs. "max" semantics not independently pinned to a citation the way 3/4 were. | `.ksy` comment (required-attribute list at `0x11afd0`) |
| enum `session_attribute` `0x06 current_private_slots` | — | Believed to be understood | Same reasoning as `0x05`, private pool. | `.ksy` comment |
| enum `session_attribute` `0x32 free_public_slots` | — | Believed to be understood | Game logic — required attribute; "free" is the plausible complement of "current"/"max" but has no dedicated citation. | `.ksy` comment |
| enum `session_attribute` `0x33 free_private_slots` | — | Believed to be understood | Same as `0x32`, private pool. | `.ksy` comment |
| enum `session_attribute` `0x64 opaque_caller_value` | — | Fully understood | Game logic — an opaque u32 chosen by whoever creates the session; not a checksum despite its old name. Echo what the client sent. | `.ksy` comment (explicit, refutes the old "settings archive checksum" theory) |
| enum `session_attribute` `0x65 map` | — | Believed to be understood | Game logic — plausibly the map identifier; appears in the create-session and required-attribute sets, no dedicated consumer citation. | `.ksy` comment |
| enum `session_attribute` `0x66 level_band` | — | Fully understood | Game logic — matchmaking band 0–6 indexing the table at `0x20d1520`; a search with no restriction spans the whole range. | `.ksy` comment (extensive) |
| enum `session_attribute` `0x67 language` | — | Fully understood | Game logic — the matchmaking language filter, beside country and level band. Named from the settings archive (a rung emits it exactly when its `Language` attribute is true) and its value proven to be the PS3 system language id by experiment: switching the console from English to French moved it from 1 to 2 while country held at 17. | `.ksy` comment; `0x15e7bc`; `docs/play-now-lifecycle.md` §5 |
| enum `session_attribute` `0x68 country_index` | — | Fully understood | Game logic — ISO-3166 country index into the 111-pointer table at `0x21aa12c` ([0] is the empty string; 110 countries). | `.ksy` comment; `0x21aa12c`, `0x14d238` |
| enum `session_attribute` `0x69 level_band_minimum` | — | Fully understood | Game logic — search bound on `0x66`. | `.ksy` comment |
| enum `session_attribute` `0x6a level_band_maximum` | — | Fully understood | Game logic — search bound on `0x66`. | `.ksy` comment |
| enum `session_attribute` `0x6b constant_one` | — | Fully understood | Game logic — a live equality filter with exactly one legal value; a session missing it matches nothing. Both emit sites build it from a compiled-in `li r4,1`, so there is no source behind it to identify. | `.ksy` comment; `0x11b128`; `0x15d7f0`, `0x15eb74` |
| enum `session_attribute` `0x6c game_mode` | — | Believed to be understood | Game logic — plausible name; appears in both the create-session and search-criteria sets, no dedicated consumer citation. | `.ksy` comment |
| enum `session_attribute` `0x6d required_free_slots` | — | Believed to be understood | Game logic — computed as `maxPlayers - N` and compared against free slots; the `.ksy` itself flags the name as possibly inverted and asks that the sense be re-derived before a matcher relies on it. | `.ksy` comment (explicit caveat); `0x14d4f8`, `0x14d63c` |
| enum `session_attribute` `0x6e session_type` | — | Fully understood | Game logic — 0 ranked / 1 public / 2 private; independently confirms privacy is the slot split, not a flag. | `.ksy` comment; `0x14b7c8` |
| enum `session_attribute` `0x6f session_flags` | — | Believed to be understood | Game logic — a host-owned, byte-wide flag word republished to participants when bit 0 changes; the mechanism is established but what bit 0 *means* in game terms is not. | `.ksy` comment; `0x13aa0f4`, `0x13a3b68` |
| enum `session_attribute` `0x70 opaque_caller_value_2` | — | Believed to be understood | Game logic — twin of `0x64`; a caller-chosen word that rides on the session, is filtered on exactly, and propagates by being copied out of any session joined. **Echo it; synthesising it makes every search miss** — that much is certain. What is *not* known is what sets it initially: it reads 0 on the disc build and 4 on 01.05, and the writer of the 4 was not found, so a client of each build can never match the other. | `.ksy` comment; `0x15d880`, `0x15e2d4`, `0x15f964`, `0x15f7fc`–`0x15f82c` |

## `rmc_bodies.ksy`

Request and result layouts for every call the server answers. Confirmed against captures per
`protos/README.md`; the largest file, and where most of the "completely unknown" fields live.
Cross-referenced against `docs/services.md`, `docs/field-semantics.md`, `docs/accounts.md`,
`docs/authentication.md`, `docs/facebook.md`, `docs/uplay.md`, `docs/game-data.md` and `docs/ddl/`.

### Login, registration, accounts, news, SonyNP

| Type | Field | Category | Purpose | Citation |
|---|---|---|---|---|
| `placeholder` | (none) | Fully understood | Type-library placeholder; nothing parses from the top of this file. | `.ksy` inline comment |
| `login_request` | `username` | Fully understood | Authentication — the cached PSN online ID, used as the login name. | `services.md`:41 |
| `login_ex_request` | `username` | Fully understood | Same as above; method never actually sent by this build. | `services.md`:29-32; `.ksy` inline |
| `login_ex_request` | `custom_data` | Fully understood | Dead code — no live consumer, confirmed unreachable. | `.ksy` inline; `services.md`:34-39 |
| `login_response` | `result` | Fully understood | Authentication — result code, `0x00010001` on success. | `authentication.md`:73 |
| `login_response` | `principal` | Fully understood | Authentication — caller's principal identifier. | `authentication.md`:74 |
| `login_response` | `ticket` | Fully understood | Authentication — session ticket, RC4+HMAC sealed. | `authentication.md`:46-65 |
| `login_response` | `connection_url` | Fully understood | Notification — station URL of the secure server the client must move to. | `authentication.md`:76-97 |
| `login_response` | `num_special_protocols` / `special_protocols` | Fully understood | Structural; sent as an empty list, unused. | `authentication.md`:78-84; `.ksy` inline |
| `login_response` | `special_protocol_url` | Fully understood | Sent empty; tail of the RVConnectionData shape. | `authentication.md`:79 |
| `login_response` | `return_message` | Fully understood | Notification — must be present, contents ignored on every path that consumes it. | `.ksy` inline; `authentication.md`:87-91 |
| `request_ticket_request` | `source_principal` / `target_principal` | Fully understood | Authentication — caller and the principal to mint a ticket for. | `authentication.md`:104 |
| `request_ticket_response` | `result` | Fully understood | Notification — result code. | `services.md`:48 |
| `request_ticket_response` | `ticket` | Fully understood | Authentication — ticket for the target principal, same format as login. | `authentication.md`:104-105 |
| `register_ex_request` | `urls` | Fully understood | Notification — addresses peers can reach the client on. | `services.md`:52-54 |
| `register_ex_request` | `login_data` | Fully understood | Authentication — carries the `SonyNPTicket`. | `services.md`:54 |
| `register_response` | `result` | Fully understood | Structural result code. | `.ksy` |
| `register_response` | `connection_id` | Fully understood | Authentication — becomes the client's RVCID; must be non-zero, arms NAT traversal. | `.ksy` inline |
| `register_response` | `public_url` | Fully understood | Authentication/notification — server-observed address, not client-claimed; must carry the stream key. | `.ksy` inline |
| `get_item_request` | `unknown` | Fully understood | Structural — a real argument slot, but provably a constant zero on this build: the only writer of the task object's own `+520` field anywhere in the PersistentStore/GameInfo cluster is its constructor's zero-init, and the request builder reads that field straight back out. What a nonzero value would select was never exercised. | `field-semantics.md` "GameInfo.GetFileListOnGameStorage and PersistentStore.GetItem"; `0x13d71dc`/`0x13cbac8`/`0x13da310` |
| `get_item_request` | `name` | Fully understood | Game logic — name of the settings-archive item requested. | `services.md`:121 |
| `get_item_response` | `contents` | Fully understood | The settings archive payload. | `.ksy` inline; `game-data.md` |
| `get_item_response` | `success` | Fully understood | Inert — hard-coded NULL out-pointer on this build; decoded and discarded. | `.ksy` inline |
| `get_file_list_request` | `min_elements` | Fully understood | Game logic — pagination window lower bound; sent as the literal `0` at the request's one call site. | `field-semantics.md` "GameInfo.GetFileListOnGameStorage..."; `0x46eb98` |
| `get_file_list_request` | `max_elements` | Fully understood | Game logic — pagination window upper bound; sent as the literal `50`, and the client enforces this as a hard cap on itself before it will even build the request (errors out rather than ask for more). | `field-semantics.md` "GameInfo.GetFileListOnGameStorage..."; `0x46eb9c`/`0x13ca1d0` |
| `get_file_list_request` | `name` | Fully understood | Game logic — echoed back in the response. | `services.md`:117 |
| `get_file_list_response` | `num_files` / `files` | Fully understood | Structural count and list of available game files. | `.ksy` structural |
| `game_file` | `name` | Fully understood | Game logic — file identifier for the follow-up fetch. | `services.md`:110-117 |
| `game_file` | `size` | Fully understood | Load-bearing — feeds the client's buffer allocation and CRC32 check; a wrong value silently fails the archive load. | `.ksy` inline |
| `ubi_account_response` | `account_id` | Fully understood | Decoded, never re-read; no consumer. | `field-semantics.md`:855,906-908 |
| `ubi_account_response` | `username` | Fully understood | Decoded; part of an untested account object. | `field-semantics.md`:856 |
| `ubi_account_response` | `password` | Fully understood | Sent empty; decoded, untested. | `field-semantics.md`:857; `services.md`:75 |
| `ubi_account_response` | `status` (nested) | Fully understood | Decoded, never compared against anything. | `field-semantics.md`:858-862,899-902 |
| `ubi_account_response` | `email` | Fully understood | Decoded; untested. | `field-semantics.md`:863 |
| `ubi_account_response` | `date_of_birth` | Fully understood | No age gate — raw bytes copied verbatim; any value is accepted. | `field-semantics.md`:864,903-905 |
| `ubi_account_response` | `gender` | Fully understood | Decoded; untested. | `field-semantics.md`:865 |
| `ubi_account_response` | `country_code` | Fully understood | Decoded; feeds nothing — locale comes from `Localization.SetLocaleCode` instead. | `field-semantics.md`:866,911-912 |
| `ubi_account_response` | `opt_in` | Fully understood | Decoded; untested. | `field-semantics.md`:867 |
| `ubi_account_response` | `third_party_opt_in` | Fully understood | Decoded; untested. | `field-semantics.md`:868 |
| `ubi_account_response` | `first_name` / `last_name` | Fully understood | Decoded; untested. | `field-semantics.md`:869-870 |
| `ubi_account_response` | `preferred_language` | Fully understood | Decoded; feeds nothing, same as `country_code`. | `field-semantics.md`:871,911-912 |
| `ubi_account_response` | `num_external_accounts` | Fully understood | List count; server always sends zero. | `.ksy` inline |
| `ubi_account_response` | `external_accounts` | Believed to be understood | Element shape is disputed between two possible decodings, and never exercised because the count is always zero. | `.ksy` inline |
| `ubi_account_response` | `exists` | Fully understood | Authentication — the one field with a real consumer: gates UPlayBrowser's boot path (browser vs. link app). | `.ksy` inline; `services.md`:100-102 |
| `account_status` | `basic` | Fully understood | Decoded, never compared. | `field-semantics.md`:899-902 |
| `account_status` | `missing_required_information` / `recovering_password` / `pending_deactivation` | Fully understood | Decoded, never tested. | `field-semantics.md`:909-910 |
| `ubi_account_problem` | `code` | Fully understood | Notification — the number *is* the message, indexing a 9-entry local string table. | `.ksy` inline |
| `ubi_account_problem` | `token` | Fully understood | Dead — read by nothing, but must be present. | `.ksy` inline |
| `ubi_account_result` | `account` | Fully understood | Zeroed account object; must be present or the decode fails fatally. | `.ksy` inline |
| `ubi_account_result` | `num_problems` / `problems` | Fully understood | Notification — what the player is shown; does not fail the operation. | `.ksy` inline |
| `ubi_signin_request` | `login` | Fully understood | Authentication — username-or-email, ambiguous by the client's own field label. | `.ksy` inline |
| `ubi_signin_request` | `password` | Fully understood | Authentication — sign-in credential. | `.ksy` inline |
| `ubi_privacy_request` | `country_code` / `language` | Fully understood | Game logic — selects which privacy statement/localization to send back. | `.ksy` inline |
| `ubi_privacy_request` | `flag` | **Completely unknown** | Observed as 0. What it selects is not established. | `.ksy` inline (explicit) |
| `ubi_privacy_response` | `first` | **Completely unknown** | Must be non-empty; purpose undetermined. | `.ksy` inline |
| `ubi_privacy_response` | `second` | Fully understood | Notification — the string actually rendered on screen. | `.ksy` inline |
| `ubi_privacy_response` | `third` | **Completely unknown** | Must be non-empty; purpose undetermined. | `.ksy` inline |
| `ubi_name_request` | `value` | Fully understood | Game logic — username or e-mail being checked for availability. | `.ksy` inline |
| `ubi_availability_response` | `num_suggestions` / `suggestions` | Fully understood | Notification — alternatives, rendered only when problem code is 8. | `.ksy` inline |
| `ubi_availability_response` | `num_problems` / `problems` | Fully understood | Notification. | `.ksy` inline |
| `ubi_password_request` | `password` / `username` | Fully understood | Authentication; observed wire order is password-then-username, opposite of the field names. | `.ksy` inline |
| `ubi_problem_response` | `num_problems` / `problems` | Fully understood | Notification. | `.ksy` inline |
| `privileges_response` | `num_entries` / `entries` | Fully understood | Game logic — privilege/entitlement list. | `.ksy` inline; `services.md`:139-153 |
| `privilege` | `key` | Fully understood | Same identifier repeated; keyed-map echo. | `.ksy` inline |
| `privilege` | `id` | Fully understood | `PlayerProgressionManager::KeyIDs` enum value. | `field-semantics.md`:951-966 |
| `privilege` | `description` | Fully understood | Decoded and dropped; no display path reads it. | `.ksy` inline |
| `news_recipient` | `id` | Fully understood | Game logic — the news channel's Gathering identifier. | `.ksy` inline |
| `news_recipient` | `recipient_type` | Fully understood | Type 2 = Gathering, always sent that way. | `.ksy` inline |
| `result_range` | `offset` / `size` | Believed to be understood | Structurally a pagination window for the header fetch; plausible from shape, not confirmed by an address. | `services.md`:160-161 |
| `number_of_news_response` | `count` | Fully understood | Game logic — gates whether the client asks for headers at all. | `services.md`:160-162 |
| `news_headers_request` | `range` | Believed to be understood | Wraps `result_range`. | — |
| `news_header` | `id` | Fully understood | Game logic — identifies the item within the channel. | `field-semantics.md`:100 |
| `news_header` | `recipient_id` / `recipient_type` | Fully understood | Game logic — the client matches the header against the recipient it asked about. | `.ksy` inline; `field-semantics.md`:99 |
| `news_header` | `publisher` | Believed to be understood | Authentication-adjacent — a principal identifier; nothing has been seen to resolve it. | `field-semantics.md`:101 |
| `news_header` | `unknown_5` | **Completely unknown** | Sent as zero; decoder reads it, purpose not placed. | `.ksy`; `field-semantics.md`:102 |
| `news_header` | `published` | Fully understood | Notification — the date the screen draws; authored per item, or backdated a day when the item names none. Confirmed on console. | `.ksy` |
| `news_header` | `unknown_7` | **Completely unknown** | Same as `unknown_5`. | `.ksy`; `field-semantics.md`:102 |
| `news_header` | `unknown_8` | **Completely unknown** | Same as `unknown_5`. | `.ksy`; `field-semantics.md`:102 |
| `news_header` | `text` | Fully understood | Notification — text shown on the title menu; confirmed on console. | `.ksy` inline; `field-semantics.md`:96 |
| `news_header` | `publisher_name` | Fully understood | None on this screen — decoded, never read, but must not be empty. | `.ksy`; `field-semantics.md`:98 |
| `news_header` | `link` | Fully understood | Notification — opened by the `LinkNewsItem` event. | `.ksy`; `field-semantics.md`:97 |
| `news_messages_request` | `ids` | Fully understood | Game logic — the identifiers `GetNewsHeaders` minted, echoed back to fetch the items' bodies; filled at the one call site `0x4c4f80`, written by the u32-list writer `0x1ad1fe8`. | `.ksy` inline; `services.md` News §Method 9 |
| `news_message` | `header` | Fully understood | The same fields as `news_header`, decoded by the same inherited reader (`0x1417378` → `0x13e6bc0`) — the message re-describes the item the header announced. | `.ksy` inline; `services.md` News §Method 9 |
| `news_message` | `body` | Fully understood | Notification — the item's body text, shown on the news screen. Inferred from the class name (`NewsMessage`) and the completion event (`OnlineEventGetNewsBodiesFinished`); confirmed on console 2026-08-24 with bodies worded differently from their titles. The drawing code is still unlocated. | `.ksy` inline; `services.md` News §Method 9 |
| `news_channel_response` | `channel` / `name` / `locale` / `subscribable` | Believed to be understood | Gathering identity/display for the news channel; sample values inferred from the PC reference server. | `services.md`:197-199 (explicitly "taken from the reference server") |
| `news_channel_response` | `class_name` | Fully understood | Game logic — the client may construct the object from this string; must be exact. | `.ksy` inline; `services.md`:201 |
| `lookup_np_ids_request` | `principals` | Fully understood | Authentication — list of principal IDs to resolve to PSN identities. | `field-semantics.md`:222-267 |
| `np_id_entry` | `principal` | Fully understood | Echoed principal identifier. | `field-semantics.md`:259-267 |
| `np_id_entry` | `identity` | Fully understood | Authentication — the 36-byte `SceNpId`; client copies 9 words, ignores the declared length. | `.ksy` inline; `field-semantics.md`:252-257 |
| `sce_np_id` | `name` | Fully understood | Authentication — 16-character PSN online-ID handle. | `field-semantics.md`:256-266 |
| `sce_np_id` | `terminator` | Believed to be understood | Self-evident NUL terminator by convention; not confirmed to be read. | `field-semantics.md`:1131 |
| `sce_np_id` | `padding` | Believed to be understood | Structural — matches Sony's own `SceNpOnlineId::dummy[3]` byte-for-byte, per RPCS3's reconstruction of the struct; alignment padding, not a separate semantic field. | `field-semantics.md` "SceNpId tail"; RPCS3 `sceNp.h` |
| `sce_np_id` | `unknown_opt` | Believed to be understood | Game logic, partially — matches Sony's `SceNpId::opt[8]`; RPCS3's own comment on that field says the second half is used by `sceNpUtilSetPlatformType`/`GetPlatformType` (a platform-type tag), the first half unresolved even there. Nothing in this game's binary reads either half. | `field-semantics.md` "SceNpId tail"; RPCS3 `sceNp.h` |
| `sce_np_id` | `reserved` | Believed to be understood | Structural — matches Sony's `SceNpId::reserved[8]`; confirmed to be Sony's own reserved-for-future-use convention rather than this project's guess, though RPCS3 itself carries no further meaning for it either. | `field-semantics.md` "SceNpId tail"; RPCS3 `sceNp.h` |

### Player statistics, sessions, Uplay rewards, save game / ACPL

| Type | Field | Category | Purpose | Citation |
|---|---|---|---|---|
| `read_player_stats_request` | `queries` / `players` | Fully understood | Game logic — which statistic boards/parts, and which players' containers, to fetch. | `field-semantics.md` "HermesPlayerStats"; `services.md` |
| `stat_query` | `statistic` / `parts` | Fully understood | Game logic — board identifier and the requested part ids (the client requests 27 at `0x23d064`). | `field-semantics.md` part-identifier table |
| `stat_container` | `principal` | Fully understood | Authentication — subject's principal id; feeds the `SonyNP` lookup, zero suppresses that call entirely. | `field-semantics.md` "container `u32` is a principal identifier" (high confidence) |
| `stat_container` | `player_name` | Fully understood | Game logic — the player's name, printed on the row; also the key the ME completion compares against the local profile to find the player's own row in a leaderboard reply. Upgraded from believed: that search is a compiled-in consumer. | `leaderboards.md` "The ME button"; `0x276ec8`–`0x276ef4` (compare `0x1bae2b8`) |
| `stat_entry` | `statistic` | Fully understood | Echoes the queried board id. | `field-semantics.md` |
| `stat_entry` | `rank` | Fully understood | Leaderboard ordinal — the row's own 1-based rank, which the screen numbers rows by and the ME completion pages on (row 0's places the received window, the player's own picks the scroll target). Unused by `ReadPlayerStats` itself, so zero is correct there. | `leaderboards.md`; `0x140a9d4`, `0x276e84`/`0x276f58` |
| `stat_entry` | `ratio` | Fully understood | Loaded then never read again by this call — a complete "consumed but unused" finding. | `field-semantics.md`; `0x13d316c` |
| `stat_entry` | `updated` | Believed to be understood | Presumably a last-update timestamp; no consuming address found. | no citation found |
| `stat_part` | `part` | Fully understood | Game logic — signed part identifier; fifteen of the twenty-eight identifiers are named (experience, time played, kills, deaths, streaks, etc.), the rest are derived on the client. | `field-semantics.md` part-identifier and formula tables |
| `stat_part` | `value` | Fully understood | Game logic — the live figure. The client's own read-modify-write loop means a wrong value here is laundered into permanence. | `field-semantics.md` "What we send is the seed of a read-modify-write loop" |
| `stat_part` | `write_policy` | Fully understood | Game logic — merge policy: 2 replaces with a lifetime total, 0 adds a delta. Name recovered from `EBOOT.ddl.json`'s `writePolicy` field. | `field-semantics.md`; `docs/ddl/EBOOT.ddl.md` |
| `stat_part` | `value2` / `value3` | Fully understood | Decoded, never read by any of 114 variant-getter call sites in the binary — a complete "consumed but unused" finding. | `field-semantics.md` |
| `stat_value` | `int32` / `int64` / `double_bits` / `string` | Fully understood | Live only when `type_tag` selects it (a Hermes variant, not four parallel fields). | `field-semantics.md` "A value is a variant"; jump table `0x13cd030` |
| `stat_value` | `type_tag` | Fully understood | Discriminator; must be 1 (32-bit integer live) to be read at all on this path. | `field-semantics.md`; `0x1397544` |
| `leaderboard_board` | `statistic` / `part` | Fully understood | Game logic — the pair is the board: the statistic is the menu (11 RANKED, 10 PLAYER, 3/13/23/33 the templar-grade children) and the part the ranked column, from `ReadPlayerStats`'s own identifier set. | `leaderboards.md` "The leading pair"; observed on every board of both menus 2026-08-24 |
| `read_stats_leaderboard_by_range_request` | `first_rank` / `count` | Fully understood | Game logic — a 1-based rank window. It is the screen broker's fetch window, not the visible page: the 10-row page is padded to `[start−10, start+count+9]`, which is why the observed call asks for 20. A short reply is safe on this method. | `leaderboards.md`; `0x265898`/`0x26522c` |
| `read_stats_leaderboard_by_range_request` | `unknown_a` / `unknown_b` | **Completely unknown** | Always zero — the client's wrappers hard-zero them on every path — and no reader was found; what a non-zero value would select is not determined. | disc `0x13cf1b8`/`0x13cf3fc` |
| `read_stats_leaderboard_by_range_for_player_request` | `player_name` | Fully understood | Game logic — whose window: the reply is anchored on this player's rank, and the client scrolls to their row. | `leaderboards.md` "The ME button"; `0x2658e8` |
| `read_stats_leaderboard_by_range_for_player_request` | `count` | Fully understood | Game logic — 1 is the board-opening "this player's row"; more is the ME window, the page size plus 20, and the reply must cover the player's page to its end or the client's broker deadlocks on its own in-flight flag. | `leaderboards.md`; `0x265508`, `0x265238`, `0x277138` |
| `read_stats_leaderboard_by_range_for_player_request` | `unknown_a` / `unknown_b` | **Completely unknown** | Same hard-zeroed pair as method 4's; meaning not determined. | disc `0x13cf1b8`/`0x13cf3fc` |
| `read_stats_leaderboard_by_player_names_request` | `num_queries` / `queries` | Fully understood | Game logic — the board(s) to rank the named set on; every observed request names exactly one, and what several would mean for the single trailing total is not determined. | `leaderboards.md`; capture 2026-08-24 |
| `read_stats_leaderboard_by_player_names_request` | `names` | Fully understood | Game logic — the player and their friends, resolved client-side; the server ranks only this set. | `leaderboards.md`; capture 2026-08-24 |
| `read_stats_leaderboard_response` | `num_rows` / `rows` | Fully understood | Game logic — the ranked window, one `stat_container` per row, contiguous in rank: the ME completion places the window from row 0's rank plus the row count alone. | `leaderboards.md`; dispatcher case `0x14f1668`, `0x276e84`–`0x276ea8` |
| `read_stats_leaderboard_response` | `board_total` | Fully understood | Game logic — total rows on the board on methods 4 and 5, and the ceiling the ME completion clamps its recorded coverage against; on method 6 it is purely a coverage claim: the friends completion copies it into the cache window's end and replaces the total with its own row count, so it must reach the deepest page's end or the FRIENDS screen hangs. Upgraded from the earlier proximity inference. | `leaderboards.md` "The trailing u32", "The FRIENDS reply"; `0x276e9c`, `0x2774c8`/`0x2774e0` |
| `contact_sessions_request` | `session_type` | Believed to be understood | Plausibly filters which session type to check contacts against; no consuming address cited. | `services.md` §ContactsExtensions (shape only) |
| `contact_sessions_request` | `names` | Fully understood | Contact account names to check. | `services.md`; `.ksy` |
| `contact_session` | `name` | Fully understood | Account name the client `strcmp`s to match against its own contact list. | `0x154ef10`/`0xbb4ca8` |
| `contact_session` | `principal` | Fully understood | The friend's principal id; stored unconditionally. | `0x139f6a4` |
| `contact_session` | `has_session` | Fully understood | Gate — "session data follows, import it." | `0x139f698` |
| `contact_session` | `unknown_flag` | **Completely unknown** | Decoded and copied but read by no instruction in the binary; the `.ksy`'s own comment calls the purpose unrecoverable from this build. | `.ksy` comment (explicit: unrecoverable) |
| `contact_session` | `session` | Fully understood | The contact's active session, if any. | structural |
| `session_search_result` | `key` / `host_principal` / `urls` | Fully understood | Session identifier, host, and the host's connect addresses. | `services.md` |
| `session_search_result` | `properties` | Fully understood | Slot/attribute vocabulary from `quazal_types.session_attribute`; four identifiers (3, 4, 5, 6) are required and logged if missing. | `services.md` §GameSession vocabulary |
| `create_session_request` | `type_id` / `properties` | Fully understood | Session type and its initial properties. | `services.md` |
| `create_session_response` | `key` | Fully understood | Server-assigned session key. | `services.md` |
| `update_session_request` | `key` / `properties` | Fully understood | Which session, and its updated properties. | `services.md` |
| `add_participants_request` | `key` / `public_participants` / `private_participants` | Fully understood | Host adds itself into public/private slots after creation; must not double-add at creation time. | `services.md` |
| `register_urls_request` | `urls` | Fully understood | Publishes the host's connect URLs for joiners — the last step before peer-to-peer play. | `services.md`; `.ksy` |
| `leave_session_request` | `key` | Fully understood | Which session to leave. | `services.md` |
| `get_rewards_request` | `offset` | Believed to be understood | Presumably a paging window start; only ever observed as 0. | `.ksy` ("observed as 0") |
| `get_rewards_request` | `count` | Believed to be understood | Presumably a page size; only ever observed as 100. | `.ksy` ("observed as 100") |
| `get_rewards_request` | `kind` | Believed to be understood | Presumably a category filter; only ever observed as the literal string `"Code"`. | `.ksy` ("observed as literal Code") |
| `get_rewards_request` | `identifier` | **Completely unknown** | No purpose documented, no observed value characterized. | no evidence found |
| `uplay_reward` | `code` | Fully understood | Matched against `ACBREWARD02`–`06` to set the corresponding unlock flags. | `uplay.md` "the game reads three fields" |
| `uplay_reward` | `name` / `description` / `value` / `reward_type_name` / `game_code` | Fully understood | Decoded, confirmed never read by the client — a complete "consumed but unused" finding. | `uplay.md` |
| `uplay_reward_platform` | `platform_code` | Fully understood | Compared against `"PS3"`. | `uplay.md` |
| `uplay_reward_platform` | `purchased` | Fully understood | Ownership flag, read by the client. | `uplay.md` |
| `register_save_game_request` | `display_index` / `label` / `last_save_time` | Fully understood | Save slot index, display name and timestamp, read off the slot descriptor. | `.ksy`; `0x9F2FA8` |
| `register_save_game_response` | `sgid` | Fully understood | Authentication — server-assigned save handle; only ever tested non-zero. | `facebook.md`; `0x9F2F44`/`0xA04814` |
| `acpl_sgid_request` | `sgid` | Fully understood | Which linked save this call concerns. | `facebook.md` |
| `get_acpl_cash_response` | `cash` | Fully understood | Game logic — florins, a lifetime total; the client's commit pays the delta. | `facebook.md` |
| `get_acpl_collections_response` | `collections` | Fully understood | Game logic — one-shot switch granting both Project Legacy capes. | `facebook.md`; `0x9DD220` |
| `get_acpl_landmarks_response` | `landmarks` | Fully understood | Game logic — bitmask, one bit per landmark table entry, pays itemised florins. | `facebook.md`; `0xA04CC4` |
| `get_acpl_contracts_response` | `contracts` | Fully understood | Game logic — bitmask over the contract table, splits XP among assigned recruits. | `facebook.md`; `0x9DD2C0` |
| `acpl_assassin` | `id` | Fully understood | Matched against `ACFacebookAssassinEntry.Index`. | `facebook.md`; `0xA04BC4` |
| `acpl_assassin` | `xp` | Fully understood | Cumulative XP total; commit applies the delta. | `facebook.md`; `0x9DD548` |
| `update_assassins_request` | `sgid` / `assassins` | Fully understood | Which save, and the client's own roster report; the reply is ignored either way. | `facebook.md` |
| `assassin_type` | `armor`/`id`/`gear`/`gender`/`icon`/`level`/`name`/`weapon`/`xp` (9 fields) | Fully understood | Recruit attributes reported to the server; the reply is ignored. | `facebook.md` |
| `update_contracts_request` | `sgid` | Fully understood | Which save. | `facebook.md` |
| `update_contracts_request` | `contract_unlock` | Fully understood | Bitmask — assignment exists. | `facebook.md`; `0x9DCDE4` |
| `update_contracts_request` | `contract_success` | Fully understood | Bitmask — assignment state is completed. | `facebook.md`; `0x9DCDE4` |
| `update_save_game_request` | `sgid` / `last_save_time` | Fully understood | Which save, and a "save written again" notification; the reply is ignored. | `facebook.md` |
| enum `variant_type` | — | Fully understood | 0 empty / 1 int32 / 2 int64 / 3–4 double / 5 string. | `field-semantics.md`; `0x13cd030` jump table |

Three fields not shown above by name — the ones `docs/README.md` already calls out as indexing
game data tables nobody has read (three of the Project Legacy reward fields) — are represented in
the rows above as `get_acpl_landmarks_response.landmarks`, `get_acpl_contracts_response.contracts`
and `get_acpl_collections_response.collections`'s underlying bit tables; the *fields themselves*
are fully understood (bitmask, consumer address, effect), it is specific *bit values within* those
tables that remain unmapped. That distinction — field understood, some of its legal values not —
doesn't fit the three-way bucket cleanly and is called out here rather than forced into one.

## `npticket.ksy`

The PSN ticket presented at registration. Confirmed against a captured ticket. Cross-referenced
against `docs/authentication.md`.

| Type | Field | Category | Purpose | Citation |
|---|---|---|---|---|
| root | `len_structure` | Fully understood | Structural length prefix. | `.ksy` inline |
| root | `len_ticket` | Fully understood | Structural — `m_uiTicketSize`, the client's own DDL-declared field name for `SonyNPTicket`; distinct from `len_buffer`, which is `qBuffer`'s own wire-length prefix on the field that follows it. | `docs/ddl/EBOOT.ddl.md`:826-833; `docs/ddl/mp_scimitar_fin.ddl.md`:577-584 |
| root | `len_buffer` | Fully understood | Structural size prefix driving the `ticket` read. | `.ksy` inline; `authentication.md`:130 |
| root | `ticket` | Fully understood | Authentication — the PSN ticket body. | `authentication.md`:122-168 |
| `ticket_body` | `version` | Fully understood | Authentication — format-version tag (2.1, `0x21010000`) confirming which layout follows. | `.ksy` inline |
| `ticket_body` | `len_body` | Fully understood | Structural length prefix. | `.ksy` |
| `ticket_body` | `sections` | Fully understood | Container of the ticket's TLV fields. | `.ksy` |
| `field` | `field_type` | Fully understood | Structural — tag selecting interpretation of `data`. | `.ksy`; enum `field_type` |
| `field` | `len_data` | Fully understood | Structural length prefix. | `.ksy` |
| `field` | `data` | Fully understood | Authentication — carries the positional body fields (see below). | `.ksy`; `authentication.md`:155-165 |
| body field 0 (serial) | — | Believed to be understood | Authentication — ticket serial number. RPCN's own ticket issuer (an outside, independent implementation of this same 2.1 ticket format) fills this with an incrementing per-ticket counter formatted as a decimal string; its own comment says it used to hardcode a fixed value here "but some games actually check this value (Tony Hawk: SHRED)," confirming a real client can check it, though this game's own DDL-confirmed ceiling still holds — this game's client never decodes its own ticket body, so no consumer here can exist to find in these binaries. | `.ksy`:90; `authentication.md`:158; RPCN `ticket.rs`:119-125 @ `f45612b4`; DDL negative finding |
| body field 1 (issuer identifier) | — | Believed to be understood | Authentication — RPCN's ticket issuer refutes the earlier "`np` vs. RPCN issuer name" guess for this field: it is a numeric network-environment selector (`0x100` for "the release network," `8`/`1` believed test/dev), not a textual issuer name. That distinction lives in the footer's issuer-name entry, a different field. Same DDL-confirmed ceiling on this game's own binary as field 0. | `.ksy`:91; `authentication.md`:159; RPCN `ticket.rs`:124-126 @ `f45612b4` (refutes prior guess); DDL negative finding |
| body field 2 (issued at) | — | Believed to be understood | Authentication — ticket issuance timestamp, the validity window's start. RPCN's issuer computes it as current time minus 60000ms, with no stated reason for the offset — confirms the field's role without adding a reason for the offset. Same DDL-confirmed ceiling as field 0. | `.ksy`:92; `authentication.md`:161; RPCN `ticket.rs`:127 @ `f45612b4`; DDL negative finding |
| body field 3 (expires at) | — | Fully understood | Authentication — validity window end; documented as a fifteen-minute window. RPCN's issuer's own expiry is issued-at plus exactly fifteen minutes, matching. | `.ksy`:93; `authentication.md`:165; RPCN `ticket.rs`:128 @ `f45612b4` |
| body field 4 (numeric account identifier) | — | Fully understood | Authentication — the stable per-account key, used elsewhere for the `SonyNP` principal mapping. RPCN's issuer writes the raw account id here unmodified, matching. | `.ksy`:94-95; `authentication.md`:119-121; RPCN `ticket.rs`:141 @ `f45612b4` |
| body field 5 (online ID) | — | Fully understood | Authentication/notification — the visible player name shown to other players. RPCN's issuer writes the caller's online ID string here, matching. | `.ksy`:96; `authentication.md`:158; corroborated by `field-semantics.md`'s `SceNpId` section; RPCN `ticket.rs`:142 @ `f45612b4` |
| body field 6 (region) | — | Believed to be understood | Game logic/notification — a locale/region tag (e.g. `"br"`). RPCN's issuer hardcodes exactly the literal bytes `"br"` (its own comment: "region (yes you're going to brazil)") — confirms the field's role and this example value, though RPCN's own value is an arbitrary placeholder rather than a real per-account lookup. Same DDL-confirmed ceiling on this game's own binary as field 0. | `.ksy`:97; `authentication.md`:159; RPCN `ticket.rs`:143 @ `f45612b4`; DDL negative finding |
| body field 7 (domain) | — | **Completely unknown** | No purpose stated beyond an example value (`"un"`). RPCN's issuer hardcodes the identical value with no comment beyond the field name "domain" — corroborates the shape and example but adds no semantic content, so this stays unresolved. Same DDL-confirmed ceiling as field 0. | `.ksy`:98; `authentication.md`:160; RPCN `ticket.rs`:144 @ `f45612b4` (no purpose given there either); DDL negative finding |
| body field 8 (service ID) | — | Believed to be understood | Authentication — identifies the title/service (`UP0001-BLUS30537_00`); scopes the ticket to this game server-side. RPCN's issuer takes exactly this kind of value as a caller-supplied per-title service ID string and pads it into this position, confirming the field's role. Same DDL-confirmed ceiling on this game's own binary as field 0. | `.ksy`:99; `authentication.md`:161; RPCN `ticket.rs`:133-134,145 @ `f45612b4`; DDL negative finding |
| body field 9 (status) | — | Fully understood | Authentication — account health flag; zero is healthy. RPCN's issuer always writes zero here, matching. | `.ksy`:100; `authentication.md`:161; RPCN `ticket.rs`:146 @ `f45612b4` |
| footer (issuer name) | — | Fully understood | Authentication — distinguishes real Sony (`np`) from RPCS3's RPCN, which is why the ticket signature proves nothing under emulation. RPCN's own issuer corroborates this in more detail: without a signing key configured it writes four zero bytes here rather than any issuer string, and only writes the literal ASCII `"RPCN"` once a signing key is configured. | `.ksy`:102-103; `authentication.md`:167-168; RPCN `ticket.rs`:78-79,114 @ `f45612b4` |
| footer (signature) | — | Fully understood (as a negative finding) | Explicitly documented as not verifiable and proving nothing under RPCS3 — a complete finding in the project's own terms. RPCN's own issuer corroborates the unsigned path: absent a signing key it writes a block of zero bytes here rather than a real signature. | `authentication.md`:167-168; `.ksy` doc block; RPCN `ticket.rs`:78-79 @ `f45612b4` |

## `cxb_archive.ksy`

The game settings archive. Confirmed by rebuilding a PC 1.05 reference archive byte for byte (not
shipped at a fixed path in this repo; point `ACB_CXB_REFERENCE` at one to re-verify).
Cross-referenced against `docs/game-data.md`.

| Type | Field | Category | Purpose | Citation |
|---|---|---|---|---|
| root | `directory` | Fully understood | Game logic — indexes the settings blocks (the multiplayer ruleset/content catalogue). | `.ksy`; `game-data.md`:32-46 |
| `directory` | `entries` | Fully understood | Structural list of directory records, terminated by trailer detection. | `.ksy`; `game-data.md`:40-44 (`0x46e064`) |
| `entry` | `name_raw` | Fully understood | Game logic — names the settings block, matched against the class/content catalogue. | `.ksy` |
| `entry` | `size_raw` | Fully understood | Game logic — block size in decimal ASCII; an empty value is the client's own directory-termination signal. | `.ksy`; `game-data.md`:40-44 |
| `entry` (instance) | `name` / `is_trailer` | Fully understood | Structural convenience decodes; the termination condition itself is the client's own. | `.ksy`; `game-data.md`:40-44 |
| `entry` (instance) | `trailer_id` | Fully understood | Authentication/integrity — CRC-32 of the whole file (self-referential, zeroed region), verified and enforced by the client as a hard failure. | `.ksy`; `game-data.md`:49-60 (`0x46e768`/`0x46e7f4`/`0x46e7fc`) |
| `block` | `container` | Fully understood | Game logic — one compressed replication-class XML block. | `.ksy`; `game-data.md`:32-46 |
| container (embedded copy) | `uncompressed_size` | Fully understood | Structural — total decompressed size across chunks. | `.ksy`; `game-data.md`:76 |
| container (embedded copy) | `magic` | Fully understood | Structural fixed magic-number constant. | `.ksy` |
| container (embedded copy) | `version` | Believed to be understood | A container format version; no consumer or gating behavior documented beyond being read. | no citation found beyond `.ksy` |
| container (embedded copy) | `compression` | Fully understood | Structural — selects the decompressor (`lzo1x`/`lzss`/`lzx`). | `.ksy`; `game-data.md`:76-112 |
| container (embedded copy) | `max_chunk_size` | Fully understood | Game logic (buffer sizing) — bounds the decode buffer allocation. | `.ksy`; `scimitar_container.ksy` |
| container (embedded copy) | `chunks` | Fully understood | Structural — the compressed payload stream. | `.ksy` |
| chunk (embedded copy) | `flag` | Fully understood | Structural stored-vs-compressed selector. | `.ksy`; `game-data.md`:98-101 |
| chunk (embedded copy) | `len_data` / `len_expanded` / `len_stored` | Fully understood | Structural lengths (compressed, decompressed, stored). | `.ksy` |
| chunk (embedded copy) | `checksum` | Fully understood | Integrity — Adler-32, seed 0, over the compressed bytes; confirmed against all 37 chunks, though the normal decode path does not check it. | `.ksy`; `game-data.md`:92-97 |
| chunk (embedded copy) | `data` | Fully understood | Game logic — the compressed/stored XML payload; `internal/scimitar` round-trips it exactly. | `.ksy`; `game-data.md`:112 |

## `scimitar_container.ksy`

The compression container wrapping each settings block. Both directions implemented; codec and
checksum confirmed against all 37 chunks. This is the same shape as the container embedded in
`cxb_archive.ksy`, documented once here per this document's shared-primitive rule.

| Type | Field | Category | Purpose | Citation |
|---|---|---|---|---|
| root | `len_uncompressed` | Fully understood | Structural — total size across every chunk (buffer sizing). | `.ksy` |
| root | `magic` | Fully understood | Structural fixed magic-number constant. | `.ksy` |
| root | `version` | Believed to be understood | Container format version; no client behavior documented as depending on its value. | no citation found |
| root | `compression` | Fully understood | Game logic — selects the codec, indexing a 4-entry function-pointer table at `0x2351280` (unchecked bounds for values ≥4). | `.ksy` |
| root | `max_chunk_size` | Fully understood | Game logic (buffer sizing) — always `0x8000` in observed archives; bounds the decode buffer. | `.ksy` |
| root | `chunks` | Fully understood | Structural — the sequence of compressed/stored payload chunks. | `.ksy` |
| `chunk` | `flag` | Fully understood | Structural — zero selects the stored payload (5-byte header), nonzero the compressed one (13-byte header), at `0x1074cf4`. | `.ksy` |
| `chunk` | `len_data` / `len_expanded` / `len_stored` | Fully understood | Structural lengths. | `.ksy` |
| `chunk` | `checksum` | Fully understood | Integrity — Adler-32 seeded 0 over the compressed bytes, verified against all 37 chunks; the normal decode path does not check it (a complete negative finding), and an alternate thread-local-gated verification path exists but is unconfirmed. | `.ksy` |
| `chunk` | `data` | Fully understood | Game logic — payload bytes; decompresses (LZSS, mislabeled LZO2A in the engine's own type table) to an XML replication-class document. | `.ksy` doc block |

---

**Out of this document's scope: calls with no `.ksy` body at all.** `Protocol(0x73)` method 1 was
listed here as observed-but-undecoded. It was identified on 2026-08-25 as
`AC2RomeLeaderboardProtocol.SubmitStats` — the protocol's id on this build is `0x73`, not the `0x77`
taken from the PC community server — and its request is the DDL's `uint32 missionType`,
`qlist<uint32> friendIDs`, `uint32 timeInMilliseconds`. It still has no `.ksy` body written for it,
so it has no row below; what is now missing is the Kaitai definition, not the identification. See
`findings-log.md`'s "Protocol `0x73` is `AC2RomeLeaderboardProtocol`" section, and note the caution
it raises about every other Hermes-range id in `protocol.go` coming from that same PC enum. `HermesPlayerStats` methods 4 and 5 used to sit in this note; they were identified,
implemented and given `.ksy` bodies (with method 6) on 2026-08-24 and now have rows above.

## The completely-unknown punch list

Every field across all seven files with no purpose documented anywhere — the existing docs either
say nothing, or say outright that the field is unresolved. Fourteen entries: twelve remain of the
original eighteen (the six struck through below were resolved or moved to
believed-to-be-understood in the 2026-08-22 binary-reading pass, see `field-semantics.md`), plus
two added 2026-08-24 with the leaderboard bodies — new fields arriving already-unknown, not old
ones regressing.

| # | File | Type.Field | What's missing |
|---|---|---|---|
| 1 | `quazal_types.ksy` | `gathering.unknown_policy_argument` | No consumer found; the `.ksy` itself says nothing in the binary tests it. Re-checked 2026-08-22 against the two known producers (`SetDefaults` 0x13d7774, `NewsChannel::Reset` 0x13e6e8c) — both write only 0 here. No new producer or consumer found; static reading is close to exhausted. |
| 2 | `quazal_types.ksy` | `gathering.unknown_flags` | Same producers re-checked; `NewsChannel::Reset` sets bit 0 (already documented), nothing further found. |
| 3 | `quazal_types.ksy` | `gathering.unknown_state` | Same producers re-checked; neither one touches this field at all — always 0 from `SetDefaults`, untouched thereafter. |
| ~~4~~ | ~~`rmc_bodies.ksy`~~ | ~~`get_item_request.unknown`~~ | Resolved: always a constant zero by construction, traced to its one writer and one reader — see `field-semantics.md`. |
| ~~5~~ | ~~`rmc_bodies.ksy`~~ | ~~`get_file_list_request.min_elements`~~ | Resolved: literal `0` at the request's one call site. |
| ~~6~~ | ~~`rmc_bodies.ksy`~~ | ~~`get_file_list_request.max_elements`~~ | Resolved: literal `50`, and client-enforced as a hard cap on itself. |
| 4 | `rmc_bodies.ksy` | `ubi_privacy_request.flag` | Observed value only (0); selector meaning unknown. **Live-capture candidate**: no string tag exists in `EBOOT.elf` to anchor a decoder search (checked 2026-08-22), so this needs the byte varied against a live client per methodology.md §2.8, not more static reading. |
| 5 | `rmc_bodies.ksy` | `ubi_privacy_response.first` | Must be non-empty; purpose undetermined. **Live-capture candidate**: a 2026-08-22 search for the decoder found several structurally similar shared/templated reply readers in the UbiAccountManagement family but none conclusively matches "exactly three strings"; telling them apart needs RTTI/vtable recovery or a live capture. |
| 6 | `rmc_bodies.ksy` | `ubi_privacy_response.third` | Same as `first`. |
| 7 | `rmc_bodies.ksy` | `news_header.unknown_5` | Decoded, sent as zero, not placed. Re-checked 2026-08-22: read by the same generic primitive as the header's other (understood) fields, which confirms nothing new about its specific purpose; the only confirmed consumer of this object (the title-menu fill loop) touches `text` and `link` only. A full-binary sweep for any other reader was not attempted. |
| 8 | `rmc_bodies.ksy` | `news_header.unknown_7` | Same as `unknown_5`. |
| 9 | `rmc_bodies.ksy` | `news_header.unknown_8` | Same as `unknown_5`. |
| ~~13~~ | ~~`rmc_bodies.ksy`~~ | ~~`sce_np_id.padding`~~ | Moved to believed to be understood: matches Sony's own `SceNpOnlineId::dummy[3]`, per RPCS3's reconstruction of the struct. |
| ~~14~~ | ~~`rmc_bodies.ksy`~~ | ~~`sce_np_id.unknown_opt`~~ | Moved to believed to be understood, partially: matches Sony's `SceNpId::opt[8]`; RPCS3's own comment attributes the second half to a platform-type tag. |
| ~~15~~ | ~~`rmc_bodies.ksy`~~ | ~~`sce_np_id.reserved`~~ | Moved to believed to be understood: matches Sony's `SceNpId::reserved[8]`, confirmed as Sony's reserved-for-future-use convention. |
| 10 | `rmc_bodies.ksy` | `get_rewards_request.identifier` | No purpose, no characterized value at all. **Live-capture candidate**: no DDL tree for `UplayWin` exists anywhere (confirmed), no distinct allocation-tag string for the request builder was found, and a 2026-08-22 address hunt for it turned up only a coincidental false positive in unrelated floating-point code. Needs the string varied against a live client. |
| 11 | `rmc_bodies.ksy` | `contact_session.unknown_flag` | The `.ksy`'s own comment calls this unrecoverable from this build. Re-checked 2026-08-22 (the cited `push_back` copy site, `0x1b0eb14`, is confirmed to be a plain generic element copy and nothing more specific) — the existing "unrecoverable" assessment holds. Not a live-capture candidate: the byte is never inspected by any code, so no observable client behaviour could ever depend on its value. |
| 12 | `npticket.ksy` | `field 7 (domain)` | Example value only (`"un"`), no explanation — checked against RPCN's own ticket issuer too, which hardcodes the identical value with no comment beyond the field name. Both static avenues (this game's own DDL tree, RPCN) are exhausted; not re-attempted this pass per the brief. |
| 13 | `rmc_bodies.ksy` | `read_stats_leaderboard_by_range_request.unknown_a/unknown_b` | Hard-zeroed by the client's thin wrappers on every path (disc `0x13cf1b8`/`0x13cf3fc`); the wrappers prove the slots exist and prove nothing can vary them from this build, so no observable behaviour can ever depend on them. Not a live-capture candidate for the same reason `contact_session.unknown_flag` is not. |
| 14 | `rmc_bodies.ksy` | `read_stats_leaderboard_by_range_for_player_request.unknown_a/unknown_b` | Same pair, same wrappers, same assessment as #13. |

Nothing in `prudp_packet.ksy`, `rmc_message.ksy`, `cxb_archive.ksy` or `scimitar_container.ksy` is
completely unknown — the transport and framing layers were nailed down early and hard, per
`docs/findings-log.md`, and the two archive-container formats were confirmed by byte-for-byte
round-trip, which leaves little room for an unexamined field to hide.

## Believed-to-be-understood, worth a second look

A representative sample of fields whose evidence is an inference rather than a citation — full
list is in the per-file tables above.

| File | Type.Field | Why it's "believed" not "fully understood" |
|---|---|---|
| `quazal_types.ksy` | `gathering.participation_policy` | Names are the PC reference server's; only two of six values (1, 9) are confirmed as what the client itself writes |
| `quazal_types.ksy` | `session_attribute 0x6d required_free_slots` | The `.ksy` itself flags the name as possibly inverted |
| `quazal_types.ksy` | `session_attribute 0x70 opaque_caller_value_2` | What the server must do is certain (echo it); what sets its initial value in the client is not — 0 on the disc build, 4 on 01.05, writer unfound |
| `rmc_bodies.ksy` | `get_rewards_request.offset/count/kind` | Purpose inferred from the one observed value each (0, 100, `"Code"`); never varied to confirm |
| `rmc_bodies.ksy` | `news_channel_response.channel/name/locale/subscribable` | Values explicitly "taken from the reference server," not from this game's binary or a capture |
| `rmc_bodies.ksy` | `sce_np_id.padding/unknown_opt/reserved` | Byte layout and Sony-assigned field roles confirmed against RPCS3's own `SceNpId` reconstruction, not this game's binary — nothing in this game's own client was found reading any of the three individually |
| `npticket.ksy` | body fields 0, 1, 2, 6, 8 (serial, issuer, issued-at, region, service ID) | Now backed by RPCN's own ticket issuer (`RipleyTom/rpcn`, `src/server/client/ticket.rs` @ `f45612b4`) — an outside, independent implementation of this same 2.1 ticket format that fills each field with real content, one of which (field 1) refutes this project's prior "`np` vs. RPCN" guess outright. Still capped at "believed," per this project's inferred-evidence convention, because it is external evidence rather than this game's own binary or a capture of it — confirmed via the client's own DDL tree for `SonyNPTicket` that this game's client never decodes its own ticket body at all, so no client consumer can exist to find here regardless |
| `cxb_archive.ksy` / `scimitar_container.ksy` | `version` | Read, presumably gates parsing; unlike `compression` (cited dispatch table) or `flag` (cited branch), no citation ties a version mismatch to any client behavior |

---

Related: [`field-semantics.md`](field-semantics.md) is the primary source most "fully understood"
rows cite; [`services.md`](services.md) and [`ddl/`](ddl) are next; and
[`bootstrap.md`](bootstrap.md#station-url-syntax) documents the one case where a shared primitive's
wire shape is solid but individual keys inside it are legitimately, permanently unresolved by
design — unrecognised `station_url` keys must round-trip verbatim rather than ever being
interpreted.
