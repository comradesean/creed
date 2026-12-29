# The Creed Reborn: documentation

Everything needed to rebuild this server for the multiplayer of Assassin's Creed Brotherhood from scratch, without
reading the code. To play or to host, begin with the [README](../README.md).

The target is the PlayStation 3 release, `BLUS30537`, game versions 1.0 and 1.05, running under RPCS3. The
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
| [`play-now-lifecycle.md`](play-now-lifecycle.md) | PLAY NOW end to end: every decision from the menu press to a shared lobby, with the wire formats, the archive values that govern it and the observed timings. Self-contained |
| [`matchmaking.md`](matchmaking.md) | What the *client* does around `SearchSessions`: how it picks a mode, how it widens a search that finds nothing, and what it does with a session that comes back |
| [`leaderboards.md`](leaderboards.md) | PROGRESSION → RANKED LEADERBOARDS: the three `HermesPlayerStats` reads behind it, their request and reply layouts, what this server serves, and what is still unknown |
| [`templar-grades.md`](templar-grades.md) | The weekly grades of version 1.05: what the game does, what players reported, our own rules, and what is not known |
| [`development.md`](development.md) | For work on the server: the tests, the layout of the code, the tools |
| [`adding-a-handler.md`](adding-a-handler.md) | Turning a documented protocol above into a working handler in this server |
| [`uplay.md`](uplay.md) | The rewards economy: the browser overlay's REST API and the game's RMC view of it |
| [`uplay-package.md`](uplay-package.md) | How to make the files that the overlay downloads, and every edit made to its package |
| [`accounts.md`](accounts.md) | Registration, password storage, the unit ledger progress hangs off, and how a player is identified: the Uplay session token, the RPCN ticket signature, and what each of them does and does not prove |
| [`running.md`](running.md) | For the owner of the server on Windows: set it up, open its ports, start and stop it, see how it is doing, back it up, update it, and what no limit can prevent |
| [`commands.md`](commands.md) | Every command of `python -m acb`, with the guide to each |
| [`players-and-accounts.md`](players-and-accounts.md) | For the owner of the server: list the players, set a password, release a PSN account, give extras, units and rewards, and move everybody over from the Go server |
| [`game-data.md`](game-data.md) | The settings archive: container, compression, XML, and the class schema |
| [`facebook.md`](facebook.md) | The Project Legacy link: what protocol `0x79` must return, what each value grants, and why title update 01.01 is what makes it reachable |
| [`binaries.md`](binaries.md) | Constants, file offsets and tables recovered from the game executables |
| [`client-patches.md`](client-patches.md) | The one thing the server cannot do from the server: RPCS3 runtime patches, why each is needed, and how each address was found |
| [`field-semantics.md`](field-semantics.md) | What individual fields *mean*, with the address of the code that reads each |
| [`protocol/reference.md`](protocol/reference.md) | Every call of game version 1.0, and at the end the one that 1.05 adds, with its fields, types, meaning and evidence. Generated from the classes in `src/acb/` |
| [`proto-open-questions.md`](proto-open-questions.md) | Historical: the open list as of 2026-08-25. What is open now is in [`../research/notes/open-questions.md`](../research/notes/open-questions.md) |
| [`../research/notes/go-parity.md`](../research/notes/go-parity.md) | The Go server and the Python server, feature by feature |
| [`implementation-notes.md`](implementation-notes.md) | Mistakes that cost time, and what the symptoms looked like |
| [`capture.md`](capture.md) | Recording what a real client sends, and reading it |
| [`logging.md`](logging.md) | What the server logs: the settings, what is deleted, and every event by name |
| [`findings-log.md`](findings-log.md) | How each of the above was established, in the order it was found |
| [`methodology.md`](methodology.md) | The sources and techniques themselves, as recipes to repeat on a new question, build or title |

The overlay is a second program with its own state, and four documents map it. They are reference
rather than reading order — reach for them when a question is about what the *client* does:

| Document | Contents |
|---|---|
| [`auth-model.md`](auth-model.md) | The five state bytes the overlay's boot hangs off, which assertions send it to the link app, and what is fatal. Its addresses are runtime addresses in `UPlayBrowser.ppu.elf`, not `EBOOT.elf` |
| [`mainfeu-map.md`](mainfeu-map.md) | Every command, page and service call in the downloaded package's `Main.feu` |
| [`discfeu-map.md`](discfeu-map.md) | The four Flash pages that ship on the disc, including the link app that registration and sign-in run in |
| [`uplay-live-read.md`](uplay-live-read.md) | Reading the overlay's boot state at runtime, when static analysis has run out |

> **The built overlay package is not in this repository,** and `runtime/assets/uplay/content/` is ignored by git, because
> those files are Ubisoft's. `python -m acb overlay build` makes the package from the original files:
> [uplay-package.md](uplay-package.md#making-the-folder).

Machine-readable companions:

- [`protocol/reference.md`](protocol/reference.md) — the calls and their layouts, from `python -m acb docs`
- [`ddl/`](ddl) — RMC method signatures extracted from the game binaries
- [`client-schema.txt`](client-schema.txt) — the client's reflection table: 44 classes, every member
- [`client-gamebricks.txt`](client-gamebricks.txt) — the 84 game bricks this build knows

## Conventions

**Every field must answer "what is this for?"** That is the point of all of this — the message
classes, the opcode maps, the addresses — and none of it is the goal in itself. An address proves a
field is consumed; it does not say what the field means, and the two have been confused here before.

A field's purpose has to be explicable as one of three things:

- **game logic** — it changes what happens in the game: a rule, a tuning value, a capacity, a filter
- **notification** — it tells one side that something occurred, or lets it find out
- **authentication** — it establishes or carries identity, permission or session state

If a field cannot be placed in one of those, it is not understood yet, and the honest entry says so.
"The client reads this at `0x1234` and nothing acts on the result" is a complete and useful finding.
"Read at `0x1234`" on its own is not: it describes the evidence and leaves the reader no wiser about
the field.

Write the purpose in plain language, for someone who has not read the disassembly. "The player this
row of statistics belongs to, which the client hands back to us to look up their network name" says
the same thing as "container principal, read at `0x13d4c70`" and is worth having. Keep the address —
it is what makes the claim checkable — but it is the citation, not the explanation.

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

What was tried with the real game and the Python server, in RPCS3 on Windows:

| What | 1.0 | 1.05 |
|---|---|---|
| Sign in and reach the multiplayer menu | [Works](../research/notes/live-test-1.md#results) | [Works](../research/notes/live-test-5.md#results) |
| Progress is kept | [Works](../research/notes/live-test-3.md#results), also over a restart of the server | [Works](../research/notes/live-test-5.md#results), shared with 1.0 |
| Leaderboards | [Work](../research/notes/live-test-3.md#results) | [Work](../research/notes/live-test-5.md#results), as far as they were opened |
| Weekly templar grades | Not in this version | [Work](../research/notes/live-test-5.md#results), made from invented match results |
| Uplay overlay: open it, buy a reward, edit the profile, make an account | [Works](../research/notes/live-test-4.md#results) | Not tested |
| Sign in to a Ubisoft account that is there | Not tested | [Works](../research/notes/live-test-4.md#results) |
| Play Now | Not tested | [Works](../research/notes/live-test-2.md#results): two waiting players meet |
| A match between two consoles | Not tested | [Works](../research/notes/live-test-2.md#results), also when the host leaves |
| A private match | Not tested | [Works by invitation](../research/notes/live-test-2.md#results). Join Friends showed `UNREACHABLE` |
| Strict mode | Reaches the menu | [Works](../research/notes/live-test-3.md#results), with a match |

Also not tested with this server: more than two players in a match, a real PS3, releases other than `BLUS30537`, players
connecting over the internet, and running it on [Linux or in Docker](../TODO/linux-and-docker/README.md). The matches used
the RPCS3 patch that lowers the lobby to two players ([client patches](client-patches.md)).

After going back from 1.05 to 1.0, the game offered the tutorial again. Experience was not affected.

**This section tells what was shown with the real game, and nearly all of that was with the Go server** that
the Python server in `src/acb` replaces. That one answers the same calls. With it the real game has been to the
multiplayer menu ([live test 1](../research/notes/live-test-1.md)), kept its progress over a restart, drew the ranked
boards ([live test 3](../research/notes/live-test-3.md), parts 1 to 3) and used the Uplay overlay
([live test 4](../research/notes/live-test-4.md), all but part 5). **All of that
was version 1.0.** Version 1.05 was tried on 2026-12-27 ([live test 5](../research/notes/live-test-5.md#results)): it
reached the menu with the experience of 1.0, drew a ranked board, the templar grades and their boards (made from
invented results), and Play Now opened a lobby. **On 2026-12-29 two consoles with 1.05 played whole matches** ([live test 2](../research/notes/live-test-2.md#results)): the
results and the experience were stored, and the other player took over when the host left. With 1.0 matches were only tried
with simulated players and recorded calls. Where the two servers differ, the paragraph says so.

**A player can register an account, sign in, log in, host a session, play, leave and log out.** That
path works end to end with the Go server.

Working: bootstrap, transport with reliable delivery, authentication, the secure handover, station
registration, the settings archive, network identity lookup, and the lobby services. Sessions can be
created, joined by their host, updated and abandoned.

**The leaderboards work.** PROGRESSION's boards draw in both menus, under both the WORLDWIDE and
FRIENDS filters, including the ME jump, ranked from the statistics players actually submit. That was with
the Go server. With the Python server version 1.0 drew the ranked ones on 2026-12-26. The
templar grade pyramid of 1.05 beside them makes no call of its own, but it needs the grades that the server sends with
the other statistics. The Python server makes them each week, and the real 1.05 showed them on 2026-12-27:
[templar-grades.md](templar-grades.md). For the boards see
[leaderboards.md](leaderboards.md), which is worth reading before touching that code: the client
validates nothing it is sent and stops dead rather than complaining when an assumption fails.

**Accounts are real.** A player registers on the console, the server stores a hash of the password
(scrypt in the Python server, argon2id in the Go server), later sign-ins verify against it, and a wrong one is
refused with the message the screen has for it.
Everything earned hangs off the account rather than the console, so it survives a change of console
login. See [accounts.md](accounts.md).

**The Uplay overlay works** with the Go server. With the Python server the real overlay opened and showed its menu
on 2026-12-25. Its text is clean once [two settings of RPCS3](uplay.md#garbled-text-in-rpcs3) are on. On 2026-12-26 it
also bought a reward, which the game then had, saved the profile and made an account.
With the Go server the real overlay has used the store, the unit ledger and its history, the profile and account
pages, the notification settings, the account strip. The package it runs is rebuilt from the 2024
sunset build with the pieces that repackaging deleted put back; see
[uplay-package.md](uplay-package.md).

**The Project Legacy link works**, with title update 01.01 installed — which is what makes the menu
entry appear at all. Both servers answer protocol `0x79`. With the Go server the Venetian and Medici capes are granted
through the game's own code path rather than by editing a save. See [facebook.md](facebook.md).

The settings archives are authored here rather than borrowed: the server builds them at its start from the source trees
of versions 1.0 and 01.05 under [`../runtime/assets/gamesettings/`](../runtime/assets/gamesettings), and compresses them
with the game's own codec. The whole format round-trips byte for byte against the PC 1.05 archive in the same folder.
See [game-data.md](game-data.md).

**Finding somebody else's session works**: `SearchSessions`, `GetSession`, `SendInvitation`,
`GetInvitationsReceived` and `AcceptInvitation` are all implemented (see
[services.md](services.md)'s GameSession section for what each answers and how matching is decided).
Note that the in-game Invite button uses none of them: it sends a PlayStation-system invite through
`sceNpBasicSendMessageGui`, entirely outside this server (established 2026-08-23 — see services.md's
"The in-game Invite button never reaches this server"), so making that invite actionable on the
recipient's side is RPCS3/RPCN's job, not this project's.

`NATTraversalRelay` now introduces two peers too (see [services.md](services.md)'s NATTraversalRelay
section) -- this is what was actually behind the stuck matchmaking, confirmed against a live capture
rather than only inferred from the binary, and a public two-player match has since been joined and
played to completion, as the Go server's log of 2026-08-23 shows (10:04:33 to 10:15:38).
`ContactsExtensions.RetrieveGameSessionFromContact` correctly reports a contact's session once
they're in one. The Go server at first only recorded a client's push route off virtual port 15, treating 14 as
telemetry, when in fact the game's substream lands on either number depending on the boot; a player
whose game came up on 14 could never be introduced to. Fixed; see services.md's NATTraversalRelay
section.

**Joining a friend's private match worked once with the Go server,** on 2026-08-24: the friend's client fetched the
private session with `GetSession`, was introduced to the host, and the host added it to the session. The attempts of
the day before had stopped before the first of these calls, with the friend shown as `UNREACHABLE` under Join Friends.
That label is chosen in the game from two contact fields that nothing this server sends can set. It is not known what
made the difference. **With the Python server it works by invitation:** on 2026-12-29 Join Friends showed `UNREACHABLE`
again, and an accepted invitation led to `GetSession` and into the lobby. See services.md's "Join Friends shows UNREACHABLE"
section.

**The introduction works and the probes arrive; the port they are addressed to is wrong, and that is
now corrected.** RPCS3 reserves UDP 3658 -- Quazal's default -- for its own PlayStation Network
peer-to-peer emulation before the game starts, so the game's transport socket is bound on host port
3659 while the game itself still publishes 3658. Every peer probe therefore landed in the emulator's
socket and was discarded, which RPCS3 logs as `Received a P2P packet with no bound target(dst_vport
= 20817)` -- `0x5151`, a PRUDP NAT-stream header. The server can rewrite `port=3658` to `port=3659` in
every address it republishes from one player to another, and nothing else in the URL -- but only when
asked, with `peer_port_remap = true` under `[rpcs3]` in `acb.toml`. It defaults **off**, because applying
this correction against real hardware, where the client's claim is already right, actively breaks a
peer that was reachable rather than doing nothing. This is an emulator workaround, not a protocol
fact. With it on, a public two-player match has been joined and played to completion (the 2026-08-23
09:55 session cited under Status above). See
[services.md](services.md)'s NATTraversalRelay section for the log lines that establish each step.

**FIND MATCH holding one game mode for its whole search, requiring you to back out and re-enter to
change it, is shipped behaviour, not a protocol gap.** Read directly out of `mp_scimitar_fin.elf`'s
matchmaking query builder: `AttrGameMode` is re-read fresh on every `SearchSessions` call rather than
cached, but nothing in the search loop or its "still searching" gate ever writes a new value into the
field it reads from, and no rotation table or "any mode" concept exists anywhere in the traced code.
Two players who each select a different mode will search forever without converging, which is
the exact match on the mode and the type of the session working as intended, not a
bug in either. The setting `game.cross_mode_matchmaking` lets PLAY NOW find other modes
([play-now-lifecycle.md](play-now-lifecycle.md)); it was not tried with the game. See findings-log.md's "FIND MATCH holds one game mode for the life of the search"
section for the addresses.

**A ranked lobby will not start a match below six players, and that number is the client's own.** It
is not a session attribute and no reply changes it, so testing with two consoles needs an RPCS3
runtime patch; there is one in [`../patches/`](../patches), derived in
[`client-patches.md`](client-patches.md). Matches with two players started with it on 2026-12-29.

Host migration is answered: `GameSession.MigrateSession` hands a live session to a surviving player
rather than letting it die with its host. The request shape is established from three captured calls;
whether the client reads the reply is not — see [services.md](services.md)'s MigrateSession section.
On 2026-12-29 real consoles took over lobbies and a match with it.

Not started: the peer-to-peer gameplay traffic, which never passes through the server.

Known rough edges, each with its reason recorded rather than left to be rediscovered:

- Restarting the server under a running game leaves the console on a session it cannot use until it
  reconnects by itself. It looks like a protocol failure and is not.
- Run behind Docker's published-port NAT, the server observes every client arriving from the bridge
  gateway (`172.18.0.1:<ephemeral>`, as the Go server's log showed), so the "address we actually saw you on" that `Secure.RegisterEx`
  reports back is useless to a peer. It does no harm today only because `GameSession.RegisterURLs`
  replaces a session's address list with the client's own, and both test players share a LAN. Two
  players on different networks would need this fixed. See [services.md](services.md)'s
  NATTraversalRelay section.
- Three of the Project Legacy reward fields index tables in the game's own data that nobody has read,
  so they cannot be aimed yet. The capes and the florins do not depend on them.
- The account strip's name is the console's, not the Uplay account's. That is the client's own
  behaviour on PS3 — `<UserName>` is read on the PC branch only — and no reply changes it.
