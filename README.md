# The Creed Reborn

![Game versions: 1.0 and 1.05](https://img.shields.io/badge/game-1.0%20%7C%201.05-8b1a1a)
![Python 3.12 or newer](https://img.shields.io/badge/python-3.12%2B-3776ab)
[![Licence: MIT](https://img.shields.io/badge/licence-MIT-green)](LICENSE)

The Creed Reborn is an open-source replacement for the multiplayer servers of *Assassin's Creed Brotherhood* on PlayStation 3. It is written in Python and works with an unmodified copy of the game in the [RPCS3](https://rpcs3.net) emulator.

> [!NOTE]
> The project is in development. See the [detailed status](docs/README.md#status) for its current state.

[Features](#features) | [Playing](#playing) | [Hosting a server](#hosting-a-server) | [Documentation](#documentation) | [Contributing](#contributing) | [Legal and licence](#legal-and-licence)

## Features

- Sign-in, with progress saved on the server
- Matchmaking and lobbies, including Play Now
- Ranked leaderboards
- Weekly templar grades (1.05 only)
- The Uplay overlay, with accounts, rewards and profiles

Some of the original rules for templar grades are unknown and have been [replaced with new ones](docs/templar-grades.md#our-own-rules). The Uplay overlay needs [extra files](docs/uplay-package.md) that are not in this repository, but the game runs without them.

### Compatibility

The server supports game versions 1.0 and 1.05 of the American release (`BLUS30537`), played in RPCS3. Both versions can use the same server. They share accounts, progress and leaderboards, but have separate lobbies.

Other game versions and the PC and Xbox 360 releases are not supported.

### Known limitations

- Ranked lobbies need six players before a match starts, as in the original game.
- Matches run directly between the consoles and not through the server.

## Playing

There is no public server. To play, [host one](#hosting-a-server) or join one run by somebody you know. You also need RPCS3 and your own copy of the game.

1. In RPCS3, open the network settings and change the following:

   | Setting | Value |
   |---|---|
   | Network Status | `Connected` |
   | IP/Hosts switches | `onlineconfigservice.ubi.com=<address of the server>` |
   | PSN Status | `RPCN`, or `Simulated` if the server allows it |

2. Start the game and open the multiplayer menu. If the text in the Uplay overlay is garbled, change [two more RPCS3 settings](docs/uplay.md#garbled-text-in-rpcs3).

Accounts exist only on the server where they were created and are not Ubisoft accounts. Use a password that you do not use anywhere else.

## Hosting a server

### Installation

The server requires Windows, [Python](https://www.python.org/downloads/) 3.12 or newer and [Git](https://git-scm.com/). Run these commands in PowerShell:

```powershell
git clone https://github.com/comradesean/creed.git
cd creed
py -m venv .venv
.venv\Scripts\python -m pip install -e .
Copy-Item acb.example.toml acb.toml
.venv\Scripts\python -m acb check
.venv\Scripts\python -m acb serve
```

If you already have an `acb.toml`, skip the `Copy-Item` line, which would overwrite your settings. `check` reports problems that would stop the server from starting. `serve` runs the server until you press Ctrl+C.

### Letting other players connect

The default settings only accept a game running on the same PC. To let others connect, set `address` in `acb.toml` to the address of your PC and open these ports:

| Port | Protocol | Purpose |
|---|---|---|
| 80 | TCP | Server discovery and the Uplay overlay |
| 21030 | UDP | Sign-in |
| 21031 | UDP | All other game traffic to the server |

If your players use RPCS3, also set `peer_port_remap = true`, so that they can reach each other in a match. The [hosting guide](docs/running.md) covers firewall and router setup, backups and updates.

### Security

> [!WARNING]
> By default, anyone who can reach the server can sign in under any name. The server only logs a warning.

[Strict mode](docs/running.md#let-only-real-players-in) requires players to prove their identity through RPCN. It also locks out real PS3 consoles.

Keep `acb.toml` and the `data` and `runs` folders private. They contain your settings and your players' account data, names and addresses.

## Documentation

| Document | Contents |
|---|---|
| [Hosting guide](docs/running.md) | Setup, ports, monitoring, backups and updates |
| [Players and accounts](docs/players-and-accounts.md) | Passwords, names, rewards and moving from the Go server |
| [Commands](docs/commands.md) | Command-line reference |
| [Logging](docs/logging.md) | Reading and filtering the server log |
| [Development guide](docs/development.md) | Tests, code layout and tools |
| [Technical documentation](docs/README.md) | Network protocol, services and game data |

## Contributing

The most useful contribution at the moment is [playing a match with a second player](research/notes/live-test-2.md) and reporting the result. The guide includes an RPCS3 patch that lowers the minimum lobby size to two players.

To report a bug, open an [issue](https://github.com/comradesean/creed/issues) with your game version, RPCS3 version and the commit you are running. Do not attach logs or traffic recordings. Both contain names and addresses, and recordings also contain passwords.

To work on the code, read the [development guide](docs/development.md) and the [conventions](CONVENTIONS.md). Planned work is in [`TODO/`](TODO), and unanswered questions about the game are in the [research notes](research/notes/open-questions.md).

The game uses Quazal Rendez-Vous, the network middleware Ubisoft used at the time. The protocol was reconstructed from the game's code and from recorded traffic.

The repository also contains the project's earlier server, written in Go. That server has carried a full two-player match in RPCS3, and it will be removed once the Python server has fully replaced it.

## Legal and licence

The Creed Reborn is an unofficial, non-commercial fan project. It is not affiliated with or endorsed by Ubisoft or Sony. Assassin's Creed, Ubisoft and Uplay are trademarks of Ubisoft Entertainment. PlayStation and PS3 are trademarks of Sony Interactive Entertainment.

The project's own code is available under the [MIT licence](LICENSE). The exception is [`deflate.py`](src/acb/formats/deflate.py), which is ported from zlib and remains under the [zlib licence](src/acb/formats/deflate.LICENSE). Other Quazal servers were used as a reference for the behaviour of the protocol, but none of their code was copied.
