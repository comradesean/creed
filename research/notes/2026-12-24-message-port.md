# Porting the message layouts to Python (2026-12-24)

> Paths under `internal` and `cmd` are those of the Go server. Once it is removed, they are in
> the tag `go-final`.

What did not fit beside a field. Addresses are in the 1.0 multiplayer program unless they say
otherwise. The sources are the `.ksy` files and the documents named; nothing here was read from
the programs again. The program audit later the same day did read them, and what it settled is
corrected here with a pointer to [its note](2026-12-24-call-audit.md), "the audit" below.

The documents that are named here for a refuted claim were corrected afterwards, so "still says"
is about the text before that.

## Session attributes (`acb.messages.common.SessionAttribute`)

The identifiers were recovered from the call sites of `addAttribute` (`0x15bd208`,
docs/services.md). The client builds four containers with it: the session it hosts
(`TaskRDV2_CreateSession`), the search criteria (`TaskRDV2_SearchSession`), the mid-session
update (`0x14b580`-`0x14b884`) and the session description (`0x13aa0f4`). A session must
satisfy every attribute of a search.

- **Missing attributes crash, they do not default.** The result readers compile a miss to a
  call of the getter `0x1397544` on address 8. The reader at `0x11afd0` looks for 5, `0x32`,
  `0x65`, `0x66`, `0x67`, `0x6b`, `0x6c` and `0x6e`.
- `0` is moved into the search header at `0x13b607c`, and the client does not search while it
  is zero. In 01.05 it is computed from the mode's `SearchStrategy`; the disc build sends a bare
  1 or 2 (docs/play-now-lifecycle.md).
- `0x66`, `0x69`, `0x6a` are bands, indexes into `0x20d1520`: 0 is levels 0-5, then 6-10,
  11-20, 21-40, 41-50, 51-1000. 6 is above every range. The match is
  `session[0x66]` within `[search[0x69], search[0x6a]]`.
- `0x67` is the PS3 system language id (0 Japanese, 1 US English, 2 French, ...), shown by
  changing an emulator's language. It is emitted when a search rung has its `Language` flag
  set (`0x15e7bc`), and it is read back at `0x11b490`.
- `0x68` indexes the 111 pointers at `0x21aa12c`, matched at `0x14d238`.
- `0x6b` is the literal 1 at both emit sites (`0x15d7f0`, `0x15eb74`).
- `0x6d` is computed as the maximum players less those in the caller's party (`0x14d4f8`,
  `0x14d63c`): a ceiling on the players that a session already holds, not a number of free slots.
  See [the session measurements](2026-12-24-session-measurements.md), "Read from the program".
- `0x6e` chooses public or private slots at `0x14b7c8`.
- `0x6f` is stored as one byte at session `+0x10` (`0x13aa0f4`); the setter `0x13a3b68` tests
  bit 0.
- `0x70`, like `0x64`, is copied from the session configuration (`0x15f964`) and taken over on
  joining (`0x15f7fc`). It differs between builds, so 1.0 and 1.05 never match each other.
  *Corrected 2026-12-27: it is the downloadable content that the player chose (mp 01.05, `0x4d179c`), and not the
  build. 1.05 without any should send 0 too. The server tells the versions apart by their settings archives.*
- `0x65`: the `.ksy` calls it the map. docs/findings-log.md saw two values during one map's
  queue, so the name is not proven.
- `0x62` and `0x72`, listed by the PC community server, have no write site in the disc build.
  01.05 sends `0x72` with the value 2 (docs/play-now-lifecycle.md), so `id` stays a plain
  `U32`. That list's `7` is sent after all: see "Sessions, probes and contacts".

## Gathering

The layout is the decoder `0x13d79a0` and its mirror `0x13d7af0`. No participation policy enum
exists in the program; `SetDefaults` (`0x13d7774`) stores 1 and `NewsChannel::Reset`
(`0x13e6e8c`) stores 9 and sets bit 0 of the flags. The three `unknown_` members keep the
`.ksy` names, which say more than an offset would.

## StatValue

`0x14b459c` decodes 4, 8, 8 bytes, a string and one byte; `0x13ccff4` picks the member by that
last byte, through the jump table at `0x13cd030`, and rejects anything above 5.

`int32` is `I32`: docs/field-semantics.md reads variant 1 as a signed 32-bit integer
(`0x13cd068`). `stat_value` in protos/rmc_bodies.ksy has `u4`. The bytes are the same.

## ResultRange

The names `offset` and `size` come from the shape and the captured News calls, with no address
behind them, so both are hypotheses.

## Messages up to the menu

Every captured request and reply of the calls ported here decodes and encodes to the same
bytes. No reply of our server had to be excused.

### GetPrivileges takes a locale

The `.ksy`, docs/services.md and internal/services/privileges.go all say `GetPrivileges` has no
arguments. Every captured request (58) holds one `String`, a locale code. Our Go server never
read it, so nothing showed this. The name `locale_code` is inferred from the text, as
`SetLocaleCode` sends the same kind: a hypothesis. The writer was not looked for.

### External accounts

`ubi_account_response` in the `.ksy` reuses `account_status` for an element, and the Go server
writes that too. docs/field-semantics.md read the element decoder `0x13ead98` as
`{u32, string, string}`, which `ExternalAccount` follows. The captures cannot decide: every
reply has a count of 0. The audit confirms it: `0x13ead98` is called from one place, the loop
over the list in the account reader (`0x13eb484`), and EBOOT 1.0 has the same at `0x767bd8`.

### Calls with no capture

`Register` (`0x0B` method 1) and `LoginEx` (`0x0A` method 2) were never captured.

- `Register` takes a list of station URLs: the audit read its writer (`0x141f49c`).
  UPlayBrowser.ppu.elf calls it or `RegisterEx` from `0x2d0fcc` (docs/uplay.md) and decodes
  three values at `0x2eddf0`.
- `LoginEx` follows the `.ksy`: a name and an `AnyData`. Its reply is that of `Login`.

### Seen in every capture

`GetItem.always_zero` is 0, `GetFileListOnGameStorage` asks for 0 to 50, a `Privilege` has
`key` equal to `id`, and a login reply has no special protocols and empty text after them.

### Privileges do not permit online play

`privileges_response` in the `.ksy`: identifier 1 was described as the one that permits online
play. It does not: `PLAY_ONLINE` is never tested in either program. The entries that gate
content are 1000 to 1008, and the code that consults them reads booleans out of the local save
file, not out of this reply. Nothing has been shown to change what the client lets a player do.
docs/services.md still states the refuted claim ("Cannot be empty", privilege 1 "is what
permits online play at all").

### The settings archive travels in the GetItem reply

The `.ksy` (`get_item_request`, `game_file`) and docs/field-semantics.md say the archive is
transferred by `TaskRDV_GetFile` and that `GetItem` is not the real fetch;
docs/proto-open-questions.md lists that transfer as not described. Settled by the captures: all
77 `GetItem` requests of the game name a settings archive, and the replies carry it, up to
510854 bytes. In 273 of 274 replies the length is a size that the file list of the same capture
gave for that name (capture 20260811-172318-rdv is the first with a reply).

The `.ksy` points that stand: `success` is thrown away, so false does not stop a load, and the
size in the file list is the gate. A size that differs from what is delivered fails the CRC
check, which looks like a corrupt archive, so no size may be listed for a file that cannot be
served. What a nonzero `always_zero` would select was never exercised.

### Names of the account fields

The program holds no names for them; ref/acb-rdv has a `UbiAccount` with these. So they are
hypotheses, although docs/proto-coverage.md calls them fully understood: it rates what is done
with the value. Confirmed are `username`, `password` and `email` (a live registration sent what
was typed, internal/services/ubiaccount.go), `country_code` (two letters in the logged bodies,
though the player does not type it: see "The account calls"), `opt_in` and
`third_party_opt_in` (the two boxes, docs/accounts.md) and `exists` (its consumer). The same
rule makes hypotheses of the special protocols and `return_message` of the login reply,
`GetItem.success`, `min_elements` (no code tests it as a window offset) and a privilege's
`description`.

`exists` false is an ordinary reply, and how the registration screens are reached. It was once
recorded as "must be true". docs/field-semantics.md still says that what false does is unknown:
it read only the multiplayer program, and the consumer is UPlayBrowser.ppu.elf 1.0 `0x13bb0c`.

### Other warnings of the `.ksy`

- Login: `UbiAuthenticationLoginCustomData` is dead code (no pointer to the class name in the
  data), and the PSN ticket does not travel on login but on `RegisterEx`. `return_message` was
  once called a server build the client does not require; it must be there, but is not read.
  `RVConnectionData` (0x141d3c4) has exactly three fields, and each special protocol is one byte.
- Register reply: the URL carries what the client chose (`prudp`, `sid`, `stream`), which a
  peer uses as sent, so only address and port are corrected. Without `stream` it means stream
  0, which is no transport. A random connection identifier has to reject 0.
- Station URLs: unrecognised keys must survive, as the URL is passed on to peers, and a wrong
  or missing key fails silently. `type=3` (public and behind NAT) on the observed address is
  not a defect, although it was once recorded as one.

## Sessions, probes and contacts

Every captured request of these calls decodes and encodes to the same bytes, and so does every
reply but the four below. All station URLs in them come back byte for byte. Every captured
reply here is our own Go server's (`InitiateProbe`'s is the game's).

### Settled by the captures

- **Attribute 7 exists.** The `.ksy` (`session_property`) and docs/services.md say that `7`
  ("is private") appears at no write site, and our earlier reading here followed them. All 62
  `CreateSession` requests send it, 1 when `0x6e` is 2 (24 calls) and 0 otherwise (38).
  docs/matchmaking.md (menu entry table) and docs/findings-log.md had already recorded `0x7` as
  the privacy flag. The write site has not been found. So "there is no privacy flag" is wrong
  too, although the slot split stands: docs/services.md, docs/play-now-lifecycle.md (attribute
  table) and docs/proto-coverage.md (`0x6e`) still say it.
- **The language filter is searched on.** The `.ksy` (`session_attribute`) and docs/services.md
  say `0x67` is never on a search. 967 of 2,815 captured searches carry it.
- **`0x69` can be `0xffffffff`.** 412 searches send it with a maximum of 1. That is what own
  band 0 less the compiled ladder's radius of 1 gives (inferred, see "Search"). A matcher that
  compares it unsigned matches nothing.
- **A host does not send its current slots.** Every `CreateSession` sends 3, 4, 7, `0x64` to
  `0x68`, `0x6b`, `0x6c`, `0x6e`, `0x6f` and `0x70`: not 5 or 6, which a search result must
  hold.
- **The sets are not nearly disjoint.** `0x64`, `0x67`, `0x68`, `0x6b`, `0x6c`, `0x6e` and
  `0x70` are on both a session and a search.
- **`AddParticipants`** puts the host in the first list on a ranked or public session and in the
  second on a private one, which is what names the two lists.

### Search

Every captured search carries `0x64`, `0x69`, `0x6a`, `0x6b`, `0x6c`, `0x6e` and `0x70`, and 7
to 10 parameters in all, as the search relaxes. `0x6d` is on the 2,706 searches with
`query_mode` 2 and on none of the 109 with 1. `query_mode` is odd for a caller without a
session and even for one with: 01.05 computes `base + 2 * SearchStrategy`
(docs/play-now-lifecycle.md), so compare the parity and not the value. Modes 3 and 4 were never
captured here.

The captured searches all have `0x70` = 0, so they are 1.0's. The 1.0 search relaxes through a
compiled ladder of six passes, counted down from 5 (docs/matchmaking.md,
docs/play-now-lifecycle.md):

| Pass | `0x69`/`0x6a` | `0x68` country | `0x67` language |
|---|---|---|---|
| 5, 4 | own band exactly (`0x14d590`) | yes | yes |
| 3 | own band ± the radius (`0x14d7a0`) | yes | no |
| 2, 1 | 0 and 6 (`0x14d730`, `0x14d760`) | yes | no |
| 0 | 0 and 6 | no | no |

The radius is 1 in the object that the constructor at `0x16b0334` fills (global `0x2321b40`);
docs/matchmaking.md leaves open whether anything overwrites it. The captures agree: the 967
searches with equal bounds are the 967 with `0x67`, and the widened ones are 3 to 5 and
`0xffffffff` to 1.

**The `.ksy` comment on `0x69`/`0x6a` is wrong for 1.0.** It takes the bounds from the
`<SearchParams>` steps of the settings archive (own band less `LevelRangeMinus` to own band
plus `LevelRangePlus`). That is 01.05 only: the 1.0 program has no parser for the block
(docs/play-now-lifecycle.md, "The disc build cannot read any of this"). docs/matchmaking.md
("The rung shape is served, not compiled in") and docs/game-data.md ("Game bricks") state it
without limiting it to 01.05, as does the decision table of docs/play-now-lifecycle.md; its
section 5 does limit it.

`0x64` was once named a checksum of the settings archive. It is not one. `0x6b` is never
relaxed, so a client that stopped sending it would match nothing.

### Other points of the calls

- `LeaveSession` (9 calls) and `AbandonSession` (49) share a body and a Go handler.
- `MigrateSession`: the four captured callers name only the session. That the reply is a session
  key was `ref/acb-rdv`'s; the audit found that the client does read one (`0x14a4040`).
- docs/services.md says that the body of `RequestProbeInitiation` was never decoded byte for
  byte against a capture. The replay settles it: all 795 are a list of station URLs.
- `GetSession` (`0x2A` method 6) and `LookupPrincipalIds` (`0x53` method 2) were never
  captured. They are in `tests/messages/test_uncaptured.py`.
- `Invitation` is inferred from our Go server and `ref/acb-rdv`. No capture holds an invitation
  call.
  `created` is what orders the list, most recent first.
- `InitiateProbe`: the 1,106 captured URLs are our server's, and hold only `address`, `port`
  and `sid`. The `.ksy` says that a peer URL without `stream` reaches nothing; the game's empty
  answer does not show what it did with these. docs/services.md has the live record.

### SonyNP

No capture holds an identity. 42 replies are empty, and the other four are wrong: captures
20260811-202043, -202544, -202901 and -203313 (all `-rdv`) are from before `sonynp.go` was
written, when a probe handler sent each principal with a `u32` 0 where the `QBuffer` belongs
(commit `da056d6`). `KNOWN_BAD_REPLIES` excuses them. So the entry layout of
`LookupSceNpIds` rests on the embedded DDL and the client code at `0x13d4d50`, not on bytes.

The names inside `SceNpId` are Sony's structure as RPCS3 reconstructs it
(`rpcs3/Emu/Cell/Modules/sceNp.h`), an outside source. The client copies nine words and reads
none of the members on its own.

## News, statistics and Uplay

Every captured request of these calls decodes and encodes to the same bytes, and so does every
captured reply. With them every captured call has a class. All replies are our own server's.

### Settled by the captures

- **`GetChannelsByTypes` takes a result range.** After the list of types come eight bytes, offset
  0 and size 1 in all 53 captured requests. internal/services/news.go reads only the list, the
  `.ksy` has no type for the method, and docs/proto-open-questions.md lists both bodies as not
  described.
- **The body of `SendPlayerStats`** was described nowhere in the `.ksy`
  (docs/proto-open-questions.md says so). 22 captured requests follow the layout of
  internal/services/playerstats.go. Each names statistic 1 with one part, then 10 or 11 with 25.
  The byte after a value is 0 on statistic 1 and 2 on the other 550 parts. Every tag is 1,
  every string empty, and `int64` and `double_bits` are nonzero in all 572 values, although the
  client sets neither: leftover stack bytes, so two submissions cannot be compared byte for byte.
- **Not every news request names recipient 2.** docs/services.md ("News") says every one does.
  277 captured requests of `GetNewsHeaders` and `GetNumberOfNews` do, and 6 name recipient 1,
  which is what the client asks when channel 1 was published. All have type 2.
- **`GetRewards` has arguments.** All 58 captured requests carry offset 0, count 100 and two
  strings. The `.ksy` already corrects the claim that it has none; docs/services.md
  ("UplayWin") still writes `GetRewards()`, and our Go server ignores the body.

### What no capture shows

- `ReadStatsLeaderboardByRange` and `...ForPlayer` were captured twice each, answered with
  errors. No leaderboard reply was captured: the shape rests on the dispatcher and on the
  console test of 2026-08-24 (docs/leaderboards.md). Method 6 was seen in that test but is not
  in our captures.
- Every captured `GetRewards` reply and `GetChannelsByTypes` reply is an empty list. So the
  layout of `Reward` rests on the overlay's decoder and our Go server. The elements of a channel
  list are `NewsChannel`: the audit read the list reader (`0x1ad2cc4`), which calls the reader of
  `GetNewsChannel`'s reply (`0x13e6eb4`).
- `SetActionCompleted`, `SetActionsCompleted`, `GetActions` and `GetUserToken` are known from
  server logs and the overlay's decoder `0x13f390` (docs/uplay.md).

### Who sends the Uplay calls

docs/uplay.md finds request stubs for methods 7, 9 and 11 in `UPlayBrowser.ppu.elf`, and none
for 8. The bodies logged for 8 and 9 came from the game (docs/uplay.md, "How a Uplay action
completion reaches the server"), and the audit found both writers in EBOOT 1.0 (`0x4422b8`,
`0x4420b0`) and none in the multiplayer program. EBOOT's own decoder agrees with the overlay's
on the replies. For 9, internal/services/uplaywin.go says the game asks and not the overlay,
although the overlay has a stub.

The `.ksy` (end of the `0x78` section) says the return type of method 11 is not established.
docs/uplay.md settles it since: one string.

There is no DDL for `UplayWin`. The names of `Reward` and `Action` follow our Go server and the
overlay's REST types, `sort_expression` follows acb-docs' `GetRewards`, and `GetUserToken` is an
outside name for the method, so they are hypotheses.

### `GetRewards`, settled and open

- **`culture_name` carries a culture code.** All 58 captured requests hold one of the form
  xx-XX. The `.ksy` (`get_rewards_request`), docs/proto-open-questions.md ("The value it
  carries was never characterised at all") and docs/proto-coverage.md (`get_rewards_request`)
  call the value unknown. The name is acb-docs', and the captures bear it out. No capture varies
  it, and no effect on the reply has been seen.
- `sort_expression` is "Code" in all 58. It was never varied, so what a server should do with it
  has not been observed; a live capture with it changed is the next step. A static search for it
  and for the culture's source found nothing and is exhausted (`.ksy`, `get_rewards_request`).
  `offset` 0 and `count` 100 are the only values seen.
- "No arguments" was once recorded from an empty capture of method 11 put to the wrong method.

### Statistics

`part` identifiers, their names and the formulas of the derived ones are in
docs/field-semantics.md. What a server has to hold to:

- The client requests 27 parts and submits 25: 6 and 7 are asked for and never submitted, 21
  the reverse.
- The screens add statistics 10 and 11 together for totals and take the larger for records. A
  server that writes one value to both sees lifetime figures doubled.
- In the client's 100-byte block a part sits in slot `part - 1` below 6 and `part - 4` above 8
  (`.ksy`, `stat_part`).
- A kill's score comes from the settings archive, so part 11 depends on the archive served.
- `write_policy` is read by nothing on the receive path, and every submission call passes a
  literal, so nothing we send changes it. The DDL names no values for 0 and 2. Submitting the
  same experience figure twice would settle whether a server should add it.
- Submitted figures are totals, except experience (statistic 1), which the byte 0 marks as
  believed to be one match's gain. The comment on `sendPlayerStats` in
  internal/services/playerstats.go calls every figure a total.
- docs/services.md ("HermesPlayerStats") still calls the entry's rank and ratio two unknown
  zeros and the byte after the first value a "present flag". docs/field-semantics.md says it is
  no such thing, and docs/leaderboards.md names the rank.

The leaderboard addresses in the classes and the `.ksy` are partly the update's: docs/leaderboards.md
read the screens in `mp_scimitar_fin.elf` 01.05, where the menus exist, and the marshallers and
dispatcher in 1.0.

### Leaderboards

- Methods 4 and 5 both need the rows to be consecutive ranks. For the ME button the first row
  must be at or above the start of the player's page. A board shorter than a page cannot fill it
  with real rows; our server pads it, which is its own convention (docs/leaderboards.md).
- An empty reply to method 5 with count 1, for a player not on the board, is safe.
- Method 6 was only ever observed with one query. What several would mean for the single
  `board_total` is not determined. A named player with nothing on the board safely gets no row.
  Its ranks need not be consecutive, only nonzero; whether the retail service sent ranks within
  the named set or on the whole board was never observed. A `board_total` of 0 is safe only
  with no rows.

### Single-player values

`board_id` was only ever 1, and what other values select is not established. No `value_string`
was seen filled. Only two entries of the recorded body hold data, too few to say which field
`type_value` selects (docs/proto-open-questions.md). Nothing shows that the 0x6C reading of
`write_policy` (2 replaces, 0 adds) holds on 0x65.

### News

- `GetNewsMessages` is issued only by the multiplayer program, once after every
  `GetNewsHeaders` that returned an item (marshaller `0x13e82f0`).
- **The PC reference server's header layout is wrong for this game.** It has four `u32`, a
  string, then three `DateTime`. A reply in that shape is misread from the fifth field on.
- **`recipient_id` is disputed.** The `.ksy` says the client matches on it, and
  docs/field-semantics.md rates that high. Neither names the comparing code, and the `.ksy`
  also says the title menu reads only `text` and `link`. It stays a hypothesis.
- `parent_id` and `sender_principal` go out as 0, as do `life_time` and `flags`; the title menu
  accepts that. No consumer of the four was found, and a sweep of the whole program for one
  was never attempted. Before 2026-08-25 our server sent the caller's principal as the parent.
- The count's reader `0x2e2a64`, given without a program in docs/field-semantics.md, is a
  function of EBOOT 1.0. It tests the count at `0x2e2abc`.

An empty feed is an empty list, never an empty title. The `.ksy`, docs/field-semantics.md and
internal/services/news.go hold the warning that a zero-length string in a text slot crashes the
console; it was seen on `UbiAccountManagement` method 5, not on a news call. A reply longer
than one packet fragments, and news.go keeps the feed short for that reason.

The names `parent_id`, `sender_principal`, `life_time` and `flags` are those of `UserMessage`
in acb-docs, whose fields match. docs/field-semantics.md still has the old names in its table.

### Single-player statistics

internal/services/testdata/writeplayerstats.hex, copied to tests/fixtures, holds numbers and
empty strings only; its `pid` is the number our server gave the first account. `type_value` 1
on 27 of 72 properties and `write_policy` 2 on all hold in the captured body too.

## Calls no capture holds

None of these is in a capture, so a round trip only shows that a layout can be coded. What
backs each one:

| Calls | Request | Reply |
|---|---|---|
| `0x1D` 1, 4, 5, 6 | overlay stubs and logged bodies (1: 2, 4: 21, 5: 10, 6: 1) | overlay decoder `0x2ff9b4`, our Go server |
| `0x1D` 7, 8 | overlay stubs; 13 live calls each through our Go handlers, no body | the same |
| `0x1D` 9 | overlay stub only; never captured or logged | the same |
| `0x2A` 6 | build addresses; 2 live calls, no body | build decoder |
| `0x2A` 12, 14, 17 | our Go server and ref/acb-rdv only; no 1.0 program can send them | the same |
| `0x73` 1 | EBOOT's DDL, its writer and 23 logged bodies | none |
| `0x73` 3, 4, 5 | EBOOT's DDL and writers | DDL and, since 2026-12-25, the decoders |
| `0x73` 2, 6 | EBOOT's DDL only; no 1.0 program can send them | DDL and, since 2026-12-25, the decoders |
| `0x76` 1 | 23 logged bodies (19 distinct, tests/fixtures/virgin_bodies.hex) | none |
| `0x79` 1 | EBOOT's DDL, 1 logged body, 3 live calls without one | DDL, addresses that consume `sgid` |
| `0x79` 2 to 9 | EBOOT's DDL, some build addresses; live calls without a body | DDL, consumer addresses |

"Live calls" are the `msg="RMC call"` lines of our Go server in runtime/logs, which name the
call but hold no body. For `0x79`: 2: 8, 3: 22, 4: 8, 5: 8, 6: 8, 7: 3, 8: 3, 9: 34. The
handlers logged the values they read; `sgid` was 1, the handle served, in every one.

`GetSession` was logged twice, in acbserver-20260824-070907. docs/services.md,
docs/findings-log.md, docs/proto-open-questions.md and the `.ksy` (`get_session_request`,
`search_sessions_request`) say it was never called, or never sent.

Every logged request now has a class and replays: 720 bodies, none cut short (those of the
calls ported earlier included). `research/tools/bodies_from_logs.py` prints the counts.
`virgin_bodies.hex` holds numbers only; its `pid` values are the first two principals our
server handed out, as in `writeplayerstats.hex`.

### The account calls (`0x1D`)

The overlay (UPlayBrowser.ppu.elf 1.0) registers an account in the order 6, 7, 8, 5, 1, and
signs in with 4. Each of 1, 2, 6, 7 and 8 answers with a list of problems, empty for "fine".

- **Method 1 sends the whole account.** The table of docs/auth-model.md section 4 gives a
  six-field `BASE` (writer `0x2fb54c`); the same section later says it is all 14 fields, and
  so are the logged bodies.
- **A problem is its number.** `0x2faf7c` reads the `u32` alone, and the switch at
  `0x13ad48` to `0x13adac` picks the message: 0 or 9 the username rules, 2 the password's
  format, 3 the e-mail's, 5 a general failure, 7 the password holds the username, 8 the name
  is taken, 10 the e-mail is taken, anything else `InvalidParameter`. Only 8 appends the
  suggestions (`0x13adb0`). Every problem once went out as 0.
- A problem does not fail the call: the message shows and the screen advances, so a taken name
  cannot stop a registration.
- **Empty.** An empty list is safe, an empty string is not: three in the reply to method 5
  crashed a console, which recursed in the chunker that cuts the text into screens.
- **Errors.** Method 4's reply is empty, so a refusal is an RMC error. `0x80030064` and
  `0x80030065` are tolerated during Connect and reported as success; `0x80090004` shows the
  same sentence and is not (`0x13acd4`). docs/accounts.md is of two minds on the rest: "A
  `0x1D` handler must never return a non-nil error" against "methods 1, 4, 5 and 6" branching
  on a failure. docs/rmc.md (the `0x1D` row) states the first too. Method 3 has no failure
  handling.
- **GetTOS.** The page is headed "Ubisoft Online Privacy Statement" (it was once recorded as
  terms of use). The second string is the one shown; no consumer of the other two was found.
  A search for a "Privacy" or "TermsOfUse" string in EBOOT.elf found none, and a sweep for
  three qString reads in a row (`0x750670`, program not named) found only shared readers. A
  live capture with `html_version` changed is what is left.
- Sign-in matches the login against username or e-mail; the field is `email_mc`, labelled
  `IGA_Username`.
- The names `description`, `html_version`, `locale_code`, `content` and
  `storing_info_question` are acb-docs'.
- Method 9 was never captured or logged. docs/auth-model.md ("Suggested order of work") says
  the console's create page "never sends a country or a date of birth". The country half is
  wrong: both logged `CreateAccount` bodies and all 10 logged `GetTOS` bodies hold a two-letter
  country code. The player does not enter it: the console's create form has no country field
  (docs/discfeu-map.md, section 1.3). docs/accounts.md:302 lists country among the fields of the
  form, which is wrong. The date of birth half holds: it is 0 in both.

### Invitations

docs/services.md and the `.ksy` call these shapes inferred. None of the three calls was
captured or logged. The Invite button was used twice on 2026-08-23 and no `SendInvitation`
arrived, because the game sends the invitation through PSN (`sceNpBasicSendMessageGui`,
docs/services.md, "The in-game Invite button never reaches this server"). `session_type` 0 as "any" and a
range `size` of 0 as "no limit" are our server's choice, by analogy with the search. The
reference server's `DeclineInvitation` (18) and `CancelInvitation` (19) are not implemented.

### The single-player boards (`0x73`)

ref/acb-rdv puts the protocol at `0x77`; nothing in either program registers 119. The five
reads use the flat encoding of `0x6C` and `0x79` and have never been exercised. The game holds no
writer for 2 and 6, so three of them can be asked for. `GetFriendScores` calls its list
`friendIDs` in the DDL; the `.ksy` shares one type with `GetPlayerRanks` and calls both
`player_ids`. The 23 logged submissions came just after the Project Legacy sync. A player with
no score who asks `GetRanksNearPlayer` gets the head of the board from our server, which is a
choice of ours.

The reply decoders were read on 2026-12-25 and agree with the DDL. They also corrected this section, which
said that our server ranks every board ascending because of the name `timeInMilliseconds`: boards from 100 up
hold points, and higher is better. See [2026-12-25-challenge-replies.md](2026-12-25-challenge-replies.md).

### The session report (`0x76`)

There is no DDL and no string that names it; the report builder in the 01.05 program was never
looked for, and is the one static way to the unknown fields. `begin` and `end` decode as dates
of the sessions, `host` is true for one console of each match and `pid` matches the sender,
which is what confirms those four. `score` (3450, 500 and 100) and `kill_number` (2 and 10) are
0 on every opening report and every quit. Our server files a report under the sender, not under
`pid`.

### Project Legacy (`0x79`)

The calls come from "Sync to AC: Project Legacy" on the Animus Facebook page, which title update
01.01 makes appear; 01.00 registers the protocol and sends none. It is a proxy: the console never
speaks to Facebook. Cash goes into the purse, or is kept in the save until a character is
active. Each set landmark bit pays that entry's reward from the game's own data, and each
contract splits its experience among the recruits assigned to it and adds its reward to the
florins. The cape setters have no
other caller.

A jump table at `0x1d8970` sends the calls one at a time: 1 (only without an `sgid`), 3, 4, 6,
5, 2, and from the idle state 8 and 7. An error, a reply that cannot be read and sixty seconds
of silence all end the chain and harm nothing. `UpdateContracts` is `u64` and a `ContractType`
in the DDL and three fields in the `.ksy`; the bytes are the same. A list is a count and its
elements with no header (`0x15e6060`), and primitives go straight into the stream
(`0x6e7f48`). `collections` above the stored value stores the literal 1 and calls both cape
setters (`0x9dd638`, `0x9dd644`). The landmark table has 13 entries and the contract table 25.
Recruit ids are save state, not game data, so only `UpdateAssassins` can tell a server which
exist.

The addresses are in EBOOT 1.0. docs/facebook.md section 2 says "Everything below describes
`APP_VER 01.00`"; its top box says so of sections 1 to 6 and names no version for section 7,
where most of these come from. They sit in the functions that section 5 names for 01.00 (the
page at `0x9F2F38`, its render at `0xA04784`), and the title update is linked anew. The calls
themselves were seen under the title update.

## Calls without a known layout

This section listed `0x1D` 2 and 10, `0x6C` 1 and 7 to 12, `0x14` 12 and 13, and `0x2A` 18 and
19. The audit settled them: neither 1.0 game program can send any, and the overlay cannot send
`0x1D` 2 or 10. What is open now is in [open-questions.md](open-questions.md).

## The removed descriptions

`protos/prudp_packet.ksy`, `rmc_message.ksy`, `quazal_types.ksy`, `rmc_bodies.ksy` and
`docs/proto-coverage.md` were removed once the classes replaced them. Git history has them: the
last commit that holds them is `5cfc6bf`. Where this note says "the `.ksy`", it means these.

What of theirs has no class, and where it is:

- The body of the secure CONNECT packet (`connect_payload`) and what its ciphertext decrypts to
  (`connect_challenge`: principal, connection identifier, challenge): docs/transport.md, "The
  CONNECT challenge". Step 2's server declares them. Nothing shows that the client's trailing HMAC
  has to be right, or what the connection identifier is used for; both readings are presumed.
- The compression byte in a decrypted payload: `acb.prudp.packet`.
- Stream types of a virtual port, the `V` flag and raw packets: docs/transport.md.
- Result codes: docs/rmc.md, "Result codes"; `0x80090004` and the two tolerated codes are under
  "The account calls" above.

What docs/proto-coverage.md rated "believed", where no class or note said so:

- Session attributes 5, 6, `0x32`, `0x33`, `0x65` and `0x6c` are named by their place in the
  session and search containers. No consumer of one of them settles what it means. 5 and 6 are
  required on a search result; "current", as against the maximum of 3 and 4, is the weaker half.
- The limits of a `Gathering`'s participants are given their sense by `ref/acb-rdv`, not by any
  code of the game.
- The `version` of the settings archive's container and of the compressed container was never
  tied to any behaviour of the client.
