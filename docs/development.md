# Development

How to work on the Python server: set it up, test it, and find your way in the code. For the first installation see the
[README](../README.md#quick-start).

- [`CONVENTIONS.md`](../CONVENTIONS.md) has the rules for the code, the evidence and the commits.
- [`adding-a-handler.md`](adding-a-handler.md) tells how to add a call.
- [`protocol/reference.md`](protocol/reference.md) has every call and its fields.

## Set up and test

The package has no runtime dependencies. For work on it, `dev` brings the test tools and `research` the disassembler:

```
.venv\Scripts\python -m pip install -e ".[dev,research]"
.venv\Scripts\python -m pytest -n auto --dist worksteal
.venv\Scripts\python -m acb --help
```

The tests take one to two minutes, and about 10 without `-n auto`. Those that replay recorded traffic read it from
`ref/captures` and `runtime/logs`, or from the folders that `ACB_CAPTURES` and `ACB_LOGS` name, and are skipped without
it. Neither folder is in git. Captures and logs hold names, tickets and passwords: keep them private.

[Simulated players](commands.md#simulated-players) try a whole server without the game.

## How the game reaches the server

The game asks one address over plain HTTP, `onlineconfigservice.ubi.com`, and the answer names all others. So
redirecting that one name is enough, and the game needs no patch: [Bootstrap](bootstrap.md). After that it signs in over
UDP 21030 and does everything else over UDP 21031, both with PRUDP, the [transport](transport.md) of Quazal Rendez-Vous.
The game's programs carry the notice `Copyright (c) 1998-2009 Quazal Technologies Inc, 2009-2010 Ubisoft Entertainment`.

The calls of the Uplay overlay and its files come over the same HTTP port as the first request, because the addresses
that the game is given for them carry no port of their own: [Uplay](uplay.md).

A match is UDP traffic directly between the consoles. The server introduces them to each other and does not pass that
traffic on.

## Layout

```
src/acb/wire           the primitive types of the game's messages
src/acb/rmc            the call layer: envelopes, protocol numbers, the base classes of a call
src/acb/messages       every call of the game as a class, one module for each protocol
src/acb/builds         what differs between the versions of the game
src/acb/prudp          the PRUDP transport over UDP
src/acb/services       the handlers that answer the calls
src/acb/game           who is online, sessions, matchmaking, invitations
src/acb/storage        the database: players, accounts, statistics, rewards
src/acb/web            the HTTP listener: bootstrap, the overlay's calls and files
src/acb/overlay        makes the files that the Uplay overlay downloads
src/acb/formats        file formats: settings archive, GEAR BigFile, zlib, PSN tickets
src/acb/log            the event log and its viewer
src/acb/capture        reads and writes recordings of the traffic
src/acb/sim            the simulated players and the simulated overlay
src/acb/commands       the commands of `python -m acb`, each a class
tests/                 its tests

docs/                  guides, protocol notes, the generated reference and extracted DDL definitions
research/              notes, the list of the calls the game can make, and the tools that found them
patches/               RPCS3 patches applied in memory at boot (see patches/README.md)
runtime/assets/        what the server sends: settings, news, privacy text, the overlay's catalog
TODO/                  what was put off, each with its reason

tools/                 make_fixtures.py (anonymous test messages, from private captures),
                       cxb_toolkit.py (an independent settings-archive round trip),
                       ppuhash.py (the PPU executable hash RPCS3 files a patch under, so a patch
                       can be aimed at a build without booting it),
                       feu/ (the .feu/SWF decompiler and the scripts that first made the edits of
                       the Uplay overlay's page),
                       grant.py (gives rewards in the Go server's database only)
```

These are not in git:

```
acb.toml               your settings; acb.example.toml describes them
data/                  the database, and the overlay's files; private
runs/                  a folder with the log for each start; private
ref/                   reference material and recordings; private
```

## The Go server

The project began with a server in Go. The Python server replaces it, and the Go code stays in the repository until the
move is complete. Its files are not listed above. Once they are removed, they are in the tag `go-final`.
[The comparison](../research/notes/go-parity.md) says what works better, what works differently and what is missing.
The protocol notes in this folder were won with the Go server and hold for both.

## Reference material

Some notes name `ref/acb-rdv`. That is a third-party community server for the **PC** build of the game, which was used
to compare the protocol. It is not in this repository, not used at runtime and not part of the build. Several other
servers for Quazal games are under the AGPL-3.0 or GPL-2.0, so do not copy code from them:
[Licence](../README.md#licence).
