# What the game binaries yield

The retail executables carry a great deal of the protocol. This records where, so it can be found
again without repeating the search.

## The files

In `PS3_GAME/USRDIR/`, decrypted from their `.self` counterparts. Big-endian PPC64, stripped.

| File | Contents |
|---|---|
| `mp_scimitar_fin.elf` | Multiplayer. Every match, lobby and session call. |
| `EBOOT.elf` | Single player: the title menu, the news it shows, Uplay (`0x78`), tracking (`0x6F`), Ubisoft accounts (`0x1D`) and the Facebook proxy (`0x79`). |
| `UPlayBrowser.ppu.elf` | The Uplay overlay, spawned as a separate process. Speaks REST, not RMC. |

**The `.elf` files are not in this repository, but decrypted copies do exist on the machine this is
worked from** — since 2026-12-25 the three of the disc build are in

```
F:\rpcs3\games\AC Brotherhood [BLUS30537]\PS3_GAME\USRDIR\
```

with the MD5s below. The folders under `rpcs3_testing` that the rest of this section names are gone, and
so are the decrypted files of 01.05. The history: a filesystem sweep on 2026-08-23 missed them and wrongly concluded otherwise for a few
hours; that was a search failure, not an actual absence, and is not worth repeating. They were at

```
/mnt/f/rpcs3_testing/rpcs3-v0.0.41-19598-357b7d44_win64_msvc/games/AC Brotherhood [BLUS30537]/PS3_GAME/USRDIR/
```

(the disc-build `games/` library of the second RPCS3 test install, not either `dev_hdd0`), confirmed
by file type and recorded here by MD5 so this is checkable without re-deriving anything:

| File | MD5 |
|---|---|
| `EBOOT.elf` | `d26ad03546e70e81793ded4887f95bcb` |
| `mp_scimitar_fin.elf` | `eef169923c5734543d2efafe15a2084b` |
| `UPlayBrowser.ppu.elf` | `5fbccd019733bde6eb3c63b7d702e5c8` |

**The 01.05 build lives in the same install's other tree**, which the sentence above does not cover
and which cost this project a second wasted sweep on 2026-08-25:

```
/mnt/f/rpcs3_testing/rpcs3-v0.0.41-19598-357b7d44_win64_msvc/dev_hdd0/game/BLUS30537/USRDIR/
```

| File | MD5 |
|---|---|
| `mp_scimitar_fin.elf` | `45da115c8b9f8b2a88123a15f1577143` |
| `scimitar_final.elf` | `d50b91e46a241354e9ed77a8dc5680be` |
| `EBOOT.elf` (decrypted launcher stub) | `a3470932fbf973b393217f0d227699cd` |

Both trees are under `rpcs3_testing`, not `/mnt/f/rpcs3`. Searching the latter finds `.self`
originals only and looks exactly like the files being absent.

The `.self` originals are also present, in the same directory and as RPCS3's own cache copies under
`rpcs3/cache/BLUS30537/` — those are SELF copies, not decrypted ones, and are not what the addresses
below were read from. `objdump` for this work is installed at
`/usr/bin/powerpc64-linux-gnu-objdump`.

**Both game executables talk to this server, and telling them apart matters.** `EBOOT.elf` is the
source of most of what a player sees outside a match, and it was long assumed that only the
multiplayer binary was worth reading. 132 of 140 `online config requested` lines carry the
single-player identifier. When a call cannot be found in `mp_scimitar_fin.elf`, look in `EBOOT.elf`
before concluding it is unreachable.

Runtime addresses as RPCS3 reports them are **file offset plus `0x10000`**, in all three files.

### Which build this is

Everything recorded here was read from the **disc executable**, `APP_VER 01.00` (`CATEGORY DG`,
`VERSION 01.01`, `TITLE_ID BLUS30537`), and remains correct for it.

> **A title update is installed now, and this section's "no title update" is stale.**
> `dev_hdd0/game/BLUS30537` is `APP_VER 01.05` (`CATEGORY GD`) with a 50 KB `EBOOT.BIN` launcher stub
> and its own `mp_scimitar_fin.self` and `scimitar_final.self`. Those are genuine relinks — **no fixed
> offset carries an address in this document over to them**, and the update's executables need a
> klicensee lifted out of the launcher stub before they will decrypt at all. Both, and the signature
> method for porting an address across the two builds, are in
> [`client-patches.md`](client-patches.md#2-decrypting-the-executables); decrypted 01.05 copies now
> sit beside the `.self` originals in that USRDIR (MD5s in `client-patches.md` §2). The update is
> `ChangeList:60257`, branch `ac2mp/code/teamvip`, Feb 2011, built with assert/path strings the disc
> build strips; the full static diff against the disc build is the 2026-08-24 entry in
> [`findings-log.md`](findings-log.md).

RPCS3 boots an `EBOOT.BIN` from `dev_hdd0/game/<id>` in preference to the disc, so a title update
replaces the binary every address in this document refers to. Check `APP_VER` before trusting an
offset.

## Constants

Search for these as literals.

| Value | Where | Meaning |
|---|---|---|
| `HgBfd54p` | `EBOOT.elf` at 29731800, beside `-rvkey=%s`; also in the multiplayer command line | Quazal access key |
| `AC_BH_PS3_LT_MULTI_A` | beside the access key | game code |
| `d2f9d73de80e4e10971ff979e9d25649` | `EBOOT.elf` at 29731720, beside `-gameid=%s` | config identifier, single player |
| `1ebebc7e4d514f60a3f15f90029adf1e` | multiplayer default command line | config identifier, multiplayer |
| `h7fyctiuucf` | beside the literal `serviceid` | service identifier |
| `PS3NPDummyPwd`, `UbiDummyPwd` | near `DummySonyNP@quazal.com` | ticket key passwords |
| `JaDe!` | adjacent to `Tracking` | telemetry account password |
| `UP0001-BLUS30537_00`, `NPWR01254` | | PlayStation Network identifiers |

Version 01.05 has the same configuration identifiers, access key and command line. So the server cannot tell the two
versions apart by them, and goes by the settings archive that each asks for ([game-data.md](game-data.md)).

The multiplayer default command line is worth finding whole:

```
/pausetimeofday /nops3trophyerror /use16shadowmaps
/onlineconfig:1ebebc7e4d514f60a3f15f90029adf1e,HgBfd54p /privatecode:250820101152
```

so the configuration identifier and access key travel together as `/onlineconfig:<id>,<key>`.

Note that `CD&ML`, the RC4 key for secure-stream payloads, appears **nowhere** in these binaries. It
is the same key the PC build uses and was confirmed only by decrypting captured traffic with it.

## Embedded protocol definitions

Quazal compiles its DDL into binary parse trees which survive in the retail binaries. They give
typed, ordered method signatures — which is to say exact method identifiers, since those are
declaration order.

Identified by the **big-endian** magic `CD 65 23 12`. Within a tree all integers are big endian, and
a string is a u32 length followed by that many bytes, the length counting a trailing NUL.

A tree begins with an unused byte, then four 32-bit version fields, then the global namespace. A
namespace is a count followed by that many items, each prefixed by a one-byte element type.

Nineteen trees in total:

| File | Trees | At |
|---|---|---|
| `mp_scimitar_fin.elf` | 7 | 35098904, 35101408, 35101776, 35117864, 35119944, 35130088, 35131312 |
| `EBOOT.elf` | 8 | 33601640, 33605592, 33759184, 33816432, 34100528, 34100896, 34116984, 34118848 |
| `UPlayBrowser.ppu.elf` | 4 | 5174616, 5174984, 5191072, 5192928 |

Covering `TrackingProtocol3`, `UbiAuthentication`, `AccountManagement`, `SonyNP`, the
duplicated-objects layer, `SessionClock`, `DupSpace`, `ACBProxyGameProfile`,
`ac2romeleaderboardservice`, `PlayerStatistics` and `TrackingExtension`.

**`UplayWin` has no embedded tree** in any of the three. Nor do the matchmaking, game session or
remaining Hermes protocols. Those must come from observed traffic or from the PC community server.

Extracted output is in [`ddl/`](ddl).

## The reflection table

Separate from the DDL trees, and what the settings archive is validated against. A static table in
`.data`, 9691 class records, no runtime population — so it can be read statically.

Members are keyed by **CRC-32 of the member name with any `m_` prefix stripped**, which is why member
names appear nowhere in the binary while class names do. Record layouts are in
[game-data.md](game-data.md); the extracted table is in [`client-schema.txt`](client-schema.txt).

## Game bricks

The `gamemode_*` settings blocks reference game bricks **by name string**, so the names are present
as literals. 84 exist in this build; [`client-gamebricks.txt`](client-gamebricks.txt) lists them and
identifies the 15 the PC 1.05 content uses that are absent here.

## Notable code sites

| Address | What |
|---|---|
| 29820072 (file) | `gamesettings_C%d_D%d_S%d.cxb`, in `netproxyclass.cpp` |
| 0x4479dc | builds that filename |
| 0x2351780 | the network proxy class registry singleton |
| 0x1082d28 | reads the changelist that becomes the `C` in the filename |
| 0x1078d2c | consumes settings blocks; faults on a null virtual call at 0x1078d78 when a block is empty |
| 0x1074cf4 | reads the next member during deserialisation |
| 0x46eb98 / 0x46eb9c | literal `min=0`/`max=50` for `GameInfo.GetFileListOnGameStorage`, right after the `0x4479dc` filename build; see `field-semantics.md` |
| 0x13ca1d0 | client-side cap: refuses to call GetFileListOnGameStorage at all if asked for `max > 50` |
| 0x13d71dc | `PersistentStore.GetItem`'s `unknown` argument's only writer: zero-init in the request-task constructor |

### In the multiplayer program of 01.05

Runtime addresses in the `mp_scimitar_fin.elf` with the MD5 `45da115c…`. None of them holds for the disc build. What is
behind them is in [templar-grades.md](templar-grades.md), [leaderboards.md](leaderboards.md) and
[services.md](services.md).

| Address | What |
|---|---|
| 0x435e10 | the page of the templar pyramid, with the formula of the next score |
| 0x4362a8 | builds the rows of a leaderboard; 0x436358 and 0x43664c are for the four boards of the grades |
| 0x10e6e98 | the number of the week, from the time of the PlayStation Network |
| 0x24b6a8, 0x24b758 | the first hour of a week, and the start of a new one |
| 0x25ce6c | reads the statistics of the week and of the grades from the reply of `ReadPlayerStats` |
| 0x2733bc, 0x274d3c | writes the statistics of the week after a match, and the end of the match that calls it |
| 0x271030 | makes the report about a public match, protocol `0x76`; 0x78af34 writes it |
| 0x15da8c, 0x15e1b4 | session attribute `0x72` when a session is made, and in a search |
| 0x4d179c | the menu in which the player chooses the downloadable content, session attribute `0x70` |

## Source paths

The binaries retain their build paths, which name the subsystems:

```
d:/assassin/112/Soum2/ac2mp/code/soumission/...     multiplayer
d:/assassin/522/assassin/main/...                    single player
c:/ac2mp/code/soumission/extern/online/hermes/...    the Hermes service layer
```

Useful ones: `.../gamenet/replication/netproxyclass.cpp`, `.../onlineservices/facebook/`,
`.../onlineservices/uplaywin/`, `Client/SonyNP/`, `Common/KerberosEncryption.cpp`.

## Forge archives

The game data is in `.forge` containers with the ASCII magic `scimitar`. Entry names are stored in
the clear, so listing does not require decompression.

Worth knowing: **the settings archive is not in them.** All 38 archives, 40,650 entries, plus a
structural scan of every byte. It was only ever delivered by the server.
