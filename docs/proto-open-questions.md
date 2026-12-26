# Protocol open questions

> Paths under `internal` and `cmd` are those of the Go server. Once it is removed, they are in
> the tag `go-final`.

**Historical.** The rows that were still open are in
[`../research/notes/open-questions.md`](../research/notes/open-questions.md), and the layouts are in
[`protocol/reference.md`](protocol/reference.md). `rmc_bodies.ksy`, `rmc_message.ksy`,
`quazal_types.ksy`, `prudp_packet.ksy`, `npticket.ksy` and `proto-coverage.md`, named below, were
removed on
2026-12-24; git history has them.

Two working lists, written 2026-08-25 against the state of `protos/*.ksy` on that day.

1. **[Needs more investigation](#1-needs-more-investigation)** — packets and fields that are partly
   understood. Something is named, or believed, or two sources disagree, and none of it is settled.
   Each entry says what evidence would settle it.
2. **[Known to exist but completely unmapped](#2-known-to-exist-but-completely-unmapped)** — calls
   we know happen, or that a protocol declares, for which there is no body description at all. Each
   entry says how we know it exists.

This is a *working* list, not an index. `proto-coverage.md` was the index — it
sorts every field of every `.ksy` file into fully understood / believed / completely unknown and is
the place to look up a field. This document only holds what is open, plus the reason it is open, and
it is the successor to the "calls with no `.ksy` body at all" note that `proto-coverage.md` used to
carry.

A note on tiers, because the distinction does real work here. *Fully understood* means a cited
consuming address in one of the game binaries, or a behaviour observed on the console. *Believed*
means an inference — from another Quazal title, from the PC community server `ref/acb-rdv`, from the
outside documentation set `Phoenix-Assassins/acb-docs`, or from a plausible reading that stops short
of a consuming instruction. **An adopted name is not a resolution.** Where `acb-docs` declares a
structure whose field types and order match a layout decoded here field for field, its name is taken
— but that says what the field was called on the PC and MacOS builds, not that anything in the PS3
build reads it.

---

## 1. Needs more investigation

### 1.1 Contradictions between two sources

These are the sharpest entries: two things this project holds are incompatible, so at least one is
wrong.

**`typeValue` means opposite things on `0x65` and `0x6C`.** Both protocols are
`PlayerStatisticsProtocol` and both carry `EBOOT.elf`'s DDL field `int8 typeValue`. On `0x6C` the
byte is `stat_value.type_tag`, and `1` is confirmed to mean int32 — the getter at `0x1397544`
compares against `1` and leaves the destination untouched on anything else. On `0x65` the only
capture we have (`internal/services/testdata/writeplayerstats.hex`) has its two data-bearing entries
the other way round: property 3 carries a float (0.1111111, one ninth) under `typeValue` 1, and
property 30 carries the integer 2 under `typeValue` 0. The byte is also constant per property there —
27 of the 72 properties carry `1`, the other 45 carry `0`, and no property carries both — which
looks like a declared type per property rather than a per-value tag.
*What would settle it:* more `WritePlayerStats` captures, from a save with more properties non-zero.
One entry with a non-zero `valueInt` under `typeValue` 1 kills the candidate reading outright. This
is cheap — the call fires on ordinary single-player progress.
*Also note:* `services.md` currently says `typeValue` "varies in a way that has not been shown to
select between them". That was written before anyone checked the correlation, and the correlation
above is now on record; it is still not a proof.

**`internal/rmc/protocol.go` says `0x65` and `0x6C` are the same service. Everything else says they
are not.** The comment on `ProtoSinglePlayerStats` reads "they are not separate services, and
whatever answers `0x6C` should answer `0x65`". `internal/services/singleplayerstats.go`,
[`services.md`](services.md) and [`protocol-inventory.md`](protocol-inventory.md) all say the
opposite, and cite the reason: `EBOOT.elf`'s embedded DDL declares exactly one method for `0x65`,
and its dispatcher agrees, comparing the method id against `0x8001` and erroring on anything else
(`0x333e54`). `0x6C` has six. **This is a documentation contradiction, not a protocol question** —
the evidence is one-sided and the Go comment is simply stale. It is flagged rather than edited here
because that file is mid-change in the working tree.

**~~`game_file.size`: the `.ksy` and `gameinfo.go` disagree~~ — closed 2026-08-25.** They were not
really in conflict. The `.ksy` traces the size to the receive buffer and the trailer CRC-32 rejection
at `0x46e7fc`; `gameinfo.go` said it did not know whether the client reads it as a byte count. Both
could stand, because this server never advertises a length it invented: `sizeOf` answers from the
settings store, whose `SizeOf` runs the same loader `GetItem` serves the bytes with, so a listing
carries the exact length that will be delivered. Every lookup in `runtime/logs` shows `known=true`.

The fallback that prompted the flag is gone. It advertised 58484 -- the PC 1.05 reference archive --
for an item the store does not have, which was wrong in both cases that reach it: an uncatalogued
settings archive makes `GetItem` fail outright, and any other unknown name is answered with an empty
buffer. It now advertises zero, which is what the client is about to receive either way. So the
latent-overflow question the `.ksy` raises is unreachable rather than open, and the transfer *is*
exercised: three archives of 58484, 1160 and 40 bytes drew three distinct outcomes from the retail
client.

**`protos/rmc_message.ksy` had `AC2RomeLeaderboard` at `0x77`.** Fixed to `0x73` in the same pass
that wrote this document; recorded because it is the last place the `ref/acb-rdv` value was still
being asserted. Nothing in either binary registers 119.

**`protocol-inventory.md`'s annotated Virgin body calls the `u64` at offset 4 "a type word".**
[`services.md`](services.md)'s field table for the same body, and `internal/services/virgin.go`, both
call it `sessionID`, and the captures back that: both consoles send the same value for the same
match. The inventory's annotation predates the field table and is stale, not a competing reading.

### 1.2 Named but uncited — the eleven adopted names

Eleven fields in `rmc_bodies.ksy` were renamed on 2026-08-25 from a structure match against
`acb-docs`. Nine of them have **no consumer anywhere in this build**, and the name is the whole of
what was gained:

| Field | Adopted from | What is still missing |
|---|---|---|
| `news_header.parent_id` (was `publisher`) | `UserMessage` | Any reader. The title-menu fill loop at `0x2E3628` touches `text` and `link` only |
| `news_header.sender_principal` (was `unknown_5`) | `UserMessage` | Same |
| `news_header.life_time` (was `unknown_7`) | `UserMessage` | Same |
| `news_header.flags` (was `unknown_8`) | `UserMessage` | Same |
| `ubi_privacy_request.html_version` (was `flag`) | `GetTOS` | Any effect. Observed only as 0 |
| `ubi_privacy_response.locale_code` (was `first`) | `TOS` | Any reader |
| `ubi_privacy_response.storing_info_question` (was `third`) | `TOS` | Any reader |
| `get_rewards_request.sort_expression` (was `kind`) | `GetRewards` | Any server-side effect. Only ever `"Code"` |
| `get_rewards_request.culture_name` (was `identifier`) | `GetRewards` | A culture code, `xx-XX`, in all 58 captured requests ([port note](../research/notes/2026-12-24-message-port.md)). No effect on the reply was seen |

(The other two renames are not open. `ubi_privacy_response.content` was already established by
experiment as the rendered string — which is what makes the other two `TOS` names credible — and
`ubi_account_problem.description` is a cited negative finding: the accessor at `0x2FAF7C` returns the
numeric code and nothing else.)

*What would settle any of these:* for the four `news_header` slots, a full-binary sweep for another
reader of the decoded object's offsets +20 / +28 / +32 — never attempted, because without a symbol
or a narrower entry point it is too broad to conclude anything from. For `html_version`, a live
capture with the byte flipped and the resulting screen watched; static reading is exhausted, because
no `"Privacy"` or `"TermsOfUse"` string exists in `EBOOT.elf` to anchor a decoder search from (the
heading is Flash-side text). For the two `GetRewards` strings, a live capture with the value varied
against an observed server-side effect — there is no DDL tree for UplayWin in any binary, so nothing
can be recovered statically.

### 1.3 Believed but not confirmed

**The first three entries, on `0x73`, were answered on 2026-12-25** by reading `EBOOT.elf`: the layouts are those of
its decoders, boards from 100 up hold points and rank the highest first, those below hold a time, most likely in
hundredths of a second, and `friend_ids` are the principals of the PSN friends. See
[the note on the replies](../research/notes/2026-12-25-challenge-replies.md). That no read was ever recorded is still
true. The entries stand as they were written before.

**Every `0x73` AC2RomeLeaderboard type except `ac2_rome_submit_stats_request`.** Method 1 has been
seen 23 times on the wire; **methods 2 through 6 have never been observed at all**, in either
direction. Their names and field types are strong — recovered from `EBOOT.elf`'s own embedded DDL,
not adopted — but the *encoding* is this build's flat-structure convention carried over from `0x79`
and `0x6C`: a DDL structure is just its fields, a list is a `u4` count then that many elements. That
convention is well established elsewhere and has never been exercised here.
*What would settle it:* one capture of any read. Reaching Virtual Training's leaderboard screen in
single player should produce `GetRanksCount` and `GetRanks` together. Until then, treat a client
crash on these replies as a layout question first.

**`ac2_rome_submit_stats_request.mission_type`, and what a submitted figure is.** The DDL calls the
third field `timeInMilliseconds`, which is the only reason this server ranks ascending. Whether every
`mission_type` value carries a time rather than a score is unchecked, and no table of mission values
exists in the binary. This is why the Go server's `challenge_scores` keeps every submission rather than
reducing to a best-per-player on arrival: if one band turns out to be a score, only the ordering was
wrong and the data is still there.
*What would settle it:* submitting two known runs to one mission and reading the board back.

**`ac2_rome_submit_stats_request.friend_ids` is empty in all 23 captures.** The non-empty case has
never been exercised in either direction, so nothing is known about what the client does with a
reply that used it.

**`virgin_information_request` — every field name.** The layout is confirmed: all 19 captured bodies
are exactly 44 bytes, decode with nothing left over, and the values agree with each other across the
open/close pair. Two fields are better than that — `pid` matches the session principal on both
consoles, `host` is true for exactly one console per session, and `begin`/`end` decode under
`quazal_types::datetime` to the capture's own dates and times with each pair minutes apart in the
right direction. But **there is no DDL tree for `0x76` in any binary** and no string mentioning
Virgin outside the update's source path, so every *name* comes from `acb-docs`.
*What would settle it:* locating the report builder in the 01.05 `mp_scimitar_fin.elf`. It has never
been looked for, and it is the one static avenue this protocol has.

**`virgin_information_request.score` / `kill_number`.** Plausible on their face — zero on every
opening report and every quit close, 3450/500/100 and 2/10 on the finished ones — but neither has
ever been checked against a figure actually seen in game.
*What would settle it:* one match played with the end-of-round screen noted.

**`sp_statistic.property_id`.** The ids run 1..72 contiguously and the DDL names the field, but not
one individual id has been mapped to anything. This is the same field-understood / values-unmapped
shape as the Project Legacy bit tables. Note that the `0x6C` part-identifier table was recovered by
serving each part its own identifier as its value and reading the game's Progression screens — the
same experiment is available here and has not been run.

**`write_player_stats_request.board_id`.** Observed as `1`, never anything else. What other values
exist, or select, is unknown.

**`get_item_response.external_accounts` (the element shape).** Recorded in the `.ksy` as disputed:
this file reuses `account_status`, and a later reading of the decoder puts the element at
`{u32, string, string}` with a `0x10`-byte stride. The count is always zero, so neither has ever
been tested against a client. **Do not send one of these without settling it first.**
*What would settle it:* re-reading the decoder, or sending one and watching what the link app does.

**`sce_np_id.padding` / `unknown_opt` / `reserved`.** Believed on external corroboration from
RPCS3's own `SceNpId` reconstruction, not from this game. This game's client copies nine words
verbatim (`0x13d4d50`) and never inspects any of the three, so **no consumer can exist here to
find** — this one is permanently capped at "believed" and is listed so it is not re-walked.

### 1.4 Structurally unknowable, listed so nobody re-walks them

Four fields where the `.ksy` and `proto-coverage.md` both say "completely unknown" and where further
investigation is provably not available from this build. They are on the punch list and should stay
there, but they are not work.

- `contact_session.unknown_flag` — decoded, copied around by the container, inspected by nothing. The
  only instruction touching the offset is the generic `push_back` copy at `0x1b0eb14`. No observable
  client behaviour can depend on it, so it is not a live-capture candidate either.
- `read_stats_leaderboard_by_range_request.unknown_a` / `unknown_b`, and the same pair on
  `..._for_player_request` — hard-zeroed by the client's own thin wrappers on every path (disc
  `0x13cf1b8`, `0x13cf3fc`). The wrappers prove the slots exist and prove nothing can vary them.
- `gathering.unknown_policy_argument` / `unknown_flags` / `unknown_state` — both known producers
  (`SetDefaults` `0x13d7774`, `NewsChannel::Reset` `0x13e6e8c`) were re-checked and write only zero,
  or in one case bit 0 of the flags, which was already documented.
- `npticket.ksy` field 7 (`domain`) — example value `"un"` only. Checked against RPCN's own ticket
  issuer, which hardcodes the identical value with no comment. Both static avenues are exhausted.

### 1.5 Still open, and cheap

- **`sp_statistic.write_policy`** is `2` on all 72 entries of the one capture. `0x6C` reads the same
  DDL field as a merge rule (2 replace, 0 add a delta), which is itself an inference; nothing shows
  it holds here. No client-side reader has been looked for.
- **`virgin_information_request.game_mode`** takes values 2, 7, 8 and 13, preserved between a
  session's opening and closing report — **except** on the three closes that carry `has_quit`, where
  it becomes `4` while `unique_player_max` drops to `0` at the same time. Nothing explains that, and
  it is the one place the captured bodies do not simply agree with themselves. It is also the only
  reason to doubt the field assignment at all.
- **`virgin_information_request.platform`** is zero on all 19 bodies. Only a second platform, or the
  builder in the update binary, could say anything more.
- **~~Six exported store methods have no caller at all.~~** Deleted 2026-08-26:
  `CurrentPrincipal`, `RevokePrivilege`, `RevokeUplaySessions`, `SetXP`, `UbiGrantReward` and
  `VirginSessions` were referenced by nothing -- not production code, not tests, not the tools under
  `cmd/tools`. Removing them turned up three comments that referenced them, one of which was itself
  wrong: `internal/uplay`'s `principal` still said the REST surface carried no session of its own,
  which the session token made false. **That is the argument for deleting dead code rather than
  recording it** -- it was holding a stale claim in place.

  `SignedInPrincipal` and `UbiSetBalance` went too, on the same reasoning: a test is not a caller.
  `SignedInPrincipal`'s own test was deleted with it, since it asserted behaviour nothing depends on;
  `UbiSetBalance` was only ever a test helper for funding an account, and its three uses now fund
  through `UbiCredit`, the path a real credit takes. Removing it turned up a stale passage in
  `uplay.md` describing the identity strategy the session token replaced -- the same lesson as
  before, twice in one sweep.
- **`GameSession.GetSession` (method 6) is rarely called by this client.** Not one request in the
  captures, but two in the log acbserver-20260824-070907 ([port note](../research/notes/2026-12-24-message-port.md)), so "never", said here
  before, was wrong. `internal/services/gamesession.go` implements it in full, including a refusal for a
  session that is already full and an inferred choice between the public and private error codes --
  and neither of those has ever run. Its `.ksy` bodies are read off the implementation and
  `ref/acb-rdv`, not off the wire. Nothing is broken; it is simply unexercised, and worth knowing
  before anyone treats its behaviour as load-bearing. The joiner has no reason to call it: the
  search result it picked already carries the whole session.
- **`removeParticipants` answers an unknown session key with success where `addParticipants`
  refuses it** (`return nil, nil` against `ErrGameSessionInvalidSessionKey`). Nothing in any capture
  forces either behaviour, so the asymmetry is unexplained rather than justified. Whichever is right,
  the two should presumably agree.
- **`uplay_reward_platform`'s third string on UplayWin method 7** — `services.md` records that
  method 7's per-platform entry carries a string the `GetRewards` entry does not, purpose unknown.
  It has no `.ksy` type at all; see §2.

---

## 2. Known to exist but completely unmapped

**Superseded on 2026-12-24.** Every call in this section that a 1.0 program can send has a layout in
[`protocol/reference.md`](protocol/reference.md) now, and the [call audit](../research/notes/2026-12-24-call-audit.md) says which calls none can
send. What the audit or the captures refuted is corrected in the rows below.

Calls with **no body description in any `.ksy` file**. Grouped by how we know they exist, strongest
evidence first.

### 2.1 Observed on the wire, or answered by this server, with no `.ksy` type

These are the real gaps: the Go server reads or writes these bodies today and the specification does
not describe them.

| Protocol | Method | How we know | What is missing |
|---|---|---|---|
| `0x03` NATTraversalRelay | 1 `RequestProbeInitiation`, 2 `InitiateProbe` | 239 calls to method 1 in `runtime/logs/`; both implemented in `internal/services/nattraversal.go`, and `cmd/acbserver/main.go` *sends* method 2 | Both bodies. Method 2 is one of the very few calls this server originates |
| `0x2A` GameSession | 4 `Migrate`, 6 `Get`, 7 `Search`, 9 `RemoveParticipants`, 12 `SendInvitation`, 14 `GetInvitationsReceived`, 17 `AcceptInvitation`, 23 `Abandon` | All implemented in `internal/services/gamesession.go`; method 7 alone appears 167 times in the logs and method 4 three times | Eight request bodies and their replies. `rmc_bodies.ksy` covers only create (1), update (2), leave (5), add-participants (8) and register-urls (21). **This is the largest single gap in the file** — `gamesession.go` is 1575 lines against five described types |
| `0x6C` HermesPlayerStats | 2 `SendPlayerStats` | The submission path `stat_part`'s own doc describes at length (`0x23caa0`, 25 identifiers, the read-modify-write loop) | A `send_player_stats_request` type. The *semantics* of what is submitted are among the best-documented things in the file; the **layout** of the submission body is described nowhere |
| `0x6C` HermesPlayerStats | 7 `ReadLeaderboardFromSlidingTbl` | Registered in `internal/services/playerstats.go` | Request and reply |
| `0x78` UplayWin | 7, 9 `SetActionsCompleted`, 11 `GetUserToken` | Method 9 appears four times and method 7 twice in the logs; all three are implemented in `internal/services/uplaywin.go` (Go) and `src/acb/services/rewards.py` (Python), and method 11 is called at startup before anything else on the protocol | Three request/reply pairs. `rmc_bodies.ksy` has a prose comment about method 11 and no type for any of them. Their shapes were read from the overlay's decoder and live only in [`uplay.md`](uplay.md) |
| `0x53` SonyNP | 2 `LookupPrincipalIds` | Declared in `EBOOT.elf`'s embedded DDL and implemented in `internal/services/sonynp.go` | Request and reply. Method 1's bodies are described; method 2's are the inverse lookup and are not |
| `0x0B` Secure | 1 `Register` | Implemented in `internal/services/secure.go` | The request. `register_ex_request` (method 4) is described and shares `register_response`; method 1's own argument list is not |
| `0x1F` News | 2 `GetChannelsByTypes` | Implemented in `internal/services/news.go` | Request and reply. Methods 8, 9 and 10 are described |
| `0x6F` TrackingExt | 1 `GetTagConfiguration` | Named by `EBOOT.elf`'s DDL, implemented in `internal/services/trackingext.go`, and the argument builder is cited (`0x442718`, `"%llu"`) | A two-field type — request `string pid`, reply `bool isVIP`. Fully understood and simply never written down in Kaitai |
| `0x27` Localization | 2 `SetLocaleCode` | Implemented in `internal/services/lobby.go` | Request. Returns nothing |
| `0x14` Friends | 12 `GetDetailedList`, 13 `GetRelationships` | Implemented in `internal/services/lobby.go` as empty-list stubs | Both. The stubs answer empty, so the element shape has never been exercised |
| `0x71` GameInfo | the file transfer itself (`TaskRDV_GetFile`) | `game_file.size`'s doc said that the transfer runs over GameInfo's `TaskRDV_GetFile`, not `PersistentStore.GetItem` | Nothing: that was wrong. The replies to `GetItem` carry the archive ([port note](../research/notes/2026-12-24-message-port.md)) |

### 2.2 Registered by the client, never observed, no body

The client constructs these protocols and hands their identifiers to a registration helper, so they
*can* appear on the wire; none ever has, and none has a `.ksy` type. The audit found that `0x01`, `0x0E`,
`0x6D`, `0x6E`, `0x74` and `0x75` send nothing (the server calls the first two), and read the layouts of
`0x19`, `0x24` and `0x70` ([call audit](../research/notes/2026-12-24-call-audit.md), "The table"). Registration sites are in
[`protocol-inventory.md`](protocol-inventory.md).

| Protocol | Registered at | Note |
|---|---|---|
| `0x01` RemoteLogDevice | mp `0x13f1048` | Registered, never seen calling |
| `0x0E` GlobalNotificationEvent | mp `0x1409fb8` | Server-to-client notifications. Nothing in `rmc_bodies.ksy` describes any server-originated call except NAT method 2 |
| `0x19` AccountManagement | mp `0x1408b00` | **27 methods declared** in the embedded DDL of all three binaries (`CreateAccount` … `LookupOrCreateAccount`) — the largest fully-declared, wholly-undescribed protocol we have. Requests and replies are in `docs/ddl/`, in DDL form, and nowhere in Kaitai |
| `0x24` Tracking | mp `0x13e0d24` | `TrackingProtocol3` in the DDL: 4 methods (`SendTag`, `SendTagAndUpdateUserInfo`, `SendUserInfo`, `GetConfiguration`), declared in all three binaries, none described |
| `0x6D` RichPresence | mp `0x14a8cc4` | Registration confirmed twice over (`li r5,109` and the `RichPresenceProtocolClient` allocation tag). No method shapes recovered; `ref/acb-rdv`'s `RichPresenceService.cs` is the only reference and describes another build |
| `0x6E` Clans | mp `0x14a8c48` | No shapes recovered |
| `0x70` MetaSession | mp `0x14a8bcc` | No shapes recovered |
| `0x74` HermesAchievements | mp `0x14a8a58` | No shapes recovered |
| `0x75` SocialNetworks | mp `0x14a89c4` | No shapes recovered |

### 2.3 Declared but not callable — deliberately not gaps

Listed so they are not mistaken for work. These eight classes and their DDL headers are compiled
into `mp_scimitar_fin.elf` and **no site passes their identifier**, so the client cannot call them:
`0x12` Health, `0x13` Monitoring, `0x15` MatchMaking, `0x17` Messaging, `0x1B` MessageDelivery,
`0x20` NewsAdmin, `0x28` LocalizationAdmin, `0x2B` GameSessionAdmin. Writing a body for one is dead
code, not coverage. (`0x17` Messaging is the one to keep straight: this server *implements* it, in
`internal/services/lobby.go`, and it has never been called — which now has an explanation rather than
being a curiosity.)

**Two of this section's claims are wrong for `EBOOT.elf`**: it registers `0x15` (`0x75c724`) and `0x32`
(`0x75c730`), and sends nothing on either ([call audit](../research/notes/2026-12-24-call-audit.md)).

One more, `0x7A` ShopRenting, is absent from all four binaries and exists only in `ref/acb-rdv`'s enum,
which described a different title's build. `0x77` joined them
on 2026-08-25 when `AC2RomeLeaderboard` was read out of `EBOOT.elf` at `0x73`; nothing registers 119.

---

## What this list implies about the sources

`ref/acb-rdv`'s `RMCP.cs` was the only source the whole Hermes range (`0x65`–`0x7A`) of
`internal/rmc/protocol.go` ever had, and it has now been shown wrong once, on `0x73`. Every other
identifier in that range should be treated as unverified until it is read out of a binary the same
way — which, per §2.2, is most of them. That is the single highest-leverage piece of work on this
page: it is static, it is mechanical, and it would either confirm or overturn nine protocol
identifiers at once.
