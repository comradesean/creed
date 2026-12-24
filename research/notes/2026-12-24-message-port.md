# Porting the message layouts to Python (2026-12-24)

What did not fit beside a field. Addresses are in the 1.0 multiplayer program unless they say
otherwise. The sources are the `.ksy` files and the documents named; nothing here was read from
the programs again.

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
- `0x6d` is computed as the maximum players less N (`0x14d4f8`, `0x14d63c`) and compared with
  free slots. If N is the size of the group, the name has the sense backwards.
- `0x6e` chooses public or private slots at `0x14b7c8`.
- `0x6f` is stored as one byte at session `+0x10` (`0x13aa0f4`); the setter `0x13a3b68` tests
  bit 0.
- `0x70`, like `0x64`, is copied from the session configuration (`0x15f964`) and taken over on
  joining (`0x15f7fc`). It differs between builds, so 1.0 and 1.05 never match each other.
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
reply has a count of 0. The decoder was identified by its call site only.

### Calls with no capture

`Register` (`0x0B` method 1) and `LoginEx` (`0x0A` method 2) were never captured.

- `Register` takes the station URL list that `readStationURLs` in internal/services/secure.go
  reads, so it is a hypothesis. UPlayBrowser.ppu.elf calls it or `RegisterEx` from `0x2d0fcc`
  (docs/uplay.md) and decodes three values at `0x2eddf0`.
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
with the value. Confirmed are `username`, `password`, `email` and `country_code` (a live
registration sent what was typed, internal/services/ubiaccount.go), `opt_in` and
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
- `MigrateSession`: the four captured callers name only the session. The reply with the key
  back is `ref/acb-rdv`'s; it was chosen because a decoder that reads nothing ignores eight
  bytes, and one that expects a key would read past an empty body.
- docs/services.md says that the body of `RequestProbeInitiation` was never decoded byte for
  byte against a capture. The replay settles it: all 795 are a list of station URLs.
- `GetSession` (`0x2A` method 6) and `LookupPrincipalIds` (`0x53` method 2) were never
  captured. They are in `tests/messages/test_uncaptured.py`.
- `Invitation` is inferred from our Go server and `ref/acb-rdv`. No capture invites anybody.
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
  layout of `Reward` rests on the overlay's decoder and our Go server. That the elements of a
  channel list are `NewsChannel` is a hypothesis: the dispatcher (`0x13e78b4`) is said to return
  channels, and no element reader was named. A capture of our server publishing one, or reading
  that list reader, would settle it.
- `SetActionCompleted`, `SetActionsCompleted`, `GetActions` and `GetUserToken` are known from
  server logs and the overlay's decoder `0x13f390` (docs/uplay.md).

### Who sends the Uplay calls

docs/uplay.md finds request stubs for methods 7, 9 and 11 in `UPlayBrowser.ppu.elf`, and none
for 8. The bodies logged for 8 and 9 came from the game (docs/uplay.md, "How a Uplay action
completion reaches the server"). So `SetActionCompleted`'s request is not the overlay's, and the
reply classes of 8 and 9 rest on the overlay's decoder: the game's own was not read. For 9,
internal/services/uplaywin.go says the game asks and not the overlay, although the overlay has
a stub.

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
- The count's reader `0x2e2a64` is given without a program in docs/field-semantics.md.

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

