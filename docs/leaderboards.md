# The leaderboard reads: `HermesPlayerStats` methods 4, 5 and 6

What PROGRESSION → RANKED LEADERBOARDS asks for, what it expects back, and what this server now
serves for it. All three reads are implemented in `internal/services/playerstats.go` — see "What
this server does" below. Before that they were answered `UNIMPLEMENTED`, whose RMC error status is
what made the screen show "The Assassin's Creed: Brotherhood server is not available at this time."

Addresses are **runtime** (file offset + `0x10000`) unless marked otherwise. Disc addresses are from
`mp_scimitar_fin.elf` MD5 `eef16992…`; update (01.05) addresses from MD5 `45da115c…`. Both builds
were read and agree structurally everywhere they were compared; the load-bearing claims were verified
in the **update** build, which is where the leaderboard menus exist.

## The method names are Ubisoft's

The update build keeps assert strings the disc build strips. `TaskRDV_Statistics.cpp` names five read
tasks (update file offsets 30898656–30899728; the same tags sit at 30530464–30531528 in the disc
build):

| Line tag | Task |
|---|---|
| Ln 716 | `TaskRDV_ReadPlayerStats` |
| Ln 728 | `TaskRDV_ReadStatsLeaderboardByRange` |
| Ln 740 | `TaskRDV_ReadStatsLeaderboardByRangeForPlayer` |
| Ln 752 | `TaskRDV_ReadStatsLeaderboardByPlayerNames` |
| Ln 764 | `TaskRDV_ReadStatsLeaderboardFromSlidingTable` |

Each number was pinned by walking allocation tag → constructor → vtable → issue slot → RDVInterface
wrapper → the marshaller's method-id write (disc addresses):

- **Method 4 = ReadStatsLeaderboardByRange** — alloc tagged Ln 728 at `0x13cff04`, vtable
  `0x1ff9448`, issue `0x13cf9ec` → wrapper `0x14a8694` → marshaller `0x14b2320`, `li r4,4` at
  `0x14b2460`.
- **Method 5 = ReadStatsLeaderboardByRangeForPlayer** — alloc Ln 740 at `0x13cfd68`, ctor
  `0x13cfb50`, vtable `0x1ff9428`, issue `0x13cf8d4` → wrapper `0x14a85c0` → marshaller `0x14b2078`,
  `li r4,5` at `0x14b21b8`.
- **Method 6 = ReadStatsLeaderboardByPlayerNames** — alloc Ln 752 at `0x13d66f4`, ctor `0x13d6100`
  (vtable `0x1ff9408`), issue `0x13d170c` → wrapper `0x14a8518` → marshaller `0x14b1da0`, `li r4,6`
  at `0x14b1ee0`.
- `FromSlidingTable` has **no TOC slot pointing at its tag** in the disc build — no allocation site
  reaches it. A method-7 response case exists but no caller was found, so method 7 = FromSlidingTable
  is *inferred* and apparently dead.

These belong to protocol `0x6C`, established rather than assumed: the client built at
`RDVInterface.cpp` Ln 1024 (`PlayerStatisticsProtocolClient`) registers with `li r5,108` (disc
`0x14a8d38`/`0x14a8d40`, update `0x14e7c68`); its base constructor (disc `0x14b1b18`, update
`0x14f05f8`) stores vtable disc `0x1ffc640` / update `0x205cf50`, whose **slot 23 is the response
dispatcher** (disc `0x14b2ac4`, update `0x14f15a4`).

## Requests — established, read from the marshallers

```
method 4  ReadStatsLeaderboardByRange(u32 A, u32 B, u32 firstRank, u32 count, i32 x, i32 y)
method 5  ReadStatsLeaderboardByRangeForPlayer(u32 A, u32 B, string name, u32 count, i32 x, i32 y)
method 6  ReadStatsLeaderboardByPlayerNames(qlist<query>, qlist<string> names)
```

Write primitive disc `0x1432608`; qString writer disc `0x149463c`, update `0x14d3624`. These match
the captured bodies exactly — method 4 `(11, 2, 1, 20, 0, 0)`, method 5
`(11, 2, "comradesean", 1, 0, 0)`.

- **firstRank / count** on method 4 are the page, established: the UI at disc `0x2589e4`–`0x258a18`
  passes first = its stored page start and count = `last − first + 1`, and the page-stepping code at
  `0x258b10`–`0x258b28` computes `((N−1)/pageSize)*pageSize + 1`. Paging arithmetic, base 1.
- Method 5's **count** occupies the same task field (+528) as method 4's, and every traced UI path
  passes literal **1** (disc `0x258864`, update `0x2654dc`) — "give me this player's row". The value
  is established; reading the field as a count for method 5 is positional inference.
- **x, y** are passed as zero on every path in both builds; the thin wrappers (disc `0x13cf1b8`,
  `0x13cf3fc`) hard-zero them. What a non-zero value would mean is **not determined**.
- Method 6's first list element is written by disc `0x14a2a60`: `u32` at +4, `u32` at +8 — the same
  head as a `ReadPlayerStats` `StatQuery`. **Confirmed on the wire 2026-08-24**: the element is the
  `(A, B)` pair, and the names list is the player plus their friends. FRIENDS scope uses this method;
  see below.

## Replies — established, read from the dispatcher and element readers

The dispatcher switches on `methodID − 1` across 12 cases (disc `0x14b2ac4`, table `0x14b2b58`;
update `0x14f15a4`, table `0x14f1638`):

| Methods | Reply |
|---|---|
| 1, 2, 9, 10 | nothing |
| 3, 7 | `qlist<PlayerStatisticInfo>` |
| **4, 5, 6** | **`qlist<PlayerStatisticInfo>`, then one `u32`** |
| 8 | a list of 28-byte elements (not pursued) |
| 11, 12 | `qlist<(u32, string, u32, u32)>` then `u32` (element reader disc `0x14b36e0`) |

**Methods 4, 5 and 6 share one case** (disc `0x14b2b88`, update `0x14f1668`). Out-param 0 goes
through the list reader (disc `0x1b0c690`, update `0x1b61c98`) whose per-element reader is **the same
container decoder `ReadPlayerStats` uses** — disc `0x14b377c`, update `0x14f225c` — and out-param 1
is a single 4-byte read (disc `0x14b2be4`, update `0x14f16c4`). So methods 3, 4, 5, 6 (and 7) all
return lists of the identical class, and 4/5/6 append one `u32`:

```
u32     count
  per container:
    u32     principal identifier
    string  player name
    u32     entry count
      per entry:
        u32  statistic identifier
        u32  leaderboard ordinal -- the rank. Its accessor 0x13cd1ac has only
             leaderboard-UI callers; for these methods it must be populated,
             because zero collapses the paging maths
        f32  decoded and never stored (disc lfs 0x13d316c)
        u32  part count
          per part:  u8 id, variant, u8 writePolicy, variant, variant
        u64  packed DateTime
u32     total rows on the board -- see below
```

Element widths were already pinned in [`field-semantics.md`](field-semantics.md) from the disc
decoders `0x14b377c`/`0x14b3c30`/`0x14b44f8`/`0x14b459c`; the update chain `0x14f225c`/`0x14f2714`
reads the same widths at the same member offsets.

> **Correction to `field-semantics.md`.** Its caution that decoders `0x14b1408`/`0x14b36e0` "belong
> to the leaderboard methods (4–6)" is wrong: those serve methods 13 and 11/12, via list readers
> `0x1b0b3e0`/`0x1b0c2c0` from cases `0x14b0f78`/`0x14b2f1c`. Methods 4–6 reuse the ReadPlayerStats
> container.

### The name is in the element, so the server can answer from what it stores

Each element carries **both** a principal and a name `qString`. On the leaderboard completions (disc
`0x13d46c4` for method 4, `0x13d45f4` for method 5 — identical but for field offsets) the decoded
list goes straight to the shared converter `0x13d2f40`, which builds the 236-byte per-player records.

> **A negative claim here was wrong.** This section used to say no SonyNP/NpId retrieval pass was
> found on these task classes, and conclude that principal 0 and the real value were equally safe.
> The search was honest and the conclusion was not: served real principals, the client answered
> **every leaderboard reply** with `SonyNP.LookupSceNpIds` naming exactly those players (observed
> live, 2026-08-24). The pass exists; the static read just never found the path to it. Principal 0
> remains what this server sends — the container already carries the name the row draws, so the
> lookup buys nothing — but as a choice, not as the only safe value: with the resolver wired
> (cmd/acbserver), real principals resolve too. The crash that prompted the re-examination was not
> this lookup either way; it was the missing column parts, below.

### The trailing `u32`

Established: it is decoded into a **caller-supplied integer slot**. The marshaller registers two
out-destinations (`0x1418fc0` called at disc `0x14b2258`/`0x14b2270`) — the list into the task at
+540, the `u32` through a pointer the UI passed down (task +552, filled from the screen's per-board
record). The same screen's page-stepping code computes the last page from a row count `N`
(`lwz r9,160(r25)`; `((N−1)/page)+1` shape at disc `0x258ab4`, `0x258b10`–`0x258b28`).

So it reads as **the total number of rows on the board** — wanted for "rank X of N" and for clamping
page-forward. That the clamped count and the reply's `u32` are the same field is **inferred from
proximity, not established**: the record bases were not fully resolved. `ref/acb-rdv` writes the same
shape (container list + one `UnkInt`) and answers an empty list with 0, which corroborates the shape
and nothing else.

### The screen fetches three parts per row, and a missing part crashes the client

Established from the update build after serving rows that carried only the ranked part crashed the
client on every board opening — `VM: Access violation reading location 0x8` at the variant getter
`0x13d55b4`, twice, identically. All addresses in this section are **update-build runtime**
addresses (for this ELF, objdump's vaddr).

The screen-fill routine at `0x4362c0` walks the converter's 236-byte row records and, for **every
row**, fetches the rank and then three part values by identifier:

- **Rank**: `0x140a9d4(record, statistic)` finds the statistic's entry in the record's entry vector
  (record `+88`; 152-byte entries, statistic id at `+0`) and returns the leaderboard ordinal at
  entry `+148`. A missing entry returns 0 — safe, wrong rank.
- **Columns**: `0x140aab8(record, statistic, part)` finds the same entry, then searches its part
  vector (entry `+4` base / `+8` count, 64-byte part records, id at `+0`) and returns the part
  record. **A miss at either level logs a compiled-in warning (`0x13d0fe4`) and returns null** —
  and every caller in the screen-fill routine does `addi r3,r3,8; bl 0x13d55b4` on the result
  **without a null check** (the three call sites end at `0x4365e0`, `0x436614`, `0x436648`). Null
  `+8` is address 8; the getter's first instruction reads the type tag there and faults. The crash
  registers match exactly: CIA `0x13d55b4`, LR `0x436614`, r3 = 8 — the **second** column of the
  first board, part 1, which the server had not sent.

Which three parts, per board, comes from the board-to-parts mapper at `0x246ab8` (jump table
`0x246ae0`), keyed by the **board's menu index**, plus one override in the screen-fill routine: for
the four templar-grade boards (index 7–10) the first column is replaced with part 6
(`0x436358`–`0x436364`). The full table, first column = the ranked part except where overridden:

| Board index | Ranked part | Columns fetched |
|---|---|---|
| 0 ALL-TIME SCORE | 2 | 2, 1, 3 |
| 1 AVERAGE SCORE PER SESSION | 3 | 3, 1, 4 |
| 2 KILLS/DEATHS RATIO | 12 | 12, 1, 15 |
| 3 BEST SESSION SCORE | 4 | 4, 5, 13 |
| 4 CHASE AND ESCAPE | 25 | 25, 24, 28 |
| 5 KILLS | 13 | 13, 16, 22 |
| 6 STUNS | 17 | 17, 18, 19 |
| 7–10 TEMPLAR GRADE | 1 | **6**, 2, 7 |

Two consequences for a server:

- **Every row must carry every column its board fetches**, not just the ranked part. The ranked
  part is one of the columns everywhere except the templar boards, which rank by part 1 and fetch
  6, 2 and 7 — parts 6 and 7 are never submitted by any client, so they must be served as zero,
  not omitted. "Send what the player has recorded" is not enough.
- The mapper is keyed by board index, which the request does not carry — but every board's ranked
  part is distinct, and both menus use the same parts (only the statistic differs), so a server
  can key the column set on the requested part. `boardParts` in
  `internal/services/playerstats.go` is that table.

One earlier reading of this crash was wrong twice over: the two `addi r3,r29,8; bl 0x13d55b4` call
sites in the token formatter at `0x13da678` were taken for the crash site. The fault's own call
stack (LR `0x436614`) names the real caller, and the formatter's search loops bail out safely on a
missing id. Read the call stack out of the crash log before inferring a caller from candidate
instruction patterns.

## An empty board is safe to ship

- A **success reply with an empty list** is benign at every layer read: the list reader writes an
  empty list, the dispatcher completes normally, the completion sees call state 2 and calls the
  converter, and the converter's empty-list branch (disc `0x13d2f40` → `0x13d44a8`) destroys three
  temporaries and returns. No error, no restart.
- The **"server is not available" message follows the RMC error status, not the payload**. An errored
  call puts the task's call object in state 3, and the state-3 branch (disc `0x13d4650`/`0x13d4720`)
  logs the code from call object +44 and finishes as a failure. `UNIMPLEMENTED` lands here today.
- **Not determined:** what the screen paints for a successful zero-row board. That needs one live
  session — but since empty does not take the error path, it is safe to ship and observe.
- **No distinguished "no data" code exists.** The completions log the error code and fail uniformly,
  with no per-code branching. Success-with-empty-list *is* the no-data answer, and every error code
  is worse than an empty success.

## The leading pair `(A, B)`, and how scope is chosen — observed 2026-08-24

Every board was opened under both filters with request logging on, which settles what the
disassembly could only bound.

**Scope is not in the request words. It is the method.** WORLDWIDE sends method 5 (this player's row)
then method 4 (a rank range). FRIENDS sends method 5 with identical arguments, then **method 6**,
carrying the friend list inline:

```
01000000                     query list, count 1
  0b000000 02000000            the same (A, B) pair
03000000                     names list, count 3
  0c00 "comradesean\0"          the player
  0800 "gmnomad\0"              and their friends
  0900 "mgnomad2\0"
```

So the client resolves who your friends are and names them; the server ranks that set. The query
element is two `u32`s, which confirms the `+4`/`+8` reading taken from the marshaller.

**`(A, B)` is not a board identifier. It is `(statistic, part)`** — the same pair
`ReadPlayerStats` already speaks, documented in [`field-semantics.md`](field-semantics.md). Each
board ranks players by one statistic part, and the parts are ones this server already records:

| Board (RANKED, in menu order) | A | B | The part being ranked |
|---|---|---|---|
| ALL-TIME SCORE | 11 | 2 | All-Time Score |
| AVERAGE SCORE PER SESSION | 11 | 3 | All-Time Score ÷ Sessions Played |
| KILLS/DEATHS RATIO | 11 | 12 | Kills ÷ Deaths, lifetime |
| BEST SESSION SCORE | 11 | 4 | Best Session Score |
| CHASE AND ESCAPE | 11 | 25 | Chases Won ÷ Chases Triggered |
| KILLS | 11 | 13 | All-Time Kills |
| STUNS | 11 | 17 | All-Time Stuns |
| TEMPLAR GRADE LEADERBOARD → FREE FOR ALL MODES | **3** | 1 | statistic 3, part 1 |
| TEMPLAR GRADE LEADERBOARD → CO-OP MODES | **13** | 1 | statistic 13, part 1 |
| TEMPLAR GRADE LEADERBOARD → TEAM MODES | **23** | 1 | statistic 23, part 1 |
| TEMPLAR GRADE LEADERBOARD → ALL MODES | **33** | 1 | statistic 33, part 1 |

Read that way, the queue function's "rewrite" at update `0x255838` stops being a special case: the
templar entry has four children of its own, and choosing one selects a different **statistic** —
3, 13, 23, 33, spaced by ten, one per mode class — rather than a different part of the ranked one.
Part 1 is that statistic's primary value, the way statistic 1 part 1 is Experience.

**The same seven boards appear under every filter**, in the same order: RANKED FRIENDS offers what
RANKED WORLDWIDE does, and PLAYER LEADERBOARDS offers the same list without the TEMPLAR GRADE
LEADERBOARD entry and its four children. Only the method changes with the filter.

**Both tables are fully observed.** All seven player-table boards were opened in the same order and
sent the same parts the ranked table uses — `(10, 2)`, `(10, 3)`, `(10, 12)`, `(10, 4)`, `(10, 25)`,
`(10, 13)`, `(10, 17)` — with one board opened twice, which shows on the wire as an identical repeat.
So the part is the board and the statistic is the menu, with nothing else varying between them.

Two readings were published here before that and both were wrong, from the same cause: a log window
that began after the first two selections. Five rows were read as the whole menu, first concluding
that parts 2 and 3 existed only under statistic 11, then that `(10, 2)` and `(10, 3)` were merely
expected. The evidence for both was an incomplete grep, not the client.

**What this means for implementing it:** the server does not need a board table. It needs to rank the
players it has by the `(statistic, part)` the request names, using the values `SendPlayerStats`
already records, and to answer with the container it already writes for `ReadPlayerStats`.

**PLAYER LEADERBOARDS sends `A` = 10**, observed the same session — the value the request path
special-cases at update `0x265100`, so that inference is now confirmed. That menu offers **no
WORLDWIDE filter**, and accordingly no method 4 was seen anywhere in it: every board sent method 5
then method 6 with the friend list, the same shape FRIENDS takes under RANKED.

The five of its boards that were opened sent `B` = 12, 4, 25, 13 and 17, the same parts those boards
use under RANKED — the pair names the statistic and the part, and only the statistic changes between
the two menus.

**TEMPLAR GRADE PYRAMID asks this server for nothing.** Its FREE FOR ALL and ALL MODES views were
opened on 2026-08-24 and produced **no RMC traffic of any kind** — not on `0x6C`, not on `0x70`, not
on anything: the last call of the session was the news poll that followed the previous menu, over a
minute earlier. The screen is drawn from what the client already holds, so a server has nothing to
implement for it. `TaskRDV_GetRankingMetasession` was the standing lead and is refuted for this
screen.

Two limits on that: only the unlocked views were opened, since the grades the player has not earned
are locked, and this was one session on a client that had already submitted stats — a first-run
client with nothing cached was not tried.

## What this server does

Implemented in `internal/services/playerstats.go` (the three handlers) and
`internal/store/store.go` (`Standings`, the one query they needed). The layouts above are followed
exactly; the choices the evidence did not force are these, each marked in the code:

- **Boards are ranked at request time** from the statistics table: everyone who has recorded any
  part of the requested statistic, ordered by the requested part's value, best first, ties broken
  toward the older account (nothing observed says how the retail service ordered equals). No board
  table exists, exactly as "the part is the board" implies — an unknown pair ranks whatever is
  stored under it, which for a part nobody carries is an all-zero board, not an error.
- **The derived parts are recomputed** from the raw counters by the client's own formulas (the
  `0x238608` set: `trunc(a*100/b + 0.5)`, part 22 without the `*100`), so the order we rank in and
  the figures the screen shows cannot disagree. A zero divisor — no deaths, no sessions, no chases —
  ranks as zero; what the client's own division would do with one was not established, so the value
  chosen is the one a player with nothing recorded has anyway.
- **Ranks are dense, 1-based ordinals** — row position on the board — and method 6's are dense
  within the named set, which is what keeps the paging arithmetic sound on a screen that shows only
  those rows. Whether the retail service instead carried each friend's worldwide rank was not
  observed.
- **The trailing `u32` is served as the total number of rows on the board**, the reading argued
  above and still inferred from proximity.
- **An empty board is a success reply**, per "An empty board is safe to ship": no data, an unknown
  player in method 5, unknown names in method 6, even a store read failure — all answer with an
  empty (or partial) list over the true total, never an RMC error. Unknown names get no element
  rather than an invented one.
- **Each row carries every part its board's screen fetches** — the `boardParts` table, read out of
  the client's own mapper (see "The screen fetches three parts per row") — with unrecorded parts
  served as zero and derived parts recomputed like the ranked ones. A part outside the table names
  a board this client does not have; it is served with the ranked part alone, and what an unseen
  screen would fetch is not determined.
- **Containers are headed with principal 0.** They first carried the real principal, on the
  refuted negative claim above; zero suppresses a `LookupSceNpIds` round trip per page that buys
  nothing, because the name the row draws is already in the container.
- **`-probe-stats` instruments the two inferred fields** (methodology §2.8): ranks are offset by 40
  and the trailing total reads 77, so one look at the screen names each field's consumer — wherever
  77 appears is the total's, and row numbers 41+ mean the screen prints the rank field rather than
  recomputing from the request's range. The log lines (`leaderboard page served`, `leaderboard row
  served for a player`, `leaderboard served for named players`) carry the board, range, row count
  and total, so the screen can be matched against the server line by line.

## What to do next

1. **One live session with the handlers up**, plain and then with `-probe-stats`: read the screen
   against the log lines. That settles the trailing `u32`'s consumer and whether the printed row
   numbers are the rank field — the two readings above that remain inferred — and shows what the
   screen paints for a successful zero-row board, which no static read could. Two sessions have
   been tried so far and both ended at the missing-part crash before the screen painted; with the
   column parts now served, this is open again.
2. Watch for **`0x70` GetRankingMetasession** when the pyramid is opened.

Touched, all done: [`services.md`](services.md) (HermesPlayerStats section),
[`field-semantics.md`](field-semantics.md) (the correction above), [`rmc.md`](rmc.md) (methods 4–6
now have established names), `internal/services/playerstats.go`.
