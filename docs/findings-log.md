# Findings log

> Paths under `internal` and `cmd` are those of the Go server. Once it is removed, they are in
> the tag `go-final`.

How the protocol was worked out, in the order it happened, including the reasoning that turned out to
be wrong. The reference documents state what is true; this one records how it came to be known, which
is occasionally more useful when something does not add up.

Entries here name `.ksy` files and `proto-coverage.md` that have since been removed: the layouts of
the calls are now in [`protocol/reference.md`](protocol/reference.md), and git history has the rest.

Note that several conclusions here were later invalidated — in particular everything concluded about
the settings archive before the transport was fixed. Those passages are kept rather than deleted,
with corrections, because the mistake is instructive.


Everything here was derived from the retail PS3 binaries (`BLUS30537`) unless marked otherwise.
Values recovered from the binaries are stated as fact; values inferred from other Quazal titles are
marked as such.

## Title constants

| Value | Purpose | Source |
|---|---|---|
| `HgBfd54p` | Quazal access key | `-rvkey=` argument in `EBOOT.elf`; also `/onlineconfig:<id>,<key>` in the MP default command line |
| `AC_BH_PS3_LT_MULTI_A` | game code | adjacent to the access key |
| `d2f9d73de80e4e10971ff979e9d25649` | online config ID, single player | `-gameid=` |
| `1ebebc7e4d514f60a3f15f90029adf1e` | online config ID, multiplayer | MP default command line |
| `cfce5ef6ab8149a5b4e4b9997a11ba1a` | online config ID, multiplayer | beside the game code |
| `h7fyctiuucf` | service ID | beside the literal `serviceid` |
| `UP0001-BLUS30537_00` | NP title ID | |
| `NPWR01254` | NP communication ID | |
| `B71AD35199684E25A7E75AFA7DE062BA` | `-drmKey` | |

The server accepts any online config ID, so the ambiguity between the three does not matter to us.

## Bootstrap

```
GET http://onlineconfigservice.ubi.com/OnlineConfigService.svc/GetOnlineConfig
      ?onlineConfigID=<id>&target=client&psnTicket=<base64>
Host: onlineconfigservice.ubi.com
```

The response is a JSON array of `{"Name": ..., "Values": [...]}`. The client's reader
(`Client/OnlineConfig/JsonParser.cpp`) only scans for the literals `"Name":"` and `","Values":[`,
so the encoding must not gain whitespace.

Keys that matter: `SandboxUrlPS3` and `TrackingSandboxURLPS3` (station URLs for the auth server),
and four Uplay endpoints — `uplay_WebServiceBaseUrl`, `uplay_PackageBaseUrl`,
`uplay_DynContentBaseUrl`, `uplay_DynContentSecureBaseUrl`. The PC build instead reads `SandboxUrl`
and `SandboxUrlWS`.

## Ports

| Protocol | Port | Purpose |
|---|---|---|
| TCP | 80 | online config |
| UDP | 21030 | authentication |
| UDP | 21031 | secure Rendez-Vous services |

The secure port is conventionally the sandbox port plus one. Server PID is `0x1000`.

## PRUDP

Header, in order: source virtual port, destination virtual port, type/flags, session ID,
signature (u32), sequence ID (u16). Then a connection signature (u32) on SYN and CONNECT, a part
number (u8) on DATA, an explicit size (u16) when `HAS_SIZE` is set, the payload, and a one-byte
checksum.

A virtual port packs a stream type in the high nibble and a port number in the low nibble. Port 15
is the player connection, port 14 is telemetry; each keeps independent sequence and signature state.
RMC travels on stream type 3 (`RVSec`).

Several packets may share one datagram.

### Checksum

One byte. The four-byte "enhanced" variant belongs to a much older SDK revision and is not used by
any Quazal title anyone serves.

The buffer is summed as 32-bit words, those four bytes are folded together, and any trailing bytes
plus a per-stream seed are added. The seed is the byte sum of the access key on the secure stream
and zero everywhere else — notably including the duplicated-objects stream that carries gameplay.

For `HgBfd54p` the seed is **0x94**. This has not been seen on the wire; it is derived. The rule is
corroborated by three other titles whose access key and constant are both known independently:

| Title | Access key | Seed |
|---|---|---|
| Ghost Recon Online | `8dtRv2oj` | 0xE3 |
| Driver: San Francisco | `w6kAtr3T` | 0xC6 |
| Splinter Cell: Blacklist | `yl4NG7qZ` | 0xB0 |
| Brotherhood (PC) | *unknown* | 0xB5 |

The PC community server hardcodes 0xB5 with 0xE3 commented out beside it — the latter inherited from
a Ghost Recon codebase, which is exactly where that value comes from. Its author never recovered the
access key string, only brute-forced the sum.

### Payload

On the secure stream the payload is RC4 encrypted. Inside, a leading byte gives a compression count:
zero means stored, anything else means one zlib stream follows.

Maximum RMC payload before fragmentation is **963** bytes.

### Signature

Deferred. Every C# server in this family echoes signatures as opaque tokens without verifying them,
so a working server does not need this. Implementations disagree on what is hashed: Splinter Cell
uses HMAC-MD5 over the payload alone keyed on `MD5(accessKey)`, while the Nintendo lineage prefixes
the session key, sequence ID and fragment ID. Because we recovered the access key string rather than
just its sum, verification is available to us later if wanted.

## RMC

```
u32 size            length of everything following
u8  protocol        bit 7 set on requests; low 7 bits are the protocol,
                    or 0x7F meaning a u16 protocol ID follows
```

Requests then carry `u32 callID`, `u32 methodID` and parameters. Responses carry a success byte,
then either `callID` and `methodID | 0x8000` and results, or an error code and `callID`.

Success is reported as `0x00010001`; failures have the high bit set.

Method IDs are the one-based declaration order of a protocol's methods in its DDL definition.

## Embedded protocol definitions

Quazal compiles its DDL into binary parse trees which are still present in the retail binaries,
identified by the big-endian magic `CD 65 23 12`. All integers within are big endian; strings are a
u32 length followed by bytes, the length including a trailing NUL.

`cmd/tools/ddlparse` extracts them. There are 19 in total — 7 in `mp_scimitar_fin.elf`, 8 in `EBOOT.elf`,
4 in `UPlayBrowser.ppu.elf` — and all parse cleanly. Output is in `docs/ddl/`.

This gives typed, ordered method definitions for `ACBProxyGameProfile`, `AC2RomeLeaderboard`,
`PlayerStatistics`, `TrackingExtension`, `SonyNP`, `TrackingProtocol3` and `AccountManagement`.

**`UplayWin` (0x78) has no embedded tree.** It must be reconstructed from the Uplay REST surface in
`UPlayBrowserMedia.ubf` and from its fault list in `EBOOT.elf`.

The matchmaking, game session and remaining Hermes protocols are also absent and must come from the
PC community server plus targeted reversing.

## Authentication

The PS3 path is `JobSonyNPLogin`, using the dummy account `DummySonyNP@quazal.com` with the password
constant `PS3NPDummyPwd`; the PC path is `UbiAuthentication` with `UbiDummyPwd`. Telemetry logs in as
`Tracking` with password `JaDe!`, byte-identical to the PC build.

Ticket keys derive from the *placeholder* password, not the player's, so the key depends only on the
principal ID:

```
key = MD5^(65000 + pid % 1024)(password)
```

The ticket is `RC4(key, sessionKey ‖ u32 serverPID ‖ u32 ticketLen ‖ ticket)` followed by
`HMAC_MD5(key, ...)` over that ciphertext.

`Authentication.Login` (method 1) is only ever used by the `Tracking` pseudo-user; real players use
`LoginEx` (method 2). The redirect handed back points at the secure server:

```
prudps:/address=<addr>;port=<port>;CID=1;PID=<serverPID>;sid=1;stream=3;type=2
```

CONNECT carries a length-prefixed Kerberos ticket, which servers skip, followed by a length-prefixed
RC4 blob decrypting to `pid`, `cid` and a challenge; the length includes a trailing 16-byte HMAC. The
reply is `u32 4` and the challenge plus one.

## Uplay and Facebook

**The overlay has no Facebook feature, and the greyed-out Share panel is not one.** Asked why the
Facebook link was missing from the overlay's menu, the answer turned out to be that it was never
there. `Main.feu`'s decompilation -- 23,466 lines -- has **zero** occurrences of `facebook`, `acpl`,
`legacy`, `gameprofile`, `savegame` or `social`. There is no `SharePage`, no `ShopPage`, no route for
`/share` or `/shop` in the whole route table, and the one occurrence of "shop" is a cosmetic
slide-versus-fade picker in the page manager. `SharePanel.jpg` is generic multiplayer character art,
not Facebook branding.

The package ships `<activated>0</activated>` for Share and Shop against `1` for Help and Win. That is
**correct** rather than a suppression: with `0` the panel still draws, dimmed, showing the localised
"coming soon" caption and unselectable. Turning it on would produce an ungreyed panel opening onto an
empty menu, because Share has no `<list>` at all and a carousel item's top-level `<url>` is never
dereferenced anywhere in the file. Ubisoft switched off two panels whose pages were never built.

The paragraph above is about `UPlayBrowser.ppu.elf` only, and should be read as scoped to it. **The
Facebook feature does exist, in full, in `EBOOT.elf`** -- a `FacebookManager` class, the `0x79` proxy,
an Animus-manual page, save-menu keys and a UI asset on disc. It is switched off client-side.

**Facebook is game-side, and gated by an instruction with no inputs.** The Flash UI asks for
`FacebookIsEnabled`; the provider at `0x1221070` computes `A() && !B()`. `A()` reads the flag word
`0x0000010E` that `localization.lang` supplies and passes -- the same word that makes Uplay work.
`B()` is `0x498C0`, which is `li r3,1; blr`: a bare `return true`, linker-folded across ~170 vtable
slots, so `!B()` is always false and the answer is always `0`. **No server reply can change this.**
That is also why `0x79` never appears on the wire: the manager is constructed unconditionally at
connect and polled every frame, but its state machine idles in state 0 until the manual page -- which
is behind the gate -- calls into it. Consistent with `unimplemented=0` on every disconnect line while
`0x78`, also EBOOT-registered, arrives 73+ times.

This was read from `APP_VER 01.00`, the disc executable; no title update is installed, and one would
ship a replacement `EBOOT.BIN`. Whether a later patch opens the gate is untested. Its far end was the
"Project Legacy" canvas app, which no longer exists, and the capes landed in save Block 4 rather than
on the wire, so editing the save remains the working route. **See `docs/facebook.md`** for the full
disassembly, what was ruled out, and the reproduction recipe.


Neither talks to a third party. Facebook goes through Ubisoft's proxy as RMC protocol **0x79**
(`ACBProxyGameProfile`): the console never contacts Facebook, and there are no Facebook hostnames,
OAuth strings or app IDs anywhere in the binaries. The Facebook-side reader is the "Project Legacy"
canvas app, hence the `ACPL` prefix on the read-back methods.

Methods, in declaration order:

1. `RegisterSaveGame(int8 displayIndex, string label, uint32 lastsavetime) -> uint64 sgid`
2. `GetACPLAssassins(uint64 sgid) -> qList<ACPLAssassinType>`
3. `GetACPLCash() -> uint32`
4. `GetACPLCollections() -> uint32`
5. `GetACPLContracts(uint64 sgid) -> uint32`
6. `GetACPLLandmarks() -> uint32`
7. `UpdateAssassins(uint64 sgid, qList<AssassinType>)`
8. `UpdateContracts(uint64 sgid, ContractType)`
9. `UpdateSaveGame(uint64 sgid, uint32 lastsavetime)`

`ContractType` and `AssassinType` are structs of `uint32` identifiers, not enums; the fields are
indices into game data tables, so the server stores and echoes opaque values.

Uplay's reward flow runs through the browser process rather than the game. The game spawns
`UPlayBrowser.ppu.self` with `-actionscompleted=`, `-gameid=`, `-gamecode=`, `-rvkey=HgBfd54p` and
`-mediapath=`, and the browser returns control by re-spawning the game with
`/launchedfromotherexec`. Purchases are not returned in band — the game re-queries ownership over
protocol 0x78 on the next boot, which is why that protocol must exist server side even though the
browser does the buying.

`UPlayBrowserMedia.ubf` is a `[ GEAR BigFile ]`, not Flash. It carries the overlay's ActionScript,
and the REST URI templates sit in one constant pool with the function names (`FN_GetRewards`,
`FN_BuyReward`, …) in a parallel pool — which is what pairs them. 35 templates, resolved against
`uplay_WebServiceBaseUrl + "XML/"`, with WCF DataContract XML responses and two POST endpoints,
`SetAchievementCompleted` and `BuyReward`.

They are listed in full in `uplay.md`, along with the response contracts, which fields the
ActionScript actually reads, and the two element names that did not survive extraction. Extracting
them needs nothing more than `strings` over the `.ubf`: the templates are the run of literals
beginning `{userId}/Games/{cultureName}/`, and the `FN_`-prefixed names sit a few hundred entries
earlier in the same order.

Nothing on that surface authenticates. The identity is the `{userId}` path segment, and the only
`Authorization` strings in `UPlayBrowser.ppu.elf` belong to libcurl. Argument from absence, so
**inferred**, confidence medium-high.

Reward asset identifiers found in the forges: `CU_Altair_Uplay_OverrideBuilder`,
`CU_EzioFlorentin_Uplay_OverrideBuilder`, `CR_U_Desmond_Uplay_OverrideBuilder`,
`_Ezio_Ultimate_NoHood_UPLAY_OverrideBuilder`, and `LGS304_TrajanMarket` for the bonus location.
Unit costs live on the server, not the client, so they are ours to define.

## Confirmed against live traffic

A capture of the retail PS3 game under RPCS3 settled everything that had been derived or guessed.
94 packets, 0 checksum failures.

- **Checksum base is `0x94`**, unanimous across every secure-stream packet in two separate sessions
  (125 packets, then 94). This confirms the access key `HgBfd54p` was extracted correctly.
- **The RC4 payload key is `CD&ML`** — the same as the PC build, despite the literal being absent
  from the PS3 binaries. All 54 encrypted payloads recovered with it.
- **The wire is little endian**, even though the PS3 is a big-endian machine. The proof is a Quazal
  string length: the client sends `0c 00` followed by `testplayer1\0`, and 12 is exactly the length
  of that string including its terminator. Read big endian the length would be 3072.

The opening exchange, verbatim from the capture:

```
in  SYN      NEED_ACK           OldRVSec:15 -> OldRVSec:1   sess=0x00 seq=0
out SYN      ACK                OldRVSec:1  -> OldRVSec:15  sess=0x00 seq=0
in  CONNECT  RELIABLE|NEED_ACK  OldRVSec:15 -> OldRVSec:1   sess=0xf6 seq=1  (no payload)
out CONNECT  ACK                OldRVSec:1  -> OldRVSec:15  sess=0xf6 seq=1
in  DATA     RELIABLE|NEED_ACK  OldRVSec:15 -> OldRVSec:1   sess=0xf6 seq=2
      Authentication.1 request callID=8, body: "testplayer1"
```

(The capture tool spelled stream 3 `OldRVSec` at the time; the client's own name for it is `RVSec`.)

Two observations worth recording:

- **CONNECT carries no payload here.** The challenge exchange the PC server implements does not
  happen on this path, so the session key never comes into it.
- **Both virtual ports call `Login` (method 1)**, the player port with the player's own name and the
  telemetry port with `Tracking`. The PC reference describes method 1 as reserved for the telemetry
  pseudo-user and real players using `LoginEx`; the PS3 build does not follow that, at least not for
  the first call.

## The settings archive

Before the lobby will open, the client downloads a settings archive over
`PersistentStore.GetItem`, having first looked its name up through
`GameInfo.GetFileListOnGameStorage`.

The name is built by `gamesettings_C%d_D%d_S%d.cxb`, a format string that sits in
`mp_scimitar_fin.elf` directly after the source path
`.../scimitar/assassin2/gamenet/replication/netproxyclass.cpp`. The three numbers are therefore the
client's **network replication schema version**, not content revisions, and they differ per build:

| Build | Archive |
|---|---|
| PS3 `BLUS30537`, game version 1.0 | `gamesettings_C50049_D50041_S6155.cxb` |
| PC, version 1.05 (the community server's copy) | `gamesettings_c1380_d873_s6285.cxb` |

Because the name encodes the build, a server supporting several versions has to hold one archive per
build and serve by exact name. `PersistentStore` matches on the requested name first and only falls
back to another archive as a diagnostic convenience.

### Layout

```
entry[]   { char name[32]; char size[8] }   NUL-padded ASCII; size is decimal
trailer   { char id[32];   byte rest[8]  }  ends the directory; id is a decimal number
blocks    the payloads, concatenated in directory order
```

The directory carries no count and ends at the first record whose name is not a name. The PC archive
holds 28 blocks totalling 57324 bytes in a 58484-byte file, with names such as
`abilitymanagermulti`, `gamemodemanagermulti`, `mapmanagermulti` and `scorebonusmanager`.

None of those names appear as strings in the game binary, so the client takes them from the archive
rather than checking against a built-in list.

### The client rejects an archive from another build

Serving the PC archive to the PS3 client fails in a specific and informative way. The transfer itself
succeeds: 61 fragments, every one acknowledged. About a tenth of a second after the final fragment,
the client restarts its entire session state machine, re-running `Secure.RegisterEx`, then
`GameInfo`, then `PersistentStore` — **reusing the same RMC call IDs each time**. A retry would
allocate fresh call IDs, so identical ones mean the client is tearing down and starting over rather
than repeating a failed call. It parsed the archive, rejected it, and reset.

By contrast, serving an empty archive makes the client give up immediately rather than loop. The two
failure modes differ, which is itself evidence that the contents are inspected.

### What the client requires of an archive

Three archives were served to the retail client to find the boundary. All three used the exact name
the client asked for, since the name is not stored inside the file and so is never the variable.

| Archive | Size | Result |
|---|---|---|
| Real blocks from the PC 1.05 build | 58484 | Downloaded in full, then rejected. The client restarts its whole session sequence, reusing the same RMC call IDs. |
| Correct directory, all 28 block names, every block empty | 1160 | **Accepted.** The client proceeds to use the settings and crashes on a null object. |
| Directory with no blocks at all | 40 | Rejected immediately, with no attempt to use it. |

So the directory and the block names are accepted as they stand: the client does not check the
archive against a build identity, and the schema numbers in the filename are not cross-checked
against the contents. What it requires is that the blocks actually deserialise into objects.

**This reading of the crash was wrong, and is corrected below.** The address is not a settings object
failing to construct; it is `innerStream->Read()` inside the container decoder, before anything from
the reflection layer exists. See the correction at the end of this section.

The crash from the second case was originally read as locating the consumer. RPCS3 reports a null
virtual call at game address `0x01078d78` on `TaskThread2`:

```
[01078d54]  lwz   r9,0(r11)     load the vtable pointer
[01078d5c]  addi  r9,0x28(r9)   slot +0x28
[01078d64]  lwz   r11,0(r9)     load the function descriptor
[01078d68]  lwz   r0,0(r11)     read the entry point, from address 0
[01078d74]  bctrl               call
```

That was read as an empty block yielding a null object whose first virtual call faults. It is not.
Those instructions are the body of `DecompressChunk` at `0x1078d2c`, and the call is
`innerStream->Read(this->m_compressedBuf, chunkCompressedLen)` -- the container decoder, reached
before any settings object is constructed.

What actually happens is worse and simpler. The settings loader calls the decompressor
unconditionally, with no check that the block is a container and no test of the result (`0x46e1fc`),
and `MemoryStream` has no bounds checking at all -- `ReadU8` at `0x10a77fc` is three instructions and
a pointer bump, `Read` at `0x10a7964` is a bare `memcpy`. So a block that is not a well-formed
container is parsed as one, off the end of its buffer, with whatever lengths the bytes happen to
supply.

**Every block must therefore be a well-formed container; there is no empty or raw fallback.** A block
absent from the directory entirely is null-checked and skipped (`0x46e1e0`, `0x46e4cc`), so omitting
one is safe in a way that including a malformed one is not. Synthesising an acceptable archive is possible in principle — the structure is already
accepted — but requires real per-block contents.

### The archive experiments predate a working transport

Every settings archive tried against the client — the untouched PC one, a trimmed variant, several
rebuilt from decoded XML, one with empty blocks and one with none — was served while the transport
was still dropping fragments and not retransmitting them. None of those results is trustworthy, and
the conclusion drawn at the time, that an archive from another build is rejected on its contents, is
not supported by evidence.

What the call identifiers show is that the archive is the *last* thing the client asks for, not a
step on the way to the lobby:

```
Authentication.Login              8
Authentication.RequestTicket     13
Secure.RegisterEx                16
UbiAccountManagement.GetAccount  24
GameInfo.GetFileList             25
PersistentStore.GetItem          26
```

The lobby services are answered before it, so reaching the archive means everything before it
worked. Being dropped on receiving it is therefore the final obstacle rather than an early one, and
the ladder of archive experiments needs running again now that fragments arrive reliably.

## The Uplay overlay, end to end

Established by running the retail overlay against this server and reading what it asked for. The
full result is in [uplay.md](uplay.md); this is the order things were learned, and what each step
cost.

The overlay's own boot was traced by watching the server log rather than the binary. Each failure
named the next thing to fix, which made the log the primary instrument throughout:

1. `UplayWin.method11` UNIMPLEMENTED. Answering with an **empty body** was accepted -- the client
   fetched its package 7 ms later. One live run settled a return type that disassembly had not:
   scanning `EBOOT.elf` for `li rD, 0x78` yields 388 sites, almost all noise.
2. `GET /u/Uplay/Packages/1.0.1/Main.pkg` 404. The overlay downloads its own user interface; the
   disc carries only a bootstrap shell. Ubisoft's content host still serves the package.
3. `Secure.RegisterEx pid=0`. CONNECT skipped identifying the connection on virtual port 14 because
   telemetry uses that port -- but a telemetry CONNECT carries no payload and returns earlier, so
   the condition only ever discarded a real ticketed login. The overlay presents its ticket on 14.
4. The overlay then booted, fetched its localisation and icon list, and stopped without calling the
   web service at all.

Step 4 is unresolved, and the reason is the finding that matters most: **there are two generations of
Uplay client.** The disc's `UPlayBrowserMedia.ubf` holds a `com.ubisoft.uplay.*` REST client with
`g_uriTemplateList`, `createUriFromTemplate` and 35 URI templates -- the API this server implements.
The downloaded package holds a `uplay.*` MVC rewrite of 266 classes that replaced it, routing through
`URLMap`/`Route` rather than templates. The overlay runs the second and never asks the questions the
server can answer.

Four conclusions were asserted and then disproved, all recorded in uplay.md. Two are worth repeating
as method:

- **An empty Wayback CDX result is not a negative.** The query needs `matchType=prefix`; without it
  the API returns nothing rather than an error. Run a control query against a URL known to be
  archived before trusting an empty one.
- **A missing identifier is not a missing feature.** The downloaded package was called a stripped
  tombstone because it lacked `FN_GetRewards` and `g_uriTemplateList` while carrying an
  `old_gen_redirect.png`. It lacked them because a later design replaced them, and that image is one
  asset of ~110 belonging to a `ContentUnavailablePage` state.

Retail values, recovered and cross-checked: content came from `static8.cdn.ubi.com` (alive) and the
web service from `wsuplay.ubi.com` (resolves, 404s every service path). The paths under `/u/Uplay/`
and `/UplayServices/` were retail; only the hosts were ever ours.

### Correction: the variable bridge was never dead

The account above of step 4 was wrong in its diagnosis, and the mistake is worth keeping because of
how it was made.

The overlay's Flash layer asks the host for settings named `UPlayVar_WebServiceBaseUrl` and friends.
Searching `UPlayBrowser.ppu.elf` for those names -- and for `uplay_WebServiceBaseUrl`, `getVariable`,
`UPlayServiceCallGET`, and every other identifier in the bridge -- returned **nothing**, in every
binary. That absence was taken as proof that the 2010 host predates the mechanism, which explained
the silence neatly: no bridge, no base URL, no request. A package patch was written to supply the
settings through `config.xml` instead, and tested against the live client.

The overlay stayed silent, so the patch was inspected rather than believed, and the reason turned up:

```
UPlayServiceCallGET          ascii=0  utf16le=1
UPlayVar_WebServiceBaseUrl   ascii=0  utf16le=1
uplay_                       ascii=0  utf16le=1
```

The binary stores its identifiers as UTF-16 -- everything in it is `Gear::GearBasicString<wchar_t>`.
The host implements all 21 `UPlayVar_` names, the full `SendToBrowser` command vocabulary, the
`uplay_` prefix and the bare keys it composes with. Both client generations send an identical command
set. Nothing about the bridge is missing.

Two conclusions had rested on that same flawed search: this one, and an earlier note marking the
`uplay_`-prefix mechanism "unverified". Both are corrected; the prefix mechanism is confirmed.

**`strings` is meaningless on this binary.** Use `strings -e l`, or count both encodings, before
concluding an identifier is absent. Absence of evidence was twice read as evidence of absence, and
the second time it cost a theory, an implementation and a test run.

Why `UPlayServiceCallGET` is never issued is once again open.

## The news header, and reading a decoder instead of copying a server

The title menu's news message is `News` (`0x1F`) `GetNewsHeaders`. The protocol had been implemented
for some time and had never once put a word on screen.

Two things were wrong, and the first hid the second.

**The layout was copied from the PC reference server, and this build's is different.** The reference
writes four `u32`s, a publisher-name string, then three DateTimes, then title and link. `EBOOT.elf`
decodes a header through an inheritance chain -- `0x7483C4` reads the fixed fields, `0x75DF44` appends
the last string -- and every call to the primitive reader at `0x6E7F48` carries its own width in `r5`,
so the widths are read rather than inferred:

```
+4 +8 +12 +16 +20   five reads of size 4     five u32s, not four
+24                 one read of size 8       one DateTime, not three
+32 +36             two reads of size 4
+40 +44 +48         three qStrings           all three together, none in the middle
```

Same field count, same three strings, 36 fixed bytes against the reference's 40 -- and every field
from the fifth onwards landing in the wrong place. The old code carried a comment saying the layout
was inferred and not read. It was right to flag itself, and the inference was wrong.

**The text was in the wrong string.** The news manager's fill loop at `0x2E3628` reads the header's
`+40` and `+48` through the accessors at `0x178D2C8` and `0x15D07EC`, and the delegate at `0x125CC50`
hands them to Flash as `DisplayNewsItem(first, "", third)`. So the *first* string is drawn. This server
had put the publisher name there and the news text second, following the reference's field order.
Corrected and confirmed on console: the configured text now appears on the main menu.

### Three readers, and picking the wrong one would have been silent

The chain has a third link. `0x75DF78` calls `0x75DF44` and appends a **fourth** string at `+52`, and
choosing it would have produced a reply the client reads past the end of. Three things settle it on
three strings: `GetNewsHeaders` installs the middle class's vtable, that class's destructor at
`0x75F604` frees exactly three strings (`+48`, `+44`, `+40`), and the four-string sibling is almost
certainly `NewsBody` -- a header plus body text, which is what `GetNewsBodies` would want.

The regression test now walks the reply exactly as the client does and asserts no bytes are left over.
That check, not the field names, is what would have caught the original.

### On checking the citations and not just the conclusion

This came from a delegated disassembly whose conclusion was right and whose supporting evidence partly
was not. The instance size it quoted came from an address holding `lis r4,0x1CA`, not `li r3,56`; the
`NewsHeaderDDL.cpp` tag it credited has no code reference anywhere and sits in a name pool; and it
named one reader without mentioning that two others in the same chain look almost identical. Verifying
the three claims took a few minutes and turned up the fourth-string trap that the summary had hidden.

**Re-derive a wire format before writing it, however confident the report.** The cost of checking is
minutes; the cost of a wrong layout is a screen that stays blank and gives no reason.

## News method 9, settled from the binary after the log could not settle it

Method 9 on `News` (0x1F) sat refused for weeks with its evidence carefully filed: 104 live calls,
every one the same eight bytes `01000000 01000000`, two surviving readings of the request, an
experiment designed to separate them, and a note that even the experiment would not license an
implementation because the *response* shape lived only in the client. All of that reasoning held up;
what unblocked it was simply reading the multiplayer binary once the decrypted ELFs were confirmed
present (after a filesystem sweep had wrongly concluded they were not — see
[binaries.md](binaries.md)).

Both sides fell out of `mp_scimitar_fin.elf` in one sitting, runtime addresses throughout. The
marshaller at `0x13e82f0` writes method 9 and hands its one parameter to the `u32`-list writer at
`0x1ad1fe8` — count, then values — so the eight bytes are count 1, identifier 1, and reading 1
(`qlist<u32>` of header identifiers) wins without the experiment. The response dispatch at
`0x13e78b4` routes method 9 to a list reader whose element reader `0x13e6c14` is the NewsHeader
chain plus **one more string at +52**: the four-string sibling the header work had already flagged
as "almost certainly the news body" is exactly the class this method returns. `EBOOT.elf` carries
the identical decoder (`0x75e90c` → `0x191d970` → `0x75def0`), so the two binaries corroborate
each other.

Two smaller things worth keeping. First, the dispatch settles every neighbouring method's response
in passing — channels list for 1–5, bool for 6–7, one `u32` for 10 — which is cheap corroboration
that this server's existing answers are the right shapes. Second, EBOOT holds *two* parallel
function families over the same news classes (`0x7483C4`/`0x750670` and `0x748a74`/`0x750460`,
different stream classes), naming identical offsets and widths; the layout recovered from the first
family in the header work is confirmed, not contradicted, by the second being the one the response
dispatch actually reaches. Handler in `internal/services/lobby.go`, shape details in
[services.md](services.md)'s News section.

## The NATTraversalRelay push, and the four bugs between it and an acknowledgement — 2026-08-23

`NATTraversalRelay.RequestProbeInitiation` went in on 2026-08-23 (commit `8faef8d`, 03:32), and
pushing its `InitiateProbe` into the target's open connection was the first time this server had
ever sent an unsolicited request — `Registry.ByPID`, `Connection.PlayerVPort`/`PlayerSessionID` and
`Handshake.PushRequest` were added for it (the shape is in [services.md](services.md)'s
NATTraversalRelay section). The first version did not work, and neither did the next two. Four bugs
followed, each found against a live capture rather than by inspection; the fixes landed in
`8faef8d` itself, then `f9e982e` (05:57), `7e1d421` (06:10) and `0987241` (06:13). What each one
settled is summarised in services.md; this is how each was found.

**The first version of this shipped with the addressing backwards, and only a live capture caught
it.** `sendFragment` builds an ordinary response by setting its `Source` to the *inbound* packet's
`Dest` and its `Dest` to the inbound packet's `Source` — so for a genuine response, both fields
happen to carry the client's vport, which reads as "source and dest share one value" if you only ever
look at responses. `PushRequest` originally took that literally and stamped both fields with the
target's vport. A follow-up two-player capture showed every ordinary exchange as
`RVSec:15->RVSec:1` (client) and the mirror `RVSec:1->RVSec:15` (server) — this server's
own identity on the wire is a fixed `RVSec:1`, confirmed across every connection checked, not the
same value as whichever client it's answering. The pushed datagrams were also carrying
`Connection.SessionID`, which is last-SYN-wins across *both* the tracking and player virtual ports a
client opens and was frequently `0` for the player substream by the time a push went out. Both are
fixed: `serverVPort` is now a real constant (`internal/gateway/rmc.go`), and `PlayerSessionID` is
recorded separately from the shared, ordinary-response-only `SessionID` field. The client's silent
non-response — no error, just the packet retransmitting forever with no ack, exactly this project's
usual shape for a mis-sized or misaddressed reply (see field-semantics.md's "A short read saturates.
It does not fault.") — was the only symptom visible without decoding the wire format explicitly, which
is why this took a capture to find rather than showing up as an obvious failure. The session ID fix
above was found the same way and at the same time: the corrected addressing alone still showed
`sess=0x00` on every pushed packet, traced back to `Connection.SessionID` never having a real value at
the point a push needed it (`onSyn` runs before CONNECT, so its `p.SessionID` is always zero) --
`rememberPlayerRoute` moved to capture it off actual DATA traffic instead, where it is stable and
correct.

**Even with addressing and session ID both correct, the client still never acknowledged the push --
which is what led to checking `ref/acb-rdv`'s own `RMC.SendRequest`/`SendRequestPacket` (`RMC.cs`)
rather than continuing to guess from captures alone.** It sends exactly this kind of push with
`FLAG_NEED_ACK` but deliberately *without* `FLAG_RELIABLE` -- confirmed by reading `MakeAndSend`,
which only adds `FLAG_RELIABLE` (and switches to the reliable sequence counter) on its fragmented/large
branch, never on the small-message branch a single `StationUrl` string always takes. `PushRequest`
had hardcoded `reliable: true`, which draws the outgoing sequence number from the wrong of the two
independently-numbered substreams (see the sequence-counter comment on `Connection` in
`handshake.go`) -- the retail
client waits for a sequence number on the *unreliable* stream that a reliably-numbered packet will
never supply, so it keeps retransmitting with no ack, indistinguishable from the earlier addressing
bug purely by symptom. `PushRequest` now calls `sendRMC` -- the same small-vs-large, reliable-vs-not
decision every ordinary response already goes through -- instead of calling `sendFragment` directly
with a hardcoded reliability.

**A fourth bug, found while chasing "Join Friends shows UNREACHABLE": the route was never recorded
for a client whose game substream came up on virtual port 14, so a push aimed at that player always
failed.** `rememberPlayerRoute` originally skipped any RMC traffic arriving on `RVSec:14`, on the
assumption that 14 is the telemetry port and 15 the player port. That is the same wrong assumption
the CONNECT ticket handling once made (see [services.md](services.md)'s Secure section), and it is wrong for the same reason:
14 and 15 are not roles, they are two numbers the client hands out per connection, and which one the
game gets varies from one boot to the next. Established from
`ref/captures/20260823-093904-rdv.acbcap` and the run log beside it
(`runtime/logs/acbserver-20260823-093904.log`): after a reconnect, player 65537's game presented its
ticket in a CONNECT on `RVSec:14` and ran the entire session there -- every `GameSession`,
`ContactsExtensions` and `TrackingExt` call of the match -- while the other player's game ran on
`RVSec:15` as usual. The secure endpoint opens exactly one substream per connection; the telemetry
pseudo-user's own connection lives on the *auth* endpoint, into which nothing is ever pushed. With
the exclusion in place, that player's `PlayerVPort` stayed zero, and when the joiner's
`RequestProbeInitiation` arrived (09:44:32 in the log above), the push failed with
`gateway: connection for principal 65537 has no known virtual port
yet` and the two were never introduced. The exclusion is
removed: the route is whatever port the connection's own RMC traffic arrives on. `Registry.ByPID`
was hardened at the same time to prefer a connection with a known route when one principal holds
several. That collision was first labeled inferred; it is now **observed**:
`runtime/logs/acbserver-20260823-074312.log` shows principal 65536's connection at
`172.18.0.1:45966` last heard from at 08:06:51, never sending a DISCONNECT (only a DISCONNECT
removes a registry entry, so an unclean drop leaves its entry behind indefinitely), and still
registered while `:52590`, `:34241` and `:47889` each presented the same principal's ticket from
08:31 onward. The same log also shows route-presence alone is not enough -- the orphaned entry had
carried a full session's RMC traffic, so it holds a route too -- which is why `ByPID` breaks the
remaining tie by recency: every inbound datagram stamps its connection's `lastIn`, and among
route-holders the most recently heard one wins. A live game connection pings at least every ten
seconds; an orphan has been silent since its game went away. The recency rule itself is a heuristic
(**inferred** from that keepalive cadence), but the state it reads is taken off the wire, not
assumed from a port number.

## The probes arrive, at a port the game is not listening on — 2026-08-23

With the push acknowledged and answered, still no join followed (commit `aaf8a0e`, 03:43, is the
correction; the reading below is what it rests on).

Three lines of the emulator's log settle it, and they come from different subsystems:

1. At emulation start, before any game code runs:

   ```
   ·! 0:00:25.939566 sys_net: P2P port 3658 was bound!
   ```

   RPCS3 reserves host UDP **3658** for its own PlayStation Network peer-to-peer emulation. 3658 is
   also Quazal's default transport port, and the collision is total.

2. When `mp_scimitar_fin.elf` brings its transport up, the emulator reports what it actually bound
   on the host:

   ```
   ·W 0:04:46.765947 {TaskThread2} sys_net: sys_net_bnet_socket(family=INET, type=DGRAM, protocol=IPPROTO_UDP)
   ·W 0:04:46.768023 {TaskThread2} sys_net: sys_net_bnet_bind(s=26, addr=*0xd01dbe70, addrlen=16)
   ·W 0:04:46.768701 {TaskThread2} sys_net: [Native] Trying to bind 0.0.0.0:3659
   ```

   A plain `INET`/`DGRAM` socket — **not** `SOCK_DGRAM_P2P` — on host port **3659**. The game is
   never told, and moments later publishes `prudp:/address=192.168.1.100;port=3658;sid=15` through
   `Secure.RegisterEx` (this server's own log, `runtime/logs/acbserver-20260823-060453.log`). Two
   independent sources, one emulator and one wire capture, disagreeing about the same socket: the
   game believes 3658, the host is on 3659.

3. Once two players find each other, the probes fly and land in RPCS3's reserved socket instead of
   the game's:

   ```
   ·! 0:06:15.390520 {Network P2P Thread} sys_net: Received a P2P packet with no bound target(dst_vport = 20817)
   ```

   `20817` is `0x5151`, which is the **first two bytes of a PRUDP header**: source virtual port
   `0x51`, destination virtual port `0x51` — stream type 5, `NAT`, port 1. That is a NAT probe, not
   a PlayStation Network packet; RPCS3's P2P thread is simply reading a datagram meant for the game
   and finding no PS3-level vport 0x5151 bound, because none ever will be. The rarer
   `dst_vport = 12606` is `0x313E`: source `0x3E`, destination `0x31`, stream type 3 (`RVSec`) —
   the peer's actual secure connection attempt, dropped the same way.

So the two clients were reaching each other the whole time. Nothing was firewalled, nothing was
being retried at the wrong layer, and the introduction this server pushes was correct. The single
wrong value in the chain was the **port number in the station URL**, and it was wrong before this
server ever saw it. The correction — `PeerPortRemap` in `internal/services/secure.go`, opt-in
because on real hardware the client's claim is right and rewriting it would break a reachable peer
— and what has since been observed with it on are in [services.md](services.md)'s NATTraversalRelay
section.


## Join Friends' `UNREACHABLE`: chasing a label the server does not write

**Corrected 2026-12-27:** the conclusion below is too strong. One day after it was written, on 2026-08-24 at 07:24, a
friend did join a private match, through `GetSession`, `RequestProbeInitiation` and the host's `AddParticipants`:
[services.md](services.md#join-friends-shows-unreachable--where-that-decision-is-actually-made). The two `GetSession`
calls had been noticed later, but not what they meant.

`UNREACHABLE` under Play → Join Friends survived four consecutive server-side fixes to
`NATTraversalRelay` — push addressing, push session ID, push reliability, and the virtual-port role
assumption — which is a strong hint on its own that the last one was not a fifth server bug. It was
not. Two independent lines of evidence closed it.

**First, the logs, and specifically what is missing from them.** Every run in `runtime/logs/` shows
the same shape when one player hosts a private match: the host's `CreateSession` carries
`attr0x7=1 attr0x3=0 attr0x4=8 attr0x6c=1 attr0x6e=2`, the friend's client calls
`ContactsExtensions.RetrieveGameSessionFromContact`, this server answers `playing=1` with the whole
session, and then the friend's client asks this server nothing further about it — no
`SearchSessions` for that mode and type, no `GetSession`, no `RequestProbeInitiation`, no
`AddParticipants`. `GetSession` was recorded here as never called in any log or capture; one log
holds two calls of it, of another run ([port note](../research/notes/2026-12-24-message-port.md)); `SearchSessions` is the only
discovery method they used, and decoding every
`GameSession.7` body in `ref/captures/*-rdv.acbcap` shows `AttrSessionType` is always 0 or 1 and
never the 2 a private match carries. A verdict reached with no server call to blame is a verdict
about the client.

That also retired an earlier claim. "Join Friends uses the same `SearchSessions` →
`RequestProbeInitiation` flow Ranked Match does" had been drawn from one `RequestProbeInitiation` at
09:44:32 in `acbserver-20260823-093904.log`. Reading the surrounding minute rather than the single
line: that client's last contact refresh, at 09:42:45, had returned `playing=0`, so it did not hold
the friend's session at all; it had just abandoned its own private session at 09:44:27 and was
matchmaking publicly. The real Join Friends attempt in that run is the *other* client's, at 09:44:10,
and it produced nothing. **A correlation read off one log line, without the minute around it.**

**Second, the row builder in `mp_scimitar_fin.elf`.** The contact list's status field is a literal
UTF-16BE `"0"`, `"1"` or `"2"` appended into a `|`-delimited record (format at `0x1C7B518`) by the
loop at `0x4202c0`, and the branch that chooses reads `contact+0x148` bit 0 (`0x420588`, via the
one-instruction getter `0x13991e0`) and then `contact+0x14C` (`0x420a90`). Tracing writers of those
two offsets: `contact+0x148` is set exactly once, in the constructor at `0x13994c8`, from its own
argument — the literal `1` at one friend-list build site (`0x14b8d64`) and `0` at the other
(`0x14b9448`) — and everything else touching either offset in the contacts module is a struct copy or
writes the *session* object's `+0x148` instead. Nothing this server sends reaches them. What the
server does drive is `contact+0x360`, `Contact::IsPlaying()`, written only by the
`RetrieveGameSessionFromContact` consumer at `0x139f6f0`; and that gates the join *action* at
`0x110354` (`JoinContactRequest` vs `MetaJoinContactRequest`, chosen on `contact+0x6B0`), not the
label. So the server supplies both of the things it owns, correctly, and the label is decided from
fields it cannot address.

Not everything closed. Which of `0`, `1`, `2` renders as `UNREACHABLE` is in the multiplayer FEU
inside `multi/dataps3.forge` and was not extracted, and the producer of `contact+0x148`/`+0x14C` was
traced to the friend-list builder around `0x14b8c80` — the same module as the
`sceNpBasicGetFriendPresenceByIndex` error strings and the
`npBasicEventHandler(event = SCE_NP_BASIC_EVENT_PRESENCE, …)` trace — but not to a specific `sceNp`
call. Both are recorded as inferred rather than dressed up.

### The emulator log on this machine is a different game

The obvious way to settle whether RPCS3 delivers the presence events this depends on is its log. The
one at `rpcs3-v0.0.41-.../log/RPCS3.log` is **Uncharted 3 (BCUS98233)** — `SYS: Title:` on line 242
says so — and its only `sceNpBasic` lines are import-table entries from `ppu_loader`, not calls. The
Brotherhood clients run in two Hyper-V VMs whose logs are not on this machine at all. Nearly an hour
went into that file before the title line was checked.

**Check whose log it is before mining it.** What the file did establish is worth one line: RPCN
connects and logs in successfully from this host (`rpcn: You are now logged in RPCN(testplayer1 |
testplayer1)!`). And `rpcs3.exe` itself carries `np_handler::send_basic_event`, the
`basic_event: event:%d, …` format and RPCN parsers for `FriendStatus` and `FriendPresenceChanged`, so
the presence machinery is implemented rather than stubbed — necessary, not sufficient, and not a
substitute for a log taken inside a VM during a Brotherhood session.

## `0x6D` read backwards, and why searches kept coming back empty

Chasing the above turned up a real server bug beside it. `AttrRequiredFreeSlots` (`0x6D`) had been
implemented as a *minimum number of free public slots*, on the reasoning — recorded in its own doc
comment — that "the mode's capacity less the caller's party size" describes what the searching party
needs. The client's side of that is **established**: `0x14d4f8` loads the mode capacity, `0x14d500`
subtracts the local party size, `0x14d51c` stores the difference under `0x6D`. But `ref/acb-rdv`,
which this server's `matchesQuery` claimed to follow, names the same identifier `MaximumCurrentSlot`
and rejects on `currentSlots > value` — a ceiling on how full the target already is. The two readings
diverge badly. On an eight-slot mode a solo player sends `0x6D=7`; as a free-slot minimum that admits
only sessions holding exactly one player, so **no session could ever reach three**, and the observed
values across the captures are 6, 7 and 8 against eight-slot sessions, so this was the normal case,
not a corner. Every client that searched and found nothing then created its own session, which is
exactly the pattern the logs show over and over.

Fixed to compare the ceiling as a ceiling; occupancy is now counted in the pool the session's own
`AttrSessionType` names, the way `ref/acb-rdv` picks it, and a session with no room left in that pool
is refused outright (that last part is inferred, not read off the client). Private sessions stay out
of ordinary search results as before, but through the session-type equality check rather than through
the slot arithmetic.

**"Follows `ref/acb-rdv`" was in the doc comment, and the code did the opposite.** The citation was
to the right function; nobody had re-read the comparison in it.

## A full sweep against an outside documentation set — 2026-08-25

Every file of `Phoenix-Assassins/acb-docs` was read against this project's own record: all 25 RMC
service documents, the Duplicated-Objects pair, and the four Misc pages. That set documents the
**PC and MacOS** builds, so nothing in it was taken on its word. The rule applied throughout was
that a name is adopted only where its declared **structure matches a layout decoded here
independently -- field types and order, one for one**; where the two disagree, this project's own
binaries win; and where that set carries only `unkUint1..6`, nothing was taken.

### Adopted, each on a type-for-type match

| Ours | Theirs | The match |
|---|---|---|
| `ubi_privacy_request.flag` | `GetTOS.htmlVersion` | qstring, qstring, u1 |
| `ubi_privacy_response.first/second/third` | `TOS.m_localeCode/m_content/m_storingInfoQuestion` | three qstrings, and the middle one being the rendered string was already established here |
| `ubi_account_problem.token` | `ValidationFailureReason.m_description` | u4 then qstring |
| `get_rewards_request.kind/identifier` | `GetRewards.sortExpression/cultureName` | u4, u4, qstring, qstring -- and the literal `"Code"` reads as a sort key |
| `news_header` fields 4,5,7,8 | `UserMessage.m_uiParentID/m_pidSender/m_uiLifeTime/m_uiFlags` | eight fields: five u32, a DateTime, two u32, matching down to the DateTime's slot |

Method names were taken the same way for `UbiAccountManagement`, `HermesPlayerStats`, `GameInfo` and
`ContactsExtensions`, so that an unobserved call now names itself in the log. `AC2RomeLeaderboard`,
`ACBProxyGameProfile` and `SonyNP` already carried names identical to theirs.

### Rejected, and where this project is further ahead

- **`TrackingExtension` method 1.** They call it `IsTrackingSessionActive` and say the name was
  assumed from the packet shape. `EBOOT.elf`'s own embedded DDL declares `GetTagConfiguration(string
  pid)` returning `bool isVIP`. The declared name wins, and the code -- which had been carrying
  their name while this project's own docs carried the right one -- was corrected.
- **Privileges.** Their table lists six identifiers. `internal/services/privileges.go` carries nine,
  read out of the enum at `0x2234b08`: `PLAY_ONLINE` 1, `LGS01`–`LGS04` 1000–1003, `SKIN01`–`SKIN04`
  1004–1007, `UPLAY` 1008. Nothing taken.
- **The leaderboard requests and `GameSessionByPlayerInfo`.** Theirs are `unkUint1..6` and
  `unkString`/`unkBool1`/`unkBool2`; ours are named from consumer addresses. Nothing taken, and the
  two hard-zeroed `unknown_a`/`unknown_b` pairs stay unresolved.
- **Protocol identifiers.** Their table puts `AC2RomeLeaderboard` at `0x77` and has no `0x73` at all,
  which is the same PC-derived numbering `ref/acb-rdv` carries and which this build refutes. Their
  `UplayWin` method numbering does not transfer either -- their own note says that schema came from a
  different game's binary and is missing two of ACB's methods.

### Corroborated without changing anything

`news_channel_response`'s field order (`gathering, name, class, locale, subscribable`) matches their
declaration and their example bytes exactly. `get_file_list_request`'s hardcoded `0` and `50` are
independently stated there. `ValidatePassword` carries password before username in their declaration
too, which had been recorded here as a curiosity of the wire order.

### Left open, to check against a capture

Their `ACBProxyGameProfile` has `GetACPLCash`, `GetACPLCollections` and `GetACPLLandmarks` taking no
parameters where this server reads an `sgid`, and its `UpdateContracts` takes a list of
`{contract_unlock, contract_success}` where this server reads one flat pair. Those definitions are
from the MacOS build and this server's Project Legacy path works against the console, so the
difference is most likely per-platform -- but it has not been checked against a capture.

Also recorded for later rather than acted on: their notification type/subtype table for the
server-initiated `0x0E`, the ACB tracking tag list for `0x24`, the `UPlayResult` code range
(`0xB0001`–`0xB0103`), and the Duplicated-Objects RMC method list -- 105 peer-to-peer methods that
this server never sees, being between consoles.

## The protocol space, read out of the binaries — 2026-08-25

Every protocol either build registers is now enumerated in
[`protocol-inventory.md`](protocol-inventory.md): 29 registered, 8 compiled in but never registered,
2 that are not in any binary at all. The identifiers came out of the registration call sites rather
than out of `ref/acb-rdv`'s `RMCP.cs`, which is the enum that had been wrong about `0x73`.

Two results are worth keeping here rather than only in the table.

**A protocol can be compiled in and still be unreachable.** `Health`, `Monitoring`, `MatchMaking`,
`Messaging`, `MessageDelivery`, `NewsAdmin`, `LocalizationAdmin` and `GameSessionAdmin` all have
classes and DDL headers in `mp_scimitar_fin.elf`, and no site anywhere passes their identifiers. The
client cannot call them. `Messaging` (`0x17`) is the one that matters in practice: this server
implements it as a stub and has never seen a call, which is now explained rather than curious.

**`PlayerStatisticsProtocol` is registered under two identifiers.** `EBOOT.elf` gives it 101
(`0x65`), `mp_scimitar_fin.elf` gives it 108 (`0x6C`). One class, one DDL, two builds, two numbers —
which is where the reference enum's "SinglePlayerStats" name came from, and it means `0x65` is not a
separate service to design for. Whatever answers `0x6C` should answer `0x65`.

### The disc build is not the build that runs — and `0x76` is the proof

`0x76` was written up in the first pass of this trace as a phantom: real traffic, 23 calls, but no
class, no DDL header and no registration site anywhere, with all 23 `li rN,118` instructions
accounted for as `__LINE__` values, ASCII conversion specifiers in a format parser, and an array
index. The conclusion drawn was that the name "Virgin" was invented by the reference enum.

**That was wrong, and the error was searching the disc build.** `dev_hdd0/game/BLUS30537` is `APP_VER
01.05`, and it is what every capture in `runtime/logs` was recorded against. The update's own
`mp_scimitar_fin.elf` carries a path the disc build has nowhere:

```
d:/assassin/147/tu4/ac2mp/code/teamvip/source/scimitar/assassin2/online/virgin/VirginProtocolDDL.h
```

So `VirginProtocol` is real, the enum's name for it was right all along, and it was **added by title
update 4**. Its identifier reads out the same way as everything else: the update's registration
helper `0x1445bd4` takes the id in `r5`, and a thunk at `0x35b3a0` calls it with a literal
`li r5,118` — the same helper that registers the eight stock Hermes protocols from RDVInterface's
init sequence at `0x14e7xxx`. Virgin is registered from its own site outside that sequence.
Constructor `0x78b208`, `operator new` tagged `VirginProtocolDDL.h` line 57; dispatcher vtable[23] at
`0x78aec0` compares the method id against `0x8001` and errors on anything else — **exactly one
method**, which is what all 23 observed calls use.

**The lesson is the one this project keeps having to relearn about evidence.** "Absent from the
binary" is only ever a statement about *the binary that was searched*, and `docs/binaries.md` has
said since 2026-08-24 that no address from the disc build carries over to the update. Every protocol
address in this repository was read from the disc executables; that is fine for the protocols both
builds share, and silently wrong for anything the update introduced. `0x76` is the first case where
the difference produced a false negative, and it will not be the last — the update is where the
live sessions actually live.

## Protocol `0x73` is `AC2RomeLeaderboardProtocol` — resolved 2026-08-25

**The structural coincidence recorded below was the answer, and the protocol id in `protocol.go` was
the thing that was wrong.** `EBOOT.elf` registers `AC2RomeLeaderboardProtocol` as **115 (`0x73`)**,
not the 119 (`0x77`) this project had taken from `ref/acb-rdv`'s `RMCP.cs`. Method 1 is
`SubmitStats`, and the 12-byte bodies are exactly its DDL request — `uint32 missionType`,
`qlist<uint32> friendIDs` (empty, so a lone zero count), `uint32 timeInMilliseconds`.

**How it was read, and why it is not another inference.** All five of `EBOOT.elf`'s protocol
registrations go through one helper, `0x7410a8`, called as `(connection, protocolObject,
protocolID)` with the id in `r5` as a literal immediately before the call:

| Call site | `li r5` | Protocol | Constructor | Wire id confirmed elsewhere? |
|---|---:|---|---|---|
| `0x3717cc` | 101 | `PlayerStatisticsProtocol` | `0x346af0` | — |
| `0x45f63c` | 111 | `TrackingExtensionProtocol` | `0x442c28` | yes, `0x6F` |
| `0x275abc` | **115** | **`AC2RomeLeaderboardProtocol`** | `0x70408` | **this finding** |
| `0x45481c` | 120 | `UplayWinProtocol` | — | yes, `0x78` |
| `0x1d78b4` | 121 | `ACBProxyGameProfileProtocol` | `0x6eec4` | yes, `0x79` |

Each constructor is identified by the `__FILE__` pointer it hands `operator new`: `0x70408` passes
`AC2RomeLeaderboardProtocolDDL.h` line 119, `0x6eec4` passes `ACBProxyGameProfileProtocolDDL.h`
line 134, `0x442c28` passes `TrackingExtensionProtocolDDL.h`, `0x346af0` passes
`PlayerStatisticsProtocolDDL.h`. Each class's method dispatcher independently corroborates the
identification by bounds-checking the method id against the count its DDL declares —
`0x705f0` admits 0..5 (six methods, matching `AC2RomeLeaderboardProtocol`), `0x704e0` admits 0..8
(nine, matching `ACBProxyGameProfile`).

**Three of those five ids are ones this server already answers correctly on the wire** (`0x6F`,
`0x78`, `0x79`). That is what makes the remaining two readable off the same pattern rather than
guessed: the method is validated against known-good answers in the same table, in the same binary,
from the same instruction sequence. **No registration site anywhere in `EBOOT.elf` passes 119.**

**A caution this finding earns.** `ref/acb-rdv`'s `RMCP.cs` was the *only* source the Hermes-range
ids in `protocol.go` ever had, and it is now known to be wrong about one of them for this build.
The rest of that range should be treated as unverified until each is read out of a binary the same
way. The gap at `0x73` in that enum was never evidence of a missing protocol — it was the hole left
by an id assigned somewhere else.

**What `missionType` indexes was read on 2026-12-25.** The 23 captured calls fall into two disjoint bands:
7–31 with figures of 2265–9210, and 103–107 with figures of 35–792. They are times and points, not missions
and groups as this entry first supposed. The game ranks a board from 100 up by the higher figure and one below
by the lower (`0x2761a0`, `0x1302fa4`), and adds the 100 itself when it submits points (`0x21e370`). A time is not
in milliseconds, but most likely in hundredths of a second. See
[the note on the replies](../research/notes/2026-12-25-challenge-replies.md).

**What is still open: which mission has which number.** It is not in the executable: `VRMissionLeaderboard`
is a replication class (name hash `0xF192ABA2`, registry entry at `0x222c7a0`, beside
`VRMissionGroupInfo`, `VRMissionInfo` and `VRMissionMissionInfo`), so its instances are authored in
the game's own data — `dataps3_acr_vr_room.forge` is the obvious place — not in `EBOOT.elf`.

**Why the client never minded being refused.** `SubmitStats` is declared as returning nothing at
all, which is exactly the behaviour the round-two notes below recorded as "consistent with
fire-and-forget telemetry" without being able to prove it: there was no reply to capture because
there is no reply.

`internal/services/ac2romeleaderboard.go` answers all six methods, and submissions are persisted to
`leaderboard_submissions` — every one of them, rather than a best-per-player reduced on arrival,
because the ranking rule is the part that rests on `timeInMilliseconds` being a time. (**Superseded on
2026-12-25:** the rule is known, as above. The Go server still ranks every board by the lowest figure, which is
wrong from 100 up. The Python server, `src/acb/services/challenges.py`, ranks both kinds rightly, and keeps the
best and the newest submissions of each player, in `challenge_scores`.) The five
reading methods (`GetFriendScores`, `GetPlayerRanks`, `GetRanksCount`, `GetRanks`,
`GetRanksNearPlayer`) are written from the DDL and have still never been observed from this build.
Their wire shapes agree with the decoders, which were read on 2026-12-25: they use the flat,
no-structure-header encoding that the `HermesPlayerStats` replies are confirmed to use on console. See [`services.md`](services.md).

**Everything below this line is the investigation as it stood before the id was read, kept because
its dead ends are still worth not re-walking.**

## Protocol `0x73`: single-player, shaped like a stat submission, not pinned down (superseded)

`0x73` is the one gap in `ProtocolID`'s Hermes range: it falls between `ContactsExtensions` (`0x72`)
and `HermesAchievements` (`0x74`), and `ref/acb-rdv`'s own `RMCP.cs` has the identical gap — that
project has never seen this protocol either, so there was nothing to read off it. 23 real calls to
`Protocol(0x73).method1` are in `runtime/logs/acbserver-20260813-211956.log`, all from `pid=65536`
(testplayer1's principal), all exactly 12 bytes.

**The session context is the strongest evidence recovered, and it is solid.** Filtering that log to
every call on `vport=15` — the connection these 23 calls arrived on — shows nothing but
`Authentication`, `Secure`, `Privileges`, `News`, `UbiNews`, `Localization`,
`UbiAccountManagement`, `TrackingExt`, `UplayWin`, `ACBProxyGameProfile`, and `Protocol(0x73)`. No
`MatchMaking`, `GameSession`, `Friends`, or `Messaging` — nothing from the multiplayer lobby side —
appears on this connection at all. That is exactly the protocol set `docs/binaries.md` already
attributes to `EBOOT.elf` (single player): Uplay, `TrackingExt`, Ubisoft accounts, and the Facebook
proxy (`ACBProxyGameProfile`). **`0x73` belongs with them, in `EBOOT.elf`, not `mp_scimitar_fin.elf`**
— this is read off which calls share a connection with which, not off any binary address, but it is
consistent across all 23 occurrences and there is no competing explanation for why a multiplayer
protocol would ride the same connection as three single-player-only ones and never once alongside a
lobby call.

The calls also come in a burst immediately after three `ACBProxyGameProfile.UpdateSaveGame` /
`UpdateAssassins` / `UpdateContracts` calls — the Project Legacy sync this server already answers
with silence ("the client reads no reply to this") — which is consistent with `0x73` being part of
the same post-login, single-player account-sync sequence, though the interleaving breaks down after
the first three calls (16 of the 23 fire back to back with nothing else between them), so this is
weaker than the connection-filtering result above.

**The wire shape matches `AC2RomeLeaderboardProtocol.SubmitStats` exactly.** Every body is 12 bytes:
a little-endian u32 that climbs across the burst (`0x07, 0x0a, 0x0b, ... 0x1f`, then jumping to
`0x67..0x6b`), four zero bytes, then a second u32 that varies. `docs/ddl/EBOOT.ddl.md`'s
`AC2RomeLeaderboardProtocol.SubmitStats` (method 1, confirmed at `0x77` both here and in
`ref/acb-rdv`) request is `uint32 missionType, qlist<uint32> friendIDs, uint32
timeInMilliseconds` — and an **empty** `qlist<uint32>` serialises as a single zero u32 (the count),
which reproduces the exact 12-byte, three-u32, middle-field-always-zero shape observed. This is a
structural coincidence worth taking seriously (`0x73` is itself an `EBOOT.elf` protocol per the
connection evidence above, and `AC2RomeLeaderboardProtocol` is confirmed to live in `EBOOT.elf` too,
per `docs/binaries.md`'s DDL tree table), but it is not proof of identity: nothing found ties `0x73`'s
method 1 to `SubmitStats` specifically, only to a request shaped like it.

Two ranges of the climbing first field were observed: `0x07`-`0x1f` (7-31, second field 2265-9210)
and `0x67`-`0x6b` (103-107, second field 35-792). The two ranges' second-field values sit on visibly
different scales, which argues against them being the same kind of quantity (e.g. both millisecond
durations) — one more reason to hold the "per-item stat submission" reading as a hypothesis about the
wire shape, not a decoded meaning.

**Ruled out: multiplayer ability/customisation IDs.** `abilitymanagermulti.xml` (75 abilities) and
`custommanagermulti.xml` (29 unlock conditions, 197 customisations) were the leading hypothesis
before the connection was filtered by `vport`. It does not survive that filtering: those blocks are
multiplayer character data, and this connection never carries a multiplayer call. The numeric ranges
do not fit well either (id 31 exceeds `custommanagermulti`'s 29 unlock conditions; the 103-107
cluster is a poor fit for either count), but the decisive objection is that the calls are not on a
multiplayer connection at all.

**Binary registration evidence was searched for and not found**, despite real effort:

- In `mp_scimitar_fin.elf`, `SetProtocolID` was located at `0x1413914` (confirmed the same way
  `ProtoNATTraversalRelay` and `ProtoSonyNP` already were: called directly with `li r4,N` before
  `bl 0x1413914`, immediately preceded by an `operator new`/constructor). All 42 call sites to
  `0x1413914` in that binary were enumerated; the 17 with a literal `li r4,N` right before the call
  cover exactly the stock Rendez-Vous protocols already in `protocolNames` (`1, 3, 10, 11, 14, 20,
  24, 25, 29, 31, 33, 35, 36, 39, 42, 83`) and nothing in the Hermes range — meaning the Hermes-layer
  protocols (`0x65` and up) are evidently not registered through this same call site pattern in this
  binary, consistent with `0x73` (and, on the single-player-only reading above, all of `0x73`'s
  neighbours) belonging to `EBOOT.elf` instead. The other 25 call sites run through a shared
  guard-checked singleton helper whose protocol-id argument is threaded through several layers of
  caller, and tracing it fully for one specific ID was not completed in the time available.
- `RDVInterface.cpp`'s protocol-client construction list was recovered from strings embedded in
  `mp_scimitar_fin.elf` (`PlayerStatisticsProtocolClient` through `SocialNetworksProtocolClient`,
  `Ln 1024`-`1071`). The line spacing between `ContactsExtensionsProtocolClient` (`Ln 1058`) and
  `HermesAchievementsProtocolClient` (`Ln 1065`) is the same ~7 lines as every other adjacent pair in
  that list, with no extra entry and no doubled gap — evidence, though not conclusive on its own,
  that whatever constructs `0x73`'s client is not in this same initialisation sequence. (Neither is
  `TrackingExt`, `0x6F`, which is independently known to live in `EBOOT.elf` — the same absence
  pattern.)
- A promising-looking lead in `EBOOT.elf` — a function at `0x1a125a0` called throughout the binary as
  `(this, id, stringConstant)`, including sites with `id=115` (`0x73`) and `id=121` (`0x79`,
  `ACBProxyGameProfile`, matching) — turned out to be a false trail. The string constant at one
  `id=115` call site resolves (file offset `0x1CA1D30`, i.e. runtime `0x1CB1D30`) to `"ExitGrabStart"`,
  an animation/action state name, not a protocol name. `115` there is an unrelated numeric argument,
  not this protocol's identifier. Recorded so the same dead end is not walked twice.
- No DDL parse tree in any of the three binaries covers `0x73`. This is unremarkable on its own —
  `docs/binaries.md` already notes most Hermes-range protocols (`RichPresence`, `Clans`,
  `MetaSession`, `GameInfo`, `ContactsExtensions`, `HermesAchievements`, `SocialNetworks`, `Virgin`,
  `UplayWin`, `ShopRenting`) have no embedded tree either.

**Net conclusion, and why nothing was added to `protocol.go`:** `0x73` is confidently a single-player
`EBOOT.elf` protocol (connection evidence), plausibly method 1 is a per-item stat/score/id submission
shaped exactly like `AC2RomeLeaderboardProtocol.SubmitStats` (structural evidence), but no name and no
binary address tie those two facts together the way this project's existing entries (`SetProtocolID(3)`
at `0x14c478c`/`0x14c47cc` for `NATTraversalRelay`, `SetProtocolID(83)` at `0x1408f14` for `SonyNP`)
are held to. Calling it `AC2RomeLeaderboard`'s sibling, or guessing a name like "MissionStats" or
"ChallengeStats," would be presenting an inference as an identification. `protocol.go` and
`protocolNames` are left unchanged; the router will keep refusing it with `ErrCoreAccessDenied` until
someone finds the `EBOOT.elf` construction site directly, or captures a reply body (none of the 23
observed calls in this log include one) to check the `SubmitStats`-shaped-response hypothesis against
real bytes.

### Round two: chasing code adjacency between `0x73` and `0x77`, all of it false

Pushed further on the specific idea that `0x73` and `AC2RomeLeaderboardProtocol` (`0x77`), being
structurally similar on the wire, might also sit near each other in `EBOOT.elf` — same registration
helper, a shared caller, or a name-string cross-reference. None of it panned out, and each dead end is
worth recording so it is not walked twice.

**The `AC2RomeLeaderboardProtocol` name strings have no findable cross-reference at all.** The class
name string appears twice in `.rodata`/`.data` (file offsets `0x200cb5b` and `0x200cb79`, 26 bytes
apart) and `AC2RomeLeaderboardProtocolDDL` once (`0x1c3d22d`). `EBOOT.elf` carries **no symbol table**
(`readelf -sW` returns nothing), and an exhaustive scan of every `lis`/`addis` instruction in the
binary paired with a following `addi`/`ori` on the same register — the pattern that correctly decoded
the earlier `ExitGrabStart` string address — found no code that constructs either address. A raw byte
search for the runtime addresses themselves (`0x201cb5b`, `0x201cb79`, `0x1c4d22d`, as both 4-byte and
8-byte big-endian values) also found zero hits anywhere in the file, meaning nothing references them
through a stored pointer/table entry either. The likely explanation, visible once `addis` instructions
using `r13` as base turned up (3,332 of them): the compiler is using small-data-area–relative
addressing through a register whose runtime value is never in the file (no `_SDA_BASE_` symbol
survives stripping), so these string constants are simply unreachable by static address arithmetic
without a live/emulated runtime to read `r13` from.

**`cmd/tools/ddlparse`'s DDL trees carry no protocol ID field to check against, confirmed from the
source.** `ddl.ProtocolDeclaration` (`internal/ddl/elements.go:204`) has only `Declaration` and
`NameSpace` — no numeric ID anywhere in the parsed structure. The wire IDs in `protocol.go`'s Hermes
range were never binary-sourced to begin with; they come from `ref/acb-rdv`'s `RMCP.cs` enum, which is
exactly why that project's own gap at `0x73` was a dead end from the start of this investigation, not
a new one.

**Three further "adjacency" leads were chased through raw immediate comparisons and each one broke
under closer inspection:**

- An unrolled loop at `0x18b5db4`-`0x18b5ef4` runs `cmpwi` against every value from 112 through 121 in
  strict sequence (`112, 113, 114, 115, 116, 117, 118, 119, 120, 121`), each paired with a `lwzu`
  reading a fixed-stride array and conditionally appending an index — including a `115`/`119` pair
  only 128 bytes apart, which looked promising at first glance. It is not protocol dispatch: the
  compared register is fed a compile-time-constant loop index in a fully unrolled fixed-count loop
  (walking some other 128-ish-entry table, condensing non-`-1` slots), and the sequence continues
  past 121 with no protocol meaning at either end. The IDs are loop counters, not protocol numbers.
- A large binary-search-style switch at `0x158ad84` compares against `81, 119, 150, 137, 129, 136,
  121`, interleaved with `20079, 20012, 20056, 20011` in the same function. Protocol IDs in this
  family top out well under 200; a switch that also branches on values in the 20,000s is dispatching
  on some other, much larger enumeration (event codes, achievement/message IDs) that happens to
  include 119 as one case among many unrelated ones. `115` never appears in this switch at all.
- The most convincing false lead: two functions call into what looked like a shared "protocol
  membership" helper — one comparing its argument against `{83, 119}` (`0x135833c`), the other against
  `{114, 115}` (`0x1122d78`), both calling addresses in the `0x15c5ae4`-`0x15c5af4` range right after
  the compare. Disassembling that address range directly shows it is not one function but the tail of
  the standard PPC `_savegpr0_N`/`_restgpr0_N` prologue/epilogue helpers GCC-family compilers splice
  in to save space (`std r26,-48(r1)` / `std r27,-40(r1)` / ... one instruction per register, entered
  at whichever offset matches how many registers that particular caller needs saved). Two unrelated
  functions landing in the same four-instruction window of a shared prologue stub is exactly what
  should happen by chance in a 36 MB binary with thousands of functions; it says nothing about the
  values `{83, 119}` or `{114, 115}` being related to each other. Recorded so the same "shared callee"
  read is not repeated — always disassemble the callee before treating a shared `bl` target as
  evidence, in this class of binary a shared target is more often a codegen artifact than a shared
  subsystem.

**Every standalone `cmpwi ...,115` site in `EBOOT.elf` (`0xa9a300`, `0xabad5c`, `0xba95a0`,
`0xbab54c`, and others) sits inside small integer-classification functions that return `1`/`2`/`3`-style
category codes off several unrelated case values (`10`, `30`, `115`, ...), dereferencing unrelated
object fields per case — general-purpose state/category logic, not a protocol factory.** None of them
resemble the `SetProtocolID`-adjacent pattern that worked in `mp_scimitar_fin.elf` (construct-then-
register immediately after an `operator new`).

**One real, if indirect, piece of behavioral evidence did come out of this pass — from the log, not the
binary.** Every one of the 23 `Protocol(0x73).method1` calls in
`acbserver-20260813-211956.log` gets an `UNIMPLEMENTED` error back from this server today, and the
client never once retries a `callID`, pauses, or drops the connection over it — `callID` 60 through 71
fire 60-135ms apart with nothing else interleaved, indistinguishable in cadence whether the previous
call errored or not. That is consistent with the "fire-and-forget telemetry" hypothesis specifically
(a call whose result gates nothing in the client), though `TrackingExt.IsTrackingSessionActive` in the
same log is a poor comparison to test it against — that call is a single once-per-session gate check
this server does implement (`internal/services/trackingext.go`), not a repeated fire-and-forget burst,
so the two don't share a comparable shape. This is suggestive, not proof: a client can equally ignore
errors on a call it *does* care about if its error handling is simply "log and continue," which is
common in this game's networking code elsewhere.

**Conclusion unchanged, and now on firmer ground for why it's unchanged.** No `SetProtocolID(0x73)`
address, no code-adjacency to `0x77`'s handler, and no shared-caller relationship were found after
deliberately hunting for all three. What was found is that `EBOOT.elf` is stripped of symbols, that
its DDL trees never carried protocol IDs to cross-check in the first place, and that several
tempting-looking immediate-comparison coincidences in a 7.2-million-line disassembly are exactly that —
coincidences, verifiable false the moment the surrounding function is actually read rather than just
the matching instruction. `protocol.go` and `protocolNames` remain unchanged. Closing this out for real
now needs either a decompiler with type/call propagation (Ghidra/IDA) to resolve the `r13`-relative
string references and follow the small-data area, or a live capture of a reply body to test the
`SubmitStats`-shape hypothesis against actual bytes — neither is available in this pass.

## `HermesPlayerStats` methods 4 and 5: two more calls with no decoder — 2026-08-24

Bodies for both were captured in `runtime/logs/acbserver-20260812-024337.log` (the first
`UNIMPLEMENTED` run) and `acbserver-20260812-093921.log` (a repeat from a different `pid`), and have
not recurred in any log since. Only `SendPlayerStats` (2) and `ReadPlayerStats` (3) are implemented
in `playerstats.go`; nothing here changes that, this just records what was seen so the next person
chasing an `UNIMPLEMENTED` line on this protocol does not start from zero.

`method4` (`callID=86`/`78`): 24 bytes, six little-endian u32s: `11, 2, 1, 20, 0, 0`. Not read
against a decoder — no structure is claimed beyond the raw words. `1` and `20` sit where a
`(stat, part)` pair would in `ReadPlayerStatsRequest`'s vocabulary, which is worth noting, but `2`
and the two trailing zeros do not fit that request's shape at all, so this is flagged as an
unresolved word sequence, not a parsed request.

`method5` (`callID=85`/`77`): 34 bytes: the same leading pair `11, 2` as `method4`, then an
unambiguous `qString` — a `u16` length `12` (`0c00`) followed by `testplayer1` (11 ASCII bytes) and
a NUL, 12 bytes total — then 13 trailing bytes (`00 01 00 00 00 00 00 00 00 00 00 00 00`) that do
not divide evenly into u32s and were not resolved. So `method5` carries an account name where
`method4` doesn't; a name-keyed stats lookup is a plausible shape for what the trailing bytes might
qualify, but nothing here confirms it.

The shared leading value `11` in both calls falls inside the `0x07`-`0x1f` range the `Protocol(0x73)`
investigation above documents as "climbing across the burst" for that protocol's first field — the
two protocols were not observed in the same log, so this is noted as a coincidence worth being aware
of, not treated as a link between them.

Both arrived back to back, in the same burst as the `Protocol(0x73)` calls documented above, on the
same single-player connection — consistent with a stats-family call the account-linking/summary
screen makes, distinct from the two multiplayer-facing methods this server already answers. Neither
has an address citation from either binary; nothing was disassembled for this entry, only the two
captured bodies were parsed against the existing wire vocabulary. **Inferred, not established** —
recorded so a repeat sighting has two prior data points to compare against, not so this counts as
resolved.

## FIND MATCH holds one game mode for the life of the search, and that is shipped behaviour — 2026-08-24

Both players in a two-console test session put themselves in FIND MATCH and never converged: the
server's own `sessions searched` log (enriched the same session with `attrLabel`, see the diff to
`gamesession.go`) showed one client searching `AttrGameMode` (`0x6C`) `=13` (`AdvancedWanted`)
forever, the other searching `=4` (unnamed) forever, each having created its own `Public` session
under its own mode and never seeing the other's. `AttrGameMode` and `AttrSessionType` are matched
exactly (`matchesQuery`, `gamesession.go`), so two sessions on different mode values can never see
each other — the server side of this is correct and was not the question. The question was whether
FIND MATCH is supposed to rotate through candidate modes while it searches, the way many console
shooters' quickplay does, and our protocol understanding is simply missing the mechanism that would
make that rotation happen.

**Established, from reading `mp_scimitar_fin.elf` directly: it does not rotate, and nothing in the
traced code is a broken or unreached rotation mechanism — it is a single value, re-read fresh on
every search, that nothing in the search loop ever changes.**

- The query builder is `MatchmakingServiceRDV2`/`TaskRDV2_SearchSession`, at file offset `0x14f6e4`
  (class/file tag strings `MatchmakingServiceRDV2.cpp`, `TaskRDV2_SearchSession.cpp` around file
  offset 30501680–30509392). It scans a caller-supplied `{id,value}` list for wire ids **110**
  (`0x6E`, `AttrSessionType`), **108** (`0x6C`, `AttrGameMode`), **101** (`0x65`, `AttrMapID`) and
  **100** (`0x64`, `AttrOpaqueCallerValue`) — the same vocabulary this project's own `gamesession.go`
  already has confirmed.
- There is a cached-flag fast path (byte at `+36` of a persistent object, gated at file offset
  `0x14f758`–`0x14f760`, `bne cr7,0x14f984`), and even that path does not reuse a stale copy of
  `AttrGameMode`: at `0x14f9d4`–`0x14fa4c` it independently re-scans a second list (rooted at
  `0x13a83c0`) for wire id 108 and overwrites just that field before the encoder call at `0x14cfb8`
  (traced back through `0x14d158`, where `li r4,108` supplies the wire attribute id). So the design
  is "read the current selection fresh every time," the opposite of caching a value that should have
  been advancing.
- `0x13a83c0` is a one-line accessor, `addi r3,r3,24; blr` — a fixed field offset, not a computation.
  `0x5509d0` and `0x1392d60` (its callers/siblings) are likewise plain accessors: no loop, no
  increment, no randomisation anywhere in the three.
- The search task's own retry/"still searching" gate is `Update()`, file offset `0x68c554`–
  `0x68c7fc` — the same function `docs/client-patches.md` §1.4 already documents two addresses inside
  (`0x0068c5e0`, `0x0068c740`) for comparing player-roster counts against a per-session minimum via
  `0x4fa7c0`. It contains no reference to wire id 108 or any mode-selection state at all: it is a
  pure roster-threshold gate on whether to keep searching, not a query-mutation loop that would
  advance the mode.

No rotation table, mode index, or "any mode"/"random mode" concept was found anywhere in this code
path. **Inferred, not established:** the field the query builder re-reads is almost certainly the
player's own pending-session/menu-selection object, populated once when FIND MATCH is entered — it
lines up with `CreateSession`'s own attribute vocabulary and was never observed to change without
menu navigation — but the specific UI write site that sets it was not located, so "backing out and
re-entering is what changes it" is read off behaviour, not off a write instruction.

> **Both open ends above were closed later the same day**, in "PLAY NOW and PLAYER MATCH are the
> same queue" below: the write site is the random draw at `0x11e054` (so "populated once when FIND
> MATCH is entered" is now established, not inferred), and every mode identifier including the 4
> left unnamed here is settled at once — `AttrGameMode` is the `idGameMode` of the archive's own
> `gamemode_*` document, so 4 is `wanted_2`. See [`matchmaking.md`](matchmaking.md) for the
> mechanism and the full table.

**Net conclusion:** this is shipped, intended behaviour, not a protocol gap. FIND MATCH holds one
mode for its whole search and requires leaving and re-entering the menu to pick another; the server
already reflects whatever the client asks for correctly. No change was made to `gamesession.go` or
any handler as a result of this investigation. Naming `AttrGameMode` value 4 remains unresolved — no
string table mapping mode integers to display names was found near the matchmaking code, and per the
existing note in `docs/methodology.md` §5, that most likely needs the still-open `OasisLineID`/
localisation-package work rather than another pass over the matchmaking code.

## The 01.05 title update, statically diffed against the disc build — 2026-08-24

The client under test moved from the disc build (`APP_VER 01.00`, the build every address in
`binaries.md` refers to) to the installed title update (`APP_VER 01.05`). Before any live session,
both update executables were decrypted and diffed against their disc counterparts, to answer two
questions: does anything in the protocol surface change, and what would let the server tell the two
builds apart. Everything below is read from the binaries; nothing here is from live traffic yet.

**Materials.** The update executables were decrypted with the launcher-stub klicensee
([`client-patches.md`](client-patches.md#2-decrypting-the-executables)) and placed, by hand, at
`dev_hdd0/game/BLUS30537/USRDIR/`:

| File | MD5 |
|---|---|
| `mp_scimitar_fin.elf` (update) | `45da115c8b9f8b2a88123a15f1577143` |
| `scimitar_final.elf` (update single player) | `d50b91e46a241354e9ed77a8dc5680be` |
| `EBOOT.elf` (decrypted 50 KB launcher stub) | `a3470932fbf973b393217f0d227699cd` |

The multiplayer decryption is corroborated twice over: it is byte-identical to an independent
decryption made a day earlier by a different pass, and it passes both checks `client-patches.md`
prescribes (the two title literals present; all seven DDL trees exactly at the documented update
offsets).

**Established, from the binaries:**

- **The identity constants are unchanged.** The update's default command line is byte-identical to
  the disc's: same online config ID (`1ebebc7e…`), same access key (`HgBfd54p`), same
  `/privatecode:250820101152`. A 01.05 client therefore reaches the same server, passes the same
  checksum, and nothing at the config or transport layer distinguishes the builds.
- **Every embedded DDL tree is unchanged.** The seven multiplayer trees differ only in the Quazal
  library stamp (`1.2.4.38522` → `1.2.4.39431`); a structural diff of the parsed trees with offsets
  stripped is empty. The eight single-player trees (`EBOOT.elf` vs. `scimitar_final.elf`) are
  identical including their stamps. Every protocol with a tree — Tracking, UbiAuthentication,
  AccountManagement, SonyNP, DOCore, SessionClock, DupSpace, ACBProxyGameProfile, the leaderboard
  service, PlayerStatistics, TrackingExtension — has the same methods with the same signatures.
- **The build stamp names the update's origin.** Disc:
  `ChangeList:50049;User:ggarcia;Branch:[Projects:perforce_depot];Time:Sun Oct 10 2010`. Update:
  `ChangeList:60257;User:yduchene;Branch:ac2mp/code/teamvip;Time:Tue Feb 08 2011`. The update also
  retains assert strings with `c:/CurrentWork/ac2mp/code/tu4/…` paths that the disc build strips —
  it is a TU4-branch relink with its diagnostics left in, which names many Hermes internals
  (`MatchmakingServiceRDV2`-adjacent task and event names) the disc build never spells out.
- **The reflection table grew by 39 classes and lost none** (10024 vs. 9985 records recovered by the
  same scan on both). The additions are the DLC-era content: the `AdditionalWorldData` family
  (`_Assassinate`, `_ChestCapture`, `_TeamVIP`), session type `ESPT_Chest`, `EVENT_VIPWAY`,
  `TeamVIPNavflowPath`/`Node`, the `MPEMT_Chest_*` message types, `MPEMT_MAXDLC1`/`MAXDLC3`,
  `UnlockConditionLevelAndDLC`, `GamePlaySpecialXPGain`, three new target-selection `Rule_*`
  classes, roster events (`OnlineEventPlayerAdded`/`Removed`/`Updated`), PSN blocklist events, and
  `OnlineEventUpdatedTemplarPyramidInfo`.
- **The settings schema is wire-identical.** All 46 reflection classes referenced by any settings
  document in this repo — the live `runtime/assets/gamesettings/` tree and both `TODO/1.05` trees,
  the ten top-level managers/params classes included — have identical member CRC and member type
  lists in both builds. The archive this server builds for the 1.0 client will deserialize on a
  1.05 client as it stands.
- **All fifteen `GBrick_*` types the 1.05 modes need are present in the PS3 01.05 executable.** The
  `TODO/1.05` modes (`assassinate`, `catsmice`, `pacman`, `teamvip`) are therefore servable to a
  01.05 client **undegraded** — the degraded-modes variants are only needed for 1.0. Sixteen
  disc-only bricks were dropped in the same refactor (`GBrick_Counter`, `GBrick_PlayerList`,
  `GBrick_SessionManager`, `GBrick_WhiteRoom`, the `GBrick_Select*` family, …), 83 brick literals
  total vs. the disc's 84 — so a 1.0-native mode leaning on those sixteen would degrade in the
  other direction on 1.05.
- **A token-level diff of the string tables** (`Task*`, `OnlineEvent*`, `*Service`, `*Protocol`,
  `*Request`, `*Response`) yields sixteen update-only names and zero disc-only ones. Most are
  client-internal state machinery (`CheckMenuLoadedRequest`, `WaitForWhiteRoomSpawnRequest`,
  `ActivateUpnpRequest`, …) or PSN-side blocklist plumbing (`UpdateBlockListRequest`,
  `TaskPSN_AddBlock`). `OnlineEventUpdatedTemplarPyramidInfo` is the one that smells like a
  server-fed feature, and it has **no** adjacent service or task strings — plausibly it rides an
  existing channel (`CommunityInfo` being the natural suspect), unresolved. Caveat on this whole
  bullet: the update keeps assert strings the disc strips, so a string's novelty is a lead, not
  evidence the code is new.

**Inferred, not established:**

- The `C` in the settings-archive name should become **60257** on 01.05, since `C` was established
  (disc, `0x1082d28`) to be the code changelist and the update's changelist is 60257. `D` and `S`
  could not be recovered statically — neither appears as an identifiable immediate or data constant
  — so the full name the 01.05 client requests (`gamesettings_C60257_D…_S….cxb`, presumably with
  `s6285`'s generation given the PC 1.05 archive) is one live `store item requested` log line away.

**What this diff cannot rule out:** the matchmaking, game session, PersistentStore/GameInfo and
Hermes statistics protocols have no embedded DDL trees, so a method added or reshaped there would
leave no static trace this pass would catch. The unhandled-packet logging added to the session logs
is the detector for that; a full 01.05 session from boot to match end is the experiment.

**Consequence for keeping the builds apart:** the two builds are indistinguishable at connect —
same keys, same config, same login surface. The first per-connection version fingerprint is the
settings-archive name in `PersistentStore.GetItem` (and the same name earlier in `GameInfo`'s file
listing), which arrives before the lobby. Version segregation therefore looks like: tag the
connection by the archive name it requests (`C50049…` = 1.0, `C60257…` = 1.05), serve one archive
per build with the fallback in `persistentstore.go` retired (exactly the plan
[`TODO/1.05/README.md`](../TODO/1.05/README.md) already sketches), and filter `GameSession`
search results by the tag so the two populations never see each other's sessions. The opaque
session attributes (`0x64`/`0x70`) are echo-only and cannot be relied on to differ per build,
though whether they happen to differ is worth one look in live 01.05 traffic.

## The PS3 01.05 client's archive name is `gamesettings_C60257_D50041_S6155.cxb` — 2026-08-24

Observed on first contact, the same day the static diff predicted its shape: the 01.05 client
requested exactly this name. `C` is the update's code changelist (60257, matching the build
stamp), and `D50041`/`S6155` are **unchanged from 1.0** — the update shipped no new data
changelist and no settings-schema bump, which independently corroborates the reflection diff's
finding that the settings wire format is identical across the two PS3 builds. This settles the
earlier entry's open guess: the speculation that `S` might follow the PC 1.05 archive's `s6285`
was wrong — that number belongs to the PC branch's own counters, not to a shared schema
generation.

Operationally: the client made this request against the pre-restructure server still running from
the morning, whose anonymous catch-all archive answered every settings name — so that session
played on the **1.0** settings tree (18 blocks, five modes), which the schema identity made
work. The 01.05 source tree is now catalogued under the announced name, so a restarted server
answers 01.05 exactly, with the full ten-mode tree.

## PLAY NOW and PLAYER MATCH are the same queue, and `AttrGameMode` 12 is Manhunt — 2026-08-24

> The mechanism this entry established is written up as reference in
> [`matchmaking.md`](matchmaking.md), in more detail than the account below. Read that one to find
> out how the client behaves; read this one for how it came to be known.

Two questions were open after the FIND MATCH entry above: whether the mode the client holds for
the life of a search is something the *client* enforces or merely something it asks for, and
whether the four multiplayer menu entries can be told apart on the wire. Both were chased, the
first statically, the second with a labelled two-queue capture on one console.

### The mode is a request, not a client-side requirement

Established by reading the non-empty search-result path in the disc `mp_scimitar_fin.elf`
(runtime addresses; the earlier entry quotes file offsets for the same region, so mind the
`0x10000`):

- The completion handler `0x15c94c` reaches the driver `0x155894`, which walks the parsed results
  (796-byte records) and calls the per-result processor `0x154e14`.
- `0x154e14` scans each result's attributes and, on wire id 108 (`0x6C`), at `0x155604`–`0x155618`
  extracts the returned session's mode and **stores it over** the pending-selection slot at
  `0x230a850+0xB4` -- the same slot the client's own mode draw writes at `0x11e168`. Wire id 101
  (`0x65`) is treated the same way at `0x1554bc`, into `+0xBC`.
- There is no `cmpw` between the returned value and the slot's previous contents anywhere in
  `0x154e14`, `0x155404` or `0x1555a8`. The client does not check that a returned session is
  running the mode it asked for; it adopts the host's mode and map and proceeds to join.
- No mismatch assert exists: the 01.05 build, which retains assert strings the disc build strips,
  has no string about a session-mode mismatch.

So the exact `AttrGameMode` match in `matchesQuery` is **our** enforcement, inherited from
`ref/acb-rdv`. The wire format is a flat list of equality pairs with no comparison operator, so
what "matches" means was always a server-side decision.

**Not determined:** what mode document the joiner actually loads. The adopted slot is read by the
on-screen mode line (`0x246464`) and written by the create-own-session path (`0x14e8a8`), so it is
the live pending-mode rather than a UI leftover, but the hop from there to the mode-descriptor
lookup at match start was not traced. Session content is plausibly host-fed over the
duplicated-objects layer regardless; that clause is inferred.

### The mode selection is a uniform random draw, not a rotation or a cycle

Filling the gap the earlier entry left open ("the specific UI write site was not located"): the
picker is `0x11e054`–`0x11ea84`, the function holding the `playNowSequence` string. It filters the
mode list to those whose descriptor minimum level (`+0x30`, the archive's `PlayNowMinimumLevel`)
is at or below the player's level (`0x5654b8`), draws an index from an LCG
(`state*1664525 + 1013904223`, state at `0x23572c0+4`) at `0x11e0d8`–`0x11e13c`, rerolls while the
id is 5, and stores the result at `0x11e168`. One draw per menu entry.

**The settings archive therefore controls the candidate pool**, through the level gate — what the
server serves bounds what the draw can pick. Narrowing the list was raised as a way to make two
clients likelier to agree and **rejected**: it works by reducing what players are offered, which is
a change to the service rather than a matchmaking fix.

### The four menu entries, on the wire

Three are distinguishable, one pair is not. From real-console traffic only (`192.168.1.100`,
`192.168.1.121`; peers on `127.0.0.1` and `172.18.0.1` are harness replays and were excluded):

| Menu entry | Signature |
|---|---|
| PRIVATE MATCH | `CreateSession` with `0x6E=2`, privacy flag `0x7=1`, capacity in the **private** pool (`0x4=8`, `0x3=0`). Never preceded by a search, and no captured query has ever asked for `0x6E=2`. Corroborated from the other side: `0x246464` branches on mode id 1 as the private-match id, and every private `CreateSession` carries `attr0x6C=1` |
| RANKED MATCH | `0x6E=0`, on both query and created session, with the public slot split (`0x7=0`, `0x3=8`, `0x4=0`). One real-console sample only |
| PLAY NOW / PLAYER MATCH | `0x6E=1`. **Indistinguishable from each other** |

The pair was tested directly on 2026-08-24 at 17:08–17:10: a PLAY NOW queue (Manhunt, Venice
Night) followed immediately by a PLAYER MATCH queue (Manhunt, Mont St-Michel) on the same console.
Every PLAYER MATCH query matched PLAY NOW's refresh bursts field for field -- `params=9`,
`0x6D=7`, `0x6C=12`, `0x6E=1`, `0x64=2885267121`, `0x72=2`, `0x70=4`, band ladder
`4/4 → 5/5 → 0/6 → 0/6`.

**The menu transition produced no network event at all.** No `AbandonSession` ended the PLAY NOW
session, no new `CreateSession` opened one, nothing fired on any other protocol: from 17:09:12 the
server saw 21 consecutive `SearchSessions` and nothing else, while the session created under PLAY
NOW stayed open throughout. There is no boundary to key on, let alone a field.

This matches the static picture: one search builder (`0x14cfb8`), one create builder, and the two
non-retry callers of the search builder are the *build* (`0x150f10`, query-mode word from
task+100) and *refresh* (`0x14fa64`, hardcoding query-mode 2 at `0x14f958`) phases of a single
search -- not two menu paths. The query-mode header word and the presence of `0x6D` are therefore
**phase markers, not menu markers**: both values appear within one menu entry's own burst, which
the capture shows directly (first burst `params=8` with no `0x6D`, every later burst `params=9`
with `0x6D=7`).

**Consequence:** a relaxation of `AttrGameMode` cannot be scoped to PLAY NOW and withheld from
PLAYER MATCH. The request carries the mode but never its provenance, and the server cannot see a
player-chosen mode differently from a randomly drawn one. Whether PLAYER MATCH lets the player
choose the mode at all is **not determined** -- the task constructor at `0x150d74` reads the value
from a manager object's `selectionObj+92`, and that field's write site was not found.

**The decision taken was to change nothing.** `AttrGameMode` stays an exact match, because the
scoping that would keep PLAYER MATCH out of a relaxation does not exist on the wire; and narrowing
the served mode list was rejected as well, for the reason above. Two clients drawing different modes
still never meet, and that is shipped client behaviour rather than a defect this server can fix
without changing what the client is offered or what it asked for.

### `AttrGameMode` 12 is Manhunt — and the archive names every mode, which we had denied

Both queues above displayed MANHUNT while every query and both created sessions carried `0x6C=12`.
That is the same class of evidence that named 3 and 13, so `gameModeName` named it — and, wrongly,
recorded Manhunt as the mode the archive calls `teamwanted`.

**That parenthetical was caught within the hour, by a support question that had nothing to do with
it.** Two players both believed they were queueing for ADVANCED ALLIANCE and never met; the log
showed one searching `0x6C=8` and the other `0x6C=13`, which is simply two different modes (the
second player had picked Advanced Wanted). Checking what 8 was meant the `idGameMode` attributes of
the `gamemode_*` documents, and those settle the whole table at once:

| `idGameMode` | document | `idGameMode` | document |
|---|---|---|---|
| 2 | `pacman` | 7 | `teamvip` |
| 3 | `teamwanted` | 8 | `advteamwanted` |
| 4 | `wanted_2` | 12 | `catsmice` |
| 5 | `vip` | 13 | `advwanted` |
| 6 | `assassinate` | | |

So **12 is `catsmice`, not `teamwanted`** — the MANHUNT observation was right and the engine name
attached to it was wrong. And 3 is `teamwanted`, which was separately confirmed as Alliance by a
completed match, so the display names do not track the engine names at all: Manhunt is `catsmice`,
Alliance is `teamwanted`.

**`AttrGameMode` is `idGameMode`.** This contradicts what `gameModeName`'s own comment asserted
earlier the same day — that the archive's numbering was "a different, unrelated index space" — which
was a conflation: the manager block's `Index` and `objID` fields *are* a separate space,
`idGameMode` is not. Four observations pin the identity (3 and 13 by completed matches, 8 and 12 by
on-screen mode names), and the practical consequence is that no further observation is needed to
name a mode id. Value 4, recorded as unnamed above, is `wanted_2`.

The lesson is the cheaper one to have learned twice: an attribute value was named from behaviour
when the file that defines it was sitting in `runtime/assets/` all along.

### Loose ends this session opened

- **`0x65` may not be the map.** The two sessions created during the Venice Night queue carry
  *different* `0x65` values (2479111774, then 1982001666), and no session was created during the
  Mont St-Michel queue to compare against. Our vocabulary calls it `AttrMapID`; that name is not
  earned yet. The map is in any case never a search criterion -- `0x65` appears in no query -- which
  is consistent with the player being unable to choose it.
- **The 01.05 band ladder differs from the disc build's.** The disc build widens the level band by
  a configured radius (`0x14d7a0`); the 01.05 client observed here goes own-band `4/4`, then band
  `5/5` **exactly** -- a different band, not a widened one -- then fully open twice. Four rungs, not
  six. Whether the compiled-in rung table changed or is being read differently was not chased.
- **`0x6F` is not a client matchmaking field.** The matchmaking attribute builders call
  `addAttribute` (`0x15bd208`) with ids {0,3,4,100,101,103,104,105,106,107,108,109,110,112} and
  never 111, and no `li rX,111` exists in `0x14a000`–`0x15e000`. It is set deeper, consistent with
  `services.md`'s "a boolean owned by Hermes". Its observed 3/0/2 correlation with ranked/public/
  private on created sessions is real but its write site is unknown.

## The leaderboard screens are `HermesPlayerStats` 5 and 4, and here is what opens them — 2026-08-24

The entry above recorded these two methods from a August-12 log, noted they had not recurred, could
name no trigger, and read `method5`'s tail as "13 trailing bytes that do not divide evenly into
u32s". Two of those three points are now wrong, and the third is answered.

**The trigger.** On the 01.05 client, PROGRESSION → RANKED LEADERBOARDS → WORLDWIDE → ALL-TIME
SCORE. The client sends `method5` and then, about a second later, `method4`; both are answered
`UNIMPLEMENTED`, and the screen shows "The Assassin's Creed: Brotherhood server is not available at
this time. Please try again later." Two menu entries beside it, PLAYER LEADERBOARDS and TEMPLAR
GRADE PYRAMID, have not been tried.

**The bodies**, from `acbserver-20260824-152405.log` at 17:46:50 and 17:51:38, identical on both
visits:

```
method5   0b000000 02000000 0c00 "testplayer1\0" 01000000 00000000 00000000
          u32 11, u32 2, qString(12), u32 1, u32 0, u32 0          -- 34 bytes
method4   0b000000 02000000 01000000 14000000 00000000 00000000
          u32 11, u32 2, u32 1, u32 20, u32 0, u32 0               -- 24 bytes
```

`method5`'s tail **does** divide evenly: the earlier reading mis-sliced the `qString`, whose `u16`
length of 12 covers `testplayer1` plus its NUL, leaving exactly three u32s after it. So both calls
are `(11, 2)` followed by either a player name or a range.

**Inferred, not established:** `11` and `2` are the board and its scope — the leading pair is shared
by both calls, and a board plus a worldwide/friends scope is what the two menus above the score
selection offer. `method4`'s `1, 20` is a page: rank 1, twenty rows, which is what a leaderboard
screen asks for. `method5` naming the caller is "and where do I stand". None of this is read off a
decoder; no address is cited here, and no reply shape is known at all — which is the part that
blocks implementing them.

**The cheap next experiment**, before any disassembly: open a *different* board from the same menu
and compare. Whichever of the two leading words changes names the board, and whichever stays put
belongs to the scope. Selecting FRIENDS rather than WORLDWIDE settles the other one. That is two
minutes at the console and would turn the paragraph above from inference into observation.

Also settled by this session: the calls are **not** single-player-only. The August entry saw them on
a single-player connection and reasonably guessed an account-summary screen; they arrive here on the
multiplayer connection (`vport=15`, principal 65536) right after a ranked match whose
`SendPlayerStats` this server recorded normally.

## The news page size follows the count, and never identified a screen — 2026-08-24

Three claims were made about the news surfaces today and two of them were wrong. Recorded because
the mistake has a shape worth recognising: a constant that was really a coincidence of the data.

The client's news requests differ only in their result range, so the range looked like the one way to
tell the screens apart — a page of 1 for the ticker, 10 and 20 for the news screens. Every session
before today carried `size=1` somewhere, which seemed to confirm it.

**It was the item count.** `GetNumberOfNews` is answered first and the client asks for exactly that
many headers. This server published exactly one item in every session up to 2026-08-24, so every
`size=1` in every log was "there is one item", not "the ticker is asking". Publishing three produced
`count=3` followed by `size=3` in the same session that had produced `count=1`/`size=1` an hour
earlier. The 10 and 20 come from callers that do not ask the count first.

So the ticker does not ask for one item, and does not show only the first: with three published it
runs all three titles together into one scrolling line. The single-player title menu rotates through
them one at a time, and the news screens list them — three presentations of one feed, none of them
distinguishable in the request. **Which caller asks for 10 and which for 20 is still not
determined**, and cannot be settled by page size either.

The lesson is the one the `0x6D` reversal taught in a different key: a field whose observed values
never varied was read as a constant with meaning, when what it really recorded was that our own data
had never varied.

## A crashed host's session outlived it and poisoned the search — 2026-08-25

A player created session 1 and their client was restarted — no `AbandonSession`, no DISCONNECT.
Nothing in this server ever removed a session except those two calls, so session 1 stayed registered
as live and joinable. The next PLAY NOW search returned it beside a real session; the joiner probed
the dead host (`NATTraversalRelay.RequestProbeInitiation`), timed out, blacklisted it, and spent one
of its five `MaxSessionToTry` attempts on a host that did not exist. Five such phantoms and a real
player is never reached — the `ACB_FAKE_SESSIONS` fixture had already demonstrated exactly that
arithmetic on purpose, which is what made the accidental version recognisable.

Participants leaked the same way with a different symptom: a joiner who vanished stayed in the slot
pools, the occupancy stayed inflated, and `matchesQuery` refuses a session with no room — so a ghost
could make a *live* session unjoinable rather than merely waste attempts.

**Fixed by reaping on both departure paths.** The gateway already stamped every inbound datagram
with a last-heard time (`Connection.lastIn`, used by `ByPID` to rank a principal's connections); a
sweeper now removes any connection silent past a threshold and runs the same principal-gone cleanup
a graceful DISCONNECT does, and `cmd/acbserver` wires that — secure endpoint only, since auth
connections are abandoned after login as a matter of course — to `Sessions.DropPrincipal`, which
destroys the sessions the vanished player hosted and removes them from any they had joined. A
`Migrating` session is treated the way `LeaveSession` treats it: kept for its adopter, ended only
when nobody who could adopt it remains.

**The threshold is a measurement.** The client's PING interval was undocumented; the binary's
settings table says 1000 ms (`0x146ba30`) and the wire disagrees. `cmd/tools/pinggap`, written for
this, reads every capture in `ref/captures` back and reports the inbound PING interval per peer and
every long silence with the packet that ended it: pings arrive every **10.03 s** at the median
(464 intervals across three multi-hour captures, and every smaller capture agrees), the longest
silence any connection survived is **20.02 s**, and every longer gap — 31 s and up — ended in a SYN
or a DISCONNECT, a restart or a goodbye rather than a live connection. The threshold is **60 s**,
three times the worst observed live silence; `ACB_REAP_AFTER` tunes it and `off` disables it. The
1000 ms table entry stands as an open discrepancy, recorded in transport.md rather than resolved.

The known cost: a client alive but silent past the threshold — under an emulator, a *paused* one —
is reaped, and on resume presents like the server-restart symptom (a session the server no longer
has), healing the same way. Against that, every crash used to leak one permanent phantom until the
server restarted.

**Confirmed on live traffic the same night**, including the case it was built for (`sessions reaped
for a vanished player principal=65537 ended=[1]` at 02:58:40) — and the first hour also showed the
log level was wrong. The Tracking pseudo-user (principal 105) was reaped at warn roughly once a
minute, forever, because the client re-runs its telemetry login on a cycle: every 40 to 100 seconds
per console (`acbserver-20260825-025418.log`, 02:55–03:00) it logs in as Tracking on the auth
endpoint, sends about four packets, never says DISCONNECT, and the next cycle recreates the entry
under the same peer key. Reaping it is correct; warning about it teaches an operator to skim past
the warning that matters. The reap line's level now follows what the removal cost — warn only when
the principal-gone cleanup reports it removed sessions, info when the connection owned nothing —
rather than judging on identity (which would hardcode principal 105) or on transport health (a
healthy connection can still strand a session).

## `MergeSystem` decides whether a chosen-game queue searches at all — 2026-08-25

PLAY NOW runs four pre-session searches before it hosts; PLAYER MATCH runs one. That asymmetry was
observed 27 times against 4 and used to scope a server feature, while the mechanism behind it stayed
unknown — which is a bad place to leave something load-bearing. It is now read out of the binary.

**PLAYER MATCH is the Flash command `PlayCustomGame`** (file offset `0x1cc0558`), handled beside
`PlayNow` in the same dispatcher (`0x42f204`, 01.05), building `playCustomGameSequence` and — for a
public or ranked session — the same 104-byte `FindSessionRequest` PLAY NOW uses. A private session
takes a different request (`0x122f64`) and never searches.

The discriminator is **field `+0x60` of that request**: PLAY NOW writes a constant 1 (`li r28,1` at
`0x124bd0`); PLAYER MATCH writes `(MergeSystem == 0) ? 1 : 0` (getter `0x5c5d20` at `0x122d18`,
stored `0x122e20`). It travels through the request's execute (`0x15f998`) into the search init
(`0x15f8b0`) — which sets the pass counter to a constant **5 for both menus** (`0x15f8c8`), killing
the "different counter" theory — and lands at task `+0x168` (`0x15ea30`). The give-up block
re-searches only while that word is nonzero (`0x163060`–`0x163068`); **flavour 0 falls straight
through to the create-own-session builder** (`0x15d614`) with four passes unspent, unconditional on
results or timing. The operator's timing/limit hypothesis is refuted.

**The value comes from this server.** `MergeSystem` is a field of `communityinfo.xml`, parsed at
`0x5f9314` into a 24-byte singleton at `[0x23852b0]`, and both archives catalogued here serve 1.

This closes a long-standing "no reader found" note against that whole block — a search failure, not
an absence. Five of its seven fields shape matchmaking: `MergeSystem` (the flavour above, and the
merge gate at `0x6a6554`), `PingLimit` (join-candidate latency ceiling, `0x164a50`), `LevelIncrease`
(the ladder's band radius, `0x15f428`), and `RegionActivate`/`LanguageActivate` (rung gates at
`0x15f0e8` and `0x15f348`).

**Inferred, not established — the motive.** The compiled logic reads as a deliberate pair of
policies: with merging on, a player who chose their game may host after one look because merging
will combine the half-empty lobbies later; with merging off, even a chosen-game queue must search
hard, because hosting alone would be terminal. A quick-match player, who will take anything,
exhausts the ladder either way. That is a reading of why the code is shaped this way, not something
the code states.

**Consequence for `internal/services/crossmode.go`**, which scopes cross-mode matchmaking to PLAY
NOW by answering the first search of a burst strictly: the guarantee is now mechanism-backed rather
than pattern-backed, **conditional on `MergeSystem` being served nonzero**. At 0 a PLAYER MATCH
queue would run a full ladder, reach a widened rung, and have its chosen mode substituted. Noted in
that file, in `.env.example`, and in `play-now-lifecycle.md`.

Still open: why four rungs and not the six a counter of 5 budgets. Two rung-skip gates exist
(`RegionActivate` at counter 1, `LanguageActivate` at counter 4, both served as 1) and there is a
14-bit per-task search cap in task `+0x20` bits 16–29 (`0x163038`) whose writer was not found.
`MergeSystem` values 2 and 3 are tested by the client (`0x168530`, `0x15b620`) and their meanings are
not determined.

## The 01.05 ladder is table-driven, and `MergeSystem` is a merge-direction enum — 2026-08-25

Two things had been left open and both were closable from the binary. Addresses are 01.05 runtime.

**Why four searches and not the counter's worth.** The premise was wrong twice over. The counter at
task `+0x110` is decremented *before* each search (`0x15e9f4`–`0x15ea00`), so a counter of 5 budgets
**five** searches, not six. And the counter does not decide the observed ladder at all: the task
carries a **rung plan** — a vector of 12-byte descriptors, pointer at `+0x20`, count in bits 16–29
of `+0x24`. When that plan is non-empty the issue routine bypasses the inline criteria construction
for the builder at `0x15dfe4`, which indexes the plan by the pass index at `+0x160` and shapes each
pass's level criteria from the entry; the give-up block then continues only while that index is below
`count − 1` (`0x1630c8`). **A burst runs exactly as many searches as the plan has entries**, and four
were present — which is also what produces the observed `4/4 → 5/5 → 0/6 → 0/6` band sequence that
the disc build's compiled relaxation cannot make.

So the disc/01.05 difference is a change of mechanism: the update added a table-driven ladder in
front of the counter ladder, and the counter machinery survives as a fallback that does not run here.

**The rung count is not server-controlled** — no served file carries a pass table. The two
`communityinfo` gates (`RegionActivate` at counter 1, `LanguageActivate` at counter 4) act only on
the fallback path, and they run **1 = run the rung, 0 = skip**: a zero falls into `0x15f358`, which
decrements again and issues anyway, merging two rungs into one. Serving them as 1, as this server
does, skips nothing. An earlier note here proposed those gates as the explanation for four rungs;
they are not.

Still open: what appends the plan's entries. (The claim in this paragraph that the task is embedded
at coordinator `+0xBF0` is **wrong** — see the 2026-08-25 entry below, which reads it off the
machine. The task is a separate allocation.) Its
constructor initialises the vector empty (`0x15d2ec`), and neither the re-issue branch (`0x163120`)
nor the request execute (`0x15f998`) writes it. A watchpoint on task `+0x24` during boot-to-menu
would settle it.

**What `MergeSystem` 2 and 3 select.** Not a boolean and not about level bands: it is a
merge-direction policy. Any non-zero value enables merging and gives PLAYER MATCH its single-search
flavour. **1** applies a directional rule at both the chooser (`0x16475c` → `0x164960`) and the
execution stage (`0x15b620`), keeping a candidate only when the local roster is no larger than
theirs — small lobbies abandon into big ones. **3** applies the chooser's rule only. **2** applies
neither, scoring every candidate by a step table with bonuses for country and `0x67` matches. The
instructions are established; reading them as directionality is inferred.

For a sparse server the enum changes nothing — two lone hosts are 1 against 1, so every value passes
the directional rules, which is why the observed merge worked under 1. Value 2 would remove the
asymmetry that stops two part-filled lobbies abandoning into each other, inviting churn. Keep
serving 1.

A lead recorded from an earlier cut-short run — a keyed table at coordinator `+0x17C` — was followed
and is a wrong turn: it is the current sequence's step registry, drained by `0x11fb08` into the
description stacks.

## The rung plan holds four entries, read off the machine — 2026-08-25

The static reading that 01.05 runs a table-driven ladder is **confirmed**: the plan's count word
reads `0x0004000A` — four entries in bits 16–29 — and stays that way through every rung, while the
counter beside it decrements 5, 4, 3 and is ignored. Four entries, four searches, which answers why
the ladder is four rungs rather than the five the counter would give.

Getting there took a wrong turn worth recording, because the failure was procedural rather than
analytical. The task was assumed to sit at coordinator `+0xBF0`; it does not. On the observed session
the coordinator was `0x50a6b910` and the task `0x50a3d720`, a separate allocation below it. Reading
the plan count at the computed address returned zeros, and those zeros were taken as evidence that
the plan is never built — a conclusion written into this log and the lifecycle document before the
address was checked. It has been reverted.

The right way to obtain the task is to read `r30` at a breakpoint on `0x15f0d4`, the decrement inside
the lazy-init path, which is where the ladder actually passes on this build — `0x15e9f4`, the
decrement on the normal path, is never reached.

Two lessons, both about the same thing. A value read from a computed address proves nothing until the
address is confirmed against something the machine hands you. And "the field is zero" is only
evidence when you know you are looking at the field.

Still open: what appends the plan's four entries. The task's constructor initialises the vector empty,
so they are added between construction and the first search.

## What a rung entry means, and where the producer hunt stopped — 2026-08-25

Following the confirmation that the ladder's length is the rung plan's entry count, three things were
established and one lead was killed.

**The plan is reserved, not grown.** The task's constructor `0x15d2ac` zeroes the vector header at
`task+0x20` and reserves capacity **10** (`li r4,10` at `0x15d578`, through the 12-byte reserve
specialisation `0x160a4e8`). That is why the live count word reads `0x0004000A` — capacity 10 in bits
0–15, count 4 in bits 16–29. The capacity matching the constructor's own literal is independent
confirmation that the field read on the console was the plan and not a neighbour, which matters given
that an earlier round of this work read the wrong object entirely.

**A 12-byte entry decodes** (from the query builder `0x15dfe4`): byte `+0` selects the `0x72` variant,
byte `+1` emits `0x67`, byte `+2` emits country `0x68`, and byte `+3` chooses between a banded query
(`0x69 = band − [+4]`, `0x6A = band + [+8]`) and a hardcoded span of `0`–`6`. The observed sequence
`4/4 → 5/5 → 0/6 → 0/6` is therefore two banded entries with small radii followed by two unbanded
ones. The band thresholds themselves are compiled-in data at `0x2132DBC` (`0–5, 6–10, 11–20, 21–40,
41–50, 51–1000`), which is why 6 appears as a one-past sentinel.

**`LevelIncrease`, `RegionActivate` and `LanguageActivate` are inert on this build.** All three are
read only by the inline criteria builder inside `0x15e9a4`, on the branch taken when the plan count is
zero. The plan is never empty here, so the query builder `0x15dfe4` runs instead and takes its radii
from the entries. An earlier entry in this log, and the lifecycle document, presented `LevelIncrease`
as the ladder's band radius; that is true only of a fallback this build does not use, and both have
been corrected.

**The lead from the previous round was wrong.** The struct copy at `0x15fc5c`–`0x15fc68` is not the
rung plan's `+0x20`/`+0x24`; it is a field-by-field copy of a different record, and following it a
third time is wasted effort.

> **Corrected 2026-08-25.** This entry originally said that copy belonged to the
> `Vector(VT_MatchmakingSessionsList)` at `task+0x54`, "whose elements are **84 bytes**". Both halves
> are wrong. The copy is a plain field-by-field struct copy spanning `+0x10`–`+0x24` and continuing
> at `+0x3C`, `+0x40`, `+0x44`, `+0x45`, `+0x50`, with no stride at all. And the candidate records at
> `task+0x54` are **796 bytes**, not 84 — see the 2026-08-25 join entry. The 84 was an inference from
> a copy that never had a stride, and it propagated into the lifecycle document; both are fixed.

**The producer was not found**, after a whole-binary search: no 12-byte `mulli` in the matchmaking
range, no other 12-byte reserve or resize touching the task, no 12-byte memcpy, no inline append
idiom writing a 12-byte stride, and every candidate store to `+0x24` accounted for as something else.
One artefact stands out: the constructor writes the 12-byte literal `{1,1,1,1, 0, 0}` to `task+0x318`
(`0x15d460`), which read as a rung descriptor is exactly a first-rung shape — a template something may
copy.

**No served value reaches the plan.** Both catalogued archives were scanned for anything ladder-shaped
and the only matches were values already accounted for elsewhere. The ladder's shape is not a lever
this server holds, which was the outcome most worth testing and is now answered.

A nuance worth keeping: `0x115654` *does* construct a task at coordinator `+0xBF0`, so that embedding
is real — the task observed live was a separate allocation, meaning either a second instance exists or
the observed pair was not the embedded one. Appendix G of the lifecycle document names the four reads
that would settle both that and the producer in one console session.

## The rung plan is already built when PLAY NOW is pressed — 2026-08-25

The first of Appendix G's four reads was taken on the console, and it answered the timing question
even though it did not name the producer.

Breaking at the sequence builder `0x1248d8` — the routine that assembles the PLAY NOW sequence when
the button is pressed, before the first search and before any network call — gave the coordinator in
`r3` as `0x50a5ad30`. The plan count word of the task embedded at coordinator `+0xBF0`, that is
`C + 0xBF0 + 0x24` = `0x50a5b944`, read **`00 04 00 0A`**.

Four entries, capacity 10, **already present at the press**. Two things follow.

**The producer runs earlier than assumed.** Every previous note here said the entries were appended
"between construction and the first search", and the next step named was to work backwards from the
ladder. That window is wrong: the plan is full before the press handler has done anything at all. The
producer runs at or before the coordinator's own construction, so `0x115654` and what it calls is
where the hunt resumes. This also explains why walking the re-issue branch and the request execute
found nothing — both run long after the entries exist.

**The embedded instance is a filled one.** The 2026-08-25 morning session found the live task at
`0x50a3d720`, a separate allocation from the coordinator at `0x50a6b910`, and this log recorded the
`+0xBF0` embedding as an unexplained nuance. It is now clear that the embedded instance carries the
same `0x0004000A` the separate one did. So both are filled; which of them the ladder steps through is
still undetermined, and no longer matters for the plan's contents — there is no instance whose plan
is empty.

Capacity 10 in the same word is the check that the read landed on the plan and not on unrelated
memory: 10 is the constructor's own literal (`li r4,10` at `0x15d578`). One thing was not done —
`r3` was taken as the coordinator on the strength of the breakpoint table rather than cross-checked
against the global at `0x0236DF50` on that same boot. Given the exact match including the capacity
literal, a coincidence is implausible, but the confirming read is one line.

Reads 2 to 4 of Appendix G — the entry pointer, the 48 bytes of entries, and the `task+0x318`
template — are still unrun, and still describe the entries rather than their producer.

## The packed vector word, and why the producer sweep could not have found the append — 2026-08-25

With the search window narrowed to "before the press", the 01.05 build was walked again. The
producer is still not named, but two of the assumptions the previous sweep rested on turned out to be
wrong, which is worth more than another negative.

**The packed word is the other way round.** Every earlier entry here, and the lifecycle document,
said the count lived in bits 16–29 of the word at `+0x24`. It is the **high** halfword that holds the
count and the low halfword that holds the capacity. The reserve helper `0x160a4e8` settles it twice
over: it compares `clrlwi(word,18)` — the low 14 bits — against the capacity it was asked for and
grows when that is smaller, and it takes `lhz` of the same field, the *high* halfword, as the number
of elements to copy forward (`count × 12`, `0x160a52c`ff). The merge-timer method agrees from the
other side, masking bits 2–15 with `rlwinm r0,r0,0,2,15` at `0x15cd4c` to test "plan is non-empty".
Nothing downstream changes: `0x0004000A` was always read as four entries with room for ten, and that
reading was right.

**The vector's base is `task+0x20`, not the task.** The header is `{data pointer at +0, packed word
at +4}`, and the constructor forms that address once — `addi r0,r3,32` at `0x15d2c4` — then carries
it in `r18` and hands it to `reserve(10)` at `0x15d594`. So a generic vector helper receives *that*
pointer and writes the count at `+4` of it. **The previous sweep searched for stores to `+0x24` of
the task**, which is an address the append never forms. That is why it found nothing, and it is the
correction that matters most for anyone picking this up.

Ground genuinely ruled out this round, with the corrected shape in hand:

- The plan is never addressed coordinator-relative. Nothing in the binary references `+0xC10` or
  `+0xC14`, so the producer works from a task pointer.
- Every `addi rX,rY,32` inside the task's own code — `0x15f5a0`–`0x15f808`, `0x161e74`–`0x162c18`,
  `0x164554`–`0x164e00` — is a 32-byte stride walking the session attribute list looking for keys
  110, 108, 101 and 112 (`0x6E`, `0x6C`, `0x65`, `0x70`). None of them is the plan.
- The 12-byte reserve `0x160a4e8` has exactly three callers in the whole binary: the task constructor
  `0x15d594`, plus `0x6914ec` and `0x1713db0`, neither in matchmaking.
- The coordinator-relative sites at `0x1168c4`, `0x116a04` and `0x116b74` build delegate objects that
  store the task pointer at their own `+0x40`. Not appends.
- The count is never incremented in place: `addis rX,rY,1`, which is what adding one to a
  high-halfword count compiles to, does not occur anywhere in the matchmaking range. The plan is
  filled wholesale by something that *sets* the count.

That last point is the useful one. A wholesale set with the element size in a register is exactly
what the reflection and serialisation machinery does, which was already the leading hypothesis and is
the one thing constant-based searching cannot reach. Rather than sweep again, the lifecycle document
now carries a live bracketing procedure (Appendix G) that needs no breakpoints at all: read the
coordinator out of the global at `0x0236DF50`, then read `C+0xC14` at successive menu states and see
which step flips it from `0x0000000A` to `0x0004000A`.

One incidental confirmation: `0x115654` is `bl 0x15d2ac` with `r3 = r31 + 3056`, so the coordinator
constructor really does construct the task in place at `+0xBF0`, and the reserve inside it takes its
allocator from the global at `0x23B5B98`.

**A note on where the executables are.** `binaries.md` already warns that a filesystem sweep once
concluded the decrypted `.elf` files were absent when they were not. That warning was earned twice:
this session repeated the same mistake, searching under `/mnt/f/rpcs3` when both builds live under
`/mnt/f/rpcs3_testing/rpcs3-v0.0.41-19598-357b7d44_win64_msvc/`. The disc build is in that install's
`games/AC Brotherhood [BLUS30537]/PS3_GAME/USRDIR/`, as `binaries.md` says; the **01.05 build is in
the same install's `dev_hdd0/game/BLUS30537/USRDIR/`**, which no document stated in full. All six
files there match the MD5s recorded in `binaries.md` and `client-patches.md`.

### The bracketing read, run — 2026-08-25

The coordinator global `0x0236DF50` read `0x50A80690`, so the embedded task's plan count sat at
`0x50A812A4`. It read **`0x0004000A` at the online main menu**, immediately after multiplayer
finished loading, before any menu was navigated or any button pressed.

So the fill happens during multiplayer startup. Every menu-driven hypothesis is dead, and so is the
task's own constructor: inside `0x15d2ac` the plan base `task+0x20` is formed once (`0x15d2c4`), kept
in `r18`, and used only for an init call at `0x15d2ec` and `reserve(10)` at `0x15d594`. The producer
runs after that constructor returns, before the front-end is interactive, and reaches the task
through a stored pointer — the coordinator-relative addresses `+0xC10`/`+0xC14` appear nowhere in the
binary.

Next read: the plan's data pointer at `C+0xC10` and the 48 bytes it points at. Concrete entry bytes
can be searched for directly in the ELF; if they were copied from a compiled-in table, whatever
copies it is the producer.

### The four entries, read verbatim — 2026-08-25

`C+0xC10` held `0x50665590`; the 48 bytes there were `01 00 00 01 / 0 / 0`, `01 00 00 01 /
0xFFFFFFFF / 1`, `01 00 00 00 / 0 / 0`, `01 00 00 00 / 0 / 0`. The decode in the lifecycle document
reproduces the observed `4/4 → 5/5 → 0/6 → 0/6` from those bytes exactly, so the entry layout is now
confirmed rather than inferred.

Two things fall out. The second rung is **not a widening**: `[+4] = −1` makes the lower bound
`band − (−1)`, so it searches the single band above the player, and the widening happens in one step
at rung 3 when banding is dropped. And bytes `+1`/`+2` are zero throughout, so the plan never emits
`0x67` or country `0x68` — which is exactly what every search this server has logged looks like. The
memory read and the packet captures agree field for field, by completely independent means.

**The template theory is refuted.** `task+0x318` read `01 01 01 01 00 00 00 00 00 00 00 00` on the
same console — the constructor's literal — while entry 1 is `01 00 00 01 …`. Nothing copies it.

**And the entries are not data.** The full 48 bytes, the first 24, and entry 2 alone appear nowhere
in either executable, and nowhere in the game's installed data files (both USRDIR trees scanned,
forges included). They are computed at runtime. Together with the earlier finding that the count is
set wholesale rather than incremented, that leaves a small routine running during multiplayer startup
that builds four descriptors and assigns them — not a table copy, not a deserialisation, and not
anything a server can reach.

The producer is still unnamed. Every question the Appendix G recipe was written to answer has now
been answered; this is the one it could not.

## The rung plan is served XML — 2026-08-25

The producer is found, and it reverses two of this project's conclusions.

A write breakpoint on the plan (RPCS3 memory breakpoints, which need an interpreter decoder and the
multiplayer ELF booted directly so the breakpoint is armed before startup runs) stopped in a routine
carrying `GBrick_Matchmaking` on its stack. That led to a family at `0x1713b10`–`0x1713f60` operating
on a 12-byte vector at `object+0x20` and a 48-byte one at `object+0x2C` — the task's own layout:

- `0x1713d64` is the plan's **clear**: reserve down, then mask the packed word with `0xC000FFFF`,
  which zeroes the count and keeps the capacity. This is the write that fired the breakpoint.
- `0x1713dc8` is the **append**: read the packed word, extract count and capacity, increment, write
  it back, then `data + count×12 − 12` and initialise the element — including `li r0,-1` /
  `stw r0,4(r9)`, which is step 2's `LevelRangeMinus`.

The clear's only caller, `0x69117c`, is inside an attribute parser at `0x691114` that compares UTF-16
names through `0x39764`. Those names sit at `0x1CEF7D8`ff: **`SearchParams`, `step`, `Language`,
`Region`, `Level`, `LevelRangeMinus`, `LevelRangePlus`, `UseNat`, `value`.**

`<SearchParams>` is a child of `<GBrick_Matchmaking>` in `gamemode_wanted_2.xml` — a file **this
server serves** — and its four `<step>` elements reproduce the console's 48 bytes exactly, including
the `-1`/`+1` of step 2. It is the only gamemode document with such a block, in either archive, which
is why one ladder governs every mode. A standalone ELF boot with no server never reached the append
at all, which is the behaviour that follows if the archive is the only source.

*(A scan of the installed game data was also run and reported `SearchParams` nowhere but in the
executable. Treat that as weak: it searched raw bytes, and the game's containers are compressed, so
it could not have found the string even if it were there. The archive evidence above does not depend
on it.)*

**Two conclusions are hereby withdrawn.** "No served value reaches the plan" and "the ladder's shape
is not a lever this server holds" are both false. The rung count is the number of `<step>` elements;
band widths are `LevelRangeMinus`/`LevelRangePlus`; country and language filtering are one attribute
each. The earlier scan missed it because it looked for ladder-shaped *numbers* and for a compiled-in
table rather than for an XML element — and a grep during this session that would have caught it
failed silently, because these archive files are CRLF and `grep` treats them as binary without `-a`.
**Use `grep -a` on `runtime/assets/gamesettings/`.** That one flag cost this hunt a full detour.

**A bonus identification.** `0x67` was on the "emitted, purpose unidentified" list. It is the
**language** filter, emitted when a rung's `Language` attribute is true. It has never appeared on the
wire because every served step sets `Language="false"` — and `Region="false"` likewise explains the
absent country attribute `0x68`.

### `0x67` is the PS3 system language id — 2026-08-25

One session settled it. The console's system language was changed from English to French and a
session created; the server logged **`attr0x67=2`**, where all 131 previously logged `CreateSession`
calls — every one from an English console — had read `1`. That is the `CELL_SYSUTIL_LANG_*` space:
`0` Japanese, `1` English (US), `2` French, `3` Spanish, `4` German, `5` Italian, and so on.

The result is clean because nothing else moved: `attr0x68` stayed `17`, which is `"us"` in the
111-entry country table at `0x220C208`. Country held while language changed, in the same session
record.

Worth noting *why* this needed an experiment when country did not. `0x68` is resolved by building a
string and walking that ISO-code table (`0x15e7f8`ff), so the table itself documents the value space.
`0x67` is returned as a bare id — field `+0xc` of the first live entry in a registry hung off the
manager singleton at `0x23AAEB0`, via `0xcc14ec`, with a sibling `0xcc1428` reading the second handle
of the same 0x38-byte pair. That class carries no allocation tag and no vtable type name, and there
is no language table anywhere in the executable to read the id against. Static analysis could
establish the axis but never the units; a single changed setting did both.

`quazal_types.ksy` now names it `language` and states the id space, and `proto-coverage.md` moves it
from "believed to be understood" to fully understood.

### `0x6B` and `0x70`, and why the two builds cannot match — 2026-08-25

The last two unidentified attributes in the PLAY NOW flow, taken as far as the binary allows.

**`0x6B` is a literal, not a mystery.** Both emit sites build it from `li r4,1` — `0x15d7f0` ahead of
the create writer at `0x15d800`, and `0x15eb74` ahead of every search at `0x15eb84`. There is no
archive value, no runtime field and no registry behind it. `constant_one` is not a placeholder for
something unidentified; a constant is genuinely all it is. Its role is an equality tag that is never
relaxed, which makes it a compatibility gate: a client that stopped sending it would match nothing.

**`0x70` is `task+0x50`**, and its mechanism is now established even though its origin is not. Both
the create writer (`0x15d880`) and the query builder (`0x15e2d4`) read that field. It arrives there
from the client's 0x24-byte session-config record, copied in a pair with `0x64` at `0x15f964`
(record `+0x14` → task `+0x50`, record `+0x10` → task `+0x4c`), which matches the account of those two
words already in `quazal_types.ksy`. It then **propagates**: on joining, the task walks the session's
32-byte attribute records for key 112 and copies that value into its own `+0x50`
(`0x15f7fc`–`0x15f82c`), so a lobby converges on a single value.

The value reads **0 on the disc build and 4 on 01.05**, and that is invariant — 132 logged sessions
across every game mode, and unchanged by the language switch that moved `0x67`. What writes the 4 was
not found; the `<GameMode>` attribute parser at `0x53e1ec` fills descriptor offsets `+0x0c` through
`+0x6c` and never touches `+0x50`, and the archive's `<GameMode>` attributes are byte-identical
between the two builds, so it is not a served value.

**The operational consequence is worth stating plainly:** `0x70` is a search criterion that is never
relaxed, so a disc-build client (0) and an 01.05 client (4) can never see each other's sessions, no
matter what this server does. Mixed-build play is impossible by construction.

> **Corrected 2026-12-27.** `0x70` does not tell the builds apart. It is the downloadable content that the player
> chose in the menu (01.05, `0x4d179c`), so 01.05 without any should send 0 like the disc build. The Python server keeps the
> two apart by the settings archive that each asks for. See [matchmaking.md](matchmaking.md#two-clients-two-ladders).

An earlier `.ksy` note said "a fresh host sends zero" for `0x70`. That was derived from the disc
build and is false on 01.05; corrected.

**A corroboration of the ladder finding.** `SearchParams`, `LevelRangeMinus` and `UseNat` appear
nowhere in the disc executable in any encoding — they exist only in 01.05. So the "two clients, two
ladders" difference this project chased for weeks is not a changed compiled table at all: the update
*added the parser*. The 1.0 archive carries the block; the 1.0 client cannot read it, leaves its plan
empty, and falls through to the six-rung counter ladder.

### Grepping a settings archive proves nothing — 2026-08-25

Twice in one session a search for `SearchParams` came back empty and was believed. Both were method
failures, and the pair is worth recording because they fail in opposite ways:

1. **Grepping the `.cxb` directly.** Blocks are compressed, so a plaintext search finds nothing
   whether the string is present or not.
2. **Decompressing with the wrong framing.** A hand-rolled reader that took a 4-byte length and
   decompressed once returned 3261 bytes of valid-looking XML from a 9792-byte document — a *partial*
   block that parsed fine and simply lacked the tail where `<SearchParams>` lives. Silent truncation
   is worse than an error, because the result looks like an answer.

The correct reader is `scimitar.ParseHeader` followed by `Container.Payload()`, which is what the
client does. `cmd/tools/internal/cxbpeek` now wraps it and takes either an archive or a block
directory, building the latter exactly as the server does at startup, so "what is in this file" and
"what will we actually serve" are the same command.

Checked with it: the PS3 1.0 tree, the PS3 01.05 tree and the PC 1.05 `.cxb` all carry an identical
9792-byte `gamemode_wanted_2` with `<SearchParams>` and four `<step>` elements. The server's own
build preserves it byte-for-byte, nested elements included — so the ladder this project spent weeks
attributing to the client is, verifiably, in the file this server hands over.

Add to the earlier lesson about `grep -a` on CRLF documents: **do not grep archives at all — decode
them.**

### The `MetaJoinSessionRequest` selector is the mode's `SessionType` — 2026-08-25

Working through the open questions, one fell cleanly.

§2 of the lifecycle document had recorded that PLAY NOW appends a `MetaJoinSessionRequest` instead of
a `FindSessionRequest` when "the object tested at `0x124bbc` carries 1 at `+12`", with the object's
identity unpinned. It is the **drawn game mode's `<GameMode>` descriptor**.

The chain: at `0x1249d0` the handler calls `0x575ba8`, which walks the mode list and returns the
entry whose `+0x44` equals its argument. `+0x44` is where the `<GameMode>` attribute parser stores
`idGameMode` (`0x53e128`), so the argument is the drawn mode id and the result is that mode's
descriptor. The field tested at `+0x0c` is where the same parser stores **`SessionType`**
(`0x53e144`). So `SessionType="1"` selects the meta-session path.

**It is unreachable on this archive.** All nine gamemode documents in the 01.05 tree and all four in
the 1.0 tree carry `SessionType="0"` and `IdMetaSession="-1"`. The path has never been observed
because no served mode enables it — and that makes it one more lever this server holds, should
anyone want to explore where it leads.

**A naming trap worth flagging.** The archive's `SessionType` is *not* the wire attribute `0x6E`,
despite both being called session type. `wanted_2` is `SessionType="0"` yet publishes `0x6E=1`
(public). The archive attribute picks the request kind; `0x6E` describes privacy. Conflating them
would be easy and would produce nonsense.

**And one that did not fall: the `RetrieveGameSessionFromContact` call site.** Four approaches
failed, recorded so nobody repeats them. The request has no class-name string of its own, unlike the
neighbouring `JoinContactRequest` and `MetaJoinContactRequest` at `0x1cb3510`ff. The operation name
`GetContactsSessionList` at `0x1d80150` is referenced by no `lis`/`addi` pair and by no pointer in the
file. The failure format string at `0x1d802e0` is reachable only through a pointer slot at
`0x2126aec` that no resolvable code sequence loads, so it is indexed out of a table rather than
addressed directly. And the known consumer `0x139f6f0` has neither callers nor pointers to it, so it
is an address inside a handler, not a function entry. The pattern says the send comes from generated
DDL glue carrying protocol and method as data — precisely what constant-hunting cannot reach. The
cheap route is live: this server receives the call, so a breakpoint at its dispatch and a look at the
client's return address settles it.

### How the three matchmaking messages are chosen — 2026-08-25

Chasing the open question "which integer renders which of the three messages" got most of the way
there, and clarified a layer split worth stating plainly.

The three strings are **Oasis string IDs**, not indices into a list. The localiser at `0xcc4a5c`
takes an ID in `r4` and dispatches on it with `xoris`/`cmpwi` pairs at `0xcc4a74`–`0xcc4a94`:

| ID | Message |
|---|---|
| `0x00047F94` | SEARCHING FOR SESSIONS |
| `0x0004B182` | ATTEMPTING TO JOIN SESSION |
| `0x0004BA5A` | EXPANDING SEARCH CRITERIA |

Each ID selects a **72-byte group of 18 language pointers** (`li r5,72` at `0xcc4b58`) in the table
at `0x1fa09c0`ff, and the current language index — the global at `0x21B24E4`, behind the getter
`0x10cfbdc` — picks one pointer out of the group. An earlier note here called `0x1fa09c0` "a table
gathering the three messages"; it is really the localised string table, and the three sit in it as
groups starting at slots 13, 31 and 49.

**A free corroboration of the `0x67` result.** Within a group, slot 0 is the untranslated placeholder
("OASIS ID NOT SET"), slot 1 is English and slot 2 is French — the PS3 system language numbering. The
console experiment proved `0x67` uses that numbering from the wire; this table shows the same
numbering in the binary's own data, by a completely separate route.

What remains open is only the upstream choice of ID, which is a UI-layer decision.

**And a layer split worth writing down, because it caused real confusion.** The settings archive owns
the *game data*: which modes exist, their rules, their matchmaking parameters, and the search ladder.
Flash owns the *menus*: it draws screens and sends UTF-16 command strings like `PlayNow` into the C++
code. Flash never sees the archive and does not define modes — the C++ draws the mode from the
archive's list after Flash has only reported a button press. So when this project says a question
"lives in the Flash layer", it always means on-screen text or menu behaviour, never game data. The
lifecycle document now says this in §1 rather than assuming it.

### Why `RetrieveGameSessionFromContact` could not be found statically — 2026-08-25

The call site is still unnamed, but the *reason* every approach failed is now understood, and it
turns the hunt into a single breakpoint.

Protocol identifiers in this client are normally set through `SetProtocolID`, which on 01.05 is
`0x1451740` (`stb r4,24(r3); blr`, the relink of the disc's `0x1413914`). Enumerating its 43 call
sites yields 17 protocol ids — `0, 1, 3, 10, 11, 14, 20, 24, 25, 29, 31, 33, 35, 36, 39, 42, 83` —
and **`0x72` is not among them**, which briefly looked like evidence the 01.05 client never calls
ContactsExtensions at all. It plainly does: the current session log has 44
`ContactsExtensions.RetrieveGameSessionFromContact` calls.

The client for `0x72` writes its protocol id **inline** instead: `li r0,114` / `stw r0,24(r29)` at
`0x13f16c0`–`0x13f16cc`, into the same `+24` field, as a word rather than a byte. That is why a sweep
of `SetProtocolID` callers misses it and why searching for `stb 114` misses it too.

**A false lead, recorded because it was briefly written up as a result.** A search for `114` stored
into a `+24` field turned up `li r0,114` / `stw r0,24(r29)` at `0x13f16c0`–`0x13f16cc`, and the
enclosing virtual method `0x13f13b0` was reported as the sender. It is not established. `+24` is not
a protocol field in that pattern: `stw <const>,24(rX)` occurs at hundreds of sites across the binary,
overwhelmingly with the values 0 and 1, so matching on it proves nothing. The descriptor built there
carries no method identifier either — `RetrieveGameSessionFromContact` is method **3**, and 3 does
not appear in it. Treat `0x13f13b0` as unrelated until something else implicates it.

**What is established** is the negative, and it is worth having: the id `0x72` is not a literal
anywhere. Neither `SetProtocolID`'s 43 call sites nor the 34 callers of the parameter-taking wrapper
at `0x14458e4` ever pass 114, and no `stb` of 114 into an object field exists. The id reaches the
client as data — a DDL descriptor or similar — which is consistent with every other dead end here and
means constant-hunting cannot close this. Any live approach has to start from the transport, not from
a named function.

## A second static pass at the open questions — 2026-08-25

An agent was set on the five statically-tractable open questions (PN-1, PN-3, PN-4, PN-5, PN-6). None
closed outright, but four advanced materially and one long-standing claim in this log turned out to
be wrong. Five of its address claims were spot-checked instruction by instruction before any of this
was written down; all five held.

**The correction first.** This log said the struct copy at `0x15fc5c`–`0x15fc68` belonged to the
`Vector(VT_MatchmakingSessionsList)` at `task+0x54`, "whose elements are 84 bytes". Both halves are
wrong, and the entry above is now marked. The copy has no stride at all — it is a field-by-field
copy spanning `+0x10`–`+0x24` and continuing at `+0x3C`, `+0x40`, `+0x44`, `+0x45`, `+0x50`. And the
candidate records really are **796 bytes**: the driver at `0x162f18` takes `addi r27,r3,84` for the
vector header and then `mulli r4,r31,796` at `0x163004` for the element, with the count at header
`+0x08` and the index at task `+0xEC`. Verified directly. The 84 was inferred from a copy that never
had a stride, and it had propagated for weeks.

*(796 is also the `<GameMode>` descriptor stride, which is worth knowing so the two are not confused
the way 84 was: the mode array is indexed by `mulli …,796` at `0x15d5f0` and `0x15e798`, from a
different base entirely.)*

**PN-6, the join — the gap is now much smaller.** Decoded: candidate records are polymorphic objects,
vtable at `+0x00`, attribute iterator at vtable `+0x10`, with session id at `+0x08` and ping at
`+0x14` as the only fixed scalars the filters use. The blacklist is a 48-byte-entry array at task
`+0x178` with packed count at `+0x180`, keyed at entry `+0x24` against the candidate's session id,
hit counter at `+0x1B0`. The pre-session path does not re-sort: it walks the vector in order and
attempts the first record passing every filter, so **candidate order is the server's response order**.
The readable trail ends where the station URLs are extracted (`0x162ac0`, `0x162ae0`) and the
coordinator moves to a connect state; the rest is a peer-to-peer Quazal connection this server is not
party to.

**PN-1 — the `0x70` chain is complete back to a named field.** `task+0x50` ← request `+0x58`
(`0x15f964`) ← **coordinator `+0x5490`** (`lwz r21,21648(r31)` at `0x124b08`). That master field is
zeroed in the coordinator's constructor at `0x115708` and has a setter/getter pair, `0x102db8` /
`0x102dc0`. The setter's five callers write literal `0` (`0x407814`), literal `1` (`0x407824`),
forwarded values (`0x407838`, `0x4d1824`), and — the interesting one — a copy from another object's
`+0x64` at `0x20a77c`, from a config object reached via the global `[0x2371D14]`. **No site writes
`4`**, so on 01.05 it arrives by propagation and its origin is upstream of that config object. The
right breakpoint is now coordinator `+0x5490`, not `task+0x50`.

**PN-4 — the meta-session path, read statically.** A 72-byte request (against `FindSessionRequest`'s
104), vtable `0x1FDCAC0`, execute at vtable `+0x08` = `0x5975d4` → `0x580050`, submitted through the
same `0x70d944`, advancing the coordinator with argument 2 where the ordinary path passes 1. It
**bypasses the search task entirely** — no rung plan, none of the `0x162xxx` machinery — building a
direct meta-session join from the mode template at coordinator `+0xB4`. The protocol and method it
finally emits are past `0x580220` and were not walked.

**PN-5 — richer negatives, same conclusion.** New and useful: **the string
`RetrieveGameSessionFromContact` does not exist in either build**, so the call is issued purely by
number and no name-based route exists. The DDL proxy strings `ContactsExtensionsProtocolClient` and
`ContactsExtensionsProtocolDDL.h` are present but have zero code references and zero data pointers.
No `0x00000072` word followed by a code pointer exists in the data segment. And every `li r4,114` in
the binary is the session *attribute* id being handed to the attribute registrar — all red herrings.
The id reaches the wire as runtime data; only a transport capture will find the caller.

**PN-3 — confirmed unanswerable from the binaries.** The three Oasis IDs appear nowhere as data or
immediates, only as the localiser's compare constants, so they originate outside the executable. The
localiser is wrapped by `0xcc4d3c` (118 call sites); its two matchmaking callers `0x16eed0` and
`0x16f00c` fetch the ID from a registry object (`0x16ed98`, ID at `+0x08`, keyed at `+0x0C`). The UI
state cell `[0x23B4748]` is touched only by menu controllers, never by matchmaking.

### The chooser is `0x1649a4`, and it is not the merge scorer — 2026-08-25

Folding in the second static pass left one contradiction: §6 called `0x1649a8` the join chooser,
while the pass reported it as the *merge* candidate selector. Chasing it turned up an error of the
kind worth recording, because it is a trap anyone can fall into.

`0x1649a8` has no callers, no branch targets and no data pointers — searching the whole binary finds
exactly one occurrence, its own disassembly line. That looks like unreachable code. It is not: the
function's entry is **`0x1649a4`** (`lis r9,562`, then `mflr r0` at `0x1649a8`), and this document had
been citing an address one instruction past the entry. **An address with no references at all is more
often an off-by-one into a live function than genuinely dead code** — check the preceding
instructions before concluding anything.

With the real entry, the callers settle it: `0x1649a4` is called from `0x168164` and `0x1686b8`, in
the same routine that drives the join — `0x162f18` from `0x168090` and `0x1686a8`, adjacent to both.
So it is on the join path, as §6 always said.

The merge scorer is a **different, adjacent function**, reached at `0x1643c8`, carrying the country
bonus (`0x16498c`), the `0x67` bonus (`0x164998`) and the sorted insert (`0x164940`) that Appendix B
already attributes to `MergeSystem` 2. Its tail ends four instructions before the chooser's entry,
which is what made the two easy to merge into one claim.

### A third pass, mostly refuted — 2026-08-25

A follow-up agent was set on the two remaining static leads. Its findings were checked the same way
as the previous pass's, and this time most did not survive. Recorded in full, because the errors are
more instructive than the results.

**Refuted: that attribute `0x70`'s `4` comes from the settings archive.** The argument was that the
value differs by build, that no code writes the literal, and that the field is zero-constructed and
untouched by the DDL deserializer. Three problems. The claimed zero-init at `0x323448` is
`stwu r9,100(r29)` — a pointer-walking store of an unestablished `r9`, not a zero-init — and other
stores to `+100` exist in the same region. The argument is also self-defeating: if nothing writes
`+0x64`, archive data cannot reach it either. And the decisive test is cheap, because this project
holds both archives: **the 1.0 and 01.05 trees are identical except for `gamemodemanagermulti.xml`**
(4 unlock conditions against 9), which contains no scalar that could be `0` on one build and `4` on
the other. PN-1 stays open.

**Refuted, and it would have been harmful: that `0x65` carries host station URLs and `0x6C` is a URL
copied to coordinator `+0xB4`.** The pass recommended this server's search reply carry both as
URL-bearing attributes. The handler testing for 108 is at `0x162c20` and copies the returned
session's **game mode** into coordinator `+0xB4` — the mode adoption this document has described for
weeks. `0x162bcc`, cited as the `0x6C` handler, is the attribute-iterator call at vtable `+0x10`.
Host addresses are not attributes: they are the session's own URL list, which this server already
sends and which the observed joins used. Acting on that advice would have broken a working path.

**Survives, and narrows PN-4 usefully.** `0x580050` was walked to its end: it builds a 36-byte
request, registers a completion-callback node (`0x16eb484`, vtable `0x1FDDE78`) and posts it, with
**no protocol or method literal anywhere** — and no `SetProtocolID` call site exists in the
`0x58xxxx`/`0x597xxx` region. So the meta-session path is defeated by the same data-driven dispatch
as PN-5, and its ids are not statically recoverable either. This is consistent with independently
established facts, though the walk itself was not re-verified.

**The lesson for future passes.** Two of three leads came back wrong in the same shape: a plausible
label attached to an address without a second corroborating fact — exactly the trap the brief warned
about. The first pass's five spot-checks all held; this one's did not. **Spot-check every claim before
it enters a document, and prefer a cheap decisive test over a long chain of inference** — the archive
diff took one command and settled a question the whole report was built around.

### Two more closed without a debugger — 2026-08-25

**PN-2 answered from our own logs.** The question was whether the menus can re-issue `PlayNow`
mid-cycle and silently redraw the game mode. No reverse engineering was needed: this server logs the
drawn mode on every search. Grouping all 1,024 logged searches into bursts by principal — splitting
on a gap over 10 s or a change in the query-mode word, which separates a pre-session queue from an
in-session merge search — gives 254 multi-rung bursts, and the mode changes within a burst **zero
times**. The six candidates a naive 15-second grouping produced all sit across a query-mode flip from
4 to 3 (a player leaving a session and re-queueing) or across a gap over ten seconds.

The burst-length distribution is a bonus: **244 of 254 bursts are exactly four rungs**. That is the
four `<step>` elements of the served `<SearchParams>` counted from the server side, independent of
both the binary reading and the console memory dumps that established them. Three independent routes
to the same number.

Caveat recorded in the stub: this is an absence over 254 observations, not a reading of the menu
code, and no genuinely long cycle against a populated server has ever been observed.

**PN-1 advanced materially: `0x70` is a selected bit.** The fifth writer of coordinator `+0x5490`,
`0x407838`, forwards a value computed by a bit-scan loop at `0x407778`–`0x4077c4`. `r11` starts at 1
and doubles (`slwi r11,r11,1`); the loop halts at the first bit **set in the mask at coordinator
`+0x548C`** (`lwz r10,21644(r3)`) and **not set in a reference mask** read at another object's
`+0x660` (`lwz r9,1632(r9)`), and that bit is stored. So attribute `0x70` is **one bit out of a
bitmask** — which explains everything observed about it: why the value is a small power of two, why
`4` is simply bit 2, why it never varies with game mode, session or language, and why the disc build
produces a different value from different mask contents. `+0x548C` is zero-initialised alongside
`+0x5490` in the coordinator constructor (`0x115704`/`0x115708`), as a mask field would be.

That also retires the search for a literal `4`: there is no such literal, and there never was one to
find. What remains is the meaning of the two masks.

**Both of these were reachable all along.** One needed a grep over logs this project had already
written, the other four instructions of context above a call site that had been listed as a "forwarded
value" and never followed. Worth remembering before commissioning another sweep: check what is
already on disk, and read the instructions immediately around an address before calling it opaque.
