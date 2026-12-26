# Protocol inventory

> Paths under `internal` and `cmd` are those of the Go server. Once it is removed, they are in
> the tag `go-final`.

Every protocol either game binary registers, read out of the binaries rather than taken from
`ref/acb-rdv`'s `RMCP.cs`. This exists because that enum was the only source the identifiers in
`internal/rmc/protocol.go` ever had, and it is now known to be wrong
about at least one of them: it puts `AC2RomeLeaderboard` at `0x77`, and this build registers it at
`0x73` (see [`findings-log.md`](findings-log.md)). An enum that is wrong once cannot be trusted for
the rest, so the whole space was re-derived.

**A protocol the client never registers can never be called**, whatever an enum says about it. That
is the distinction this document adds and the reason it is worth keeping: it separates the twenty-nine
protocols that exist on this build from the eleven identifiers that are either compiled-in-but-inert
or pure invention.

> **Corrected on 2026-12-24.** The count for `EBOOT.elf` below is too low: it also registers through
> `SetProtocolID` (`0x745e50`), which this inventory missed: `0x01`, `0x0A`, `0x0B`, `0x0E`, `0x14`, `0x15`,
> `0x19`, `0x1D`, `0x1F`, `0x21`, `0x23`, `0x24`, `0x27`, `0x32` and `0x53`. See the
> [call audit](../research/notes/2026-12-24-call-audit.md), "Documents that say otherwise". The "Where" column below is therefore not
> complete for single player, and the counts of 29, 8 and 2 are the inventory's own.

## Which build, and why it matters

There are two builds and they do not have the same protocols. The disc executables are `APP_VER
01.00`; the 01.05 title update ships its own `mp_scimitar_fin.elf` and `scimitar_final.elf`, and
**that is what actually runs** — every capture in `runtime/logs` is the update. The tables below are
read from the disc build except where a row says otherwise, because that is where most of this
project's addresses come from; but the update adds at least one protocol the disc build has no trace
of (`0x76`, below), so "absent from the binary" is only ever a statement about the binary that was
searched. See [`binaries.md`](binaries.md) for both sets and their MD5s.

## How the identifiers were read

Both binaries assign a protocol identifier as a literal immediate in the instruction directly before
the registration call, which is what makes them readable at all:

| Binary | Helper | Signature | Sites | Literal in |
|---|---|---|---:|---|
| `EBOOT.elf` | `0x7410a8` | `(connection, protocolObject, protocolID)` | 5 of 5, but `0x745e50` registers more | `r5` |
| `mp_scimitar_fin.elf` | `0x1413914` (`SetProtocolID`) | `(protocolObject, protocolID)` | 16 of 42 | `r4` |
| `mp_scimitar_fin.elf` | `0x1407da8` (custom services) | `(…, protocolObject, protocolID)` | 8 of 9 | `r5` |

Each protocol object is identified by the `__FILE__` pointer its constructor hands `operator new` —
`AC2RomeLeaderboardProtocolDDL.h`, `RDVInterface.cpp` and so on — and corroborated by its method
dispatcher bounds-checking the method id against the count that protocol's DDL declares.

**The remaining 26 `SetProtocolID` sites do not introduce further protocols.** They are calls where
`r4` is the constructor's own incoming parameter rather than a literal — generic base-class
constructors reached through the classes already listed. What settles it is a count: the multiplayer
binary contains exactly 32 protocol class-name strings and 31 `*ProtocolDDL.h` headers, and every one
maps to an identifier in the table below. There is no unaccounted-for class to hide behind those
sites.

**Cross-check.** Twenty distinct protocols have been observed on the wire across every capture in
`runtime/logs`. Nineteen of them appear in the registered table below. The twentieth is `0x76`, which
is discussed at the end and is the single thing this trace did not resolve.

## Registered — 29 protocols

`SP` is `EBOOT.elf` (single player), `MP` is `mp_scimitar_fin.elf`.

| ID | Dec | Protocol | Where | Call site |
|---|---:|---|---|---|
| `0x01` | 1 | RemoteLogDevice | MP | `0x13f1048` |
| `0x03` | 3 | NATTraversalRelay | MP | `0x14c478c`, `0x14c47cc` |
| `0x0A` | 10 | Authentication (TicketGranting) | MP | `0x14092c0` |
| `0x0B` | 11 | Secure (SecureConnection) | MP | `0x1409164` |
| `0x0E` | 14 | GlobalNotificationEvent (Notification) | MP | `0x1409fb8` |
| `0x14` | 20 | Friends | MP | `0x14bb9f0` |
| `0x18` | 24 | PersistentStore | MP | `0x13d9fd4` |
| `0x19` | 25 | AccountManagement | MP | `0x1408b00` |
| `0x1D` | 29 | UbiAccountManagement | MP | `0x13ebc0c` |
| `0x1F` | 31 | News | MP | `0x13e8284` |
| `0x21` | 33 | UbiNews | MP | `0x13e6814` |
| `0x23` | 35 | Privileges | MP | `0x14c0574` |
| `0x24` | 36 | Tracking | MP | `0x13e0d24` |
| `0x27` | 39 | Localization | MP | `0x13e9a84` |
| `0x2A` | 42 | GameSession | MP | `0x14a3470` |
| `0x53` | 83 | SonyNP | MP | `0x1408f14` |
| `0x65` | 101 | PlayerStatistics | **SP** | `0x3717cc` |
| `0x6C` | 108 | PlayerStatistics | MP | `0x14a8d40` |
| `0x6D` | 109 | RichPresence | MP | `0x14a8cc4` |
| `0x6E` | 110 | Clans | MP | `0x14a8c48` |
| `0x6F` | 111 | TrackingExtension | **SP** | `0x45f63c` |
| `0x70` | 112 | MetaSession | MP | `0x14a8bcc` |
| `0x71` | 113 | GameInfo | MP | `0x14a8b50` |
| `0x72` | 114 | ContactsExtensions | MP | `0x14a8ad4` |
| `0x73` | 115 | AC2RomeLeaderboard | **SP** | `0x275abc` |
| `0x74` | 116 | HermesAchievements | MP | `0x14a8a58` |
| `0x75` | 117 | SocialNetworks | MP | `0x14a89c4` |
| `0x78` | 120 | UplayWin | **SP** | `0x45481c` |
| `0x79` | 121 | ACBProxyGameProfile | **SP** | `0x1d78b4` |

**`PlayerStatistics` is registered twice, under two identifiers.** `EBOOT.elf` gives it `0x65` and
`mp_scimitar_fin.elf` gives it `0x6C` — one class name, two builds, two numbers. That is where the
reference enum's "SinglePlayerStats" name for `0x65` comes from.

**They are not the same interface, though**, and an earlier version of this document said they were.
The single-player one declares exactly one method: its embedded DDL lists only `WritePlayerStats`,
and its dispatcher agrees, comparing the method id against `0x8001` and erroring on anything else
(`0x333e54`). The multiplayer one has six. Same class name, different DDL per build — so `0x65` needs
its own handler rather than being pointed at `0x6C`'s. See [`services.md`](services.md).

## Compiled in but never registered — 8

The class and its DDL header are both present in `mp_scimitar_fin.elf`, and no registration site
passes its identifier. **These cannot be called by this build.** An implementation of one is dead
code, not a gap.

| ID | Protocol |
|---|---|
| `0x12` | Health |
| `0x13` | Monitoring |
| `0x15` | MatchMaking (registered by `EBOOT.elf`, `0x75c724`, which sends nothing on it) |
| `0x17` | Messaging |
| `0x1B` | MessageDelivery |
| `0x20` | NewsAdmin |
| `0x28` | LocalizationAdmin |
| `0x2B` | GameSessionAdmin |

`Messaging` (`0x17`) is the one to be careful about: this server implements it (in
`internal/services/lobby.go`, as a stub returning empty lists) and it has never been called, which
now has an explanation rather than being a curiosity.

## Not present at all — 2

No class name, no DDL header, no registration, in any of the four binaries; `0x32` is an exception, as
its row says. These identifiers come
from `ref/acb-rdv`'s enum and describe something other than this title.

| ID | Name in the reference enum |
|---|---|
| `0x32` | MatchMakingExt. Wrong here: `EBOOT.elf` registers it at `0x75c730` and sends nothing on it |
| `0x7A` | ShopRenting |

`0x77` was in this class too until `AC2RomeLeaderboard` was moved to `0x73`; nothing registers 119.

## `0x76` Virgin: added by the title update

**This one is real, the reference enum's name for it is correct, and it exists only in 01.05.** It
is the reason the "which build?" section above is not a footnote.

`mp_scimitar_fin.elf` from the update carries a source path the disc build does not have anywhere:

```
d:/assassin/147/tu4/ac2mp/code/teamvip/source/scimitar/assassin2/online/virgin/VirginProtocolDDL.h
```

`tu4` is the title update. The identifier is read exactly as every other row in this document: the
update's registration helper `0x1445bd4` takes the protocol id in `r5`, and a thunk at `0x35b3a0`
calls it with a literal `li r5,118`. That is the same helper that registers the eight stock Hermes
protocols — 108, 109, 110, 112, 113, 114, 116 and 117, all from RDVInterface's initialisation
sequence at `0x14e7xxx`. Virgin is registered from its own site *outside* that sequence, which is
what a protocol bolted on by an update looks like.

Its constructor is `0x78b208` — a 60-byte object whose `operator new` is tagged
`VirginProtocolDDL.h` line 57 — and its dispatcher, vtable[23] at `0x78aec0`, **accepts exactly one
method**: it compares the method id against `0x8001` and errors on anything else. One method, which
is what every one of the 23 observed calls uses.

There is no embedded DDL tree for it, so the method and field names are not recoverable from these
binaries — a string search for them across all four comes back empty. The names now used
(`SendVirginInformation` and its fields) come from an outside documentation set,
`Phoenix-Assassins/acb-docs`, and were adopted only after the layout they describe was checked
against this project's own captures: all 19 recorded bodies are 44 bytes and decode with nothing
left over, and the fields agree with each other across the open/close pair and a finished match. See
[`services.md`](services.md) for that check. The body:

```
00000100  02000000  00000000  327032aa1f000000  0000000000000000  …
^ principal 65536                ^ start             ^ end (zero here)
```

The leading `u32` is the caller's own principal — `65536` from one console and `65537` from the
other, matching each session. Then a type word, a start timestamp, and an end timestamp that is zero
on the opening call and filled in on the matching closing one. An interval report, with no reading
methods anywhere to pair with it. Unlike `0x73`, this is telemetry in the plain sense.

---

Related: [`rmc.md`](rmc.md) for the framing and the method tables,
[`binaries.md`](binaries.md) for which binary is which and how addresses map to file offsets, and
[`findings-log.md`](findings-log.md) for the `0x73` derivation this method was validated against.
