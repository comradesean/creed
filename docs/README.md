# Assassin's Creed Brotherhood server documentation

Everything needed to rebuild this server from scratch, without reading the code.

The target is the PlayStation 3 release, `BLUS30537`, game version 1.0, running under RPCS3. The
backend it expects is Ubisoft's Quazal Rendez-Vous middleware. Where the PC release differs, that is
called out.

## Reading order

| Document | Contents |
|---|---|
| [`bootstrap.md`](bootstrap.md) | How the client finds the server, and how to redirect it without patching anything |
| [`transport.md`](transport.md) | PRUDP: packet layout, checksum, encryption, reliability |
| [`rmc.md`](rmc.md) | The call layer: framing, every protocol and method identifier, result codes |
| [`authentication.md`](authentication.md) | Kerberos tickets, the two-port handover, PlayStation Network tickets |
| [`services.md`](services.md) | Each service the client calls, with request and response layouts |
| [`game-data.md`](game-data.md) | The settings archive: container, compression, XML, and the class schema |
| [`binaries.md`](binaries.md) | Constants, file offsets and tables recovered from the game executables |
| [`implementation-notes.md`](implementation-notes.md) | Mistakes that cost time, and what the symptoms looked like |
| [`capture.md`](capture.md) | Running a session against a real client and reading what comes back |
| [`findings-log.md`](findings-log.md) | How each of the above was established, in the order it was found |

Machine-readable companions:

- [`../protos/`](../protos) — Kaitai Struct descriptions of the wire formats
- [`ddl/`](ddl) — RMC method signatures extracted from the game binaries
- [`client-schema.txt`](client-schema.txt) — the client's reflection table: 44 classes, every member
- [`client-gamebricks.txt`](client-gamebricks.txt) — the 84 game bricks this build knows

## Conventions

Values recovered from the binaries or observed on the wire are stated as fact. Values inferred from
other Quazal titles or from the PC community server are marked as inferred. Anything unverified says
so; there are several such items and they are not disguised.

Byte offsets into the game binaries are **file** offsets unless stated otherwise. Runtime addresses
as RPCS3 reports them are file offset plus `0x10000`.

## Status

Working: bootstrap, transport with reliable delivery, authentication, the secure handover, station
registration, the settings archive, and thirteen RMC services.

Not yet working: the client loops the lobby load rather than proceeding to matchmaking. One or more
responses is well-formed but semantically unacceptable to it.

Not started: matchmaking, game sessions, and the peer-to-peer handoff.
