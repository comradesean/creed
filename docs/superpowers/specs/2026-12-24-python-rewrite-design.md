# Rewriting the AC Brotherhood server in Python

Status: approved by the owner, 2026-12-24. Checked once by an independent reviewer against the Go code.

Items marked **[call]** are the author's choices, not something the owner asked for. They are the
ones to check while reading.

## Intent

Rewrite the server from scratch with a clean, modern, object-oriented design, in line with the
owner's other game servers. `expedition` (Python) is the model for structure; `betwixt` is the other
reference. The owner asked for:

- our own protocol handler, and no Kaitai
- object-oriented design wherever possible
- a lighter use of SQL
- research on the whole protocol layer, going as far as possible without live testing. Live testing
  is available when it is needed
- support for every version of the game, with 1.0 first
- Python (chosen 2026-12-24)

The assumed reason is one house style, so that knowledge and tools carry over between projects.

## Goals

1. Every message is described once, as a Python class. The server, tests, simulator and protocol
   reference all use that class.
2. The new server does everything the Go server does for version 1.0, shown by replayed captures and
   simulated players before any live test.
3. A version of the game is one object. Nothing else compares versions.
4. One program, one settings file, one database file.
5. Every protocol call the 1.0 programs can make is accounted for: described, or listed as unknown
   with what would settle it.

## Non-goals

- Peer-to-peer match traffic. It never passes through the server.
- The PC version. "Every version" means the PS3 disc 1.0 and its title updates. **[call]**
- Real PS3 hardware as a test target. Nothing should knowingly break it.
- Public internet hosting.
- New game features beyond what the Go server has.

## Anti-goals

These would make the rewrite a failure even if it runs:

- Losing a hard-won finding. The current docs hold about 18,500 lines of evidence with addresses.
- A second hand-written description of any layout.
- Presenting a guess as a fact, or a simulated pass as a live one.
- Replacing the Go server before the new one matches it.

## What exists today

- A Go server: about 28,000 lines in `services`, `gateway`, `store`, `rmc`, `prudp`, `qtypes` and the
  main program. `main.go` alone is 1,501 lines. All its tests pass.
- Two processes: `acbserver` (UDP 21030 and 21031) and `uplayserver` (HTTP 80). They share one
  SQLite file with 19 tables.
- Seven `.ksy` files, 3,673 lines, which are documentation only. The Go parsers are separate and
  hand-written.
- 124 captures in `ref/captures`, not in git.

### Measured offline on 2026-12-24

| What | Result |
|---|---|
| Captures that can be read | 122 of 124. The other two have no valid header |
| Packets | 114,537, all decoded, no bad checksum |
| Data packets re-encoded | 43,625 identical; 5,885 differ, all of them compressed ones |
| Requests re-encoded at the call layer | 7,592 of 7,592 identical |
| Different client calls seen | 32 |
| Messages that did not reassemble | 128. The 25 kinds listed were all large replies from our own server |
| Captures that name their settings archive | 55, all of them 1.0 |

The compressed packets differ because another compressor packs the same data differently. They must
be compared after unpacking.

### The executables

| Version | Program | MD5 |
|---|---|---|
| 1.0 | `EBOOT.elf`, single player | `d26ad03546e70e81793ded4887f95bcb` |
| 1.0 | `mp_scimitar_fin.elf`, multiplayer | `eef169923c5734543d2efafe15a2084b` |
| 1.05 | `scimitar_final.elf`, single player | `d50b91e46a241354e9ed77a8dc5680be` |
| 1.05 | `mp_scimitar_fin.elf`, multiplayer | `45da115c8b9f8b2a88123a15f1577143` |

All four were hashed on disk on 2026-12-24. In the 1.0 multiplayer program, 24 protocol numbers were
found where the notes say. The 15 embedded definition trees are the same in 1.0 and 1.05. Most of the
calls the server handles have no embedded definition, so this does not prove they are the same.

## Approaches considered

1. **Python, modelled on expedition. Chosen.** Classes with field descriptors are the closest fit to
   "object-oriented" and "our own protocol handler", and the docs can be generated from them. The
   cost is porting everything and handling timing with care (see "Sending").
2. **Go, modelled on betwixt.** More code carries over, and it builds to one file. Go has no classes,
   and betwixt still keeps Kaitai documents.
3. **Refactor the Go server in place.** The least risk, but not the rewrite that was asked for.

## Constraints

- Python 3.12 or newer. The development PC has 3.14.7.
- No runtime dependencies, as in expedition. Development uses pytest, mypy (strict) and ruff.
- Windows is the main platform. Docker support stays, as one container. **[call]**
- No captures, tickets, online IDs, databases or further game files enter git. The settings trees and the
  PC 1.05 archive in `runtime/assets/gamesettings` are already tracked. The trees stay, because a fresh
  clone cannot serve the game without them. The PC archive goes, since the PC version is a non-goal; the
  test that compares against it reads it from a folder named in the settings. **[call]**
- No tool-attribution footers in commits, as in expedition's `CONVENTIONS.md`. **[call]**

## Structure

The package is `acb`, in `src/acb`, run as `python -m acb`. **[call]**

| Package | Job | May use |
|---|---|---|
| `log` | Named events, and how they are written | nothing. Every package may use it |
| `wire` | Field descriptors and `Record`: little endian, variable length | nothing |
| `prudp` | Packets, checksum, encryption, connections, resending, fragments | `wire` |
| `rmc` | The call layer: `Request`, `Reply`, `CallSet`, result codes | `wire` |
| `messages` | One module per protocol, holding its message classes | `wire`, `rmc` |
| `builds` | `GameBuild`, and one module per version | `rmc`, `messages` |
| `game` | Sessions, matchmaking, invitations, presence, players. No bytes and no SQL | `builds`, `messages` |
| `services` | One class per protocol, turning messages into calls on `game` and `storage` | `rmc`, `messages`, `builds`, `game`, `storage`, `formats` |
| `storage` | The SQLite connection, schema and one repository per kind of data | nothing |
| `web` | The HTTP listener, the bootstrap reply, the Uplay API and content | `game`, `storage`, `formats` |
| `formats` | PSN ticket, settings archive and its compression, GEAR BigFile, byte-exact zlib, forge | nothing |
| `overlay` | The overlay's package: its edits and the build of the content folder | `formats` |
| `capture` | Traffic log, run folders, reader for the old `.acbcap` files | `wire`, `prudp`, `rmc` |
| `sim` | Simulated players and scenarios | everything except `services` |

`app.py` starts and stops the parts. `config.py` reads the settings. A test enforces the "may use"
column by checking imports. **[call]**

How the server logs has [a design of its own](2026-12-24-logging-design.md), made between step 3 and live
test 2. Every service of the later steps logs named events by its rules.

## The protocol handler

### Fields and messages

Unlike Uncharted 3's fixed offsets, these messages are a run of variable-length values. Fields are
therefore read in the order they are declared:

```python
class SearchSessions(Request, protocol=Protocol.GAME_SESSION, method=7):
    """Looks for sessions to join."""

    query = Nested(SessionQuery, evidence="...")


class SearchSessionsReply(Reply, to=SearchSessions):
    results = List(SessionSearchResult, evidence="...")
```

- Field types: `U8 I8 Bool U16 U32 U64 F32 F64 String Buffer QBuffer DateTime StationUrl AnyData
  Nested List Map`, plus `Bytes` of a fixed size.
- Every field needs `evidence`: an address or a capture. The class cannot be created without it. An
  address names its program and version when it is not the 1.0 multiplayer program.
- `meaning` is `confirmed`, `hypothesis` or `unknown`, as in expedition. A name taken from an outside
  source is a `hypothesis`.
- Decoding must use every byte. Leftover bytes are an error in tests. The live server logs them and
  carries on. **[call]**
- A count or length is checked against the bytes that remain before anything is allocated.
- The generated reference replaces the `.ksy` files, `proto-coverage.md` and the layout tables in
  `services.md`. A test fails if it is out of date.

### Calls and services

- A `CallSet` maps protocol and method to a `Request` class. A build owns one.
- A service marks its methods with `@handles(SearchSessions)`. The dispatcher is expedition's.
- A handler returns a `Reply` or raises `CallRefused(code)`. It never touches bytes.
- A known call without a handler, and an unknown call, are logged with their body, and the client
  gets an error reply. `0x1D` needs care: an error to method 3 stops the client, and a wrong answer to
  method 6 has hung it. All nine of its methods have a handler, and a test checks this. A refused
  sign-in is still an error, `0x80090004`, which the client shows properly.
- An unexpected exception in a handler is logged and answered with an error. It does not end the
  connection.
- Calls the server makes itself, such as `InitiateProbe`, use the same classes.

### Transport

The behaviour comes from `docs/transport.md` and the Go tests. What must hold:

- Two UDP ports, 21030 for login and 21031 for everything else, in one process.
- Connections are keyed by client address and virtual port. Both virtual ports at one address belong to
  one running game, its **endpoint**. Virtual ports 14 and 15 are not roles:
  either one can be the player.
- A SYN resets only the virtual port it names.
- Packets for a connection the server does not know, such as after a restart, are dropped and never
  acknowledged. Otherwise the client hangs forever. A DISCONNECT is still answered.
- A request is not run twice. "The same request" means the same reliable sequence number on the same
  virtual port since its last SYN. It never means the same call identifier: the notes disagree about
  whether a retry reuses those, and a client that starts over certainly does. The server acknowledges
  the repeat. If the reply was already acknowledged it does nothing more, and if the reply is still
  being sent it carries on. This is new: the Go server runs the handler again. **[call]**
- Four sequence counters: one for each pair of virtual port and reliability.
- Fragments are 963 bytes, sent 2 ms apart without waiting for acknowledgements, as the Go server does.
  The limit of 8 outstanding packets in the notes is the client's own rule for what it sends.
- What is not acknowledged after 300 ms is sent again, at most 8 packets per pass, every 100 ms, for up
  to 10 attempts.
- Only one fragmented reply is in flight per endpoint. A new one replaces what is still queued for its
  virtual port.
- The encryption key starts fresh for each packet, so its key stream is always the same. It is computed
  once and kept.

### Sending

The notes say that 2 ms between fragments works and that 6 ms failed once, for reasons that were never
proven. Measured here for 43 waits of 2 ms:

| Method | Total |
|---|---|
| `asyncio.sleep`, default Windows loop | 561 ms |
| `asyncio.sleep`, selector loop | 307 ms |
| Thread with `time.sleep` | 105 ms |
| The same thread beside a busy loop | 323 ms |

So **one sender thread per UDP port does the spacing**, and the event loop only queues packets.
Handlers must not keep the loop busy: settings archives are built at start, not on request. The first
live test must include the settings download, and the pace is a setting until that has passed.

### Login and tickets

- Key derivation, ticket layout and the CONNECT challenge follow `docs/authentication.md`.
- Both ports are now one process, so the ticket body is a random 32-byte handle to the login held in
  memory. It stays valid for 10 minutes, as now, and can be presented more than
  once, because a CONNECT is resent and the game may reconnect with the same ticket. The server no
  longer needs a sealing key on disk. **[call]**
- A CONNECT whose ticket is unknown or expired, for example after a restart, is handled as the Go server
  does. The handshake completes with the fixed fallback key. With trust `off` or `log`, the principal
  the client names is accepted. With `enforce`, the connection has no identity.
- If the ticket and the client name different principals, `enforce` uses the ticket's. The other two
  modes use the client's and log a warning.
- A ticket is only issued for the principal that logged in on that connection.
- PSN tickets are parsed and RPCN's signature is checked. `ticket_trust` stays `off`, `log` or
  `enforce`, and `off` stays the default, because the other two need RPCN's public key file. `check`
  says that anyone can log in under any name while it is off.

## Versions

`GameBuild` is a frozen dataclass holding everything that differs: its name, settings archive name,
`CallSet`, game modes and program hashes. `v1_00` is written in full. `v1_05` is
`replace(v1_00.BUILD, ...)` with only its differences, such as protocol `0x76` and its own archive.

Uncharted 3's versions can be told apart by port. These cannot: 1.0 and 1.05 use the same keys, the
same configuration identifiers and the same ports. The first sign is the settings archive the game
asks for: `C50049` for 1.0 and `C60257` for 1.05. Therefore:

- A connection starts with an **unidentified** build. Its `CallSet` is that of 1.0 plus every call
  that only exists in a later version.
- The archive name sets the build for that endpoint, until it signs in anew. It is not remembered for
  the player, who may start another version next time.
- Only the multiplayer program asks for the archive, so a single-player connection stays unidentified.
  That is harmless as long as its calls are the same in both versions, which step 1 checks.
- Search attribute `0x70` is 0 on 1.0 and 4 on 1.05. It is a cross-check, and a disagreement is logged.
- Players, accounts, units and statistics are shared by all versions, as they are now. **[call]**
- An unknown archive name is refused and logged loudly. There is no fallback to a near version.
- Players of different builds never see each other's sessions. A session made by an unidentified
  player is not listed. Today the clients' own search criteria already keep the two apart, so this only
  makes it explicit.
- If two builds ever need different layouts for one call before the build is known, that is a finding
  to bring to the owner, not something to guess around.

The single-player and multiplayer programs are separate clients of the same build. The bootstrap
identifier tells them apart. That is recorded for logs only.

Versions between 1.0 and 1.05 have no executables here. Their `GameBuild` waits until one is found.

## Storage

One SQLite file, `data/acb.sqlite`, through Python's `sqlite3`. No ORM. Expedition's connection class
and error handling are carried over. Each repository class owns its tables and returns dataclasses.
The schema has a version number (`user_version`) and numbered migrations.

| Repository | Tables | Replaces |
|---|---|---|
| `Players` | `players`, `privileges` | `accounts`, `allocator`, `privileges` |
| `Statistics` | `statistics`, `single_player_statistics` | `statistics`, `progression`, `sp_statistics` |
| `Accounts` | `accounts`, `account_links` | `ubi_accounts`, `ubi_links` |
| `Units` | `ledger`, `owned_rewards`, `done_actions` | `ubi_*`, `uplay_wallet`, `uplay_rewards`, `uplay_actions` |
| `Leaderboards` | `challenge_scores` | `leaderboard_submissions` |
| `MatchReports` | `match_reports` | `virgin_sessions` |

That is 11 tables instead of 19. **[call]** `challenge_scores` keeps every submission, not only the best,
because it is unproven that every value is a time. Presence, Uplay session tokens and login tickets live in
memory, because after a restart the game signs in again anyway. The Uplay overlay then has to be
reopened. **[call]**

`accounts` in the old file means console players, and in the new one Ubisoft accounts.

Principals must keep their values, because friends and sessions refer to them.

**Importing.** `python -m acb import-go <file>` reads the old database without changing it, writes a
new one in a single transaction and prints a count per table. It refuses to run if the new file
exists, and stops on any row it cannot place. The present file has 2 players, 2 accounts, 124
multiplayer and 72 single-player statistics.

**Passwords.** The old hashes are argon2id, which Python's standard library lacks. New ones use
`hashlib.scrypt`. Imported accounts are locked until the owner sets a password with
`python -m acb accounts set-password NAME`. No sign-in can claim a locked account. This affects two
accounts and avoids a dependency. **[call]**

## Uplay and HTTP

Uplay moves into the same process, on one listener on port 80. What it must do is in `docs/uplay.md`
and `docs/accounts.md`:

- the online configuration reply, with its exact spacing (the game scans for literal text)
- the REST API that the overlay uses. The player is known by the token that `GetUserToken` gave the
  overlay, which it sends in the header `Token` (found on 2026-12-25; before, the token was to be in the
  base URL)
- content files from `data/content`
- credential edits stay off by default

The HTTP side runs on its own thread, as in expedition, and reaches game state through the event loop.
**[call]**

**Compression is byte-exact.** The owner requires this, and the Go server already solved it in
`internal/zlibexact`: the original package was made by stock C zlib at level 6, so the same algorithm
gives the same file. Python's own `zlib` cannot be used for it, because on this PC it is `zlib-ng`, which
makes a valid but different file (2,100,592 bytes instead of 2,092,945).

`acb.formats.deflate` is therefore a port of stock zlib's compressor to plain Python, about 300 lines,
with no dependency. `zlibexact` stays the reference for it. A prototype was measured on 2026-12-24:

| Compared | Result |
|---|---|
| The 18 hashes in `zlibexact_test.go` | 18 identical |
| `package-original/Main.pkz.cpf`, unpacked and packed again | identical, sha1 `8414b692172d214638f382cae2429a60e60eef51`, 2.2 s |
| The package served today | identical, sha1 `64af7d6ced19e70001e86c4f960987f5c6d1eb75`, 2.2 s |
| 103 other inputs at levels 1 to 9, against `zlibexact` | 927 of 927 identical |

The package tools must reproduce both package files by hash. Unpacking uses Python's `zlib`, because
unpacking has only one correct result. So do transport packets: the game only unpacks those.

## Settings

`acb.toml`, described by `acb.example.toml`, replaces about 40 environment variables. Unknown settings
are an error.

- `[server]`: address, listen, ports, data folder, runs folder, ticket trust
- `[logging]`: levels of the console and the file, for each area, and how much is kept
- `[rpcs3]`: `peer_port_remap`, off by default as now
- `[game]`: starting XP, sign-up units, granted privileges, cross-mode matchmaking
- `[project_legacy]`: the Facebook link values
- `[uplay]`: credential edits

Not carried over, because they were probes for research: fake sessions, the Uplay probe, upstream
fetching, page substitution and variable patching. **[call]**

Commands: `serve`, `check`, `simulate`, `logs`, `decode`, `docs`, `accounts`, `grant`, `import-go`.

## Protocol research

The audit comes first, because the message classes are its result.

1. **List every call.** For both 1.0 programs, find each protocol that is registered and each method
   it can send. Compare with the captures, the server logs and the Go handlers. `0x72` is known not to
   be registered the usual way, so a scan of registrations alone is not complete.
2. **Describe each call.** Order of trust: the game program, then captures, then embedded definitions
   for that build, then outside sources as hypotheses only. Port the evidence that exists before
   looking for more.
3. **Close the known gaps** in section 2.1 of `proto-open-questions.md`. Those are calls the Go
   server answers but no `.ksy` file describes, among them eight `GameSession` calls and the NAT calls.
4. **Compare with 1.05** for every call that has no embedded definition.
5. **List what needs a live test**, each with the exact steps and what to look for.

Calls seen in the captures have real bytes to test against. Calls not in them include invitations,
single-player leaderboards, Project Legacy and most of `0x1D`. The logs in `runtime/logs` hold request
bodies for some.

Analysis scripts go in `research/tools`, starting from expedition's. Facts from other games are never
evidence here.

## Testing

| Level | What it proves |
|---|---|
| Unit | Codecs, session rules, repositories |
| Byte-exact | zlib output and rebuilt packages match the reference hashes |
| Replay | Every captured request decodes with nothing left over and re-encodes to the same bytes |
| Reply comparison | For the same request and state, the new reply equals the Go reply, or the difference is written down with its reason |
| Simulator | Two players log in, download settings, host, search, join, update, migrate, leave, vanish. Also run with lost, repeated and reordered packets |
| Live | What only the game can show |

The captures hold real tickets, so they stay out of git. The replay test reads them from a folder
named in the settings, and is skipped with a message when it is missing. A small set of fixtures with
invented names and no tickets goes in git, so a fresh clone still tests every captured call.

A pass by the simulator is written as "simulated", never as "works".

## Repository and documents

- Work happens on a `python-rewrite` branch in this repository, so history and evidence stay together.
  The Go code stays in place until the cutover. **[call]**
- `CONVENTIONS.md` is adapted from expedition's.
- Existing docs are sorted, not dropped. Layouts move into classes, dated findings into
  `research/notes`, and guides are rewritten against the new server. A checklist records where each
  file under `docs` went.
- `protos` is deleted once every type in it has a class.
- At the cutover, one commit removes the Go code, after a tag `go-final`.

## Order of work

Each step gets its own plan and ends in something that can be checked.

| Step | Delivers | Done when |
|---|---|---|
| 1. Protocol audit and `wire` | Call list, field types, message classes for all captured calls, generated reference, byte-exact zlib | Every readable captured request replays; each uncaptured call is described or listed as open |
| 2. Transport and login | `prudp`, `rmc`, tickets, bootstrap, settings archive, logs, `serve`, and an answer to every call the game makes on its way to the menu | A simulated player reaches the secure port and downloads the archive under packet loss. **Live test 1:** the real game reaches the multiplayer menu |
| 3. Lobby and matchmaking | `game`, sessions, NAT introduction, contacts, invitations, reaping | The two-player scenario passes. **Live test 2:** two consoles share a match |
| 4. Players and progress | Storage, accounts, statistics, leaderboards, news, privileges, Project Legacy, importer | Your database imports with matching counts. **Live test 3:** sign-in and progress survive a restart |
| 5. Uplay | REST API, content, rewards, package tools | **Live test 4:** the overlay opens and spends units |
| 6. Cutover | Guides, Docker, live numbers (players, sessions, errors, response times), removal of the Go code | The live numbers can be read while the server runs. The owner agrees that nothing is missing |
| 7. Version 1.05 | `v1_05`, its archive, keeping versions apart | **Live test 5:** a full 1.05 session |

The calls on the way to the menu are `GetAccount`, the settings download, `SetLocaleCode`, the news calls,
`ReadPlayerStats`, `GetPrivileges`, `LookupSceNpIds`, `GetRewards` and `GetTagConfiguration`. Step 2
answers them for one made-up kind of player: no linked account, no rewards, and starting statistics that
are not all zero, because zeros made the client load the lobby again and again. Step 4 replaces those
answers with real data. Until then storage uses the same repositories on a `:memory:` database.

Step 6 also has to do what the review of step 5 left open:

- **Limit the simultaneous HTTP requests, before the server is public:** in all and for each address, both
  together. Each request has a thread and may hold a whole file for minutes. A limit in all alone would let
  one client lock everybody out.
- Answer 503 with a body when the hash of a password fails with a `MemoryError`. Now it is a 500 without one,
  which shows the player nothing.
- Give `overlay.credentials_changed` a limit for each account, so that one player cannot hide the change of
  another.
- Move the limits and the `_log_*` functions out of `web/overlay_api.py` into a module of their own.
- Run `test_content.py` and `test_listener.py` on Linux, with file links and the tight test of a slow reader.

Live test 2 with two consoles needs the RPCS3 patch in `patches` for a ranked lobby, because the game
itself asks for six players.

## Known risks

- **Pacing in Python.** Covered under "Sending". If a live settings download fails, look there first.
- **Hidden differences between 1.0 and 1.05** in calls with no embedded definition. Step 1 looks for
  them; only step 7 proves it.
- **Behaviour that lives only in Go comments.** Each Go file is read in full when its replacement is
  written, and its reasons move to evidence or notes.
- **Join Friends shows UNREACHABLE.** Known, decided in the client, and not something this rewrite
  fixes.

## Left to the builder

Names of modules and private classes, how the test fixtures are made, log wording, the exact SQL, and
how work is split into commits.
