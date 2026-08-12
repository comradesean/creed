# The settings archive

Before the lobby opens the client downloads its multiplayer configuration: game modes, abilities,
maps, scoring. This is the largest single thing the server sends and the format is layered.

## Finding it

The client looks the name up with `GameInfo.GetFileListOnGameStorage` and then fetches it with
`PersistentStore.GetItem`.

The name is built by the format string `gamesettings_C%d_D%d_S%d.cxb`, which sits in
`netproxyclass.cpp` at file offset **29820072** in `mp_scimitar_fin.elf`. The three numbers are the
client's **network replication schema version**, computed at runtime from its own class registry —
not content revisions. They differ per build:

| Build | Archive |
|---|---|
| PS3 `BLUS30537` v1.0 | `gamesettings_C50049_D50041_S6155.cxb` |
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

The reference archive holds 28 blocks totalling 57324 bytes in a 58484-byte file, with a trailer
identifier of `781866825`.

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

Every block is a compressed container:

```
u32  total uncompressed size
u64  magic 0x1004FA9957FBAA33
u16  version, 1
u8   compression, 2 for LZO2A
u32  maximum uncompressed chunk size, 0x8000
```

then chunks until the total is reached:

```
u8   flag, 1 on every chunk of the reference archive
u32  compressed size
u32  uncompressed size
u32  checksum
...  data
```

Both of the things previously unresolved here are now settled.

**The checksum is Adler-32 with an initial value of 0**, over the *compressed* chunk bytes:
`0x1075728` calls `lzo_adler32` at `0x10c6e9c` with `r3 = 0`. It had been ruled out because the
standard seed is 1; with 0 it matches all 37 chunks of the reference archive exactly. On the normal
decode path the client never inspects it — the codec is invoked without it — so writing zero is safe.
Writing the real value costs nothing and is what we should do.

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

**So an archive can be authored with no compressor whatsoever.** That was the barrier, and it is
gone.

The compression byte selects from a four-entry codec table at `0x2351280`, built at `0x107e4f8` and
indexed with no bounds check:

| Value | Codec | |
|---|---|---|
| 0 | `LZO1X_1` | decompressor `0x10c4b70`, textbook `lzo1x_decompress` |
| 1 | `LZO1X_999` | same decompressor as 0 |
| 2 | `LZO2A` | decompressor `0x10c6b48` — what the reference archive uses |
| 3 | `LZX` | a **stub**: returns success and writes nothing |

Values of 4 and above read a garbage function pointer.

`LZO2A` itself has been transcribed from `0x10c6b48` and verified: all 28 blocks and 37 chunks of the
reference archive decompress byte-identical to
[`../assets/gamesettings/`](../assets/gamesettings). It is an LSB-first bit stream — bit `0` emits a
literal, `1,0` a short match, `1,1` a long match, and the two bytes `20 00` end the stream.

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

The 28 decoded documents are in [`../assets/gamesettings/`](../assets/gamesettings).

Ten blocks are reflection documents like the above. The other ten pairs, `gamemode_*` and
`gamemodeparams_*`, are a **different hand-authored dialect** where game bricks are resolved by name
string rather than by hash.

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

Inherited members come from walking the base-class chain. Type codes are only partly verified: 3 is
one byte, 5 is two, 6 and 7 are four, 29 is a list, and codes above 15 appear on object-valued
members.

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

**Whether this matters is unproven.** Archives with and without the four affected modes both behaved
the same, but every one of those tests ran while the transport was dropping fragments, so none of the
results is trustworthy. The brick analysis itself came from the binary and stands; its relevance to
any observed failure does not.
