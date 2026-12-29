# Services

Every call the client makes before matchmaking, in roughly the order it makes them, with the layout
of each request and response.

**[protocol/reference.md](protocol/reference.md) is the authority for layouts.** It is generated from
the classes that the server and its tests use. The tables below were written by hand for the old
Go server; where the two differ, the reference is right.

Types are as defined in [rmc.md](rmc.md). A response of "nothing" means an empty body, not an error.

## The order

Call identifiers reveal the sequence. Identifiers are allocated once and reused when the client
retries, so seeing the same one repeatedly means it is retrying rather than progressing.

```
 8  Authentication.Login                 22  Authentication.Login  (the Tracking pseudo-user)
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

**RequestTicket(u32 source, u32 target)** returns a result code and a ticket buffer. The source
principal must be the one that logged in on this connection; anything else is refused with
`Core::AccessDenied`, and so is a request from a connection that has not logged in. See
[authentication.md](authentication.md).

## Secure, 0x0B

**RegisterEx(list&lt;StationURL&gt; urls, AnyData loginData)**

The client publishes the addresses peers can reach it on. The login data is a `SonyNPTicket`. With
`ticket_trust = "enforce"` it decides whether the call is refused
([strict mode](authentication.md#strict-mode)).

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

Answer from the stored account when this principal is linked to one, with an empty password and gender 0. For
everybody else the reply has the identifier only, and `exists` is false, which sends the client to its
sign-in screen. With `sign_in_screen = false` under `[accounts]`, or if the database fails, such a player is
said to have an account with the name of the player.

The other calls make an account (1), sign in (4), show the privacy statement (5) and check a name (6), a
password (7) and an e-mail (8); 9 gets an empty list of countries. None but 4 may be answered with an error. 2
and 10 are in no recording, and the server does not know them. See [accounts.md](accounts.md) for all of it.

Whether the account reports itself *linked* is the single boolean that decides between the overlay and
the sign-in screen, so it must agree with reality within one call: an account that says it is unlinked
immediately after being created produces "Uplay could not be initialized".

None of the account's own fields is tested by the multiplayer executable — it decodes the whole
structure into a temporary and destroys it. See [field-semantics.md](field-semantics.md) for the
decode addresses. The consumer of `exists` is in the overlay, `UPlayBrowser.ppu.elf` 1.0 `0x13bb0c`:
false is an ordinary answer, and how the registration screens are reached ([port note](../research/notes/2026-12-24-message-port.md)).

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

**GetPrivileges(string locale)** returns a collection keyed by identifier. It was once recorded as
without arguments; every captured request holds a locale code ([port note](../research/notes/2026-12-24-message-port.md)):

```
u32  count
     per entry: u32 key, u32 identifier, string description
```

**No entry has been shown to permit online play.** Privilege 1 is named "Allow to play online", but
`PLAY_ONLINE` is never tested in either program, and the code behind 1000 to 1008 reads the local save
and not this reply. An earlier text here said that 1 permits online play and that the list cannot be
empty; the first is refuted and nothing backs the second ([port note](../research/notes/2026-12-24-message-port.md), "Privileges do not
permit online play"). The rest are named after downloadable content:

```
1     Allow to play online          1004  Helmschmied Drachen Armor
1000  Trajan's Market               1005  Harlequin
1001  the Aqueducts                 1006  Officer
```

The identifiers are an enum in the multiplayer binary, `PlayerProgressionManager::KeyIDs` at
`0x2234b08`: `PLAY_ONLINE` 1, `LGS01`–`LGS04` 1000–1003, `SKIN01`–`SKIN04` 1004–1007, `UPLAY` 1008.
So **1002, 1003, 1007 and 1008 exist too**, and what they unlock is not known. No comparison against any privilege
identifier could be found in the code; see
[field-semantics.md](field-semantics.md).

1000, 1001, 1004, 1005 and 1006 are Animus Project Update 3.0 / The Da Vinci Disappearance content —
two Templar Lairs, an armor skin and two of the update's six new multiplayer characters (the other
four, Dama Rossa, Knight, Marquis and Pariah, have no identified identifier).

The server gives each player what the database holds for that player, by number. A privilege belongs to the
player and not to the Ubisoft account. The description is the name in the enum, such as `LGS01`, or the
number itself if the enum lacks it. If the database fails or the call cannot be read, the list is empty,
as refusing this call strands the client. To grant some to every player who makes a Ubisoft account:

```toml
[game]
granted_privileges = [1000, 1004]
```

They are given when the account is made, so a player who has one already gets nothing from a change here. To give
some to one player: `python -m acb grant privilege` ([guide](players-and-accounts.md#extras-units-and-rewards)).

## News, 0x1F

**GetChannelsByTypes**, **GetNewsHeaders** and **GetNewsMessages** (method 9, below) return a count
and that many items; empty is accepted.
**GetNumberOfNews** returns a single count, and it gates everything: the news manager's state machine
short-circuits to idle when the count is zero, so a zero count means the client never asks for headers.

This is the **title menu's** news, not only the multiplayer lobby's. `EBOOT.elf` registers `0x1F` at
`0x75EEE8` (tagged `src/Client/NewsClient.cpp`) and `0x21` at `0x761D1C`; the main menu raises
`RequestNewsItem`, and the engine answers with `DisplayNewsItem`. Both binaries consume the same reply,
so one correct header serves the title menu and the lobby's news page together.

**One feed, every reader, and they cannot be told apart.** News requests name the channel that
`UbiNews.GetNewsChannel` published, with type 2: 277 captured ones name recipient 2, and 6 name
recipient 1, from when channel 1 was published ([port note](../research/notes/2026-12-24-message-port.md), "News, statistics and Uplay").
Nothing in the request names which screen is asking. The surfaces cannot be served different items, and
**every screen receives every item**. What each one does with them differs, and that is the client's
own presentation:

- the **scrolling ticker** runs all the titles together into one line;
- the **single-player title menu** rotates through them, one at a time;
- the **news screens** list them.

**The page size is not a surface signature — it follows the count.** `GetNumberOfNews` is answered
first, and the client then asks for exactly that many headers: `count=1` was followed by `size=1`,
and `count=3` by `size=3`, in the same session an hour apart. The fixed sizes of 10 and 20 also
appear, from callers that do not ask the count first. Two earlier readings here were built on the
sizes instead — that a page of 1 identified the ticker, and that the ticker therefore showed only the
first item — and both were wrong. Every `size=1` before 2026-08-24 simply meant this server had one
item to publish.

What is published comes from `news.json` in the folder of the setting `server.assets`, so
`runtime/assets/news.json` by default. The server (`src/acb/formats/news_file.py`) reads it at
each call and compares its contents, so an edit needs no restart:

- **An item** has a `title`, and may have a `body` (else the title), a `link` (else a line that says there
  is none) and a `date` in UTC: `2026-08-23`, `2026-08-23 14:30` or RFC 3339. Without one it is dated
  a day before the call. Texts go out as UTF-8.
- **Left out, with a warning, and the others stay:** an item without a title, with a value of the wrong
  kind or a bad date, or with a date in the future. The last one appears by itself once its time has come.
- **The list ends** before the item that would bring it over 945 bytes, at 55 bytes for each item and the
  length of its texts in UTF-8. That is what one packet holds — a fragmented reply that never completes
  is one of the two known ways to hang this client on a loading screen.
- **An empty list**, `"items": []`, takes the news away.
- **A file that is missing, damaged, not in UTF-8, larger than 64 KB, or with items of which none can be
  shown** changes nothing while the server runs: the items from before stay. At the start, a missing file
  means no news until there is one, and a damaged one stops the start.
- **The id** of an item is its place among the items that are published, from 1.

`python -m acb check` says what is wrong with the file.

**Several items work, and so does editing them mid-session.** A three-item feed published on
2026-08-24 appeared as three posts, each drawing its own title and its own authored date (22/08,
23/08 and 24/08); a date written with a time (`2026-08-23 09:30`) is accepted and displayed as the
day alone. The file was edited while the server ran and the change went out on the next request
without a restart. The client fetches bodies only for items it does not have: on that reload it
asked `GetNewsMessages` for ids `[2 3]`, having kept item 1 from before. This was seen with the Go server;
for this one only tests show it.

**The list follows the order it is sent in, not the dates.** Reordering the file reorders the screen
while the dates stay attached to their own items, so a date is display text and the sequence is the
server's to choose. Whoever writes the news controls what is read first by putting it first.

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

### Method 9 — GetNewsMessages

**Implemented 2026-08-23, with both sides read out of the multiplayer binary's own code.** This call
was refused for months because its response shape was unknown; it is now the fourth News method this
server answers. Every address below is a **runtime** address in the disc build (file offset +
`0x10000`), read with `powerpc64-linux-gnu-objdump` from the decrypted ELFs
[binaries.md](binaries.md) records.

**The request is a `qlist<u32>` of news item identifiers — established.** The marshaller at
`0x13e82f0` in `mp_scimitar_fin.elf` writes method 9 into the call (`li r4,9` at `0x13e8598`,
through the same method-id writer `0x1416c30` that `Login` uses) and hands its one parameter to the
list writer at `0x1ad1fe8`, which writes the list's count as a `u32` and then each node's `u32`
value. The one game call site (`0x4c4f80`) fills that list from the news manager's own header
record, so the identifiers are the ones `GetNewsHeaders` minted. The observed `01000000 01000000`
is therefore count 1, identifier 1: reading 1 of the two this section used to record, and the
identifier experiment designed to separate them is no longer needed.

**The response is a `qlist<NewsMessage>`, and a NewsMessage is a NewsHeader plus one string —
established.** The client's response dispatch at `0x13e78b4` switches on `methodID - 1` (jump table
at `0x13e78e0`) and routes method 9 to `0x13e7a2c`, whose list reader `0x1ad255c` reads a `u32`
count and then, per element, the reader at `0x13e6c14`:

```
0x1417378   five u32s at +4..+20, one 8-byte DateTime at +24,
            two u32s at +32/+36, strings at +40/+44
0x13e6bc0   + string at +48          this far is a NewsHeader
0x13e6c14   + string at +52          the NewsMessage
```

Each primitive read names its own width (`0x1446898` is `Read(stream, dst, elemSize, count)` here;
`0x1494370` is the qString reader), and the fixed fields match the NewsHeader layout above
one-for-one — the message *is* the header re-sent with its fourth string attached. `EBOOT.elf`
carries the identical decoder — dispatch `0x75e90c`, method-9 case `0x75ea44`, list reader
`0x191d970`, element reader `0x75def0` (parent `0x748a74`, qString reader `0x750460`, primitive
`0x6f6e58`) — a second reader family over the same classes that names exactly the widths the
`0x7483C4` chain already cited, so the two binaries and the two chains all agree.

For the other methods the same dispatch settles in passing: methods 1–5 return a `qlist` of
channels, 6 and 7 return a bool, 8 the header list, 10 a single `u32` — each matching what this
server already sends.

**Two things are inferred, not read.** The *name* GetNewsMessages: no method-name string survives in
either binary, but the class is named — `NewsMessage` and `NewsMessageDDL.cpp` sit in the DDL name
pool (file offsets `0x1d1e758`, `0x1d1e7c8`) — and the number is the standard Quazal News DDL's
`GetNewsMessages` slot. And the fourth string's *purpose*: nothing that draws it has been found, but
the completion event is named `OnlineEventGetNewsBodiesFinished` (file offset `0x1ce2128`, event 0x28
in the table at `0x22a69f0`), and a header-plus-one-string fetched immediately after the headers is a
body by every available signal. This server publishes the item's text there — the only text it has,
and an empty string is the one alternative known to be dangerous.

`ref/acb-rdv` still has nothing to offer here: its `NewsService.cs` implements methods 2, 8 and 10
only, re-checked 2026-08-23.

**What the server answers**: the subset of requested identifiers it actually minted (`1..count` of
the published items on its own channel), each as the identical header fields plus the text as body;
unknown identifiers are omitted and an unknown-only or empty request gets an empty list. Whether the
body ever reaches a screen has still never been observed — what is established is that the reply now
parses cleanly instead of being refused.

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

**GetRewards(u32 offset, u32 count, string sortExpression, string cultureName)** returns redeemable
items. It was once recorded as without arguments; all 58 captured requests carry them ([port note](../research/notes/2026-12-24-message-port.md)):

```
u32  count
     per reward: string code, string name, string description, u32 value,
                 string reward type, string game code,
                 u32 platform count, per platform: string code, bool purchased
```

An empty list means nothing redeemed. The entitlements that gate *multiplayer* content come through
`Privileges` instead; these codes gate single-player unlocks.

The list has every reward that the player's Ubisoft account owns, with `purchased` true and the platform
`PS3`. The texts come from `uplay/catalog.json` in the folder that `server.assets` names; a reward that the
catalog lacks has only its code. A player without an account owns nothing. **The reply is never an error:**
if anything fails, the list is empty, and the game finds the rewards at its next start.

The Uplay browser overlay writes to the same table when it [sells a reward](uplay.md#buying-a-reward) over HTTP. A purchase is never handed back to the game in band — it re-asks
here at the next boot — so this call is the only path by which one reaches the game. See
[uplay.md](uplay.md).

**`mp_scimitar_fin.elf` never registers `0x78`** — `EBOOT.elf` does, at `0x45481c`. So this is
answered to the single-player executable, not to the lobby. Only three fields are read at all
(platform code, purchased, and the reward's own code) and an empty list is harmless; see
[field-semantics.md](field-semantics.md).

The other calls. None has a recovered name; their reply shapes were read from the overlay's decoder. An
action is the same structure as a reward minus the reward type, with a third string on each platform entry
whose purpose is unknown.

| Method | Sends | Answered with |
|---|---|---|
| 7 `GetActions` | culture name | The whole catalog of actions once after the player made an account, and else an empty list. [Only that difference is read](accounts.md#the-welcome-page-and-why-it-needs-a-memory) |
| 8 `SetActionCompleted` | action code, culture name | That action, completed. An unknown code comes back alone and pays nothing |
| 9 `SetActionsCompleted` | list of action codes, culture name | The whole catalog, with what the account has done |
| 11 `GetUserToken` | nothing | A token of 32 characters, new each time. An empty string if the connection has not registered as a player, or if `ticket_trust = "enforce"` finds no proof of who it is. **Never an error**, which would end the start of the overlay |

An action pays its award once for each Ubisoft account, however often it is reported. For a player without an
account, or if the database fails, 8 and 9 are answered all the same and nothing is stored. The game sends
all codes again at its next sign-in. See [uplay.md](uplay.md).

**What the token is for.** The overlay asks for it at `0x1366c8` and keeps the reply at `RVOS+4`. A later step of
its start (`0x16a924`) hands it to the download module (`0xdf2f0`), and `0x196200` sends it as the HTTP header
`Token`. This was read in `UPlayBrowser.ppu.elf` 1.0, and seen on the wire on 2026-12-25: all web requests have it
but the first two, the [downloads of the package](uplay.md#authentication-on-the-rest-surface). The server keeps
only a hash of each token, in memory. A connection has at most one. It ends with the connection, and before that if
the connection signs in as another player, or if a registration ends what an earlier one had proved with a PSN
ticket. A registration that proves the same player again leaves it.

## TrackingExt, 0x6F

**GetTagConfiguration(string pid)** returns a single `bool`, `isVIP`.

Not `IsTrackingSessionActive()`, and not argument-less: the client sends the principal identifier as
a decimal string. The embedded DDL in `EBOOT.elf` names the method, and `0x442718` builds the
argument with `"%llu"`.

**`mp_scimitar_fin.elf` never registers `0x6F`** either. `false` suppresses a category of telemetry
tags and gates nothing the lobby needs.

## Virgin, 0x76

A report that the multiplayer game makes about each public match. **Added by the 01.05 title update** —
the disc build has no trace of it (see [`protocol-inventory.md`](protocol-inventory.md)). It is only
sent for sessions whose menu says "Everyone" (`0x102cd0`, addresses here are of mp 01.05), so ranked and private matches
should send none. That is inferred.

**SendVirginInformation(...)** — one method, returning nothing. Its dispatcher accepts exactly one
method id and errors on anything else, matching every call observed.

| Type | Name |
|---|---|
| `uint32` | pid |
| `uint64` | sessionID |
| `datetime` | begin |
| `datetime` | end |
| `bool` | host |
| `bool` | hasQuit |
| `int32` | uniquePlayerMax |
| `int8` | gameMode |
| `int8` | platform |
| `int32` | score |
| `int32` | killNumber |

**The layout is confirmed against every captured body**: all 19 are exactly 44 bytes and decode with
nothing left over, which is what a wrong field width would fail — it would still parse and would not
land on the end. The values agree with each other too, and that is what identifies the fields rather
than merely fitting them:

- an **opening** report carries `begin` with `end` zero and no outcome;
- a **closing** report repeats the same `pid`, `sessionID` and `begin` with `end` filled. In all nine
  pairs of the recorded bodies `begin` is the same;
- three closing reports, all from one console, have `hasQuit` set. They send 4 as `gameMode` and 0 as
  `uniquePlayerMax`, whatever the opening report said. 4 is no sign of quitting: it is the number of Wanted, which a
  finished match of Wanted sends too. Who quits has left the mode, and the game then takes its default, probably
  the first in its list (`0x107264`);
- `platform` is always 0, a fixed number in the program (`0x271124`);
- `uniquePlayerMax` counts who was added to the scoreboard (`0xace864`), so who leaves and comes back may count twice;
- a finished match carries `score` 3450 and `killNumber` 2, on a report where `host` is true.

The name and field names came from an outside documentation set (see below); the confirmation above
is from this project's own captures.

The server keeps one row for each match in `match_reports`:

- **The key is the player, `sessionID` and `begin`.** Session numbers start again with the server, and
  the recorded bodies have number 3 for two matches. The Go server left `begin` out of the key, so the
  second match replaced the first.
- **The second report of a match replaces the first.** One with `hasQuit` leaves `gameMode` and
  `uniquePlayerMax` as they were.
- **The newest 100 reports of a player are kept.** An older one goes when the next is stored.
- `begin` and `end` are stored as the packed numbers that arrived: nothing reads them back, and the
  packing could still turn out to be another one. A number above 2^63 - 1 is negative in the database,
  whose integers are signed.

The report is always stored for the player who sent it, whatever `pid` says. One that names another
player is logged as `statistics.of_another`. The reply is an empty success also if the report cannot be
read or stored.

**This is telemetry in the plain sense.** There are no reading methods to pair with it, and nothing
in the game consumes what is stored. But it has to be answered at once: while a report waits, the game leaves out the
next one (`0x271074`).

## SinglePlayerStats (PlayerStatistics), 0x65

**`PlayerStatisticsProtocol` as the single-player build registers it**, and not the same interface as
[HermesPlayerStats](#hermesplayerstats-0x6c) despite the shared class name. `EBOOT.elf` registers it
as 101 (`0x65`) at `0x3717cc`; `mp_scimitar_fin.elf` registers a protocol of the same name as 108
(`0x6C`). The single-player one declares **exactly one method** — its embedded DDL says so and its
dispatcher agrees, comparing the method id against `0x8001` and erroring on anything else
(`0x333e54`). The multiplayer one has six. They must not be wired to each other.

**WritePlayerStats(int32 boardId, uint32 pid, std_list&lt;Statistic&gt;)** — declared as returning
nothing, so the client reads no reply.

Each `Statistic` is fourteen bytes, flat, with no structure header:

| Type | Name |
|---|---|
| `int8` | propertyId |
| `int32` | valueInt |
| `string` | valueString |
| `float` | valueFloat |
| `int8` | typeValue |
| `int8` | writePolicy |

The captured request is 1020 bytes and the layout accounts for every one of them: a 12-byte header
plus 72 entries of 14. Properties are numbered 1 to 72, contiguous.

**All three value fields are kept, not just the integer.** Property 3 carries a float (about
`0.1113`) while property 30 carries an integer (`2`), in the same call on the same board, and
`typeValue` varies in a way that has not been shown to select between them. The string field has
never been seen filled. Until which field a property uses is established, discarding two of the three
would be discarding the evidence needed to work it out.

The server keeps one row for each property of a board, always for the caller, whatever `pid` says.
A property that is not sent stays, and the write policy is stored and not applied. A player can have 5,000
properties; the capture has 72. New ones beyond that are left out, and the known ones are still replaced. The
same number holds for the parts of the multiplayer statistics, in a table of their own. A value whose text has
more than 256 characters is not stored either, and an earlier one stays. In the capture all texts are empty.

**The request names a player and the server does not take its word for it.** Unlike the leaderboard
submissions, this body carries an explicit `pid` — `65536` in the capture, matching the session on
the same connection. The row is filed under the session's principal regardless; a request naming
someone else is logged as worth seeing rather than obeyed.

`single_player_statistics` holds one row per property, **replaced** on each write rather than appended.
That is the opposite of `challenge_scores` and for the opposite reason: the client sends its whole set
every time, as its own current totals, so each call is a complete picture rather than an event.
`writePolicy` is recorded and deliberately not applied — the multiplayer meaning (2 replaces, 0 adds
a delta) has not been shown to hold here, and nothing reads these back.

**Why this one is interesting beyond itself.** It is the only channel on which the single-player game
reports its own progress, and it is the most plausible input from which Uplay action completion would
have been derived server-side: `UplayWin`'s `Unknown7` and `Unknown9` both return per-platform
`completed` flags *from the server*, and no call in any capture has ever reported a completion to us.
See [`uplay.md`](uplay.md).

## AC2RomeLeaderboard, 0x73

The single-player leaderboard service. **The id is `0x73`, not the `0x77` `ref/acb-rdv`'s `RMCP.cs`
assigns** — `EBOOT.elf` registers this protocol at `0x275abc` with a literal `li r5,115`, through
the same helper (`0x7410a8`) and the same instruction sequence that registers `TrackingExtension`
as 111, `UplayWin` as 120 and `ACBProxyGameProfile` as 121, all three of which this server already
answers correctly on the wire. Nothing in the binary registers 119. The full derivation, and the
caution it raises about the rest of the Hermes range, is in
[`findings-log.md`](findings-log.md).

**SubmitStats(uint32 missionType, qlist<uint32> friendIDs, uint32 timeInMilliseconds)** — declared
as returning **nothing**, and the client behaves accordingly: it fires and never looks. Every
captured call sends an empty friend list, so the body is a flat 12 bytes.

This is the burst of 23 calls that used to appear in the logs as `Protocol(0x73).method1
UNIMPLEMENTED`. It arrives just after the Project Legacy sync (`UpdateSaveGame` /
`UpdateAssassins` / `UpdateContracts`), on the single-player connection, and the client's cadence is
identical whether the call errored or not — which the DDL now explains, rather than merely being
consistent with.

**All six methods are implemented**, in `src/acb/services/challenges.py`.

`SubmitStats` is stored for the caller: the request names no player. The reply is an empty success in
every case, also if the call cannot be read or the score not be stored. A lost score is logged as
`statistics.challenge_not_stored`. Somebody who is no stored player, such as the telemetry user, stores
nothing.

`missionType` is the number of the board, and it decides what the figure is:

| Board | The figure | Better is | Logged |
|---|---|---|---|
| below 100 | a time, most likely in 1/100 s | lower | 7–31, with 2265–9210 |
| 100 and above | points | higher | 103–107, with 35–792 |

The DDL's name `timeInMilliseconds` is wrong for both. The direction is proven: the game sorts the friends' rows
and its own by this rule (`0x2761a0`, `0x1302fa4`), and has a way to submit for each kind (`0x21da98`,
`0x21e360`). So is the calculation of a time, ticks / 30000 * 100. That 30000 ticks are a second is
inferred. Which mission belongs to which number is not known: it is authored in the game's data.

The game sends its saved best, also after a worse result. The submissions are kept in `challenge_scores`, and
the best of each player is only found when a board is read. Of one player and board the best and the newest 99
others stay. A board shows only the best, so that changes none. A player can have scores of 1,000 different
boards; one for a new board beyond that is not stored. Of the friend list only the length is kept.
The list holds the principals of the PSN friends, but is empty until the player has opened the menu of the
missions.

The five reading methods answer from that table:

| Method | Answers with |
|---|---|
| `GetFriendScores` | the named players' rows as `StatboardEntry`, without a rank |
| `GetPlayerRanks` | the named players' rows as `LeaderboardEntry`, with their rank on the whole board |
| `GetRanksCount` | how many players have a score on the board |
| `GetRanks` | one page, by the request's `ResultRange`, whose offset counts from 0 |
| `GetRanksNearPlayer` | `count` rows around one player, moved to stay inside the board |

- **Each player is on a board once**, with their best figure. Named players come in the order of the
  board, not of the request.
- **Of equal figures the one that was set first is ahead**, so nobody loses a rank to somebody who
  matches it later. The Go server compared when each player had first submitted *any* figure.
- **The rows hold real principals**, unlike those of `HermesPlayerStats`. Each is a stored player, so a
  `LookupSceNpIds` for it finds a name.
- More than 256 rows or named players are refused.

**What the game does with these replies** was read from the program, `EBOOT.elf` 1.0. No call of a reading
method was ever recorded, so a live test is still missing:
[live test 3](../research/notes/live-test-3.md), part 7. The addresses, and what is only inferred, are in
[the note on the replies](../research/notes/2026-12-25-challenge-replies.md).

- The layouts above are those of its decoders.
- It shows the rank that we send, and drops a row of a page unless `offset < rank < offset + size + 1`. So ranks
  count from 1.
- A player whose score we do not have gets a row that the game makes itself, behind the last one. It relies on
  `GetRanksCount` being the last rank.
- The name is the only text of a row. The game asks for the identity of a principal only when the player opens
  the card of a row.
- An empty board and a missing player are normal: the game shows the player's own row.
- **If the database fails, the reading methods answer with an error**, and the failure is logged as
  `server.storage_failed`. An empty board would show the player as first of one. After an error the
  game shows its own row too, but has a dialog for it. That the dialog says that the server is not
  available is inferred.

The menu that sends these calls is `VRMissionsMenu`. That it is the "Animus Virtual Training Program" of the
single-player game is inferred.

Two choices are ours, as 1.0 cannot send `GetFriendScores` and `GetRanksNearPlayer`: the first follows the
order of the board, and the second gives a player without a score the top of it.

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
       u32     principal identifier of this player  (the player's real principal, resolved by
                                                     name from the account store; zero when the
                                                     name resolves to no account, which the client
                                                     treats as "no lookup to do")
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

**What the layout above calls unknown is known since.** The two zeros of an entry are its leaderboard
rank and a float that is never stored, and the "present flag" is the write policy, which nothing reads
on receipt ([leaderboards.md](leaderboards.md), [field-semantics.md](field-semantics.md), [port note](../research/notes/2026-12-24-message-port.md)).

**Return non-zero figures.** Zeros throughout appear to read as the
player having no statistics at all rather than statistics that are zero, and the client responds by
restarting the entire lobby load. Part 1 means experience on one statistic and elapsed time on
another, distinguished by which statistic is being read — though the part identifiers overall are
the reference author's inference and are *not* corroborated by the PS3 binary.

**SendPlayerStats** should be accepted even if discarded; refusing it makes the client treat the end
of a match as a failure. So the reply is an empty success also for one that cannot be read, or that the
server cannot store.

The server stores it, all of one call or nothing:

- **Statistic 1, experience, is added** to what is stored, every part of it, and stops at
  4,294,967,295. The game keeps no lifetime total of it and sends what the match earned. A negative
  value is left out and logged: as an unsigned number it would put the player at the maximum for good.
- **The matches of a week are added too**, by the same rules: parts 2 and 3 of statistics 2, 12, 22 and 32,
  which only version 1.05 sends. Part 2 is always 1, and part 3 is 1 if the match made the score of the
  week better, else 0 (writer `0x2733bc` of 1.05). Both come with write policy 0, as experience does. That 0
  means "add" is inferred. Part 1, the score, is a total.
- **These counts are of one week.** Part 1 of statistic 4 is the number that the game gives the week. The first
  result of a newer week makes the counts begin with it, and a result of an older one then changes nothing in
  statistics 2, 4, 12, 22 and 32. What each player did in a week is also kept apart, for the templar grades, if
  the number is that of this week or the last one, in UTC. A result with another number is logged. It is
  stored, but for these five statistics if the player has a week that is this one or the last.
  After a match that is none of the best three of the week, 1.05 leaves statistic 4 out (branch at `0x273510` in the
  writer). Then the match counts for the week that it comes in, and the score of that week stays.
  Within a week no group's score goes down: a lower one that comes late replaces neither it nor its best matches.
  A client that finds the same number of an earlier year goes on from those matches, which is the game's own: it stores
  no year.
  In some years two neighbouring weeks have the same number, a mistake of the game's own function: first those
  of 2029-12-31 and 2030-01-07. The game then does not begin its best three again, so they count in both
  weeks, and a result of the first that comes in the second counts for the second.
- **Making the grades of a week** writes parts 1 to 8 of statistics 3, 13, 23 and 33, and sets the counts to 0
  for who has not played since. A result of that week which comes later changes neither. When it happens is our own
  rule. [The templar grades](templar-grades.md) tells how they are calculated, and which rules are the game's.
  It happens once a week, at the time in UTC that `server.templar_update` sets: Monday at 00:00 by default, as soon as
  the week is over. The weeks that ended while the server was off are made up for at its next start, in order. A
  database that has never had grades made catches nothing up.
- **The templar grades are not taken from a client**: statistics 3, 13, 23 and 33 are left out and logged. No
  version sends them by itself. This is our own rule.
- **Everything else replaces** what is stored. The game sends totals: it adds the match to what
  `ReadPlayerStats` gave it. So a wrong figure that the server sends becomes permanent.
- Parts that were not sent stay. If a part comes twice, the last one counts.
- Only the `int32` of a value counts, elsewhere as an unsigned number. The long and double members are
  leftovers of the game's memory. A part of another type than 1 is left out.
- The write policy changes nothing. The client sends 0 for what is added and 2 for the rest. Another one is
  logged, as it would be the first sign that these rules are wrong.

**Known limit:** a packet that is sent again counts once. But if the game sends a result again as a new
call, for example after a reconnect, its experience is added twice, and so are its matches of the week: the call has
nothing to tell the two apart. We have not seen the game do that.

If the database cannot be read, `ReadPlayerStats` is refused instead of answered with zeros.

### The leaderboard reads, methods 4–6

The PROGRESSION → LEADERBOARDS screens. [leaderboards.md](leaderboards.md) is the full account —
where the names and layouts come from, what was observed on the console, and what is still inferred;
this is the shape reference.

Every request opens with the board: a `(statistic, part)` pair, the same vocabulary
`ReadPlayerStats` speaks. The statistic is the menu (11 ranked, 10 player, 3/13/23/33 for the
templar-grade children) and the part is the column being ranked.

**ReadStatsLeaderboardByRange(u32 statistic, u32 part, u32 firstRank, u32 count, i32, i32)** —
method 4, WORLDWIDE's page fetch: ranks `firstRank` through `firstRank+count-1`, **1-based**. The
observed call is `(11, 2, 1, 20, 0, 0)`, the first twenty rows of All-Time Score.

**ReadStatsLeaderboardByRangeForPlayer(u32 statistic, u32 part, string name, u32 count, i32, i32)**
— method 5, in two shapes. With count 1 — every filter sends it before fetching the board — it is
the named player's own row. With count > 1 it is the ME button: the window of the board around the
player, which must cover their page to its end or the client hangs on "Update in progress...";
this server pads short boards with blank placeholder rows to satisfy it. The whole account is in
[leaderboards.md](leaderboards.md), "The ME button".

**ReadStatsLeaderboardByPlayerNames(qlist&lt;(u32 statistic, u32 part)&gt;, qlist&lt;string&gt;
names)** — method 6, the FRIENDS filter: the client resolves who the player's friends are and names
them, the player included, and the server ranks only that set. Names with nothing on the board get
no element rather than an invented one.

The two trailing `i32`s on methods 4 and 5 are hard-zeroed by the client's wrappers on every path;
what a non-zero value would mean is not determined, so they are read past and never acted on.

All three reply with the **same container `ReadPlayerStats` returns** — the leaderboard methods
share its element decoder — then one `u32` the other methods lack:

```
u32  container count
     per container:
       u32     principal identifier of this row's player -- a non-zero value makes the client
                                        answer with LookupSceNpIds; 0 for a row without a player
       string  player name           -- what the row prints
       u32     entry count           -- one: the board's statistic
         u32   statistic identifier
         u32   leaderboard ordinal   -- this row's 1-based rank; zero collapses the
                                        client's paging arithmetic, so it must be populated
         f32   decoded and never stored
         u32   part count            -- every column the board's screen fetches from the
                                        row, ranked part included: the screen looks each
                                        column up by part id and dereferences a miss, so a
                                        row with only the ranked part crashes the client
                                        (leaderboards.md, "The screen fetches three parts")
           u8      part identifier
           value   the column figure -- the same number the game displays for the part,
                                        derived parts recomputed by the client's formulas
           u8      write policy
           value   dead, zero
           value   dead, zero
         u64   timestamp, packed
u32  total rows on the board         -- raised for the ME button and for method 6, where the
                                        game takes it for how far the reply reaches
                                        (leaderboards.md, "The trailing u32")
```

An **empty list over a total is the no-data answer** and does no harm, **except for the ME button**
(method 5 with a count above 1). That one needs the whole page of the player, also on an empty board, or
its screen waits for ever ([leaderboards.md](leaderboards.md#the-me-button-what-the-by-player-window-must-cover)).
Every RMC error is worse, because the error status — not the payload — is what paints "The Assassin's
Creed: Brotherhood server is not available at this time". A fresh server answers almost every board this
way.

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

**LookupPrincipalIds(std_list&lt;qBuffer&gt; npids)** is the reverse, and returns a map of identity to
principal:

```
u32  count
     per entry: qBuffer identity, u32 principal
```

**This is the bridge that makes any "my friends" screen possible.** A console knows its friends as
PlayStation Network identities; every call that takes a list of players — `AC2RomeLeaderboard`'s
`GetFriendScores` and `GetPlayerRanks`, `HermesPlayerStats`' name queries — takes principals. Nothing
else converts one into the other, so a friend board could not be requested at all while this method
went unregistered, however much score data was stored.

The key is echoed back byte for byte rather than rebuilt from the name. The client looks the reply up
in its own map by the identity it sent, so a key differing in any byte — one of the padding bytes
whose meaning is still unconfirmed, say — never matches and the lookup silently finds nothing.

An identity this server has never seen is left out, for the same reason an unresolvable principal is
left out above: a friend who has not played here is an ordinary thing for a friend list to contain,
and a zero principal would name a player who does not exist. The caller's own identity resolves from
the session even with no account registry wired.

**Never observed on the wire.** Implemented from the DDL, and unverified until something calls it.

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

The handlers are in `src/acb/services/game_session.py`, the sessions and the search in `src/acb/game`. What the captures
say about the choices made here is in [the measurements](../research/notes/2026-12-24-session-measurements.md).
`tests/services/test_sessions_against_go.py` answers five whole captures again and compares the
replies with those of the Go server. They do not prove the check for a full session, `RemoveParticipants`,
`UpdateSession` or the takeover by `MigrateSession`: only unit tests cover those. A match of two simulated players
passes, and on 2026-12-29 two real games of version 1.05 played whole matches ([live test 2](../research/notes/live-test-2.md#results)).

`UpdateSession`, `AddParticipants` and `RemoveParticipants` are only for the host and the players in the
session. A player cannot add itself, as a stranger could then take any session over. All 72 captured
`AddParticipants` came from the host.

A session without a host waits 5 minutes for a player in it to take it over, then it ends. A player
leaves only one such session behind: when it leaves a second one, the first ends. At most 512 wait at
a time, and with one more the one that waits longest ends. A player
hosts one session at most: when it takes one over, it leaves the other as if it had created a new one.

The server also sets limits (`acb.game.limits`): a session has at most 64 properties and 64 players,
and one `AddParticipants`, `RemoveParticipants` or `SendInvitation` names at most 64 players. A player
registers or publishes at most 64 addresses, with 128 parameters and 4,096 characters in all of them
together. More is refused with `0x80010009` and changes nothing. The largest in our captures are 13
properties, one player, and 3 addresses with 16 parameters and 222 characters.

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
| 0x67 | the language filter, beside country and level band — the PS3 system language id (`1` English US, `2` French, …). A search carries it when its rung asks for it: 967 of 2,815 captured searches do, all from 1.0's compiled ladder. In 01.05 no served rung sets the `Language` flag | id only |
| 0x68 | ISO-3166 country index, into the 111-pointer table at `0x21aa12c` ([0] is the empty string; 110 countries) | established |
| 0x69, 0x6A | minimum and maximum level **band** | established |
| 0x6B | constant 1 | value only |
| 0x6C | game mode | established |
| 0x6D | search only: the most players that a session may already hold. The client sends the mode's capacity less its own party | value established, use as a ceiling inferred |
| 0x6E | session type | inferred |
| 0x6F | a boolean owned by Hermes | type only |
| 0x70 | — | id only |

**Attribute `7` is the privacy flag, and it is sent.** All 62 captured `CreateSession` requests carry it:
1 on a private session, 0 on any other. An earlier text here said that it does not exist and that
there is no privacy flag; that is refuted, although the write site was not found
([port note](../research/notes/2026-12-24-message-port.md), "Settled by the captures"). `0x62` ("currently occupied slots") and `0x72` ("NAT
type"), also from the PC community server's list, have no write site in the disc build; 01.05 has
`0x72` in searches and on sessions, and this server does not compare it
([matchmaking](matchmaking.md#two-clients-two-ladders)).

**Privacy is the slot split too.** A private session puts its capacity in the
private pool (4) and leaves the public one (3) at zero. The client's own writer has three branches,
logging `PUBLIC`, `RANKED` and `PRIVATE`, and the only difference between them is which of 3 and 4
receives the count.

**All four of 3, 4, 5 and 6 must be present.** The function `0x13aa0f4` scans for each and,
from `0x13aa7dc` on ([call audit](../research/notes/2026-12-24-call-audit.md)), logs a specific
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
eventually handed, and is the last thing the server does before two peers talk directly. A caller
hosting nothing is normally a no-op, with one exception: if it is in a session that waits for a new host, it takes that
one over. See [MigrateSession](#migratesession--surviving-the-host-leaving) below.

The server puts the caller's own number in the place of another player's `PID`, here and in the URLs of a
registration. Otherwise a host could have those who join it introduced to somebody else. A URL without a `PID` stays
without. No captured call has the `PID` of another player.

**LeaveSession** and **AbandonSession** take a session key and return nothing. The caller is dropped
from both slot pools, since `AddParticipants` puts the host in whichever pool the session's capacity
lives in. A session ends with its last player. If the host leaves and others remain, it waits for one of them to take it
over, and no search finds it meanwhile.

### MigrateSession — surviving the host leaving

**MigrateSession(GameSessionKey key)** hands a live session to a new host instead of letting it die
with the old one. The request shape is **established from the wire**; the response shape is
**inferred** from `ref/acb-rdv`.

```
request:   u32 session type identifier, u32 session identifier
response:  u32 session type identifier, u32 session identifier   -- inferred
```

The request is a full `GameSessionKey`, not the lone identifier it was first read as. All three calls
in the 2026-08-23 two-player session carry eight bytes — `01000000 01000000`, `01000000 03000000`,
`01000000 04000000` — and the leading word is the `1` every `CreateSession` in the same log was
answered with, while the trailing word is a session this server had minted and not yet removed.

**The caller is the incoming host, not the outgoing one.** In all three captures the principal
issuing the call is a *participant* of the named session rather than its host, and the host tears the
session down immediately afterwards: `AbandonSession` on session 4 at 09:03:07.834 against the
migration at 09:03:07.339, and a `LeaveSession` on session 3 five seconds after the 08:07:06 one. The
server therefore promotes the caller to host on the spot, so that by the time the old host leaves it
is no longer the host.

The old host's addresses go with the old host: they are replaced with what the new host
registered through `Secure.RegisterEx`, and replaced again when it publishes its own through
`RegisterURLs`. Serving a departed host's addresses to a joiner is strictly worse than serving none.

A caller that is **not** in the session is not made its host. It gets the same reply, nothing changes, and the log has
`session.not_taken_over`.

The host may also leave first. Then `RegisterURLs` adopts a player of the session who publishes addresses next — which is
the path `ref/acb-rdv` takes for every migration (its case 21 reads the new host out of the first URL's `PID` field and
clears its own `Migrating` flag). That ordering was not observed here; it is kept because nothing rules it out.

**What is not settled.** Whether the client reads the reply at all. Its response dispatcher at
`0x14a3db0` indexes the jump table at `0x014a3e44` by method − 1, so entry 3 is what would answer
this, and no disassembly of it has been done. The key is sent rather than an empty body because the
two failure modes are not symmetric: a decoder that reads nothing ignores a trailing eight bytes,
where a decoder that reads a key from an empty body reads past the end.

### Reaping — a session whose player vanished

Nothing in the protocol removes a session whose host's client simply stopped existing. A crash or a
client restart sends no `AbandonSession` and no DISCONNECT. A server that does not look after that keeps the session as
live and joinable, and a later search serves it. Observed 2026-08-25 with the Go server: a host's client was restarted
mid-session, session 1 outlived it, and the next PLAY NOW search returned it beside a real one — the
joiner probed the dead host (`NATTraversalRelay.RequestProbeInitiation`), timed out, blacklisted it
and moved on. The client attempts only `MaxSessionToTry` candidates — **five**, in the served
archive — so a handful of phantoms consumes every attempt a joiner makes, and each crash leaked one
permanently until the server restarted.

So the server takes a player who is gone out of every session. The transport notices it — their DISCONNECT, or sixty
seconds of silence against a keepalive that arrives every ten (see
[transport.md](transport.md#how-a-connection-ends) for the measurement) — and then:

- **a session with nobody else in it ends**
- **a session that they hosted waits** for one of the others to take it over, for at most 5 minutes. No search and no
  `GetSession` tells of it meanwhile, so it is no phantom
- **the slots they had are free again.** This matters as much: a search never returns a session with no room, so a ghost
  participant makes a *live* session unjoinable, not merely overstated.

The event is `player.offline`. It is a warning with the sessions that ended and were left if the player went silent,
because then they did not say goodbye.

A player who *reconnected* is not taken out by the old connection going silent: the registration is the new one's by
then. But a new registration is a new game, so it takes the player out of what they were in before. A session with
others in it goes on, or waits for a new host as above.

### Invitations — SendInvitation, GetInvitationsReceived, AcceptInvitation

Shapes are `ref/acb-rdv`'s `GameSessionService.cs` alone — *inferred, not fact*, with no PS3-binary
or wire corroboration yet. That is unlike `GetSession`/`SearchSessions` (implemented, see the
Discovery subsection below), whose search-result layout is read out of the client binary itself and
where only the matching semantics follow the reference.

**SendInvitation(GameSessionInvitation invitation)** returns nothing:

```
u32              session type identifier
u32              session identifier
u32              count, then that many u32 recipient principals
string           message
```

**GetInvitationsReceived(u32 sessionType, ResultRange range)** answers with the caller's pending
invitations, most recent first:

```
request:  u32 sessionType, u32 rangeOffset, u32 rangeSize
response: u32 count, then that many {
              u32     session type identifier
              u32     session identifier
              u32     sender principal
              string  message
              u64     creation time (Quazal DateTime, see HermesPlayerStats' packDateTime)
          }
```

`sessionType` of 0 is treated as "any type" and a range `size` of 0 as "no limit", by analogy with
`SearchSessions`' own query-mode convention — neither is confirmed against a capture.

**AcceptInvitation(GameSessionInvitationReceived invitation)** returns nothing, and takes the same
shape `GetInvitationsReceived` hands back (minus the outer list), echoed to say which invite was
accepted.

**Invitations are held in memory, not pushed.** `SendInvitation` records the invite against the
recipient's principal; nothing calls back into the recipient's client to announce it — the
server-to-client transport (see the `NATTraversalRelay` section below) is not used for invitations.
They end when the recipient goes offline.
A recipient only learns of an invite the next time their client calls `GetInvitationsReceived` —
and no client has ever called `SendInvitation` or `GetInvitationsReceived` in any session logged,
which the next subsection explains.

A text of more than 1,024 characters is refused with `ACCESS_DENIED`. How long one can be is not known, as no
program of the game sends any.

**Accepting does not complete a join.** `AcceptInvitation` only clears the invitation server-side.
Actually joining the session needs the host's addresses, which come from `GetSession` (implemented,
see below) — the client has to ask for them itself, and this server does not join anyone on their
behalf.

**DeclineInvitation (18) and CancelInvitation (19) are not implemented.** Both are simple by the same
reference (mark-and-notify, no reply payload), but nothing calls them yet.

### The in-game Invite button never reaches this server — established 2026-08-23

Play → Private Match → Invite → [select friend] → Invite sends a **PlayStation-system invite
through `sceNpBasic`, not an RMC call**, so nothing this server does can influence its delivery
or make it actionable. Both halves are proven:

**Live.** RPCS3's own log for a session of 2026-08-23, whose server half is the Go server's log of 09:55:35, shows `mp_scimitar_fin.self` booted at +0:01:45 and
the Invite button producing, at +0:02:59.705 and again at +0:04:07.069 (≈10:01:46Z and ≈10:02:53Z),
on `TaskThread2`:

```
sceNpBasicSendMessageGui(msg=*0x51535db8, containerId=4294967295)
  msgId: 0, mainType: 3, subType: 1, msgFeatures: 983042, count: 1
  subject: "INVITE"
  body: "testplayer1 invites you to play AC Brotherhood."
```

`mainType` 3 is `SCE_NP_BASIC_MESSAGE_MAIN_TYPE_INVITE`. The name is changed. The lines are quoted here rather than
cited by path because RPCS3 overwrites its log on every launch and the rotated copy is held by the
running emulator. The matching server log covers 09:55:35–10:16:28Z and the calls around those
instants are ordinary session setup (`CreateSession`, `RegisterURLs`, `AddParticipants`,
`ContactsExtensions.RetrieveGameSessionFromContact`, `SonyNP.LookupSceNpIds`) — no
`SendInvitation`, no `GetInvitationsReceived`, no `GlobalNotificationEvent` (0x0E), nothing
invite-shaped; `ref/captures/20260823-095535-rdv.acbcap` decodes completely (345/345 encrypted
payloads with the known key), so nothing is hiding undecoded. No other log ever recorded carries
an invitation call either.

**Binary.** `mp_scimitar_fin.elf` imports `sceNpBasicSendMessageGui` (FNID `0x01fbbc9b`, import
table entry at runtime `0x1b5b928`, stub at `0x1b5a218`) and calls it from **exactly one site**,
`0x14ba85c`, in a function at `0x14ba830` that passes the prepared message structure (`this+0x198`)
and containerId `-1` — the precise call the live log shows. The receive side is the same API
family: the game registers `sceNpBasicRegisterContextSensitiveHandler` (FNID `0x4026eac5`, stub
`0x1b5a368`) from `0x13bdc98` and `0x13bddac`, which is how a PS3 title is told the user accepted
an invite from the XMB.

**So the recipient's missing accept-UI is an RPCS3/RPCN gap, not a missing server trigger.** The
invite travels game → `sceNpBasicSendMessageGui` → RPCN → recipient's RPCS3, and acting on it is
the system software's job — on hardware, the XMB message inbox boots the game into the session.
No Quazal message is involved at any point, and a `GlobalNotificationEvent` push would not help:
the accept-UI the recipient lacks is system-level, outside the game process this server talks to.
A fix belongs in RPCS3's `sceNpBasic` emulation or RPCN, not here. Meanwhile the recipient may not be
stranded: a private session was joined through `GetSession` → `RequestProbeInitiation` on 2026-08-24
(see [the section on Join Friends](#join-friends-shows-unreachable--where-that-decision-is-actually-made)). *Inferred:* an accepted invite
would complete its join through that same `GameSession`/`NATTraversalRelay` flow, since the invite
message itself carries no addressing a peer could use.

### Discovery — GetSession and SearchSessions, implemented

The response dispatcher is `0x14a3db0`, whose 23-entry jump table at `0x014a3e44` is indexed by
method − 1. The request writers are `0x14a6320` (method 6) and
`0x14a5f70` (method 7), from [calls-1.00.json](../research/calls-1.00.json). `0x14a2a60`, once given here for
method 6, writes any two `u32`s and is shared by many calls.

This section is the wire shape and what this server does with it.
[`matchmaking.md`](matchmaking.md) is the client's side of the same calls: where the criteria come
from, which of them the client relaxes when a search comes back empty, and the fact that it adopts a
returned session's mode rather than checking it — which is why the exact match below is a policy
decision of ours rather than something the client requires.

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
result limit anywhere in the request — the encoder writes nothing else. What "matches" means for
this server is therefore its own decision rather than something the wire format states. `src/acb/game/matchmaking.py`
follows `ref/acb-rdv`'s `GameSessionService`'s own `CheckQuery`, translated onto this project's independently-established
attribute vocabulary: exact equality on every property that the query names and the session has, such as the game mode
(`0x6C`) and the session type (`0x6E`), and a *ceiling on the session's current occupancy* for `0x6D`. A player never
finds a session that it is in, nor one of another build of the game, nor one that waits for a host. The fullest come
first, as the client tries only the first few, and at most 100.

**`0x6D` was read backwards until 2026-08-23, and the mistake capped every session at two players.**
It is **established** from the binary what the client puts in it: `0x14d4f8` loads the mode's
capacity (halfword at `+0x8` of the mode configuration), `0x14d500` subtracts the caller's own party
size (word at `+0x3B0` of the object `0x1392d60` returns) and `0x14d51c` stores the difference under
identifier `0x6D`. What that difference *means* is the part that has to be decided: `ref/acb-rdv`
names the identifier `MaximumCurrentSlot` and rejects on `currentSlots > value` — "the target may
already hold at most this many" — which is the reading that makes the subtraction sensible. The Go
server first had it as `freePublic < value`, a *minimum free slots* requirement, which on an eight-slot
mode means a solo player (whose `0x6D` is 7) only ever matches a session holding exactly one player,
so a third player could never be seated. Every captured query carries `0x6D` ∈ {6, 7, 8} against
eight-slot sessions, so this was not a corner case: it is why searches kept returning nothing and
each client fell back to creating its own session. This server takes it
as the ceiling it is, counts occupancy in the pool the *session's* own type
names (public for types 0 and 1, private for type 2 — `ref/acb-rdv`'s `CheckQuery` picks the pool
the same way; the query has no field naming one), and additionally refuses a session with no room
left in that pool at all, which `ref/acb-rdv` does not check and which is **inferred** rather than
read off the client.

Privacy keeps a private session out of ordinary search results, but through the session type
rather than through slot arithmetic: a private session carries session type 2, and **no captured
query has ever asked for anything but 0 or 1** (checked across every `.acbcap` in `ref/captures`), so
the exact-match rule rejects it. The level bands
(`0x69`/`0x6A`) appear in captured queries but their matching semantics are unconfirmed — do they
describe the searching player's own band, or an acceptable range? — so they are not filtered on;
a search may return sessions a stricter level match would have excluded. Any other parameter is
ignored when the session does not carry that attribute at all, rather than treated as a mismatch.

`GetSession` has no field saying which slot pool the caller wanted, so when a session is full, which
of `GameSession_NoPublicSlotLeft` / `GameSession_NoPrivateSlotLeft` it answers with is inferred from
the same privacy-is-the-slot-split shape: no public capacity at all means it is a private session.

`A` is hardcoded to 1 (`0x13b6020`). `B` is the query mode, attribute 0 lifted out of the property
list at `0x13b607c`; the client refuses to issue the search at all while it is still zero
(`0x13b49b8`). Neither has a recoverable name — no DDL type names survive for the GameSession types.

**There is no NAT-compatibility filter on search results.** The client probes connectivity itself
afterwards, launching `TaskRDV2_QOS` and `TaskRDV2_ProbeSession` once a search returns.

## NATTraversalRelay, 0x03 — implemented, shape partly confirmed

**The identifier is confirmed, by the same recipe that settled `SonyNP`** (see
[`methodology.md`](methodology.md) §2.3): `mp_scimitar_fin.elf` has 42 calls to `SetProtocolID`
(`0x1413914`), and two of them, at `0x14c478c` and `0x14c47cc`, load `li r4,3`. The `operator new`
immediately between them (`0x14c47a4`) takes its `__FILE__` argument from a TOC slot that resolves to
the string `src/Common/NATTraversalRelayProtocol.cpp` — read directly out of the binary, not
inferred. This is now a fact, not a guess: protocol `0x03` is `NATTraversalRelay`.

**Method 1, `RequestProbeInitiation`, is now confirmed live.** A two-player capture
(`ref/captures/20260823-052809-rdv.acbcap`, taken while `SearchSessions`/`GetSession` were already
working but this protocol was not) shows the client calling `NATTraversalRelay.1` repeatedly and
getting back `0x80010009` — the Go server's stock "no handler" error, as it is this one's — every time, while matchmaking
sat stuck at 1/6 and a contact's session read `UNREACHABLE` regardless of `ContactsExtensions`
correctly reporting them as playing. That is what identified this as the actual blocker behind both
symptoms, not just an inference from the binary.

**The full shape is still `ref/acb-rdv`'s alone.** No DDL tree exists for this protocol in any of the
three binaries (checked all three; see §2.2's limit), so there is no packet-free way to recover method
IDs or bodies the way there was for `SonyNP`. The request body is settled since: all 795 captured ones
are a list of station URLs, byte for byte ([port note](../research/notes/2026-12-24-message-port.md)). `ref/acb-rdv`'s
`NATTraversalService.cs` describes a two-method introduction handshake, now implemented here as
described:

- **Method 1, `RequestProbeInitiation`** (client→server): `qlist<string> TargetUrls`, empty response.
  Implemented in `src/acb/services/nat_traversal.py`. For each target URL whose `PID` parameter names
  a player who is online (other than the caller), the server pushes method 2 to that player, with the first address
  that the caller registered itself, or else the one the server sees it at. It takes at most 16 targets, each once.
- **Method 2, `InitiateProbe`** (server→client, not a response — a server-initiated request on the
  same protocol): one `StationUrl` string, the *original caller's* address, sent to whichever target
  was found connected.

**What a client needs to accept a call that it did not ask for.** Four mistakes stood between the first version of this
push in the Go server and a client that acknowledges it, and every one was found against a live capture. The captures
and the log lines are in [`findings-log.md`](findings-log.md)'s 2026-08-23 entries. What they settled, which is what
anyone touching `Transport.push` in `src/acb/prudp/transport.py` needs:

- **The server's own identity on the wire is a fixed `RVSec:1`.** A pushed packet's source is that, and only its
  destination is the client's virtual port. In an ordinary reply both fields come from the packet that is answered.
- **The session ID is not known at SYN.** The field is always zero there; the real value only appears once CONNECT has
  finished. A client opens two virtual ports, and each has its own.
- **A push is sent with `FLAG_NEED_ACK` but deliberately without `FLAG_RELIABLE`**, matching
  `ref/acb-rdv`'s own `RMC.SendRequest` small-message branch: the two kinds are numbered independently, and a push with
  a number of the wrong one leaves the client waiting forever.
- **The push goes to whatever virtual port the player's own calls arrive on.** 14 and 15
  are not roles (telemetry versus player); they are two numbers the client hands out per connection,
  and which one the game gets varies from one boot to the next (established from
  `ref/captures/20260823-093904-rdv.acbcap`). So the server pushes to the connection that the player registered on. A
  client that is restarted leaves its old connection behind until that has been silent for a minute, which was observed
  in a log of 2026-08-23.

`tests/prudp/test_transport.py` and `tests/services/test_nat_traversal.py` check these one by one.

### What the client does with the introduction, and why it was not enough

**Established, from RPCS3's own `sys_net` log: the client does exactly what the introduction asks —
it sends PRUDP NAT probes straight at the peer, and they arrive — but they arrive at a UDP port the
game is not listening on, because RPCS3 took that port for itself before the game started.**

At emulation start, before any game code runs, RPCS3 reserves host UDP **3658** — also Quazal's
default transport port, so the collision is total — for its own PlayStation Network peer-to-peer
emulation. When `mp_scimitar_fin.elf` later brings its transport up, its plain `INET`/`DGRAM` socket
(not `SOCK_DGRAM_P2P`) is actually bound on host port **3659**; the game is never told, and moments
later publishes `prudp:/address=192.168.1.100;port=3658;sid=15` through `Secure.RegisterEx` (the Go
server's log of 2026-08-23, 06:04:53). Once two players find each other,
their probes land in the emulator's reserved socket instead of the game's, which RPCS3's P2P thread
logs as `Received a P2P packet with no bound target` — and the `dst_vport` values in those
complaints are the first two bytes of a PRUDP header (`0x5151`, a NAT-stream probe; `0x313E`, the
peer's `RVSec` connection attempt). The three emulator log lines that establish this, each from a
different subsystem and cross-checked against this server's record of what the client published,
are quoted and decoded in [`findings-log.md`](findings-log.md)'s 2026-08-23 entries.

So the two clients were reaching each other the whole time. Nothing was firewalled, nothing was
being retried at the wrong layer, and the introduction this server pushes was correct. The single
wrong value in the chain was the **port number in the station URL**, and it was wrong before this
server ever saw it.

**The setting `rpcs3.peer_port_remap = true` corrects it** (`port_correction` in `src/acb/services/secure.py`), in every
address that a client gives for itself on its way to another player: that of `Secure.Register`/`RegisterEx`, which
`NATTraversalRelay` forwards as the caller's address, and those of `GameSession.RegisterURLs`, which `SearchSessions`
hands a joiner. It makes `port=3658` into `port=3659` and touches nothing else —
every other key in a station URL is the client's own statement about how it wants to be reached.

This is **emulator behaviour, not protocol behaviour**, and it is recorded that way: on real PS3
hardware the client's claim is correct, and applying this correction there does not merely do nothing
-- it moves a real console's traffic to a port nothing is listening on, actively breaking a peer that
was reachable. That asymmetry is why the default is **off**. Only this one pair of ports can be corrected.

**Confidence.** That RPCS3 reserves 3658, that the game's host socket is 3659, and that PRUDP NAT
probes are arriving at 3658 and being discarded are all **established** — each read directly out of
the emulator's log and cross-checked against this server's record of what the client published. That
correcting the published port is *sufficient* to complete a join is **confirmed** with the Go server, for a public
session: with the remap on, its log of 2026-08-23, 09:55:35 shows a complete two-player
match. At 10:04:33 principal 65536 searched and got `matched=1`; at 10:04:34 its
`RequestProbeInitiation` for target 65537 reported `targetConnected=true` and the target answered the
pushed `NATTraversalRelay.2` twice (the first time that a client was seen to *answer* a push); at 10:04:35 the host's `AddParticipants` took the
session to `nowInSession=2`; both clients then played until 10:15:15, when each uploaded
`HermesPlayerStats.SendPlayerStats measurements=26 sessions=4`, followed by `MigrateSession` and a
clean teardown. The introduction chain works end to end.

**Behind Docker's own network an address is wrong in another way.** The Go server ran in
Docker with a published port, so every client appeared to arrive from the bridge gateway —
`peer=172.18.0.1:46125` — and the address that a server observes, and gives back as the public one, is then one that no
peer on the LAN can reach. It did no harm in the observed flow only because `GameSession.RegisterURLs`
replaces the session's address list wholesale with the client's own, and the two players there shared
a LAN so the client's private address was the right one. It would matter the moment two players are
on different networks. This server in Docker is [not tried yet](../TODO/linux-and-docker/README.md).

## "Join Friends shows UNREACHABLE" — where that decision is actually made

**Corrected 2026-12-27: joining a friend's private match does work.** This section was written on 2026-08-23, after
attempts that all failed, and concluded that the client never asks the server for a friend's private session. The log of
2026-08-24, 07:09:07, shows the opposite, with the Go server and two consoles:

| Time | Call | What it shows |
|---|---|---|
| 07:23:29 | `CreateSession` by the host | Session 2, private: `attr0x7=1 attr0x4=8 attr0x6c=1 attr0x6e=2` |
| 07:24:10 | `RetrieveGameSessionFromContact` by the friend | `playing=1` |
| 07:24:40 | `GetSession` by the friend, sent twice | Session 2 of the host is found |
| 07:24:42 | `RequestProbeInitiation` by the friend | The host is connected and answers |
| 07:24:43 | `AddParticipants` by the host | The friend is in the private pool, `nowInSession=2` |
| 07:25:34 | `MigrateSession` by the friend | It takes the session over as the host leaves |

So a private session is joined through `GetSession`, not through `SearchSessions`. The log does not tell whether the
friend used Join Friends or accepted an invitation, nor what differed from the day before. **An invitation is the likely
answer:** on 2026-12-29, with the Python server and version 1.05, Join Friends showed `UNREACHABLE` although
`RetrieveGameSessionFromContact` named the session, and no `GetSession` came. Then the friend accepted an invitation:
`GetSession` came at once, and two seconds later the friend was in the lobby. What follows about the failed
attempts and about the label still holds for them, but not as a rule.

**The failed attempts of 2026-08-23: the join never reached the server.**
Across those runs the shape is identical. The host creates a private
session — `attr0x7=1 attr0x3=0 attr0x4=8 attr0x6c=1 attr0x6e=2`, i.e. no public capacity, eight
private, session type 2 — and puts itself in the private pool. The friend's client then calls
`ContactsExtensions.RetrieveGameSessionFromContact` and this server answers `playing=1` with the full
session description, host URLs and all. And then nothing: no `SearchSessions` for that session, no
`GetSession`, no `NATTraversalRelay.RequestProbeInitiation`, no `AddParticipants`. The next RMC call
is always an ordinary matchmaking ladder for a *different* mode and type
(on 2026-08-23, in the log of 05:12:50 at 05:16:37→05:17:26, of 05:28:09 at 05:32:35→05:32:48, of 05:47:55 at
05:50:21→05:50:48, of 09:39:04 at 09:44:10→09:44:21, and of 09:55:35 at 10:02:00 and 10:03:24). In these runs the client
decided that the friend was unreachable before it asked this server anything about them.

**`GameSession.GetSession` is in no capture, and one log holds it**, that of 2026-08-24, 07:09:07: two
calls. An earlier text here said it was never called ([port note](../research/notes/2026-12-24-message-port.md)). In the runs above it was not: the only
discovery method they used is `SearchSessions`. And `SearchSessions` is not how a friend's
private session could be found either: decoding every `GameSession.7` request body in
`ref/captures/*-rdv.acbcap` shows `AttrSessionType` (`0x6E`) is **always 0 or 1, never 2**, and
`AttrGameMode` always 4 or 0x0D, never the 1 a private match carries. So the earlier note that "Join
Friends uses the same `SearchSessions` → `RequestProbeInitiation` flow Ranked Match does" was wrong
and has been removed: the `RequestProbeInitiation` it was drawn from (09:44:32 in
`…-093904.log`) came from a client that had just abandoned its own private session and was matchmaking
publicly — its last contact refresh, at 09:42:45, had reported `playing=0`, so it did not hold the
friend's session at all at that moment.

**Established, from `mp_scimitar_fin.elf`: the friend row's status is computed from three inputs, and
only one of them is ours.** The contact-list row builder at `0x4202c0` walks the contact array
(stride 1848) and appends a `|`-delimited record — the format string is at `0x1C7B518`,
`"%i|%s|%i|%i|%i|%s"` in UTF-16BE — with a status field that takes one of three literal values, all
UTF-16BE constants: `"0"` (`0x1C7B398`), `"1"` (`0x1C7B3A0`), `"2"` (`0x1C7B588`). The branch that
picks between them:

- `0x420588` calls the getter at `0x13991e0` (`lwz r3,0x148(r3)`) and tests bit 0 of `contact+0x148`.
  Clear → `0x420adc`, which appends `"0"`.
- otherwise `0x420a90` reads `contact+0x14C` and appends `"1"` when it is zero (`0x420b0c`), `"2"`
  when it is not (`0x420a9c`).

Neither `contact+0x148` nor `contact+0x14C` is ever written from anything this server sends.
`contact+0x148` is set once, in the contact constructor at `0x13994c8` (`stw r25,0x148(r29)`), from
the constructor's own argument — passed as the literal `1` at the friend-list build site `0x14b8d64`
and as the literal `0` at `0x14b9448`. Everything else that touches those two offsets in the contacts
module (`0x1399b50`, `0x139fa3c`, `0x13a359c`, `0x13a55ec`, `0x13a76f8`, `0x13aa1ec`) is a struct copy
or writes the *session* object's own `+0x148`, not the contact's. What this server does control is
`contact+0x360` — `Contact::IsPlaying()`, read by the getter at `0x13991ec` — which is set to 1
exclusively by the `RetrieveGameSessionFromContact` response consumer (`0x139f6f0` → `0x139a0b4`),
and the session object hung off `contact+0x364`.

`IsPlaying` gates the *action*, not the label. The join-menu builder at `0x110354` calls
`IsPlaying()`, and only if it is non-zero queues one of two requests, chosen on `contact+0x6B0`:
`JoinContactRequest` (`0x1C5E978`) when it is zero, `MetaJoinContactRequest` (`0x1C5E990`) when it is
not. `contact+0x6B0` is set to the name-comparison result — zero on a match — by the same contacts
response consumer at `0x139f6f8`, so a friend this server reports is on the direct
`JoinContactRequest` path.

**Verdict.** This server already supplies both things it owns: `IsPlaying=1` and a complete session
description including the host's station URLs. The remaining gate on the label is a pair of contact
fields populated from the PSN/RPCN friend-list path at construction time, which no RMC response can
reach. On the strength of the row builder alone this is **established**; that those two fields carry
PSN presence specifically is **inferred** — the constructor's callers are in the friend-list builder
around `0x14b8c80`, in the same module as the `sceNpBasicGetFriendPresenceByIndex`/`ByNpId` error
strings and the `npBasicEventHandler(event = SCE_NP_BASIC_EVENT_PRESENCE, …)` trace, but the exact
producer was not traced to a `sceNp` call. What is **not established** either way is which of `0`,
`1`, `2` the front-end renders as `UNREACHABLE`; the mapping lives in the multiplayer FEU inside
`multi/dataps3.forge`, which was not extracted.

**On whether RPCS3 delivers the presence events this depends on.** `mp_scimitar_fin.elf` imports
`sceNpBasicRegisterHandler`, `sceNpBasicGetEvent`, `sceNpBasicGetFriendPresenceByIndex` and
`ByNpId`, and carries handler traces for `SCE_NP_BASIC_EVENT_PRESENCE` and
`SCE_NP_BASIC_EVENT_END_OF_INITIAL_PRESENCE` (`ContactServicePSN.cpp`, `TaskPSN_GetPresence`). On the
emulator side, `rpcs3.exe` contains `np_handler::send_basic_event`, the log format
`basic_event: event:%d, from:%s(%s), size:%d`, and RPCN notification parsers for both `FriendStatus`
and `FriendPresenceChanged` — so the machinery exists and this is **not** a case of a stubbed call.
That is as far as the evidence on this machine goes: `.../rpcs3-v0.0.41-.../log/RPCS3.log` is a
**Uncharted 3 (BCUS98233)** session, not Brotherhood, so it says nothing about what this game
receives; it does confirm RPCN itself connects and logs in (`rpcn: You are now logged in
RPCN(…)!`). Confirming the presence path end to end needs an RPCS3 log taken
*from one of the test VMs during a Brotherhood session*, which is not on this machine.

## Not yet implemented

A player can host a session, and another can find and fetch it with `SearchSessions`/`GetSession`
(see above) or clear an invite with `AcceptInvitation` — none of those three complete a join by
themselves, since the peer handoff itself is client-side from here:

- `GameSession.DeclineInvitation` (18) and `CancelInvitation` (19) — `SendInvitation`,
  `GetInvitationsReceived` and `AcceptInvitation` are implemented, see above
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

**`Virgin` is no longer one of these — corrected 2026-08-25.** The check above was run against the
*disc* `mp_scimitar_fin.elf` and its result holds for that binary, but the **01.05 title update's**
copy registers `0x76` from its own site and this server now answers it; see
[Virgin, 0x76](#virgin-0x76) above and [`protocol-inventory.md`](protocol-inventory.md). The
paragraph is kept rather than deleted because the reasoning was sound and the mistake was one of
scope — a negative in one binary stated as a fact about the title. `MessageDelivery` (0x1B) is
unaffected and still stands as written.
