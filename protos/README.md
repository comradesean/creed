# File formats

Kaitai Struct descriptions of the file formats that the game exchanges with its server, apart from
the calls themselves.

The calls, the records inside them and their fields are not described here: they are Python classes
in `src/acb/`, and [`../docs/protocol/reference.md`](../docs/protocol/reference.md) is generated
from them. `prudp_packet.ksy`, `rmc_message.ksy`, `quazal_types.ksy` and `rmc_bodies.ksy`, which
described them until 2026-12-24, are in git history; the transport is also in
[`../docs/transport.md`](../docs/transport.md) and the result codes in
[`../docs/rmc.md`](../docs/rmc.md).

The two descriptions of the game settings archive and of the container of its blocks left this
directory the same day. The formats are in [`../docs/game-data.md`](../docs/game-data.md) and in
`src/acb/formats/`.

The `.ksy` file is the specification of its format. The server's Go parser is written by hand
rather than generated from it, so the two are kept in step deliberately: a change to one should be
reflected in the other.

Any `.py` files beside them are generated output, which git ignores. They are not the
specification and must never be hand-edited; regenerate them from the `.ksy` files if they are
wanted.

| File | Describes | Confidence |
|---|---|---|
| `npticket.ksy` | The PlayStation Network ticket presented at registration | Confirmed against a captured ticket |

## Checking them

Every file compiles cleanly:

```
ksc --target python --outdir /tmp/ks protos/*.ksy
```

One style warning remains, on `npticket.ksy`: the compiler suggests renaming `len_buffer` to
`len_ticket`, which would collide with the distinct field of that name already preceding it. It is
left alone deliberately.
