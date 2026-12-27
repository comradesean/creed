# The settings archive

Before the lobby opens the client downloads its multiplayer configuration: game modes, abilities,
maps, scoring. This is the largest single thing the server sends and the format is layered.

The formats are read and written by [`cxb.py`](../src/acb/formats/cxb.py),
[`scimitar.py`](../src/acb/formats/scimitar.py) and
[`settings_archive.py`](../src/acb/formats/settings_archive.py). They build the same bytes as the Go
server did, whose archives the real game has loaded.

**The server serves the archives of PS3 1.0 and PS3 01.05**, each made from the tree of its version. It
also starts with the tree of only one of them, and then refuses the archive of the other. The PC
archive below is kept as data ([`TODO/1.05`](../TODO/1.05/README.md)).

## Finding it

The client looks the name up with `GameInfo.GetFileListOnGameStorage` and then fetches it with
`PersistentStore.GetItem`. The size in that file list must be the delivered size, or the client
rejects the file as it does a corrupt one.

The name is built by the format string `gamesettings_C%d_D%d_S%d.cxb`, which sits in
`netproxyclass.cpp` at file offset **29820072** in `mp_scimitar_fin.elf`. The three numbers are the
client's **network replication schema version**, computed at runtime from its own class registry —
not content revisions. They differ per build:

| Build | Archive |
|---|---|
| PS3 `BLUS30537` v1.0 | `gamesettings_C50049_D50041_S6155.cxb` |
| PS3 `BLUS30537` v1.05 | `gamesettings_C60257_D50041_S6155.cxb` |
| PC v1.05 | `gamesettings_c1380_d873_s6285.cxb` |

Note the PS3 string uses uppercase `C/D/S` and the PC archive lowercase, so those came from
different builds of the same code.

A server supporting several versions holds one archive per build and serves by exact name. `C` is a
Perforce changelist number parsed from a `ChangeList:` string; the sources of `D` and `S` were not
established, and it does not matter, because the client never checks them against the contents.

**The archive is not in the game data.** All 38 forge archives on the disc were listed — 40,650
entries, names stored in the clear — plus a structural scan of every byte. Nothing `.cxb` shaped. It
was only ever delivered by the server.

## Layer 1: the archive

```
entry[]   { char name[32]; char size[8] }   NUL-padded ASCII, size in decimal
trailer   { char id[32];   byte rest[8]  }
blocks    the payloads, concatenated in directory order
```

There is **no element count**. The directory ends at the first record whose **size field is an empty
string**: the parser at `0x46e064` walks records taking `strlen` of the size and stops when it is
zero. The older rule recorded here — "the first name that is not a name" — is wrong, and the
difference is real: a block whose recorded size were the string `"0"` would not terminate the
directory.

The PC 1.05 reference archive holds 28 blocks totalling 57324 bytes in a 58484-byte file, with a
trailer identifier of `781866825`. It is in the repository as
`runtime/assets/gamesettings/gamesettings_c1380_d873_s6285.cxb`, to check any of the claims below
against it.

### The trailer identifier is a CRC-32, and the client verifies it

This was the hardest failure hiding in the format. The identifier is a **CRC-32 of the entire file
with its own thirty-two bytes zeroed** — the client zeroes them in place (`0x46e768`–`0x46e7e4`),
hashes the whole archive at `0x46e7f4`, and **rejects the file outright on a mismatch** at
`0x46e7fc`, so the settings never load.

Verified numerically: `crc32(reference file, bytes 0x460..0x47f zeroed)` = **781866825**, exactly the
decimal in the trailer. The polynomial is the ordinary IEEE one; the client's routine at `0x10a5ffc`
is the byte-swapped-state form, which is why it does not read like a textbook CRC.

Any hand-built archive must recompute this. Two escape hatches exist: the check is skipped when the
field's first byte is NUL (`0x46e0a8`) or when the parsed value is zero (`0x46e0e0`).

The **eight bytes after the identifier** are never interpreted — the parser derives the data offset
arithmetically — but they are *covered by the CRC*, since only bytes `0x00`–`0x1f` are zeroed before
hashing. They must be present and must be reproduced exactly.

## Layer 2: the block container

Every block is a compressed container. The format is the engine's rather than the archive's: it
wraps other compiled assets too.

```
u32  total uncompressed size
u64  magic 0x1004FA9957FBAA33
u16  version, 1
u8   compression, 2 for LZO2A
u32  maximum uncompressed chunk size, 0x8000
```

then chunks until the total is reached. The header is one of two shapes, chosen by the first byte:

```
compressed (flag != 0)          stored (flag == 0)
u8   flag                       u8   0
u32  compressed size            u32  size
u32  uncompressed size          ...  size raw bytes
u32  checksum
...  data
```

Both of the things previously unresolved here are now settled.

**The checksum is Adler-32 with an initial value of 0**, over the *compressed* chunk bytes:
`0x1075728` calls `lzo_adler32` at `0x10c6e9c` with `r3 = 0`. It had been ruled out because the
standard seed is 1; with 0 it matches all 37 chunks of the PC 1.05 reference archive exactly. On the normal
decode path the client never inspects it — the codec is invoked without it — so writing zero is safe.
Writing the real value costs nothing and is what we should do. A branch guarded by a thread-local
at `0x1078d78` does forward the checksum to a job descriptor, but the variable is in `.tbss` and so
zero by default; when it becomes 2, and whether that job verifies, is not established.

**Flag 0 does mean stored.** `ReadChunkHeader` at `0x1074cf4` branches on the byte: non-zero reads
three `u32` (compressed length, uncompressed length, checksum); **zero reads a single `u32` size,
synthesises a checksum of 0, and sets the compressed length equal to it.** The consumer at
`0x1078e48` then copies the bytes straight through with no codec. A stored chunk is:

```
u8   0
u32  size
...  size raw bytes        -- there is no checksum field at all
```

Keep stored chunks within the container's maximum chunk size (`0x8000`); the decode buffer is
allocated from it.

So an archive can be authored with no compressor at all. That mattered while the codec was unsolved;
it no longer is, and the server compresses.

The compression byte selects from a four-entry codec table at `0x2351280`, built at `0x107e4f8` and
indexed with no bounds check. Values of 4 and above read a garbage function pointer.

| Value | Name in the table | What it is |
|---|---|---|
| 0 | `LZO1X_1` | decompressor `0x10c4b70`, a textbook `lzo1x_decompress` |
| 1 | `LZO1X_999` | the same decompressor as 0 |
| 2 | `LZO2A` | decompressor `0x10c6b48` — **not LZO at all; see below** |
| 3 | `LZX` | a **stub** that returns success and writes nothing |

### Codec 2 is an LZSS, whatever the table calls it

**The name in that table is what kept this unsolved.** It was read as needing an LZO2A
implementation nobody had, and the search stopped there. The routine at `0x10c6b48` is not any LZO
variant. It is an LZSS, and one that was already implemented — byte-perfectly — against this game's
*save data*, in a separate project.

That the two share a codec is not an inference. The save section header **is** this container
header: same magic `0x1004FA9957FBAA33`, same version 1, same compression byte 2, same `0x8000`
chunk size, and the same Adler-32 seeded with zero over the compressed bytes. Five independent
points of agreement, against one string.

The stream is LSB-first flag bits interleaved with data, the flag byte taken from wherever the
decoder has reached when its current one runs out:

```
0        one literal byte follows
1 0      two more bits give length-2 (2..5), then one byte D; the match is D+1 back
1 1      two bytes b0,b1: distance = (b0 & 0x1f) | (b1 << 5), 13 bits
         L = b0>>5 : non-zero -> length L+2 (3..9)
                     zero     -> extended: each 0x00 adds 255, first non-zero byte adds to a base of 9
         distance 0 ends the stream, written as the two bytes 20 00
```

Two edges bite anyone implementing the encoder, and both fail *silently* — the stream still decodes,
just not to the right thing:

- **The maximum distance is 8191, not 8192.** A distance of 8192 has a zero low field and a zero
  high byte, which reads as distance zero: the end of the stream. The chunk simply stops early.
- **The extended length terminator must be strictly greater than 255.** A remainder of exactly 255
  is the single byte `0xFF`. Writing `0x00 0x00` makes the decoder read the final zero as another
  255 and the length runs away.

[`scimitar.py`](../src/acb/formats/scimitar.py) implements both directions, and the round trip is exact: the PC 1.05 reference archive
decoded to its 28 documents and recompressed reproduces **the same 58484 bytes**, trailer included.
Every layer has to be right at once for that — directory, block order, sizes, trailer CRC, container
headers, chunk splits, Adler-32 seed, and every parsing decision the compressor makes.

## Layer 3: XML

Each block decompresses to an XML document describing one replication class:

```xml
<?xml version="1.0" encoding="ISO-8859-1"?>
<root>
<CommunityInfo memberName="CommunityInfo">
<Version value="0"/>
<MergeSystem value="1"/>
<TrackingActivation value="65535"/>
<PingLimit value="400"/>
</CommunityInfo>
</root>
```

The decoded documents are in the per-build trees under
[`../runtime/assets/gamesettings/`](../runtime/assets/gamesettings) — 16 blocks in the 1.0 tree
(`gamesettings_C50049_D50041_S6155/`), 26 in the PS3 01.05 tree
(`gamesettings_C60257_D50041_S6155/`). `gamesettings_c1380_d873_s6285` is the PC 1.05 archive and
is a `.cxb` file as it was found, not a tree.

## What the blocks are for

Three groups, not the two previously recorded here. **Eighteen** blocks are reflection documents and
only the ten `gamemode_*` use the hand-authored dialect.

### Group A — eight manager and configuration blocks

| Block | Class | Contents |
|---|---|---|
| `communityinfo` | `CommunityInfo` | 7 scalars, and **every one of them has a reader** — see [`play-now-lifecycle.md`](play-now-lifecycle.md), Appendix B. `MergeSystem` decides both whether lobbies merge and whether a chosen-game queue searches once or exhausts its ladder; `PingLimit` filters join candidates; `LevelIncrease`, `RegionActivate` and `LanguageActivate` belong to the **fallback** ladder, which runs only when the served rung plan is empty — and it never is, so on this server all three are inert. The real ladder is the `<SearchParams>` block of `gamemode_wanted_2.xml`. An earlier note here said no reader was found for any of them, which was a search failure rather than an absence |
| `globalparams` | `GlobalParameters` | Global gameplay constants — targeting distances, line of sight, smoke bomb, score and time limits — plus four player-level milestones. Those milestones fire notification events at levels 5, 10, 20 and 50 and **do not** feed matchmaking; see below |
| `levelxpmanager` | `LevelXPManager` | The 50-entry XP-to-level curve |
| `gamemodemanagermulti` | `GameModeManagerMulti` | Nine `UnlockableGameMode` records and their level unlocks. **This block decides which `gamemode_*` blocks are required.** |
| `mapmanagermulti` | `MapManagerMulti` | 12 maps and 15 level-gated unlock conditions |
| `abilitymanagermulti` | `AbilityManagerMulti` | 75 abilities with their real tuning, and 75 unlock conditions |
| `custommanagermulti` | `CustomManagerMulti` | 197 character customisations and 29 unlock conditions |
| `scorebonusmanager` | `ScoreBonusManager` | 41 scoring bonuses with localised names. **This is what a kill is worth**; see below |

#### `scorebonusmanager` — the consumer, which was open for a long time

This block was recorded as having no consumer. It has one, and it turns out to be load-bearing: it
is where the points a player earns actually come from.

The loader is `0xa447c0`–`0xa44924`. Each call passes a literal `ScoreBonusData.Index` from our own
`scorebonusmanager.xml` and caches the returned `Value` into a fixed `u16` slot in a table at
`gamemode+0x558`:

```
00a447c4  li    r4, 0xc
00a447cc  bl    0x50559c          ; look up ScoreBonusData by Index
00a447d4  sth   r3, 0x562(r28)    ; cache the Value in its slot
```

The loader makes **36** such calls, not the 22 first recorded. The consumer is
`0xa3edf8(gamemode, u64 bonusMask)`: it tests each bit and sums the matching slots, producing the
base point value for a score event. That flows into the player's match score and — on a kill — into
statistics part 11. **So the numbers in this XML are the numbers a player sees, and changing them
changes scoring.**

Full mask bit → slot → `Index`, read out of `0xa3edf8`–`0xa3f0c0`:

| bit | slot | Index | | bit | slot | Index | | bit | slot | Index |
|---|---|---|---|---|---|---|---|---|---|---|
| 0 | `0x568` | 19 | | 12 | `0x566` | 21 | | 24 | `0x572` | 40 |
| 1 | `0x56a` | 20 | | 13 | `0x580` | 24 | | 25 | `0x574` | 42 |
| 2 | `0x56c` | 17 | | 14 | `0x55c` | 16 | | 26 | `0x582` | 33 |
| **3** | `0x558` | **none** | | 15 | `0x59c` | 30 | | 27 | `0x584` | 34 |
| 4 | `0x55a` | 15 | | 16 | `0x59e` | 31 | | 28 | `0x586` | 28 |
| 5 | `0x55e` | 18 | | 17 | `0x576` | 36 | | **29, 30** | — | class markers |
| 6 | `0x560` | 13 | | 18 | `0x578` | 37 | | 31 | `0x588` | 26 |
| 7 | `0x562` | 12 | | 19 | `0x57a` | 38 | | 32 | `0x58a` | 27 |
| 8 | `0x564` | 25 | | **20** | — | aerial | | 33 | `0x58c` | 43 |
| 9 | `0x5a0` | 32 | | 21 | `0x56e` | 39 | | 34 | `0x58e` | 44 |
| 10 | `0x57c` | 23 | | **22** | — | unused | | 35 | `0x590` | 22 |
| 11 | `0x57e` | 14 | | 23 | `0x570` | 41 | | | | |

Confirmed twice independently: a per-bit getter family at `0xa3e500`–`0xa3e940` reproduces the same
pairs, and the end-of-match breakdown builder at `0x592900` writes a literal `Index` beside each
getter call it makes.

Five further indices are **flat per-event base scores** rather than bonuses, loaded by the same
loader but never summed: 11→`0x5a8` (kill, 100), 29→`0x5a2` (escape, 100), 35→`0x5a4` (stun, 200),
51→`0x5aa` (score event 1, **0**), 52→`0x5a6` (score event 12).

Recorded rather than smoothed over:

- **The mask bit is not the `Index`.** The two orderings are a permutation of each other.
- **Bit 3 is a hole.** Slot `0x558` is summed at `0xa3ee14` and has a setter called from four sites,
  but nothing ever loads it from the bonus table — its only write in the binary is the zeroing run at
  construction. It always contributes 0 points in this build.
- **Bits 29 and 30 are not bonuses.** They exist only in the *earned* mask recorded at stat block
  `+0xa0`, where they mark "was a stun" and "was an escape".
- **The aerial-kill bit (20) awards nothing, and this is now traced rather than suspected.**
  `0xa3edf8` never tests it; its per-bit getter `0xa3e4b0` is the only one in the family that returns
  the bare bit instead of a slot value, and both callers are display selection. The route through
  `0xa4bbc4`/`0xa4bb68` that was suggested here is **refuted**: those take the actor pid and a flag
  derived from bits 6 and 11, and never see the mask. An aerial kill is paid through the ordinary
  kill base and tallied at stat block `+0x3e`.
- **The funnel sets a bonus bit itself.** `0xa91b18` sets bit 26 (index 33, 50 points) when the time
  since the actor's last event is inside a window at `gamemode+0x5b4` — a quick-succession bonus.

#### Our archive against what the code reads

There are **no dead entries**. All 41 indices in `scorebonusmanager.xml` are read: 36 by the loader
above, and **45–50 by a second consumer at `0x396638`–`0x3966ac`** that was not previously known —
exactly the `ID_Enum_ScoreBonusType="3"` group, cached into a six-field struct.

The discrepancy runs the other way. **The code reads an index 52 our archive does not contain.**
Verified: our file holds 41 entries, indices 11–51 contiguous, no 52. The lookup returns 0 on a miss,
and score event 12's flat base is therefore zero — as is event 1's, since index 51 is present but
carries `Value="0"` and no `OasisLineID`. Benign as it stands, but it suggests the retail 1.0 archive
carried one entry more than the 1.05 file ours derives from.

**Block names are class names, lowercased.** Only `globalparams` and `gamemodes` exist as literal
strings in the binary. The rest come from the loop at `0x46e144`, which walks the universe-component
list, takes each component's name, and looks it up with a case-insensitive compare. The objects
already exist as universe components; a block only overwrites their members.

### Group B — ten `gamemodeparams_<mode>`, also reflection

Class `GamemodeParameters`, 38 tuning knobs each: spawn distances, threat-meter rates, kill
distances, target lock. Consumed at `0x4d10f8` and cached at `GameParameters+0xac`.

### Group C — ten `gamemode_<mode>`, the hand-authored dialect

Root `<GameMode>` with a header and 43 to 70 `GBrick_*` children wiring the mode's actual rule graph:
timers, respawn, scoring, feedback, ranking.

`EngineName` is the key, not `Name`. `Name` is a free-text label — `ADVALLIANCE`, `MANHUNT`,
`VIP tuto` — while `EngineName` always matches the filename suffix and is what the loader builds its
request from. That is why `gamemode_free.xml` can declare `Name="ASSASSINATE"` harmlessly.

## Which blocks are mandatory

**Only the `gamemode_*` blocks, and the required set is named by `gamemodemanagermulti`, not by the
directory.**

The loop at `0x46e324` takes the mode count from `GameModeManagerMulti.ReferenceList`, formats
`gamemode_%s` from each `UnlockableGameMode.GameModeName`, and decrements the counter **only when a
block is found and consumed** (`0x46e578`). At the end:

```
[0046e6b0]  cmpwi   cr7, r25, 0
[0046e6b4]  bne     cr7, 0x46e2b0      -> return 0, the whole load fails
```

So one missing `gamemode_*` block fails the entire settings load and the success event at `0x46e9e8`
never fires. Nothing else in the archive is enforced this way: every other block is null-checked and
skipped, degrading rather than failing.

The nine modes actually required are `wanted_2`, `vip`, `catsmice`, `teamwanted`, `advwanted`,
`advteamwanted`, `pacman`, `teamvip` and `assassinate`. **There is no `free`** — so
`gamemode_free` and `gamemodeparams_free` are never requested by any code path. Two of the
twenty-eight blocks are dead.

## Missing game bricks do not matter

This closes the question left open below. Per child element, the brick loop at `0x522dc4` looks the
element name up in a hash-keyed factory registry through `0x1f108`, which returns 0 on a miss, and
the caller skips it:

```
[005231f0]  cmpwi  cr7, r3, 0
[005231f4]  beq    cr7, 0x523278     ; skip create, parse and append; next sibling
```

No assert and no null dereference. The mode is still finalised and appended. **An unknown
`<GBrick_*>` is silently dropped and the mode survives with fewer bricks**, so the fifteen bricks the
1.05 content references that this build lacks cost those four modes some behaviour but do not stop
them loading. Unknown *attributes* are tolerated too: parsing is pull-based, and nothing enumerates
the attribute set.

## Looking inside an archive

**Do not grep a `.cxb`.** Every block is compressed, so a plaintext search finds nothing whether the
string is there or not — that mistake cost this project a full detour on 2026-08-25, twice in one
session, once on the archive itself and once with a hand-rolled decompressor that silently returned a
*truncated* block of perfectly valid-looking XML.

The server's own code reads one, the way the client does. This lists every block with its stored and
its decompressed size:

```
.venv\Scripts\python -c "import sys, pathlib; from acb.formats import cxb, scimitar; [print(n, len(b), len(scimitar.unpack(b))) for n, b in cxb.parse(pathlib.Path(sys.argv[1]).read_bytes())]" runtime\assets\gamesettings\gamesettings_c1380_d873_s6285.cxb
```

`acb.formats.settings_archive.build_settings_archive(folder)` gives the bytes that the server makes of
a folder at its start, so "what is in this file" and "what will we actually serve" are read the same
way. **A decompressed length equal to the source document is the check that nothing was lost or
truncated.** Also note that the block documents are CRLF, so plain `grep` treats them as binary —
use `grep -a` on the XML tree.

## The archive and matchmaking

`globalparams` carries `PlayerLevel_Step1..4` = 5, 10, 20, 50, which look like the matchmaking level
bands. **They are not related.** The band table is compile-time, at `0x20d1520`, reached through an
anchor at `0x20d1038` — which is why an address cross-reference for it finds nothing:

```
[0014d2c4]  lis  r9, 0x20d
[0014d2c8]  addi r9, r9, 0x1038
[0014d2cc]  lwz  r0, 0x4e8(r9)     ; = [0x20d1520], the first band bound
```

Of the 102 callers of the `GameParameters` getter, exactly one reads the milestone fields, and it
only fires level-up notification events. So a server serving different steps cannot desynchronise
banding.

**The block that can is `levelxpmanager`.** The band is computed from the player's level, and the
level comes from the XP curve: `0x14d2ac` calls `GetLevelFromXP` at `0x3ea1f0`. Serving a different
curve changes what level a given XP maps to, and therefore which band a player advertises in session
attributes `0x69` and `0x6a`. That is the real matchmaking-relevant knob in the archive.

It also degrades in a specific way: `GetLevelFromXP` null-checks its list and returns **-1** on an
empty one, so an archive without `levelxpmanager` puts every player in the lowest band rather than
failing.

And nothing compares rulesets between peers — no hash, digest or version of the archive survives the
load. Two clients served different archives will match and diverge silently.

## The archive is the content, not a patch on it

Worth being precise about, because the opposite reading is tempting.

The seven group-A manager objects are constructed **empty** by the universe. There is no compiled-in
ability list, map list, mode list, XP curve or scoring table anywhere in the executable. Without the
archive the multiplayer client has no content at all: zero modes, zero maps, zero abilities, zero
customisations, and every player's level reads as -1. The archive is the primary source and there is
no baseline beneath it.

`GamemodeParameters` is the one genuine exception. Around fifty sites null-check
`GameParameters+0xac` and substitute a compiled-in constant, and they re-read it at each use rather
than caching — so it behaves like a patch layer, and overwriting it mid-match would take effect
immediately. The fallback constants are `0.0f`, though, which is safe rather than tuned.

What the server ships is therefore the data catalogue and its numbers. The behaviour — brick classes,
the reflection schema, the modes' logic — is all in the executable.

There is **no content version, no staleness check, no caching to disc and no refetch trigger**. The
only identity check is the trailer CRC of the file against itself, which is integrity rather than
version. `CommunityInfo.Version` exists in the data and nothing reads it.

A local path does exist: `0x46df08` formats `game:multi/%s` with the same filename and re-enters the
same directory parser, gated by a byte whose only setter is a debug console stub. So the same archive
loads from disc in a development build, and the server is simply where the retail content pipeline
put it.

## The class schema

Members are resolved by **CRC-32 of the member name with any `m_` prefix stripped**, not by string
comparison — which is why member names appear nowhere in the binary while class names do.

The client carries a static reflection table in `.data`: 9691 class records, no runtime population.

Class record, at the address `N` of its name pointer:

```
N-0x20  u32  pointer to the first member descriptor
N-0x1c  u16  member count, own members only
N+0x00  u32  pointer to the class name string
N+0x04  u32  crc32 of the base class name
N+0x08  u32  crc32 of the class name
N+0x0c  u32  instance size
```

Member descriptor, stride `0x28`:

```
+0x00  u32  tag, normally 0x02000001
+0x04  u32  crc32 of the member name
+0x08  u8, u8   unknown, then a type code
+0x0c  u32  crc32 of a secondary name, zero for scalars
+0x10  u32  byte offset within the instance
```

Inherited members come from walking the base-class chain.

### The type codes

The engine carries a type-name table at `0x214dcd8`, stride `0x11`, indexed directly by the code and
ending at 30. Its alignment is locked by five independent size anchors — 16 ↔ `ubiMatrix44` at 64
bytes, 12 ↔ `ubiVector3` at 12, 13 ↔ `ubiVector4` at 16, 14 ↔ `ubiQuaternion` at 16, 29 ↔
`SmallArray` at 8 — and by the `CommunityInfo` worked example below.

| | | | | | |
|---|---|---|---|---|---|
| 0 `ubiBool` | 6 `ubiS32` | 12 `ubiVector3` | 18 `Handle` | 24 `BigArray` | 30 `SloppyHandle` |
| 1 `ubiChar` | 7 `ubiU32` | 13 `ubiVector4` | 19 `Object` | 25 `Enum` | |
| 2 `ubiS8` | 8 `ubiS64` | 14 `ubiQuaternion` | 20 `ObjectPtr` | 26 `String` | |
| 3 `ubiU8` | 9 `ubiU64` | 15 `ubiMatrix33` | 21 `BaseObjectPtr` | 27 `LString` | |
| 4 `ubiS16` | 10 `ubiFloat` | 16 `ubiMatrix44` | 22 `BaseObject` | 28 `Reference` | |
| 5 `ubiU16` | 11 `ubiVector2` | 17 `ObjectID` | 23 `StaticArray` | 29 `SmallArray` | |

Widths, measured from adjacent member offsets: 1–3 are one byte; 4–5 two; 6, 7, 10, 17, 18, 20, 25,
26, 27 and 28 four; 9, 11 and 29 eight; 12 and 24 twelve; 13 and 14 sixteen; 16 sixty-four. Codes 19
and 22 are embedded by value and so vary. Corroborated by the engine's own dump-format strings at
`0x1cfa5e0`–`0x1cfa7b0` (`"ubiS32: %i "`, `"ubiFloat: %f (0x%08X) "`, and so on), and codes 18, 19,
20, 22, 25 and 28 are exactly those carrying a non-zero secondary CRC at `+0x0c`.

The dispatch code itself was **not found** — no `cmpwi` chain or jump table was located, so do not
assume one exists.

The first byte of `+0x08` is non-zero on exactly and only the three container types (23, 24, 29) and
zero on all 3450 other descriptors; it appears to select the element type as `2 × byte`, cross-checked
against secondary-CRC presence and against `StaticArray` spans divided by their counts. That doubling
is unexplained, so the reading is **inferred**. `+0x0a` is a big-endian `u16` element count for
`StaticArray`, and `+0x14`–`+0x27` are zero in every descriptor.

The `+0x00` tag is a flags bitfield rather than a magic number — `0x02000001` dominates, but bits
`0x004`, `0x008`, `0x020`, `0x040`, `0x080`, `0x100`, `0x200`, `0x800` and `0x4000` combine freely.
No reader was found.

Worked example, `CommunityInfo`, record at file `0x21edd34`, members at `0x20e7bb8`, 7 members,
instance size 24:

```
Version             crc 70a1ea5f  type 7  offset 0x08
MergeSystem         crc e343be9d  type 6  offset 0x0c
TrackingActivation  crc cecf0a05  type 5  offset 0x10
PingLimit           crc edf2d66b  type 5  offset 0x12
LevelIncrease       crc 9fb2691f  type 3  offset 0x14
RegionActivate      crc ed2e8ed9  type 3  offset 0x15
LanguageActivate    crc 88aa2baf  type 3  offset 0x16
```

The full table for all 44 classes the archive touches is in
[`client-schema.txt`](client-schema.txt).

**The schema is identical between the PC 1.05 content and the PS3 1.0 executable.** Every class, every
member, same order. So the reflection blocks are portable between those builds.

## Game bricks

**One brick is not just parameters: `GBrick_Matchmaking` in `gamemode_wanted_2` has a child element,
`<SearchParams>`, and in 01.05 it is the client's entire matchmaking expansion ladder** (1.0 cannot read
it and uses a compiled one: [call audit](../research/notes/2026-12-24-call-audit.md), point c) — one `<step>` per
search a client makes before it gives up and hosts its own session. Every other mode's
`GBrick_Matchmaking` is self-closing, and one block sets the ladder globally. This is the largest
behavioural lever in the whole archive; it is described in
[`play-now-lifecycle.md`](play-now-lifecycle.md) §5.

The `gamemode_*` blocks reference game bricks by name, and **15 of the 77 bricks the 1.05 modes use
are absent from the 1.0 executable**:

```
GBrick_BlendedScore          GBrick_ChooseAttackTeam    GBrick_ChooseVipSkins
GBrick_ContractInitiator     GBrick_PickupFeedback      GBrick_PlayerDetector
GBrick_RequestRespawnWhileHumiliated                    GBrick_ScoreVIP
GBrick_SetAttackingTeamLoop  GBrick_SimpleRadar         GBrick_SpawnVIPs
GBrick_ThreatMeter           GBrick_VIPReactionPackChanger
GBrick_VipAssassinFeedback   GBrick_VipWayFeedback
```

Six modes are clean: `advteamwanted`, `advwanted`, `free`, `teamwanted`, `vip`, `wanted_2`. Four are
not: `assassinate`, `catsmice`, `pacman`, `teamvip`. The 1.0 build also has 20 bricks the 1.05
content never uses, which is what a refactor between builds looks like.

The full list is in [`client-gamebricks.txt`](client-gamebricks.txt).

**This is now settled, and it does not matter.** An unknown `GBrick_*` element is dropped silently by
the factory lookup and the mode loads without it — see "Missing game bricks do not matter" above. The
four affected modes will appear and be selectable, with those brick behaviours absent.

What does matter is the opposite case: a mode named in `gamemodemanagermulti` whose `gamemode_*`
block is missing entirely fails the whole settings load.
