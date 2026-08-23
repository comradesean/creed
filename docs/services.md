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

**This build only ever calls `Login`.** Both marshallers exist — `Login` at `0x141fd18` writes method
1, `LoginEx` at `0x141f8e8` writes method 2 — and the choice is one branch at `0x13fa8a4` on whether
a custom-data object is installed. The construction path that actually runs stores zero there
(`0x13f3bc8`), so the branch always takes `Login`. There is no login custom data on PS3, ever.

An earlier note here said the custom data was `UbiAuthenticationLoginCustomData` on PC and a
PlayStation Network ticket on PS3. Both halves are wrong for this title.
`UbiAuthenticationLoginCustomData` is **dead code**: no pointer to the class name exists anywhere in
the data segment, so nothing can reference it, and the name survives only as text inside the DDL
reflection blob. The network ticket does not travel on login at all — it arrives on
`Secure.RegisterEx`.

**The username is the cached PlayStation Network online ID**, copied sixteen bytes at a time from a
global at `0x13efec0`. So the name a player logs in with and the `npOnlineID` in their ticket agree by
construction rather than by coincidence — worth knowing before treating a match between them as
evidence of anything.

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

Answer from the registered account when this principal has one, and otherwise synthesise it from the
PlayStation Network identity. Report it as **existing and complete**: anything else sends the client
into an account creation or profile completion flow with nowhere to go — unless you mean to, which is
how the link app is reached. See [accounts.md](accounts.md) for registration and for
`ACB_UBI_ACCOUNT_LINKED`, which chooses between the two.

Whether the account reports itself *linked* is the single boolean that decides between the overlay and
the sign-in screen, so it must agree with reality within one call: an account that says it is unlinked
immediately after being created produces "Uplay could not be initialized".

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
1     Allow to play online          1004  Helmschmied Drachen Armor
1000  Trajan's Market               1005  Harlequin
1001  the Aqueducts                 1006  Officer
```

The identifiers are an enum in the multiplayer binary, `PlayerProgressionManager::KeyIDs` at
`0x2234b08`: `PLAY_ONLINE` 1, `LGS01`–`LGS04` 1000–1003, `SKIN01`–`SKIN04` 1004–1007, `UPLAY` 1008.
So **1002, 1003, 1007 and 1008 exist and we do not grant them.** No comparison against any privilege
identifier could be found in the code, so what privilege 1 gates and when is *not* established; see
[field-semantics.md](field-semantics.md).

1000, 1001, 1004, 1005 and 1006 are Animus Project Update 3.0 / The Da Vinci Disappearance content —
two Templar Lairs, an armor skin and two of the update's six new multiplayer characters (the other
four, Dama Rossa, Knight, Marquis and Pariah, have no identified identifier). `ACB_GRANT_*` (see
`.env.example`) grants any of these five, plus the Online Pass, to every account at registration.

## News, 0x1F

**GetChannelsByTypes** and **GetNewsHeaders** return a count and that many items; empty is accepted.
**GetNumberOfNews** returns a single count, and it gates everything: the news manager's state machine
short-circuits to idle when the count is zero, so a zero count means the client never asks for headers.

This is the **title menu's** news, not only the multiplayer lobby's. `EBOOT.elf` registers `0x1F` at
`0x75EEE8` (tagged `src/Client/NewsClient.cpp`) and `0x21` at `0x761D1C`; the main menu raises
`RequestNewsItem`, and the engine answers with `DisplayNewsItem`. Both binaries consume the same reply,
so one correct header serves the title menu and the lobby's news page together.

A **NewsHeader** is laid out as the client's decoder reads it -- the chain `0x7483C4` → `0x75DF44`,
where each call to the primitive reader at `0x6E7F48` names its own width:

```
u32 u32 u32 u32 u32     five, not four
DateTime                one 8-byte value, not three
u32 u32
String                  drawn by the title menu
String                  decoded, not read on this screen
String                  opened by LinkNewsItem
```

**This is not the shape the PC reference server writes** -- that one has four `u32`s, a string in the
middle and three DateTimes -- and a reply in the reference's shape is misread from its fifth field
onwards. The fifth `u32` and the two after the DateTime are not yet understood and go out as zero.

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

An empty list means nothing redeemed. The entitlements that gate *multiplayer* content come through
`Privileges` instead; these codes gate single-player unlocks.

The list is read from the player database, which is also what the Uplay browser overlay writes to
when it sells a reward over HTTP. A purchase is never handed back to the game in band — it re-asks
here at the next boot — so this call is the only path by which one reaches the game. See
[uplay.md](uplay.md).

**`mp_scimitar_fin.elf` never registers `0x78`** — `EBOOT.elf` does, at `0x45481c`. So this is
answered to the single-player executable, not to the lobby. Only three fields are read at all
(platform code, purchased, and the reward's own code) and an empty list is harmless; see
[field-semantics.md](field-semantics.md).

**Method 7** takes a culture name and returns the actions the player can complete to earn units —
the same structure as `GetRewards` minus the reward type, with a third string on each platform entry
whose purpose is unknown. Methods 9 and 11 are also implemented. None of the three has a recovered
name; their reply shapes were read from the overlay's decoder. See [uplay.md](uplay.md).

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

The part identifiers are named in [field-semantics.md](field-semantics.md): part 5 is Sessions
Played, 13 and 14 are All-Time Kills and Deaths, and part 1 is experience on statistic 1 but elapsed
time on statistics 10 and 11. Eight of the twenty-five are derived figures the interface recomputes
and never displays.

**Set the present flag to 1 and return non-zero figures.** Zeros throughout appear to read as the
player having no statistics at all rather than statistics that are zero, and the client responds by
restarting the entire lobby load. Part 1 means experience on one statistic and elapsed time on
another, distinguished by which statistic is being read — though the part identifiers overall are
the reference author's inference and are *not* corroborated by the PS3 binary.

**SendPlayerStats** should be accepted even if discarded; refusing it makes the client treat the end
of a match as a failure.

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

This vocabulary is the client's own, recovered by enumerating every call site of its `addAttribute`
helper at `0x15bd208` and reading back the identifier each passes.

| ID | Meaning | |
|---|---|---|
| 0 | **reserved** — the search's query mode, never a session property | established |
| 3 | maximum **public** slots | established |
| 4 | maximum **private** slots | established |
| 5 | currently occupied public slots | established |
| 6 | currently occupied private slots | established |
| 0x32 | free public slots, `3 − 5` — the client derives this itself | established |
| 0x33 | free private slots, `4 − 6` — likewise | established |
| 0x64 | opaque caller value; not a checksum despite the old name -- echoed back unexamined | id only |
| 0x65 | map | id only |
| 0x66 | the local player's level **band** | established |
| 0x67 | the fourth match-quality axis, beside country and level band; the data it carries is unidentified | id only |
| 0x68 | ISO-3166 country index, into the 110-entry table at `0x021aa12c` | established |
| 0x69, 0x6A | minimum and maximum level **band** | established |
| 0x6B | constant 1 | value only |
| 0x6C | game mode | established |
| 0x6D | required free public slots: mode capacity less party size | established |
| 0x6E | session type | inferred |
| 0x6F | a boolean owned by Hermes | type only |
| 0x70 | — | id only |

**Three identifiers previously listed here do not exist.** `7` ("is private"), `0x62` ("currently
occupied slots") and `0x72` ("NAT type") appear at no attribute write site and in no read loop. They
came from the PC community server. `0x72` is almost certainly a protocol identifier misread as an
attribute — `0x72` is `ContactsExtensions`.

**There is no privacy flag.** Privacy is the slot split: a private session puts its capacity in the
private pool (4) and leaves the public one (3) at zero. The client's own writer has three branches,
logging `PUBLIC`, `RANKED` and `PRIVATE`, and the only difference between them is which of 3 and 4
receives the count.

**All four of 3, 4, 5 and 6 must be present.** `0x13aa680` scans for each and logs a specific
complaint per miss — "max public slot not found", "max private slot not found", and so on — before
deriving `0x32` and `0x33` from them.

**Levels are bands, not levels.** `0x66`, `0x69` and `0x6A` carry an index into the table at
`0x020d1520`:

| Band | 0 | 1 | 2 | 3 | 4 | 5 | 6 |
|---|---|---|---|---|---|---|---|
| Levels | 0–5 | 6–10 | 11–20 | 21–40 | 41–50 | 51–1000 | above all |

**CreateSession(GameSession session)** takes a type identifier and a property list, and returns the
key identifying the new session:

```
u32  type identifier
u32  session identifier
```

Fill in the level bounds when the client omits them, or its own session will not match its own
search query — and fill them with **0 and 6**, the band span meaning "no restriction", which is what
the client itself emits for an unrestricted search. A plausible-looking level range such as 1 to 50
would match nothing at all.

**AddParticipants(GameSessionKey key, qlist&lt;u32&gt; public, qlist&lt;u32&gt; private)** returns nothing. The
host calls it immediately after creating a session, to place itself in it, so do not also add the
host during creation or the occupied slots are counted twice.

**RegisterURLs(qlist&lt;StationURL&gt; urls)** returns nothing. Note it carries **no session key**: the
addresses belong to whichever session the caller hosts. This publishes what a joining player is
eventually handed, and is the last thing the server does before two peers talk directly.

**LeaveSession** and **AbandonSession** take a session key and return nothing.

### Discovery — the shapes, recovered but not yet implemented

The response dispatcher is `0x14a3db0`, whose 23-entry jump table at `0x014a3e44` is indexed by
method − 1. The request encoders are `0x14a2a60` (method 6) and `0x14a4f58` (method 7).

A **search result** (decoder `0x14a3608`) is:

```
u32     type identifier
u32     session identifier
u32     host principal
u32     count, then that many strings   -- the host's URLs
u32     count, then that many { u32 id, u32 value }   -- attributes
```

Note the attribute pair is two plain `u32`s here, not the variant used elsewhere.

```
GetSession     (6)  request:  u32 A, u32 B
                    response: exactly one search result, with no count

SearchSessions (7)  request:  u32 A, u32 B, u32 count, count x { u32 id, u32 value }
                    response: u32 count, then that many search results
```

**The query is a flat list of equality pairs.** There is no comparison operator, no range and no
result limit anywhere in the request — the encoder writes nothing else.

`A` is hardcoded to 1 (`0x13b6020`). `B` is the query mode, attribute 0 lifted out of the property
list at `0x13b607c`; the client refuses to issue the search at all while it is still zero
(`0x13b49b8`). Neither has a recoverable name — no DDL type names survive for the GameSession types.

**There is no NAT-compatibility filter on search results.** The client probes connectivity itself
afterwards, launching `TaskRDV2_QOS` and `TaskRDV2_ProbeSession` once a search returns.

## NATTraversalRelay, 0x03 — confirmed, shape unknown

**The identifier is confirmed, by the same recipe that settled `SonyNP`** (see
[`methodology.md`](methodology.md) §2.3): `mp_scimitar_fin.elf` has 42 calls to `SetProtocolID`
(`0x1413914`), and two of them, at `0x14c478c` and `0x14c47cc`, load `li r4,3`. The `operator new`
immediately between them (`0x14c47a4`) takes its `__FILE__` argument from a TOC slot that resolves to
the string `src/Common/NATTraversalRelayProtocol.cpp` — read directly out of the binary, not
inferred. This is now a fact, not a guess: protocol `0x03` is `NATTraversalRelay`.

**The method shapes are not confirmed.** No DDL tree exists for this protocol in any of the three
binaries (checked all three; see §2.2's limit), so there is no packet-free way to recover method IDs
or bodies the way there was for `SonyNP`. `ref/acb-rdv`'s `NATTraversalService.cs` has a full
implementation — protocol ID **3**, matching the binary exactly — describing a two-method
introduction handshake:

- **Method 1, `RequestProbeInitiation`** (client→server): `qlist<string> TargetUrls`, empty response.
  The server looks up which of those URLs belongs to a currently-connected client.
- **Method 2, `InitiateProbe`** (server→client, not a response — a server-initiated request on the
  same protocol): one `StationUrl`, the *original caller's* address, sent to whichever target was
  found connected.

This shape is **inferred, not fact**: it comes from the PC reference server alone, with no PS3-binary
or wire corroboration yet. Per this project's own standard for that source (§1, "misleads by being
another build"), a response copied from `ref/acb-rdv` has worked before and been wrong before, and
this one hasn't been tested either way. This server's transport layer already anticipates exactly
this mechanism — `internal/rmc/message.go`'s `Codec.EncodeRequest` doc comment: *"The server calls
into the client for notifications and for NAT probe initiation"* — unused so far.

**Next step to move this from inferred to confirmed:** capture a real two-player session-join attempt
(`capture.md`) and check it with `cmd/tools/capscan` for protocol `0x03` traffic, the same way any
other call's shape gets settled against the live client.

## Not yet implemented

A player can host a session and play. Finding somebody else's is what remains:

- `GameSession.SearchSessions` (7) and `GetSession` (6) — shapes above, handlers not written
- `GameSession.SendInvitation` (12) and the accept, decline and cancel calls
- `GameSession.GetInvitationsReceived` (14) — lists a player's pending invitations by session type
  and result range; *inferred, not fact*, from `ref/acb-rdv`'s `GameSessionService.cs` (method
  dispatch and request/response shape), with no PS3-binary or wire corroboration yet
- `GameSession.MigrateSession` (4) — surviving the host leaving
- `NATTraversalRelay` (0x03) — introducing two peers so they can reach each other; protocol ID
  confirmed, method shapes inferred only, see above
- `GlobalNotificationEvent` (0x0E) — server-initiated messages, which nothing currently sends
- `RichPresence` (0x6D) — confirmed registered by `mp_scimitar_fin.elf` (see
  [field-semantics.md](field-semantics.md)'s "Register-taking call sites"), no handler written and
  no method shapes recovered from the binary yet; `ref/acb-rdv`'s `RichPresenceService.cs` is the
  only shape reference available

`MatchMaking` (0x15) and `MatchMakingExt` (0x32) are the older Rendez-Vous discovery protocols; this
title appears to use `GameSession` instead, but that is not confirmed.

`MessageDelivery` (0x1B) and `Virgin` (0x76), which `ref/acb-rdv` also implements, were checked
against `mp_scimitar_fin.elf` and are out of scope the same way: no register-taking construction site
resolves to either id (see field-semantics.md), and neither class name is wired to anything live in
this binary — `MessageDelivery`'s source strings are present but never loaded through any TOC slot,
and no string mentioning `Virgin` exists in the binary at all. Confidence **medium** that both are
PC-only, on the same footing as `MatchMaking`/`MatchMakingExt` above.
