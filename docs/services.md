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

```
string  account identifier      u32     gender
string  username                string  country code
string  password, empty         bool    opt in
u32     status basic            bool    third party opt in
bool    missing information     string  first name
bool    recovering password     string  last name
bool    pending deactivation    string  preferred language
string  email                   u32     count of external accounts
u64     date of birth
bool    exists
```

On PS3 the player has no Ubisoft account unless they linked one, so synthesise it from the
PlayStation Network identity. Report it as **existing and complete**: anything else sends the client
into an account creation or profile completion flow with nowhere to go.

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

## TrackingExt, 0x6F

**IsTrackingSessionActive()** returns a single `bool`. Reporting false stops the client gathering
statistics nobody will read.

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
       u32     tag, 0x2E5FF0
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

where a value is:

```
u32     figure
u64     unknown
u64     unknown
string  unknown, empty
u8      flag
```

**Set the present flag to 1 and return non-zero figures.** Zeros throughout appear to read as the
player having no statistics at all rather than statistics that are zero, and the client responds by
restarting the entire lobby load. Part 1 means experience on one statistic and elapsed time on
another, distinguished by which statistic is being read.

**SendPlayerStats** should be accepted even if discarded; refusing it makes the client treat the end
of a match as a failure.

## Not yet implemented

`MatchMaking` (0x15), `GameSession` (0x2A), `NATTraversalRelay` (0x03) and
`GlobalNotificationEvent` (0x0E) are what remains between this and a playable match. The session
methods are listed in [rmc.md](rmc.md).
