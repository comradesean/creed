# What the 1.0 programs can call (2026-12-24)

Read from the programs themselves, without running them. The table is
[calls-1.00.json](../calls-1.00.json), written by `research/tools/list_calls.py`; the comparison
with 1.05 is `research/tools/compare_versions.py`. "MP" is `mp_scimitar_fin.elf` and "EBOOT" is
`EBOOT.elf`, both 1.0 unless a version is given. What is still open is in
[open-questions.md](open-questions.md).

## How a call is found

Each request has a function of its own, its *writer*, that calls one library function with the
method number as a constant: MP `0x1416c30`, EBOOT `0x7485c8`, the number in `r4`. MP has 55
writers and EBOOT 44. The protocol is not in the writer, which reads it from its object, so the
tool holds a table that assigns each writer, with the reason. It stops at a writer or a
registered protocol that the table does not name.

Registrations are the calls of `SetProtocolID` (MP `0x1413914`, EBOOT `0x745e50`) and of the two
helpers around it (custom services: MP `0x1407da8`, EBOOT `0x7410a8`; the library's own: MP
`0x1407ab8`, EBOOT `0x7359dc`) with a constant number. Many calls of the three have no constant.
The tool stops at one that is not of these kinds:

- **Constructors of clients** (22 in MP, 18 in EBOOT) register the number they are given. The tool
  checks that every caller gives them 0, which registers nothing.
- **The helpers themselves** pass their number on to the next one.
- **Copies.** MP `0x141e27c` and EBOOT `0x74e6c4` give a protocol object made on demand the number of
  the one it is made from. MP `0x1407e70` and EBOOT `0x741134` pass the number their object has.

### Why "never sent" holds for indirect calls

A writer may be reached through a table of functions, so the tool does not ask who calls it. It
asks whether a writer exists. The tool checks these points on every run and stops if one fails:

- Every function that calls the send function (MP `0x141e7dc`, EBOOT `0x74eb3c`) also calls the
  library function for method numbers.
- Nothing uses either of the two except by a direct call: no function descriptor, no aligned word
  with the address, no jump.
- A call of the library function has a constant number, or is in a function that answers calls, or
  in one of two library functions. One writes replies (MP `0x1416c68`, EBOOT `0x7485fc`). The other
  writes the number again from the object that a writer filled (MP `0x1416d18`, EBOOT `0x748684`),
  and only writers call it.

The ticket request, `0x0A` method 3, is a writer that leaves sending to its caller (MP `0x13fada4`,
EBOOT `0x734a78`).

So a method without a writer cannot be sent. That is the meaning of `never sent`.

The reverse is weaker. `described` says that a writer exists, not that the game is seen to use
it. A walk from the entry point over calls, function pointers and tables reaches every writer,
but it reaches about nine tenths of all functions too, so it proves nothing about use.

## The check against what was known

The scans find all 32 captured client calls and all 24 protocols that MP registers, `0x72` and
`0x03` included: neither had to be added by hand. `tests/builds/test_audit.py` checks the table
against the captures. Every call that our Go server ever logged is in the table as sent, except
`0x76` method 1, which only 1.05 has.

## The table

376 rows: 118 `described`, 253 `never sent`, 5 `open`. The open ones are all the overlay's.

| Program | Described | Never sent | Open |
|---|---|---|---|
| EBOOT | 44 | 116 | |
| MP | 55 | 137 | |
| UPlayBrowser.ppu.elf (the overlay) | 16 | not listed | 5 |
| the server | 3 | | |

- The methods that a program knows are those of its embedded DDL or, without one, the cases of
  its reply decoder.
- The overlay's program is not on this PC in readable form. Its rows come from docs/uplay.md and
  docs/auth-model.md, so they are what was found there and not everything it can send.
- **The gap:** the overlay also registers `0x0E`, `0x15`, `0x19`, `0x24` and `0x32`, and nobody listed
  what it sends there. Each has one row with the method `null` and the status `open`, so a reader of
  the table sees it. `never sent` is a statement about the two game programs only.
- The server's rows are calls that a client answers: `0x03` 2, `0x0E` 1 and `0x01` 1.
- `described` does not mean understood. The layout is known; many meanings are not.

### Protocols that send nothing

| Protocol | Finding |
|---|---|
| `0x01` RemoteLogDevice | the server calls it. Method 1 takes one string (`0x1416f38`) and hands it to a log device that the constructor never sets |
| `0x0E` Notification | the server calls it. Method 1 is decoded at `0x1417100` and given to listeners (`0x13ee630`) |
| `0x14` Friends | registered by both, 13 methods in the decoder, no writer in either |
| `0x15` MatchMaking | registered by EBOOT only, no writer |
| `0x32` MatchMakingExt | registered by EBOOT (`0x75c730`), no writer |
| `0x6D` RichPresence, `0x6E` Clans, `0x74` HermesAchievements, `0x75` SocialNetworks | registered by MP, decoders only |

`0x1D` sends nothing from MP and only method 3 from EBOOT; the rest is the overlay's.

### Calls that were new

A class was written for each, from its writer and the reply decoder:

- `0x19` AccountManagement 1, 4, 21, 23, 24, 26 and `0x24` Tracking 1 to 4: they agree with the DDL.
- `0x70` MetaSession 1, 2, 5, 6, 7 and 9 to 15: see below.
- `0x18` 2 `InsertItem`: the task at `0x13cba64` sends it, always with `replace` true.
- `0x0B` 2 `RequestConnectionData` and `0x03` 3 `RequestProbeInitiationExt`.
- `0x23` 2 and 3, redeeming a code: EBOOT only.
- `0x01` 1 and `0x0E` 1, sent by the server.

Names for `0x18`, `0x03`, `0x23` and `0x0E` come from Quazal's library in other games or from
ref/acb-rdv, so they are hypotheses. So are most meanings.

### MetaSession

Names come from the log text of the tasks (`TaskRDV_JoinMetaSession` and its like). Two pairs are
branches of one task: 9 and 10 `ValidateConnection` (`0x13c4c14`), 14 and 15 `UpdateNewHost`
(`0x13c4b3c`); 10 and 15 carry a buffer. 5 and 6 are both a join, 6 by identifier (`0x13c4184`).
The client decodes replies for 3, 4, 8 and 16 to 18 too and can send none of them:

| Method | Reply |
|---|---|
| 3 | `u32` |
| 4 | `qBuffer`, `u32` |
| 8 | a list of `u32`, `MetaSessionInfo`, `u32`, `u32` |
| 16, 17, 18 | `bool`, `u32`, `MetaSessionInfo` |

No capture or log holds a call of this protocol, so no value has a proven meaning.

## The five points that were in doubt

**a. Methods named by outside sources.** No writer exists in either program for `0x6C` 1 and 7 to
12, any method of `0x14`, or `0x2A` 12, 14, 17, 18 and 19. `0x1D` 2 and 10 are sent by neither
program, although both decode a reply for all ten. The overlay has no stub for 2
(docs/auth-model.md), and its decoder knows nine methods, so 10 is not its own either. The classes for `0x2A` 12, 14 and 17 stay, as our Go server answers them.

**b. Where a missing slot count is logged.** In the function `0x13aa0f4`, by the code from
`0x13aa7dc` to `0x13aa900`. So the `.ksy` names the function. `0x13aa680` (docs/services.md) lies
inside it, in the clean-up of a string.

**c. The 1.0 search ladder is compiled in.** `0x14cfb8` builds the search, counting a pass down in
its object at `+0xb0`. It takes the bounds from its own band (`0x14d590`), the band and a radius
(`0x14d7a0`), or 0 and 6 (`0x14d730`, `0x14d760`). The names `SearchParams`, `LevelRangeMinus` and
`UseNat` are nowhere in MP 1.0, in ASCII or UTF-16; MP 1.05 has them in UTF-16. So
docs/matchmaking.md:209-219 ("The rung shape is served, not compiled in") describes 1.05 only, and
its lines 326-333 are right for 1.0. docs/game-data.md and the decision table of
docs/play-now-lifecycle.md make the same claim without naming a version.

**d. `0x2e2a64` is EBOOT 1.0.** A function starts there. It tests the news count at `0x2e2abc` and
then asks for the headers through `0x75f5d8`. In MP that address is in the middle of vector code.

**e. The `0x79` addresses of docs/facebook.md section 7 are EBOOT 1.0.** The jump table
`0x1d8970`, the cape setters `0x9dd638` and `0x9dd644`, the page `0x9f2f38` and its render
`0xa04784` with the addresses inside it, the list writer `0x15e6060` and the primitive writer
`0x6e7f48` all fit. One is a misprint: the writer of `ContractType` is `0x603c4`, not `0x6033c4`.

## Replies read along the way

- `MigrateSession`: the client registers one result (`0x14a69bc`) and decodes a session key for it
  (`0x14a4040`, `0x14a2b78`). That was a hypothesis from ref/acb-rdv.
- `GetChannelsByTypes`: the list reader `0x1ad2cc4` calls `0x13e6eb4`, the reader that
  `GetNewsChannel` uses. The elements are `NewsChannel`.
- `UbiAccount.external_accounts`: `0x13ead98` is the element reader, called from the loop over the
  list alone (`0x13eb484`). EBOOT has the same at `0x767bd8`. The element is a `u32` and two strings.
- `0x78` 8 and 9: EBOOT's decoder (`0x442f78`) reads one action and a list, like the overlay's.

## 1.0 against 1.05

The tool masks addresses in both versions and compares the instructions one for one, so there is
no similarity threshold. It covers every writer and every reply decoder, those with a DDL too, and
the functions below them that read or write values.

| Program | Compared | Same | Different | Not found |
|---|---|---|---|---|
| EBOOT | 62 (44 writers, 18 decoders) | 62 | 0 | 0 |
| MP | 77 (55 writers, 22 decoders) | 72 | 4 | 1 |

**So the single-player calls have the same layout in 1.0 and 1.05.** A server need not know the
version of a single-player connection to read its calls.

Two limits:

- Calls through a pointer are not followed. In the writers these are the `AnyData` members of `0x0A`
  2, `0x0B` 4 and `0x19` 21, 23 and 26; some decoders have them too.
- This compares how a message is built, not what the game puts in it. Session attribute `0x70`, for
  one, is known to hold another value in 1.05.

**`0x2A` replies, `0x14a3db0` against 1.05 `0x14e2d98`.** The same 102 calls in the same order. The
differences are which register holds a list pointer, and the order of two stores, in loops that
copy list elements. The layout is the same.

**`0x2A` 5 `LeaveSession`, `0x14a6e08` against `0x14e5df0`.** The same 19 calls in the same order. One
value is loaded through a second register while a table is searched before the send. Same layout.

**`0x2A` 7 `SearchSessions`, `0x14a5f70` against `0x14e4f60`.** The same 20 calls in the same order, and
the same change the other way round. Same layout.

**`0x6C` replies.** The decoders `0x14b2ac4` and `0x14f15a4` match. The list reader below, `0x1b0c690`
against `0x1b61c98`, makes the same 59 calls in the same order, with other registers. Same layout.

**`0x70` 13 `GetRanking`, `0x14ad9e8`: not found, because 1.05 has no writer for it.** Both programs
hold 55 writers in the same link order, except that 13 is missing between 9 and 12 and the
session report (`0x76` 1) is new. The decoder still reads its reply.

Library code that all calls share is compared once. In MP four such functions differ and in EBOOT
one. In MP `0x1446898`, which reads bytes from a message, adds two registers in the other order;
the other three (`0x142869c`, `0x14292f8`, `0x14454f8`) read fields of a global object that moved.
EBOOT's `0x6f5b2c` differs in one address, which the mask misses. None is in the layout of a message.

## Documents that say otherwise

These were corrected afterwards, and so were those named under "The five points that were in doubt".

- docs/protocol-inventory.md counts five registrations in EBOOT. It missed `SetProtocolID`, through
  which EBOOT also registers `0x01`, `0x0A`, `0x0B`, `0x0E`, `0x14`, `0x15`, `0x19`, `0x1D`, `0x1F`, `0x21`,
  `0x23`, `0x24`, `0x27`, `0x32` and `0x53`. docs/field-semantics.md has them. So `0x15` is not inert
  there, and `0x32` is not absent.
- docs/proto-open-questions.md section 2.2 lists `0x01`, `0x0E`, `0x19`, `0x24`, `0x6D`, `0x6E`, `0x70`,
  `0x74` and `0x75` as undescribed, and section 2.3 repeats the point on `0x15` and `0x32`.
- docs/auth-model.md:456-457 says that the console never sends a country. It does.
- docs/accounts.md:302 lists country among the fields of the console's form. It is not there.
