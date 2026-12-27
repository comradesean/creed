# What the client does when it looks for a match

[`services.md`](services.md#discovery--getsession-and-searchsessions-implemented) has the wire shape
of `SearchSessions` and what this server does with it. This document is the other half: what the
*client* does around those calls — how it decides what to search for, how it widens a search that
finds nothing, and what it does with a session that comes back. It exists so that nobody has to
disassemble this path a second time.

**All addresses here are runtime addresses** (file offset + `0x10000`) in the **disc** build of
`mp_scimitar_fin.elf`, `APP_VER 01.00`, MD5 `eef169923c5734543d2efafe15a2084b`. The 01.05 update is a
genuine relink and **no address here carries over to it** — see
[`client-patches.md`](client-patches.md#2-decrypting-the-executables) for the signature method that
ports an address across the two builds. Where 01.05 behaves differently, that is called out in
"[Two clients, two ladders](#two-clients-two-ladders)".

Established from the binary unless a passage says otherwise. "Not determined" means it was looked
for and not found, and those are collected at the end rather than buried.

## The short version

Entering a public queue does this:

1. Draw one game mode at random from the modes the player's level makes eligible.
2. Search for a session running that mode, widening other criteria over six passes.
3. If nothing is found, create a session of your own running that mode.
4. Keep re-searching every ~12 s while the session is short of players.
5. If a search *does* return something, adopt that session's mode and map and join it.

Step 1 happens once per menu entry. Nothing in steps 2–4 ever revisits it. Step 5 is where the
client throws its own choice away, which is the least obvious thing in this document and the reason
the mode is a *request* rather than a requirement.

## Choosing the mode

The picker is the function at `0x11e054`–`0x11ea84`, identified by the `playNowSequence` string at
`0x1c5eb88` (referenced only by the `lis`/`addi` pair at `0x11e2f8`/`0x11e300`).

- `0x11e0cc` calls `0x5653e4` with the player's level. The loop at `0x565478`–`0x565520` keeps a
  mode descriptor only if the boolean at `+0x29` is clear **and** the descriptor's minimum level at
  `+0x30` is at or below the player's level (`0x5654b8`–`0x5654c0`). That `+0x30` is
  `PlayNowMinimumLevel`, delivered by the settings archive's `gamemodemanagermulti` block.
- `0x11e0d8`–`0x11e13c` draws `index = (state & 0x0FFFFFFF) % count` from a
  Numerical-Recipes LCG (`state = state*1664525 + 1013904223`, state at `0x23572c0+4`), reads the
  chosen entry's mode id from `+0x44`, and **rerolls while the id is 5**.
- `0x11e168` stores the result into the singleton at `0x230a850`, offset `+0xB4`, with a valid flag
  at `+0xB8`.

**Uniform random, one draw per menu entry, no server involvement.** It is not a rotation, not a
cycle, and not level-ordered. Backing out of the menu and re-entering is what draws a new one.

**The settings archive controls the candidate pool.** The modes listed in `gamemodemanagermulti.xml`
and their `PlayNowMinimumLevel` values are exactly the set the draw picks from, so what the server
serves decides what a player can be assigned. This is a property of the client, recorded because it
explains the draw — not a proposal to narrow the list, which would be an editorial decision about
what players are offered.

The map shown beside the mode is not chosen here — there is no second draw in this function. See
[open questions](#open-questions).

## Issuing the search

`GameSession.SearchSessions` is protocol `0x2A` method 7; request encoder `0x14a4f58`, response
dispatcher `0x14a3db0`. The attribute list is built by **one** function, `0x14cfb8`, which takes a
24-byte selection struct in `r4` and a pointer to the pass counter in `r5`.

Its three callers are two *phases* of a single search plus the retry path — **not** three menu
paths:

| Caller | Phase | What it does |
|---|---|---|
| `0x150f10` (in `0x150e24`) | initial build | Reads the task's own selection struct (task+68), passes the pass counter (task+96) and the query-mode word from task+100 |
| `0x14fa64` (in `0x14f6e4`) | refresh | Rescans the *previous* query's parameter list for ids 110, 108, 101, 112, 100 (`0x14f7bc`, `0x14f80c`, `0x14f854`, `0x14f8a0`, `0x14f914`), rebuilds the selection struct from what it already sent, and hardcodes query-mode 2 (`0x14f958`). Honours the cached-flag fast path at task+252+36 (`0x14f758`) |
| `0x15cac8` | retry | The expansion ladder; see below |

**Consequence: the query-mode header word and the presence of `0x6D` are phase markers, not menu
markers.** Both values appear inside a single menu entry's own burst. Anything reading them as a
distinction between menu entries is reading one queue's own progression.

**The word's values are 3 and 4, not 1 and 2, and it means session state.** Observed 2026-08-24 with
the server logging it for the first time — it had been read out of the request and discarded since
this protocol was implemented:

```
23:37:42  four queries   queryMode=3
23:37:42  session created
23:38:04  four queries   queryMode=4
```

**3 = the caller is not in a session yet; 4 = the caller already is.** PLAYER MATCH shows the same
transition, so it is session state and not a menu signature. An independent PC-facing implementation
of this protocol branches on exactly these two values with exactly this meaning, which agrees with
the observation.

The 1-and-2 reading above came from the constants at `0x14d130` and `0x14d4e8`/`0x14f958` in the
**disc** build. Those sites are real; what they write is evidently not the word that reaches this
header on the 01.05 client. Whether the two builds differ or the constants belong to a neighbouring
field is **not determined** — but no reasoning should rest on 1 and 2, because the wire says 3 and
4.

### The searching screen is driven by results, and ours had none

PLAY NOW's screen cycles SEARCHING FOR SESSIONS → ATTEMPTING TO JOIN SESSION → EXPANDING SEARCH
CRITERIA for around thirty seconds against the retail service and for about six hundred milliseconds
against this one. That difference was suspected for a long time to mean a phase was missing here.
It does not. Those states are fed by search **results**: the client walks the returned list one
candidate at a time, spends up to `SearchExpirationTime` on each, blacklists the failures and
re-searches, giving up after `MaxSessionToTry` — all values this server itself serves in the
gamemode documents. An empty list runs none of that machinery.

The numbers behind the suspicion: across every log this project has kept, **4,154 searches came from
a real console, and 8 of them had any session in existence to return**. Of those 8, none was
wrongly rejected — the filter has never dropped a session it should have matched. The pool was
simply empty.

**Confirmed by experiment, 2026-08-25.** With a test setting of the Go server that answered each
search with a hundred invented sessions, the same client on the same
build behaved as the retail recording does:

```
01:10:14.848  search, matched=100, queryMode=3   ┐  four rungs, ~5.7 s apart, staying
01:10:20.530  search, matched=100, queryMode=3   │  pre-session throughout, where every
01:10:26.161  search, matched=100, queryMode=3   │  search before this had been 165 ms
01:10:31.912  search, matched=100, queryMode=3   ┘  apart -- one round trip, nothing to try
01:10:37.548  creates its own session               22.7 s after the first search
01:10:59.913  merge search resumes                  +22.4 s = TimeBeforeMergingSession + jitter
```

Retail's cycle ran ~28 s where ours ran 22.7 s. The gap is the probe timeout: the invented hosts sit
on an unroutable private range and fail fast, where retail's candidates were real addresses that
take longer to give up on. *Inferred from the timing, not measured.*

**So the mode lock was never what kept this server's PLAY NOW short.** A populated pool produces the
retail behaviour with no change to what this server sends. What a sparse server needs is the merge
system below, not a relaxed filter.

### Two hosts become one lobby: the merge system, observed working

Joining and merging are different mechanisms and only the first is obvious. **Joining** happens
before a player has a session: the pre-session search returns somebody else's session and the client
attempts it. That window is narrow — a few seconds on an empty server — so two players pressing PLAY
NOW at once will both find nothing and both become hosts. **Merging** is what recovers from that.

The trigger is in the coordinator's Update (`0x6a6584`–`0x6a66f4`, 01.05): a stopwatch runs against
`TimeBeforeMergingSession` plus jitter, and on expiry, if the session is **still short of the mode's
minimum** and everyone in it is the host's own party, the client builds `mergeSequence`
(`0x11f9b8`) — abandoning its own session and joining the other. The timings come from the
`GBrick_Matchmaking` block this server serves in every gamemode document
(`TimeBeforeMergingSession="20" BaseTimeBetweenSearch="10" PlayerDelayBetweenSearch="1"
RandomMaxTime="5"`).

**Observed end to end on 2026-08-25**, two consoles on Advanced Wanted, pressed together:

```
01:32:24.974  .121 creates its own session   ┐ 15 ms apart -- neither could see
01:32:24.989  .100 creates its own session   ┘ the other during the join window
01:32:45.340  .121 searches                    +20.4 s = TimeBeforeMergingSession + jitter
01:32:50.622  .100 gains a participant         .121's player joins .100's session
01:32:51.474  .121 ends its session            and abandons its own
```

Twenty-six seconds from two lone hosts to one shared lobby, with nothing deviating from what the
client asks for. **This is the answer to a sparse population, and the game ships with it.** A server
with few players does not need a relaxed mode filter; it needs the merge system left alone and its
timings served intact.

### The criteria, field by field

The request is `u32 A, u32 queryMode, u32 count, count × {u32 id, u32 value}`. `A` is hardcoded to 1
(`0x13b6020`); `queryMode` is attribute 0, lifted into the header at `0x13b607c`, and the client
refuses to search while it is zero (`0x13b49b8`).

| id | What it is for | In the ladder |
|---|---|---|
| `0x6C` game mode | Which game type the player will be put in. Read fresh from selection struct `+0` at `0x14d140`, emitted at `0x14d158`. The query-mode-2 branch (`0x14d4b8`) jumps back into the same block at `0x14d528`→`0x14d13c`, so **every pass of both flavours emits it** | **never relaxed** |
| `0x6E` session type | Which pool the player is searching: ranked 0, public 1, private 2. From selection struct `+0xC` | never relaxed |
| `0x64` opaque caller value | Echoed by the server, unexamined. From selection struct `+0x10` | never relaxed |
| `0x6B` | Constant 1 (`0x14d174`–`0x14d18c`). Purpose unknown | never relaxed |
| `0x70` downloadable content | From selection struct `+0x14`. What the player chose in the menu (01.05, `0x4d179c`), 0 for none; observed 0 on 1.0, 4 on 01.05 | never relaxed |
| `0x6D` max current slots | A ceiling on how full the target may already be: the mode's capacity less the caller's own party size (`0x14d4f8`–`0x14d51c`). Read backwards once; see `services.md` | query-mode-2 (refresh) passes only |
| `0x68` country | ISO-3166 index, resolved against the 111-pointer table at `0x21aa12c` by the loop at `0x14d228`. Prefer countrymen | dropped at pass 0 (`pass > 0` gate at `0x14d1fc`) |
| `0x67` language | The language filter — the **PS3 system language id** (`0` Japanese, `1` English US, `2` French, …), confirmed by switching a console to French and watching it go 1 → 2. A rung emits it exactly when its `Language` attribute is set (`0x15e7bc`) | emitted only while pass > 3 (`0x14d288`→`0x14d68c`) |
| `0x69`/`0x6A` level band min/max | The skill window, as band indices rather than raw levels (band table at `0x20d1520`) | widened; see below |
| `0x65` map | **Never emitted.** The map is not a search criterion at all | — |

### The expansion ladder — what "EXPANDING SEARCH CRITERIA" does

The pass counter starts at **5**, set in the search object's constructor (`li r0,5; stw r0,176(r30)`
at `0x1422ac`/`0x1422b8`). On an **empty** reply the response handler at `0x15c94c` (result count 0,
tested at `0x15c96c`) reaches `0x15ca9c`, which decrements the counter at `+176`
(`0x15cab0`/`0x15cac4`) and calls the builder again. At zero it takes `0x15c990`→`0x14e204`, the
move-on path — which is where the client creates its own session.

**The rung advances on an empty reply, not on a timer.** The six queries of a burst land about
165 ms apart, one round trip each.

Disc build, pass 5 down to 0:

| Pass | Level band | Country `0x68` | `0x67` |
|---|---|---|---|
| 5, 4 | own band exactly (`0x14d590`) | yes | yes |
| 3 | own band ± the configured radius (`0x14d7a0`) | yes | no |
| 2, 1 | full span 0–6 (`0x14d730`/`0x14d760`) | yes | no |
| 0 | full span | **no** | no |

Passes 5/4 and 2/1 produce byte-identical queries, which is why a burst looks like pairs. Relaxed in
order: the `0x67` axis, then the level band, then country. **Never relaxed: game mode, session type,
`0x64`, `0x6B`, `0x6D`, `0x70`.**

**In 01.05 the rung shape is served. In 1.0 it is compiled in:** the table above is the disc build's own
ladder, and that program cannot read the block described next ([call audit](../research/notes/2026-12-24-call-audit.md), point c). In 01.05
the shape comes from the `<SearchParams>` block inside
`<GBrick_Matchmaking>` in `gamemode_wanted_2.xml` — one `<step>` element per rung, carrying
`Language`, `Region`, `Level`, `LevelRangeMinus`, `LevelRangePlus` and `UseNat`. The client parses
those into a vector of 12-byte descriptors and walks one per search. See
[`play-now-lifecycle.md`](play-now-lifecycle.md) §5, "Where the plan comes from".

*An earlier version of this passage said the shape was compiled in*, which is right for 1.0 — from the
constructor at
`0x16b0334`, which fills a config object (global `0x2321b40`, getter `0x5ae188`) with `li`
immediates: radius `+20` = 1, rung-enable bytes `+21` = `+22` = 1, `+16` = `0xFFFF`, `+18` = 400.
That object is real, but in 01.05 it feeds the **fallback** ladder the client uses only when the served
plan is empty, which on this server it never is. In 1.0 it is the only ladder.

The on-screen strings "EXPANDING SEARCH CRITERIA" and "SEARCHING FOR ABSTERGO AGENTS" are **not in
the binary** in any encoding (`strings -a -n 4`, ASCII and UTF-16BE, both cases). They are Oasis
localisation lines, unresolvable until the localisation-package work in
[`methodology.md`](methodology.md) §5 is done. The ladder above is the mechanism the first message
describes; the UI site that fires it was not located.

## What happens when results come back

This is the part that matters most for server design.

From the completion handler `0x15c94c`: status word 0 (`0x15c96c`) with the task's result pointer
non-null (`0x15c978`) reaches `0x15cad0`, which zeroes the result index (`stw r29,168(r31)`,
`0x15cadc`) and enters the driver `0x155894`. The driver compares the index at task+168 against the
parsed count at task+24+8 (`0x1558c4`–`0x1558d0`), computes `record = base + index*796` (796-byte
parsed result records, `0x15593c`–`0x155940`) and tail-calls the per-result processor `0x154e14`
(`0x15595c`). Running out of results falls into the same decrement-and-reissue ladder as an empty
reply (`0x1558d4`–`0x155964`→`0x1559c8`).

`0x154e14` walks each result's 32-byte attribute entries and, on two ids, **takes the returned
session's value and overwrites its own**:

- **id 101 (`0x65`, map)** — loop `0x154e64`–`0x154e9c`; `0x155404` extracts the value
  (`0x1397544` at `0x155474`) and stores it to singleton `+0xBC` (`stwu r0,188(r26)`, `0x1554bc`),
  with adjacent stores to `+0x3C`/`+0x40`.
- **id 108 (`0x6C`, mode)** — loop `0x154ed4`–`0x154f0c`; at `0x155604`–`0x155618`:

  ```
  155604: bl   0xfd574        ; r3 = the singleton at 0x230a850
  155608: addi r4,r3,180      ; &singleton+0xB4 -- the slot the random draw wrote
  15560c: addi r3,r29,8       ; &entry.value
  155618: bl   0x1397544      ; extract value -> singleton+0xB4
  15561c: b    0x154f10       ; on toward the join
  ```

**There is no `cmpw` between the returned value and the slot's previous contents anywhere in
`0x154e14`, `0x155404` or `0x1555a8`.** The client does not verify that a returned session is
running the mode it asked for. It discards its own draw, adopts the host's mode and map, and
proceeds to the join.

No mismatch assert exists either: the 01.05 build, which retains assert strings the disc build
strips, has no string about a session-mode mismatch (only `GameplayCoordinatorPlayMode_Invalid` and
the generic duplicated-object-type message, neither of which is about this).

That the adopted slot is authoritative rather than a display leftover is corroborated twice: the
on-screen mode line reads it (`0x246464`: `bl 0xfd574; lwz r0,180(r3)`, branching on mode id 1, the
private-match id, before calling the localised-string builder `0xc2a0d8`), and the
create-own-session path writes the same slot from its session record (`0x14e8a8`–`0x14e8b0`).

**So the mode in a search query is a request, not a requirement.** The exact match of the mode
(`0x6C`) is this server's own enforcement ([`matchmaking.py`](../src/acb/game/matchmaking.py)), inherited from `ref/acb-rdv`; the wire format has
no comparison operator and the client re-checks nothing.

## Keeping the search alive

Bursts repeat roughly every 12 s for as long as the player sits in the menu. The gate is `Update()`
at `0x68c554`–`0x68c7fc`: it compares elapsed time in ms (tick-divided at `0x68c700`) against a
per-task seconds field × 1000 (`0x68c710`–`0x68c718`), and re-arms only while the mode's minimum
player count (via `0x4fa7c0`, called at `0x68c740`) exceeds the players present (the session
object's `+1312` bitfield). It contains no reference to mode state — it is a roster-threshold gate,
not a query-mutation loop.

## The "(1/6)" counter

Rendered at `0x257ab0`–`0x257bb8`: **players present in the session being assembled**, over
`max(mode minimum, present)`. Present comes from the session object's `+1312` bitfield; the 6 is the
mode's minimum roster, the halfword at `+0x10` of the mode descriptor returned by `0x4fa7c0`. It
counts people, not search attempts. Also documented in
[`client-patches.md`](client-patches.md) §1.2.

## Telling the menu entries apart on the wire

Three of the four are distinguishable; the two public ones are not.

| Menu entry | Signature |
|---|---|
| PRIVATE MATCH | `CreateSession` with `0x6E=2`, privacy flag `0x7=1`, capacity in the **private** pool (`0x4=8`, `0x3=0`). Never preceded by a search; no captured query has ever asked for `0x6E=2`. Mode id 1 is the private-match id (`0x246464`), and every private `CreateSession` carries `attr0x6C=1` |
| RANKED MATCH | `0x6E=0` on both query and created session, with the public slot split (`0x7=0`, `0x3=8`, `0x4=0`) |
| PLAY NOW | `0x6E=1` |
| PLAYER MATCH | `0x6E=1` — **identical to PLAY NOW** |

The public pair was tested directly (2026-08-24, one console, back-to-back queues on the same mode).
Every PLAYER MATCH query matched PLAY NOW's refresh bursts field for field, and **the menu
transition produced no network event at all**: no `AbandonSession`, no new `CreateSession`, nothing
on any other protocol — 21 consecutive `SearchSessions` while the session created under PLAY NOW
stayed open. There is no boundary for a server to key on, let alone a field.

This matches the static picture, since there is one search builder and one create builder in the
binary, and the two non-retry callers are phases rather than menus.

**Consequence for server design:** a change to search behaviour cannot be scoped to one of the two
public queues and withheld from the other. The request carries the mode but never its *provenance* —
a mode the player chose and a mode the LCG drew are the same `0x6C` on the wire.

## Two clients, two ladders

Queries split into two families that never mix, and the split is by client build, not by menu.
**The server keeps them apart** by the version that the settings archive of each client tells. `0x70`
does not: it is the downloadable content that the player chose. 01.05 read 4 in the logs, but without
any such content it should send 0, as the disc build does (inferred from the program, not seen).
A console that registers and asks for no archive counts as the version that its player had last since the
server started. That is a rule of this server. By the program, a game started by an accepted invitation
does so; it was not seen.

`0x72` appears to be the kind of NAT (a hypothesis). A search sends 1 or 2 (`0x15e1b4`), while the sessions
in the logs had 0, 1 or 2 (`0x15da8c`), and the two are not on the same scale. The server stores it and
passes it on, but does not compare it, as that would hide lobbies.

| | 1.0 (disc) | 01.05 (update) |
|---|---|---|
| Country `0x68` | present, dropped at pass 0 | **never present** |
| `0x72` | absent | present, value 2 in the logs, never dropped. This server does not compare it |
| Rungs per burst | 6 | 4 |
| Level band sequence | own → own ± 1 → full → full | own (`4/4`) → **`5/5`** → full (`0/6`) → full |

**Both ladder rows are now explained, and the explanation is the same one.** The update added a
parser the disc build does not have: the strings `SearchParams`, `LevelRangeMinus` and `UseNat`
appear nowhere in the disc executable in any encoding. So 01.05 reads the `<SearchParams>` block out
of the settings archive and walks one rung per `<step>` — four of them — while the disc build cannot
read it, leaves its rung plan empty, and falls back to the compiled-in six-pass counter ladder. Each
build is served an archive of its own. Both have the block, and only the update can use it.

That also explains the band sequence. Step 2 carries `LevelRangeMinus="-1"` and
`LevelRangePlus="+1"`, so its bounds are `band − (−1)` and `band + 1`: the band *above*, exactly, not
a widening. The disc build's `own ± 1` is the counter ladder's own compiled radius, an unrelated
mechanism that happens to sit in the same position.

`CreateSession` on 01.05 still carries `attr0x68`.

## What this means for this server

- The exact match on the mode is a server-side policy decision, not a client requirement. The setting
  `game.cross_mode_matchmaking`, off by default, relaxes it from the second search of a queue on, which
  only PLAY NOW gets to ([`cross_mode.py`](../src/acb/game/cross_mode.py)). The joiner is built to adopt
  the host's mode and map. What it ultimately *loads* is not determined (see below), and the setting was
  not tried with the game.
- The candidate pool for the draw is whatever `gamemodemanagermulti.xml` lists that the player's
  level allows, so the served archive bounds which modes a player can be assigned. What belongs in
  that list is an editorial question about the service, not a matchmaking fix.
- `0x69`/`0x6A` are the searching player's **own** band, widened by the ladder — `services.md` records
  their matching semantics as unconfirmed, and this narrows it: the query is describing the searcher,
  so a server filtering on them would compare them against the session's own `AttrLevelBand`
  (`0x66`). This server does not filter on them today, and changing that is a behaviour change that
  has not been made or tested.

## Why PLAY NOW searches four times and PLAYER MATCH once

Both menus feed one search task whose pass counter is a constant 5. The difference is a
**search-flavour flag** the menu handler writes into its request at field `+0x60`: PLAY NOW writes a
constant 1, PLAYER MATCH writes `MergeSystem == 0`. The flag becomes task `+0x168`, and the give-up
block re-searches only while it is nonzero — flavour 0 hosts after one search with passes still
unspent.

`MergeSystem` is a field of `communityinfo.xml`, **served by this server**, and set to 1 in every
archive catalogued here. The full chain, with addresses, is in
[`play-now-lifecycle.md`](play-now-lifecycle.md) §4; the other six `communityinfo` fields and their
readers are in its Appendix B.

## Open questions

- **The singleton→query bridge.** The drawn mode lands at `0x230a850+0xB4`, but the query builder's
  caller `0x14fa64` takes its selection blob from a parameter entry keyed by id 100, and the task
  constructor at `0x150d74` reads its own copy from a *different* object — global pointer
  `0x230b9e0`, vtable slot `+140`, then `selectionObj+92` into task+68 (`0x150dd0`/`0x150dd8`). No
  static reader of `+0xB4` was found by pointer-pattern scan. The copy site between draw and query is
  untraced.
- ~~**Does PLAYER MATCH let the player pick the mode?**~~ **Established 2026-08-24: it does.** The
  operator chose the mode on that menu and the queue went out carrying it (`0x6C=4`, `wanted_2`,
  where the PLAY NOW queue minutes earlier had drawn `0x6C=6`). So a PLAYER MATCH mode is a player's
  request, and a server that ignored it would be overriding a choice rather than filling in a blank.
  That is the constraint any cross-mode matchmaking has to respect, and it is why the field's
  provenance not being on the wire (above) is a real obstacle rather than a technicality. The write
  side of `selectionObj+92` is still untraced; the behaviour no longer depends on finding it.
- **What the joiner actually loads.** The adopted mode reaches the display and the state machine, but
  the hop to the mode-descriptor lookup (`0x55e0c4`) at match start was not traced. Session content
  is plausibly host-fed over the duplicated-objects layer regardless — *inferred, not read*.
- **The map.** Displayed from an id at singleton `+0x194`, writer not located, never in a query. Two
  sessions created during one map's queue carried *different* `0x65` values, so the name `AttrMapID`
  is not yet earned. How host and joiner agree on a map is unknown.
- **`0x6B`** — a compiled-in literal 1 at both emit sites; there is nothing behind it to identify.
  An equality tag, never relaxed.
- **`0x70`** — `task+0x50`, copied from the session-config record and then propagated by adoption
  from any session joined. It is the downloadable content that the player chose in the menu
  (`0x4d179c`), 0 for none, and 4 in the logs of 01.05. It is a search criterion and is never relaxed,
  but it does not tell the two builds apart.
- (`0x67` is the language filter; see the attribute table above.)
- **`0x6F`** is *not* a client matchmaking field: the matchmaking attribute builders call
  `addAttribute` (`0x15bd208`) with ids {0,3,4,100,101,103,104,105,106,107,108,109,110,112} and never
  111, and no `li rX,111` exists in `0x14a000`–`0x15e000`. It is set deeper, consistent with
  `services.md`'s "a boolean owned by Hermes". Its observed 3/0/2 correlation with
  ranked/public/private on created sessions is real; its write site is unknown.
- **The pass counter's re-arm.** Every burst starts at 5 again, but the instruction that resets it
  was not pinned. Whether reflection can overwrite the matchmaking config object (`0x2321b40`) is
  likewise unknown.
- **The two UI strings' Oasis line IDs** — blocked on the localisation-package decode.

## Game mode identifiers

**`AttrGameMode` (`0x6C`) is the `idGameMode` attribute of the `gamemode_*` document that defines the
mode**, so the archive names every value — there is no need to wait for an observation to name one.

This was doubted at first, on the grounds that the archive had "its own unrelated numbering". That
was a conflation: the manager block's `Index` and `objID` fields are indeed a separate space, but
`idGameMode` is not. Four independent observations pin it, two from completed matches and two from
the client's own on-screen mode name during a queue that emitted the value.

| `0x6C` | Engine name | Display name | Confirmed by |
|---|---|---|---|
| 2 | `pacman` | | archive only |
| 3 | `teamwanted` | Alliance | completed match |
| 4 | `wanted_2` | | archive only |
| 5 | `vip` | | archive only |
| 6 | `assassinate` | | archive only |
| 7 | `teamvip` | | archive only |
| 8 | `advteamwanted` | Advanced Alliance | on-screen during a queue emitting 8 |
| 12 | `catsmice` | Manhunt | on-screen during two queues emitting 12 |
| 13 | `advwanted` | Advanced Wanted | completed match |

Display names are blank where nobody has yet read one off the screen — they are localised strings
this server never sees, so they cannot be derived from the archive the way the engine names can.
Note that the display names do not track the engine names: Manhunt is `catsmice`, and Alliance is
`teamwanted`.

Value **1** is not a mode in any archive. It is the private-match identifier the client branches on
at `0x246464`, and every private `CreateSession` carries it.

Both trees this server currently serves agree on every identifier they share (`3`, `4`, `5`, `13`).
A build numbering them differently would make this table wrong for that build; `sessionType` and the
raw hex are logged regardless.
