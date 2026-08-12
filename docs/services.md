# Services

Every call the client makes before matchmaking, in roughly the order it makes them, with the layout
of each request and response.

Types are as defined in [rmc.md](rmc.md). A response of "nothing" means an empty body, not an error.

## The order

Call identifiers reveal the sequence. Identifiers are allocated once and reused when the client
retries, so seeing the same one repeatedly means it is retrying rather than progressing.

```
 8  Authentication.Login                 22  Authentication.Login  (telemetry port)
13  Authentication.RequestTicket         24  UbiAccountManagement.GetAccount
16  Secure.RegisterEx                    25  GameInfo.GetFileListOnGameStorage
                                         26  PersistentStore.GetItem
27  Localization.SetLocaleCode           30  News.GetNewsHeaders
28  UbiNews.GetNewsChannel               31  HermesPlayerStats.ReadPlayerStats
29  News.GetChannelsByTypes
```

Privileges, UplayWin and TrackingExt also appear, earlier and less often.

## Authentication, 0x0A

**Login(string username)** and **LoginEx(string username, AnyData customData)**

The custom data names how the player authenticated: `UbiAuthenticationLoginCustomData` on PC,
a PlayStation Network ticket on PS3. Neither can be verified.

Response: see [authentication.md](authentication.md).

**RequestTicket(u32 source, u32 target)** returns a result code and a ticket buffer.

## Secure, 0x0B

**RegisterEx(list&lt;StationURL&gt; urls, AnyData loginData)**

The client publishes the addresses peers can reach it on. The login data is a `SonyNPTicket`.

```
u32         result code
u32         connection identifier
StationURL  the address we observed the client connecting from
```

**Report the observed address, not the one the client claimed.** A client behind NAT reports a
private address and cannot know its public one; the server can see it. This is the foundation of the
peer handoff.

## UbiAccountManagement, 0x1D

**GetAccount()**, no arguments. Asked *before* the settings archive; refusing it stops the client.

One `UbiAccount`, then a separate `bool`. Written out in order, so the two are not confused:

```
string  account identifier
string  username
string  password, empty
u32     status basic
bool    missing information
bool    recovering password
bool    pending deactivation
string  email
u64     date of birth
u32     gender
string  country code
bool    opt in
bool    third party opt in
string  first name
string  last name
string  preferred language
u32     count of external accounts, then that many: u32, string, string
---
bool    exists          -- a second return value, after the account
```

On PS3 the player has no Ubisoft account unless they linked one, so synthesise it from the
PlayStation Network identity. Report it as **existing and complete**: anything else sends the client
into an account creation or profile completion flow with nowhere to go.

None of the account's own fields is tested by the multiplayer executable — it decodes the whole
structure into a temporary and destroys it. See [field-semantics.md](field-semantics.md) for the
decode addresses and for the one field, `exists`, whose consumer was not found.

## GameInfo, 0x71

**GetFileListOnGameStorage(u32 min, u32 max, string name)**

```
u32  count
     per file: string name, u32 size
```

Echo the requested name back. The size must match what `PersistentStore` will actually deliver.

## PersistentStore, 0x18

**GetItem(u32 unknown, string name)**

```
buffer  contents
bool    success
```

This is the settings archive, around 41–58 KB, so it fragments. See [game-data.md](game-data.md).

## Localization, 0x27

**SetLocaleCode(string locale)** returns nothing.

## Privileges, 0x23

**GetPrivileges()** returns a collection keyed by identifier:

```
u32  count
     per entry: u32 key, u32 identifier, string description
```

**Cannot be empty.** Privilege 1, "Allow to play online", is what permits online play at all. The
rest are downloadable content, and granting them makes that content available to everyone:

```
1     Allow to play online          1004  Ezio's Helmschmied Drachen Armor Skin
1000  Trajan Market Map             1005  Harlequin
1001  Aqueduct Map                  1006  Officer
```

The identifiers are an enum in the multiplayer binary, `PlayerProgressionManager::KeyIDs` at
`0x2234b08`: `PLAY_ONLINE` 1, `LGS01`–`LGS04` 1000–1003, `SKIN01`–`SKIN04` 1004–1007, `UPLAY` 1008.
So **1002, 1003, 1007 and 1008 exist and we do not grant them.** No comparison against any privilege
identifier could be found in the code, so what privilege 1 gates and when is *not* established; see
[field-semantics.md](field-semantics.md).

## News, 0x1F

**GetChannelsByTypes** and **GetNewsHeaders** return a count and that many items; empty is accepted.
**GetNumberOfNews** returns a single count.

## UbiNews, 0x21

**GetNewsChannel()** returns a single channel, not a list, so there is no empty answer:

```
Gathering  the channel
string     name
string     class name
string     locale
bool       subscribable
```

Values that work, taken from the reference server: gathering identifier 2, owner the caller, maximum
participants 64, participation policy 9, flags 1, description `Description`, name `Name`, class name
`UbiNews`, locale `en-US`, not subscribable.

The class name matters — the client may construct the object from it.

A `Gathering` is Quazal's base type for anything players congregate around, and recurs for game
sessions:

```
u32  identifier            u32  policy argument
u32  owner principal       u32  flags
u32  host principal        u32  state
u16  minimum participants  string description
u16  maximum participants
u32  participation policy
```

Participation policies are numbered from one: Open, Group, OnInvitation, PasswordProtected,
CapabilityBased, three unknowns, then NewsChannelDefault at 9.

## UplayWin, 0x78

**GetRewards()** returns redeemable items:

```
u32  count
     per reward: string code, string name, string description, u32 value,
                 string reward type, string game code,
                 u32 platform count, per platform: string code, bool purchased
```

An empty list means nothing redeemed. The entitlements that actually gate content come through
`Privileges` instead.

**`mp_scimitar_fin.elf` never registers `0x78`** — `EBOOT.elf` does, at `0x45481c`. So this is
answered to the single-player executable, not to the lobby. Only three fields are read at all
(platform code, purchased, and the reward's own code) and an empty list is harmless; see
[field-semantics.md](field-semantics.md).

## TrackingExt, 0x6F

**GetTagConfiguration(string pid)** returns a single `bool`, `isVIP`.

Not `IsTrackingSessionActive()`, and not argument-less: the client sends the principal identifier as
a decimal string. The embedded DDL in `EBOOT.elf` names the method, and `0x442718` builds the
argument with `"%llu"`.

**`mp_scimitar_fin.elf` never registers `0x6F`** either. `false` suppresses a category of telemetry
tags and gates nothing the lobby needs.

## HermesPlayerStats, 0x6C

**ReadPlayerStats(list&lt;StatQuery&gt; queries, list&lt;string&gt; players)**

A query is a statistic identifier and the parts of it wanted:

```
u32  statistic identifier
u32  part count, then that many u32 part identifiers
```

A real request asks for three statistics with 27, 27 and 1 parts, for one named player.

The response **must mirror the shape of the request** — one container per player, one entry per
query, one entry per requested part. Fewer leaves the client reading past the end of its buffer.

```
u32  container count
     per container:
       u32     principal identifier of this player  (we send 0x2E5FF0)
       string  player name
       u32     entry count
         per entry:
           u32  statistic identifier
           u32  unknown, zero
           u32  unknown, zero
           u32  part count
             per part:
               u8     part identifier
               value  first value
               u8     present flag
               value  second value
               value  third value
           u64  timestamp, packed
```

where a value is a **variant**, whose last byte says which payload is live:

```
int32   integer value
int64   long value
double  floating value
string  string value
u8      type   0 empty | 1 int32 | 2 int64 | 3 or 4 double | 5 string
```

We send type 1 throughout, so only the `int32` is ever read; the long and floating fields we copy
from the reference are dead. See [field-semantics.md](field-semantics.md) for the jump table that
establishes this, and for what the container's principal identifier does — the PS3 client feeds it
straight back to `SonyNP.LookupSceNpIds` on protocol `0x53`, which the PC reference has no notion of.

**Set the present flag to 1 and return non-zero figures.** Zeros throughout appear to read as the
player having no statistics at all rather than statistics that are zero, and the client responds by
restarting the entire lobby load. Part 1 means experience on one statistic and elapsed time on
another, distinguished by which statistic is being read — though the part identifiers overall are
the reference author's inference and are *not* corroborated by the PS3 binary.

**SendPlayerStats** should be accepted even if discarded; refusing it makes the client treat the end
of a match as a failure.

## SonyNP, 0x53

PlayStation 3 only. **Not implemented, and it currently blocks the sequence** — the client alternates
`ReadPlayerStats` and this call for as long as we answer it with an error.

**LookupSceNpIds(list&lt;u32&gt; pids)**

```
u32  count
     per entry: u32 principal identifier, qBuffer SceNpId (u16 length, then 36 bytes)
```

The client asks this to turn the principal identifiers it received in `ReadPlayerStats` into
PlayStation Network online IDs, so it can show names. A principal the reply omits comes back as a
zeroed `SceNpId` rather than an error.

## SonyNP, 0x53

Console-only, which is why the PC community server has no such protocol.

**LookupSceNpIds(qlist&lt;u32&gt; pids)** returns a map of principal to PlayStation Network identity:

```
u32  count
     per entry: u32 principal, qBuffer identity
```

The identity is a 36-byte `SceNpId`: a sixteen-byte name, a terminator, three bytes of padding, then
eight bytes of options and eight reserved. The client copies nine words and never consults a length,
so a shorter buffer is read past.

Omitting a principal is not an error; the client inserts a zeroed identity on a miss.

## ContactsExtensions, 0x72

**RetrieveGameSessionFromContact(u32 sessionType, qlist&lt;string&gt; names)** reports which contacts are
in a game:

```
u32  count
     per contact: string name, u32 principal, bool, bool,
                  then the session as a search result
```

Only contacts actually in a session appear, so a shorter reply than the request is normal.

## GameSession, 0x2A

Matchmaking. A session is described entirely by numbered properties rather than named fields, so
those identifiers are its vocabulary:

| ID | Meaning |
|---|---|
| 3 | maximum public slots |
| 7 | is private |
| 0x62 | currently occupied slots |
| 0x64 | settings archive checksum; the client sends the archive's trailer identifier |
| 0x65 | map |
| 0x69, 0x6A | minimum and maximum player level |
| 0x6C | game mode |
| 0x6E | session type |
| 0x72 | NAT type |

**CreateSession(GameSession session)** takes a type identifier and a property list, and returns the
key identifying the new session:

```
u32  type identifier
u32  session identifier
```

Fill in the level bounds when the client omits them, or its own session will not match its own
search query.

**AddParticipants(GameSessionKey key, qlist&lt;u32&gt; public, qlist&lt;u32&gt; private)** returns nothing. The
host calls it immediately after creating a session, to place itself in it, so do not also add the
host during creation or the occupied slots are counted twice.

**RegisterURLs(qlist&lt;StationURL&gt; urls)** returns nothing. Note it carries **no session key**: the
addresses belong to whichever session the caller hosts. This publishes what a joining player is
eventually handed, and is the last thing the server does before two peers talk directly.

**LeaveSession** and **AbandonSession** take a session key and return nothing.

## Not yet implemented

A player can host a session and play. Finding somebody else's is what remains:

- `GameSession.SearchSessions` (7) and `GetSession` (6) — discovery
- `GameSession.SendInvitation` (12) and the accept, decline and cancel calls
- `GameSession.MigrateSession` (4) — surviving the host leaving
- `NATTraversalRelay` (0x03) — introducing two peers so they can reach each other
- `GlobalNotificationEvent` (0x0E) — server-initiated messages, which nothing currently sends

`MatchMaking` (0x15) and `MatchMakingExt` (0x32) are the older Rendez-Vous discovery protocols; this
title appears to use `GameSession` instead, but that is not confirmed.
