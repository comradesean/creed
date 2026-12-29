# Authentication

The client authenticates on one UDP port and then does everything else on another. To the client the two are
different servers. Here one program serves both.

## The sequence

```
port 21030   SYN, CONNECT (no payload)
             Authentication.Login          on both virtual ports
             Authentication.RequestTicket
port 21031   SYN, CONNECT (with challenge)
             Secure.RegisterEx
             ... every other service
```

The player connection logs in with the player's own name. The telemetry connection, virtual port 14,
logs in as `Tracking`. Both use method 1, `Login`.

Note that the PC reference reserves `Login` for telemetry and has real players use `LoginEx`. The
PS3 build does not follow that, at least not for the first call. Implement both.

## Key derivation

Quazal derives a principal's key from a **placeholder password**, never from a real credential, so
the key depends only on the principal identifier:

```
key = MD5 applied (65000 + pid % 1024) times to the password bytes
```

The first application hashes the password itself; each subsequent one hashes the previous digest.

| Password | Used by |
|---|---|
| `PS3NPDummyPwd` | PlayStation 3 |
| `UbiDummyPwd` | PC |
| `JaDe!` | the `Tracking` pseudo-user |

All three literals are present in the PS3 binaries. `Tracking` / `JaDe!` is byte-identical to the PC
build, confirming a shared lineage.

Note that principals 1024 apart share an iteration count, so the count is not the only thing
distinguishing their keys.

## Ticket format

```
plaintext = session key (16 bytes)
          || u32 target server principal
          || u32 body length || body
sealed    = RC4(derived key, plaintext)
ticket    = sealed || HMAC-MD5(derived key, sealed)
```

The client decrypts the envelope with its own derived key, takes the session key, and forwards the
**body** untouched to the server it is being introduced to.

That body is the important part. Quazal servers in the wild put a captured constant there because the
client never inspects it. **It has to lead the secure port to the session key**, or the handover does not
work. This server puts 32 random bytes there and keeps the login that they stand for in memory, for 10
minutes (`src/acb/prudp/tickets.py`). So a ticket ends with the server. The body can be used more than
once, as a CONNECT is sent again and the game may connect anew with the ticket it has.

Two ports that share no memory need another way: the Go server was made for that, and carried the session key inside
the body, sealed under a secret that only the server knew, with the principal and an expiry.

Getting this wrong is easy to diagnose: the CONNECT challenge decrypts to nonsense and the client
disconnects immediately.

## The login response

```
u32     result code, 0x00010001
u32     the caller's principal identifier
buffer  the ticket
                                         -- RVConnectionData, decoded at 0x141d3c4:
string    station URL of the secure server
u32       count of special protocols, zero -- a list of single BYTES, not of words
string    special protocol URL, empty
string  return message, empty
```

`src/acb/messages/authentication.py` has the classes.

Five fields, and the decoder reads exactly three inside `RVConnectionData` before returning, so
there is no fourth hiding in it. The special-protocol list is `list<byte>`: a count followed by one
byte each, which matters only if it is ever non-empty.

The last field was previously described as a server build string the client does not require. It
does require it — it just does not care what is in it. Every path consumes it off the wire, and when
the caller supplies nowhere to put it, `0x1ae783c` still builds a temporary string, reads into it and
destroys it. Nothing in the login job ever dereferences the result. **The field must be present; its
contents are ignored.**

The client reserves 1024 bytes for the ticket buffer before reading it (`0x13f146c`). Ours are far
smaller, so this is headroom rather than a constraint, but it is the one size the client picks in
advance on this path.

The station URL is the entire point of the response — it is how the client discovers the secure
server:

```
prudps:/address=<addr>;port=21031;CID=1;PID=4096;sid=1;stream=3;type=2
```

`RequestTicket(u32 source, u32 target)` returns a result code and a ticket for the target principal,
built the same way.

**The source principal is not the caller's to choose.** A ticket is issued only for the principal
that logged in on the connection asking, and a connection that never logged in is refused outright --
there is nothing there to check a claim against. This matters at the far end: the secure port
compares the principal sealed in that ticket against the one the client claims in its CONNECT, and
that comparison is only worth making because the sealed half is something this server established.
What the server does when the two differ depends on `server.ticket_trust`: with `enforce` it believes the ticket, and a
claim without a ticket of ours identifies nobody. With `off` and `log` it believes the claim and logs
`connection.ticket_of_another` or `connection.ticket_unknown`.

## Identity

**Some of it can be verified, and the rest cannot.**

A **PlayStation Network ticket from RPCN** is signed, and the server checks the signature unless
`server.ticket_trust` is `off` (`log` is its default) -- see [PlayStation Network tickets](#playstation-network-tickets)
below. That makes the numeric account identifier in it evidence rather than a claim.

**`Login` is still a name and nothing else.** It has no credential to check and cannot acquire one:
the client sends a name, and the principal is minted from it. What closes the gap, with `enforce`, is that a
registration ticket must then name the account that principal is already bound to, so an impostor
who logs in under another player's name is refused when their own genuine ticket names somebody else.
A player is bound only by a ticket with a valid signature that names the player, see
[Strict mode](#strict-mode).

Principal identifiers must be **stable across reconnects**, or a player's friends list and session
membership break every time they log in. Deriving them from a hash of the name avoids needing
persistence, at the cost of a collision merging two players; a stored mapping is the correct fix, and is what
the server has (`players` in the database, from 65536 on).

The PlayStation Network ticket carries a **numeric account identifier** that never changes, unlike
the online name. That is the right key for an account, it is kept with its issuer
(`players.psn_issuer` and `psn_account`), and it is what a principal is held to.

## PlayStation Network tickets

The client presents one to `Secure.RegisterEx`. Two formats nest.

The outer wrapper is Quazal's `SonyNPTicket`, little endian:

```
u32  structure size, covering everything after this field
u32  ticket size
u16  buffer length
...  the ticket
```

`ticket size` and `buffer length` are not the same field duplicated: the client's own embedded DDL
tree for `SonyNPTicket` (`Client/SonyNP/SonyNPTicketDDL.cpp`, present in both `EBOOT.elf` and
`mp_scimitar_fin.elf`; `docs/ddl/EBOOT.ddl.md`:826-833, `docs/ddl/mp_scimitar_fin.ddl.md`:577-584)
declares exactly two fields — `uint32 m_uiTicketSize`, then `qBuffer m_oBuffer` — so `ticket size` is
the DDL-declared field and `buffer length` is `qBuffer`'s own wire-length prefix on the bytes that
follow it. The same tree also settles what the client does with the ticket body: `m_oBuffer` is a
plain `qBuffer`, not a further DDL type, so the client has **no reflection-based reader for the TLV
body at all** — it hands the whole ticket to `Secure.RegisterEx` as opaque bytes and never decodes
its own fields. That is a checked negative finding, not an unsearched one: neither binary contains a
comparison against the ticket's section markers (`0x3000`/`0x3002`) or any other per-field parsing of
this ticket. A purpose for an individual body field (serial, issuer, issued-at, region, domain,
service ID) would have to come from Sony's own NP ticket documentation, outside this project's
sources, or from a live capture correlating a field's value with an observed server-side effect —
not from further reading of this game's binary, which structurally cannot answer the question.

The ticket is Sony's format, **big endian**:

```
u32  version, 0x21010000 for the 2.1 format this title uses
u32  body length
...  tag-length-value entries
```

Each entry is a 16-bit type, a 16-bit length, then data. Types `0x3000` and `0x3002` are sections
containing further entries; the rest are leaves.

| Type | Meaning |
|---|---|
| 0x0000 | empty |
| 0x0001 | 32-bit value |
| 0x0002 | 64-bit value |
| 0x0004 | string, NUL padded |
| 0x0007 | timestamp, milliseconds |
| 0x0008 | binary |

The body section's entries are **positional**, so their order is the specification:

```
0  serial            5  online identifier, the visible name
1  issuer            6  region, for example "br"
2  issued at         7  domain, for example "un"
3  expires at        8  service identifier, UP0001-BLUS30537_00
4  account identifier 9 status, zero when healthy
```

### What RPCN's own ticket issuer shows

RPCN (`github.com/RipleyTom/rpcn`) is RPCS3's own PSN emulation server. It has to mint a real
`SceNpTicket` for any PS3/PS4/Vita title to log in under RPCS3, so its issuer,
`src/server/client/ticket.rs`, is an outside, independent implementation of this exact ticket
format — not this game's binary, and not a capture of it, but a real second source. Its version tag
(`0x21010000`) and its type-tag mapping for each field kind both match this file's table above
exactly, which confirms it is building the same 2.1 shape this title uses. Commit
`f45612b43cc53081d79ded169f53c272b8ac976e` ("RPCN 1.3", 2024-07-31):
<https://github.com/RipleyTom/rpcn/blob/f45612b43cc53081d79ded169f53c272b8ac976e/src/server/client/ticket.rs>

Per this project's convention for evidence from outside this game (see `docs/README.md`
"Conventions"), what follows raises these fields to **believed to be understood**, not to fully
understood — that tier stays reserved for this game's own binary or a capture of it, neither of
which decodes this body (see above).

- **Field 0, serial**: an incrementing per-ticket counter, formatted as a decimal string and
  padded to a fixed width (`ticket.rs:119-122`). RPCN's own comment says it used to hardcode a
  fixed value here "but some games actually check this value (Tony Hawk: SHRED)"
  (`ticket.rs:124-125`) — confirmation that a real client can check this field, though nothing
  shows this title's client is one of them.
- **Field 1, issuer identifier**: this refutes a guess this document previously carried. It is a
  numeric network-environment selector, not a textual issuer name: RPCN writes `0x100` for "the
  release network," with `8` and `1` believed to be the test and dev networks (`ticket.rs:124-126`).
  Who signed the ticket is told in its *footer*, a separate field, not here.
- **Field 2, issued at**: confirmed as an issuance timestamp. RPCN computes it as the current time
  minus 60000ms (`ticket.rs:127`), with no comment explaining the offset.
- **Field 6, region**: RPCN hardcodes the literal bytes `"br"` (`ticket.rs:143`; its own comment
  reads "region (yes you're going to brazil)") — confirmation of both the field's role and the
  example value already documented here, though RPCN's own value is an arbitrary placeholder, not
  a real per-account geographic lookup.
- **Field 7, domain**: RPCN hardcodes `"un"` (`ticket.rs:144`) with no comment beyond the field
  name "domain" — the same non-explanation this document already had. This corroborates the shape
  and the example value but adds no semantic content, so it stays completely unknown.
- **Field 8, service ID**: RPCN takes a per-title service ID string as a constructor argument and
  pads it into this position (`ticket.rs:133-134,145`), confirming it is exactly the kind of value
  the example here already showed — a title/service scoping string supplied by the caller, not
  something fixed by the ticket format itself.

Fields 3, 4, 5 and 9 (expires at, account identifier, online ID, status) were already fully
understood from this title's own evidence; RPCN's issuer matches all four exactly (a
fifteen-minute expiry window, the raw account id and online-ID string, and status always zero)
without adding anything new.

RPCN's issuer also appends an optional binary "cookie" field after status when its caller
supplies one, then always two empty trailer fields, before the footer (`ticket.rs:149-154`).
Nothing suggests this title's client ever supplies a cookie, but a captured ticket with more than
ten body fields would be this, not a parsing error.

The footer is corroborated in more detail than before: without a signing key configured, RPCN's
issuer sends four zero bytes where the issuer name goes and a block of zero bytes for the
signature (`ticket.rs:78-79`); only when a signing key is configured does it write the literal
ASCII `"RPCN"` (`ticket.rs:114`) named just below.

The footer section holds the issuer name and the signature. Validity is a fifteen minute window.

**The signature of RPCN can be verified, and this server does it** with `log` and `enforce`. It is ECDSA on
**secp224k1**, over the ticket's body section including its four-byte section header, with the public half published
as `ticket_public.pem` in RPCN's own repository. The digest is **SHA-224**, measured against a real captured ticket
rather than documented anywhere: every candidate was tried and only that one verified. It is a choice of each RPCN
instance, so a ticket of a private one that signs with SHA-256 reads as invalid, and the log cannot tell it from a
forgery.

So an RPCN ticket is a name RPCN vouched for rather than a name the client asserts, and forging one
means having RPCN's private key. A verified ticket is still
**replayable** inside its fifteen minute window by anyone who observes it, because verification says
the ticket is genuine and nothing about who is presenting it.

### Sony's signature

This document said that Sony's key is unobtainable and that its issuer is called `np`. Both were wrong.
Other revival projects check Sony's tickets. What they found:

| What | Value |
|---|---|
| Signature | ECDSA on **secp192r1** with **SHA-1**, in DER. Its field is expected to have 56 bytes, the longest that such a signature can be; what follows a shorter one in it is ignored |
| What it covers | The whole ticket up to the signature, and not only the body as with RPCN |
| Issuer in the footer | The number of a key in four bytes that are no text, such as `719f1d4a` for LittleBigPlanet |
| Keys | Each game or series has its own. Sony publishes none, but the public key can be computed from genuine tickets: one gives two candidates, and a second decides |

Sources: Project Lighthouse's
[ticket notes](https://github.com/LBPUnion/ProjectLighthouse/blob/main/Documentation/Tickets.md),
[PubKeyFinder](https://github.com/Slendy/PubKeyFinder) and
[NPTicket](https://github.com/LittleBigRefresh/NPTicket).

**For this game that is expected, not shown.** No project we found publishes its key, and we have no
ticket of Sony's for it. The command below computes the key as soon as there are two.

The server looks for Sony's keys in the folder `psn_keys` in that of `server.data`, when it starts: one
file `<issuer>.pem` for each, with the issuer in lower-case hex as above. An issuer has exactly one such
name. Only if its bytes are letters and digits that do not read as hex, as in `RPCN`, it is that text
instead. A key file there that cannot be used stops the start, also one whose name no ticket could have,
such as `719F1D4A.pem` or `719f1d4a.PEM`.

#### Finding the key for this game

`.venv\Scripts\python.exe -m acb psn-key` computes it from two recorded tickets. It is a public key: it can check
tickets, not make them. **This needs the real game** and has only been tried with invented tickets and keys:

1. You need a real PS3 that is signed in to Sony's PSN and plays on your server. RPCS3 will not do: its
   tickets are RPCN's. Let nobody else play meanwhile. The server will later believe whoever made these
   tickets, and somebody else could register with two that they signed themselves.
2. Set `traffic_log = true` under `[server]` in `acb.toml` and restart the server.
3. Start the game, open multiplayer up to its menu, and quit the game. Then do it once more: one ticket gives
   two candidates, and only a second, different one tells which is the key. It does not matter if the server
   refuses the player, as `enforce` does without the key: the ticket is recorded all the same.
4. Give the command the recording, or several if the server was restarted in between:

   ```
   .venv\Scripts\python -m acb psn-key runs\<start>\traffic.acbcap
   ```

   It lists each issuer of the tickets with counts: registrations, different tickets, accounts and client
   addresses. An issuer that is not a key's number is told only by its length. If there is one issuer, and one
   account, it writes `<issuer>.pem` into `psn_keys` and says so. With more than one of either it writes
   nothing: somebody else may have played. If you know which issuer is your console's, name it, and only its
   key is written:

   ```
   .venv\Scripts\python -m acb psn-key --issuer 90a1b2c3 runs\<start>\traffic.acbcap
   ```

   It never replaces a file that holds something else. Tickets of RPCN, and those for a title that is not in
   `server.titles`, are counted and skipped.
5. Restart the server with `ticket_trust` at `log`, and see `.venv\Scripts\python.exe -m acb check`. When the PS3
   comes again, the log should have `player.psn_ticket_checked` with `valid`.
6. Set `traffic_log` back to `false`. Keep the recordings to yourself: they hold tickets and passwords.

The command prints counts and issuers, but no name, account or ticket. A ticket whose signature cannot be read
is counted and left out, and two others are still needed. If it says that the tickets are **not signed as
expected**, no single key signed them all: one of them may be forged or damaged, so first record two more starts
of the game and try those alone. If the same is said again, Sony signs this game's tickets in another way than
above.

### Strict mode

`server.ticket_trust` of the Python server:

| Value | What happens |
|---|---|
| `off` | No signature is checked, and nobody is refused or bound |
| `log`, the default | Nobody is refused. What `enforce` would refuse is a warning in the [log](logging.md): a registration each time, and of the calls without one the first of each connection. A valid ticket binds the player |
| `enforce` | Only who proves the name gets in |

**Leave it at `log` until the players you know have been bound**, and only then switch to `enforce`. For
each of them the log then has one `player.psn_account_bound`.

With `enforce` a registration needs a ticket that can be read, has a valid signature, is not expired, has
the name that the player signed in with and is for one of the titles in `server.titles`. The first such
ticket **binds** the player to its issuer and account. Later ones must be of the same account, so a player
of RPCN and one of the PlayStation Network with the same name are not taken for each other: the first to
come has the name. A player gets in only if the binding in the database is theirs. Without all that the call
is refused with `ACCESS_DENIED`. `Register` (method 1) carries no ticket and is always refused.

Until then every call of the connection is refused with the same error, unread, but those of `0x0A` and
`0x0B`. The nine calls of Project Legacy (`0x79`) get their usual answers, the same for everybody, and
`GetRewards` and `GetPrivileges` get empty lists: the game waits for them. `GetUserToken` gets an empty
text, so the Uplay overlay has no player. A simulated overlay without a valid ticket does not even get that far, as
`GetAccount` is refused. A connection that signs in under another name must prove that
one too, and a registration that is refused, or cannot be read, ends what an earlier one of the same
connection had proved.

- **Below `enforce`, a name protects nothing.** A sign-in needs no password. A stranger who signs in under the name
  of a player can overwrite that player's statistics, or fill all 5,000 places for them, and new ones of the player
  are then not stored (`statistics.no_place` in the log). With `enforce` only the owner of the PSN account gets that far.
- **The first to come gets what is stored.** A ticket proves that somebody has this name with RPCN or
  Sony, but not that it is the one who played here before. If a player with a Ubisoft account, statistics,
  scores, match reports or privileges is bound for the first time, the warning `player.known_player_bound` names
  the player and the issuer of the ticket. Ask the player you know whether that was them.
- **Within one instance of RPCN an online ID belongs to one person.** So the name in a genuine ticket of it is not one
  that a second player there could have registered. Another instance, or Sony, can have the same name.
- **One account has one player.** With `player.psn_account_not_bound` the account is another player's, whose
  number the log tells. That happens when somebody changes their online ID, or uses two. Under the first
  name they can still play. The same event comes for a ticket with the account number 0, and for a name that
  is no player's, such as `Tracking`. Of those nobody can be bound.
- **Another account than the bound one** is `player.psn_account_differs`: another person with the same name,
  or the same one with a new account or on the other network. The server cannot tell which.
- **A binding stays** until you end it with `.venv\Scripts\python.exe -m acb accounts release PLAYER`. The next valid
  ticket for the name then makes a new one. Who is online keeps playing until the next registration. [Players and
  accounts](players-and-accounts.md#a-player-changed-their-online-id) has both cases step by step: a changed online
  ID, and somebody else with the same name who came first. `accounts list` shows who is bound.
- **If the binding cannot be read, the player is refused.** If only writing it fails, because the database
  is locked or the disk full, the player gets in without one: the ticket has proved the name, and the next
  registration can bind it.
- **The title** is the service ID in the ticket. `server.titles` lists those that count, by default only
  `UP0001-BLUS30537_00`, which is the one in our recordings. Without this check, whoever runs a server
  for another game could show the tickets of its players here. It does not stop somebody who runs another
  server for this same game. We have seen no other edition, so what follows is a guess: it has another
  service ID, which the warning `player.psn_ticket_of_another_title` tells, so that you can add it. It may
  also have another key of Sony's, and so another issuer. The same person then looks like another account
  here.
- **Expiry** is measured by the clock of the server's PC. One that is wrong by a quarter of an hour
  refuses everybody.
- **The check costs** 1 to 2 ms for each registration, during which the server does nothing else.

**What was measured** in our 62 recordings of the secure port, with 150 registrations:

| Question | Answer |
|---|---|
| Which calls come before the registration on a connection? | None. It was the first call on each of the 150 |
| Whose tickets? | All are signed by RPCN, valid, and not expired when they were recorded; each had more than 13 minutes left. 149 had the name of the ticket from the login port. The other recording began after that |
| With whose ticket does `Tracking` (105) register? | With none that we saw. It signs in on the login port 853 times, and no connection to the secure port is known to be its own. 10 of those began before their recording, so whose they are is not known; 1 of them registers, and that ticket has a player's name |

All 150 tickets are for `UP0001-BLUS30537_00`. So `enforce` would have refused none of them. The tests replay them all against it. With version 1.0 in
RPCS3, two players got into the single-player menu and the Uplay overlay under `enforce` on 2026-12-26. With version 1.05
they played a match under it on 2026-12-29.
