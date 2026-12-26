# RMC, the call layer

Quazal's remote method call protocol. One message sits inside the decrypted payload of a DATA packet,
or spans several when longer than 963 bytes.

## Framing

```
u32  size            length of everything that follows
u8   protocol        bit 7 set on requests
                     low 7 bits are the protocol, or 0x7F meaning a u16 follows
u16  protocol        only when the low 7 bits were the 0x7F escape
```

Then for a request:

```
u32  call identifier
u32  method identifier
...  arguments
```

and for a response:

```
u8   success
     on success:  u32 call identifier, u32 method identifier | 0x8000, results
     on failure:  u32 error code, u32 call identifier
```

The call identifier lets the client match a response to its request. Bit 15 on the method identifier
marks a response; strip it when reading and set it when writing.

**A failed response still carries the call identifier.** Omitting it leaves the client waiting for a
timeout rather than failing the call.

## Primitive types

All little endian.

| Type | Encoding |
|---|---|
| `u8`, `u16`, `u32`, `u64` | as written |
| `bool` | one byte |
| `string` | u16 length **including the terminator**, then the characters, then a NUL |
| `buffer` | u32 length, then bytes |
| `qBuffer` | u16 length, then bytes |
| list | u32 element count, then the elements |
| `datetime` | u64, bit-packed, see below |
| `StationURL` | a string, see [bootstrap.md](bootstrap.md) |
| `AnyData` | a class-name string, then a u32-length buffer holding the encoded object |

Strings are single-byte characters, effectively Latin-1 rather than UTF-8. An empty string is a
length of one followed by the terminator.

A date is packed rather than an epoch offset:

```
second | minute<<6 | hour<<12 | day<<17 | month<<22 | year<<26
```

## Protocol identifiers

The `0x01`–`0x32` range is stock Rendez-Vous. `0x65` and above are Ubisoft additions: the "Hermes"
layer and per-title extensions.

| ID | Protocol | | ID | Protocol |
|---|---|---|---|---|
| 0x01 | RemoteLogDevice | | 0x2A | GameSession |
| 0x03 | NATTraversalRelay | | 0x2B | GameSessionAdmin |
| 0x0A | Authentication | | 0x32 | MatchMakingExt |
| 0x0B | Secure | | 0x65 | SinglePlayerStats |
| 0x0E | GlobalNotificationEvent | | 0x6C | HermesPlayerStats |
| 0x12 | Health | | 0x6D | RichPresence |
| 0x13 | Monitoring | | 0x6E | Clans |
| 0x14 | Friends | | 0x6F | TrackingExt |
| 0x15 | MatchMaking | | 0x70 | MetaSession |
| 0x17 | Messaging | | 0x71 | GameInfo |
| 0x18 | PersistentStore | | 0x72 | ContactsExtensions |
| 0x19 | AccountManagement | | 0x73 | AC2RomeLeaderboard |
| 0x1B | MessageDelivery | | 0x74 | HermesAchievements |
| 0x1D | UbiAccountManagement | | 0x75 | SocialNetworks |
| 0x1F | News | | 0x76 | Virgin |
| 0x20 | NewsAdmin | | 0x78 | UplayWin |
| 0x21 | UbiNews | | 0x79 | ACBProxyGameProfile |
| 0x23 | Privileges | | 0x7A | ShopRenting |
| 0x24 | Tracking | | | |
| 0x27 | Localization | | | |
| 0x28 | LocalizationAdmin | | | |
| **0x53** | **SonyNP** — PlayStation 3 only | | | |

`0x53` is **SonyNP**, and it exists only on the console build; the PC community server has no such
protocol and its enumeration skips straight from `0x32` to `0x65`. The identifier is not inferred:
`SonyNPClient.cpp` line 551 constructs the client at `0x1408ee4` and calls `SetProtocolID(83)` at
`0x1408f14`. See [field-semantics.md](field-semantics.md) for how the client uses it and what a
correct reply contains.

Protocol identifiers can be read straight out of `mp_scimitar_fin.elf`: `0x1413914` is
`SetProtocolID(u8)` — `stb r4,24(r3); blr` — and the constant appears in the `li r4,N` before each
of its call sites. The table in [field-semantics.md](field-semantics.md) lists them. On the **01.05**
build the same function is `0x1451740` (found by that signature, since no address carries across the
relink), and a second entry point at `0x14458e4` takes the id as a *parameter* and forwards it.

**Not every protocol the client speaks is registered this way.** Between them those two cover the ids
`0, 1, 3, 10, 11, 14, 20, 24, 25, 29, 31, 33, 35, 36, 39, 42, 83` — 43 and 34 call sites
respectively. **`0x72` (ContactsExtensions) is in neither**, and 114 is never stored as a byte into
any object field, yet the Go server logged dozens of `RetrieveGameSessionFromContact` calls per session.
So at least one protocol id reaches the client as *data* rather than as a compiled constant, and
enumerating `SetProtocolID` call sites is not a complete census of what the client can call. See
**PN-5** in [play-now-lifecycle.md](play-now-lifecycle.md).

`ACBProxyGameProfile` is the Facebook link. The console never contacts Facebook; everything goes
through Ubisoft's proxy.

## Method identifiers

Method identifiers are the **one-based declaration order** of a protocol's methods in its DDL
definition. For the protocols with a definition embedded in the game binary these are exact; see
[`ddl/`](ddl) and [binaries.md](binaries.md).

Recovered from the binaries:

**ACBProxyGameProfile (0x79)** — 1 `RegisterSaveGame`, 2 `GetACPLAssassins`, 3 `GetACPLCash`,
4 `GetACPLCollections`, 5 `GetACPLContracts`, 6 `GetACPLLandmarks`, 7 `UpdateAssassins`,
8 `UpdateContracts`, 9 `UpdateSaveGame`

> **Which protocols this build can actually speak** is enumerated, with the registration call site
> for each, in [`protocol-inventory.md`](protocol-inventory.md). Several identifiers listed in this
> document's table are compiled into the client but never registered, and so can never be called.

**AC2RomeLeaderboard (0x73)** — 1 `SubmitStats`, 2 `GetFriendScores`, 3 `GetPlayerRanks`,
4 `GetRanksCount`, 5 `GetRanks`, 6 `GetRanksNearPlayer`. The id is `0x73` on this build, read from
the registration site at `0x275abc` in `EBOOT.elf`; `ref/acb-rdv`'s `RMCP.cs` says `0x77`, and
nothing in this game's binaries registers 119. See `findings-log.md` — the same caution applies to
every other id in this range, all of which came from that enum.

**SonyNP (0x53)** — 1 `LookupSceNpIds`, 2 `LookupPrincipalIds`

```
LookupSceNpIds(list<u32> pids) -> map<u32, qBuffer> npids
```

The buffer is a 36-byte `SceNpId`. The client calls this immediately after `ReadPlayerStats`, to
resolve the principal identifiers that response carried.

**TrackingProtocol3 (0x24)** — 1 `SendTag`, 2 `SendTagAndUpdateUserInfo`, 3 `SendUserInfo`,
4 `GetConfiguration`

**TrackingExtension (0x6F)** — 1 `GetTagConfiguration`

**PlayerStatistics (0x65)** — 1 `WritePlayerStats`

**AccountManagement (0x19)** — 27 methods, 1 `CreateAccount` through 27 `LookupOrCreateAccount`

Observed on the wire or taken from the PC community server, where no definition is embedded:

| Protocol | Methods |
|---|---|
| Authentication (0x0A) | 1 `Login`, 2 `LoginEx`, 3 `RequestTicket` |
| Secure (0x0B) | 1 `Register`, 4 `RegisterEx` |
| NATTraversalRelay (0x03) | 1 `RequestProbeInitiation`, 2 `InitiateProbe` (server to client) |
| GlobalNotificationEvent (0x0E) | 1, server to client only |
| Friends (0x14) | 4, 5, 6, 7, 9, 12 `GetDetailedList`, 13 `GetRelationships` |
| Messaging (0x17) | 3 `GetMessagesHeaders`, 5 `RetrieveMessages` |
| PersistentStore (0x18) | 4 `GetItem` |
| UbiAccountManagement (0x1D) | all nine: 1 `CreateUbiAccount`, 2, 3 `GetAccount`, 4 `UbiSignin`, 5, 6, 7, 8, 9. Only 1, 3 and 4 have recovered names; 6/7/8 are the registration validation cascade (username, password with username, e-mail) and 5 and 9 are answered by shape. **No handler here may return an error, except method 4**, which refuses a sign-in with `0x80090004` ([port note](../research/notes/2026-12-24-message-port.md)) -- an unhandled `0x1D` error is fatal to the client's sequencer. |
| News (0x1F) | 2 `GetChannelsByTypes`, 8 `GetNewsHeaders`, 10 `GetNumberOfNews`. Called by **both** binaries; `EBOOT.elf` registers it at `0x75EEE8` and it drives the title-menu news. |
| UbiNews (0x21) | 1 `GetNewsChannel` |
| Privileges (0x23) | 1 `GetPrivileges` |
| Localization (0x27) | 2 `SetLocaleCode` |
| GameSession (0x2A) | 1 `CreateSession`, 2 `UpdateSession`, 4 `MigrateSession`, 5 `LeaveSession`, 6 `GetSession`, 7 `SearchSessions`, 8 `AddParticipants`, 9 `RemoveParticipants`, 12 `SendInvitation`, 14 `GetInvitationsReceived`, 17 `AcceptInvitation`, 18 `DeclineInvitation`, 19 `CancelInvitation`, 21 `RegisterURLs`, 23 `AbandonSession` |
| HermesPlayerStats (0x6C) | 2 `SendPlayerStats`, 3 `ReadPlayerStats`, 4 `ReadStatsLeaderboardByRange`, 5 `ReadStatsLeaderboardByRangeForPlayer`, 6 `ReadStatsLeaderboardByPlayerNames`. The three leaderboard names are Ubisoft's own, pinned from the update build's assert strings to the marshallers' method-id writes; see [leaderboards.md](leaderboards.md). Method 7 = `ReadStatsLeaderboardFromSlidingTable` is inferred and apparently dead — a response case exists, no caller does. |
| GameInfo (0x71) | 5 `GetFileListOnGameStorage` |
| UplayWin (0x78) | 5 `GetRewards`, 7 `GetActions`, 8 `SetActionCompleted`, 9 `SetActionsCompleted` (the actions list), 11 `GetUserToken` (the token that the overlay sends as an HTTP header, see [uplay.md](uplay.md#authentication-on-the-rest-surface)). No name is in the programs: those of 7, 8, 9 and 11 are the ones we use; 9's layout is read from the decoder and its fields inferred from `GetRewards`. |

## Result codes

Success is a specific non-zero value; failures have the high bit set, with the facility in bits 16-30
and a facility-specific code in the low 16.

| Code | Meaning |
|---|---|
| `0x00010001` | success |
| `0x80010009` | access denied |
| `0x80030063` | not authenticated |
| `0x80030064` | invalid username |
| `0x80030065` | invalid password |
| `0x80120003` | invalid session key |
| `0x80120006` | no public slot left |
| `0x80120007` | no private slot left |
| `0x8012000A` | not a session participant |

Facilities, in order: Protocol, SystemComponent, Transport, RendezVous, PythonCore, GameSession,
UbiAuthentication, Privilege, Tracking, Friends.
