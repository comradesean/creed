# Field semantics

What the values we send actually *mean*, established from `mp_scimitar_fin.elf` rather than copied
from the PC community server. Every entry says what reads the field, at which address, and how
confident that is.

Addresses are **runtime** addresses (file offset + `0x10000`), as RPCS3 reports them.

Confidence is one of:

- **high** — the instruction that consumes the value was read, and it can only mean this
- **medium** — the surrounding code makes it near-certain but one link is inferred
- **low** — consistent with the code but not pinned to a consuming instruction
- **unknown** — recorded so it is not guessed at again

## How this was established

Facts about the binary that make it navigable, so the search is not repeated:

- Text `0x10230`–`0x1b565b8`; string rodata `0x1b5be00`–`0x1d3f9f0`; data from `0x1d3fa00`.
- **`r2` (the TOC) is `0x20c9110`**, and the TOC slot region is `0x20c1110`–`0x20c9c6c`. Code takes
  the address of a string or a global almost exclusively as `lwz rX, <signed>(r2)` against a
  32-bit pointer in that region. A conventional `lis`/`addi` cross-reference scan finds nothing,
  which is why earlier searches came up empty.
- The `objdump` in this environment has no PowerPC support. `powerpc64-linux-gnu-objdump` does.
- Entry OPD at `0x1fffff0` gives `{entry 0x10230, toc 0x20c9110}`.

`0x1413914` is **`SetProtocolID(u8)`** — the whole function is `stb r4,24(r3); blr`. The RMC
protocol identifier is a byte at offset 24 of a protocol-client object. Enumerating the 42 call
sites of `0x1413914` and the `li r4,N` preceding each one gives the client's protocol map directly:

| Call site | Protocol | | Call site | Protocol |
|---|---|---|---|---|
| `0x13f1048` | `0x01` RemoteLogDevice | | `0x13e8284` | `0x1F` News |
| `0x14c478c`, `0x14c47cc` | `0x03` NATTraversal | | `0x13e6814` | `0x21` UbiNews |
| `0x14092c0` | `0x0A` Authentication | | `0x14c0574` | `0x23` Privileges |
| `0x1409164` | `0x0B` Secure | | `0x13e0d24` | `0x24` Tracking |
| `0x1409fb8` | `0x0E` GlobalNotificationEvent | | `0x13e9a84` | `0x27` Localization |
| `0x14bb9f0` | `0x14` Friends | | `0x14a3470` | `0x2A` GameSession |
| `0x13d9fd4` | `0x18` PersistentStore | | **`0x1408f14`** | **`0x53` SonyNP** |
| `0x1408b00` | `0x19` AccountManagement | | | |
| `0x13ebc0c` | `0x1D` UbiAccountManagement | | | |

Sites that take the identifier in a register are the generic base constructor `0x1407c58`, the
registry helper `0x1407da8`, and the Hermes `RDVCustomised` base constructor `0x14b1b18`. All three
are now traced — see "Register-taking call sites" below.

**This table is `mp_scimitar_fin.elf`'s and is not a list of everything the game speaks.** `0x6F`
TrackingExt and `0x78` UplayWin arrive from `EBOOT.elf`, which registers its own set.

### Register-taking call sites: `0x1407c58`, `0x1407da8`, `0x14b1b18`

`0x1407c58(r3=this, r4=id)` and `0x14b1b18(r3=this, r4=id)` are both a base protocol-client
constructor with an identical body: store a vtable pointer at `+0`, and — only if `r4 != 0` — mask
`r4` to a byte and call `SetProtocolID` (`0x1413914`) directly with it, same as every literal site
above. `0x1407da8(r3, r4=client, r5=id)` is a "register with the interface" helper: it makes an
indirect call through `client`'s own vtable slot `+100` (arguments `(client, *(r3+8))`, a
registration/lookup method), then calls `SetProtocolID` on `client` with `r5` masked to a byte. All
three, when the id argument is `0`, skip the `SetProtocolID` call entirely — `0` is a
"use-the-class-default" convention seen at every one of these sites, not a real identifier, and a
real constructor always overwrites it once the id is known.

Each function has exactly 3 static call sites in `.text` (confirmed exhaustively: neither `bl` nor
any 8-byte literal reference to any other address exists for these functions beyond what's listed).

- **`0x1407c58`** — `0x1407d18` (its own `r4==0` fallback path recursing into itself, not a distinct
  registration), `0x1408f08` (SonyNP, `0x53`, already in the table above), and `0x1add38c`. The last
  is a tiny standalone factory (`0x1add35c`–`0x1add3a4`) that allocates a 60-byte object tagged
  `Client/SonyNP/SonyNPProtocolDDL.h` — the same tag `0x1407c58` uses internally at `0x1407cf4` for
  its own generic fallback, so the tag identifies shared boilerplate, not this site's class — and
  calls `0x1407c58` with `r4=0`. **This factory has zero references anywhere else in the binary**: no
  `bl`, no `b`, and no literal 8-byte function-descriptor pair `(0x1add35c, 0x20c9110)` exists
  anywhere in the file. Confidence **high** that it is unreferenced by any direct or OPD-style
  indirect call this search can find; **medium** that this makes it actually unreachable at runtime,
  since a call computed purely by register arithmetic would not appear in either search.

- **`0x14b1b18`** — `0x14b1cfc` (its own `r4==0` fallback, identical shape to `0x1407c58`'s),
  `0x1b0c670` (inside a standalone factory `0x1b0c640`–`0x1b0c688`, same tag-and-`r4=0` pattern,
  **also zero references anywhere in the binary** — same dead-code finding as `0x1add35c`), and
  `0x14a8d28`, which is live — see below.

- **`0x1407da8`** — 9 sites. `0x1407e80` is inside `0x1407da8`'s own body (a continuation, not a
  distinct call). The other 8 are all inside one function at `0x13d5e94`, reached through
  `0x14a8800`'s single call site `0x13d5f40`, which is itself inside `0x13d5e94` — `0x14a8800` is a
  plain dispatcher that runs the 8 registration sites in sequence, gated by 8 one-byte feature flags
  read from the client object at offsets 443–445 and 447–451 (offset 446 is never read — see below).
  No direct or literal reference to `0x13d5e94` itself was found either, so its own reachability has
  the same caveat as the two dead factories above; unlike those two, though, its output is internally
  consistent and independently corroborated by class-name strings (below), which is why it is treated
  as live rather than dead.

Each of the 8 `0x1407da8` sites in `0x13d5e94` first allocates a class-specific object (its own
`operator new` call, tagged with a file and line in `RDVInterface.cpp`) through a small constructor
unique to that class, then calls `0x1407da8` with a literal `li r5,N` immediately before it —
confidence **high**, same bar as every literal site in the table above:

| Call site | `li r5` | Protocol | Class (from the `operator new` tag) |
|---|---|---|---|
| `0x14a8d40` (base via `0x14b1b18` at `0x14a8d28`) | `108` | `0x6C` PlayerStatistics | `PlayerStatisticsProtocolClient`, `RDVInterface.cpp` Ln 1024 |
| `0x14a8cc4` | `109` | **`0x6D` RichPresence** | `RichPresenceProtocolClient`, `RDVInterface.cpp` Ln 1031 |
| `0x14a8c48` | `110` | `0x6E` Clans | `ClansProtocolClient`, `RDVInterface.cpp` Ln 1038 |
| `0x14a8bcc` | `112` | `0x70` MetaSession | `MetaSessionProtocolClient`, `RDVInterface.cpp` Ln 1044 |
| `0x14a8b50` | `113` | `0x71` GameInfo | `GameInfoProtocolClient`, `RDVInterface.cpp` Ln 1051 |
| `0x14a8ad4` | `114` | `0x72` ContactsExtensions | `ContactsExtensionsProtocolClient`, `RDVInterface.cpp` Ln 1058 |
| `0x14a8a58` | `116` | `0x74` HermesAchievements | `HermesAchievementsProtocolClient`, `RDVInterface.cpp` Ln 1065 |
| `0x14a89c4` | `117` | `0x75` SocialNetworks | `SocialNetworksProtocolClient`, `RDVInterface.cpp` Ln 1071 |

`0x6F` (id 111) and `0x73` (id 115) are conspicuously missing from this sequence: the dispatcher
skips straight from checking client-object offset 445 to offset 447 (no check of offset 446 exists at
all), and the `li r5` sequence jumps from 114 to 116 with no site between. `0x6F` not being
registered here agrees with [services.md](services.md)'s existing, separately-derived finding that
`mp_scimitar_fin.elf` never registers `TrackingExt` — independent corroboration, not a repeat of the
same evidence. `0x73` has no name recovered anywhere in this binary and is simply absent from this
build's Hermes set as far as this trace goes.

**`0x6D` RichPresence is confirmed registered, confidence high**: both the literal `li r5,109`
argument into the `SetProtocolID`-calling `0x1407da8` (at `0x14a8cbc`/`0x14a8cc4`), and the class name
string `RichPresenceProtocolClient` at that object's own `operator new` tag (allocation at
`0x14a8c7c`/`0x14a8c94`, tag string resolved through TOC slot `r2-5060` → `0x1d37028`), agree.

**`0x1B` MessageDelivery and `0x76` Virgin were not found at any of these register-taking sites** —
confidence **medium** that neither is registered by `mp_scimitar_fin.elf` at all. Medium rather than
high because `SetProtocolID` has 42 call sites total in this binary and only the ones reachable
through these three functions were traced here; other direct call sites exist beyond both this table
and the literal-`li r4,N` one above. Two further observations, both consistent with "not registered":

- The strings `src/Client/MessageDeliveryServer.cpp` and `src/Common/MessageDeliveryProtocolDDL.h`
  **are present** in this binary's rodata — the source was compiled into this build at some point —
  but **no TOC slot anywhere loads either string's address**: a scan of the whole file for a 4-byte
  pointer to either string found nothing. Every class this document identifies elsewhere is reached
  through exactly such a TOC load; its absence here matches the "compiled but not wired up" pattern
  [methodology.md](methodology.md) documents for `TaskRDV_GetUbiAccount`.
- No string containing `virgin` (case-insensitive) exists anywhere in the binary. `Virgin` is not
  merely unregistered here — nothing suggests it was compiled into `mp_scimitar_fin.elf` at all.

**Corrected 2026-08-25, for `0x76` only.** Everything above remains true *of the disc build*, and the
reading of it was right: Virgin is absent from that binary. It is not absent from the game. The
**01.05 title update's** `mp_scimitar_fin.elf` carries
`d:/assassin/147/tu4/.../online/virgin/VirginProtocolDDL.h`, registers the protocol as `118` from a
thunk at `0x35b3a0` through the update's registration helper `0x1445bd4`, and this server has since
answered 23 real calls to it. The lesson is about the method, not the conclusion: a negative result
in one binary was reported as a fact about the title. `0x1B` MessageDelivery is untouched by this and
still stands as written. See [`protocol-inventory.md`](protocol-inventory.md).

## The same, for `EBOOT.elf`

The single-player executable is a *different* binary with different addresses, and it is far easier to
read than the multiplayer one. Four facts make it navigable:

- **VA = file offset + `0x10000`**, from both `LOAD` headers: file 0 → `0x10000`, file `0x1e70000` →
  `0x1e80000`. Text runs file `0x200`–`0x1b78588`.
- **`r2` (the TOC) is `0x201F740`**, read from any `.opd` descriptor; entries are `{u32 func, u32 toc}`.
- **String references are plain `lis`/`addi` immediate pairs, not TOC loads.** This is the opposite of
  `mp_scimitar_fin.elf` and it is why cross-referencing works here: a symbolic scan over `.text`
  resolves them without chasing indirections.
- **Scaleform key strings are UTF-16 big-endian**, 2-byte aligned. A little-endian search still finds
  them, shifted one byte, producing odd addresses that never cross-reference. This has cost time three
  separate times.

`0x745E50` is **`SetProtocolID(u8)`** in this binary — same one-instruction body, `stb r4,24(r3); blr`,
found by the same signature. It has 36 call sites; the 16 preceded by a literal `li r4,N` are:

| Call site | Protocol | | Call site | Protocol |
|---|---|---|---|---|
| `0x74E9CC` | `0x00` | | `0x76876C` | `0x1D` UbiAccountManagement |
| `0x72832C` | `0x01` RemoteLogDevice | | `0x75EEE8` | `0x1F` News |
| `0x743DF8` | `0x0A` Authentication | | `0x761D1C` | `0x21` UbiNews |
| `0x743CCC` | `0x0B` Secure | | `0x762690` | `0x23` Privileges |
| `0x741B88` | `0x0E` GlobalNotificationEvent | | `0x756108` | `0x24` Tracking |
| `0x7655E4` | `0x14` Friends | | `0x759E3C` | `0x27` Localization |
| `0x75C724` | `0x15` | | `0x75C730` | `0x32` |
| `0x7425FC` | `0x19` AccountManagement | | `0x7434E4` | `0x53` SonyNP |

The remaining 20 take the identifier in a register. **`0x6F`, `0x78` and `0x79` are among them** — they
are known to be EBOOT-registered from traffic, not from this table, so their absence here means the
enumeration is incomplete rather than that the binary does not speak them.

`0x15` and `0x32` appear here and *not* in the multiplayer set. The News client is tagged
`src/Client/NewsClient.cpp` 24 instructions after its registration, and UbiNews
`src/Client/UbiNewsClient.cpp`, which is how the two were confirmed rather than guessed from adjacency.

## `NewsHeader` — `0x1F` GetNewsHeaders

The layout is in [services.md](services.md) and [the protocol reference](protocol/reference.md).
What the fields *do*:

| Field | Purpose | Confidence |
|---|---|---|
| `text` (string 1) | **Notification.** The item drawn on the title menu. The fill loop at `0x2E3628` reads it through the accessor at `0x178D2C8`; the delegate at `0x125CC50` passes it to Flash as `DisplayNewsItem(text, "", link)`. Confirmed on console: the configured text appears on the main menu. | **high** |
| `link` (string 3) | **Notification.** Opened by the menu's `LinkNewsItem` event (`0x12A6290`), which copies it into the controller at +468 and switches to page 4. | **high** |
| `publisher_name` (string 2) | **None on this screen.** Decoded and never read. It cannot be omitted — the decoder reads three strings regardless — and must not be empty. | **high** |
| `recipient_id`, `recipient_type` | **Game logic.** The client matches the header against the recipient it asked about; type 2 is a Gathering. | **high** |
| `id` | **Game logic.** Identifies the item within the channel. | medium |
| `publisher` | **Authentication-adjacent.** A principal identifier. Nothing has been seen to resolve it. | low |
| `unknown_5`, `unknown_7`, `unknown_8` | **Not understood.** Three `u32`s the decoder reads and this document cannot place. Sent as zero, and the menu draws the item, so zero is at least not fatal. If they are display and expiration times, zero dates them to 1970. | **unknown** |

**Renamed 2026-08-25; the confidence rows above are what still stands.** `Phoenix-Assassins/acb-docs`
declares a `UserMessage` whose eight fields match this header one for one, including the `DateTime`
in the sixth slot, so the four slots have names: `publisher` → `parent_id`, `unknown_5` →
`sender_principal`, `unknown_7` → `life_time`, `unknown_8` → `flags`. That also puts the parent and
the sender the right way round — this server used to send the caller's own principal in the parent
slot. **The names are adopted on a structure match, not recovered from this binary**, and no consumer
for any of the four has been found here: the title-menu fill loop at `0x2E3628` reads `text` and
`link` and nothing else. So the confidence column is unchanged in substance — these went from
"unknown" to "believed", not to "understood". The layout itself is untouched.

The count from `GetNumberOfNews` gates all of it: the news manager's state machine (`0x2E2A64`) goes
straight to idle when it is zero and never asks for headers.

---

## The stream primitives (`Core/ByteStream.cpp`)

Everything below this line is built out of six functions. They matter more than any individual field,
because **they decide what happens when we get a field wrong** — and the answer is nothing visible.

`0x1446898` is the generic reader: `ByteStream::Read(dst, elemSize, count)`, **348 call sites in 166
functions**, which is every generated DDL decoder in the binary. There is no `ReadU32` or `ReadFloat`;
the caller passes a *width*, not a type. That is why a decoder written against the wrong width does
not fail — it produces a byte-swapped value of the wrong size and carries on.

The whole protocol is little endian on a big-endian console, so every scalar passes through here to
be reversed. The reversal is `rlwinm`/`or` shift-and-merge on a register after an ordinary load
(`0x14469e0`), **not** a byte-reversing load — which is why searching for `lwbrx` finds only the
game's own asset reader at `0x1541900` and a bulk word-swap loop at `0x191d0f0`. That search was
recorded here for a long time as evidence the deserialiser could not be found. It was evidence of
nothing.

Nothing in this family is virtual. No function descriptor exists for any of it, so every decoder
calls by direct `bl` — which is why looking for a vtable slot also found nothing.

| Read | Write | What it is for |
|---|---|---|
| `0x1446898` scalar + swap | `0x1432608` | every integer and float field on the wire |
| `0x14467f4` raw bytes | `0x1432570` | payload bodies |
| `0x1446c1c` bool | `0x1432920` | flags |
| `0x1494370` qString | `0x149463c` | names, URLs, messages |
| `0x149459c` StationURL | `0x14948dc` | station addresses |
| `0x14941ac` u16-prefixed blob | `0x14942e8` | opaque payloads |
| `0x1446e88` / `0x1446f04` length check | `0x1432ab0` backpatch | message framing |

The write side is a structural mirror of the read side, so the table predicts the shape of replies we
have never captured. It is also **total**: `0x143227c` grows the buffer by doubling, and every write
path returns a hardcoded success. Only decoding can fail.

### A short read saturates. It does not fault.

`0x14467f4` on an underrun copies **whatever bytes remain**, advances the cursor to the end, sets a
sticky flag at `ByteStream+0`, and returns 0. `0x1446898` then byte-swaps the destination **regardless
of that return value**. The bytes past the real data are left as they were: uninitialised stack for a
temporary, or the member's previous value for a direct read.

And the decoders discard the status. In the Gathering decoder (`0x13d79a0`), the Hermes variant
(`0x14b459c`), the session search result (`0x14a3608`) and the list reader (`0x1b03b04`), every call
is followed by `nop` and then the next field's setup — no compare, no branch.

**So a reply we truncate or mis-size produces no error at the client.** It produces a struct with
some fields byte-swapped out of stale memory, and the client proceeds. Every silent failure this
project has chased has this shape, and it is why "the client did something odd" is never evidence
about *which* field was wrong.

*Not established:* whether anything above the decoders ever reads the sticky flag. The cheapest
places to look are `0x13e6ed4`, the sole caller of the Gathering decoder, and `0x1ae76d8` /
`0x1ae77fc`, callers of the RVConnectionData decoder.

### Layout

`ByteStream`: `+0x00` sticky failure flag, set once and never cleared by the read path; `+0x04`
buffer object; `+0x08` cursor; `+0x0c` bit position, used only by the bit-packed variant. The buffer
holds `+0x08` base, `+0x0c` size in use, `+0x10` capacity.

`0x1425164` is the bounds check — remaining = size − cursor, and it sets the sticky flag on failure.
`0x1425194` seeks, and refuses to move the cursor past the end rather than clamping.

### Strings

**The u16 length includes the NUL.** Confirmed from the writer, which is the decisive direction:
`0x1494834` calls `strlen`, `0x1494840` adds one, and `0x1494870` writes that many bytes.

Two encodings of empty are both legal: a null string writes a bare `00 00`, an allocated empty one
writes `01 00 00`. On read, length 0 returns success and leaves the destination untouched. A length
that overruns is caught by the bounds check, consumes nothing, and returns 0 — this path is safe.

One oddity, observed rather than understood: if the *2-byte length itself* cannot be read,
`0x1494370` returns 1, the same value every success path returns. A reply truncated exactly at a
string boundary therefore reads as a successful empty string.

`0x1446c78` is a second, fixed-capacity `char[]` reader used in six places. It differs: length 0 is a
failure, and an oversized length is truncated into the destination with a forced NUL and the sticky
flag set. No overflow is reachable through it.

### Bools

`0x1446c1c` normalises on read — `neg` then extract the sign bit, so **any non-zero byte becomes 1**.
It returns the stream rather than a status, so a bool at the end of a truncated reply reads as
whatever was already in the destination.

Its counterpart `0x1432920` does **not** normalise on write. Send `01` for true.

### Lists

There is no generic list primitive. Every element type inlines its own count-then-loop as a template
instantiation, mostly in `0x1b03000`–`0x1b20000`. The shape is the obvious one: `u32` count, then
that many elements.

Two properties worth knowing, since we control the bytes. **The count is never validated against the
bytes remaining** — the only ceiling is an STL `length_error` carrying the string `list<T> too long`.
And **element read failures do not break the loop**; the condition is purely `index < count` and the
sticky flag is never consulted. Whether a huge declared count is a usable denial of service is an
*inference from the control flow, not an observation.*

### The other binaries

The same code is in all three. `mfcr r12` followed by `cmpwi cr7,r5,4` occurs exactly twice per
binary — once for the reader, once for the writer.

| | reader | writer | bounds check | buffer size |
|---|---|---|---|---|
| `mp_scimitar_fin.elf` | `0x1446898` | `0x1432608` | `0x1425164` | `0x142496c` |
| `EBOOT.elf` | `0x6f6e58` | `0x6e7f48` | `0x6dcaec` | `0x6dc52c` |
| `UPlayBrowser.ppu.elf` | `0x31d96c` | `0x316230` | `0x3098e0` | `0x3090ac` |

---

## Protocol `0x53` — SonyNP

**This is `SonyNPProtocol`.** Method 1 is `LookupSceNpIds`, method 2 is `LookupPrincipalIds`.

Evidence, confidence **high**:

- `0x1408ee4`–`0x1408f34` allocates a 60-byte object with the allocation tag
  `Client/SonyNP/SonyNPClient.cpp` line 551 (the file string is at `0x1d30060`, reached through TOC
  slot `0x20c6648`), runs the generic protocol-client constructor `0x1407c58`, then calls
  `SetProtocolID(83)` at `0x1408f14`, and caches the result at offset 280 of the RDV interface
  object. 83 is `0x53`.
- `SonyNPProtocol` has an embedded DDL tree in this binary; see `docs/ddl/mp_scimitar_fin.ddl.md`.
  Methods are declaration order, so method 1 is `LookupSceNpIds`.

The PC reference server has no `0x53` because it has no `SonyNP` protocol — that protocol only
exists on the PlayStation 3 build. This is the one service in the pre-match sequence that cannot be
copied from the reference.

### Method 1 `LookupSceNpIds`

```
request   u32 count, then that many u32 principal identifiers
response  u32 count, then that many entries:
              u32      principal identifier
              qBuffer  the SceNpId for that principal   (u16 length, then bytes)
```

That is a `std_list<uint32> pids` in and a `std_map<uint32,qBuffer> npids` out, straight from the
embedded DDL.

**The buffer must be 36 bytes**, the size of Sony's `SceNpId`. Confidence **high**: at
`0x13d4d50`–`0x13d4df8` the client copies exactly nine words — offsets 16 through 48 of the map
value — into the per-player record. It does not consult a length.

`SceNpId` is a 16-character online-ID handle, a terminator and three padding bytes (20 bytes), then
eight bytes of `unknown_opt` and eight reserved, all zero for our purposes.

On the wire, one entry answering a request for principal `0x2E5FF0` is:

```
01 00 00 00                 one entry
f0 5f 2e 00                 the principal identifier, echoed
24 00                       qBuffer length, 36
<16 bytes of online ID> 00 00 00 00      the handle, NUL-terminated, padded
<8 bytes zero> <8 bytes zero>            unknown_opt and reserved
```

This is now settled rather than guessed: [`sony_np.py`](../src/acb/messages/sony_np.py) declares exactly this shape, for protocol `0x53`. See `docs/services.md`'s SonyNP
section for the current, single description.

**A principal the response omits is not an error.** The lookup at `0x13d4c88`–`0x13d5060` uses the
insert-on-miss form of the map (`0x1acc620`), so an absent key yields a default-constructed, zeroed
`SceNpId` and the 36-byte copy proceeds. Confidence **medium** — the map operation was identified by
shape, not by a symbol.

---

## `HermesPlayerStats.ReadPlayerStats` (`0x6C` method 3)

### The container `u32` is a principal identifier, not a tag

We had this recorded as "u32 tag, 0x2E5FF0", a constant copied from the reference. It is not a tag.
It is the **principal identifier of the player the container describes**, and the client hands it
straight to `SonyNP.LookupSceNpIds` to turn into a PlayStation Network online ID.

Confidence **high**, from two directions.

Empirically: we sent `0x2E5FF0` in that field and the client immediately sent
`01 00 00 00 f0 5f 2e 00` — a one-element list containing `0x2E5FF0` — to protocol `0x53` method 1,
whose only argument is `std_list<uint32> pids`.

Statically, the client's parsed statistics are converted into 236-byte per-player records
(built at `0x13d3bec`, the first 88 bytes copied wholesale from the decoded response at
`0x13d3c14`–`0x13d3ca0`, with the identifier landing at record offset **+36** at `0x13d3c8c`).
Two independent later passes read that field:

- `0x13d4794` walks those records — an array at task offset 432, stride **236** — reads the `u32` at
  **+36** (`lwz r31,36(r9)` at `0x13d486c`), and **appends it to a list only when it is non-zero**
  (`cmpwi`/`beq` at `0x13d4870`–`0x13d4874`).
- If that list comes back non-empty (`0x13d4af8`), `0x13d4b04`–`0x13d4b58` allocates a 536-byte task
  tagged `TaskRDV_Statistics.cpp` line 802 — `TaskRDV2_RetrieveNpIdForPS3` — and hands it the list.
  That task issues the `0x53` call.
- On the reply, `0x13d4c64` walks the same 236-byte array again, reads the same `+36` field, looks
  it up in the returned map, and copies the 36-byte `SceNpId` into the record.

So `0x2E5FF0` has no meaning at all. It is a value the reference server invented, we copied, and the
PS3 client dutifully asked us to resolve. **We mint this value**, and its only constraint found in
the code is the non-zero test at `0x13d4870`.

That test is the actionable part: **sending zero suppresses the `0x53` call entirely.** With an
empty list the task logs at `TaskRDV_Statistics.cpp` line 816 (`0x13d4c20`) and completes without
contacting the server. Confidence **high** for the branch; **medium** that completing by that path
is benign, because the task's return code there (5) versus on the `0x53` path (2) was not traced to
its consumer.

This is reported, not acted on. Which of the two is correct — put the player's real principal
identifier there and answer `0x53`, or send zero and skip the call — is a decision for elsewhere.
Answering `0x53` properly is the only route that gets a PlayStation Network name in front of the
user, and the server already knows both halves of the mapping: the principal identifier it issued at
login and the online ID from the PlayStation Network ticket. That the field should carry the
*queried player's own* principal identifier rather than an arbitrary number is an inference from
what the field is used for, not something a comparison in the code forced.

### The decoders, found

The whole response is decoded by four generated functions. The read primitives are
`0x1446898` = `Stream::Read(dst, size, count)` — it byte-swaps by size — and `0x1494370` = read
string. Confidence **high** throughout: these are literal reads in declaration order.

| Function | Decodes | Reads, in order |
|---|---|---|
| `0x14b377c` | container | `u32` → +4; string → +8; list → +12 (count read at `0x14b3974`) |
| `0x14b3c30` | statistic | `u32` → +4, `u32` → +8, `u32` → +12; list → count at `0x14b3dd4`; then 8 bytes at `0x14b4370`, the timestamp |
| `0x14b44f8` | part | **1 byte** → +4; value → +8; **1 byte** → +40; value → +48; value → +80 |
| `0x14b459c` | value | 4 bytes → +4; 8 bytes → +8; 8 bytes → +16; string → +24; **1 byte** → +28 |

So the shape in `services.md` is right, and two details are now pinned rather than assumed: the part
identifier and the byte between the first and second value are each **one** byte, and a value object
is 32 bytes (+8 to +40, +48 to +80).

A neighbouring decoder, `0x14b1408`, reads `u32, u32, string, list` and `0x14b36e0` reads
`u32, string, u32, u32`. An earlier version of this note placed those with the leaderboard methods
(4–6); that was wrong — they serve methods 13 and 11/12, via list readers `0x1b0b3e0`/`0x1b0c2c0`
from dispatch cases `0x14b0f78`/`0x14b2f1c`. The leaderboard methods reuse the `ReadPlayerStats`
container decoder `0x14b377c` itself, with one trailing `u32` appended; see
[`leaderboards.md`](leaderboards.md). Do not mistake either neighbour for the container.

### A "value" is a variant, and its last byte is the type tag

We record a value as `u32 figure; u64 unknown; u64 unknown; string unknown; u8 flag`. It is in fact a
Hermes variant, and the trailing byte is **the type discriminator that says which of the four
payloads is live**.

Two independent sights of the same layout, so confidence **high**.

The decoder `0x14b459c` writes, in wire order, 4 bytes to +4, 8 to +8, 8 to +16, a string to +24 and
**one byte to +28**. The consumer `0x13ccff4` then reads a byte at **offset 28** and uses it to choose
which of those four it takes. Producer and consumer agree exactly.

`0x13ccff4` converts one such value. It reads the byte at **offset 28**
of the source object, rejects anything above 5 (`cmplwi cr7,r0,5` at `0x13cd00c`), and dispatches
through a six-entry jump table at `0x13cd030`:

| Type | Target | What it reads |
|---|---|---|
| 0 | `0x13cd058` | nothing — returns immediately, the value is empty |
| 1 | `0x13cd068` | `lwz r4,4(r10)` — a signed 32-bit integer |
| 2 | `0x13cd0ac` | `ld r4,8(r10)` — a 64-bit integer |
| 3 | `0x13cd08c` | `lfd f1,16(r10)` — a double |
| 4 | `0x13cd08c` | the same double |
| 5 | `0x13cd048` | `lwz r4,24(r10)` — the string |

The object is a Quazal DDL class, so offset 0 is its vtable pointer and the members begin at 4. So
the wire layout is:

```
int32   integer value
int64   long value
double  floating value      -- eight bytes, read with lfd, not an integer
string  string value
u8      type   0 empty | 1 int32 | 2 int64 | 3 or 4 double | 5 string
```

Consequences for what we send:

- The trailing byte we copy as `1` from the reference means **"the 32-bit integer field is the live
  one"**. It is not a boolean, and it is a different field from the byte that sits between the first
  and second value — the reference calls that one `UnkByte`, it is inert (see below), and this one is
  inside each value and load-bearing. Sending `0` here makes the value read as *absent* rather than as zero. Whether that is
  what made a zeroed response restart the lobby load is **an inference, not established**: the
  earlier experiment zeroed figures, and it is not recorded whether the type bytes went with them.
- The reference's second and third value groups, `522/722/28` and `622/22/25`, are
  `(int32, int64, double-bits)` triples with the type byte set to 1. **Only `522` and `622` are ever
  read.** The `722/28` and `22/25` are dead — and `28` and `25` as double bit patterns are denormals
  near 1.4e-322, plainly not intended as numbers.
- The reference's own fallback for an unrecognised part sets the type byte to `0` — an explicitly
  empty value — which corroborates the reading.

Note the reference's naming here is misleading: its `PlayerStatisticInfoExt.UnkByte`, the byte
*between* the first and second value, is a different field from the type byte inside each value.
Only the latter is explained above.

### The three value groups

Structurally they are three instances of the same variant type, converted by three consecutive,
identical calls to `0x13ccff4` at `0x13d3948`, `0x13d395c` and `0x13d3970`, differing only in source
and destination pointers. **Nothing in the conversion distinguishes them.**

They are distinguished by what happens afterwards, and the answer is nothing: the second and third
land in the part record at `+0x20` and `+0x30`, and **all 114 variant-getter call sites in the binary
read the first**. Neither of the others is read anywhere. The client's own submission type is this
structure with the pair absent altogether.

The byte between the first and second value is **inert on this path but not meaningless** — see
below. When *we* send it, it is sign-extended into the record at `+0x18` and no instruction reads
that offset. It was called a present flag, then a variant type tag; it is neither, since each value
carries its own tag as its last field.

### The byte between the values is a two-valued discriminator on submit

It carries nothing in a reply we send. It carries something in a submission the client sends, and
that is a different question that was conflated with the first for a long time.

There are exactly **two** producers in the binary, found by scanning every `bl` to the part-adding
helper `0x13cdc38` — 26 call sites, not the 25 the bulk writer accounts for.

**Twenty-five of them are the bulk end-of-match writer at `0x23caa0`**, and it is fully unrolled
straight-line code:

```
0023cadc  li    r5, 1        ; part identifier
0023cae0  li    r7, 2        ; the byte
0023cae8  bl    0x13cdc38
0023cb10  li    r5, 2
0023cb14  li    r7, 2
...
```

Part identifiers run `1 2 3 4 5 9 0xa`–`0x1c`, all twenty-five. Across the whole function `r7` is
written by exactly those twenty-five `li` instructions and nothing else — no `mr r7`, no conditional,
one branch in the entire body. **Within the bulk path the byte cannot discriminate anything**, which
is what made it look like a constant.

**The twenty-sixth is `0x266310`, in a different function, and it passes zero:**

```
002662e8  lwz   r4, 0x15c(r31)   ; the figure
002662f8  bl    0x13974a8        ; wrap as a variant
002662fc  li    r4, 1            ; statistic 1
00266304  li    r5, 1            ; part 1
0026630c  li    r7, 0            ; the byte
00266310  bl    0x13cdc38
```

Statistic 1 part 1 is **experience**. So the two values correspond exactly to the two producers: `2`
for the bulk block, `0` for a separate single-measurement experience submission. The bulk writer takes
its statistic identifier as a parameter; this one hard-codes 1.

Corroborated from the other direction: the submission decoder of the Go server
recorded "2, or 0 on statistic 1" from captured traffic before the producer was found.

The helper does not test it. `0x13cdc38` passes it through to `0x13cd42c`, which stores it into the
staged part record (`0x13cd49c stw r27, 0x98(r1)`) with no comparison and no branch anywhere.

**Its name is `writePolicy`, and it says how the server should merge the value.**

The name comes from a retail binary rather than from guesswork. `docs/ddl/EBOOT.ddl.json` — the DDL
tree compiled into this title's own `EBOOT.elf`, version `1.2.4.36646` — declares:

```
namespace PlayerStatistics
  class Statistic : Data {
    int8 propertyId; int32 valueInt; string valueString; float valueFloat;
    int8 typeValue; int8 writePolicy;
  }
  protocol PlayerStatisticsProtocol {
    (1) WritePlayerStats(in int32 boardId, in uint32 pid, in std_list<Statistic> playerStats);
  }
```

Field for field this is our layout: `propertyId` is the part identifier, the three value fields plus
`typeValue` are the variant and its tag, `boardId` is the statistic, and **`writePolicy` sits
immediately after `typeValue`** — exactly where our byte sits.

*Caveat, stated plainly:* this is a simpler, flatter declaration than the Hermes protocol
`mp_scimitar_fin.elf` actually calls, which nests the variant. Identifying our byte with
`writePolicy` is therefore an inference — but from a name Ubisoft compiled into this game, over a
structure with the same members in the same order. The DDL declares no enum, so `0` and `2` remain
unnamed.

**Provenance is refuted; merge policy is right.** The decisive point is that *both producers are the
same function at the same instant* — `0x266310` and `0x266504`/`0x266568` all live in the routine
entered at `0x26607c` and fire back to back. There is no second subsystem.

Two things then support the merge reading positively:

- **The client keeps a lifetime total for boards 10 and 11 and keeps none for experience.** It loads
  our reply into the 100-byte blocks, adds the match, and returns the absolute total. Statistic 1 is
  never loaded into a block, so for experience the client has only this match's earnings to send —
  and the server must add them.
- **The experience figure is a consume-once latch.** Its getter at `0x3ea198` stamps two flags on
  read; the sibling accessors for match score (`0x3ea184`) and best session score (`0x3ea168`) do
  not. That is the signature of a value that must not be counted twice, which is a hazard only for
  something the receiver adds.

So: **`2` means the value is an absolute lifetime total, replace what you hold. `0` means it is this
match's delta, add it.** The correlation holds across all 26 call sites and is forced by what the
client does and does not keep.

*Still inference:* the client never reads its own byte back, so nothing proves the server is meant to
branch on it rather than on the statistic identifier. The live experiment settles it — submit the
same experience figure twice and see whether the displayed total moves once or twice.

**Round-trip is impossible, and that is proved.** All 26 call sites pass `r7` as a literal `li`, so
no byte we send can influence a byte the client later submits. What we put in this field on the
receive path cannot change behaviour. We still send what the client would send for the same
statistic, on the standing principle that a consumer we have not found should see the value it
expects.

### What each part identifier actually is

Established by serving each part its own identifier as its value and reading the game's own
Progression → Statistics screens. The binary cannot supply these names -- it holds no statistic label
at all, and the labels arrive from the settings archive as numeric localisation identifiers -- and
the PC reference server calls every field `UnkInt`, so its author never learned them either. The
client's display is the only source, and this is what it showed.

Two boards are read together. Statistics **10** and **11** both answered with part *N* = *N*, and the
screens showed lifetime figures at **2N** and record figures at **N** -- so the interface **sums** the
two boards for all-time totals and takes the **maximum** for bests. The doubling is an artefact of
probing both boards with identical values, not something the game does with real data.

| Part | What it is | Kind |
|---|---|---|
| **statistic 1**, part 1 | **Experience.** The figure the XP curve in `levelxpmanager` converts into a level, which becomes the player's matchmaking band | total |
| 1 | Time Played | total |
| 2 | All-Time Score | total |
| 4 | Best Session Score | maximum |
| 5 | **Sessions Played.** The match counter, and the divisor for every per-session average | total |
| 9 | Sessions Won | total |
| 13 | All-Time Kills | total |
| 14 | All-Time Deaths | total |
| 15 | Best Kills/Deaths Ratio, ×100 | maximum |
| 17 | All-Time Stuns | total |
| 19 | Maximum Stuns In A Row | maximum |
| 20 | Maximum Kills Streak | maximum |
| 23 | All-Time Chases and Escapes Won | total |
| 24 | All-Time Chases and Escapes Triggered | total |
| 26 | Escapes Won | total |
| 27 | Escapes Triggered | total |

**Part 1 means two different things depending on which board is being read** -- experience on
statistic 1, elapsed time on statistics 10 and 11. That was claimed by the reference server's author
and unverified until this test; it is now confirmed, and it is why a decoder must never key a part on
its identifier alone.

### What we send is the seed of a read-modify-write loop

This is the most important fact about the whole protocol and it is easy to miss while cataloguing
which individual bytes have no reader.

The client `memcpy`s our reply into two 100-byte blocks it keeps at `manager+0x2640` (statistic 11)
and `manager+0x26a4` (statistic 10) -- the copy is at `0x2625b8`/`0x2625d8` with `r5 = 0x64`, fed by
the reader at `0x24fab0`. At the end of a match `0x238608` **adds the match to that copy**, and
`0x23caa0` submits the result back as the new lifetime total.

So a wrong value in our reply is not displayed wrong once. The client adds a real match to it and
writes it back as truth, and nothing ever corrects it. **Errors here are laundered into permanence.**

That is the sense in which the part values are the opposite of inert, and it is a different question
from whether any particular byte beside them has a consumer.

One consequence worth separating out: `0x238608` **recomputes** every derived part from the block's
own raw counters before submitting. So the derived values we send are overwritten and only affect
what the screen shows before the next match ends. **The raw counters we send are what accumulate and
persist.** Get those right first.

### The derived parts, and their formulas

**Parts 3, 10, 12, 16, 18, 22, 25 and 28 never appear on any screen as sent.** The interface
recomputes them, and the arithmetic is recovered from `0x238608`. The float constants are `100.0` at
`0x1c6743c` and `0.5` at `0x1c67440`, so the idiom throughout is `trunc(a * 100 / b + 0.5)` -- a
percentage in hundredths, rounded.

| Part | Block offset | Formula |
|---|---|---|
| 3 | `+0x08` | `round(AllTimeScore × 100 / SessionsPlayed)` |
| 10 | `+0x18` | `round(SessionsWon × 100 / SessionsPlayed)` — **win percentage** |
| 12 | `+0x20` | `round(Kills × 100 / Deaths)` — **lifetime K/D, ×100** |
| 15 | `+0x2c` | running `max` of `round(matchKills × 100 / matchDeaths)` — best K/D, ×100 |
| 16 | `+0x30` | `round(Kills × 100 / SessionsPlayed)` |
| 18 | `+0x38` | `round(Stuns × 100 / SessionsPlayed)` |
| 22 | `+0x48` | `round(part11 / Kills)` — **the only one with no ×100** |
| 25 | `+0x54` | `round(ChasesWon × 100 / ChasesTriggered)` |
| 28 | `+0x60` | `round(EscapesWon × 100 / EscapesTriggered)` |

The probe corroborates all three conventions at once: `Kills/Deaths Ratio` showed 0.93 = part 12 =
`trunc(26×100/28 + 0.5)` = 93 shown as hundredths; `Percentage of Escapes Won` showed 96% = part 28 =
`trunc(52×100/54 + 0.5)`; and `Average Kill Score` showed a bare `1` rather than `0.01` precisely
because part 22 is the one formula without the ×100.

**Part 21 is submitted and never requested.** Its source is match-record `+0xd6` (`0x238690`),
accumulated with `+=` like kills and stuns. It counts air assassinations; see below.

### Part 11 -- the lifetime kill-score total

**Established.** It is a raw lifetime total of the score awarded *for kills*, and the player never
sees it directly: its only role is to be the numerator of `Average Kill Score`, which is part 22.

```
00238704  lwzu  r9, 0x1c(r10)    ; block+0x1c = part 11
00238708  lwz   r0, 0xb0(r6)     ; match record +0xb0
0023870c  add   r9, r9, r0
00238710  stw   r9, 0(r10)       ; +=, not max
```

Part 22's divisor is part 13, All-Time Kills, and the quotient is stored without the ×100
(`0x2388cc`–`0x238910`). Under the probe part 11 summed to 22 across both boards and kills to 26, so
`trunc(22/26 + 0.5)` = **1** -- exactly what the screen showed. That closes the arithmetic that made
this part look anomalous.

Corroborating: the request list at `0x23d064` asks in the order `1,2,3,4,5,6,7,`**`11,22,`**`9,10,12,…`
-- 11 and 22 pulled out of sequence and requested as an adjacent pair, numerator beside quotient.

**Part 11 is a third class this document did not have.** It is not derived: it has exactly one writer,
uses `+=` rather than `max`, and nothing recomputes it. It is not write-only like part 21. It is
*accumulated and requested, but only ever shown divided.*

**Established, not inferred.** Every score event funnels through `0xa91694`, which computes the
event's point value into `r17` and commits it to the all-events match score. The kill branch then
adds the same `r17` to part 11's field:

```
00a93b68  lhz   r9, 0x2c(r11)    ; Kills++, part 13
00a93c00  extsh r8, r17          ; the points awarded for THIS kill
00a93c14  lwz   r0, 0x18(r9)     ; statblock+0x18 == record+0xb0 == part 11
00a93c18  add   r0, r0, r8
00a93c1c  stw   r0, 0x18(r9)
```

That is the **only** write to `+0x18` among all 146 block-access sites in the binary, it sits inside
the kill branch under the same guard as the kill counter, and it takes the identical value that fed
the match score. So in game terms: every assassination earns a number of points -- a base band plus
whatever bonuses that kill qualified for -- and part 11 is the lifetime sum of exactly those numbers.

The points themselves come from the settings archive. `0xa3edf8` sums the `scorebonusmanager` values
named by a 64-bit bonus mask to produce `r17`, so **our own archive feeds this figure**. See
[`game-data.md`](game-data.md).

### Part 21 -- air assassinations

`statblock+0x3e` (`record+0xd6`) has exactly one writer, a small "find this player, bump this
counter" method at `0xa44f5c`, and that method has exactly **one** call site, `0x44ab08`. It sits at
the end of a chain of tests on the kill descriptor, and the final test is not a flag but geometry:

```
0044aad4  fsubs f13, f30, f31    ; posA[2] - posB[2]
0044aadc  lfs   f0, -0x1e50(r9)  ; 2.0, the constant at 0x1c7e1b0
0044aae0  fcmpu cr7, f13, f0
0044aae4  ble   cr7, 0x44a850    ; the difference must EXCEED 2.0
0044ab08  bl    0xa44f5c         ; ++part 21
```

`descriptor+0x20` and `+0x30` are two world positions, each read by `0x156ac84` (row 3 of the
entity's transform). The counter is credited to the killer: `r4` at the call is the same value handed
to `0xa91694` as the *actor*.

**So part 21 counts kills made from more than two units above the victim -- rooftop, ledge and beam
drop kills.** Kill types `0x25` and above are excluded.

*Two inferences, flagged rather than buried:*

- That component **[2] is the vertical axis** is argued, not proven. What is proven is that the code
  takes a single-component difference of two world positions and compares it against a fixed `2.0` --
  which is only meaningful on the up axis, since on X or Y it would depend on map orientation.
- That `+0x20` is the **killer** and `+0x30` the **victim**. `+0x20` is unambiguously the local
  player and `+0x30` unambiguously the damage routine's target argument. Reversed, the meaning would
  become "killed from more than two units *below*", which reads far less naturally.

Neither can be settled from our side, because part 21 is never requested back and so never displayed.
What would settle it is a memory watch on `record+0xd6` in RPCS3 across one round, doing one ground
kill and one drop kill.

### The per-player match record

Corrections to what this document previously recorded, all three of them wrong in the same way --
they described the structure by where the statistics module reads it rather than by where it is
built.

**It is constructed, not decoded from the wire.** `0x26607c` builds it and `memcpy`s a `0xC0`-byte
per-round stat block into `record+0x98`, so **`record+0x98 + k` is `statblock + k`**. The
"filled wholesale from the peer-to-peer end-of-match report" guess had the origin wrong.

**"No store to `+0xb0` exists" is wrong as a global claim.** It is true of the statistics module. The
writers are in the gameplay module around `0xa9xxxx`, where the field is `+0x18` of the stat block --
which is why searching for the offset `0xb0` found nothing.

**`record+0x00` is a per-match sequence number, not a principal.** It comes from a counter at
`manager+0x2550`. This was recorded as "keyed by player identifier".

The stat block is `u32` at `+0x00`, `u16` at `+0x04`, `u32` at `+0x08`–`+0x1c`, then **48 `u16`
counters at `+0x20`–`+0x7e`**, then `u32`s to `+0xbc`. The submission uses only the first sixteen
counters. `statblock+0x08` is the all-events match score; `record+0x158` is the match score and
`record+0x160` the time played.

| record | block | What increments it |
|---|---|---|
| `+0xb0` | `+0x18` | **Kill points** (part 11) |
| `+0xb8` | `+0x20` | Session won — set to literal 1 by `0xa44c20` (part 9) |
| `+0xba` | `+0x22` | Chases/escapes won (part 23) |
| `+0xbc` | `+0x24` | Chases triggered (part 24) |
| `+0xbe` | `+0x26` | Deaths, victim side (part 14) |
| `+0xc0` | `+0x28` | Actor-side counter for score event 1 |
| `+0xc2` | `+0x2a` | Bumped on the **pursuer** when his target escapes — chases lost |
| `+0xc4` | `+0x2c` | Kills (part 13) |
| `+0xc6` | `+0x2e` | Escapes won (part 26) |
| `+0xc8` | `+0x30` | Escapes triggered (part 27) |
| `+0xca` | `+0x32` | Stuns (part 17) |
| `+0xcc` | `+0x34` | Actor-side counter for score event 12 |
| `+0xce` | `+0x36` | **Current** stun streak; zeroed on death |
| `+0xd0` | `+0x38` | **Best** stun streak, running max of `+0x36` (part 19) |
| `+0xd2` | `+0x3a` | **Best** kill streak, running max of `+0x3c` (part 20) |
| `+0xd4` | `+0x3c` | **Current** kill streak; zeroed on death |
| `+0xd6` | `+0x3e` | **Air assassinations** (part 21) |

Note this group is *not* a homogeneous counter array, which is what we assumed while the offsets were
unknown. It mixes plain counts, streak accumulators and running maxima, and two of the pairs
(`+0x36`/`+0x38`, `+0x3c`/`+0x3a`) are matched current/best.

Also in the block: **`+0xa0` is a u64 record of which bonuses this player earned**, in the same bit
numbering as the points mask, plus bits 29 and 30 as event-class markers for "was a stun" and "was an
escape" (`0xa91be8`–`0xa91d78`). That is why those two bits have no entry in the points table.

### The score events

Every scoring event funnels through `0xa91694(this, actorPid, victimPid, eventId, …)` and dispatches
on a 13-entry jump table at `0xa91fa0`.

| id | handler | What the player did |
|---|---|---|
| 0, 4 | `0xa93b38` | A scoring kill — cause code 2, or cause 12 |
| 1 | `0xa93864` | An actor-caused death with cause 13–15 that is *not* a scoring kill. Bumps `+0x28` |
| 2 | `0xa938a4` | The victim died and nobody is credited |
| 3, 5, 6, 7, 9 | `0xa93e60` → `0xa93998` | Escapes, by reason code. 9 additionally sets bonus bit 23 |
| 8 | `0xa93cc8` | Escape reason 8, open-coded rather than sharing the body |
| 10, 11 | `0xa92044` | Stuns — cause 3 and cause 5 |
| 12 | `0xa93e68` | A stun-family report whose cause is neither. Bumps `+0x34` |

Corroborated independently by four class predicates the funnel itself calls: `0x1013d9c` "is a kill"
= `{0,4}`, `0x1013dc4` "produces a death" = mask `0x17` = `{0,1,2,4}`, `0x1013dfc` "is an escape" =
mask `0x3e8` = `{3,5,6,7,8,9}`, `0x1013e34` "is a stun" = `{10,11}`.

**There is a fourteenth event that is not in the table.** Id 13 is above the `cmplwi 0xc` bound, so it
gets no flat base and touches no counter — it is **purely the bonus-mask sum**, issued in a loop over
a bystander/assist pid list at five call sites.

Two corrections to how the funnel was described: it takes **two** 64-bit masks, `r7` summed for
points and `r8` bit-tested (only four bits of it are ever read); and there is a **flat per-event base**
stage before the bonus sum, from a second table at `0xa91da4` — kill takes bonus index 11, escape 29,
stun 35, event 1 takes 51 and event 12 takes 52.

**`+0x28` and `+0x34` have their mechanism established but no English name.** Both are the "none of
the above" actor-side tally of their family. `+0x28` surfaces as row 4 of the six-row personal
end-of-match panel (`0x46126c`), between deaths and escapes-won, but the row label is an integer id
rather than a string. Nothing in the binary reads `+0x34` at all. Naming either needs the cause-code
enum built at `0xc27f8`, which was not traced.

### The part identifiers are not one set

`6`, `7` and `8` were recorded here as not existing. That is wrong for two of them. The client
**requests 27 identifiers** at `0x23d064` -- `1,2,3,4,5,6,7,11,22,9,10,12,…,28` -- and **submits 25**
at `0x23caa0` -- `1,2,3,4,5,9,…,28`. Only `8` is absent from both.

So `6` and `7` are requested-but-never-submitted, and a reply must be prepared to answer them. We
already are, because we echo whatever identifiers the request asked for rather than working from a
fixed list -- but the asymmetry is real and the old wording hid it.

`Content Unlocked Progress` and `Challenges Progress` come from the unlock system, not from these
statistics.

### The receiving machinery, and what is still open

The response is converted into three nested fixed-size records: containers of **236** bytes
(`0x13d4480`), statistics of **152** bytes (`0x13d4418`), and parts of **64** bytes (`0x13d43a0`,
`0x13d43dc` — a shift by 6). The conversion is one large function ending at `0x13d44a4`.

No statistic label of any kind appears as a string in `mp_scimitar_fin.elf`. The labels are not in
the executable; they arrive from the settings archive as numeric localisation identifiers. That is
why the table above had to be recovered by experiment and could not have been read out of the
binary.

Three claims this section used to make are **superseded** and are recorded here so they are not
rediscovered as open questions:

- *"The 28 part identifiers are not established."* Fifteen of them are, plus experience on statistic
  1 — see the table above. The eight derived parts (3, 10, 12, 16, 18, 22, 25, 28) now have their
  formulas, part 11 is the lifetime kill-score total and part 21 counts air assassinations. **All
  twenty-five submitted identifiers now have a meaning.**
- *"The `x2` suffixes in the PC reference are a guess and nothing supports or refutes a division by
  two."* The doubling is real but it is not scaling: the interface **sums statistics 10 and 11** for
  lifetime totals and takes the **maximum** of the two for records. There is no scaling code because
  there is no scaling — the reference author saw the sum of two boards and named it `x2`.
- *"The present flag between the first and second value: I did not find the code that reads it."*
  There is no such code on the receive path: the byte is sign-extended into the part record at
  `+0x18` and nothing reads that offset. It is not a present flag and not a variant tag. It is
  `writePolicy`, and on the *submit* path it says whether the value replaces or accumulates. See
  above.
- *"Part 11 is unexplained; do not guess it."* It is the lifetime kill-score total, accumulated at
  `0x238704` and consumed as the numerator of part 22. See above.
- *"Part identifiers 6, 7 and 8 do not exist."* Only 8 does not. The client requests 6 and 7 and
  never submits them.

- *"No store to `+0xb0` exists."* True of the statistics module only. The writer is `0xa93c1c`, in
  the gameplay module, where the field is `+0x18` of the stat block.

What is still open:

- **Which axis component `[2]` is**, and therefore whether part 21 is *above* rather than *below*.
  Argued, not proven; see the two flagged inferences above.
- **What score events 1 and 12 are**, the actor-side counters at block `+0x28` and `+0x34`. Neither
  is submitted, so neither costs us anything.
- **What distinguishes the three value groups.** They are three identical conversions
  (`0x13d3948`, `0x13d395c`, `0x13d3970`, all calling `0x13ccff4`) and all 114 variant-getter call
  sites in the binary read the first. Whatever the second and third were for, this build does not
  use them.
The generic RMC deserialiser used to be listed here as never located. It was located, and this file
had been citing it at lines 157 and 354 the whole time. See
[the stream primitives](#the-stream-primitives-corebytestreamcpp) below.

---

## `UbiAccountManagement.GetAccount` (`0x1D` method 3)

The short version: **the client decodes every field faithfully and then throws the whole object
away.** Nothing we put in a `UbiAccount` is tested by this executable.

### Where it is decoded

The `0x1D` response dispatcher is `0x13ec8a4`. It reads the method identifier, then indexes a
ten-entry jump table at `0x13ec928`; case *N* is method *N*+1, so **GetAccount lands at
`0x13ec950`**. That handler decodes out-parameter 0 with `UbiAccount::Decode` at **`0x13eb1fc`**,
then reads out-parameter 1 as a single bool.

Read primitives: `0x1446898` is `Stream::Read(dst, size, count)` and byte-swaps by size;
`0x1494370` reads a string (u16 length at `0x1494384`); `0x1446c1c` reads a bool; `0x1420a3c`
stores a raw `u64` into a DateTime member.

### Field order — one correction to `services.md`

The order and types below are certain (read out of `0x13eb1fc` and cross-checked against the
constructor at `0x13eae0c`). The *names* are carried over from the existing documentation; the
binary holds no reflection strings for them.

| # | Struct offset | Type | Read at | Field |
|---|---|---|---|---|
| 1 | +4 | string | `0x13eb24c` | account identifier |
| 2 | +8 | string | `0x13eb264` | username |
| 3 | +12 | string | `0x13eb27c` | password |
| 4 | +16 | nested (`0x13ead10`) | `0x13eb290` | status |
| | +20 | u32 | `0x13ead3c` | basic status |
| | +24 | bool | `0x13ead50` | missing information |
| | +25 | bool | `0x13ead68` | recovering password |
| | +26 | bool | `0x13ead78` | pending deactivation |
| 5 | +28 | string | `0x13eb2a0` | email |
| 6 | +32 | u64 | `0x13eb2bc` | date of birth |
| 7 | +40 | u32 | `0x13eb2f4` | gender |
| 8 | +44 | string | `0x13eb308` | country code |
| 9 | +48 | bool | `0x13eb31c` | opt in |
| 10 | +49 | bool | `0x13eb330` | third party opt in |
| 11 | +52 | string | `0x13eb344` | first name |
| 12 | +56 | string | `0x13eb35c` | last name |
| 13 | +60 | string | `0x13eb36c` | preferred language |
| 14 | +64 | list | `0x13eb3d4` | external accounts |

**`exists` is not a member of the structure.** It is a second, top-level return value read *after*
the account including its external-account list (`0x13ec950`, out-parameter 1). `services.md` lists
it in a two-column table that reads as though it sits between the date of birth and the gender; it
does not. [`ubi_account.py`](../src/acb/messages/ubi_account.py) already writes it in the right place, so this is a
documentation defect only.

The external-accounts field is a **list**: a u32 count followed by that many elements. Element
decode is `0x13ead98` and reads `{u32, string, string}` — *not* the `{u32, bool, bool, bool}` status
record that the Go server's writer would have emitted. `ExternalAccount` in `ubi_account.py` has the
right shape. We send a count of zero, so nobody has seen it used. Confidence **medium**: the element decoder was
identified by its call site, not by a name.

### What is actually tested

**Nothing.** Confidence **high** for "no test exists in this executable", from a whole-binary scan:

- `UbiAccount` is constructed at exactly one address, `0x13eae0c`, and it has exactly three callers —
  `0x13ed168`, `0x13ed1ac`, `0x13ed1f0` — all of them the dispatcher's "the caller supplied no
  out-parameter" fallback, which builds a temporary, decodes into it, destroys it and returns.
- The two `UbiAccount` vtable pointers (`0x1ff8f20` and `0x1ff8f30`, via TOC `r2-12092` and
  `r2-12108`) are referenced only by that constructor and by the destructors at `0x1ac9840`–
  `0x1ac9de0`. No other code touches a `UbiAccount`.

Per field:

- **status** — decoded at `0x13ead3c`, never compared. There is no test against `2` and no bitmask.
  The `cmpwi ...,2` instructions nearby (`0x13eecc0`, `0x13ef0ec`) belong to unrelated enum-to-string
  tables (`KeyActivationNeeded`, `InvalidKey`, `UbiAccountNotFound`, strings at `0x1d2ed98` onward).
  Sending `2` is harmless and so, on this evidence, is sending anything else.
- **date of birth** — read as eight raw bytes at `0x13eb2bc` and copied verbatim into the member by
  `0x1420a3c`. Nothing decomposes it. **There is no age gate.** The Go server sent an
  arbitrary 2001-09-27, and this one sends the date of the account: what the game sent
  when it was made, or 1 January 1980 if that was no date. For a player without an account it sends 0.
  An account that was imported from the Go server keeps the date that is stored there, also if that is 0 or no date.
- **account identifier** — read by the generic string reader at `0x13eb24c`. No GUID parse, no
  length check, no character validation, and the member is never read again. The synthesised GUID
  shape is not required by this build.
- **missing information / recovering password / pending deactivation** — read at `0x13ead50`,
  `0x13ead68`, `0x13ead78`; never tested.
- **preferred language / country code** — read at `0x13eb36c` and `0x13eb308`; feed nothing. The
  client's locale comes from its own `Localization.SetLocaleCode` call instead.
- **exists** — read into out-parameter 1 at `0x13ec950`. **Whether anything binds a variable to that
  out-parameter could not be determined** in this program. The overlay does: `UPlayBrowser.ppu.elf` 1.0
  `0x13bb0c`, where `false` leads to the registration screens ([port note](../research/notes/2026-12-24-message-port.md)).

### What could not be found

The request-side stub. The only external call into the whole `0x13ea300`–`0x13ed300` region is
`0x14a9b08 → 0x13ebba0`, the client constructor (tagged `src/Client/UbiAccountManagementClient.cpp`
at `0x13ebbcc`, and `RDVInterface.cpp(Ln 412) - UbiAccountManagementClient` at `0x14a9adc`).
Everything else reaching into the region is template code for lists and strings. So the call site
and the owner of the out-parameters are not identified, and the Hermes-level consumer was not found:
the strings `TaskRDV_GetUbiAccount` (`0x1d292d8`) and `No struct ubiAccount found in parameters`
(`0x1d28fc0`) have **zero** references anywhere in the file, meaning those log sites are compiled out
in retail — which is not evidence that the code around them is absent.

**Read this as "the account is not validated here", not as "the account is not validated".** The
absence of a test in `mp_scimitar_fin.elf` is strong for the fields above, but the caller that
receives `exists` is outside what was traced.

## Which protocols the multiplayer binary actually speaks

Enumerating every call site of `SetProtocolID` (`0x1413914`) and of the registration helpers
`0x1407da8` / `0x1407ab8` gives the complete set the multiplayer executable registers:

```
0x01 0x03 0x0A 0x0B 0x0E 0x14 0x18 0x19 0x1D 0x1F 0x21 0x23 0x24 0x27 0x2A
0x53 0x6C 0x6D 0x6E 0x70 0x71 0x72 0x74 0x75
```

**`0x6F` (TrackingExt) and `0x78` (UplayWin) are not in that set.** Both are registered by
`EBOOT.elf` instead — 0x6F at `0x45f63c` and 0x78 at `0x45481c`. Whatever we answer them with is
answered to the single-player executable, not to the lobby. Confidence **high**.

## `Privileges.GetPrivileges` (`0x23` method 1)

The multiplayer binary does speak `0x23`: the client is allocated at `0x14c052c` with the tag
`src/Client/PrivilegesClient.cpp` (`0x1d39128`), constructed at `0x14c0564`, given its identifier at
`0x14c0574` and registered at `0x14c05bc`.

### What the identifiers are

The identifier space is a **reflected enum in the multiplayer binary**: descriptor at `0x2234b08`,
table at `0x22346b8`, ten entries, named `PlayerProgressionManager::KeyIDs` (`0x1cad990`).

| Value | Name | | Value | Name |
|---|---|---|---|---|
| 1 | `PLAY_ONLINE` | | 1004 | `SKIN01` |
| 1000 | `LGS01` | | 1005 | `SKIN02` |
| 1001 | `LGS02` | | 1006 | `SKIN03` |
| 1002 | `LGS03` | | 1007 | `SKIN04` |
| 1003 | `LGS04` | | 1008 | `UPLAY` |

Every one of the six identifiers we grant appears here with the same number. So privilege 1 is
`PLAY_ONLINE`, the 1000-series are four downloadable map slots, the 1004-series are four character
skins, and 1008 is a Uplay entitlement.

**Identifiers this build knows that we do not grant: `1002` (LGS03), `1003` (LGS04), `1007` (SKIN04)
and `1008` (UPLAY).** Reported, not acted on.

Confidence **high** for the table; **medium-high** for the reading that `KeyIDs` *is* the privilege
identifier space — the evidence is the exact numeric coincidence with six values we already know are
accepted, plus the enum existing only in the multiplayer binary and not in `EBOOT.elf`.

Do not confuse it with the adjacent `PlayerProgressionManager::RewardIDs` (table `0x2234730`, four
entries: `FanPack` 10, `SharpestBlades` 20, `EziosDisguise` 30, `Mansion` 40).

### Where a privilege is checked

**Not found.** An exhaustive scan for `cmpwi`/`cmplwi` against 1000–1010 finds no privilege-shaped
comparison anywhere in the multiplayer text, and a scan for calls passing those values in `r3`/`r4`/
`r5` finds only the logging helper `0x15af72c` — where the literal is a source line number, not a
privilege.

So the gating looks data-driven: content descriptors name a key by string (`"LGS01"`,
`"PLAY_ONLINE"`) and the lookup happens through the reflection table rather than in hardcoded
branches. **I cannot say whether privilege 1 is checked at login, before matchmaking, or before
online play**, and I will not guess. `PrivilegesChangeEvent` does exist (`0x1cf04e0`, descriptor
`0x22a1900`), so changes are broadcast as an engine event, but the descriptor has no code
cross-reference — event dispatch is by hash and was not chased.

## `TrackingExt` (`0x6F` method 1)

**The method is not `IsTrackingSessionActive`.** The embedded DDL in `EBOOT.elf` declares
`TrackingExtensionProtocol` with one method:

```
GetTagConfiguration(string pid) -> bool isVIP
```

The client builds the argument by `sprintf`-ing `"%llu"` (format at `0x1c6a6e8`) of a 64-bit
identifier at `0x442718`–`0x442724`. So it sends a **string**, not nothing. The bool response shape
we implement happens to be right; the name and the argument list in `services.md` were wrong.
Confidence **high**.

### What the bool controls

The returned byte is stored to `TrackingExtensionManager+40` at `0x45fdfc`–`0x45fe08` (singleton
getter `0x45f38c`, which zeroes the field at `0x45f418`). The only readers of `+40` are `0x45f1fc`
and `0x45f234`, both inside the tag-dispatch function `0x45f0a8`. At `0x45f234` a tag is emitted
through `0x7594ac` **only if `+40` (isVIP) and `+52` are both non-zero**; otherwise the function
returns success and silently drops the tag.

So `false` suppresses a subset of telemetry tag categories and nothing else on those paths.
**Nothing the lobby needs is gated on it.** Confidence **medium-high**.

Note that this is all in `EBOOT.elf`; the multiplayer binary never registers `0x6F` at all. And the
client-side "session active" flag is separate and locally driven — byte 69 of a different object,
set at `0x4601d0` alongside a 5000 ms timer. **No writer of manager+52 other than the zero-init was
found**, so what turns that second gate on is unknown.

## `UplayWin.GetRewards` (`0x78` method 5)

Also absent from the multiplayer binary; registered by `EBOOT.elf` at `0x45481c`, client built at
`0x4548a8`–`0x4548b8` with the `uplaywinservices.cpp` tag (`0x1c6a6f0`). Response handler
`0x4548c8`, reached from the dispatcher at `0x454b04`.

**Three fields are consumed and no others.** Confidence **high**:

- the platform list, at reward offset 40;
- per platform entry, the **platform code string** at `+12`, compared with `"PS3"` (`0x1c6aa98`) by
  the string compare at `0x454968`; a mismatch skips the entry;
- the **purchased** bool at `+16`, read at `0x45497c`; zero skips the entry;
- only then is the **reward's own code string** (`+12`) taken at `0x45498c` and inserted into a
  container.

`name`, `description`, `value`, `rewardType` and `gameCode` are never touched on this path.

### What a populated reward would unlock

The accumulated code strings are matched against `"ACBREWARD02"` through `"ACBREWARD06"`
(`0x1cde138`, `…148`, `…158`, `…168`, `…178`) at `0x114e2f8`, `0x114e378`, `0x114e410`, `0x114e45c`
and `0x114e49c`, each setting one distinct boolean. These are the **single-player** Uplay rewards.
Which named content each of the five flags corresponds to was **not** identified — confidence
**medium** on the mechanism, **low** on any mapping to content names.

### Is an empty list safe

**Yes.** For the multiplayer client it is unreachable code. For `EBOOT.elf` the empty loop falls
straight through to `0x454a40`, which still sets the rewards-loaded flag and still fires the change
event at `0x454a58`; the five reward flags simply stay off. Confidence **high**.

## `GameInfo.GetFileListOnGameStorage` (`0x71` method 5) and `PersistentStore.GetItem` (`0x18` method 4)

Both live in `mp_scimitar_fin.elf`'s settings-archive fetch path, reached from the filename builder
at `0x4479dc` (binaries.md). Traced 2026-08-22 to resolve `get_file_list_request.min_elements`/
`max_elements` and `get_item_request.unknown`, all three previously completely unknown.

**`GetFileListOnGameStorage(min, max, name)` is called with `min=0`, `max=50` as compile-time
literals**, not values read off anything. The call site is `0x46eb98`-`0x46eb9c`
(`li r6,0`; `li r7,50`), a few instructions after the `0x4479dc` filename call
(`0x46eb7c`) whose result becomes the `name` argument (`r8` at `0x46eb94`). Confidence **high**:
the literals are read directly out of the instruction stream at the one call site this method has.

The two wrapper layers in between (`0x13ca1d0` → `0x13ca654` → the `TaskRDV_GetFileList`
constructor at `0x13cafec`) permute the argument registers, which is why the traced path is
longer than the two literals alone suggest, but the wrapper itself is independent evidence for
`max`: it does `cmplwi cr7,r7,50` on the incoming value and raises an application error
(`bl 0x1393354`) if the caller ever asks for more than 50, before building the request at all.
So `max_elements` is a real, client-enforced pagination cap, not an unused argument slot — a
server that claims more than 50 files in `get_file_list_response` would never even be asked
about them, because the client refuses to place the call. `min_elements` has no such
corroborating branch found (nothing yet checks it against anything), so it is asserted at
confidence **high** for its constant value and **medium** for "it behaves like a window offset"
rather than something else entirely.

**`GetItem(unknown, name)`'s `unknown` argument is not a literal at its own call site** — unlike
`min`/`max` above. The request is built by a shared PersistentStoreClient dispatcher
(`0x13da884`, called from `0x13cbae8`), and the argument reaching it is read directly off the
calling object's own field at `+520`: `0x13cbac8`, `lwz r5,520(r30)`. A scan of the entire
PersistentStore/GameInfo code cluster (`0x13c0000`-`0x13e0000`) for any store to offset `+520` of
an object found exactly one: the constructor at `0x13d71dc` (`stw r27,520(r28)`, with `r27` set
by `li r27,0` two instructions earlier) — a plain zero-initialisation, never written again before
the `GetItem` call reads it back. So `unknown` is a genuine argument slot (the field exists and is
plumbed all the way to the wire), but on this build it is provably always zero — no code path
sets it to anything else. Confidence **high** that it is a constant zero by construction; **none**
on what a nonzero value would mean, because nothing here ever sends one. An earlier text here
said that the real archive transfer runs over `TaskRDV_GetFile` and that `GetItem` is a legacy path.
The captures refute it: all 77 requests of the game name a settings archive, and the replies carry it
([port note](../research/notes/2026-12-24-message-port.md), "The settings archive travels in the GetItem reply").

## `SceNpId` tail (`unknown_opt`, `padding`, `reserved`)

Previously three of the eighteen completely-unknown fields; the "Still unexplained" table below
used to ask "does anything read them?" Re-examined 2026-08-22 from the *Sony SDK layout* angle
rather than the *this-game's-consumer* angle, since the client's own reader (`0x13d4d50`) is
already established to copy the whole 36-byte blob verbatim without inspecting the tail (§4 of
`methodology.md`, step 6).

RPCS3 — the PS3 emulator this project already runs the game under, not a third-party guess —
carries its own reconstruction of Sony's `SceNpId` struct
(`rpcs3/Emu/Cell/Modules/sceNp.h`, `CHECK_SIZE_ALIGN(SceNpId, 0x24, 1)`, i.e. exactly 36 bytes),
and its byte layout matches `SceNpId` of `acb.messages.sony_np` field-for-field: `SceNpOnlineId{ data[17], dummy[3] }`
is `name`+`terminator`+`padding`; `SceNpId`'s own `opt[8]` is `unknown_opt`; `SceNpId`'s own
`reserved[8]` is `reserved`. This settles the byte-for-byte shape (already known) and adds Sony's
own field roles on top of it:

- **`padding`** is `SceNpOnlineId::dummy[3]` — structural alignment after the online-ID string and
  its terminator, not a separate field with its own meaning. Believed to be understood.
- **`unknown_opt`** is `SceNpId::opt[8]`. RPCS3's own comment on it (not this project's guess):
  *"This field (system reserved) seems to be combined of two parts. The second is used by
  sceNpUtilSetPlatformType and sceNpUtilGetPlatformType."* So the second four bytes are believed to
  carry a platform-type tag; the first four are unresolved even in RPCS3's own reverse-engineering
  of the Sony SDK. Believed to be understood, partially.
- **`reserved`** is `SceNpId::reserved[8]`, which RPCS3 carries with no further annotation beyond
  the name. Still unknown, but confirmed to be Sony's own "reserved for future use" convention
  rather than an artefact of this project's read of the struct.

This is external corroboration (an outside, independent reconstruction of the Sony SDK layout),
the same evidentiary class as the RPCN citations already used for the ticket body in
`src/acb/formats/npticket.py` —
capped at "believed to be understood" per this project's convention, not "fully understood",
because no instruction in *this game's* binaries was found consuming either half.

## Transport parameters

All five live in **one 88-byte settings structure**, default-constructed at `0x1422788` and copied
into a per-stream-type table (192-byte stride) by the init loop at `0x144c7ec`–`0x144cad8`. The
accessor is `0x1453208`. They are therefore **per virtual-port stream type**, not global.

| Offset | Default | Set at | Meaning |
|---|---|---|---|
| +40 | **20** | `0x14227ac` | maximum retransmissions before giving up |
| +44 | **1000** | `0x14227c8` | ping / keep-alive interval, ms |
| +48 | **5000** | `0x14227b8` | inactivity timeout, ms |
| +52 | **8** | `0x14227d0` | sliding-window size |
| +56 | **1.25f** | `0x14227cc` | retransmission backoff multiplier |
| +60 | **1.0f** | `0x14227d4` | multiplier once attempts reach +64 |
| +64 | **50** | `0x14227dc` | attempt count at which the multiplier switches |
| +68 | **250** | `0x14227ec` | initial round-trip seed, ms |
| +72 | **50** | `0x1422800` | maximum attempt count still sampled for RTT |
| +77 | **1** | `0x1422814` | whether pings are resent |

**Window of 8 — confirmed, confidence high.** The stream constructor `0x1468b78` reads setting +52
at `0x1468c9c`, allocates the window object (allocation tag `Transport/PRUDP/PRUDPEndPoint.cpp`
line 93) and passes the size to `0x1467bf4`, which stores it at `window+16` (`0x1467c84`) and sets
base and next to 1. Enforcement is `0x14544cc` and `0x145451c`: send only while
`window_size > (seq - base)`, so distances 0 to 7 — **eight unacknowledged reliable packets**.

**250 ms is a round-trip seed, not a deadline — confidence high.** The constructor feeds setting +68
to `0x1422d7c`, which sets `srtt = 250 * 8` and `rttvar = 0`. From then on it is a Jacobson estimator
updated at `0x1422d94`, sampled on each acknowledgement at `0x146b6f4`. Only the *first* reliable
packet has a 250 ms timeout; after that it tracks the measured round trip.

**Retransmission is a formula, not an interval — confidence high.** `0x146b2cc` increments the
per-packet attempt counter at `packet+200`, picks 1.25 while the count is below 50 (`0x146b380`) and
1.0 above it (`0x146b494`), then computes at `0x146b3c0`–`0x146b400`:

```
RTO = ((srtt >> 3) + (rttvar & ~3)) * attempts * multiplier
```

So the first resend is at about 250 ms and each subsequent one grows; there is no ceiling other than
the attempt limit.

**Give up after 20 attempts, not 10 — confidence high.** The timeout handler `0x146bb34` compares
the attempt count against setting +40 at `0x146bb90`; below it retransmits via `0x146bc6c`, at or
above it falls into the failure path ending at `0x146bcdc`, which invokes vtable+116 with argument 2
— the connection-is-dead transition.

**Keep-alive 1000 ms and inactivity 5000 ms — confidence medium.** Setting +44 lands at `stream+108`
(`0x1468d64`) and is compared in the ping handler at `0x146ba30`; setting +48 lands at `stream+104`
(`0x1468d50`) and is compared at `0x146b9e0`, whose failure branch calls `0x1466358(this, 2)`, the
disconnect path. Medium rather than high because which of `stream+136` and `stream+144` pairs with
which limit was inferred from the branch targets, not from a label.

**Maximum fragment size — not found.** There is no `963`, `0x3C3` or `964` immediate anywhere in the
Quazal code, and no MTU literal. The fragmenter is `0x146d2a8`, called once from `0x146d720`, and the
chunk size arrives in `r7` from a virtual call at vtable offset 112 on `*(stream+4)` (`0x146d610`).
That vtable was not resolved to a concrete implementation. **963 remains observation-only.**

**No RMC-level call deadline found.** `CallContextRegister::CheckExpiredCalls` is `0x145a608` and
only sets a **100 ms poll period** (`li r0,100; stw r0,60(r9)` at `0x145a698`). The per-call timeout
value itself was not located.

**None of this is configurable from the bootstrap — confidence medium-high.** The settings table is
written in exactly one place, the init loop, from compiled-in defaults; the only other references
are the read-only lookups at `0x1453224` and `0x1455c4c`. No named-setting strings exist for any
transport parameter. The only named setting in that region is `UseDistinctPortForStreamManager`
(`0x1d31040`, read at `0x1417824`), and the online-configuration parser only yields URL and port
material (`SandboxUrlPS3` at `0x1d2fd58`, read at `0x13f7bec`; `TrackingSandboxURLPS3`; `serviceid`).

## Still unexplained, and where to pick up

These are the fields this server sends or receives without understanding them. The binary work on
each was scoped and started but not finished; resuming means answering the question, not repeating
the search.

| Field | Where | Question |
|---|---|---|
| `RVConnectionData` tail | `messages/authentication.py`, login reply | We send an empty special-protocols list, an empty special-protocol URL and an empty server build string. Does any code path parse them? The claim that the build string is not required is untested. |
| Station URL parameters | login reply and `Secure.RegisterEx` | What `CID`, `PID`, `sid`, `stream` and `type` mean. We send `type=2` in one place and `type=3` in another, and `sid=1` against `sid=15`, for no recorded reason. Are there parameters the client reads that we omit? This matters for NAT traversal. |
| ~~`SceNpId` tail~~ | `messages/sony_np.py` | Resolved 2026-08-22 against Sony's own struct layout via RPCS3's reconstruction — see "`SceNpId` tail" above. Still nothing in *this game's* binary was found reading `padding`/`unknown_opt`/`reserved` individually; that half of the question stands. |
| ~~Game storage file size~~ | `services/settings.py` | Closed 2026-08-25: the advertised length is computed, not constant, and the fallback is now zero rather than an invented 58484 -- zero being what `GetItem` actually delivers for an item the store does not have. The listing carries the real length of the archive served, and 0 for a file the server does not have. The overflow question is unreachable rather than open, and the transfer was exercised with the Go server -- three archives of 58484, 1160 and 40 bytes drew three distinct outcomes from the retail client. |
| ~~The received PSN ticket~~ | `formats/npticket.py` | Answered: beside the online ID the ticket carries the number of the PSN account, and `server.ticket_trust` uses it, see [`authentication.md`](authentication.md). The question came from the Go server, whose principal IDs were a CRC-32 of the account name and could collide. The Python server gives out principal IDs and stores them. |
| `Login` vs `LoginEx` | `messages/authentication.py` | Which this build calls, on which virtual port, and what the custom data actually holds. |
| The settings archive | `formats/settings_archive.py`, `runtime/assets/gamesettings` | The largest blob we send. Separately scoped; see [`game-data.md`](game-data.md). |

The technique that unlocks all of these is in [How this was established](#how-this-was-established):
string references go through the TOC, so a conventional cross-reference scan finds nothing.
