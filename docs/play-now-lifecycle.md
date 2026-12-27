# PLAY NOW, end to end

Everything that happens between a player pressing PLAY NOW and finding themselves in a lobby with
other people, in order, with every decision the client makes along the way and who decides it.

This exists because the flow crosses four layers — Flash menus, a sequence machine, a search task,
and a peer-to-peer join — and no single one of them explains the behaviour anybody actually
observes. Reading it should make it clear why a queue locks to one game mode, why the searching
screen lasts half a second on a quiet server and thirty on a busy one, why the other public menu
searches once where this one searches four times, and why two players who never see each other end
up in the same lobby half a minute later anyway.

**No prior knowledge is assumed, and nothing else needs to be open to follow the flow.** (To
*reproduce* it you additionally need the things Appendix F lists — a dumped copy of the game with
update 01.05, a console or RPCS3, and this server running.) The wire formats, the attribute
vocabulary, the game mode numbers, the settings values that govern all of this and the observed
timings are in the appendices. Where a term is this game's own — a *rung*, a *burst*, the *flavour*,
the *coordinator* — it is defined where it first appears.

**Whose server.** The console observations, timings and log lines here were made with the Go server,
which served 01.05 as well as 1.0. The Python server serves both too, but no real game has gone through this
flow with it ([live test 5](../research/notes/live-test-5.md) is to try it up to the lobby). What it does with a
search is described from its code.

If you only need the shape, the diagram below and the eight decision boxes are the whole story; the
addresses are there so any of it can be checked rather than believed. **Appendix F says how to run
the flow yourself from a standing start**, and Appendix G how to read it live in an emulator.

What is *not* known is stated as plainly as what is. "What is not known" at the end carries a
numbered stub — **PN-1** to **PN-6** — for each question that was open when the stubs were written
(PN-2 has since been answered), saying what is missing, what is
already established, why it resisted, how it would be attacked and what closing it would buy. Claims
reached by inference rather than by reading code are labelled as such there and wherever they appear.

## How to read the addresses

Runtime addresses (what RPCS3 reports; file offset + `0x10000`) unless a line says "file offset".
The two builds are relinked against each other, so **no address carries between them**:

| Build | Binary | MD5 |
|---|---|---|
| Disc, `APP_VER 01.00` | `PS3_GAME/USRDIR/mp_scimitar_fin.elf` | `eef169923c5734543d2efafe15a2084b` |
| Update, 01.05 | `dev_hdd0/game/BLUS30537/USRDIR/mp_scimitar_fin.elf` | `45da115c8b9f8b2a88123a15f1577143` |

Addresses are labelled **(01.05)** or **(disc)**. Where both are known, both are given, because the
disc build is what most of this project's earlier documentation was read from and the update is what
the operator runs.

Two notations recur. **`[0x236DF50]`** in square brackets means *the value stored at* that address,
not the address itself — so "`[0x0236DF50]+0xBF0`" is a field of the object the global points at.
**`0x1cc0548`ff** means "that address and what follows it", used for tables and string blocks.

Claims are marked **established** (read from code or observed on the wire), *inferred*, or **not
determined**. Nothing here is asserted from how matchmaking usually works.

### The vocabulary this document needs

Defined here because they are used from the first section onward:

| Term | What it means |
|---|---|
| **Quazal** | The networking middleware this game's online layer is built on: the transport, the sessions, and the RMC call format all come from it. Its terms of art appear throughout |
| **RMC** | Quazal's remote-call format — a protocol id, a method id and a body. Every line this server logs is one RMC call |
| **principal** | Quazal's identifier for a logged-in player, a `u32`. The number in this server's logs beside `principal=` |
| **station URL** | Quazal's address format for reaching a peer, e.g. `prudp:/address=…;port=…`. A host publishes these on its session; a joiner connects to them |
| **rung** | One search of the expansion ladder. A queue that finds nothing re-searches with something given up; each of those attempts is a rung (§5) |
| **burst** | The whole run of rungs from one press until the client either joins or hosts. Four rungs on this build |
| **band** | A level bracket for matchmaking, not a level. Six of them, 0–5, from compiled-in thresholds (§5). Sessions publish theirs as `0x66`; searches ask for a window as `0x69`/`0x6A` |
| **the coordinator** | The long-lived object that owns the online flow's state, reachable through the global at `0x0236DF50` (§1) |
| **the task** | The search object the coordinator owns, which runs one burst. Embedded at coordinator `+0xBF0` |
| **flavour** | A flag on the task that decides whether a queue re-searches at all — the difference between PLAY NOW and PLAYER MATCH (§4) |
| **Oasis** | Ubisoft's localisation system. On-screen text is an Oasis string id resolved against a language table, not a literal in the binary |
| **Hermes** | The engine subsystem behind player statistics and leaderboards, protocol `0x6C`. Named here only because one session attribute is set from it |
| **DDL** | The interface-definition language Quazal protocols are declared in. The client carries generated stubs from it, which is why some protocol identifiers are data rather than compiled constants |
| **`ref/acb-rdv`** | A third-party reference server for this game, vendored under `ref/` in this repository. Cited where this server follows its behaviour rather than deriving one |
| **LCG** | Linear congruential generator — the standard `x = a·x + c` pseudo-random formula, used for the mode draw (§2) |

## The shape of it

```
  press                                                                        lobby
    │                                                                            │
    ├─ 1. menu command ─ 2. mode draw ─ 3. search ─ 4. flavour ─ 5. ladder ─┬─────┤
    │      coordinator    one random     the query   how many    widen band │     │
    │       state 3       eligible mode  criteria    rungs?      + country  │     │
    │                                                                     6. join
    │                                                                     attempts
    │                                                                            │
    └─ 7. nothing found ─→ host your own ─→ 8. merge search every ~13 s ─────────┘
                                              (20 s after creating)
                                           9. lobby counter shows present/needed
```

The two menu entries into all of this differ at exactly one point — step 4 — and everything
downstream follows from it.

Two entirely different mechanisms put a player in company: **joining** (steps 3–6, before you have a
session) and **merging** (step 8, after you have one). A sparse server almost always lands in the
second.

### Every decision in the flow, and who makes it

| # | The decision | Made by | Governed by |
|---|---|---|---|
| 1 | Is this press valid? | client | its own coordinator state |
| 2 | Which game mode? | client, at random | **the server's mode list and `PlayNowMinimumLevel`** |
| 3 | What state does the caller declare? | client | its own session state, offset by **the server's `SearchStrategy`** |
| 4 | Search once, or exhaust the ladder? | client | **the server's `MergeSystem`** |
| 5 | How hard to widen the search? | client | **the server's `<SearchParams>` block** — one `<step>` per rung |
| 6 | Which session to try, and when to give up? | client | **the server's `SearchExpirationTime`, `MaxSessionToTry`, blacklist times, `PingLimit`** |
| 7 | May a different mode be joined? | **the server** | its search rules (Appendix A); the client accepts whatever it is given |
| 8 | Give up my session and join yours? | client | its roster against the mode minimum, on **the server's merge schedule** |

The pattern is worth noticing: the client decides almost everything, and the server decides what the
client has to decide *with*. Only decision 7 is the server's outright — though decision 5 comes close,
since the server authors the entire ladder the client walks.

## 1. The menu press

**Which layer owns what**, because this trips people up: the **settings archive (`.cxb`) owns the
game data** — which modes exist, their rules, their matchmaking parameters, and the search ladder
itself (§5). **Flash owns the menus** — it draws the screens, and it drives the game by sending
UTF-16 command strings like `PlayNow` into the C++ code. Flash does not define modes and never sees
the archive; the C++ code draws the mode from the archive's list (Decision 2) after Flash has done
nothing more than say "the player pressed PLAY NOW". Where this document says something is "not
determined, it is in the Flash layer", that means an *on-screen text or menu behaviour* question, not
a game-data one.

*The evidence that the menus really are Flash, since this document long asserted it without any:*
both game executables carry an in-process ActionScript runtime — the strings `actionscript bridge`,
`getactionscripttime` and the profiling categories `GFX_Animus` / `GFX_Misc` are in
`mp_scimitar_fin.elf` and `scimitar_final.elf` alike, and the single-player binary additionally has
`EndFlashMovieEvent`. No product name ("Scaleform", "GFx") appears, so the exact middleware is not
established — only that a Flash/ActionScript layer exists in the game process and that the menus talk
to the engine through it. (`playerbufferstream.swf`, also in both, is Sony's system video player and
is unrelated.) The **gameplay engine itself is native C++** — Ubisoft's Scimitar, whose source paths
survive in the 01.05 build, e.g. `/source/scimitar/assassin2/ui/menu/onlinemenucontroller.cpp`.

**Established.** The multiplayer menus are Flash and drive the game through UTF-16 command strings,
dispatched by string comparison at `0x15934d0` (01.05) in handlers built from `onlinemenucontroller.cpp`
(source-path string at file offset `0x1ca3000`). The command vocabulary sits at file offset
`0x1cc0548`ff: `PlayNow`, `PlayCustomGame`, `JoinFriendSession`, `LeaveSession`, `AbortSessionSearch`,
`CreateGroupSession`, and others.

Entering the queue screen runs `0x1231b8` (01.05), which reads the menu selection (values 0–3) and
sets the **online-flow coordinator's state word to 3** (`li r0,3; stw r0,21604(r31)` at `0x12324c`/
`0x123254`). The coordinator is the object behind `0x102b7c` (global pointer `[0x0236DF50]`); its
state lives at `+0x5464` (01.05) and `+0x3B64` (disc). It is the same object this project's earlier
notes called "the singleton at `0x230a850`".

Pressing PLAY NOW sends the `PlayNow` command, whose handler is `0x42f1b8` (01.05, comparing against
the UTF-16 string at `0x1cd0548` — the same bytes as the file offset `0x1cc0548` above, since a
runtime address is the file offset plus `0x10000`). It calls the sequence builder at **`0x1248d8`** (01.05) — the
relink of the disc's `0x11e054` — and is **gated on coordinator state == 3** (`0x1248e4`–`0x1248f4`),
returning silently in any other state.

> **Decision 1 — is this press valid?** Decided by the client, from its own coordinator state. The
> server is not involved and never sees a rejected press.

## 2. The mode draw — the decision that shapes everything after

**Established.** Inside `0x1248d8` (01.05), in this order, *with no network call before or between*:

1. **Eligibility.** The mode list is filtered to those the player's level allows, via `0x57bfd4`
   (01.05) / `0x5653e4` (disc). The disc loop at `0x565478`–`0x565520` keeps a descriptor only when
   its boolean at `+0x29` is clear **and** its minimum level at `+0x30` is at or below the player's
   level. That `+0x30` is **`PlayNowMinimumLevel`, delivered by this server** in the
   `gamemodemanagermulti` block of the settings archive.
2. **The draw.** A Numerical-Recipes LCG: `state = state × 1664525 + 1013904223` (`mullw` at
   `0x124980`, add at `0x124984`/`0x124988`, 01.05; disc state word at `0x23572c0+4`), index =
   `(state & 0x0FFFFFFF) % count`, **rerolling while the chosen id is 5** (`0x1249b8` 01.05,
   `0x11e0d8`–`0x11e13c` disc).
3. **Storage.** The result goes to coordinator `+0xB4` with a valid flag at `+0xB8` (`0x1249e8`/
   `0x1249e4` 01.05; `0x11e168` disc).
4. A `Sequence` named `playNowSequence` is built (string at `0x1cb3820` 01.05, `0x1c5eb88` disc), the
   coordinator moves to **state 4** via `0x10d744`→`0x10d694`, housekeeping steps are appended by
   `0x10e4a8`, and a **`FindSessionRequest`** (name `0x1cb36b8`, vtable `0x1faea60`) is appended
   carrying the drawn mode as an argument (`0x124bd8`–`0x124bec` → request `+0x40`ff at
   `0x124c90`–`0x124cb8`). The sequence is submitted at `0x124ccc` (`0x70d944`).

When the object tested at `0x124bbc` (01.05) carries 1 at `+12`, a **`MetaJoinSessionRequest`**
(`0x1cb36a0`) is appended instead of the `FindSessionRequest`.

**That object is the drawn mode's own `<GameMode>` descriptor, and `+12` is its `SessionType`
attribute.** The descriptor is fetched at `0x1249d0` by `0x575ba8`, which walks the mode list and
returns the entry whose `+0x44` matches the drawn id — and `+0x44` is where the `<GameMode>` parser
stores `idGameMode` (`0x53e128`). The same parser stores `SessionType` at `+0x0c` (`0x53e144`),
which is the field tested here. So the branch reads:

> **`SessionType="1"` on the drawn mode sends PLAY NOW down the meta-session path instead of the
> ordinary search.**

**On this archive the branch is unreachable.** All nine gamemode documents in the 01.05 tree and all
four in the 1.0 tree carry `SessionType="0"`, alongside `IdMetaSession="-1"`. That is why the path
has never been seen: not chance, but data. It is also therefore **another lever this server holds** —
serving `SessionType="1"` for a mode would route PLAY NOW into that path for it. What the path then
does was later read statically — a 72-byte request that **bypasses the search task entirely**; see
**PN-4**. `IdMetaSession` would presumably have to name a real meta-session.

**Do not confuse this `SessionType` with the wire attribute `0x6E`.** They are different enums with
the same name: `wanted_2` is `SessionType="0"` in the archive, yet the sessions it creates publish
`0x6E=1`, "public". The archive attribute selects the *request kind*; `0x6E` describes the session's
privacy.

> **Decision 2 — which game mode?** Decided by the **client**, uniformly at random, once, before any
> traffic. The **server** decides the *pool* it draws from, through the mode list and
> `PlayNowMinimumLevel` in the settings archive.

**The mode is then fixed for the life of the queue.** The retry loop re-uses the task's stored copy
(`+0x3C`) and never re-enters the draw. Observed directly: one console held mode 7 across seven
minutes, four pre-session rungs, its own session creation and every later search; a different mode
appeared only after backing out and pressing again.

**The mode is drawn once and does not change mid-queue** (**PN-2**). The C++ retry path provably
cannot redraw it, and the menus were never shown to either — across 254 multi-rung bursts in this
server's own logs the mode changes within a burst zero times. See PN-2 for the method and its
caveat.

## 3. The search request

**Established.** `GameSession.SearchSessions` — protocol `0x2A`, method 7. Request encoder
`0x14a4f58` (disc), attribute builder `0x15dfe4` (01.05) / `0x14cfb8` (disc). Wire shape:

```
u32  A            hardcoded 1 (0x13b6020, disc)
u32  queryMode    attribute 0, lifted into the header at 0x13b607c (disc)
u32  count, then count × { u32 id, u32 value }
```

### The queryMode word, and why two servers disagreed about it

**Established (01.05):** `queryMode` is **computed**, not constant:

| Situation | Value | Where |
|---|---|---|
| Fresh search, no session yet | `1 + 2 × SearchStrategy` | `li r4,1` `0x15e080`, `lhz r9,92(r11); slwi; addi` `0x15e090`–`0x15e098`, emitted `0x15e0b8`–`0x15e0c4` |
| Already in a session (`[0x236F0E0]+12 == 4`, tested `0x15e050`) | `2 + 2 × SearchStrategy` | `0x15e718`–`0x15e730` |
| Refresh flavour (task `+0x168 == 2`, tested `0x15e060`) | `2 + 2 × SearchStrategy` | `0x15e5dc`–`0x15e5f4` |

*Why that field can hold 2, when §4 says it is 0 or 1.* **`task+0x168` is the kind of the search
being issued, and every search sets it.** It is the third argument of the issue routine `0x15e9a4`,
stored on entry to each search (`mr r22,r5` at `0x15e9d8`, `stw r22,360(r30)` at `0x15ea30`), and its
five call sites pass three different things:

| Caller | Passes | Which search |
|---|---|---|
| `0x15f994` | the request's `+0x60` | the **first** search of a burst — this is §4's search flavour, 1 for PLAY NOW and `MergeSystem == 0` for PLAYER MATCH |
| `0x163174`, `0x1680d8` | literal **1** | an ordinary re-issue, the next rung |
| `0x15f7ac`, `0x168420` | literal **2** | the **refresh** kind, which is what this row tests |

So both readings are right about their own call: §4 describes what the *initial* search seeds the
field with, and later searches overwrite it with a kind constant. The give-up gate at `0x163060`
tests it for non-zero, so a PLAYER MATCH queue seeded with 0 stops after one search, exactly as §4
says, while 1 and 2 both keep the ladder running.

`SearchStrategy` is the mode descriptor's `+0x5C`, **served by this server** as an XML attribute. We
serve `SearchStrategy="1"` on every mode but `vip`, so the wire reads **3 before the client has a
session and 4 after** — confirmed on our own wire, and matching an independent PC-facing
implementation that branches on exactly those values with exactly that meaning.

The **disc** build has no `SearchStrategy` term at all: a bare 1 (`0x14d10c`) or a bare 2
(`0x14d608`). So this project's original "1 and 2" reading and the other implementation's "3 and 4"
were **both right, for their own builds**. ([`matchmaking.md`](matchmaking.md) has since been
corrected to 3 and 4 and no longer states the disc-build nuance, so this section is the fuller
account of the two.)

> **Decision 3 — what does the caller tell the server about its state?** Decided by the client from
> its own session state, offset by a number the **server** chose in the archive.

### The criteria, and what each is for

| id | Purpose | Relaxed in the ladder? |
|---|---|---|
| `0x6C` game mode | The mode the player will be put in | **Never.** Emitted unconditionally at `0x15e0ec` (01.05); the in-session paths rejoin the same block (`b 0x15e0d0` at `0x15e660`) before that write |
| `0x6E` session type | ranked 0, public 1, private 2 | never |
| `0x6D` max current slots | Ceiling on how full a target may already be: mode capacity less the caller's party size (`0x14d4f8`–`0x14d51c`, disc) | in-session passes only |
| `0x69`/`0x6A` level band | The skill window, as band indices (band table `0x20d1520`, disc) | **widened** |
| `0x68` country | ISO-3166 index (table `0x21aa12c`, loop `0x14d228`, disc) | dropped at the last pass (`0x14d1fc`, disc) — **and never sent at all by the 01.05 client** |
| `0x67` language | The PS3 system language id, emitted when the rung's `Language` flag is set (`0x15e7bc`); the flag is the `Language` attribute of a served `<step>` (§5) | first two rungs only (`0x14d288`, disc); never seen in a 01.05 console query, because every served step sets `Language="false"` |
| `0x64`, `0x6B`, `0x70` | Echoed / constant / the chosen downloadable content | never |
| `0x72` | **01.05 only**, absent from the disc build. Probably the kind of NAT. 2 on every query in the logs, and 1 is possible (`0x15e1b4`). This server does not compare it | never |
| `0x65` map | **Never sent.** The map is not a search criterion | — |

A fresh 01.05 query therefore carries exactly eight criteria — `0x6C`, `0x6B`, `0x6E`, `0x64`,
`0x72`, `0x69`, `0x6A`, `0x70` — which is what every console query in this server's logs shows.

## 4. One search task, two policies: the search flavour

PLAY NOW searches four times before it gives up and hosts. PLAYER MATCH searches **once**. Both feed
the same task, whose pass counter is a constant 5 for either. The difference is a flag, and it comes
from a value this server serves.

**PLAYER MATCH is the Flash command `PlayCustomGame`** (UTF-16 at file offset `0x1cc0558`), handled
in the same dispatcher as `PlayNow` — the compare sits immediately after it at `0x42f204` (01.05).
It parses three decimal arguments — mode, map, session type — and calls the builder at `0x122940`,
which is gated on coordinator state 3 exactly as PLAY NOW is, writes the **chosen** mode to
coordinator `+0xB4` (`0x122a14`, the same slot the PLAY NOW draw writes at `0x1249e8`), builds
`playCustomGameSequence`, and for a public or ranked session appends **the same 104-byte
`FindSessionRequest`** PLAY NOW uses. A private session takes a different 96-byte request
(`0x122f64`) and never searches at all.

**The discriminator is field `+0x60` of that request:**

| Menu | Value written | Where |
|---|---|---|
| PLAY NOW | constant **1** | `li r28,1` at `0x124bd0`, stored `0x124cb8` |
| PLAYER MATCH | **`(MergeSystem == 0) ? 1 : 0`** | getter `0x5c5d20` called at `0x122d18`, `lwz r28,12(r3)` at `0x122d20`, stored `0x122e20` |

The request's execute (`0x15f998`) passes `+0x60` into the search init `0x15f8b0`, which sets the
pass counter to a constant 5 for both menus (`li r0,5` at `0x15f8c8`, task `+0x110`) and hands the
flag to the issue routine `0x15e9a4`, where it lands at task **`+0x168`** (`0x15ea30`/`0x15ea78`) as
the *first* search's kind — later searches overwrite it with 1 or 2, see §3 —
the task's *search flavour*.

**And the flavour decides whether the ladder runs at all.** In the give-up block (`0x163030`), when
a search comes back with nothing and the counter still has passes left, the task re-searches **only
if `+0x168` is nonzero** (`lwz r0,360(r30); cmpwi 0; bne` at `0x163060`–`0x163068`). Flavour 0 falls
straight through and tail-calls the create-own-session builder `0x15d614`. One search, then host,
with four passes still on the counter — unconditional on results and on timing.

> **Decision 4 — search once, or exhaust the ladder?** Decided by the client from
> `MergeSystem`, which **this server serves** in `communityinfo.xml`. PLAY NOW always exhausts;
> PLAYER MATCH exhausts only when merging is switched off.

### Why it is built this way

The compiled logic reads as a deliberate pair of policies, and the reasoning is legible: *if the
merge system is enabled, a player who chose their game may host after one look, because merging will
combine the half-empty lobbies later; if merging is disabled, even a chosen-game queue must search
hard, because hosting alone would then be terminal.* A quick-match player, who will take anything,
exhausts the ladder either way — hosting is the worst outcome for them.

That rationale is *inferred* from the shape of the code and from what matchmaking of this period
generally did. The mechanism above is established; the motive is a reading.

## 5. The expansion ladder — "EXPANDING SEARCH CRITERIA"

A search that finds nothing is re-issued with something given up, until the client runs out of
patience and hosts instead. **There are two ladders in this client, and the one that runs on 01.05
is not the one the disc build documented.**

**The short version: this server writes the ladder.** It is a `<SearchParams>` block in the gamemode
document the settings archive carries — one `<step>` element per rung, each saying whether that rung
filters on level, country and language, and how wide its level window is. The client parses those
steps at startup into an array it walks one entry per search. Change the steps and you change how
many searches a burst makes and how quickly it gives up on matching a player's skill level.

The rest of this section works through it in the order it can be checked: what the array looks like
in memory, what one entry means, the four entries a real console had in it, and then the XML they
came from. If you only want the lever, skip to "Where the plan comes from".

### The rung plan: what actually decides the length

The task carries a **vector of 12-byte rung descriptors** — pointer at task `+0x20`, packed
capacity/count at `+0x24` (the vector idiom used throughout this binary; extracted at `0x163038`
and `0x15ea1c`). Call it the **rung plan**.

**The packed word is count in the high halfword, capacity in the low one** — `0x0004000A` is four
entries with room for ten. Read off the reserve helper `0x160a4e8`, which compares `clrlwi(word,18)`
— the low 14 bits — against the capacity it was asked for, and takes `lhz` of the same field, the
*high* halfword, as the element count it must copy forward (`count × 12` at `0x160a52c`ff). The
merge-timer method confirms it from the other side: `ld r0,32; rlwinm r0,r0,0,2,15` at `0x15cd4c`
masks bits 2–15 to test "plan is non-empty". An earlier revision of this document had the two halves
the wrong way round; the values it quoted were right.

**The vector header's base is `task+0x20` itself**, not the task — `{data pointer at +0, packed word
at +4}`. The constructor forms it once (`addi r0,r3,32` at `0x15d2c4`) and carries it in `r18`. This
matters for anybody hunting the producer: a generic vector helper is handed *that* pointer and writes
the count at **`+4` of it**, so a search for stores to `+0x24` of the task cannot find the append.
The sweep recorded in the findings log searched exactly that way, which is one reason it came up
empty.

**Confirmed live, 2026-08-25.** On the operator's console the plan's count word read `0x0004000A`
— four entries — unchanged through every rung of a burst, while the counter alongside it decremented
5, 4, 3 and was ignored. Four entries, four searches. A neighbouring debug tag in the same object
reads `Vector(VT_MatchmakingSessionsList)`, confirming these are the task's vectors.

**Where the task lives: at coordinator `+0xBF0`, and there is only one of it.** The constructor
`0x15d2ac` has exactly one caller in the whole binary — `0x115654`, which passes `r31 + 0xBF0`. That
was confirmed live on 2026-08-25 by breaking on the constructor: `r31` (the coordinator) read
`0x50A768E0` and `r3` (the task) read `0x50A774D0`, which is `C + 0xBF0` exactly.

*An earlier session recorded a coordinator at `0x50a6b910` and a task at `0x50a3d720` — a "separate
allocation" `0x2E1F0` below it — and this document carried that as evidence of a second instance. It
was a misidentification: with a single constructor call site there can only be one task, so one of
those two reads was of something else.* The reliable way to the task is the constructor breakpoint
above, or `[0x0236DF50] + 0xBF0`.

**The plan is reserved by the task's constructor** with a compiled-in capacity of **10**
(`li r4,10` at `0x15d578`, through the 12-byte reserve specialisation `0x160a4e8`) — which is why the
live count word reads `0x0004000A`: count 4 in the high halfword, capacity 10 in the low. The capacity
matching the constructor's own literal is independent confirmation that the observed field is the
plan.

**What a 12-byte entry means**, read from the query builder `0x15dfe4` (entry pointer in `r28` after
`0x15e1a4`):

| Byte / word | Effect on that rung's query |
|---|---|
| byte `+0` | non-zero selects the `0x72` variant via `task+0x32C` (`0x15e914`, `0x15e944`) |
| byte `+1` | non-zero emits `0x67` (`0x15e7bc`) |
| byte `+2` | non-zero emits country `0x68` (`0x15e7f8`) |
| byte `+3` | non-zero → banded: `0x69 = band − [+4]`, `0x6A = band + [+8]` (`0x15e264`, `0x15e298`). **Zero → `0x69 = 0` and `0x6A = 6`, both hardcoded** (`0x15e6c8`, `0x15e6fc`) |

That last row is the observed `0/6 → 0/6`: the third and fourth entries carry byte `+3` zero, while
the first two carry it set with small radii, giving `4/4` and `5/5`.

**The four entries, read off the console on 2026-08-25.** The plan's data pointer (`C+0xC10`) held
`0x50665590`, and the 48 bytes there were:

```
01 00 00 01  00 00 00 00  00 00 00 00
01 00 00 01  ff ff ff ff  00 00 00 01
01 00 00 00  00 00 00 00  00 00 00 00
01 00 00 00  00 00 00 00  00 00 00 00
```

| # | `+0` | `+1` | `+2` | `+3` | `[+4]` | `[+8]` | Rung it produces, for a band-4 player |
|---|---|---|---|---|---|---|---|
| 1 | 1 | 0 | 0 | 1 | 0 | 0 | banded, zero radius → `0x69=4`, `0x6A=4` |
| 2 | 1 | 0 | 0 | 1 | **−1** | +1 | banded, shifted up → `0x69=5`, `0x6A=5` |
| 3 | 1 | 0 | 0 | 0 | — | — | unbanded → `0x69=0`, `0x6A=6` |
| 4 | 1 | 0 | 0 | 0 | — | — | unbanded → `0x69=0`, `0x6A=6` |

That is the observed `4/4 → 5/5 → 0/6 → 0/6`, reproduced from the bytes, and it settles what the
second rung actually does: **it is not a widening at all**. `[+4] = −1` makes the lower bound
`band − (−1)`, so rung 2 searches the single band *above* the player rather than a wider window
around them. The widening happens in one step, at rung 3, which drops banding entirely.

The wire agrees independently: bytes `+1` and `+2` are zero in all four entries, so the plan never
emits `0x67` or the country attribute `0x68` — and no 01.05 search this server has logged has ever
carried either. (1.0 does search on `0x67`: 967 of 2,815 captured searches carry it, see the
[port note](../research/notes/2026-12-24-message-port.md).) Two records taken by completely different means, agreeing field for field.

### Where the plan comes from — this server sends it

**The four entries are parsed out of the gamemode document this server serves.** Inside
`<GBrick_Matchmaking>` in `gamemode_wanted_2.xml` there is a `<SearchParams>` block, and it is the
rung plan verbatim:

```xml
<GBrick_Matchmaking … >
  <SearchParams>
    <step>
      <Language value="false"/>  <Region value="false"/>  <Level value="true"/>
      <LevelRangeMinus value="0"/>  <LevelRangePlus value="0"/>  <UseNat value="true"/>
    </step>
    <step>
      <Language value="false"/>  <Region value="false"/>  <Level value="true"/>
      <LevelRangeMinus value="-1"/>  <LevelRangePlus value="+1"/>  <UseNat value="true"/>
    </step>
    <step>
      <Language value="false"/>  <Region value="false"/>  <Level value="false"/>  <UseNat value="true"/>
    </step>
    <step>
      <Language value="false"/>  <Region value="false"/>  <Level value="false"/>  <UseNat value="true"/>
    </step>
  </SearchParams>
</GBrick_Matchmaking>
```

Four `<step>` elements; four entries; four searches. Each attribute is one field of the 12-byte
descriptor:

| XML attribute | Entry field | Effect on the rung's query |
|---|---|---|
| `UseNat` | byte `+0` | selects the `0x72` variant |
| `Language` | byte `+1` | emits `0x67`, the **PS3 system language id** (`1` English US, `2` French, …) — this is what `0x67` is |
| `Region` | byte `+2` | emits the country attribute `0x68` |
| `Level` | byte `+3` | true → banded with the two ranges; false → `0x69=0`, `0x6A=6` |
| `LevelRangeMinus` | word `+4` | lower bound is `band − this` |
| `LevelRangePlus` | word `+8` | upper bound is `band + this` |

Every served step sets `Language="false"` and `Region="false"`, which is exactly why no 01.05
search has ever carried `0x67` or `0x68`. 1.0 does not read these steps, and does send `0x67`.

**How it was found (2026-08-25).** A write breakpoint on the plan stopped in a routine holding
`GBrick_Matchmaking` on its stack, in a family of functions at `0x1713b10`–`0x1713f60` operating on a
12-byte vector at `object+0x20` and a 48-byte one at `object+0x2C` — the task's layout. `0x1713d64`
is the plan's *clear*: it reserves down and masks the packed word with `0xC000FFFF`, zeroing the
count. `0x1713dc8` is the *append*: it increments the count, writes the packed word back, computes
`data + count×12 − 12` and initialises the new element (including the `li r0,-1; stw r0,4(r9)` that
is step 2's `LevelRangeMinus`). The clear's only caller, `0x69117c`, sits inside an attribute parser
at `0x691114` that compares UTF-16 names via `0x39764` — and those names, read out of the binary at
`0x1CEF7D8`ff, are `SearchParams`, `step`, `Language`, `Region`, `Level`, `LevelRangeMinus`,
`LevelRangePlus`, `UseNat`, `value`.

**Verified end to end, not assumed.** The block survives into what the server sends: built
from the XML tree of 01.05 the way the server builds an archive at startup, `gamemode_wanted_2` decompresses to 9792
bytes — byte-for-byte its source document — with the `<SearchParams>` block and all four `<step>`
elements intact. [`game-data.md`](game-data.md), "Looking inside an archive", has a
command that shows the sizes. It is worth using rather than grepping: **archive blocks are compressed, so searching an
archive file for a string finds nothing whether the string is there or not.** All three archives this
project holds — the PS3 1.0 tree, the PS3 01.05 tree and the PC 1.05 `.cxb` — carry the
identical 9792-byte document, `SearchParams` included.

**The disc build cannot read any of this.** The strings `SearchParams`, `LevelRangeMinus` and
`UseNat` appear nowhere in the disc executable, in any encoding — only in 01.05. So the disc client
has no parser for the block, its plan stays empty, and it falls through to the compiled-in counter
ladder. That is the whole of the "two clients, two ladders" difference: not a changed table, but a
parser the update added. The 1.0 archive carries the block regardless, and the 1.0 client ignores it.

**Only `gamemode_wanted_2.xml` carries a `SearchParams` block** — in both PS3 trees (and it is the
same document in the PC archive), which
were decoded from captured retail archives, so this is Ubisoft's own authoring. All nine gamemode
documents carry a `<GBrick_Matchmaking>` element; **eight of the nine are self-closing** and only
`wanted_2`'s has children.

That is enough, because the parser is gated on the element name and the plan is a single object. At
`0x691114` the routine compares the node against `"SearchParams"` (`0x691138`) and returns at once if
it does not match, then checks for children and returns if there are none. Only past both does it
fetch the matchmaking object (`0x13cc50`), **clear** the plan (`0x69117c`), and parse the steps in.
So a mode without the block does not touch the plan — and the plan is one vector on the coordinator's
single matchmaking task, not a per-mode object. **One block sets one global ladder for every mode**,
which is what the console shows: the same four rungs whichever mode the player picked. Were it
per-mode, the other eight would run the compiled-in fallback ladder instead — six rungs, a different
band sequence — and that has never been observed.

A consequence for anyone editing the archive: because each block *clears* before it fills, adding a
second `SearchParams` to another mode would not give that mode its own ladder. The last document
parsed would win, globally. *(Inferred from the clear's placement, not observed.)*

**This is a lever this server holds**, and the levers are direct:

| To change | Edit |
|---|---|
| how many searches a burst makes | the number of `<step>` elements |
| how quickly banding is dropped | move `Level="false"` to an earlier step |
| how wide a banded rung searches | `LevelRangeMinus` / `LevelRangePlus` |
| whether country or language filter at all | `Region` / `Language` |

For a sparse server the interesting edit is the first two: fewer steps means a shorter burst before
the client hosts, and dropping `Level` at step 1 means the very first search is unbanded. Neither has
been tried; both are one archive rebuild away.

**Corrections this overturns.** Two statements elsewhere in this project were wrong and are now
fixed: that "no served value reaches the plan", and that "the ladder's shape is not a lever this
server holds". The scan that produced the first of those searched the archives for *ladder-shaped
numbers* and for a compiled-in table, and never looked for an XML element — and a follow-up grep that
would have caught it failed silently because these archive files are CRLF and `grep` treated them as
binary without `-a`.

*Two dead ends recorded so nobody follows them again.* The constructor writes a 12-byte literal
`{1,1,1,1,0,0}` to `task+0x318` (`0x15d460`), which read as a rung descriptor looks exactly like a
first rung; it is not what gets copied in, since entry 1 is `01 00 00 01 …`. And the entries are not
compiled-in data anywhere: the 48 bytes, their first 24, and entry 2 alone appear in neither
executable and in none of the installed game files. They are built at runtime, from the XML above.

**The *band table* is compiled in, though — a different thing from the ladder.** Where the ladder
says how far to widen, this table says what a "band" *is*. The player's band comes from thresholds
at `0x2132DBC` (01.05; the disc build's is `0x20d1520`, as §3 cites) — initialised data holding `0–5, 6–10, 11–20, 21–40, 41–50, 51–1000`, six
bands numbered 0–5, which is why the unbanded rung's upper bound of 6 is a one-past sentinel.
`globalparams.xml`'s `PlayerLevel_Step1..4` (5/10/20/50) look like those boundaries, and this
document previously listed the resemblance as an open question. **It is answered, and the answer is
no** — see [`game-data.md`](game-data.md), "The archive and matchmaking". The table is compile-time,
reached through an anchor rather than a direct reference (which is why cross-referencing it finds
nothing), and of the 102 callers of the `GameParameters` getter exactly one reads the milestone
fields, purely to fire level-up notifications. A server serving different steps cannot move a band
boundary.

**The archive can still move a player between bands, by a different route.** The band is computed
from the player's *level*, and the level comes from the XP curve in `levelxpmanager` via
`GetLevelFromXP`. Serving a different curve changes what level a given XP maps to, and therefore
which band that player advertises. That is the real matchmaking-relevant knob, and
[`game-data.md`](game-data.md) documents how it degrades if the curve is malformed.

**When the plan is non-empty it replaces the counter entirely.** The issue routine checks the count
(`0x15ea1c`–`0x15ea34`); if non-zero it bypasses the inline criteria construction and calls the
query builder `0x15dfe4`, which indexes the plan by the pass index at task `+0x160`
(`entry = [+0x20] + index × 12`, the multiply at `0x15e194`–`0x15e1a4`) and shapes that pass's level
criteria from the entry: byte `+3` chooses exact band or radius, words `+4`/`+8` are the down and up
radii (emitted as `0x69` at `0x15e27c` and `0x6A` at `0x15e298`), bytes `+1`/`+2` select alternate
band policies.

And the give-up block continues **only while the pass index is below `count − 1`**
(`0x1630c8`–`0x1630d8`). The index starts at −1 (`0x15f8b0`) and is pre-incremented per search, so a
burst runs **exactly as many searches as the plan has entries**. Four observed searches means a plan
of four entries — which is also what produces the observed band sequence `4/4 → 5/5 → 0/6 → 0/6`, a
shape the disc build's compiled table cannot make.

> **Decision 5 — how hard to widen the search?** **This server's, entirely.** The plan is built by
> parsing a `<SearchParams>` block out of the gamemode document this server sends; the rung count is
> the number of `<step>` elements in it. See "Where the plan comes from", earlier in this section.

### The counter ladder, which survives as a fallback

When the plan is empty, the older machinery runs: a counter initialised to 5 (`0x15f8c8`, task
`+0x110`), **decremented before each search** — so on this build it budgets **five** searches, at
counter values 4, 3, 2, 1, 0. The counter is decremented even when the plan governs; it simply is not
consulted.

> **Five here, six on the disc build — both are right, and the difference is where the decrement
> sits.** On 01.05 it is *inside* the criteria builder (`0x15e9f4`, and a second copy at `0x15f0d4`),
> so the first search already runs at 4 and the counter yields five passes. On the disc build
> [`matchmaking.md`](matchmaking.md) places it in the *response handler*, on an empty reply
> (`0x15cab0`/`0x15cac4`, reached from `0x15c94c`) — after a search rather than before one — so the
> first search runs at the initial 5 and the counter yields **six**, which is what captures of that
> build show. Wherever this document or `matchmaking.md` says "six rungs", it is describing the disc
> build's counter ladder; "five" is the 01.05 fallback, which never actually runs because the plan is
> never empty.

**The decrement exists in two places, and on this build only one of them runs.** The normal path
decrements at `0x15e9f4`. Ahead of it sit two byte flags (`0x15e9e0`, `0x15e9f0`) which are **lazy
initialisation** guards, not rung gates: when clear they divert to `0x15f0a0`/`0x15f0c0`, which
create the object the flag protects, set the flag, and carry a **second copy of the decrement** at
`0x15f0d4`. Observed on the console: `0x15e9f4` is **never reached**, and every rung passes through
`0x15f0d4`. Anyone setting a breakpoint on the ladder wants `0x15f0d4`, not the obvious one. Along that path two `communityinfo` fields gate
individual rungs, and they run **value 1 = run the rung, value 0 = skip it**:

| Field | Tested at | Rung |
|---|---|---|
| `LanguageActivate` | `0x15f348` | counter 4 |
| `RegionActivate` | `0x15f0e8` | counter 1 |

A zero falls into `0x15f358`, which decrements a second time and issues anyway — merging two rungs
into one. This server serves both as **1**, so neither skips anything. An earlier reading here had
these gates explaining the four-rung count; they do not, and they only act on this fallback path in
any case.

On the disc build, pass 5 down to 0 relaxed the criteria in this order — the level band widened by a
configured radius, then fully, and the country requirement dropped last:

| Pass | Level band | Country | `0x67` |
|---|---|---|---|
| 5, 4 | own band exactly (`0x14d590`) | yes | yes |
| 3 | own band ± radius (`0x14d7a0`) | yes | no |
| 2, 1 | full span 0–6 (`0x14d730`/`0x14d760`) | yes | no |
| 0 | full span | **no** | no |

**The rung advances on an empty reply, not a timer**, on both ladders. Exhaustion lands in
`0x163030` → `0x15d614`, §7. Both paths also require the search flavour at `+0x168` to be non-zero
(`0x163060`) — see §4, which is why a PLAYER MATCH queue never reaches a second rung at all.

## 6. Results, and the join attempts — "ATTEMPTING TO JOIN SESSION"

**Established.** This is the part that explains the screen everybody notices.

The completion driver `0x162f18` (01.05) holds the parsed results as **796-byte records** (`mulli
r4,r31,796` at `0x163004`), with an attempt stopwatch at task `+0xF8`. While that stopwatch is under
**`SearchExpirationTime`** (descriptor `+0x58`, read `0x162f94`), it feeds the next record to the
per-result processor `0x162404` — the join attempt.

The chooser `0x1649a4` decides which record is next:

- skips the client's own session (`0x164ad4`)
- skips the one that just failed (`0x164ae4`–`0x164aec`)
- skips everything on a blacklist array at task `+0x178` (`0x164af0`–`0x164b34`)
- **stops once the number tried reaches `MaxSessionToTry`** (descriptor `+0x54`, `lhz` `0x164a94`,
  compare `0x164a98`; compiled default 5 at `0x164a84`)

On exhaustion or expiry it falls to `0x163030`, which re-issues the search (another rung) or — the
ladder spent — tail-calls **`0x15d614`, the create-own-session builder** (`b` at `0x1630c4`). The
create outcome is read off the code; the reissue branch inside `0x163030` was not walked, and rests
on the four rungs observed per burst on this build.

**With an empty result list none of this runs**: the driver's first comparison, result index 0
against count 0 (`0x162f44`–`0x162f50`), fails immediately. That is the whole explanation for the
half-second screen — see [Why the screen is short here](#why-the-screen-is-short-here).

> **Decision 6 — which session to try, and when to give up?** The client's, governed by four numbers
> **this server serves**: `SearchExpirationTime`, `MaxSessionToTry`, `BlacklistSessionSize`, and the
> blacklist durations.

**A dead session is therefore expensive**, and the server is the only party that can keep them out
of the list. Every candidate whose host no longer exists costs the joiner one of its five attempts
and up to ten seconds of probing before the blacklist takes it — the fixture of invented sessions in
Appendix F demonstrates the arithmetic deliberately, and five phantoms mean a real player is never
reached. That used to happen by accident, not only by fixture: a host whose client crashed or
restarted sent no `AbandonSession`, nothing ever removed the session, and each such loss leaked one
permanent phantom into every later search (observed 2026-08-25, a restarted host's session served to
the next PLAY NOW). Closed by the reaper: a player who is silent for 60 s (against a
10 s keepalive) counts as gone. A session they hosted is no longer found from then on, so a phantom
outlives its host by about a minute —
see [services.md](services.md)'s "Reaping" section and [transport.md](transport.md)'s "How a
connection ends".

### What a candidate record is, and how far the join can be read

**Established.** A candidate is **not a flat struct**. `0x162404` loads a vtable from the record's
`+0x00` and calls the method at vtable `+0x10` to obtain an attribute iterator
(`0x162410`–`0x16243c`), so the attributes — mode `0x6C`, map `0x65`, the slot counts — are read
through that iterator rather than at fixed offsets. Two scalar fields are at fixed offsets and are
the ones the filters use: **`+0x08` the session id** and **`+0x14` the ping** compared against
`PingLimit` (`communityinfo+0x12`, read at `0x164a50` as `lhz r23,18(r3)` — Appendix B lists the same field in decimal as `+18`).

**The blacklist** is an array at task `+0x178` with its packed count at `+0x180` (`ld` then
`rldicl …,48,50` at `0x164af8`–`0x164b04`), **48-byte entries**, each keyed at entry `+0x24` and
compared against the candidate's session id at record `+0x08` (`0x164b38`). A hit counter sits at
task `+0x1B0`.

**Ordering.** In the pre-session path there is no re-sort: the driver walks the vector at task
`+0x54` by the index at task `+0xEC` and attempts the first record that passes every filter, so
**the order the client tries candidates in is the order this server returned them**. The merge path
differs — see below.

> **A wrong reading, recorded so it is not acted on.** A static pass reported that attribute
> **`0x65` carries the host's station URLs** and that **`0x6C` is a station URL copied to coordinator
> `+0xB4`**, and concluded that this server's search reply must carry both as URL-bearing fields.
> **Both are false.** The handler that tests for 108 is at `0x162c20` and copies the returned
> session's **game mode** into coordinator `+0xB4` — the mode adoption described below. `0x162bcc`,
> cited as the `0x6C` handler, is simply the attribute-iterator call at vtable `+0x10`. Host
> addresses do not travel as attributes at all: they are the session's own URL list (`urls=2` in
> Appendix A's `CreateSession`), which is what this server already sends and what the observed joins
> used. Changing the reply to follow that advice would break a working path.

**Where the readable trail ends.** Having chosen a record, `0x162404` adopts its mode into
coordinator `+0xB4`, extracts the host's station URLs (`0x162ac0`, `0x162ae0`) and advances the
coordinator to a connect state. What happens next is a Quazal secure connection to those URLs — peer
to peer, so **this server never sees it**, and no amount of server-side logging will. Reading it
needs a capture between two consoles. That is the boundary of PN-6.

**The chooser and the merge scorer are two different functions**, and it is easy to conflate them
because they sit next to each other. Resolved 2026-08-25:

- The **chooser** is the function whose entry is **`0x1649a4`** — this document previously cited it
  as `0x1649a8`, which is one instruction past the entry and therefore has no callers at all, an
  easy way to conclude wrongly that it is unreachable. It is called from `0x168164` and `0x1686b8`,
  in the same routine that drives the join (`0x162f18` from `0x168090`, `0x1686a8`), which is what
  places it on the join path.
- The **merge scorer** is the separate function reached at `0x1643c8`, which carries the bonus for a
  country match (`0x16498c`) and for an `0x67` match (`0x164998`) and the sorted insert
  (`0x164940`) — already described in Appendix B as what `MergeSystem` 2 selects. Its tail sits
  immediately before the chooser's entry, four instructions earlier.

A second static pass reported the chooser itself as the merge selector; that was the conflation
above, and the caller check settles it.

### The mode is adopted, not checked

**Established.** The per-result processor walks the result's attributes and, on id 108 (`0x6C`),
takes the returned session's mode and **overwrites its own** at coordinator `+0xB4` — the very slot
the draw wrote — with **no comparison against the previous value** anywhere in the walk
(`0x162c28`–`0x162c3c` 01.05; `0x155604` disc). Id 101 (`0x65`, the map) is treated the same way
(`0x1554bc` disc, into `+0xBC`).

There is no mismatch assert either: the 01.05 build, which keeps assert strings the disc build
strips, has no string about a session-mode mismatch.

> **Decision 7 — may a player join a session running a different mode?** **The client would.** The
> mode lock exists *only* in the query, and therefore only in whatever the server chooses to return.
> This server requires `0x6C` to match exactly, following `ref/acb-rdv`.
> That is a **server policy decision**, not a client requirement.
>
> It is also the only place the decision can be made. `game.cross_mode_matchmaking` (off by default)
> widens it, and **only for a queue that has run past the first rung of its ladder** — the first
> search of every burst is answered exactly, so a mode a PLAYER MATCH player chose is not
> substituted, that menu making one search before it hosts. One exception: a player who backs out of
> PLAYER MATCH and queues again for the same mode within 30 seconds looks like PLAY NOW. The verdict
> latches for the session the burst goes on to create, so a PLAY NOW host's merge searches are widened
> too and two hosts who drew differently can find each other. This is shown by tests only, not with
> consoles.
>
> The asymmetry it rests on — several pre-session searches for PLAY NOW against one for PLAYER MATCH
> — **is explained**, in §4: the menu handler writes a search-flavour flag into its request, PLAY NOW
> a constant 1 and PLAYER MATCH `MergeSystem == 0`, and the give-up block re-searches only while that
> flag is non-zero. [`cross_mode.py`](../src/acb/game/cross_mode.py) carries the same account, and notes
> the consequence that matters: **the guarantee holds only while `MergeSystem` is served non-zero.**
> Serve 0 and a PLAYER MATCH queue would exhaust its ladder like PLAY NOW and have a chosen mode
> substituted — so if that value is ever changed, that file has to change with it.

## 7. Nothing found: hosting

**Established.** The create builder writes the session attribute list (ids 3, 4, `0x6C`, `0x6B`,
`0x72`, …) seen verbatim in this server's `CreateSession` log lines: capacity in the public pool,
the drawn mode, the player's band and country. The player is now a host of a one-player session, and
the lobby screen is the first that names a mode — the searching screen never does (observed on
video; which Flash state renders what is not determined — see "Why the screen is short here" for how
far that was taken) — which is why the mode *appears* to be
chosen at that moment rather than at the press.

## 8. Merging — how two lone hosts become one lobby

**Established.** In the coordinator's Update (`0x6a6584`–`0x6a66f4`, 01.05): a stopwatch at `+96`
runs against a deadline of *base + LCG jitter* (`0x6a65ec`–`0x6a6654`). On expiry (`0x698d58` at
`0x6a666c`), **if** the session is still short of the mode minimum (`0x5141f0` against the `+1328`
roster bitfield, `0x6a66ac`–`0x6a66c0`) **and** everyone present is the host's own party
(`0x6a66c4`), the client builds **`mergeSequence`** (`0x11f9b8`, gated on merge flags `+0x5470`/
`+0x5471` being clear, `0x11f9d8`–`0x11fa00`).

Merging means abandoning your own session and joining the other one. It is client-orchestrated from
calls this server already implements.

The timings come from the **`GBrick_Matchmaking`** block this server serves in every gamemode
document:

```
TimeBeforeMergingSession="20"  BaseTimeBetweenSearch="10"
PlayerDelayBetweenSearch="1"   RandomMaxTime="5"
```

**Observed end to end, 2026-08-25**, two consoles on Advanced Wanted, effectively simultaneous —
first searches 14 ms apart, session creations 15 ms apart:

```
01:32:24.974  .121 creates its own session   ┐ neither could see the other
01:32:24.989  .100 creates its own session   ┘ during the join window
01:32:45.340  .121 searches                    +20.4 s = TimeBeforeMergingSession + jitter
01:32:50.622  .100 gains a participant         .121's player joins .100's session
01:32:51.474  .121 ends its session            and abandons its own
```

Twenty-six seconds from two lone hosts to one shared lobby, with nothing deviating from what the
client asks for.

> **Decision 8 — should I give up my session and join yours?** The client's, from its own roster
> against the mode minimum, on a schedule **this server sets**.

*Inferred:* the exact mapping of the merge timer bases (`+68`/`+72`/`+80`) onto the three XML numbers
— from the observed 21.4 s / ~13 s fit, not from the parse site.

## 9. The lobby counter

**Established.** The client pushes `MATCHMAKING_STATE_UPDATE state|present|needed` to Flash
(emitter `0x26091c`–`0x2609d4` (01.05), command string file offset `0x1cacc28`), where `present`
comes from the session's `+1328` roster bitfield (`0x26094c`) and `needed` from a mode-descriptor
halfword read at `0x260964` with min/max clamping against those present. *Inferred:* that the
halfword is `MinPlayers` — the served value 6 matches the rendered denominator, but the read was
not tied back to the attribute parser. The rendered line is `present / max(minimum, present)`
(`0x257ab0`–`0x257bb8`, disc).

So "(6/6)" following "(7/7)" means a player **left** — it does not require the mode to have changed.

## Why the screen is short here

The three messages are compiled-in fallbacks in the 01.05 binary: "SEARCHING FOR SESSIONS" (file
offset `0x1d10f48`), "ATTEMPTING TO JOIN SESSION" (`0x1d10be8`), "EXPANDING SEARCH CRITERIA"
(`0x1d108f8`), gathered in a table at `0x1fa09c0`ff. ("SEARCHING FOR ABSTERGO AGENTS" is Oasis-only,
in neither build.)

**How one of the three gets on screen.** They are not picked by index out of a list. Each is an
Oasis string ID, and the localiser at `0xcc4a5c` dispatches on it — `0x00047F94` is "SEARCHING FOR
SESSIONS", `0x0004B182` is "ATTEMPTING TO JOIN SESSION", `0x0004BA5A` is "EXPANDING SEARCH
CRITERIA" (`0xcc4a74`–`0xcc4a94`). Each ID selects a 72-byte group of 18 language pointers
(`li r5,72` at `0xcc4b58`), and the current language index — the global behind the getter `0x10cfbdc`
— picks one pointer out of it (`0xcc4b68`–`0xcc4b7c`).

*A useful corroboration falls out of that table's layout.* Within a group, slot 0 is an untranslated
placeholder ("OASIS ID NOT SET"), slot 1 is English and slot 2 is French — which is the **PS3 system
language numbering**, independently matching what the `0x67` experiment proved from the wire.

What is still unknown is only which integer upstream chooses which ID, and that choice lives in the
UI layer rather than in anything this server sends.

All three are fed by **search results**. Against the retail service the cycle ran ~28 seconds;
against this server it ran ~600 ms. That difference was long suspected to mean a missing phase. It
does not:

- Across every log this project has kept, **4,154 searches came from a real console and 8 had any
  session in existence to return** — and none of those 8 was wrongly rejected.
- **Proven by experiment, 2026-08-25.** With the Go server answering each search with invented
  sessions (Appendix F), the same client on the same build cycled four
  rungs ~5.7 s apart and stayed pre-session for **22.7 seconds** before falling through — where every
  search before had been 165 ms apart, one round trip with nothing to try.

The remaining gap to retail's ~28 s is *inferred* to be probe timeout: invented hosts on an
unroutable range fail faster than real addresses.

## What this server actually controls

| Lever | Where | Effect |
|---|---|---|
| Which modes can be drawn | `gamemodemanagermulti.xml` mode list, `PlayNowMinimumLevel` | The pool decision 2 draws from |
| **`MergeSystem`** | `communityinfo.xml` | Whether lobbies merge at all, **and** whether a PLAYER MATCH queue searches once or exhausts its ladder (§4) |
| `PingLimit` | `communityinfo.xml` | Latency ceiling when choosing which returned session to attempt |
| `LevelIncrease`, `RegionActivate`, `LanguageActivate` | `communityinfo.xml` | **Inert on this build** — all three are read only by the fallback ladder, which the rung plan displaces. See Appendix B |
| `SearchStrategy` | `<GameMode>` attribute | Shifts the `queryMode` word the client sends |
| `SearchExpirationTime`, `MaxSessionToTry`, blacklist times | `<GameMode>` attributes | How long the join phase lasts and how many candidates it tries |
| `TimeBeforeMergingSession`, `BaseTimeBetweenSearch`, `PlayerDelayBetweenSearch`, `RandomMaxTime` | `GBrick_Matchmaking` | The merge cadence |
| **The whole expansion ladder** (01.05 only; 1.0's is compiled in, see the [call audit](../research/notes/2026-12-24-call-audit.md), point c) | `<SearchParams>` inside `GBrick_Matchmaking`, in `gamemode_wanted_2.xml` | One `<step>` per rung. Sets how many searches a burst makes, how wide each one's level window is, and whether country and language are filtered at all (§5). **The single largest lever here, and the last one found** |
| Which **band** a player searches in | `levelxpmanager.xml`, the XP-to-level curve | Not the band boundaries, which are compiled in — but the level a given XP maps to, and so the band that player advertises in `0x66`/`0x69`/`0x6A`. See [`game-data.md`](game-data.md) |
| Which sessions a search returns | [`matchmaking.py`](../src/acb/game/matchmaking.py) | The only lever that is code rather than content |

All of the archive values above are served **as Ubisoft authored them**; this server has not altered
any of them.

## Related flows, and how they differ

- **PLAYER MATCH** — the Flash command `PlayCustomGame`, builder `0x122940`, building
  `playCustomGameSequence` and the same `FindSessionRequest` PLAY NOW uses. The mode is **chosen by
  the player** (observed 2026-08-24), so its `0x6C` is a request rather than a blank being filled,
  and a server ignoring it would be overriding a choice. It searches **once** before hosting where
  PLAY NOW exhausts the ladder — that is the search flavour of §4, decided by `MergeSystem` rather
  than by the menu. On the wire the two remain indistinguishable: one search builder, byte-identical
  queries.
- **RANKED / WORLDWIDE / FRIENDS filters** on the leaderboards are unrelated to this flow; see
  [`leaderboards.md`](leaderboards.md).
- **Join Friend** — `joinContactSequence`, built by `0x116a10` (01.05), reached only from the
  `JoinFriendSession` command (dispatcher `0x42fc0c`, call `0x42fc50`), gated on its own field
  (`+144 == 4`). **Not part of PLAY NOW** — established from the dispatcher: the `PlayNow` command
  path never constructs `joinContactSequence`, and the search/join path does not consume the reply.
  The `RetrieveGameSessionFromContact` call that precedes a PLAY NOW search carried **zero names**
  in every capture, the RPCS3 friends roster being empty; that it belongs to the friends-list
  refresh (`updateFriendsSequence`, file offset `0x1ca3380`) is *inferred* — its call site was not
  pinned.
- **Private match** — session type 2, capacity in the private pool, never searched for; mode id 1 is
  the private-match identifier (`0x246464`, disc).
- **Other sequences** in the same family, none of which run in this flow (file offsets):
  `joinReservedSessionSequence` `0x1ca3548`, `transformSessionSequence` `0x1ca3648`,
  `startSessionSequence` `0x1ca36d0`, `createGroupSequence` builder `0x116714`.

## Appendix A — the wire, exactly

Everything the server sees during this flow. Types are Quazal's: a `qString` is a `u16` length
(including the terminator), the bytes, then a NUL; a list is a `u32` count followed by that many
elements; all integers are little-endian.

### SearchSessions — protocol `0x2A`, method 7

```
request
  u32   A            always 1
  u32   queryMode    3 or 4 on 01.05 (see §3); 1 or 2 on the disc build
  u32   count
  count × { u32 id, u32 value }        the criteria

response
  u32   count
  count × search result:
          u32   type identifier
          u32   session identifier
          u32   host principal
          u32   url count, then that many qStrings     the host's addresses
          u32   attribute count, then that many { u32 id, u32 value }
```

Note the attribute pair here is two plain `u32`s, not the variant form used elsewhere in this
protocol. There is no comparison operator, no range and no result limit anywhere in the request:
**the query is a flat list of equality pairs, so what "matches" means is the server's decision.**

### CreateSession — protocol `0x2A`, method 1

The attribute list a PLAY NOW client writes when it gives up and hosts, verbatim from a real session:

```
attr0x7=0   attr0x3=8   attr0x4=0    privacy flag, then capacity: 8 public, 0 private
attr0x6c=6  attr0x6b=1  attr0x6e=1   mode, unknown constant, session type (public)
attr0x67=1  attr0x70=4               language (1 = English US); downloadable content
attr0x65=2479111139                  map
attr0x66=4  attr0x68=17              level band, country index (17 = "us")
attr0x64=2885267121                  opaque, echoed back by the server
attr0x72=2  attr0x6f=0               probably the kind of NAT; 0x6f is set deeper, in Hermes
```

`AddParticipants` (8) and `RegisterURLs` (21) follow immediately — the host adding itself and
publishing the addresses peers will actually send to.

### The session attribute vocabulary used in this flow

| id | Name | What it is for |
|---|---|---|
| 3 / 4 | max public / private slots | Capacity. A private session puts all capacity in the private pool |
| 7 | privacy flag | 1 on a private session, 0 on any other, in every captured `CreateSession`. This table once said that there is no such flag ([port note](../research/notes/2026-12-24-message-port.md)) |
| 5 / 6 | current public / private slots | Occupancy, one per pool |
| `0x64` | opaque caller value | Chosen by whoever created the session; the server echoes it |
| `0x65` | map | Never a search criterion |
| `0x66` | level band | The session's own band |
| `0x67` | language | The PS3 system language id (`1` English US, `2` French, …). On every session; on a search only if that rung's `Language` is set, which no served rung does |
| `0x68` | country index | ISO-3166 index against the client's 111-entry table. Emitted on a search only if the rung's `Region` is set — likewise never, on this archive |
| `0x69` / `0x6A` | level band min / max | Search bounds only, never on a session |
| `0x6C` | game mode | See Appendix C |
| `0x6D` | max current slots | Search only: a ceiling on the target's occupancy |
| `0x6E` | session type | 0 ranked, 1 public, 2 private |
| `0x6B` | constant 1 | A compiled-in literal on both the session and the search, compared for equality. Nothing sets it; a client that omitted it would match nothing |
| `0x70` | downloadable content | What the player chose in the menu, 0 for none; 0 on the disc build, 4 in the logs of 01.05. Never relaxed. It does not tell the two builds apart. Echo it; see **PN-1** |
| `0x72` | 01.05 only, probably the kind of NAT | 2 on every query in the logs, 0, 1 or 2 on sessions, and not on the same scale. This server stores it and does not compare it |
| `0x6F` | session flags | A byte-wide flag word the host owns and republishes; never a search predicate |

### What this server returns

[`matchmaking.py`](../src/acb/game/matchmaking.py) applies:

1. a session is found only by a client of the same version of the game, only while it has a host who
   is there, and never by a player who is in it;
2. every property the search names must be **equal** to that of the session, `0x6C` (mode) and `0x6E`
   (type) among them. One the session does not carry is ignored rather than treated as a mismatch;
3. `0x6D` is a **ceiling on current occupancy**, counted in the pool the session's own type names —
   not a floor on free slots (reading it the other way once capped every session at two players);
4. a session with no room left in that pool never matches;
5. `0x69` and `0x6A` are **not** filtered on. What the client *sends* is no longer in doubt —
   they are the inclusive band window that rung asked for (§5) — but how a **server** was meant to
   compare them is still an inference. The obvious reading is that a session matches when its own
   `0x66` falls inside the window. This server does not enforce that, on purpose: with a handful of
   players, banding by skill would keep them apart for no benefit;
6. at most 100 are sent, the fullest first and then the oldest, because the client tries only the
   first few.

The mode lock in rule 2 follows `ref/acb-rdv` and is policy, not a client requirement — see
decision 7.

## Appendix B — `communityinfo`: the seven switches that shape matchmaking

This block was long recorded as having **no reader for any of its fields**. That was a search
failure. Every one of the seven is read, and five of them shape this flow.

The parser is `0x5f9314` (01.05), mapping the XML attribute names (adjacent UTF-16 strings from file
offset `0x1cd6e88`) onto a 24-byte singleton at `[0x23852b0]`, reached through the getter
`0x5c5d20`:

| Field | Offset | What it is for | Read at |
|---|---|---|---|
| `Version` | `+8` | not identified | — |
| **`MergeSystem`** | `+12` | Two jobs: it gates **merging** itself, and it sets **PLAYER MATCH's search flavour** (§4) | merge gate `0x6a6554`–`0x6a6560`; flavour `0x122d18` |
| `TrackingActivation` | `+16` | not identified | — |
| **`PingLimit`** | `+18` | A ceiling on latency when choosing which returned session to attempt | join chooser `0x164a50` |
| `LevelIncrease` | `+20` | The radius the **fallback** ladder widens the level band by — read at `0x15f428`/`0x15f464`, inside the inline criteria builder reached only when the rung plan is empty. **On this build the plan is never empty, so nothing reads it** | `0x15f428` |
| **`RegionActivate`** | `+21` | Gates a specific rung of the ladder | `0x15f0e8` (at counter 1) |
| **`LanguageActivate`** | `+22` | Gates another rung | `0x15f348` (at counter 4) |

Both archives this server catalogues carry `MergeSystem value="1"`, so on this server merging is on
and PLAYER MATCH searches once.

### `MergeSystem` is an enum, not a boolean

Any non-zero value enables merging (the gate at `0x6a6554` is a plain `cmpwi 0`), and any non-zero
value gives PLAYER MATCH its single-search flavour (§4 tests `== 0`). What the specific values select
is a **merge-direction policy** — which of two lobbies gives way when they combine:

| Value | What it selects |
|---|---|
| **1** (served here) | Full directional merging. The chooser keeps a candidate only when the local roster is no larger than the candidate's (`0x16475c` → `0x164960`–`0x164978`), and the execution stage applies a second, stricter comparison (`0x15b620`). Small lobbies abandon into big ones |
| **3** | The chooser's directional rule only; the execution-stage comparison is absent |
| **2** | No directional rule at all. Every candidate goes straight to scoring — a step table at task `+0x2C`, plus a bonus for a country match (`0x16498c`) and for an `0x67` match (`0x164998`), inserted sorted at `0x164940` |

The instructions are established; reading them as *directionality* is **inferred**.

**None of it touches level banding**, which is worth stating because that was the hope: the level
levers remain `LevelIncrease` and the rung plan (§5). And for a sparse server the enum makes no
practical difference — with two lone hosts the rosters are 1 against 1, so the directional rules pass
under every value, which is why the observed merge happened under 1. Value 2 would additionally
remove the asymmetry that stops two part-filled lobbies abandoning into each other, which invites
churn. **Keep serving 1** — *inferred from the comparisons, not stated by the code.*

## Appendix C — game mode identifiers

`AttrGameMode` **is** the `idGameMode` attribute of the `gamemode_*` document that defines the mode,
so the archive names every value. (The manager block's `Index` and `objID` are a different, unrelated
space; conflating them caused an earlier misreading.)

| `0x6C` | Engine name | Display name |
|---|---|---|
| 2 | `pacman` | |
| 3 | `teamwanted` | Alliance |
| 4 | `wanted_2` | |
| 5 | `vip` | |
| 6 | `assassinate` | |
| 7 | `teamvip` | |
| 8 | `advteamwanted` | Advanced Alliance |
| 12 | `catsmice` | Manhunt |
| 13 | `advwanted` | Advanced Wanted |

Display names are blank where nobody has read one off the screen; they are localised strings this
server never sees. **They do not track the engine names** — Manhunt is `catsmice`, Alliance is
`teamwanted`. Value **1** is not a mode: it is the private-match identifier the client branches on at
`0x246464` (disc). The draw at §2 rerolls whenever it lands on 5.

## Appendix D — the archive values that govern this flow

Served verbatim as Ubisoft authored them, from the `<GameMode>` element and the `GBrick_Matchmaking`
block of each `gamemode_*.xml`:

```xml
<GameMode Name="ADVALLIANCE" EngineName="advteamwanted" idGameMode="8"
          SessionType="0" MinPlayers="6" MaxPlayers="6" TopPlayers="6"
          SearchExpirationTime="10.0f" MaxSessionToTry="5"
          normalBlacklistedSessionTime="40" SearchStrategy="1" …>
  <GBrick_Matchmaking Start="GameModeInitialized" OnFinished="SessionReady"
      TimeBeforeMergingSession="20" BaseTimeBetweenSearch="10"
      PlayerDelayBetweenSearch="1" ResetTimerOnJoin="false"
      BaseTimeAddedOnJoin="2" AddPlayerDelayOnJoin="true" RandomMaxTime="5"
      WaitForSkinsToLoadMap="true" UseMatchMakingNatFilter="true"
      UseHUDCounterBehaviour="true"/>
```

Where they land in the mode descriptor, read by the attribute parser at `0x53e1ec`–`0x53e32c`
(01.05; `readIntAttr` `0x58e764`, `readBoolAttr` `0x58e510`, `readFloatAttr` `0x58e658`):

| Attribute | Descriptor offset | Default when absent |
|---|---|---|
| `MaxSessionToTry` | `+0x54` | 5 |
| `SearchExpirationTime` | `+0x58` | — |
| `SearchStrategy` | `+0x5C` | 0 (`sth r3,92(r26)` at `0x53e298`) |
| `BlacklistSessionSize` | `+0x5E` | 100 |
| fast / normal / long blacklist times | `+0x60` / `+0x62` / `+0x64` | — |
| `IdMetaSession` | `+0x6C` | — |

`MinPlayers` reaches the client too — it is the lobby counter's denominator (§9) — but its parse
site was not read; the descriptor halfword the counter consults (`+0x12`) is *inferred* to be it,
not established the way the rows above are.

`gamemode_vip.xml` omits `SearchStrategy`, so a vip queue would emit `queryMode` 1/2 rather than 3/4.
**Not determined** — no vip queue has been captured.

## Appendix E — the three observed timelines

**Empty server** (2026-08-24 23:37, one console, nothing to find):

```
23:37:42.221  search  queryMode=3  0x6C=6  matched=0   ┐ four rungs, 165 ms apart:
23:37:42.365  search  queryMode=3  0x6C=6  matched=0   │ one round trip each, no
23:37:42.530  search  queryMode=3  0x6C=6  matched=0   │ attempt machinery running
23:37:42.697  search  queryMode=3  0x6C=6  matched=0   ┘
23:37:42.833  CreateSession                              600 ms after the first query
23:38:04.198  search  queryMode=4                        +21.4 s: the merge stopwatch
```

**Populated pool** (2026-08-25 01:10, invented sessions, same client and build):

```
01:10:14.848  search  queryMode=3  matched=100  ┐ four rungs, ~5.7 s apart: the gaps
01:10:20.530  search  queryMode=3  matched=100  │ are join attempts against dead hosts
01:10:26.161  search  queryMode=3  matched=100  │
01:10:31.912  search  queryMode=3  matched=100  ┘
01:10:37.548  CreateSession                       22.7 s after the first query
```

**A merge** (2026-08-25 01:32, two consoles, Advanced Wanted, pressed together):

```
01:32:24.974  .121 CreateSession   ┐ 15 ms apart — neither saw the other
01:32:24.989  .100 CreateSession   ┘ during the join window
01:32:45.340  .121 search            +20.4 s = TimeBeforeMergingSession + jitter
01:32:50.622  .100 AddParticipants   .121's player joins .100's session
01:32:51.474  .121 AbandonSession    and abandons its own
```

## Appendix F — reproducing this

### Starting from nothing

To watch this flow yourself you need a dumped copy of the game with **update 01.05** installed,
either a PS3 or RPCS3 to run it on, this server running, and somewhere to read what happens. In
short:

1. **Run the server**, as [`running.md`](running.md) says. It knows 1.0 and 01.05. What follows about
   01.05 was observed with the Go server.
2. **Point the console at it.** The client is told where to connect during boot; that path is
   [`bootstrap.md`](bootstrap.md), and account setup is [`accounts.md`](accounts.md).
3. **Watch the log.** `.venv\Scripts\python -m acb logs --follow` shows the events of the run, and
   [`logging.md`](logging.md) lists them. A session a host makes is `session.created`. A search is
   `session.searched`, with the mode and how many sessions were found. It is a DEBUG event, so set
   `matchmaking = "DEBUG"` under `[logging.file]` before the server starts. With
   `server.traffic_log = true`, `python -m acb decode` shows the bytes of each call, whose properties
   Appendix A lists. A burst of four searches milliseconds apart (01.05), followed by a
   `session.created`, is one complete PLAY NOW that found nothing.
4. **Read the archive if a value surprises you**, as [`game-data.md`](game-data.md) says under "Looking
   inside an archive". Do not grep the files: the blocks are compressed, and a plaintext search finds
   nothing whether the string is there or not.

Two consoles are needed for anything involving a real join or a merge; with the Go server, one
console plus the fixture below covered everything else.

### The invented-sessions fixture

The middle timeline comes from a fixture that only the Go server had: every search was answered with
a set number of invented sessions built to match what it asked for. They could not be joined — the
hosts did not exist — which is exactly what made each attempt fail and the cycle run. The Python server
has none. `python -m acb simulate --players 2` makes sessions, with `--game 1.05` those of 01.05, but
between its own players.

**The invented sessions were served ahead of the real ones**, which was deliberate: the client's
attempt machinery is what the fixture existed to exercise. That made the count load-bearing. The
client attempts only `MaxSessionToTry` candidates — **five**, in the served archive — so:

| Invented sessions | What the client sees |
|---|---|
| 4 | four phantoms, then exactly one attempt left for a real session |
| 5 or more | five phantoms; **a real player is never reached** |
| none | real sessions only |

To watch a merge: two consoles on the **same** mode (re-enter until the draws agree), pressed within
about a second of each other so neither sees the other's session, then left alone for ~30 seconds.
The merge timeline in Appendix E was recorded with the fixture at 4; the real session was the fifth
candidate, and the merge found it.

## Appendix G — reading this flow live in RPCS3

Everything in §4 and §5 turns on values that only exist at runtime, and two conclusions in this
document's history were wrong because an address was computed rather than observed. This is how to
observe them.

RPCS3's debugger takes **execution breakpoints** on any mapped code address, and — in builds where
the feature is present and enabled — **memory read/write breakpoints** on a data address. It shows one
PPU thread at a time; the matchmaking code runs on **TaskThread2**, so if `CIA` does not read the
address you set, you are looking at the wrong thread.

Four setup facts, each of which cost this project a wasted run on 2026-08-25:

- **Memory breakpoints need an interpreter.** With `PPU Decoder: Recompiler (LLVM)` they silently do
  nothing — no error, no hit. Execution breakpoints still work under LLVM, which makes the failure
  look like "that code never runs". Set `PPU Decoder: Interpreter (static)`.
- **Memory breakpoints may need enabling separately** in the debugger before they arm at all.
- **Startup code cannot be caught in a normal boot.** The game `exitspawn`s from its launcher into
  `mp_scimitar_fin`, and breakpoints armed against the earlier program do not carry into the new one.
  Anything that runs during multiplayer init — the whole archive parse included — is already done by
  the time the front-end appears. To catch it, boot the multiplayer executable *directly*.
- **Boot the decrypted `.elf`, not the `.self`.** The 01.05 `.self` needs a klicensee from the
  launcher stub and fails with "Digital content could not be decrypted". The decrypted
  `mp_scimitar_fin.elf` beside it boots straight from **File → Boot SELF/ELF**. Pair that with
  Emulator → *uncheck* "Automatically start games after boot" so you are paused at the entry point
  with all of startup still ahead of you. Note that a raw-ELF boot may not resolve to the
  `BLUS30537` serial, in which case the **global** config applies rather than the per-game override —
  check the decoder actually in effect before trusting a memory breakpoint that does not fire.

| Break here | Then read | To get |
|---|---|---|
| `0x1248d8` | `r3` | the **coordinator** (also held in the global at `0x0236DF50`) |
| `0x15f0d4` | `r30` | the **task** — the same object as coordinator `+0xBF0`; there is only one |

With the task address in hand:

| Address | Field |
|---|---|
| task `+0x24` | the rung plan's packed word — **count in the high halfword**, capacity in the low, so `0x0004000A` is four entries with room for ten |
| task `+0x110` | the pass counter (5 at the first decrement, then 4, 3, …) |
| task `+0x168` | the **kind** of the current search: the flavour on the first (§4), then 1 for a re-issue or 2 for a refresh. Non-zero keeps the ladder running |
| task `+0x160` | the pass index, starting at −1 |

Both objects move on every boot, so start from the breakpoints rather than from last session's
numbers.

### Watching the ladder get built

This is the procedure that found the producer, and it is the one to repeat if the plan ever looks
wrong. It needs the direct-ELF boot described above.

1. **Execution breakpoint on `0x15d2ac`** — the task's constructor, the only one in the binary. On
   the hit, `r3` is the task **T** and `r31` is the coordinator (`T − 0xBF0`).
2. **Execution breakpoint on `0x15d598`** and continue. `reserve(10)` has now run, so `T+0x20` holds
   the entry buffer **P** and `T+0x24` reads `0000000A` — reserved, empty.
3. **Write breakpoints** on `T+0x20` (catches an 8-byte store of pointer and count together),
   `T+0x24` and **P**. Clear the execution breakpoints and run.
4. The first stop is in the plan's **clear**, `0x1713d64`, which masks the packed word with
   `0xC000FFFF`. Its caller is the `<SearchParams>` parser at `0x691114`; the appends that follow run
   through `0x1713dc8`, once per `<step>`.

To read the finished plan at any later moment, no breakpoints are needed at all: take
`C = [0x0236DF50]`, then `C+0xC14` is the packed count and `C+0xC10` points at the entries, 12 bytes
each.

**Guest memory for this title sits high** — observed coordinators have been `0x50A768E0`,
`0x50A71260`, `0x50A80690`, and the entry buffers `0x505640E0`, `0x506C9D20` — so an address
beginning `0x50…` is normal here and not a sign of a bad read. Every one of them moves on each boot;
always start from the global or a breakpoint, never from a previous session's number.

## What is not known

The largest question this document carried for weeks — what builds the expansion ladder — was
**closed on 2026-08-25**: it is the `<SearchParams>` block of the gamemode document this server
sends. §5, "Where the plan comes from", has it, and with it went the rung count, the band sequence,
the disc-versus-update difference, and the identity of `0x67`.

What is left is sorted by whether it can be answered at all: six numbered **stubs** — five still open, PN-2 since answered —
then two conclusions this document reaches by inference rather than by reading code, then one thing
that cannot be recovered from a client, and finally a table of what was answered and where — because
earlier revisions listed those as unknown and someone may remember them that way.

### Open questions

Each open question is a numbered stub so it can be cited from elsewhere and picked up cold. The
identifiers are stable: **PN-1** … **PN-6**. Every one states what is missing, what is already
established, why it is not simply looked up, how it would be attacked, and what closing it would buy
— so nobody re-derives the ground already covered, and nobody spends a day on something worth an
hour.

*Priority is about consequence for players or for this server, not about how interesting the question
is.* Five of the six are mechanism behind behaviour that is already fully characterised.

---

#### PN-1 — What writes `0x70`'s initial value · priority: low

**Answered since.** The mask is of downloadable content: coordinator `+0x548C` holds what is loaded,
and `+0x5490` what the player chose in the menu (`0x4d179c`). So the `4` is no constant of the build,
and a 01.05 player without such content should send 0. What follows is the entry as it was before.

**Missing.** The origin of the constant — no site anywhere writes the literal `4`.

**Established**, and the chain is now complete back to a named field. Attribute `0x70` is read from
`task+0x50` by the create writer (`0x15d880`) and the query builder (`0x15e2d4`). Search-init
`0x15f8b0` fills `task+0x50` from the request at `+0x58` (`0x15f964`/`0x15f96c`). The
`FindSessionRequest` builder writes request `+0x58` (`0x124cb0`) from a value it loaded at
`0x124b08` — **`lwz r21,21648(r31)`, the coordinator's `+0x5490`**. That is the master field:
zero-initialised in the coordinator's constructor (`0x115708`, alongside `+0x548C`), with a setter
`0x102db8` (`stw r4,21648(r3); blr`) and getter `0x102dc0`.

The setter has **five callers**: `0x407814` writes literal `0`, `0x407824` writes literal `1`,
`0x407838` and `0x4d1824` forward a value from elsewhere, and `0x20a77c` **copies it in from another
object's `+0x64`** — a session-config object reached from the global `[0x2371D14]`. So on 01.05 the
`4` arrives by propagation from that config object, and its ultimate origin was not located.

**It is a selected bit, not a constant — established 2026-08-25.** The fifth writer, `0x407838`,
forwards a value produced by a **bit-scan loop** at `0x407778`–`0x4077c4`: `r11` starts at 1 and
doubles (`slwi r11,r11,1`), and the loop stops at the first bit that is **set in the mask at
coordinator `+0x548C`** (`lwz r10,21644(r3)`) and **not set in a reference mask** read at another
object's `+0x660`. That bit is then written to coordinator `+0x5490`. So attribute `0x70` carries a
**single bit out of a bitmask**, and the observed value **4 is bit 2** — which is why it is a small
power of two, why it never varies with mode or session, and why the disc build (with different mask
contents) yields a different value. `+0x548C` is zero-initialised beside `+0x5490` in the coordinator
constructor (`0x115704`/`0x115708`), consistent with a mask.

**Why the rest is hard.** What the two masks *mean* — what populates coordinator `+0x548C`, and what
the reference at `+0x660` excludes — is not established, and no literal `4` exists anywhere.

**Refuted: it is not archive data.**

A second pass proposed that the
`4` is archive data, on the grounds that the value differs by build and no code writes the literal.
The archives settle it — the 1.0 and 01.05 trees are **identical except for one file**,
`gamemodemanagermulti.xml` (4 unlock conditions against 9), and it contains no scalar that could be
`0` on one build and `4` on the other. That pass also argued the field is zero-constructed at
`0x323448`; that instruction is `stwu r9,100(r29)`, a pointer-walking store of an unestablished
`r9`, not a zero-init, and several other stores to `+100` exist in the same region. The hypothesis
had a further internal problem: if nothing writes `+0x64`, archive data cannot reach it either.

**How to attack it.** A write breakpoint on **coordinator `+0x5490`** during startup — a far better
target than the old suggestion of `task+0x50`, since this is the field everything else copies from.

**What closing it bought.** `0x70` does not keep a disc-build client and an 01.05 client apart. The
server does, by the settings archive that each asked for. A console that asks for none counts as the version
that its player had last since the server started.

#### PN-2 — Whether the menus re-issue `PlayNow` mid-cycle · priority: **answered empirically**

**Answer: no — not once in 254 bursts.** This needed no reverse engineering, because this server
already logs the drawn game mode on **every** search. Grouping the 1,024 searches that carry both a
principal and a mode — a subset of the 4,154 counted in §6, which spans logs written before the mode
was recorded on the search line — into bursts
by principal (splitting on a gap over 10 s or a change in the query-mode word, which distinguishes a
pre-session queue from an in-session merge search) gives 254 bursts of more than one rung, and **the
game mode changes within a burst exactly zero times**. Every apparent mid-burst change turns out to
sit across a query-mode flip from 4 to 3 — that is, a player leaving a session and starting a fresh
queue — or across a gap of more than ten seconds.

*A free corroboration came with it:* **244 of those 254 bursts are exactly four rungs long**, which
is the four `<step>` elements of the served `<SearchParams>` block counted from the server side,
entirely independently of the binary and the memory reads that established them in §5.

**The caveat.** This is an absence over 254 observations, not a reading of the menu code, and the
longest bursts here are four or five rungs. A genuinely long cycle against a populated server has
never been observed, so a redraw during one cannot be ruled out — only shown not to happen in the
regime this project has seen. Re-run the same grouping if logs from a busy server ever exist.

#### PN-3 — Which integer selects which of the three status messages · priority: cosmetic

**Missing.** What populates the string ID upstream.

**Established.** The localiser `0xcc4a5c` dispatches on an Oasis string ID in `r4` — `0x00047F94`
"SEARCHING FOR SESSIONS", `0x0004B182` "ATTEMPTING TO JOIN SESSION", `0x0004BA5A` "EXPANDING SEARCH
CRITERIA" — selecting a 72-byte group of 18 language pointers indexed by the current language
(getter `0x10cfbdc`). It is wrapped by `0xcc4d3c` (118 call sites); the two matchmaking callers,
`0x16eed0` and `0x16f00c`, **fetch the ID from a registry object** (`0x16ed98`, ID at object `+0x08`,
keyed at `+0x0C`). The three IDs appear **nowhere else in either executable** — not as data, not as
code immediates — so the value genuinely originates outside the binary. The UI state cell
`[0x23B4748]` is referenced only at `0x3255d8` and `0x62961c`, both menu controllers, never from
matchmaking.

**Why it is hard.** Confirmed unanswerable from these binaries: whatever fills that registry is
UI-side.

**How to attack it.** Break on `0xcc4a5c`, read `r4` while driving the queue through its states.

**What closing it buys.** Nothing operational. It affects no data this server sends.

#### PN-4 — What the `MetaJoinSessionRequest` path does · priority: speculative

**Missing.** The protocol and method it finally emits — and, on the evidence below, **not
recoverable statically**.

`0x580050` has since been walked to its end. It builds a 36-byte request object, registers a
completion-callback node (`0x16eb484`, node vtable `0x1FDDE78`) and posts it, and **emits no protocol
or method literal anywhere** — no `SetProtocolID` call site lies in the `0x58xxxx`/`0x597xxx` region
at all. That is the same data-driven dispatch that defeats **PN-5**, so the ids are not present as
constants on this path either. *(Agent-reported; the walk itself was not re-verified here, but it is
consistent with the independently established fact that protocol ids in this client are not
literals.)*

**Established**, read statically 2026-08-25. The selector is the drawn mode's `SessionType` at
descriptor `+12`, tested at `0x124bbc` (§2). When it is 1, `0x124d3c` allocates a **72-byte** request
(`li r3,72` at `0x124d44`) — against `FindSessionRequest`'s 104 — named `MetaJoinSessionRequest`
(`0x1cb36a0`), **vtable `0x1FDCAC0`**. It stores a pointer to coordinator `+0xB4`, the drawn mode
template, at request `+0x44`, and submits through the **same** sequence-submit `0x70d944` as the
ordinary path.

Its execute is vtable `+0x08` → **`0x5975d4`** (the slot confirmed by finding `FindSessionRequest`'s
own execute `0x15f998` at the same slot of its vtable). That registers attributes 12 and 13 only,
calls **`0x580050`**, and advances the coordinator with argument **2** where `FindSessionRequest`
passes 1. `0x580050` builds the payload from the mode template, pulls the local principal
(`0x102bc8`), and fills a request object at `+0x34`–`+0x58`.

**The headline:** this path **bypasses the search task entirely** — no `FindSessionRequest`, no rung
plan, none of the `0x162xxx` join machinery. It is a direct meta-session join built from the mode's
template.

**Why it is hard.** Unreachable on this archive; every served mode is `SessionType="0"`. Reaching it
means serving `SessionType="1"`, and the path then wants `IdMetaSession` (descriptor `+0x6C`, always
`-1` here) to name a real meta-session.

**How to attack it.** Serve one mode with `SessionType="1"` on a throwaway archive and watch what the
client asks for first. Expect failure; the interest is in the shape of it.

**What closing it buys.** An entire alternate matchmaking path nobody has seen. Speculative, and the
only item here that requires changing what the server serves in order to answer it.

#### PN-5 — Which code issues `RetrieveGameSessionFromContact` · priority: low

**Missing.** The call site. Two independent passes have now failed to find it, and the second
established *why*.

**Established — the protocol id is not a constant anywhere.** `SetProtocolID` (`0x1451740` on 01.05,
the relink of the disc's `0x1413914`) has 43 call sites, and the wrapper `0x14458e4` that takes the
id as a parameter has 34; between them they cover
`0, 1, 3, 10, 11, 14, 20, 24, 25, 29, 31, 33, 35, 36, 39, 42, 83` and **never 114**. No `stb` of 114
into an object field exists. No `0x00000072` word followed by a code pointer exists anywhere in the
data segment. Yet this server logs dozens of these calls per session.

Three further negatives, all established:

- **The method name does not exist as a string in either build.** `RetrieveGameSessionFromContact`
  is absent from 01.05 and from the disc build alike, so the call is issued **purely by number** and
  there is no name-based route to it.
- The DDL proxy strings `ContactsExtensionsProtocolClient` (`0x1d910cb`) and
  `ContactsExtensionsProtocolDDL.h` (`0x1d9225a`) exist but have **zero code references and zero data
  pointers**, as does the operation name `GetContactsSessionList` (`0x1d80150`).
- The pointer slot `0x2126aec` is one entry of a **log/format-string pointer table**
  (`0x1d80210`, `…228`, `…248`, `0x1d802e0`), not a protocol descriptor.
- Every `li r4,114` in the binary is the **session attribute id `0x72`** being handed to the
  attribute registrar in matchmaking code, not a protocol id. All are red herrings.

> **A retracted lead, kept so it is not re-found and re-believed.** `li r0,114` / `stw r0,24(r29)` at
> `0x13f16cc` looks like a protocol-id write and was briefly documented as one. It is not.
> `stw <const>,24(rX)` occurs at hundreds of sites binary-wide, almost all with values 0 and 1, and
> the descriptor built there carries no method identifier — this call is method **3**, which does not
> appear in it. Treat `0x13f13b0` as unrelated.

**Why it is hard.** The id reaches the wire as runtime data, which is invisible to every static
cross-reference. **And it is not an 01.05 change:** the disc build's `SetProtocolID` (`0x1413914`)
has the same 17 ids and no 114 either, so there is no earlier build in which the call was made
conventionally and whose call site could be ported forward by signature.

**How to attack it.** From the transport: catch an outgoing packet whose RMC body carries protocol
`0x72` and walk back up the stack.

**What closing it buys.** Little. It is already ruled out of PLAY NOW's flow at the dispatcher level.

#### PN-6 — How the join actually works · priority: **highest**

**Missing.** Only the peer-to-peer exchange itself: what the joiner sends the host, what the host
replies, how a refusal differs from a timeout on the wire.

**Established.** Everything up to the packet, decoded 2026-08-25 — see §6. The completion driver
`0x162f18`, the per-result processor `0x162404`, candidate records of **796 bytes** at task `+0x54`
indexed by task `+0xEC`, the polymorphic attribute iterator at vtable `+0x10`, session id at record
`+0x08`, ping at `+0x14`, the 48-byte blacklist at task `+0x178`/`+0x180` keyed at entry `+0x24`, the
`MaxSessionToTry` stop, and the hand-off point where the station URLs are extracted and the
coordinator moves to a connect state.

**Why the rest is hard.** It is peer to peer. This server is not a party to it and cannot log it.

**How to attack it.** Two consoles and a packet capture between them, starting from the station URLs
this server hands out.

**What closing it buys.** Still the most of any item here: every join failure a player can hit lives
in that last gap. But the gap is now much smaller than it was — the selection, filtering, blacklist
and give-up machinery are all read.

### Established by inference, not by reading the code

These have answers this document commits to, and the reasoning is in the appendices. They are listed
so nobody mistakes an inference for a citation.

- The merge timer field mapping, inferred from observed timing rather than from the parser.
- That `MergeSystem` **1** is the right value for a sparse server. What 1, 2 and 3 select is
  established (Appendix B); that 1 is *preferable* is inferred from the roster comparisons involved.
  (A trail through a keyed table at coordinator `+0x17C` was followed and abandoned while chasing
  this: that table is the current sequence's step registry, drained by `0x11fb08` into the
  description stacks, and has nothing to do with the field.)

### Not answerable from the client

- What a server is *supposed* to do differently with the queryMode values. This server reads the word
  and ignores it; how Ubisoft's backend varied its matching by `SearchStrategy` (the 1/2 versus 3/4
  offset) cannot be recovered from a client that only sends it.

### Answered, and where the answer is

Kept as pointers because earlier revisions of this document listed them as unknown.

| Was open | Answer | Where |
|---|---|---|
| What fills the rung plan | In 01.05 the served `<SearchParams>` block; in 1.0 nothing does | §5 |
| Why 01.05 runs four rungs and the disc build six | Only 01.05 has the parser; the disc plan stays empty and falls back to the counter ladder | §5 |
| Why rung 2 searches a different band, not a wider one | `LevelRangeMinus="-1"` | §5 |
| `0x67` | The language filter; the value is the PS3 system language id | §5, Appendix A |
| `0x6B` | Not a mystery: a compiled-in literal 1 at both emit sites, an equality tag with nothing behind it | Appendix A |
| Which task instance is live | There is only one, at coordinator `+0xBF0`; the constructor has a single call site | §5 |

## How this was established, and what it replaced

This document is meant to stand alone: the wire formats, the vocabularies, the archive values and the
raw observations are all in the appendices above, so reviewing the flow needs nothing else.

For the reasoning behind it — including the readings that turned out wrong, which are instructive —
see [`findings-log.md`](findings-log.md) (search FIND MATCH, PLAY NOW, and the 2026-08-24/25
entries). [`matchmaking.md`](matchmaking.md) is the fuller client-behaviour reference and
[`services.md`](services.md) the protocol catalogue; neither is required to follow this one.

Three readings here replaced earlier ones that were wrong, and each is worth knowing as a caution:

- **The query-mode word.** Recorded as 1 and 2, a build/refresh marker. It is 3 and 4 on this build,
  it means session state, and the value is offset by an archive attribute this server chooses. Both
  the old reading and a rival implementation's were right for their own builds.
- **The UI strings.** Recorded as absent from the binary and therefore Oasis-only. True of the disc
  build; the 01.05 build carries all three as compiled-in fallbacks, which is how the state machine
  was found.
- **The in-session search bursts.** Recorded as a roster-threshold gate keeping a search alive. They
  are the merge system, timed by values in the settings archive.
- **The expansion ladder's origin.** Recorded — at length, and twice in this document's history — as
  compiled into the client, with "no served value reaches the plan" and "the ladder's shape is not a
  lever this server holds" stated as findings. Both were wrong. It is `<SearchParams>` in the
  gamemode document this server sends, and it is the largest lever described here. Two things caused
  the error and both are worth avoiding: the searches looked for ladder-shaped *numbers* and for a
  compiled-in table, never for an XML element; and a `grep` that would have caught it returned
  nothing because the archive documents are CRLF and `grep` treats them as binary without `-a`.
  **Always `grep -a` under `runtime/assets/gamesettings/`.**

A fourth caution has no address: for a long time the half-second searching screen was taken as
evidence that something here was unimplemented. It was evidence that 4,154 searches had found 8
sessions to return.
