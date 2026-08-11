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

There is **no element count**. The directory ends at the first record whose name is not a name, which
is the trailer, whose name field holds a decimal number. A real block name never begins with a digit.

The reference archive holds 28 blocks totalling 57324 bytes in a 58484-byte file, with a trailer
identifier of `781866825`.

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

Two things are unresolved and stated as such. The **checksum** is not CRC-32, not Adler-32, and not a
byte sum of either form of the data; whether the client verifies it is unknown. And whether **flag 0
means stored** was never confirmed — it would matter, because no LZO2A implementation exists in Go.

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
