# Protocol catalog

Kaitai Struct descriptions of every format Assassin's Creed Brotherhood uses to talk to its server.

These are the specification. The server's Go parsers are written by hand rather than generated from
them, so the two are kept in step deliberately: a change to one should be reflected in the other.

The `.py` files beside them are **stale generated output**, checked in from an older run of the
compiler. They are not the specification and must never be hand-edited; regenerate them from the
`.ksy` files if they are wanted.

| File | Describes | Confidence |
|---|---|---|
| `prudp_packet.ksy` | The transport: packet header, virtual ports, flags, checksum, the CONNECT payload | Confirmed against captures |
| `rmc_message.ksy` | The call layer: framing, protocol registry, result codes | Confirmed against captures |
| `quazal_types.ksy` | The primitives every message is built from, plus station URLs, gatherings and session properties | Confirmed against captures |
| `rmc_bodies.ksy` | Request and result layouts for the calls the server answers, including the `0x1D` registration cascade, the `0x79` Project Legacy link, the `0x6C` leaderboard reads and the three single-player/telemetry protocols added on 2026-08-25 (`0x65`, `0x73`, `0x76`) | Mostly confirmed against captures; the per-type doc says where it is not |
| `npticket.ksy` | The PlayStation Network ticket presented at registration | Confirmed against a captured ticket |
| `cxb_archive.ksy` | The game settings archive | Confirmed by rebuilding a PC 1.05 reference archive byte for byte (not shipped at a fixed path; see ACB_CXB_REFERENCE) |
| `scimitar_container.ksy` | The compressed container wrapping each settings block | Both directions implemented; codec and checksum confirmed against all 37 chunks |

Not every type in `rmc_bodies.ksy` carries the same weight. Most were decoded from captured traffic
or read out of the client's decoder; a few are the client's own embedded DDL declaration laid out
under this build's flat convention and never yet seen on the wire (the `0x73` reading methods are the
current example), and a few carry field *names* adopted from an outside documentation set on a
structure match rather than recovered from a binary. Each type or field says which it is, and
[`../docs/proto-open-questions.md`](../docs/proto-open-questions.md) collects everything that is not
settled.

`rmc_bodies.ksy` is a type library rather than something to parse from the top. Kaitai cannot choose
among the bodies automatically: which one applies depends on the protocol and method in the enclosing
message, and a result is only meaningful alongside the request that prompted it. Read the header with
`rmc_message.ksy`, then pick the body by hand.

## Checking them

Every file compiles cleanly:

```
ksc --target python --outdir /tmp/ks protos/*.ksy
```

One style warning remains, on `npticket.ksy`: the compiler suggests renaming `len_buffer` to
`len_ticket`, which would collide with the distinct field of that name already preceding it. It is
left alone deliberately.

## What Kaitai cannot express

Three things in this protocol are outside what a declarative description can capture, and each is
documented in the file that would otherwise need it.

**Encryption.** Payloads on the secure stream are RC4 encrypted under the key `CD&ML`. The packet
description therefore stops at an opaque payload, with a separate type describing what is inside once
decrypted. A Kaitai-generated parser can read the framing of live traffic but not its contents.

**Compression.** Inside a decrypted payload a leading byte gives a compression count: zero means the
remainder is stored, anything else means one zlib stream. The settings archive's blocks use the
engine's codec 2, which its own type table calls LZO2A and which is in fact an LZSS. Kaitai cannot
decompress it. Go now can — `internal/scimitar` implements it in both directions and reproduces the PC 1.05
reference archive byte for byte — so the limitation is Kaitai's alone.

**Structures whose position depends on earlier parsing.** The settings archive's blocks follow the
entire directory rather than each entry, so a block's offset is the sum of every preceding size.
Kaitai has no way to accumulate that, so the blocks are described as a type and located in code.

## Field meanings

The wire *layout* is only half of it. What individual fields mean, and which are read at all, is in
[`../docs/field-semantics.md`](../docs/field-semantics.md), with the address of the client code that
reads each one. Several fields that look like flags or identifiers are neither, and two were misread
here before the binary settled them.

[`../docs/proto-coverage.md`](../docs/proto-coverage.md) is the index over all seven files, sorting
every field into fully understood, believed, or completely unknown;
[`../docs/proto-open-questions.md`](../docs/proto-open-questions.md) is the shorter working list of
what is still open and what evidence would close it.

## Per-protocol definitions

The RMC method signatures for the services with an embedded definition are in `docs/ddl/`, extracted
from the game binaries by `cmd/tools/ddlparse`. Those are authoritative: they come from the client's own
compiled schema rather than from observation.

The matchmaking, game session and remaining Hermes protocols have no embedded definition and must be
reconstructed from observed traffic, from the PC community server (`ref/acb-rdv`) and from an outside
documentation set (`Phoenix-Assassins/acb-docs`). Both of those describe other builds and neither is
authoritative here — `ref/acb-rdv` put `AC2RomeLeaderboard` at `0x77` when this build registers it at
`0x73`, and `acb-docs` documents the PC and MacOS releases. Names are taken from them only where the
structure they declare matches a layout decoded here field for field, and the binaries win any
disagreement.
