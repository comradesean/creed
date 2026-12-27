# The leaderboard reads: `HermesPlayerStats` methods 4, 5 and 6

What PROGRESSION → RANKED LEADERBOARDS asks for, what it expects back, and what this server now
serves for it. All three reads are implemented, see "What this server does" below. Before that the Go
server answered them `UNIMPLEMENTED`, whose RMC error status is
what made the screen show "The Assassin's Creed: Brotherhood server is not available at this time."

**Confirmed working on the console with the Go server, 2026-08-24.** The Python server sends the same
shapes, but with the principals of the players, and its ranked boards worked with version 1.0 on 2026-12-26.
With the Go server every board in both menus, under both filters,
draws without spinning: WORLDWIDE pages, the ME jump, and FRIENDS. Getting there cost three
separate faults, each of which took a client that gave no diagnostic of its own — a hard crash, a
silent deadlock, and an endless re-ask. All three are written up below, because the shape of them
is a warning about this client: it does not validate what it is given, it assumes, and where an
assumption fails it stops rather than complains.

The weekly grades behind four of the boards of 1.05 are in [templar-grades.md](templar-grades.md).

Addresses are **runtime** (file offset + `0x10000`) unless marked otherwise. Disc addresses are from
`mp_scimitar_fin.elf` MD5 `eef16992…`; update (01.05) addresses from MD5 `45da115c…`. Both builds
were read and agree structurally everywhere they were compared; the load-bearing claims were verified
in the **update** build, which is where the leaderboard menus exist.

The boards of the single-player challenges are another protocol, `0x73`: see
[services.md](services.md#ac2romeleaderboard-0x73).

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
`(11, 2, "<online ID>", 1, 0, 0)`.

- **firstRank / count** on method 4 are a 1-based rank range, established: the UI at disc
  `0x2589e4`–`0x258a18` passes first = its stored window start and count = `last − first + 1`, and
  the page-stepping code at `0x258b10`–`0x258b28` computes `((N−1)/pageSize)*pageSize + 1`. The
  range is the broker's **fetch window**, not the screen's page: the page is 10 rows and the
  window pads it — `[start−10, start+count+9]` floored at 1 — which is why the observed call asks
  for 20 (see "The ME button").
- Method 5's **count** occupies the same task field (+528) as method 4's. Two shapes leave the
  client, both now established. Every board opening passes literal **1** (disc `0x258864`, update
  `0x2654dc`) — "give me this player's row". The ME button passes **the screen's page size plus
  20** (the add at update `0x265508`, the issue at `0x2658e8`; the observed 30 is the 10-row page)
  — "give me the window of the board around this player", whose required coverage is specified
  under "The ME button" below. The earlier note here that count > 1 was positional inference is
  superseded.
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
> live, 2026-08-24). The pass exists; the static read just never found the path to it. The Go server
> then sent principal 0 to save the lookup. That has a price in version 1.0:
> [lines of dashes](#lines-of-dashes-in-version-10). The crash that prompted the re-examination was not
> this lookup either way; it was the missing column parts, below.

### The trailing `u32`

Established, upgraded from the earlier proximity inference while running down the ME hang: it is
decoded into a **caller-supplied integer slot**. The marshaller registers two out-destinations
(`0x1418fc0` called at disc `0x14b2258`/`0x14b2270`) — the list into the task at +540, the `u32`
through a pointer the UI passed down (task +552). For the window fetches — method 4 and the ME
shape of method 5 — that pointer is **+156 of the screen's per-board cache record** (`addi
r10,r20,156` at update `0x2658c8` and `0x265988`), and its one found consumer is the scroll-to-me
completion at update `0x276e9c`, which uses it as the **ceiling when recording how far down the
board the reply reached** (see "The ME button"). So it is the total number of rows on the board,
and on the ME read it is load-bearing: a value smaller than the last rank served clamps the
client's recorded coverage below the page it wants, which is the hang. On **method 6** the same
slot is consumed differently again: the friends branch of that completion copies it straight into
the window end (`0x2774c8`) and overwrites the total with its own row count (`0x2774e0`), so
there it is purely a coverage claim — see "The FRIENDS reply". What was earlier read nearby as a
page-stepping consumer (`lwz r9,160(r25)` at update `0x265918`) is a different field: +160 is the
**player's own rank**, cached per board (see below). `ref/acb-rdv` writes the same shape and
answers an empty list with 0, which corroborates the shape and nothing else.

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
  6, 2 and 7. No client submits parts 6 and 7: the server makes them with the grades, and where it
  has none they must be served as zero, not omitted. "Send what the player has recorded" is not enough.
- The mapper is keyed by board index, which the request does not carry — but every board's ranked
  part is distinct, and both menus use the same parts (only the statistic differs), so a server
  can key the column set on the requested part. `_COLUMNS` in
  `src/acb/storage/leaderboards.py` is that table.

One earlier reading of this crash was wrong twice over: the two `addi r3,r29,8; bl 0x13d55b4` call
sites in the token formatter at `0x13da678` were taken for the crash site. The fault's own call
stack (LR `0x436614`) names the real caller, and the formatter's search loops bail out safely on a
missing id. Read the call stack out of the crash log before inferring a caller from candidate
instruction patterns.

## The ME button: what the by-player window must cover

Read out of the update build after the ME button hung the client on "Update in progress..."
forever — one method 5 with `count=30`, answered with the whole two-row board, then **no further
RMC call of any kind** while the client kept allocating call identifiers it never sent (the server
log shows the connection jump from callID 40 to 50 across the hang). All addresses in this section
are **update-build runtime** addresses.

The screen never talks to the tasks directly. Every request goes through a queue function
(`0x255838`) that saves it — start, count, a scroll-to-player flag, statistic, filter, board index
— into a pending block at screen +14752 and sets a pending byte (+14789). A per-frame poll
(`0x265b30`) dispatches the pending request into the **request broker** (`0x2650f0`) once the
screen's in-flight byte (+14788) is clear. The broker owns, per board, a cache record at +296 of
the per-board block, whose fields are the ones every claim below hangs off:

| Offset | Field |
|---|---|
| +0/+8 | the row store: converted 236-byte records, and their count |
| +144 | first rank the cache covers |
| +148 | last rank the cache covers |
| +152 | when it was fetched (stale after 599 time units) |
| +156 | the board total, from the reply's trailing `u32` |
| +160 | the player's own rank, 0 until learned |

The broker serves a request from cache only if the store is non-empty, `start >= +144`,
`start+count-1 <= +148` (the check at `0x265238`–`0x265248`) and the fetch is fresh; a serve
copies the rows into the screen's list and fires the data-ready event (id 37, `0x265afc`), which
is what ends "Update in progress...". Anything else is a miss: the broker records the window it
intends to fetch (`+144/+148` = `[start−10, start+count+9]` floored at 1, `0x265898`/`0x26522c`),
clears the row store, sets the in-flight byte and issues the fetch — method 5 `count=1` on a
board's first request (completion `0x26d750`, which stores the returned row's rank into +160 and
re-drives the broker), then method 4 for `[+144..+148]` on WORLDWIDE (which is why the observed
method 4 asks for 20 rows: the 10-row page plus the 10-rank pad), method 6 on FRIENDS, and — when
the scroll-to-player flag is up on WORLDWIDE — **method 5 with the page size plus 20** (`0x2658e8`).
That last is the ME button: the queue passes the flag, the broker cannot serve a flagged request
from cache (`0x265264`), and the by-player window goes out.

Its completion (`0x276ddc`, found through the callback table at `0x207D058`) is where the reply's
shape becomes load-bearing:

1. It records the received window: `+144` = the **rank read from row 0** (`0x276e84`/`0x276e94`),
   `+148` = `min(rank0 + rows − 1, trailing u32)` (`0x276e9c`/`0x276ea8`). Only row 0's rank and
   the row **count** enter this; the reply must therefore be a contiguous run of ranks.
2. It searches the rows for the player's own — by name, against the local profile
   (`0x276ec8`–`0x276ef4`) — and stores that row's rank as +160 (`0x276f58`).
3. It computes the player's page start from +160 and the request's count (`0x276f6c`), walks it
   down toward +144 if the window sits high (`0x276fa4`–`0x276fd8`), and **re-enters the broker**
   to serve that page (`0x277274` → `0x2650f0`).
4. Only after the broker returns does it clear the in-flight byte (`0x277138`).

Step 4 is the trap, and it is the client's own: if the re-entered broker misses the cache, it
starts a refetch — and the in-flight check at `0x2651a8` swallows it, because the completion has
not cleared the byte yet. The row store is left cleared, no request is issued, the data-ready
event never fires, the pending byte is spent, and nothing retries. The screen waits forever and
the RMC layer goes silent, which is exactly the observed hang.

So the serve after step 3 must hit the cache, which pins what the reply had to be:

- **Row 0's rank must be at or above the player's page start.** The client's own convention —
  its by-range window pads 10 up — keeps `rank − 10` safe for a page of up to 11 rows, since a page
  start is never more than `pageSize − 1` below the rank. For a larger page, which was never seen,
  the window has to begin at the page start if that is further up.
- **The window must reach the player's page end**: `+148 >= pageStart + pageSize − 1`, and +148
  can never exceed `rank0 + rows − 1` nor the trailing `u32`. On a board with fewer rows than one
  page — or a player on a partial last page — **no truthful reply satisfies this**. The retail
  service presumably never met a board smaller than a page; a player among the bottom few ranks of
  a partial last page would, by this code, have hung retail too (inferred — the code path is
  established, retail behaviour was never observed).
- **The player's own row must be present** (or +160 already known from the count=1 prefetch): the
  no-rank fallback (`0x277254`) sets `start = +148 − pageSize/2` and then demands coverage through
  `start + pageSize − 1 = +148 + pageSize/2 − 1`, past any recordable window — it provably cannot
  terminate.

What this server therefore serves for method 5 with `count > 1`: a contiguous window from
`max(1, min(rank−10, pageStart))`, real rows to the board's end, then **blank placeholder
rows** (empty name, principal 0, every column part present and zero) through the player's page end
when the board falls short, under a trailing `u32` raised to the window's last rank. A player not on
the board is seated in a named placeholder at rank total+1. The placeholders draw as blank rows below
the real board until the next real fetch replaces them; that is the client's requirement, not a choice. The
page size behind the count is `count − 20` (established for the observed 30); a count of 2–20
never leaves this build, and 10 is inferred for that shape.

**Confirmed end to end on the console, 2026-08-24**: with the padded window served, the ME press
ends "Update in progress..." and the screen draws and scrolls. Everything above the padding rule
was already established from the binary; this session establishes that the whole chain — reply →
completion → broker re-entry → cache serve → data-ready event → screen — behaves as read, not
merely that the reply passes the checks. The requests are described machine-readably in
[the protocol reference](protocol/reference.md) (`ReadLeaderboard*`), the padding convention deliberately not:
it is this server's serving choice, not protocol.

Two things here corrected earlier readings: the trailing `u32` and the rank consumers are now
established (see "The trailing `u32`"), and the earlier reading of method 4's `firstRank/count` as
"the page" was the broker's fetch window, not the screen's — the screen's page is 10 rows and the
wire asks for the window `[start−10, start+count+9]`.

### The FRIENDS reply: the same trap through a different field

Read after every FRIENDS board hung the same way ME had — one method 5, one method 6, answer
delivered, screen stuck — while WORLDWIDE and the fixed ME worked. The method 6 fetch shares the
window completion (`0x276ddc`); the filter byte saved from the request (`+14744` = 1) routes it to
a friends branch at `0x2772ac`–`0x277614`, which does something different with the reply:

1. **It sorts the rows itself**, ascending by each row's rank field (insertion sort,
   `0x2773a0`–`0x277498`), and **silently drops any row whose rank is zero** (`0x277364`). So the
   reply's ranks must be non-zero, but their order and their basis — dense within the named set or
   each friend's whole-board rank — are structurally interchangeable: the field is the sort key
   and the number the screen prints, and positions are derived client-side. Dense versus worldwide
   is a display difference only (which one retail sent is still not observed).
2. **It never revisits the request's name list.** The rows are whatever arrived; the only name it
   searches for is the local player's own (profile name via `0x13f5380`, compared at `0x277544`)
   to store their position as the own-rank field (+160). A friend with no standing is correctly
   absent — no placeholder seat is needed or looked for, which is what a retail server must have
   answered constantly and why the seat-every-name idea was rightly rejected.
3. **The trailing `u32` is not a total to this branch.** It is copied straight into the cache
   window's end — `+148 = u32`, at `0x2774c8` — with `+144` hardcoded to 1 (`0x2774d4`), and the
   board-total slot `+156` is then **overwritten with the client's own count of the rows it
   kept** (`0x2774e0`). So on method 6 the `u32`'s only function is "how far down the board this
   reply covers", and the total the screen paginates on is client-computed and immune to the
   claim.

Then the branch rejoins the common path: freshness stamped, broker re-entered with the saved
request, in-flight cleared only afterwards (`0x277138`). Which is the hang: this server answered
with `u32` = row count (2), the re-entered broker demanded `1+10−1 ≤ +148` before serving
(`0x265238`), missed, and its refetch was swallowed by the still-set in-flight flag — the ME trap
again, reached through the coverage field instead of the row count. The later re-asks the log
shows (the screen re-queues after ~30–40 s) fail identically, which is why FRIENDS never draws
rather than deadlocking silently.

What this server therefore serves for method 6: the named subset that exists, dense non-zero
ranks, and the trailing `u32` as a **coverage claim** — the row count rounded up to the end of its
10-row page (established page size for this build's screens; that it governs the friends serve too
is the same broker check, so established). An empty set claims 0: the completion's empty path
(`0x27722c` → `0x25ea24`) clears the list and fires the data-ready event without consulting
coverage, so an empty friends board draws cleanly.

**Confirmed on the console, 2026-08-24**: with the coverage claim served, every FRIENDS board in
both menus draws immediately and none spins.

## Lines of dashes in version 1.0

**Seen on 2026-12-26** with version 1.0 and this server, before and after the ME button: rank 1, a line with
only `-`, rank 2, a line with only `-`, and so on. The rows then had principal 0, as from the Go server, whose
boards were only tried with 01.05. Addresses are those of the disc build.

- **A line of dashes is one that the screen never wrote.** Its ten lines begin as `-` in each column
  (`RankingPage.feu` in `multi/dataps3_extra.forge`). So on a board of two players the lines below them have dashes too.
- **The program sends the rows as one text.** It puts `#` between two rows and `|` between the six fields of a row
  (`0x41fc4c`, format `0x1c7b518`). The screen splits it at `#` and gives each piece the next line. It skips a
  piece without a `|`, but that line is used up.
- **The sixth field is the PSN identity**, printed by `0x1397004`. It is only filled in after `LookupSceNpIds`, which the
  game does not ask for principal 0 (`0x13d4870`, flag at record `+0xe8`). Then the field has what was left in the
  memory of the program.
- **Inferred, not seen:** that rest has a `#`, which makes one piece too many for each row. No other field can have one
  but the name. A model of the screen's script draws exactly the lines that were seen if it does.

So the rows of players carry their principal now. **Confirmed with version 1.0 on 2026-12-26:** the same board of
two players under WORLDWIDE had ranks 1 and 2 in its first two lines and dashes only below them, with one
`LookupSceNpIds` for each reply. After the ME button it had ranks 1 to 10 without dashes, the last eight with zeros and
no name. Placeholders stay at 0: the program does not clear the identity between two rows, so they repeat that of
the last player. The ME button is not offered to a player who is not on the board.

## An empty board is safe to ship

**Except for the ME button.** Method 5 with a `count` above 1 needs the whole page of the player, also on a board with
nobody on it. An empty list leaves that screen waiting for ever: see
[The ME button](#the-me-button-what-the-by-player-window-must-cover). What follows holds for the other reads.

- A **success reply with an empty list** is benign at every layer read: the list reader writes an
  empty list, the dispatcher completes normally, the completion sees call state 2 and calls the
  converter, and the converter's empty-list branch (disc `0x13d2f40` → `0x13d44a8`) destroys three
  temporaries and returns. No error, no restart.
- The **"server is not available" message follows the RMC error status, not the payload**. An errored
  call puts the task's call object in state 3, and the state-3 branch (disc `0x13d4650`/`0x13d4720`)
  logs the code from call object +44 and finishes as a failure. Every error of ours lands here.
- **Not determined:** what the screen paints for a successful zero-row board. That needs one live
  session — but since empty does not take the error path, it is safe to ship and observe.
- **No distinguished "no data" code exists.** The completions log the error code and fail uniformly,
  with no per-code branching. Success-with-empty-list *is* the no-data answer, but for the ME
  button, and every error code is worse than an empty success.

## The leading pair `(A, B)`, and how scope is chosen — observed 2026-08-24

Every board was opened under both filters with request logging on, which settles what the
disassembly could only bound.

**Scope is not in the request words. It is the method.** WORLDWIDE sends method 5 (this player's row)
then method 4 (a rank range). FRIENDS sends method 5 with identical arguments, then **method 6**,
carrying the friend list inline (the names are changed here, their lengths are not):

```
01000000                     query list, count 1
  0b000000 02000000            the same (A, B) pair
03000000                     names list, count 3
  0c00 "testplayer1\0"          the player
  0800 "player2\0"              and their friends
  0900 "player03\0"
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
Part 1 is the player's position in the pyramid of those modes, so here the lowest value leads: see
[The boards of the templar grades](#the-boards-of-the-templar-grades).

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
minute earlier. `TaskRDV_GetRankingMetasession` was the standing lead and is refuted for this
screen.

That does not mean that a server has nothing to do for it, as this section once said. The screen is drawn
from what the client already holds, and that is what `ReadPlayerStats` told it of statistics 3, 13, 23
and 33: the position, the grade and the score (mp 01.05, profile reader `0x25ce6c`, page `0x435e10`). The client
calculates no grade. So the server has to make the grades each week and send them with the other
statistics: see [templar-grades.md](templar-grades.md).

Two limits on that: only the unlocked views were opened, since the grades the player has not earned
are locked, and this was one session on a client that had already submitted stats — a first-run
client with nothing cached was not tried.

## The boards of the templar grades

The four boards under TEMPLAR GRADE LEADERBOARD are ranked by part 1 of statistics 3, 13, 23 and 33. The server
writes these statistics itself when it makes the grades of a week. Version 1.05 shows of each row:

| On the screen | From |
|---|---|
| the rank | the rank of the row in the reply (`0x140a9d4`), not part 1 |
| SCORE | part 6, the templar score |
| the picture of the grade | part 2: 1 is Grand Master, 10 is Disciple, and 0 has no picture |
| SESSIONS PLAYED LAST WEEK | part 7 |

Part 1 is the position in the whole pyramid, from 1. The screen does not read it, but the row carries it like the
ranked part of every board. What this server does differently here:

- **The lowest part 1 leads.** Equal positions are ordered toward the older player, as on every board.
- **Only players with a grade are listed**, that is with a part 2 above 0. Who lost the grade has zeros in all
  parts, and would lead the board otherwise. This is our own rule: what the original did is not known.
- **The rank stays the number of the row.** This too is our own choice. Two players who share position 2 have ranks 2
  and 3 here, while their pyramid pages both say 2. The ME button needs ranks without gaps or repeats, as the client calculates
  the end of the window from the first rank and the number of rows.
- A player without a grade has no row of their own, and after the ME button gets the named row of zeros below the
  last player, as on the other boards.

Ranked by any other part, which the game never asks for, these statistics behave like all others. The real 1.05 drew
these boards with grades in them on 2026-12-27, WORLDWIDE and ME. FRIENDS was not tried on them.

## What this server does

The Python server has the three handlers in `src/acb/services/leaderboards.py` and the ranking in
`src/acb/storage/leaderboards.py`. The shape of its replies is that of the Go server,
which is the one confirmed on the console. The Python server
was tried with version 1.0 on 2026-12-26: WORLDWIDE, FRIENDS and the ME button of ranked boards. The layouts above
are followed exactly. The choices the evidence did not force are these:

- **Boards are ranked at request time** from the statistics table: everyone who has recorded any
  part of the requested statistic, ordered by the requested part's value, highest first (but see
  [The boards of the templar grades](#the-boards-of-the-templar-grades)), ties broken
  toward the older player (nothing observed says how the retail service ordered equals). No board
  table exists, exactly as "the part is the board" implies — an unknown pair ranks whatever is
  stored under it, which for a part nobody carries is an all-zero board, not an error.
- **The derived parts are recomputed** from the raw counters by the client's own formulas (the
  `0x238608` set: `trunc(a*100/b + 0.5)`, part 22 without the `*100`), so the order we rank in and
  the figures the screen shows cannot disagree. A zero divisor — no deaths, no sessions, no chases —
  ranks as zero; what the client's own division would do with one was not established, so the value
  chosen is the one a player with nothing recorded has anyway. A result above 4,294,967,295 is
  served as that.
- **Ranks are dense, 1-based ordinals** — row position on the board — and method 6's are dense
  within the named set. For method 6 that is a safe choice rather than a load-bearing one: the
  client sorts the rows by the field and derives positions itself, so dense and whole-board ranks
  differ only in what the screen prints (see "The FRIENDS reply"). Whether the retail service
  carried each friend's worldwide rank was not observed. A zero rank is never served: method 6's
  completion silently drops such a row.
- **The trailing `u32` is served as the total number of rows on the board** (see "The trailing
  `u32`"), except where the client reads it as coverage: on the ME window it is raised to the
  window's last rank when the board is smaller, and on method 6 it is the row count rounded up to its
  page's end.
- **Method 5 with `count > 1` is served as the padded scroll-to-me window** specified under "The
  ME button": from ten ranks above the player, or the start of their page if that is higher up,
  through their page's end, blank placeholder rows past the board's true bottom, and a named
  placeholder seat for a player not on the board. That holds for a board with nobody on it too.
- **An empty board is a success reply**, per "An empty board is safe to ship": no data, an unknown
  player in method 5 with `count` 1 and unknown names in method 6 never give an RMC error. Unknown
  names get no element rather than an invented one.
- **If the database fails, the board counts as empty**: an empty list and a total of 0, but for the ME
  button the padded window of an empty board, as in the Go server. With too few rows that screen
  waits for ever.
- **Each row carries every part its board's screen fetches** (see "The screen fetches three parts per
  row"), placeholder rows included, with unrecorded parts served as zero and derived parts recomputed
  like the ranked ones. A part outside the table names a board this client does not have; it is served
  with the ranked part alone, and what an unseen screen would fetch is not determined.
- **Each row of a player has the principal of that player**, and a placeholder has 0. The game asks
  `LookupSceNpIds` once for each reply then. The Go server sent 0 to save that call, and the screen of
  version 1.0 then drew a line of dashes after each row: see
  [Lines of dashes](#lines-of-dashes-in-version-10).
- **Each row is dated a day ago**, as the console's clock may be behind ours.
- **What the game never sends is refused**: a part above 255, and more than 256 rows, queries or
  names. Of several queries in method 6 only the first is served, and `statistics.more_boards` is
  logged.

The Go server could answer with distinctive ranks and totals, to show where each number appears. The
Python server cannot: both consumers are established from the binary since.

## What to do next

1. ~~One live ME press with the padded window served~~ **Done, 2026-08-24, on the console**: the
   padded reply ends "Update in progress..." and the screen draws and scrolls. The operator
   accepts the padding's cosmetic cost, so the placeholder convention stands rather than being
   redesigned. Not examined closely in that session: exactly how the blank rows and any "of N"
   figure render — worth a look someday, load-bearing for nothing.
2. ~~The FRIENDS coverage claim~~ **Done, 2026-08-24, on the console**: every FRIENDS board in
   both menus draws without spinning.
3. What the screen paints for a successful **zero-row board** remains unobserved (the boards
   opened live all had rows).
4. ~~Watch for `0x70` GetRankingMetasession when the pyramid is opened.~~ **Done, 2026-08-24**: it makes no call. It needs
   the grades of statistics 3, 13, 23 and 33, which the server makes now: see [templar-grades.md](templar-grades.md).
   The real 1.05 drew them on 2026-12-27: [live test 5](../research/notes/live-test-5.md#results).
5. Whether the retail service carried each friend's **worldwide** rank on method 6 rather than a
   rank dense within the friend set is unobserved. Both satisfy the client, which sorts by the
   field and prints it, so this is a question about what a player saw in 2010, not correctness.

Touched, all done: [`services.md`](services.md) (HermesPlayerStats section),
[`field-semantics.md`](field-semantics.md) (the correction above), [`rmc.md`](rmc.md) (methods 4–6
now have established names).
