# File formats

Kaitai Struct descriptions of the file formats that the game exchanges with its server, apart from
the calls themselves.

The calls, the records inside them and their fields are not described here: they are Python classes
in `src/acb/`, and [`../docs/protocol/reference.md`](../docs/protocol/reference.md) is generated
from them. `prudp_packet.ksy`, `rmc_message.ksy`, `quazal_types.ksy` and `rmc_bodies.ksy`, which
described them until 2026-12-24, are in git history; the transport is also in
[`../docs/transport.md`](../docs/transport.md) and the result codes in
[`../docs/rmc.md`](../docs/rmc.md).

These files are the specification of their formats. The server's Go parsers are written by hand
rather than generated from them, so the two are kept in step deliberately: a change to one should
be reflected in the other.

Any `.py` files beside them are generated output, which git ignores. They are not the
specification and must never be hand-edited; regenerate them from the `.ksy` files if they are
wanted.

| File | Describes | Confidence |
|---|---|---|
| `npticket.ksy` | The PlayStation Network ticket presented at registration | Confirmed against a captured ticket |
| `cxb_archive.ksy` | The game settings archive | Confirmed by rebuilding a PC 1.05 reference archive byte for byte (not shipped at a fixed path; see ACB_CXB_REFERENCE) |
| `scimitar_container.ksy` | The compressed container wrapping each settings block | Both directions implemented; codec and checksum confirmed against all 37 chunks |

## Checking them

Every file compiles cleanly:

```
ksc --target python --outdir /tmp/ks protos/*.ksy
```

One style warning remains, on `npticket.ksy`: the compiler suggests renaming `len_buffer` to
`len_ticket`, which would collide with the distinct field of that name already preceding it. It is
left alone deliberately.

## What Kaitai cannot express

Two things in these formats are outside what a declarative description can capture.

**Compression.** The settings archive's blocks use the engine's codec 2, which its own type table
calls LZO2A and which is in fact an LZSS. Kaitai cannot decompress it. Go can: `internal/scimitar`
implements it in both directions and reproduces the PC 1.05 reference archive byte for byte.

**Structures whose position depends on earlier parsing.** The settings archive's blocks follow the
entire directory rather than each entry, so a block's offset is the sum of every preceding size.
Kaitai has no way to accumulate that, so the blocks are described as a type and located in code.
