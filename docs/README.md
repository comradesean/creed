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
| [`field-semantics.md`](field-semantics.md) | What individual fields *mean*, with the address of the code that reads each |
| [`field-semantics.md`](field-semantics.md) | What individual fields mean, with the address of the code that reads each |
| [`implementation-notes.md`](implementation-notes.md) | Mistakes that cost time, and what the symptoms looked like |
| [`capture.md`](capture.md) | Running a session against a real client and reading what comes back |
| [`findings-log.md`](findings-log.md) | How each of the above was established, in the order it was found |
| [`methodology.md`](methodology.md) | The sources and techniques themselves, as recipes to repeat on a new question, build or title |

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

Two documents state otherwise and it is worth knowing which before quoting an address at a
disassembler: every address in [`field-semantics.md`](field-semantics.md) is a **runtime** address,
because those were recorded from RPCS3 while watching the client run. Reading one of them as a file
offset lands `0x10000` bytes away, in unrelated code that disassembles perfectly and means nothing.

## Status

**A player can log in, host a session, play, leave and log out.** That path works end to end.

Working: bootstrap, transport with reliable delivery, authentication, the secure handover, station
registration, the settings archive, network identity lookup, and the lobby services. Sessions can be
created, joined by their host, updated and abandoned.

The settings archive is authored here rather than borrowed: the server builds it from
[`../assets/gamesettings/`](../assets/gamesettings) at startup, compresses it with the game's own
codec, and the whole format round-trips byte for byte against the reference archive.

Not yet working: finding somebody else's session. `SearchSessions`, `GetSession` and the invitation
calls are unimplemented, as is the NAT traversal that introduces two peers. Until those exist a
session is visible only to the player hosting it.

Not started: host migration, persistence of any kind, and the peer-to-peer gameplay traffic, which
never passes through the server.
