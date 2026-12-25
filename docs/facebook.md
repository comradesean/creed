# The Facebook link

Assassin's Creed Brotherhood could link a save file to a Facebook canvas app called *Project Legacy*.
This document records where that feature lives and what the server has to say to it. It is written so
the finding can be re-derived from the binary rather than taken on trust: every address below is a file
offset you can go and look at.

> **Read this first: title update 01.01 opens the feature, and sections 1 to 6 below are an autopsy of
> 01.00.**
>
> Installing 01.01 makes the menu entry **"Sync to AC: Project Legacy"** appear, and clicking it puts
> protocol `0x79` on the wire for the first time. The server now answers it —
> [`src/acb/services/project_legacy.py`](../src/acb/services/project_legacy.py), configured by the
> settings in §7. What is reported from a console below was seen with the Go server
> ([`internal/services/facebook.go`](../internal/services/facebook.go)); the Python server gives the same
> replies in tests, and no console has asked it yet.
>
> What this supersedes, precisely:
>
> - The old summary — "the feature is switched off by an instruction that has no inputs" and "no server
>   reply can turn it on" — is **true of 01.00 only**. In 01.01 the second predicate is a real accessor
>   at `0x20F5A0` (01.01 VA) reading a byte at `0x22900CB`, so the gate is data-dependent rather than
>   constant.
> - §5's title, "Why protocol `0x79` never appears on the wire", is **obsolete**. It does now.
> - §6's "the `/facebook on|off` switch is write-only, it cannot turn the feature on" is **false in
>   01.01**: that byte gained two readers and is what the gate consults.
> - §7's predicted call order was **wrong**, and its "anything we return is invention" understates the
>   mechanism — the replies drive save writes. Both are corrected in §7 below.
> - §8(a) "does a title update change the gate?" is **answered: yes**. §8(c) "does the game write the
>   rewards into the save itself?" is **answered: yes** — see §7.
> - §9, patching the gate, is **moot**. The title update opens it; nobody needs to patch a binary.
> - §2's "no title update is installed here" is stale. 01.01 is installed, and its decrypted
>   single-player executable is `dev_hdd0/game/BLUS30537/USRDIR/scimitar_final.elf`. Note that 01.01 is
>   genuinely relinked — there is no fixed offset from 01.00 — so the anchor is the string
>   `FacebookIsEnabled` (UTF-16BE), never an address carried over from below.
>
> Still correct throughout: the feature is game-side rather than overlay-side; `0x79` registers at
> connect whatever the gate says; there is no Facebook switch in the online config; the console never
> contacts Facebook; and a non-zero `sgid` is what moves the page off `FacebookNotLinked`.
>
> **One thing is not understood.** The static logic says the `facebook` option byte defaults to 0, yet
> the menu entry appears on a stock 01.01 boot. Either something sets that option, or the menu is gated
> on a different key. Not chased.

## 1. What the feature is, and where it is not

Four surfaces, all in the single-player game:

- a popup shortly after the game starts, offering to link,
- a prompt in Story mode (Triangle) that links Facebook to the current save,
- a Facebook page in the Animus manual, which is the one that does the network work,
- entries in the save/DNA menu.

It is **not** in the Uplay overlay and never was. An earlier conclusion in `findings-log.md` said the
overlay had no Facebook feature, which is true and was recorded under a heading that made it sound like
the whole answer. It was scoped to `UPlayBrowser.ppu.elf`. The feature is in `EBOOT.elf`, the
single-player executable, and it is there in full: a `FacebookManager` class compiled from
`.../scimitar/engine/onlineservices/facebook/facebookmanager.cpp`, an RMC proxy on protocol `0x79`, the
manual page, the menu keys, a `/facebook on|off` command-line switch, and a UI asset
`linktoFacebookapp_MapDesc` in `dataps3_extra.forge`.

It is also not in `mp_scimitar_fin.elf`. The multiplayer executable does not register `0x79`.

## 2. Which binary this is

```
games/AC Brotherhood [BLUS30537]/PS3_GAME/PARAM.SFO
    CATEGORY   DG        (disc game)
    APP_VER    01.00     <- the launch executable
    VERSION    01.01
    TITLE_ID   BLUS30537
```

**This matters more than anything else in the document.** Everything below describes `APP_VER 01.00`,
the executable pressed onto the disc. Brotherhood received title updates, and a title update ships a
replacement `EBOOT.BIN`. None is installed here:

```
dev_hdd0/game/BLUS30537/PARAM.SFO
    CATEGORY   GD        (game data, not a title update)
    VERSION    01.00
    ... and no EBOOT.BIN anywhere under it
```

That directory is game data we put there ourselves. RPCS3 boots an `EBOOT.BIN` from `dev_hdd0/game/<id>`
in preference to the disc when one exists, so **installing a real title update would replace the
executable this document analyses, and every address here would need re-checking.** Whether a later
patch enables the link is an open question and a cheap one to answer — see §8.

## 3. How to read this binary

Four facts that make cross-referencing work, each of which cost time to learn:

1. **VA = file offset + `0x10000`.** Both `LOAD` headers agree: file 0 → vaddr `0x10000`, file
   `0x1e70000` → `0x1e80000`.
2. **TOC base `r2` = `0x201F740`**, readable from any `.opd` descriptor. This build's `.opd` entries are
   `{u32 func, u32 toc}`.
3. **Scaleform key strings are UTF-16 big-endian**, 2-byte aligned. Searching UTF-16LE still *finds*
   them — shifted one byte — which yields odd addresses that never cross-reference. This trap has been
   hit three separate times on this project. Search BE.
4. **String references are plain `lis`/`addi` immediate pairs, not TOC loads.** So a symbolic scan of
   `.text` (file `0x200` … `0x1B78588`) resolves every string reference. `EBOOT.elf` is far more
   tractable than `mp_scimitar_fin.elf` for this reason.

## 4. The gate

The Flash UI asks the engine for a value called `FacebookIsEnabled`. The provider is at
**`0x1221070`–`0x1221130`**: it compares the requested key against its own literals and answers through
a `"%d"` formatter at `0x162D28C`, where `r5` carries the value.

```
1221070:  lis  r4,462             ; r4 = 0x1CE0B48 = UTF-16BE "FacebookIsEnabled"
1221074:  lwz  r3,0(r28)
1221078:  addi r4,r4,2888
122107c:  bl   0x15A5C48          ; wcscmp
1221084:  bne  cr7,0x12210B4      ; not this key -> try "FacebookIsOnline"
1221088:  bl   0x20EC60           ; predicate A
1221094:  bne  cr7,0x122111C      ;   A != 0 -> evaluate predicate B
1221098:  li   r5,0               ;   A == 0 -> answer 0
122109c:  lis  r4,462
12210a0:  clrldi r5,r5,63
12210a4:  addi r4,r4,2312         ; r4 = 0x1CE0908 = UTF-16BE "%d"
12210ac:  bl   0x162D28C          ; SetValue(view, "%d", r5)
   ...
122111c:  bl   0x498C0            ; predicate B
1221120:  li   r5,1
1221128:  cmpwi cr7,r3,0
122112c:  beq  cr7,0x122109C      ;   B == 0 -> answer 1
1221130:  b    0x1221098          ;   B != 0 -> answer 0
```

So `FacebookIsEnabled = A() && !B()`.

### Predicate A — `0x20EC60` — passes

It reads a flag word from `0x2290500` and returns true when bits `0x10`, `0x200`, `0x800` and `0x1000`
are all clear.

`0x2290500` is filled at boot by `0x220D64`, which opens the file named at `0x1C5B368` —
**`localization.lang`** — checks the magic `'LANG'` at `0x220F18`, and stores the following `u32` at
`0x220F70`. If the file is missing or the magic is wrong it falls through to `0x220DA4`, which sets
**every bit from 1 to 17** (`0x0003FFFE`) and thereby disables everything.

The shipped file is 14 bytes:

```
USRDIR/localization.lang
4c 41 4e 47 01 00 00 01 0e 00 00 01 0e 01
'L' 'A' 'N' 'G'  01  <-- 0x0000010E -->  <-- 0x0000010E -->  01
```

Flags = `0x0000010E`. All four tested bits are clear, so **A() returns true**. The same word is what
makes `IsUplayEnabled` (`0x20EC00`, consulted at `0x1282C30`) and `IsExclusiveContentEnabled`
(`0x21A904`, at `0x1282CDC`) return true, which is consistent with Uplay working. `localization.lang`
is not the problem, and editing it cannot become the solution.

### Predicate B — `0x498C0` — fails, always

```
000498c0  38 60 00 01     li  r3,1
000498c4  4e 80 00 20     blr
```

That is the whole function. It is a bare `return true` with no arguments, no loads, and no branches. It
is preceded by a `blr` at `0x498BC`, so it is a genuine function entry; it has 16 direct `bl` callers
and appears in roughly 170 vtable slots, which is the signature of **identical-code folding**: the
linker merged every trivial `return true` in the program onto one address.

Its *name* is therefore unrecoverable — the identity was destroyed at link time. Calling it `IsDemo` or
`IsFacebookDisabledForSku` would be a guess and this document does not make one. Its *behaviour* is not
in doubt. In the very same dispatcher, `IsDownloadableContentEnabled` (`0x1282D34`) calls the same
address and reports the result directly, i.e. "DLC enabled = 1".

### The consequence

`!B()` is always false, so:

> **`FacebookIsEnabled` is reported to the UI as `0` on every query, on every run, regardless of
> anything the server does.**

This is the only code reference to that key in the binary. `FacebookIsOnline` (handled at `0x12210B4`)
is a separate, later question — it calls `vtable[0x40]` on the singleton at `0x2294FDC` — but the UI
never reaches it, because the first answer is already 0.

## 5. Why protocol `0x79` never appeared on the wire, under 01.00

This explains an observation that predates the disassembly: `unimplemented=0` on every disconnect line
in every capture, while `0x78 UplayWin` arrives 73+ times from the same binary over the same connection.
The proxy is not missing. It is idle.

1. `FacebookManager` is constructed **unconditionally** when online services connect:
   `0x2EC2D4 → 0x1DFC40 → 0x1D777C`. That function `new`s a 76-byte object (`facebookmanager.cpp` line
   92 — this build's `operator new` takes `(size, __FILE__, __LINE__)`, which is a useful line-number
   oracle), binds it to the connection at `0x7373B8`, `new`s a 60-byte object at line 103, and registers
   it at `0x7410A8`, line 121. Protocol `0x79` is wired up and ready before any UI runs.
2. It is polled every frame from the online-managers update, `0x134E54 → 0x1D8934`. Its state machine
   (`0x1D7A84`) has states 0–4 and a 60-second timeout, and **does nothing at all in state 0**.
3. Exactly two functions move it out of state 0: `0x1D78E0` (→ state 4, the `GetACPL*` fetch) and
   `0x1D79B0` (→ state 2, taking a save-game label — this is `RegisterSaveGame`).
4. Those two have **two callers in the entire binary**, `0x9F2F64` and `0x9F2FE0`, both inside the
   Animus-manual Facebook page at `0x9F2F38`, which branches on `ld r0,16(this)` — the `u64 sgid`. Zero
   sgid → register; non-zero → fetch.
5. That page's render function `0xA04784` emits the three keys we can see in the string table:
   `FacebookServerUnavailable` (`0xA047C0`), `FacebookNotLinked` when `sgid == 0` (`0xA04838`), and
   `FacebookRefresh` on success (`0xA04AFC`).

The page is never opened, so the state machine stays in state 0, so no `0x79` request is ever built.

## 6. What was ruled out, and how

**Online configuration.** `EBOOT.elf` looks up exactly **two** configuration key names in the whole
binary: `SandboxUrlPS3` (file `29922056`, sitting beside `onlineconfigservice.ubi.com`, `"Name":"`,
`","Values":[` and `Client/OnlineConfig/JsonParser.cpp`) and `TrackingSandboxURLPS3` (file `29927952`).
There is no third key in ASCII, UTF-16LE or UTF-16BE, and no `uplay_*` or `Sandbox*` wide strings at all
— those live in `UPlayBrowser.ppu.elf`. `internal/onlineconfig/service.go` already sends both. **There
is no Facebook switch in the online config and nothing we could add would be read.**

**The `/facebook on|off` command-line switch.** Registered at `0x1513C` with its name string at
`0x1C49FF0`; the handler at `0x129BC` parses the literals `"on"`/`"off"` (`0x1C493C0`/`0x1C493C8`) and
stores a byte at `0x228FE4B`. A displacement scan of every `lbz`/`stb` in `.text` finds **the two stores
in that handler and no load anywhere**. The flag is write-only. It cannot turn the feature on.

**RPCS3.** Nothing in the path touches `cellSysutil`, save data or friends APIs before the gate. The
gate is two loads and a compare.

**A prerequisite call on another protocol.** The `0x79` proxy registers at connect, independent of any
Facebook UI state, and nothing on the wire is consulted before `FacebookIsEnabled` is answered.

## 7. The `0x79` protocol, for when it is needed

`Protocol.ACB_PROXY_GAME_PROFILE = 0x79`, implemented in
[`src/acb/services/project_legacy.py`](../src/acb/services/project_legacy.py). Method names from
`docs/ddl/EBOOT.ddl.md`; the wire layouts are in
[`protocol/reference.md`](protocol/reference.md), under `ACB_PROXY_GAME_PROFILE`.

Everything is flat: primitives go straight into the stream (`0x6E7F48`), a `qlist<T>` is a `u32` count
then that many elements with **no per-element header** (`0x15E6060`), and a DDL structure is just its
fields (`ContractType` at `0x603C4` writes two `u32`s and nothing else; `0x6033C4`, given here before, was a
misprint). The addresses of this section are in `EBOOT.elf` 1.0 ([call audit](../research/notes/2026-12-24-call-audit.md), point e).

### The call order, which is fixed

A 17-entry jump table at `0x1D8970` drives it, one call in flight at a time, each waiting for its
predecessor:

```
1  RegisterSaveGame     only when the save carries no sgid
3  GetACPLCash
4  GetACPLCollections
6  GetACPLLandmarks
5  GetACPLContracts
2  GetACPLAssassins
then 8 UpdateContracts and 7 UpdateAssassins, from the idle state
```

Every getter is sent on every page open. This corrects the order this section used to predict — "1,
then 2/5, then 3/4/6" — of which only the "7/8/9 are fire-and-forget" half was right.

### Every value is a lifetime total, never a delta

This is the thing to get right. The game keeps its own copy of each figure in the save and acts only on
the **increase** over it, so a value that does not go up does nothing at all.

| # | Call | Request | Reply | What the value does |
|---|---|---|---|---|
| 1 | `RegisterSaveGame` | `i8 displayIndex`, `String label`, `u32 lastsavetime` | `u64 sgid` | The handle for one save file. Tested for nothing but being non-zero (`0x9F2F44`, `0xA04814`) — not range-checked, not an index. Zero leaves the page on `FacebookNotLinked` and nothing else is ever called. The three request fields are the save's slot, name and timestamp, read off the slot descriptor at `0x9F2FA8`; nothing client-side decides anything on them. |
| 3 | `GetACPLCash` | — | `u32` | Florins, as a running total. Commit (`0x9DD230`) pays the increase into the purse, or banks it in the save's persisted `CashFacebook` field when no character is active. 500 twice pays 500 once; to pay 100 more, send 600. |
| 4 | `GetACPLCollections` | — | `u32` | **The capes.** See below. |
| 6 | `GetACPLLandmarks` | — | `u32` | A bitmask over the game's own landmark table (`0xA04CC4` tests `1 << index`). Each set bit pays that entry's own `Reward` from the shipped game data — a second, itemised florin source, independent of method 3. |
| 5 | `GetACPLContracts` | `u64 sgid` | `u32` | The same over the contract table. A contract is a Brotherhood recruit assignment: commit (`0x9DD2C0`) splits the entry's XP among the recruits assigned to it and adds its `Reward`. |
| 2 | `GetACPLAssassins` | `u64 sgid` | `u32` count, then `{u32 id, u32 xp}` each | `id` is matched against `ACFacebookAssassinEntry.Index` (`0xA04BC4`) and an unknown id is ignored. `xp` is **cumulative**: commit (`0x9DD548`) applies it minus what it already applied, through the game's ordinary experience call, so it raises the recruit's real level in the Brotherhood roster. |
| 7 | `UpdateAssassins` | `u64 sgid`, `qlist<AssassinType>` (`armor, id, gear, gender, icon, level, name, weapon, xp`, all `u32`) | empty | Client to server. The reply is read by nothing. |
| 8 | `UpdateContracts` | `u64 sgid`, `ContractType {u32 contract_unlock, u32 contract_success}` | empty | Two bitmasks over the contract table: a bit in `unlock` means the assignment exists, in `success` that it completed. Reply ignored. |
| 9 | `UpdateSaveGame` | `u64 sgid`, `u32 lastsavetime` | empty | The save was written again. Reply ignored. |

### The capes come through the game's own code

`GetACPLCollections` is the switch, and it behaves as a boolean whatever number is sent:

```
0xA04868   render: is the reply > the stored Collections?
0xA05068     yes -> CollectionsLastSync = 1        (the literal 1)
0x9DD220   commit: is CollectionsLastSync > Collections?
0x9DD638     yes -> SetVenetianCape(true)
0x9DD644          -> SetMediciCape(true)
```

**Those two setters have exactly one caller each in the whole executable, and it is that function.**
This sync is the only thing in the game that can set them.

`0x4470F39F` and `0xDD79A225` are not item identifiers — they are CRC32 hashes of two boolean property
*names*, at `+0x66` and `+0x67` of `PlayerProgressionSaveData` (CRC `0x8314EB22`). They are 2 of only 4
booleans in that class the save carries, which is both why a sibling project can grant them by editing
the save and confirmation that the server route lands in the same bytes.

**The grant is one-shot per save and cannot be undone from here.** Once `Collections` is non-zero in
the save no later value re-triggers anything. That is why the server defaults it to zero.

### Answering wrongly is safe

Every wait state treats an RMC error, an unreadable reply and a sixty-second silence identically: it
zeroes that one result, raises `FacebookServerUnavailable`, stops the chain and returns to idle.
Nothing here touches a sequencer or tears down the session. So the implementation can be forgiving —
the only thing worth care is not raising `Collections` by accident.

The Python server refuses none of the nine calls: one that it cannot read gets the same reply as any
other. The three updates are logged (`player.recruits_reported`, `player.contracts_reported` and
`player.save_reported` in [logging.md](logging.md)) and nothing of them is kept.

### Configuration

One profile serves every player: we are recreating the *linking*, not Project Legacy, and the canvas
app that owned these numbers is gone.

Each field is a setting under `[project_legacy]` in **`acb.toml`**; copy
[`acb.example.toml`](../acb.example.toml). What is left out keeps its default, and a change needs a
restart. Numbers may be written with `0x` and `0b`. A value that the reply or the game's table cannot hold
stops the start, and the error names the setting.

| Setting | Default | Meaning |
|---|---|---|
| `save_id` | 1 | The save handle, the `sgid` above. Must not be zero. |
| `cash` | 0 | Florin lifetime total. |
| `collections` | 0 | Non-zero grants both capes, once, irreversibly. |
| `landmarks` | 0 | 13 bits. Everything is `0x1FFF`. |
| `contracts` | 0 | 25 bits. Everything is `0x1FFFFFF`. |
| `[project_legacy.assassins]` | empty | A table of `id = xp`, at most 118: more do not fit one packet. **Leave empty** — see below. |

The Go server has the same six as `ACB_FACEBOOK_*` in `.env`, described in
[`.env.example`](../.env.example).

### The three tables, read out of the shipped data

They are in `dataps3.forge`, entry 28, `Game Bootstrap Settings` — **not** in `dataps3_acr_rome.forge`
or `dataps3_extra.forge`, where one would look first. The title update does not replace that archive,
so 01.00 and 01.01 read the same bytes. Reading it needed an LZO1X decoder and a container framed
differently from the `.cxb` one: big-endian, `u64` magic `0x1004FA9957FBAA33`, codec 1.

Serialisation is schema-driven off the class table in the executable, and the deciding detail is the
member descriptor's `+0x00` tag: **`0x02000001` means the field is in the shipped data,
`0x00000000` means it is runtime or save state only.**

**Landmarks** — `ACFacebookLandmarkEntry`, CRC `0x935FDC80`, 16 bytes, **13 entries**. Full mask
`0x1FFF`, total **174,750 florins**.

| bit | ƒ | | bit | ƒ | | bit | ƒ |
|---:|---:|---|---:|---:|---|---:|---:|
| 0 | 20,500 | | 5 | 12,300 | | 10 | 12,200 |
| 1 | 11,000 | | 6 | 10,500 | | 11 | 17,000 |
| 2 | 17,000 | | 7 | **10,000** | | 12 | 11,750 |
| 3 | 11,000 | | 8 | 10,500 | | | |
| 4 | 20,000 | | 9 | 11,000 | | | |

The grant is **pure cash**: commit reads `Reward`, sets `Unlocked` and adds to the purse. It never
touches the `WorldUpgradeSettings` the entry points at, so nothing is renovated.

**Confirmed on console.** With `landmarks = 0x0080` on a save far enough in, the sync reported *"Owner
of the Mausoleo di Augusto in both Assassin's Creed Project Legacy and Assassin's Creed Brotherhood"*
and paid **10,000 florins** — the exact figure this table gives for bit 7. So the extraction is right,
and **bit 7 is the Mausoleo di Augusto**.

Their names are not in the data — each entry's display name is empty and resolves through an
`OasisLineID` into `LocalizationPackage_English`, which is Huffman-compressed. Two ways to name a bit
without decoding Oasis:

- **Ask the game.** Set one bit, sync, and read the sentence. That is how bit 7 was named, and it is
  exact. The cost is that the grant is irreversible for that save, so do it on one you do not mind.
- **Match the renovation price.** Each landmark is a `WorldUpgradeSettings` object, and those prices
  are on the wikis: 49,750 / 29,000 / 46,200 / 27,000 / 38,100 / 30,300 / 28,400 / 28,350 / 28,700 /
  27,200 / 30,200 / 35,000 / 29,750 for bits 0–12. Free, and it costs no save.

**Contracts** — `ACFacebookContractEntry`, CRC `0x3AE0F1D7`, 20 bytes, **25 entries**. Full mask
`0x01FFFFFF`, **36,000 florins and 27,900 XP**. Rewards cluster at 500/1,000/1,500/2,000 with bit 5
paying 5,000 and 2,500 XP.

**Confirmed on console.** `contracts = 0x1` reported *"Special Event: Destructive Criticism
complete"* and paid **500 florins and 100 XP** — again exactly what the table gives for bit 0. So
**bit 0 is "Destructive Criticism"**, and the game calls these *special events* on screen rather than
contracts. The same naming recipe applies: set one bit, sync, read the sentence.

**Assassins** — **there is no table.** `ACFacebookDataManager.Assassins` carries the `0x00000000` tag
where every sibling carries `0x02000001`; `ACFacebookSaveGameData.Assassins` carries `0x02000001`, so
it lives in the save; and `ACFacebookAssassinEntry` (CRC `0xD8937B27`) appears **zero times in all 38
archives**. The commit resolves each `Index` through the player's live recruit roster at `0x9DD570`
and grants nothing on a miss.

So **no id is knowable server-side and none can be published**. The only source is the client: method
7 `UpdateAssassins` reports the player's roster back to us. A per-player implementation would record
those ids and echo them with higher XP; a single shared profile cannot.

One correction to §7 above: "an id no entry carries is ignored" is not quite right. A miss at
`0xA04C9C` *creates* an entry with that index and zero XP. The filter is the roster lookup at commit,
not the match at render.

### The gates, which is why guessing failed

Both masks are gated before the bit is even tested, and this is what produced "no new awards
available" from indexes that were real:

- **Contracts** (`0xA049A8`–`0xA049C0`): the entry's `ContractAssignment` must be present *and* that
  record's byte at `+0x20` non-zero. A contract the player has not unlocked in their Brotherhood is
  dropped silently. The XP is gated again separately — `0x9DD448` divides it among the recruits
  assigned to that contract, so with nobody assigned only the florins are paid.
- **Landmarks** (`0xA048D8`–`0xA048F8`): the entry's `WorldUpgradeSettings` must be in the loaded
  world's upgrade list, which in Rome it is.

**Both gates are really about save progress**, and that is the practical shape of it. The same
settings that paid nothing on an early save paid out in full on a later one, with no change to the
server. So a bit doing nothing is far more likely to mean "this save has not got there yet" than
"the mask is wrong" — which is the opposite of the conclusion drawn the first time, when
`contracts = 5` and a handful of guessed recruit ids produced silence and the indexes were blamed.

Test on a save with real progress before doubting a value.

The bitmask reading survives contact with the data. 13 and 25 both fit a `u32`, and both loops are
bounded by the array count (`0xA04900`, `0xA04A4C`), so bits past the end are **never examined** —
setting them is inert rather than harmful. Send exact masks anyway: `0xFFFFFFFF` would be safe and
dishonest, claiming grants that cannot happen.

The defaults link successfully and grant nothing, so the whole sequence can be watched end to end —
the page should reach `FacebookRefresh` rather than `FacebookNotLinked` — before anything irreversible
is turned on.

## 8. Open questions, in the order worth answering

**(a) Does a title update change the gate?** The strongest open lead, and the reason this document
exists rather than a one-line "impossible". We analysed `APP_VER 01.00`. Install a title update, then
re-run §10 against the new `EBOOT.BIN`. Note that a patched binary will have moved everything, so the
anchor is not the address — it is the string `FacebookIsEnabled` (UTF-16BE), the `lis`/`addi` pair that
references it, and whatever the second predicate turns out to be. If the second call is gone, or reads
memory instead of returning a constant, the feature is live and the rest of this document becomes a
specification rather than an autopsy.

**(b) Do the popup and the Story-mode prompt read this same key?** Proven for the save/DNA menu
provider. *Not* proven for the other two surfaces: the manual page is entered through a
member-function-pointer table that resisted resolution, and no separate key such as
`EManualFacebookEnabled` exists in the binary. `FacebookIsEnabled` is the only Facebook capability key
the game exposes and it has exactly one code site, which is why it is believed to be the common gate.
That last link is inference. Confirming it needs the game's own `.feu` files from the forge archives —
only `UPlayBrowser`'s `Main.feu` has been decompiled on this project so far.

**(c) If the gate is opened, does the game write the rewards into the save itself?** This is the
question that decides whether the whole exercise is worthwhile. The Project Legacy rewards land in save
Block 4, which is why the sibling project's `acb_facebookcape_unlocker.py` edits the save directly. If
the game writes Block 4 on receiving `GetACPL*` data, then a patched gate plus a real `0x79`
implementation would grant the Venetian (`0x4470F39F`) and Medici (`0xDD79A225`) capes *through the
game's own code path* rather than by editing the file afterwards. Untested, and genuinely interesting.

**(d) What is `0x498C0`?** Probably unanswerable from this binary alone. Identical-code folding
destroyed the name. A PC build, a debug build, or a symbol-bearing release of any Scimitar-engine title
might carry it.

## 9. If the gate is opened by patching

Not recommended before (a) is answered, and recorded here so the option is documented rather than
rediscovered.

**Do not patch `0x498C0`.** It is folded across ~170 vtable slots and 16 call sites; changing it would
alter unrelated behaviour throughout the game, including `IsDownloadableContentEnabled`.

Patch the **call site** instead. At `0x122111C`, replace `bl 0x498C0` with `li r3,0`:

```
0x122111C   4a e2 87 a5   ->   38 60 00 00
```

`r3` is then 0, the `beq` at `0x122112C` is taken, and the provider answers `r5 = 1`. Equivalently, flip
`beq` (`41 9e`) to `bne` (`40 9e`) at `0x122112C` — one byte, same effect, slightly less obvious to read
later.

Apply it through **RPCS3's `patches/patch.yml`**, which patches memory at load time. That keeps the disc
image untouched, which is a standing rule on this project: `dev_bdvd` is read-only and client-side files
belong in `dev_hdd0/game/BLUS30537`. Patches are keyed by the executable's hash, so a patch written for
the disc EBOOT will silently not apply to a title-updated one — which is a feature, given (a).

Neither variant has been tested on hardware or in emulation.

## 10. Reproducing the finding

```python
E = "games/AC Brotherhood [BLUS30537]/PS3_GAME/USRDIR/EBOOT.elf"
d = open(E, "rb").read()
at = lambda va: d[va - 0x10000 : va - 0x10000 + 8]        # VA = file offset + 0x10000

assert at(0x498C0)[:8].hex() == "386000014e800020"        # li r3,1 ; blr
assert at(0x122111C)[:4].hex() == "4ae287a5"              # bl 0x498C0
assert at(0x1221128)[:8].hex() == "2f830000419eff70"       # cmpwi cr7,r3,0 ; beq -0x90

# the key string is UTF-16BE, not LE
assert "FacebookIsEnabled".encode("utf-16-be") in d
```

`localization.lang` is 14 bytes and should read
`4c 41 4e 47 01 00 00 01 0e 00 00 01 0e 01`.

To find the string references yourself, scan `.text` (file `0x200`…`0x1B78588`) for `lis rN,hi` followed
within a few instructions by `addi rN,rN,lo`, and resolve `(hi << 16) + signed(lo)`. There are no TOC
indirections to chase in this binary.

## Related

- `docs/binaries.md` — which executable registers which protocol
- `docs/findings-log.md` — the overlay-scoped conclusion this document re-scopes
- `docs/ddl/EBOOT.ddl.md` — the `0x79` signatures
- `docs/rmc.md` — protocol numbering
- `src/acb/rmc/protocols.py` — `Protocol.ACB_PROXY_GAME_PROFILE`
- `internal/onlineconfig/service.go` — already sends both keys `EBOOT.elf` reads
