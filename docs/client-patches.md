# Client patches

Changes applied to the game by RPCS3 at runtime rather than by this server.
There is one, and it exists because a two-console test cannot reach the player
count the lobby waits for. The patch files themselves are in
[`../patches/`](../patches), with installation instructions.

**Every address in this document is a runtime address**, i.e. a file offset in
the decrypted executable plus `0x10000`, the same convention
[`field-semantics.md`](field-semantics.md) uses and the same number RPCS3's
debugger and `patch.yml` want. See [`README.md`](README.md#conventions).

---

## 1. Lowering the lobby minimum from six to two

### 1.1 It is not a session attribute, so the server cannot do it

The first question was whether the threshold is something this server already
controls, since `GameSession` capacity is carried in attributes the client
sends and the server republishes (see [`services.md`](services.md#gamesession-0x2a)).
It is not, and one observation settles it: in a live ranked lobby the client's
own `CreateSession` carries

```
attr0x3=8   attr0x4=0   attr0x6c=1 …
```

— eight maximum public slots — while the screen reads `(2/6)`. The six the
player is waiting for is not attribute `3`, not attribute `4`, and is not any
number this server sees. Nothing in the settings archive supplies it either:
the archive's game-mode blocks carry `PlayersThreshold` and
`PlayerPerTeamThreshold`, which are the *abandon* thresholds for
`GBrick_CheckNumberOfPlayers`, and the whole 10,361-class reflection table has
no member on any class whose name hashes to a plausible minimum-players name.

**So this is a client-side value, and a binary patch is the only lever.**
Established.

### 1.2 The counter's denominator names the code that produces it

The lobby line is drawn by the routine at `0x00257ab0`–`0x00257bb8` in
`mp_scimitar_fin.elf` (disc build). It formats three integers through the
UTF-16 `"%d"` at `0x01c67c10` and hands them to the localized-string builder at
`0x00c2a0d8`:

```
257b30:  ld     r0,1312(r28)      ; the session object
257b34:  rldicl r26,r0,48,50      ; r26 = players present   (14-bit field)
257b40:  mr     r3,r29            ; r29 = the current game mode descriptor
257b44:  bl     0x4fa7c0          ; r3  = the mode's minimum players
257b48:  lhz    r28,18(r29)       ; the mode's other roster u16, +0x12
257b50:  cmpw   cr7,r26,r28
257b54:  bgt    cr7,0x257b5c
257b58:  mr     r28,r26           ; r28 = min(present, that)
257b5c:  cmpw   cr7,r28,r27
257b60:  ble    cr7,0x257b68
257b64:  mr     r27,r28           ; r27 = max(minimum, r28)
```

so what the screen shows is `present / max(minimum, present)`, with the
numerator capped by the `u16` at `+0x12` — which is therefore the mode's
*maximum* roster, inferred from its use as a cap rather than read anywhere it
is written. With two players present the denominator is the minimum itself. **The six on the screen is the
return value of `0x4fa7c0`** — established, by pairing that code with the
counter the console is currently displaying.

### 1.3 What `0x4fa7c0` is

```
4fa7c0:  cmpwi  cr7,r4,0
4fa7c4:  mflr   r0
…
4fa7d8:  lhz    r3,16(r31)        ; flag == 0  ->  mode->minPlayers
…
4fa7e8:  bl     0xfd574
4fa7f0:  bl     0xfd694
4fa7f4:  cmpwi  cr7,r3,2
4fa7f8:  bne    cr7,0x4fa7d8
4fa7fc:  lhz    r3,20(r31)        ; flag != 0 and that returns 2 -> a second minimum
```

Two `u16` fields of the mode descriptor, `+0x10` and `+0x14`, the second chosen
for one particular session type. All nine call sites pass `1` for the flag, so
in practice the accessor is the mode's minimum-players value and nothing else.

Its purpose, in the vocabulary [`README.md`](README.md#conventions) asks for, is
**game logic**: it is the roster size a mode insists on before it will run, and
it is compared against the number of players actually in the session at every
point where the game decides whether to start, whether to keep searching, and
what to tell the player it is waiting for.

Neither field is written from anything the server sends — no reflection member
maps to those offsets, so the values come from the executable's own game-mode
setup. Where they are initialised was **not** traced; that is unconfirmed and
does not affect the patch, which replaces the accessor rather than the data.

### 1.4 The nine consumers, and why replacing the accessor is the right lever

Every `bl` to `0x4fa7c0` in the disc build:

| Site | What it does with the value |
|---|---|
| `0x00257b44` | the lobby counter's denominator (§1.2) |
| `0x0025817c` | the same routine's other arm, when the mode descriptor is absent |
| `0x00348624` | tests the minimum is non-zero before taking a lobby path |
| `0x00363b28` | compares it against a count, gated by two flags at `+146`/`+147` |
| `0x005bdda0` | a game-brick check against the present-player count |
| `0x005ce20c` | **`GBrick_GameStarter::Update`'s start gate** |
| `0x0068c5e0` | matchmaking: compares it against a per-session `u16` at `+104` |
| `0x0068c740` | matchmaking: `minimum > present` keeps the search running |
| `0x00a9a51c` | compares it against a count, skipped for session types 1 and 2 |

All nine compare it against a player count. **None** uses it as a size, an
index, a loop bound or an allocation, which is what makes overriding the
accessor itself safe rather than a shotgun: the only thing that changes in the
18 MB executable is the number every one of these comparisons is made against.
Established, by reading each site.

Patching a single call site — the TLOU-style minimal edit — was rejected
deliberately. The start gate alone is not enough here: `0x0068c740` would go on
hunting for a sixth player and `0x00257b44` would go on telling the player the
lobby needs six. Lowering the value once keeps the three in agreement.

### 1.5 The start gate itself

Worth recording, because it is what actually holds the match:

```
5ce1a0:  <GBrick_GameStarter::Update>
5ce20c:  bl     0x4fa7c0          ; r31 = minimum
5ce228:  lbz    r11,68(r26)       ; NeedsMinPlayersReady
5ce230:  cmpwi  cr7,r11,0
5ce250:  bne    cr7,0x5ce650
…
5ce650:  lbz    r0,69(r26)        ; NeedsAllPlayersReady
5ce654:  clrlwi r19,r31,16        ; r19 = the minimum  <- the threshold
```

and `r19` is what the ready-player tally is compared against further down.
`+68` and `+69` are the two booleans the brick parses out of the game mode's
XML at `0x005bb1d0`, by the UTF-16 attribute names `NeedsMinPlayersReady` and
`NeedsAllPlayersReady` at `0x01c91488` and `0x01c914b8`. With
`NeedsMinPlayersReady="false"` the threshold is zero — which is a second,
purely server-side lever, except that the game modes this build plays ship it
as `true` and turning it off changes when a match starts in a way that has not
been tested. Recorded, not used.

**Game-brick XML attribute names are UTF-16BE literals in the binary, not
CRC-32 hashes.** That is worth knowing on its own: the reflection blocks of the
settings archive hash their member names (see
[`game-data.md`](game-data.md#the-type-codes)), the `gamemode_*` blocks do not,
so any brick attribute can be looked up by searching for its name in UTF-16BE
and cross-referenced by scanning `lis`/`addi` immediate pairs rather than TOC
slots.

### 1.6 The patch

```yaml
- [ be32, 0x004fa7c0, 0x38600002 ]  # li  r3,2
- [ be32, 0x004fa7c4, 0x4e800020 ]  # blr
```

Original bytes at `0x004fa7c0`: `2f 84 00 00 7c 08 02 a6`.

Safe because the replacement returns before the prologue has done anything:
`0x004fa7c0` is the first instruction, LR has not been saved and the stack
frame has not been pushed, so nothing is left half-done. `r3` is the return
register and is what every caller reads. And nothing branches into the second
word — scanning every `b`, `bc` and `bl` in both executables, the only
references to this function are the nine `bl`s to its entry.

### 1.7 The title-update build

`dev_hdd0/game/BLUS30537` holds a title update, `APP_VER 01.05`, whose
`USRDIR/EBOOT.BIN` is a 50 KB launcher stub and whose `mp_scimitar_fin.self` is
a genuine relink of the disc executable — there is no fixed offset between
them. Its accessor was located **by signature**, not by a delta: the
seventeen-instruction body in §1.3, with only its four branch words wildcarded,
matches exactly once in each executable.

```
disc    0x004fa7c0     update  0x005141f0
```

Confirmed by a property that holds independently in both: each match has
exactly nine `bl` callers, and the three that matter are
instruction-for-instruction identical around the call — the lobby counter at
`0x00260960` still does `lhz r28,18(r29)` on the next word, and the start gate
at `0x005e6460` still does `lbz r11,68(r26)`.

Original bytes at `0x005141f0` are the same `2f 84 00 00 7c 08 02 a6`.

### 1.8 Which build boots, and the two hashes

RPCS3 keys a patch on the SHA-1 of the loaded PPU module's segments, so the two
builds need separate entries:

| Build | `PARAM.SFO` | RPCS3 patch key |
|---|---|---|
| disc | `APP_VER 01.00`, `CATEGORY DG` | `PPU-533d0e3ddc0932d8f1975be8c45c4683d9b8b87c` |
| title update | `APP_VER 01.05`, `CATEGORY GD` | `PPU-07fbf700aac550f32ab7b0584ce78397bacb3016` |

**Both entries are needed, because the two test machines are not on the same
build.** The second RPCS3 install has no title update at all — its
`dev_hdd0/game/BLUS30537` is plain game data (`CATEGORY GD`, no `EBOOT.BIN`,
no `.self`), so it boots the disc executable. The first has the 01.05 update.

Which of the two the *updated* machine spawns for multiplayer is still
unconfirmed: the launcher stub calls `sceNpDrmProcessExitSpawn2` and RPCS3
resolves whatever path it is handed (`lv2_exitspawn`, `vfs::get(argv[0])`), and
RPCS3's cache holds shader data under both module hashes, so both have run
there at some point. Shipping both entries in one file sidesteps it — RPCS3
applies whichever hash matches and ignores the other.

The hashes were computed rather than read out of a log, by a small tool that is
no longer in the repository. RPCS3 also writes the hash of a program into
`RPCS3.log` when it boots it. This is how it is made: SHA-1 absorbs each program header's
big-endian `p_type` and `p_flags` in order, and for every `PT_LOAD` with a
non-zero `p_memsz` also its `p_vaddr`, `p_memsz` and `p_filesz` bytes of file
data; the key is `PPU-` plus the lowercase hex digest. **The implementation was
validated against a known-good pair** — The Last of Us `BCUS98174` 01.00, whose
published patch key `PPU-9df60dc1aa5005a0c80e9066e4951dc0471553e6` it
reproduces exactly from that game's decrypted `EBOOT.elf`.

### 1.9 What has not been tested

With version 1.05 the patch works: on 2026-12-29 two consoles started several
matches with it ([live test 2](../research/notes/live-test-2.md#results)). What
the lobby counter read was not noted. With version 1.0 it has **not** been run:
there its addresses, original bytes and replacement bytes are only verified
against the disassembly of the decrypted executable.

---

## 2. Decrypting the executables

Recorded because the multiplayer executable now has to be decrypted twice, and
the second one is not straightforward.

`PS3_GAME/USRDIR/mp_scimitar_fin.self` on the disc is an ordinary APP SELF, key
revision `0x0007`, and any standard SELF decrypter handles it. The **title
update's** copy is NPDRM, key revision `0x0001`, and the usual free-title
klicensee `72F990788F9CFF745725F08E4C128387` does not open it: its NPD type is
`0x20`, meaning the key is handed to it at spawn time rather than being the
free one.

The launcher stub, `dev_hdd0/game/BLUS30537/USRDIR/EBOOT.BIN` (50 KB, NPD type
`0x21`), *does* open with the free klicensee, and the key it passes on is a
literal inside it:

```
klicensee  11 93 59 0b 4d de 4f 5b 8e 44 f5 f1 48 77 d0 b6
```

which decrypts both `mp_scimitar_fin.self` and `scimitar_final.self` from the
update. Found by scanning every 16-byte window of the decrypted stub against
the target's metadata-info padding check, and confirmed by the result being a
valid ELF containing the expected literals.

The disc decryption is **confirmed exactly**: it is byte-identical (same MD5) to
a decrypted `mp_scimitar_fin.elf` that was already sitting beside the second
machine's disc image, produced months earlier by a different route.

For a build with no such reference — the update one — two checks establish that
a decryption is byte-correct rather than merely ELF-shaped, and both are worth
repeating on any future build:

- `HgBfd54p` and `AC_BH_PS3_LT_MULTI_A` appear as literals
  ([`binaries.md`](binaries.md#constants));
- the seven Quazal DDL trees are at their documented offsets. For the disc
  build all seven land exactly where [`binaries.md`](binaries.md#embedded-protocol-definitions)
  says. In the update build the same seven are present, shifted:
  35500536, 35503040, 35503408, 35519496, 35521576, 35531720, 35532944.

**Decrypted executables are not kept in this repository** — they are Ubisoft's.
`dev_bdvd` remains read-only as far as this project is concerned. On 2026-08-24
the operator decrypted the 01.05 executables themselves and placed the results
beside their `.self` originals in `dev_hdd0/game/BLUS30537/USRDIR/`:

| File | MD5 |
|---|---|
| `mp_scimitar_fin.elf` | `45da115c8b9f8b2a88123a15f1577143` |
| `scimitar_final.elf` | `d50b91e46a241354e9ed77a8dc5680be` |
| `EBOOT.elf` (the decrypted launcher stub) | `a3470932fbf973b393217f0d227699cd` |

The multiplayer one is byte-identical to an independent decryption made the day
before, and passes both byte-correctness checks above. The static 1.0↔01.05
diff read from these is the 2026-08-24 entry in
[`findings-log.md`](findings-log.md).

### A note on `binaries.md`

[`binaries.md`](binaries.md#which-build-this-is) says no title update is
installed. That is stale twice over: one is installed, and it is `APP_VER
01.05`, not the `01.01` [`facebook.md`](facebook.md) refers to. Every address in
`binaries.md`, `field-semantics.md` and §1 of this document is from the **disc**
executable and remains correct for it; none of them carries over to the update
build by any fixed offset.
