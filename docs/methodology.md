# Methodology

How the protocol knowledge in this repository was obtained. Everything here is a *method*: the
sources, the techniques as repeatable recipes, the tests that separate a finding from a plausible
story, and one worked example end to end. The facts themselves live in the other documents and are
linked rather than repeated.

The point of writing this down is that the next question — resolving `OasisLineID` values through
the game's localization package, specified in the last section — should be answerable by following a
recipe rather than by rediscovering the approach.

Applies to a new question about this build, to another version of this game, and, with the obvious
substitutions, to any other Quazal Rendez-Vous title.

---

## 1. The sources

Seven of them. Each answers a different class of question, and each misleads in a characteristic
way. Knowing which source can settle a question is most of the work; almost every wasted hour on
this project was spent asking a source something it could not answer.

### The game binaries

`PS3_GAME/USRDIR/`: `mp_scimitar_fin.elf` (multiplayer — the one that matters here), `EBOOT.elf`
(single player, Uplay, Facebook) and `UPlayBrowser.ppu.elf`. Big-endian PPC64, stripped, decrypted
from their `.self` counterparts. Inventory of what is in them: [`binaries.md`](binaries.md).

**Answers:** what a field *means*, whether a field is read at all, what constants the client was
built with, exact method signatures and identifiers, the client's own transport limits and
enumerations. It is the only authority for the question "is this value understood?", as opposed to
"does this value work?".

**Misleads by:** silence. A string with no cross-reference means the log site was compiled out, not
that the feature is absent — `TaskRDV_GetUbiAccount` has zero references and the code around it
plainly runs. Absence of a comparison in one executable is not absence in the other: `0x6F` and
`0x78` are registered by `EBOOT.elf` and never by the multiplayer binary. And "not found" is a
statement about the search, not the binary; several searches here came up empty because of the TOC
addressing described in §2.3, not because the thing was missing.

### The `.forge` archives

38 of them on the disc, 40,650 entries. Scimitar containers, ASCII magic `scimitar`, **entry names
stored in the clear**. Read with [`cmd/tools/forge`](../cmd/tools/forge).

**Answers:** what content exists in this build, under what names. Game brick names, reward asset
identifiers, map identifiers, and — see §5 — the localization packages.

**Misleads by:** looking like the place everything lives. It is not: the settings archive is not in
them, which took listing all 38 plus a structural scan of every byte to establish.

### The settings archive

`gamesettings_C50049_D50041_S6155.cxb`, delivered by the server, never present on the disc. Three
layers: directory, per-block Scimitar/LZO2A container, XML. Format in
[`game-data.md`](game-data.md); decoded documents in the per-build trees under [`../runtime/assets/gamesettings/`](../runtime/assets/gamesettings).

**Answers:** the multiplayer content vocabulary — game modes, abilities, maps, scoring — and, by
cross-referencing its `propertyName` attributes against the client's reflection table, confirmation
that a member name hash was resolved correctly.

**Misleads by:** being another build's file. The only copy anyone has is the PC 1.05 one. Its
reflection blocks happen to be schema-identical to the PS3 1.0 executable; its `gamemode_*` blocks
are not, and reference 15 game bricks this build does not have.

### Live packet captures

Recorded by the server itself (`-capture ref/captures`), analysed with [`cmd/tools/capscan`](../cmd/tools/capscan).
Procedure: [`capture.md`](capture.md).

**Answers:** the questions the binaries cannot — header byte order, the RC4 payload key, the
checksum base as actually observed — and the order in which the client asks for things. Also
delivery: whether a packet arrived at all.

**Misleads by:** showing only the wire. A capture cannot tell you what the server *decided*: which
archive it picked, whether a handler errored, whether a fallback fired. It also cannot distinguish
an application-level retry from a transport retransmission without the call identifiers being read
carefully (§3.4).

### The server's own log

`runtime/logs/acbserver-<stamp>.log`, written alongside stderr, structured key/value or JSON
(`ACB_LOG_FORMAT=json`). The stamp is the same one the captures carry, so a log and a capture from the
same run are identifiable as two halves of one session rather than paired by their timestamps.

Three tiers, because they answer different questions:

| Level | Contents | Flag |
|---|---|---|
| `INFO` | what the server decided | default |
| `DEBUG` | why it decided it | `-v` |
| `TRACE` | every packet, including the ten-second keepalives | `-trace` |

Per-packet output sits below debug deliberately. It is continuous on a live connection whether or
not anything is happening, and at the same level as the decisions it buries them.

Each connection's lines carry its peer, and its principal and player name once the client has
logged in, without any call site having to attach them. When a connection ends the server states
what happened on it — packets and bytes each way, calls dispatched, retransmissions, and whether
anything was left unacknowledged. That last number is the cheapest check on a session that
misbehaved, and a session that ends with anything outstanding is logged as a warning rather than as
an ordinary goodbye.

**Answers:** everything the capture cannot. It is the cheapest source in the project and was the
last one added.

**Query it.** In JSON every line is a record, so a question about a session is a filter rather than
a read:

```
jq -r 'select(.msg=="RMC call") | "\(.callID)\t\(.call)"'   runtime/logs/acbserver-*.log
jq -r 'select(.msg|startswith("client disconnected"))'      runtime/logs/acbserver-*.log
jq -r 'select(.level=="WARN" or .level=="ERROR") | .msg'    runtime/logs/acbserver-*.log | sort | uniq -c
```

**State this plainly:** nine test sessions were run on captures alone while the answer was being
printed to the console every single run —

```
WARN  UNIMPLEMENTED  protocol=UbiAccountManagement  method=3  callID=24   x9
```

Write the log from the first session. See [`implementation-notes.md`](implementation-notes.md).

### The live client

RPCS3 running the retail game, redirected by hostname (§2.7). The only source that can answer "what
does the client do when we send X?".

**Answers:** acceptance, rejection, and — the strong form — *what the client quotes back*, which is
how an opaque-looking constant was proved to be an identifier.

**Misleads by:** conflating layers. Every result is only as good as the transport underneath it
(§2.8, §3.1).

### The PC community server, `ref/acb-rdv`

A third-party Rendez-Vous backend for the **PC** build. Not used at runtime, not part of the build,
not vendored — see the licence note in [`../README.md`](../README.md).

**Answers:** response shapes for services with no embedded DDL definition (matchmaking, game
session, the rest of Hermes). It is known to get a real client into a lobby, which is worth more
than any reading of what a field ought to mean. Where a response here was copied from it, it worked;
where a response was invented from a plausible reading of the structure, it did not.

**Its limits, specifically:**

- **Different platform and build.** PC 1.05 versus PS3 `BLUS30537` 1.0. The two differ in
  bootstrap key names (`SandboxUrl` vs `SandboxUrlPS3`), in which authentication path is used, and
  in which login method a real player calls.
- **No console-only protocols.** `SonyNP` (`0x53`) does not exist in it at all. Anything on the PS3
  path that touches PlayStation Network identity has no reference and must come from the binary.
- **Several of its values are its author's guesses, and were repeated here as fact.** The 28
  statistic part names in
  `QuazalWV/RMC/Services/HermesPlayerStatisticsService/Data/PlayerStatisticInfoExt.cs` are
  inferences — eight are `Unk` even there, and the `x2` suffixes are a guess at why displayed
  figures looked doubled, unsupported by anything in the PS3 binary. Its `UnkByte` naming led
  directly to two fields being misread here. Its checksum constant `0xB5` sits beside a
  commented-out `0xE3` inherited from a Ghost Recon codebase; its author never recovered the access
  key string, only brute-forced the sum.
- **It is incomplete where the client is not.** It omits four privilege identifiers the client's own
  `PlayerProgressionManager::KeyIDs` enumeration defines.

Rule: **where the reference and the binary disagree, the binary wins. Where the reference is the
only source, say so in the document.**

---

## 2. The techniques

### 2.1 Mining strings

The first thing to try, and it has three traps that each cost time here.

```
strings -a -n 4 mp_scimitar_fin.elf | grep -n 'Sandbox'
strings -a -t d -n 4 mp_scimitar_fin.elf | grep -i 'quazal'      # -t d gives file offsets
grep -a -b -o 'HgBfd54p' EBOOT.elf                                # byte offset of a literal
```

**Trap 1 — the default minimum length.** `strings -n 6`, and the bare default of 4 with a careless
`-n`, miss short keys. `CD&ML` (the RC4 payload key) and `JaDe!` (the telemetry password) are five
characters. Use `-n 4`, and when hunting a suspected short key, `grep -a` for it directly.

**Trap 2 — case.** Class names, method names and source paths in this engine are CamelCase or
mixed: `SetProtocolID`, `LocalizationPackage_English`, `TaskRDV_Statistics.cpp`. A lowercase search
finds none of them. Search case-insensitively first (`grep -i`), then narrow.

**Trap 3 — trailing NUL bytes.** Several files here, including every decoded settings document in
`runtime/assets/gamesettings/`, end in a NUL. `grep` classifies the whole file as binary and silently prints
nothing for `-c` and `-l`. This looks exactly like "no matches".

```
grep -c  OasisLineID runtime/assets/gamesettings/gamesettings_C50049_D50041_S6155/scorebonusmanager.xml   # prints nothing
grep -ac OasisLineID runtime/assets/gamesettings/gamesettings_C50049_D50041_S6155/scorebonusmanager.xml   # 82
```

**Always pass `-a`.** Treat a zero result from a `grep` without `-a` as no result at all.

**Then read the neighbourhood.** Constants in this binary travel together: the access key sits
beside the game code, the config identifier beside `-gameid=%s`, the ticket passwords beside
`DummySonyNP@quazal.com`. Dump 200 bytes either side of a hit before concluding anything.

### 2.2 Extracting Quazal DDL parse trees

Quazal compiles its interface definitions into binary parse trees that survive in the retail
binaries. They give **typed, ordered method signatures**, and since RMC method identifiers are the
one-based declaration order of a protocol's methods, they give exact method identifiers.

```
go run ./cmd/tools/ddlparse -out docs/ddl -format both \
    mp_scimitar_fin.elf EBOOT.elf UPlayBrowser.ppu.elf
```

The scanner looks for the **big-endian** magic `CD 65 23 12`. Within a tree every integer is big
endian and a string is a u32 length followed by that many bytes, the length counting a trailing NUL.
A tree opens with an unused byte, four 32-bit version fields, then the global namespace; a namespace
is a count followed by that many items, each prefixed with a one-byte element type.

19 trees here, at the offsets listed in [`binaries.md`](binaries.md), all parsing cleanly. Output in
[`ddl/`](ddl).

**Why declaration order matters:** it means a tree settles a method identifier without a single
packet. This is how `SonyNP` method 1 was known to be `LookupSceNpIds` before it was ever answered.

**Limit:** not every protocol has a tree. `UplayWin` (`0x78`) has none in any of the three binaries,
and neither do matchmaking, game session, or the remaining Hermes protocols. Those must come from
observed traffic or from the reference server. Check for a tree first anyway — it is thirty seconds
and it either settles the question or tells you to change source.

### 2.3 Enumerating protocol identifiers from `SetProtocolID`

The general recipe for "which protocol number is that?", and the one that identified `0x53`.

`0x1413914` in `mp_scimitar_fin.elf` is `SetProtocolID(u8)`. The entire function is:

```
stb r4,24(r3)
blr
```

— the RMC protocol identifier is a byte at offset 24 of a protocol-client object. So:

1. Find every `bl` to `0x1413914`. There are 42.
2. At each call site read backwards for the `li r4,N` that sets up the argument.
3. `N` is the protocol identifier, and the allocation tag a few instructions earlier
   (`src/Client/<Something>Client.cpp`) names the protocol.

That yields the client's protocol map directly, without guessing and without the reference server.
The table is in [`field-semantics.md`](field-semantics.md).

**Facts that make the search possible at all**, and which are the first thing to re-derive on a new
binary:

- The `objdump` in this environment has no PowerPC support. `powerpc64-linux-gnu-objdump` does.
- Entry OPD at `0x1fffff0` gives `{entry 0x10230, toc 0x20c9110}`.
- **`r2` (the TOC) is `0x20c9110`**, slot region `0x20c1110`–`0x20c9c6c`. Code takes the address of
  a string or a global almost exclusively as `lwz rX, <signed>(r2)` against a 32-bit pointer in that
  region. **A conventional `lis`/`addi` cross-reference scan finds nothing.** Earlier searches on
  this project came up empty for exactly that reason and were nearly mistaken for evidence.
- Text `0x10230`–`0x1b565b8`; string rodata `0x1b5be00`–`0x1d3f9f0`; data from `0x1d3fa00`.

**Limit:** call sites that take the identifier in a register are opaque to this — the generic base
constructor `0x1407c58` and the registry helper `0x1407da8`. The Hermes `RDVCustomised` protocols
(`0x6C` and neighbours) are constructed through `0x14b1b18` and were **not** resolved this way.

### 2.4 Reading the client's static reflection table

Separate from the DDL trees. A table in `.data`, **9691 class records**, populated at build time, so
it can be read entirely statically — no emulator, no debugger.

Members are keyed by **CRC-32 of the member name with any `m_` prefix stripped**, which is why class
names appear in the binary as strings and member names never do. `m_ReferenceList` registers as
`ReferenceList`, which the settings archive confirms in its own `propertyName` attributes.

Record and descriptor layouts, the type codes, and a worked example (`CommunityInfo`, record at file
`0x21edd34`) are in [`game-data.md`](game-data.md). The extracted table for the 44 classes the
settings archive touches is [`client-schema.txt`](client-schema.txt).

**Recipe for "does this build have member X of class Y?":** CRC-32 the name with `m_` stripped,
scan the descriptor arrays for that word. This is how the PC 1.05 content and the PS3 1.0 executable
were shown to have an identical schema — every class, every member, same order — which eliminated
the reflection blocks as a suspect in the archive rejection.

**Limit:** the type codes are only partly verified (3 = one byte, 5 = two, 6 and 7 = four, 29 = a
list, above 15 = object-valued). Inherited members require walking the base-class chain yourself.

### 2.5 Listing `.forge` archives

Entry names are stored in the clear, so **listing needs no decompression** and costs one pass.

```
go build -o bin/forge ./cmd/tools/forge
bin/forge names <dir>/*.forge                # names only, one per line
bin/forge list  <dir>/*.forge                # index, offset, key, size, name
bin/forge block <archive> <index> <out>      # one entry's raw block
bin/forge scan  <dir>/*.forge                # slide a .cxb directory test over raw bytes
```

`scan` only sees data stored uncompressed, but it is cheap and needs no knowledge of the payload
format. It is what established that the settings archive is not on the disc.

The multiplayer archives are under `PS3_GAME/USRDIR/multi/`; the single-player ones a directory up.
Anything the lobby uses is in `multi/`.

### 2.6 Decoding settings blocks

Three layers, each documented in [`game-data.md`](game-data.md) and described declaratively in
[`../protos/cxb_archive.ksy`](../protos/cxb_archive.ksy) and
[`../protos/scimitar_container.ksy`](../protos/scimitar_container.ksy):

1. **Archive directory** — fixed 40-byte records, 32-byte NUL-padded name plus 8-byte decimal size,
   no element count, terminated by a trailer whose name field is a decimal number. Blocks follow the
   whole directory, concatenated in directory order.
2. **Scimitar container** — u32 uncompressed total, u64 magic `0x1004FA9957FBAA33`, u16 version, u8
   compression (2 = the engine's own `LZO2A` label; actually an LZSS, see below), u32 maximum
   chunk size (`0x8000`), then chunks.
3. **XML** — ISO-8859-1, one replication class per document.

The proof that layer 1 is understood is that `internal/cxb` **rebuilds a PC 1.05 reference archive byte for
byte**. That is a much stronger check than parsing it leniently, and it is the check to reach for on
any container format: round-trip, don't just read.

Three things stayed unresolved here for a long time, and all three are now settled from the binary
(the story of how, and why it took so long, is [`implementation-notes.md`](implementation-notes.md)'s
"A name is not evidence"):

- **The per-chunk checksum** read as none of CRC-32, standard Adler-32 or a byte sum of either form
  of the data. It is Adler-32 **seeded with zero** rather than one, over the *compressed* bytes: the
  client's `0x10c6e9c` is `lzo_adler32`, called from `0x1075728` with `r3 = 0`. Implemented in
  `internal/scimitar/adler.go` and confirmed against all 37 chunks of the reference archive.
- **Flag 0 does select a stored chunk**, with a shorter header: `ReadChunkHeader` at `0x1074cf4`
  branches on the flag byte, and a stored chunk carries one length and no checksum
  (`internal/scimitar/container.go`, cited from `internal/settings/build.go`).
- **No LZO2A was ever needed.** The routine at `0x10c6b48` is not any LZO variant but an LZSS that
  the engine's own type table mislabels `LZO2A`; both directions are implemented in
  `internal/scimitar/lzss.go` and `lzss_compress.go`, and round-trip the reference archive byte for
  byte. The label was taken at face value for weeks, which is the lesson the implementation note
  records.

**Note for §5:** in the `.cxb` the container header is **little endian** (the magic appears as
`33 aa fb 57 99 fa 04 10`). In the PS3 `.forge` data the same magic appears **big endian**. Same
engine structure, different byte order per file family — do not assume one reader serves both.

### 2.7 Analysing captures, and reading the log beside them

Set the client up per [`capture.md`](capture.md): RPCS3 **Settings → Network → IP swap list**,
`onlineconfigservice.ubi.com=<server ip>`, `Internet enabled` = `Connected`. Redirecting that one
hostname is sufficient; **no binary patching is required**, because the JSON it returns is where the
client learns every other address.

```
bin/uplayserver.exe -advertise <ip>
bin/acbserver.exe -advertise <ip> -capture ref/captures
go run ./cmd/tools/capscan -v ref/captures/<timestamp>-rdv.acbcap
go run ./cmd/tools/capscan -order be -base 0x94 -keys 'CD&ML,SomeOtherKey' <capture>
```

`capscan` answers the three questions the binaries cannot, and each answer is self-verifying rather
than searched:

- **Checksum base** — appears additively in the one-byte checksum, so it is *solved for* from a
  single observed packet, not brute-forced. It works on the client's first SYN, which is
  unencrypted.
- **Byte order** — fixed by requiring the decoded packet lengths to tile the datagram exactly. A
  wrong order misreads the explicit payload sizes and fails to tile. A lone SYN is too small to
  distinguish the two, and the tool says so instead of letting an ambiguous result read as a
  confirmation.
- **RC4 key** — searched, but self-verifying: the decrypted payload's leading byte is a compression
  count, so a correct key yields either a stored payload or a valid zlib stream, and a wrong key
  essentially never does.

**Read the log alongside.** The capture says what crossed the wire; the log says what the server
decided. A worked pairing: the capture showed the client repeating eight requests forever, which
reads as an application retry loop; the log showed every one of them being answered successfully.
Both were true, and the fault was in neither layer the capture suggested (§3.4).

One discrimination worth memorising, visible in any capture: **a client that receives your data and
rejects it acknowledges the packets first.** If nothing is acknowledged, it never saw them. That
single test separates a transport fault from a semantic one.

### 2.8 Designing an experiment against the live client

The strongest technique available, when the precondition holds.

**The form that works: change a value we send and observe what the client quotes back.** The
statistics container was headed by a `u32` copied from the reference server and recorded as an
opaque tag. Making it configurable and sending a distinctive value showed the client immediately
sending that same value to protocol `0x53` as a one-element list. That proved in one session what no
amount of reading the reference could: the field is a **principal identifier the server mints and is
later asked to resolve**, not a constant to reproduce. See
[`field-semantics.md`](field-semantics.md).

Generalised: if you suspect a field is an identifier rather than a constant, **send a value nobody
else would ever send** and grep the subsequent traffic and log for it.

**The precondition: the layer underneath must be sound first.** A full ladder of settings-archive
experiments — the original PC archive, a trimmed variant, several rebuilt from XML, one with empty
blocks, one with none — was run while the transport was dropping fragments and never resending them.
Every result was uninterpretable, and a whole line of reasoning was built on them before that was
noticed. Zero unacknowledged reliable packets is a cheap thing to confirm before you start.

**Design the ladder so consecutive rungs differ in one thing.** The trim strategy in
[`cmd/tools/cxbgen`](../cmd/tools/cxbgen) reuses the shipped blocks byte for byte and only removes game modes,
precisely so it tests the schema hypothesis without also changing the container encoding, which
re-encoding from XML unavoidably does.

### 2.9 Addresses

**Runtime address = file offset + `0x10000`.** RPCS3 reports runtime addresses; `strings -t d`,
`grep -b` and every offset in [`binaries.md`](binaries.md) are file offsets;
[`field-semantics.md`](field-semantics.md) is runtime. Converting in the wrong direction produces
addresses that land in plausible-looking code, so state which kind you mean every time.

### 2.10 Reading a structure out of the client's decoder

When a reply is accepted and nothing appears on screen, stop guessing field names and read the code
that decodes it. This is how the news header was recovered after a layout copied from the PC reference
server produced a blank menu for months.

`EBOOT.elf` is much more tractable than `mp_scimitar_fin.elf` for this: its string and data references
are plain `lis`/`addi` immediate pairs rather than TOC loads, so a symbolic scan resolves them without
chasing indirections.

```bash
# The environment's objdump has no PowerPC support; this one does.
va=0x75df44; len=320
python3 -c "
import sys; d=open('EBOOT.elf','rb').read()
va=int(sys.argv[1],16); n=int(sys.argv[2])
sys.stdout.buffer.write(d[va-0x10000:va-0x10000+n])" $va $len > /tmp/x.bin
powerpc64-linux-gnu-objdump -D -b binary -m powerpc:common64 -EB --adjust-vma=$va /tmp/x.bin
```

**The primitive readers name their own widths.** `0x6E7F48` is `Read(stream, dst, elemSize, count)`,
so each field appears as a `li r5,<width>` beside an `addi r4,rObj,<offset>`. `0x750670` is the
qString reader. Reading a decoder is therefore mechanical: the widths and offsets are literals in the
instruction stream, not inferences.

**Watch for inheritance chains.** DDL structures are decoded by one function per class, each calling
its parent first and then reading its own fields. Three readers in the news chain differ only by a
trailing string, and picking the wrong one yields a reply the client reads past the end of. Ways to
tell them apart, in order of directness:

- find which class the calling method instantiates, by the vtable address its constructor stores;
- read the class's destructor -- it frees exactly the strings the class owns;
- check the siblings for a plausible identity (here, one extra string is the news *body*).

**And confirm which string is displayed, separately from the layout.** Getting the structure right
does not tell you which member the UI draws. Follow the consumer: the accessors it calls are one-line
`addi r3,r3,<offset>; blr` functions, and the offset names the field.

---

## 3. Telling a real finding from a plausible one

This project produced several confident conclusions that were wrong. They share a shape, and the
general lesson in each case is more useful than the specific correction.

### 3.1 A value that produces correct client behaviour can still be wrong

Three values copied from the reference server produced a client that behaved correctly and were
nonetheless wrong:

- the `u32` heading a statistics container, taken for an opaque tag — it is the subject's
  **principal identifier**, and the client was being sent to look up a principal that does not
  exist;
- the byte trailing each statistic value, taken for a **present flag** — it is a **variant type
  tag**, and the reasoning that produced "present flag" was invention that happened to fit, because
  the value meaning "present" is the same one meaning "32-bit integer";
- two further value groups copied verbatim — nothing reads them at all.

**None of these could have been settled by testing, because every one worked.** They were settled by
finding the code that reads the field.

> If the goal is to elicit a behaviour, the client is the authority. If the goal is to understand
> the protocol, the binary is the only authority. Decide which you are doing before you call
> something established.

Practical consequence: [`field-semantics.md`](field-semantics.md) records, for every field, the
address of the instruction that consumes it and a confidence of high / medium / low / unknown. A
field with no consuming instruction identified does not get "high", however well it works.

### 3.2 A number measured once and explained plausibly is not a finding

The "250 ms client deadline" did not exist. It came from one session in which the client restarted
267 ms after requesting the settings archive; that was read as a response deadline, written into the
documentation, and used to tune fragment pacing.

The binary has no such deadline. `0x1422788` sets `+68 = 250` as the **initial round-trip seed** fed
to a Jacobson estimator, so only the *first* reliable packet has a 250 ms timeout and everything
after tracks the measured round trip. The 267 ms was the retransmission schedule; the restart had
another cause.

The fast bound on pacing is a real constraint and survived. The slow bound was a wrong inference
from a coincidence.

> One measurement plus a plausible mechanism is a hypothesis. It becomes a finding when a second,
> independent source agrees — ideally the code that implements the mechanism.

### 3.3 A test can confirm the implementation rather than the behaviour

Three tests were written for reliable retransmission. All three passed with a live bug present.

The bug: acknowledgements were matched on the packet's **destination** virtual port, but reliable
packets are tracked under the **client's** port, which arrives as the acknowledgement's *source*.
Nothing was ever retired; one session shows 86 distinct sequences transmitted 946 times.

The test constructed its acknowledgement by replaying the server's own outbound packet, whose
destination port happens to equal the tracking key. It exercised the wrong field in a way that
agreed with the wrong code.

> Construct the peer's message the way the peer would — with the ports mirrored — and drive it
> through the real entry point, not through the handler you are testing.

### 3.4 Repetition in a log can be beneath the application layer

The client repeated the same eight requests with the same call identifiers, indefinitely, while
being answered successfully every time. That reads as an application-level retry loop. It is not:
those are PRUDP retransmissions, and **eight is the client's sliding-window size** (setting `+52`,
default 8, enforced at `0x14544cc`). The client was blocked, not looping — every acknowledgement
carried the wrong connection signature and was discarded.

**The tell was that `Secure.RegisterEx` reappeared in every round.** No lobby retry re-registers a
station.

> When a repeat includes a call that logically happens only once, the repetition is beneath the
> application layer. Look at the transport.

The complementary tell, from the same family: a **retry** allocates fresh RMC call identifiers,
whereas a client tearing down and restarting its state machine **reuses** them. Identical call
identifiers across rounds mean a reset or a retransmission, never a retry.

### 3.5 The general shape

Every wrong conclusion on this project was one of:

- **a symptom attributed to the layer it appeared in** rather than the one beneath it — nearly every
  transport bug here presented as a *content* problem, and hours went into the settings archive
  while the fault was delivery;
- **a single observation given a mechanism**;
- **a source asked a question it cannot answer** — the reference server about a console protocol, a
  capture about a server decision, a test about behaviour it did not exercise;
- **a value read from an address that was computed rather than confirmed.** The matchmaking ladder
  cost two reversals to this: a pointer dismissed as invalid because it sat higher in memory than
  expected (this title's guest memory lives around `0x50000000`, and half the registers in the same
  dump proved it), and a structure read at `coordinator + 0xBF0` on a report's say-so when it is a
  separate allocation elsewhere. Both produced clean, plausible readings of unrelated memory, and one
  reached a commit. **"The field is zero" is only evidence once you know you are looking at the
  field** — take the address from something the machine hands you, such as a register at a
  breakpoint, rather than from arithmetic on an assumption.

Correspondingly, before recording something as established, ask: which source settled this, can that
source settle this class of question, was it observed more than once, and — for anything about
meaning rather than behaviour — what address reads it?

And where a static reading turns on a **runtime value** — a count, a flag, which branch a test
selects — read that value off the machine before building on the branch it chooses. Nothing in a
disassembly says which side of a comparison the console takes. RPCS3 exposes memory and registers
directly; [`uplay-live-read.md`](uplay-live-read.md) documents the technique for the overlay, and
[`play-now-lifecycle.md`](play-now-lifecycle.md)'s Appendix G does for matchmaking.

---

## 4. Worked example: identifying `0x53` as SonyNP

Symptom to confirmed answer, naming the tool or address at each step.

**1. Symptom, from the log.** With the lobby services answered, the client sent a call to protocol
`0x53`, which nothing implemented and which appeared in no protocol registry we had.

**2. The reference server has nothing.** `ref/acb-rdv` has no `0x53` at all. That is not "the
protocol is unused" — it is "this source cannot answer", because the reference is a PC server and
`0x53` turns out to be console-only. Recognising which of those two it was is the whole step.

**3. Establish what feeds it, by experiment (§2.8).** The `u32` heading each statistics container was
made configurable and a distinctive value sent. The client immediately sent
`01 00 00 00 f0 5f 2e 00` — a one-element list containing exactly that value — to `0x53` method 1.
So `0x53` takes a list of `u32` and the field feeding it is a handle the server mints, not a
constant. This does not yet name the protocol.

**4. Name it from the binary, via `SetProtocolID` (§2.3).** Enumerating the 42 call sites of
`0x1413914` and reading the `li r4,N` before each gives the client's whole protocol map. One site,
`0x1408f14`, passes 83 — `0x53`. Its surrounding block `0x1408ee4`–`0x1408f34` allocates a 60-byte
object with the allocation tag `Client/SonyNP/SonyNPClient.cpp` line 551 (string at `0x1d30060`,
reached through TOC slot `0x20c6648`), runs the generic protocol-client constructor `0x1407c58`, and
caches the result at offset 280 of the RDV interface object. **`0x53` is `SonyNPProtocol`.**

**5. Get the signature from the DDL tree (§2.2).** `SonyNPProtocol` has an embedded tree in
`mp_scimitar_fin.elf`. Methods are declaration order, so method 1 is `LookupSceNpIds`:
`std_list<uint32> pids` in, `std_map<uint32,qBuffer> npids` out. See
[`ddl/mp_scimitar_fin.ddl.md`](ddl/mp_scimitar_fin.ddl.md).

**6. Pin the sizes on the consuming instructions.** At `0x13d4d50`–`0x13d4df8` the client copies
exactly nine words — offsets 16 through 48 of the map value — into its per-player record, **without
consulting a length**. So the buffer must be 36 bytes, the size of Sony's `SceNpId`. Confidence
high: that is what "the instruction that consumes the value was read" means.

**7. Trace back what the identifier was for, and correct the earlier record.** The client's parsed
statistics become 236-byte per-player records (built at `0x13d3bec`, identifier landing at `+36` at
`0x13d3c8c`). `0x13d4794` walks them, reads `+36`, and appends it to a list **only when non-zero**
(`0x13d4870`). If that list is non-empty, `0x13d4b04` allocates the task tagged
`TaskRDV_Statistics.cpp` line 802 — `TaskRDV2_RetrieveNpIdForPS3` — which issues the `0x53` call. On
the reply, `0x13d4c64` walks the same array and copies the 36-byte `SceNpId` into each record.

So the container `u32` is the **principal identifier of the player the container describes**, the
constant copied from the reference had no meaning, and sending zero suppresses the `0x53` call
entirely.

**8. Establish the edge case from the code, not by trying it.** The lookup at
`0x13d4c88`–`0x13d5060` uses the insert-on-miss form of the map (`0x1acc620`), so a principal we
omit yields a zeroed `SceNpId` and the copy proceeds. **Omission is not an error.** Confidence
medium — the map operation was identified by shape, not by a symbol, and that is recorded.

**What made this work:** the experiment established *that* the field was an identifier; the binary
established *what* the protocol was, what its method signature was, what size the buffer must be,
and what happens on a miss. Neither source could have done it alone, and stopping after step 3 would
have produced a working handler with a wrong name and a wrong mental model — which is exactly what
had already happened three times (§3.1).

---

## 5. The next investigation: resolving `OasisLineID`

**Specified, not done.**

### The question

Names in the settings archive are not literal strings. `scorebonusmanager.xml` holds 41 entries
shaped like:

```xml
<UIString memberName="BonusName">
  <OasisLineID value="295493"/>
</UIString>
```

`OasisLineID` is an integer key into the game's Oasis localization package. Resolving those keys
would give real names for score bonuses, abilities, custom-loadout items, game modes and maps —
labels that appear **nowhere as strings in `mp_scimitar_fin.elf`**, which is also the most promising
route to the 28 statistic part identifiers recorded as *not established* in
[`field-semantics.md`](field-semantics.md).

### The corpus to resolve

Five of the decoded blocks (in the per-build trees under
[`../runtime/assets/gamesettings/`](../runtime/assets/gamesettings)) carry them —
**1872 values in total**, all within `294822`–`321075`:

| Block | `OasisLineID` values |
|---|---|
| `custommanagermulti.xml` | 1182 |
| `abilitymanagermulti.xml` | 458 |
| `mapmanagermulti.xml` | 96 |
| `scorebonusmanager.xml` | 82 |
| `gamemodemanagermulti.xml` | 54 |

Remember `grep -a` (§2.1): these files end in a NUL byte and a plain `grep -c` reports nothing.

### Where the package lives

Established, briefly, by a forge listing (§2.5) — this part is done, so the next investigation does
not have to repeat it:

`bin/forge list "<USRDIR>/multi/dataps3.forge" | grep -i Localization` returns **49 entries**,
indices 32–80, named `LocalizationPackage_<Language>`, `LocalizationPackage_<Language>_Subtitles`
and `LocalizationPackage_<Language>_EManual`. The multiplayer-relevant one is
`LocalizationPackage_English`, **index 40, 295346 bytes, entry key `176ce0f5`**. The single-player
`dataps3.forge` one directory up carries the same 49 names at different indices. No entry anywhere
in the 38 archives has "Oasis" in its name — the Oasis identifiers are inside these packages, not in
a separately named file.

Also present: `PS3_GAME/USRDIR/localization.lang`, 14 bytes, `LANG 01 00 00 01 0e 00 00 01 0e 01` —
almost certainly the selected-language record, not a string table, but worth confirming since it
would say which package the client actually loads.

### What is already known about the container

Dumping the block (`bin/forge block multi/dataps3.forge 40 loc_en.bin`) shows:

- a `FILEDATA` header naming the entry, then a long NUL run;
- the **Scimitar container magic `0x1004FA9957FBAA33` at offset `0x1bc`**, and a second occurrence
  at `0x1e5`;
- the forge entry key `176ce0f5` embedded a few bytes after the first magic;
- the magic in **big-endian** byte order, unlike the little-endian `.cxb` (§2.6);
- a version field reading 1 and a compression code reading **1**, where the settings archive uses
  **2** (LZO2A).

So this is the same engine container family that [`../internal/scimitar`](../internal/scimitar) and
[`../protos/scimitar_container.ksy`](../protos/scimitar_container.ksy) already describe, **but the
header does not parse with the existing reader**: taken as the `.cxb` layout read big endian, the
uncompressed total comes out as 0 and the maximum chunk size as `0x80008000`, which is nonsense.
Field widths, ordering or both differ in the forge variant. Re-derive the header rather than
assuming; that is the first real piece of work.

### How to attack it

Two independent routes. Run the second one first — it is far cheaper and it gives ground truth to
check the first against.

**Route A — decode the package directly.** Extract the block with `cmd/tools/forge`, re-derive the
container header (above), decompress, and read the string table. Expect an identifier-keyed table:
some form of `(u32 id, offset)` index followed by string data, most plausibly UTF-16 given the
languages covered, and **big endian** throughout on PS3 data. This is the route that produces a
reusable tool; it is also the route that runs into the LZO/compression-code question the settings
archive already stalled on, which is why it is not first.

**Route B — use the existing toolkit for ground truth.** `ref/AnvilToolkit Release V1.3.6` (local
reference material, alongside `ref/acb-rdv`) supports **AC Brotherhood** (it ships an
`ACBrotherhood.schema`) and, since 1.1.0, "export LocalizationPackage to XML and import new XML". It
ships `lzo.dll` and has a `ForceBigEndianReader` setting described as "only useful for PS3 and Xbox
360 files" — set it before opening a PS3 forge. Open `multi/dataps3.forge`, export
`LocalizationPackage_English` to XML, and look up `295493`.

If B works, it settles the semantics immediately and gives a reference output to validate A against
byte for byte. Treat B the way `ref/acb-rdv` is treated: **a third-party tool is a source, not an
authority.** If its output and a direct decode disagree, the file wins.

### What would confirm success

Ranked, and the first is much weaker than it looks:

1. **A plausible string comes back for a known identifier.** Necessary, not sufficient — the same
   trap as §3.1.
2. **The whole corpus resolves.** All 1872 identifiers present in the table, no misses, no
   out-of-range offsets. A wrong table stride typically resolves a few and fails the rest.
3. **Semantic agreement with structure that is already known.** `scorebonusmanager.xml`'s 41
   entries each carry an `ID_Enum_ScoreBonusType` and a `Value`; the resolved `BonusName` must
   correspond. `mapmanagermulti.xml` must resolve to map names matching the `.forge` archive names
   already listed for this build (`ac2mp_firenze`, `ac2mp_siena`, and so on). `gamemodemanagermulti`
   must resolve to the ten mode names already known from the block names. **This is the real test**:
   an independent cross-check against something established by a different technique.
4. **Round-trip.** Re-encode the package from the decoded table and reproduce the block byte for
   byte, as `internal/cxb` does for the settings archive (§2.6). This is what proves the format
   understood rather than merely read, and it is what makes authoring possible later.
5. **A second language agrees structurally.** Decode `LocalizationPackage_French` with the same
   reader; the identifier set should be the same and only the strings differ. A reader that only
   works on one file is fitted to that file.

### What this cannot tell you

The Oasis identifiers appear only in the settings archive we have, which is the **PC 1.05** file,
while the package is from the **PS3 1.0** disc. Identifiers may not correspond across builds. If
resolution succeeds structurally but the strings are nonsense for a given block, suspect that before
suspecting the reader — and record it, rather than adjusting the reader until the strings look
right.
