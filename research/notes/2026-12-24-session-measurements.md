# How sessions live, as captured (2026-12-24)

> Paths under `internal` and `cmd` are those of the Go server. Once it is removed, they are in
> the tag `go-final`.

Measured for `acb.game`. Addresses are in the 1.0 multiplayer program.

## How it was counted

Over all 124 files in `ref/captures`, read with `acb.capture.read_capture` by scripts that were not
kept. Calls come from `acb.capture.Replay`; the server's own calls were counted from the packets of
the 62 files of port 21031, because their framing matters. No file was left out.

- A *player* is one client address within one file. Its principal is taken from the `PID` of the URLs
  that it publishes, or else from the reply to its first `ReadPlayerStats` with one player.
- The *host* of a session is who created it, or the last whose `MigrateSession` was accepted.
- **Only the first answer to a request counts.** The Go server often answered a resent request again:
  the 142 accepted registrations have 453 accepted replies. The plan for step 3 counted replies in
  two rows. Where that changes a number, both are given.

## Measured

| Found | How it was counted | Consequence |
|---|---|---|
| All 772 server calls that echo the session id of the client's last request went to the port that had registered, with flags `NEED_ACK` and `HAS_SIZE`. The client sent 770 empty replies | DATA packets from the server that hold a request, compared with the last call that the client sent from the same port. All 772 are different calls. The other 334 calls (3,672 packets) have another session id and are also `RELIABLE`: they are older attempts | This is the framing of a server call. The older attempts are no model |
| A host always creates, adds itself, then publishes its URLs: 58 times | 62 `CreateSession`: 2 refused, 60 accepted. After 58 of the 60 the host's next two session calls are these. After the other 2 the server refused the `AddParticipants`, and the host abandoned the session | The host is not in its session until it says so |
| Every `AddParticipants` came from the host | 72, of which 2 were refused. 60 add the host itself and the rest one guest each | A stranger may be refused |
| Every `UpdateSession` and `RemoveParticipants` came from the host, one of each from a host that had taken over | 5 and 7 | The same |
| All 4 `MigrateSession` came from the player who takes over, before the old host left | None of the callers was the host. 3 are known to have been added by the host; the principal of the fourth is not known. 3 old hosts leave later in the file, and 1 is not seen leaving. The server of that time refused 3 of the 4 calls | The caller becomes the host at once |
| No player created a session while in another one: 60 times | The creator's principal against everybody added and not removed or gone. The plan has 61: the server carried out one resent `CreateSession` twice, and the client used the first session | Creating a session may end what the player had before. A resent request must not be carried out again, which `acb.prudp.Inbox` sees to |
| 5 times a player registered again while still in a session, and never used that session again | The same membership, at each of the 142 accepted registrations. In all 5 the player was its host and alone in it. For 46 of the 142 the player could not be told. The plan has 311 of 453, which are replies | A registration may end what the player had before. The Go server kept it, which leaves a dead host in the list |
| All 36 registrations that led to a search or a session had the archive download in between | The first `CreateSession` (19) or `SearchSessions` (17) after a registration, and whether a `GetItem` was answered between the two. All 77 `GetItem` ask for the settings archive | The build is known in time, also after a server restart |
| A search asks for type 0 or 1 only, and always names the mode | All 2,815 `SearchSessions`: property `0x6E` is 0 in 1,658 and 1 in 1,157, and every one has `0x6C` | A private session is never found by a search |

## What the sessions do differently from the Go server

Read in `internal/services/gamesession.go`:

- **A host that goes while others remain.** The Go server ended the session, unless a `Migrating` flag
  was set by a `MigrateSession` from somebody who was not in it. A successor that asked after the old
  host was cleaned up found nothing. Now the session waits without a host, and is not shown to
  anybody, until one of its players calls `MigrateSession` or `RegisterUrls`. It ends with its last
  player, or after 5 minutes, or when the same player leaves another session without a host (added
  after the review of step 3).
- **Who may change a session.** The Go server did not ask. By the rows above, only a host was ever
  seen to change one.
- **The counts.** The Go server stored properties 5 and 6 from an `UpdateSession`, and seated
  principals that were not online. Such a player had already been cleaned up, so its place stayed
  taken until the host removed it or the session ended.

## Read from the program

- `0x6D` of a search is the capacity of the mode less the players in the caller's own party
  (`0x14d4f8` to `0x14d51c`). So it is the most players that a session may already hold. That the
  server should compare it so is inferred; `SessionAttribute` called it `REQUIRED_FREE_SLOTS`.
- Which properties a session cannot do without is in
  [the port note](2026-12-24-message-port.md), "Session attributes".
