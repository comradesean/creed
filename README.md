# The Creed Reborn

A custom multiplayer server for the PS3 version of Assassin's Creed Brotherhood, written in Python.

![Game versions: 1.0 and 1.05](https://img.shields.io/badge/game-1.0%20%7C%201.05-8b1a1a)
![Python 3.12 or newer](https://img.shields.io/badge/python-3.12%2B-3776ab)
[![Licence: MIT](https://img.shields.io/badge/licence-MIT-green)](LICENSE)

Ubisoft has shut down its online services for the game. This project rebuilds them, so that the multiplayer menu,
accounts, progress, leaderboards and the Uplay overlay have a server to talk to again. It is made for the PS3 release
running in the [RPCS3](https://rpcs3.net) emulator. The game itself is not modified: one network setting sends it to
the new server.

> **The server is in development.** With the real game, the menu, saved progress, leaderboards and the overlay work.
> **A match between two real consoles has not been tested yet**, only between simulated players. See
> [Status](#status).

The Python package and its command are called `acb`.

**Contents:** [Features](#features) · [Status](#status) · [Play](#play) · [Host a server](#host-a-server) ·
[Documentation](#documentation) · [Development](#development) · [Legal notice](#legal-notice) · [Licence](#licence)

## Features

This is what the server does. [Status](#status) says which of it was seen with the real game.

- **Two versions of the game on one server:** 1.0, the disc, and 1.05, with the title update. They share accounts,
  progress and leaderboards. Lobbies are kept apart, as the two versions cannot play with each other.
- **Lobbies and matchmaking:** creating, finding and joining sessions, and handing a session to another player when
  its host leaves. The match itself runs directly between the consoles and not through the server.
- **Accounts and progress:** experience, statistics and unlocks are kept in a database on the server's PC.
- **Leaderboards,** worldwide, among friends and around the player.
- **Weekly templar grades** of version 1.05. Some of their rules are this project's own, as the original ones are not
  known: [The templar grades](docs/templar-grades.md).
- **The Uplay overlay,** with its rewards, units and profile. It needs files that are not in this repository:
  [how to make them](docs/uplay-package.md). The game runs without them.
- **Tools for the host:** a check of the settings, live status, a searchable log, and commands for players and
  accounts.

The server has no dependencies beyond Python itself.

## Status

What was tried with the real game, in RPCS3 on Windows. Each result links to its test record.

| What | 1.0 | 1.05 |
|---|---|---|
| Sign in and reach the multiplayer menu | [Works](research/notes/live-test-1.md#results) | [Works](research/notes/live-test-5.md#results) |
| Progress is kept | [Works](research/notes/live-test-3.md#results), also over a restart of the server | [Works](research/notes/live-test-5.md#results), shared with 1.0 |
| Leaderboards | [Work](research/notes/live-test-3.md#results) | [Work](research/notes/live-test-5.md#results), as far as they were opened |
| Weekly templar grades | Not in this version | [Work](research/notes/live-test-5.md#results), made from invented match results |
| Uplay overlay: open it, buy a reward, edit the profile, make an account | [Works](research/notes/live-test-4.md#results) | Not tested |
| Play Now opens a lobby | Not tested | [Works](research/notes/live-test-5.md#results), with one player |
| **A match between two consoles** | [**Not tested**](research/notes/live-test-2.md) | **Not tested** |

Also not tested with this server: a real PS3, players connecting over the internet, and running it on
[Linux or in Docker](TODO/linux-and-docker/README.md).

**Known limits**

- **Not supported in multiplayer:** the versions between 1.0 and 1.05, such as 1.01, and the PC and Xbox 360 releases.
- **A ranked lobby needs six players.** The game decides that, not the server.
- **The tutorial can be offered again** when you return from 1.05 to 1.0. Experience was not affected.
- **Joining a friend's private match** did not work with this project's earlier server, because of a check inside the
  game. Nothing suggests that it works now.

An earlier server in Go did carry a complete two-player match in RPCS3. The Python server replaces it and answers the
same calls, but that result does not count for it. The Go code is still in the repository until the move is complete.
[Detailed status](docs/README.md#status) · [Comparison of the two servers](research/notes/go-parity.md)

## Play

This repository holds the server software and does not list a public server. You play on a server that you or somebody
you know runs. You need:

- your own copy of Assassin's Creed Brotherhood for PS3. The American edition, `BLUS30537`, is the one that was tested;
- game version 1.0 or 1.05;
- RPCS3, set up for the game, and the address of the server.

In RPCS3 open the network settings and set:

| Setting | Value |
|---|---|
| Internet enabled | `Connected` |
| IP swap list | `onlineconfigservice.ubi.com=<address of the server>` |
| PSN status | `RPCN` or `Simulated` |

Then start the game and open multiplayer. A server can be set to admit only players who sign in through RPCN.

- **Is the text in the Uplay overlay unreadable?** RPCS3 needs [two more settings](docs/uplay.md#garbled-text-in-rpcs3).
- **A real PS3** has no such swap list. Its DNS server would have to give the server's address for that name:
  [Bootstrap](docs/bootstrap.md) explains how the game finds its server.
- **An account made here is not a Ubisoft account.** It exists only on that server. Choose a password that you use
  nowhere else.

## Host a server

You need Windows, [Python](https://www.python.org/downloads/) 3.12 or newer, and [Git](https://git-scm.com/).

### Quick start

In a PowerShell window:

```powershell
git clone https://github.com/comradesean/creed.git
cd creed
py -m venv .venv
.venv\Scripts\python -m pip install -e .
Copy-Item acb.example.toml acb.toml
.venv\Scripts\python -m acb check
.venv\Scripts\python -m acb serve
```

`check` says what would stop the server from starting, and `serve` runs it until Ctrl+C. Leave out `Copy-Item` if you
have an `acb.toml` already, as it would replace your settings.

**With these settings only a game on the same PC can connect.** For other players, set `address` in `acb.toml` to the
address of this PC and open the ports:

| Port | Purpose |
|---|---|
| TCP 80 | The first request of the game, and the Uplay overlay |
| UDP 21030 | Signing in |
| UDP 21031 | Everything else |

### Before others join

- **Follow [Running the server](docs/running.md).** It goes through settings, firewall, router, backups and updates one
  step at a time.
- **Decide who may come in.** By default the server warns about players who cannot prove their name, but lets them in.
  [Let only real players in](docs/running.md#let-only-real-players-in) tells how to change that. The strict setting
  works for players of RPCN, and so far refuses every real PS3.
- **Keep `data/`, `runs/` and `acb.toml` private.** They hold your players' accounts, names and addresses, and your
  settings.
- **Coming from the Go server?** Read
  [Moving from the Go server](docs/players-and-accounts.md#moving-from-the-go-server) before the first start.

## Documentation

| Guide | For |
|---|---|
| [Running the server](docs/running.md) | Hosts: setup, ports, backup, update |
| [Players and accounts](docs/players-and-accounts.md) | Hosts: passwords, extras, units and rewards |
| [Commands](docs/commands.md) | Hosts and developers: every command of `acb` |
| [The log](docs/logging.md) | Hosts and developers: settings, searching, every event |
| [The files of the Uplay overlay](docs/uplay-package.md) | Hosts who want the overlay |
| [Development](docs/development.md) | Developers: tests, code layout, tools |
| [All documentation](docs/README.md) | Everything, with the protocol notes in reading order |

## Development

The game talks to its server through Quazal Rendez-Vous, a middleware that Ubisoft owned. The protocol was worked out
from the game's programs and from recorded traffic, and each field in the code names the evidence for it.
[The protocol reference](docs/protocol/reference.md) is generated from that code.

To set up a development environment and run the tests, in the folder of the repository:

```powershell
.venv\Scripts\python -m pip install -e ".[dev,research]"
.venv\Scripts\python -m pytest -n auto --dist worksteal
```

Before you change something, read [Development](docs/development.md) and the [conventions](CONVENTIONS.md).
[Adding a handler](docs/adding-a-handler.md) shows how a new call is answered. What was put off is in [`TODO/`](TODO), and what
is not understood yet in the [open questions](research/notes/open-questions.md).

The most useful tests now are those in the [Status](#status) table that nobody has done, above all
[a match between two consoles](research/notes/live-test-2.md). When you report a problem, name the version of the game, the version of RPCS3
and the commit of the server. **Do not post logs or traffic recordings:** they hold names and addresses, and recordings
also hold passwords.

## Legal notice

The Creed Reborn is an unofficial, non-commercial fan project. It is not affiliated with, endorsed by or sponsored by
Ubisoft or Sony.

Assassin's Creed, Ubisoft and Uplay are trademarks of Ubisoft Entertainment. PlayStation and PS3 are trademarks of Sony
Interactive Entertainment. All other trademarks belong to their respective owners. They are named here only to say what
the software works with.

The game is not included, and players need their own copy of it. This repository does contain some material that comes
from Ubisoft, mainly in [`runtime/assets`](runtime/assets): the settings of the multiplayer modes, partly edited, and the
start picture of the Uplay overlay. The rights to it remain with its owners, and the licence below does not cover it.

## Licence

The project's own code is under the [MIT licence](LICENSE).

The server's code is original, with one exception. [`src/acb/formats/deflate.py`](src/acb/formats/deflate.py) is a port
to Python of the deflate algorithm of the zlib library, and is under
[zlib's own licence](src/acb/formats/deflate.LICENSE), which is permissive. It is there because the game's archives were made with
C zlib, and another implementation gives a valid but different file.

Other servers for Quazal games were consulted for how the protocol behaves, and none of their code was copied. Outside
the server, the small tool [`tools/ppuhash.py`](tools/ppuhash.py) follows the hash algorithm in the source of RPCS3,
which is under the GPL-2.0.
