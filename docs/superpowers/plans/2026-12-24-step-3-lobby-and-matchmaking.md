# Step 3: Lobby and Matchmaking Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Two consoles find each other through `python -m acb serve`, share a match, and leave nothing behind when one of them disappears.

**Architecture:** A new package `acb.game` holds who is online, the sessions and the search, as plain objects without bytes, sockets or SQL. `acb.services` translates between messages and those objects. The transport learns to send a call of the server's own, and `App` tells the game when a player's connection closes.

**Tech Stack:** Python 3.12+, standard library only. Development: pytest, mypy (strict), ruff.

**Spec:** `docs/superpowers/specs/2026-12-24-python-rewrite-design.md`

## Global Constraints

- Everything in `CONVENTIONS.md` applies. No footers of any kind in commits.
- Python 3.12 or newer, no runtime dependencies. `tests/test_imports.py` enforces the "may use" table: `game` may use only `builds` and `messages`. Do not widen it.
- `game` knows no connection: it is given a function to call. Everything runs on the event loop's one thread, so nothing needs a lock.
- Players of different builds never see each other's sessions. A session made by a player whose build is unknown is not listed.
- Fake sessions are not carried over. "Join Friends shows UNREACHABLE" is decided in the client and is not worked on.
- Names, URLs, tickets and message bodies never go into an exception text. Never log a ticket, a key, a password, or the body of a call on `0x0A`, `0x0B`, `0x19`, `0x1D` and `0x23`.
- Tests use `testplayer1` to `testplayer3`, principals from 65536, and addresses from `192.0.2.0/24` or loopback.
- Read each Go file named in a task in full, with its tests. Its reasons go to `evidence`, a comment or `research/notes`. The Go code itself is not changed.
- A pass by the simulator is written as "simulated", never as "works".
- All work is on the branch `python-step-3`, which starts from `python-step-2`. Before every commit: `python -m pytest`, `python -m mypy`, `python -m ruff check`, `python -m ruff format --check` and `python -m acb docs --check` pass.

## What was measured for this plan

On 2026-12-24, over the captures in `ref/captures`. Task 2 records it in `research/notes/2026-12-24-session-measurements.md`.

| Found | Consequence |
|---|---|
| All 772 server calls that echo the session id of the client's last request went to the port that had registered, with flags `NEED_ACK` and `HAS_SIZE`. The client sent 770 empty replies | This is the framing of a server call. The older attempts in the captures are no model |
| A host always creates, adds itself, then publishes its URLs (58 times) | The host is not in its session until it says so |
| Every `AddParticipants` came from the host. Every `UpdateSession` came from the host, once from one that had taken over | A stranger may be refused |
| All 4 `MigrateSession` calls came from the player who takes over, before the old host left | The caller becomes the host at once |
| No player created a session while in another one (60 times) | Creating a session may end what the player had before |
| 5 times a player registered again while still in a session, and never used that session again. For 46 of 142 registrations the player could not be told | A registration may end what the player had before. The Go server kept it, which leaves a dead host in the list |
| All 36 registrations that led to a search or a session had the archive download in between | The build is known in time, also after a server restart |
| A search asks for type 0 or 1 only, and always names the mode | A private session is never found by a search |

## Decisions that differ from the Go server

1. **A host that goes while others remain** leaves the session without a host. It is not listed or described to anybody, and the next player in it that calls `MigrateSession` or `RegisterUrls` takes it over. It ends with its last player. The Go server ended it at once unless a `Migrating` flag was set, so a successor who was slower than the cleanup found nothing. This rule replaces the flag.
   *Added on 2026-12-24, after the review of the whole branch:* the session also ends when nobody has taken it over for 5 minutes, and when the player who left it leaves another session without a host. A player who takes a session over leaves the other session that it hosts.
2. **A new registration or a new session** takes the player out of every earlier session.
3. **Changing a session** (`UpdateSession`, `AddParticipants`, `RemoveParticipants`) needs a caller who hosts it or is in it. Adding only oneself is allowed. Others get `0x8012000A`.
   *Corrected on 2026-12-24, after the review of the whole branch:* adding only oneself is refused too. With that exception a stranger could join any session, take it over with `MigrateSession` and end it. All 72 captured `AddParticipants` came from the host.
4. **The server counts the players itself.** Properties 5 and 6 from a client are ignored, and a player who is not online is not added.
5. **Search results have an order:** most players first, then the oldest, at most 100. In Go it was random.
6. **A server call that is never acknowledged** is forgotten. It does not close the connection, as an unacknowledged reply does.

## Review Focus

- **A player whose game crashed and who signs in again:** the old session is not offered to anybody, and the end of the old connection a minute later does not touch the new session. (Tasks 3 and 6)
- **A host that crashes in the middle of a match:** the others can still take the session over, and nobody else is sent to the dead host. (Tasks 2 and 6)
- **A join request to a player who just left or does not answer:** the caller gets its reply, and no connection is closed for it. (Tasks 1 and 5)
- **A session with a missing property:** it is never handed out, because the game crashes when it reads one. (Task 3)
- **A player added to a session just after leaving the server:** no seat stays taken by nobody. (Task 2)

## Files

| File | Holds |
|---|---|
| `src/acb/prudp/{outbox,transport,udp}.py` (extend) | A server's own call; a pause when the socket keeps failing |
| `src/acb/game/players.py` | `OnlinePlayer`, `OnlinePlayers` |
| `src/acb/game/sessions.py` | `GameSession`, `Sessions` and what can go wrong |
| `src/acb/game/cross_mode.py` | `SearchStreaks` |
| `src/acb/game/invitations.py` | `Invitations` |
| `src/acb/game/matchmaking.py` | `Matchmaking`: the above together, arrivals, departures and searches |
| `src/acb/services/{game_session,nat_traversal,contacts}.py` | One class per protocol |
| `src/acb/services/{caller,secure,lobby,__init__}.py`, `src/acb/app.py` (extend) | Arrivals, departures, server calls |
| `src/acb/sim/{client,scenario,match}.py` | Answering server calls; the two-player scenario |
| `research/notes/live-test-2.md` | The guide for the owner |

---

### Task 1: The server's own calls

**Files:** Modify `src/acb/prudp/outbox.py`, `src/acb/prudp/transport.py`, `src/acb/prudp/udp.py`. Test: `tests/prudp/test_outbox.py`, `tests/prudp/test_transport.py`, `tests/prudp/test_udp.py`. Read `internal/gateway/rmc.go` and `push_test.go`.

**Interfaces:**
- Produces: `Transport.push(connection: Connection, message: bytes) -> bool`, true if it was sent; `Outbox.queue(message: bytes, *, optional: bool = False) -> list[Outgoing]`; `Outgoing.optional: bool = False`.

**Rules**
- A push is framed as a small reply is: from `VPort(3, 1)` to the connection's port, `NEED_ACK | HAS_SIZE`, the session id of the client's last request, the next small number. It is sent again until acknowledged, like a reply.
- After 10 attempts it is forgotten and logged at INFO. It does not count as a given-up reply.
- False, and nothing sent, if the connection is closed, replaced by a new SYN, has no CONNECT yet, or the message is `FRAGMENT_SIZE` bytes or longer. The last one is logged as a warning with the size.

- [ ] **Step 1: Write the failing tests.**

```python
def test_a_push_is_framed_as_in_the_captures():      # source 3:1, dest 3:14 and 3:15, flags, session id, number after the last small reply
def test_a_push_is_sent_again_until_acknowledged():
def test_a_push_that_nobody_acknowledges_does_not_close_the_connection():
    # 10 attempts, then a request on the same connection is still answered; Handler.closed not called
def test_a_reply_that_nobody_acknowledges_still_closes_it():
@pytest.mark.parametrize("state", ["closed", "restarted", "only a SYN"])
def test_no_push_without_a_connection(state): assert transport.push(connection, b"x") is False
def test_a_push_of_963_bytes_is_refused():
def test_a_push_from_inside_a_handler():             # A's request pushes to B: B gets it, A gets its reply
def test_a_socket_that_keeps_failing_does_not_spin():  # after 100 errors in a row, 50 ms between two tries; one datagram resets the count
```

- [ ] **Step 2: Run** `python -m pytest tests/prudp`. Expected: FAIL, `Transport` has no attribute `push`.
- [ ] **Step 3: Implement.** The receiver's pause must end at once when the port closes.
- [ ] **Step 4: Run** the full checks. Expected: pass.
- [ ] **Step 5: Commit** `prudp: send the server's own calls`.

### Task 2: Players and sessions

**Files:** Create `src/acb/game/__init__.py`, `src/acb/game/players.py`, `src/acb/game/sessions.py`, `research/notes/2026-12-24-session-measurements.md`. Modify `src/acb/messages/common.py`. Test: `tests/game/test_players.py`, `tests/game/test_sessions.py`. Read `internal/services/gamesession.go` and `gamesession_test.go`, and "GameSession" in `docs/services.md`.

**Interfaces:**
- Produces:

```python
@dataclass(eq=False)
class OnlinePlayer:
    """One registration on the secure port."""
    principal: int
    name: str
    urls: list[Url]                             # as registered, port corrected
    public_url: Url
    push: Callable[[InitiateProbe], bool]

class OnlinePlayers:
    def add(self, player: OnlinePlayer) -> None: ...
    def remove(self, player: OnlinePlayer) -> bool: ...     # whether the principal is now offline
    def find(self, principal: int) -> OnlinePlayer | None: ...  # the newest registration

class UnknownSession(Exception): ...
class NotInSession(Exception): ...
class SessionFull(Exception):
    private: bool

@dataclass(eq=False)
class GameSession:
    key: SessionKey
    build: GameBuild | None
    host: int | None                            # None: waits for a successor
    urls: list[Url]
    properties: dict[int, int]                  # without 0, 5 and 6
    public: list[int]
    private: list[int]
    def __contains__(self, principal: int) -> bool: ...
    @property
    def complete(self) -> bool: ...             # may be handed to a client
    def result(self) -> SessionSearchResult: ...

@dataclass(frozen=True)
class Departure:
    ended: list[int]                            # session ids
    left: list[int]

class Sessions:
    def __init__(self, players: OnlinePlayers) -> None: ...
    def __iter__(self) -> Iterator[GameSession]: ...        # the oldest first
    def create(self, host: OnlinePlayer, build: GameBuild | None, type_id: int,
               properties: Iterable[SessionProperty]) -> GameSession: ...
    def update(self, key: SessionKey, caller: int, properties: Iterable[SessionProperty]) -> None: ...
    def add(self, key: SessionKey, caller: int, public: list[int], private: list[int]) -> None: ...
    def remove(self, key: SessionKey, caller: int, principals: list[int]) -> None: ...
    def migrate(self, key: SessionKey, caller: OnlinePlayer) -> SessionKey: ...
    def publish(self, caller: int, urls: list[Url]) -> GameSession | None: ...
    def leave(self, key: SessionKey, caller: int) -> None: ...
    def describe(self, key: SessionKey) -> GameSession: ...
    def with_player(self, principal: int) -> GameSession | None: ...  # the one joined last
    def drop(self, principal: int) -> Departure: ...
```

- `SessionAttribute.REQUIRED_FREE_SLOTS` becomes `MAX_CURRENT_SLOTS` (0x6D). Evidence: `0x14d4f8` to `0x14d51c`, the mode's capacity less the caller's own party.

**Rules**
- Ids count up from 1. The key is the request's `type_id` with the id. A key matches by both numbers.
- `create`: drop the caller from earlier sessions; drop property 0; `0x69` is 0 and `0x6A` is 6 if absent; 3 and 4 are 0 if absent. The URLs are the player's registered ones, then its public one.
- `result()` lists the stored properties in the order they came, then 5 and 6 counted from the two lists.
- `complete`: has a host, a URL, and the properties `0x65`, `0x66`, `0x67`, `0x6B`, `0x6C` and `0x6E`. The reader at `0x11afd0` crashes without them. It also looks for `0x32`, which the client works out itself from 3 to 6 (`0x13aa0f4`), and for 5.
- `add`: a principal is in one list once; adding it again moves it to the list named last. One that is not online is left out, with a warning. More players than slots are accepted, with a warning, because the host decides.
- `update`, `add`, `migrate`, `describe`: `UnknownSession` for a key that is not there. `remove` and `leave` succeed.
- `migrate`: a member becomes the host, and the URLs are its registered ones and its public one. For anybody else nothing changes, a warning is logged and the key is returned.
- `publish`: for the session the caller hosts, else for one without a host that it is in, which it then hosts. Otherwise None.
- `describe`: a session that is not complete is `UnknownSession`. Full in both lists is `SessionFull`, with `private` true if it has private slots and no public ones.
- `leave`, `remove` and `drop` share one way out: decision 1 above.

- [ ] **Step 1: Write the failing tests**, one per rule, and these:

```python
def test_the_life_of_a_match():       # create, add host, publish, add guest, migrate by guest, publish, remove old host,
                                      # leave by old host, leave by guest: host, URLs and counts after each; at the end no session
def test_a_host_that_goes_leaves_the_session_to_the_others():
    sessions.drop(HOST)
    assert session.host is None and not session.complete
    sessions.migrate(session.key, guest)
    assert session.host == GUEST and session.urls == [*guest.urls, guest.public_url]
def test_a_session_ends_with_its_last_player():       # host first, then guest; Departure of each
def test_a_player_who_is_offline_is_not_added():      # counts 1, not 2
def test_a_new_session_ends_the_old_one():
def test_a_stranger_changes_nothing():                # update, add of another, remove: NotInSession; adding itself: allowed
def test_the_counts_of_a_client_are_ignored():        # update with 5=7: result has 5=1
@pytest.mark.parametrize("missing", [0x65, 0x66, 0x67, 0x6B, 0x6C, 0x6E])
def test_a_session_with_a_missing_property_is_not_complete(missing):
def test_the_older_registration_goes_and_the_player_stays():  # OnlinePlayers.remove(old) is False, find is the new one
```

- [ ] **Step 2: Run** `python -m pytest tests/game`. Expected: FAIL on the import.
- [ ] **Step 3: Implement**, and write the note with the table above and how each number was counted.
- [ ] **Step 4: Run** `python -m acb docs`, then the full checks. Expected: pass.
- [ ] **Step 5: Commit** `game: players and sessions`.

### Task 3: Searching, arrivals and departures

**Files:** Create `src/acb/game/matchmaking.py`, `src/acb/game/cross_mode.py`, `src/acb/game/invitations.py`. Modify `src/acb/builds/base.py`, `src/acb/builds/v1_00.py`, `src/acb/config.py`, `acb.example.toml`. Test: `tests/game/test_matchmaking.py`, `tests/game/test_cross_mode.py`, `tests/game/test_invitations.py`, `tests/test_config.py`. Read `internal/services/crossmode.go` and `crossmode_test.go`, `docs/matchmaking.md`.

**Interfaces:**
- Consumes: everything Task 2 produces.
- Produces:

```python
class SearchStreaks:
    def widened(self, principal: int, mode: int, in_session: bool, now: float) -> bool: ...
    def forget(self, principal: int) -> None: ...

class Invitations:
    def send(self, sender: int, key: SessionKey, recipients: list[int], message: str, created: Moment) -> None: ...
    def received(self, principal: int, session_type: int, offset: int, size: int) -> list[Invitation]: ...
    def accept(self, principal: int, invitation: Invitation) -> None: ...
    def forget(self, principal: int) -> None: ...

class Matchmaking:
    players: OnlinePlayers
    sessions: Sessions
    invitations: Invitations
    def __init__(self, *, cross_mode: bool, clock: Callable[[], float] = time.monotonic) -> None: ...
    def arrive(self, player: OnlinePlayer) -> Departure: ...
    def depart(self, player: OnlinePlayer) -> Departure: ...
    def search(self, caller: int, build: GameBuild | None, query_mode: int,
               parameters: Iterable[SessionProperty]) -> list[GameSession]: ...
```

- `GameBuild.session_marker: int`, a new required field, what this version puts in property `0x70`: 0 for 1.0. `Config.cross_mode: bool = False`, in the file `[game] cross_mode_matchmaking`.

**Rules of a search.** A session is found if all of these hold:
- It is complete, of the caller's build, and that build is known. The caller neither hosts it nor is in it.
- Its pool is the private list if its `0x6E` is 2, else the public one. The pool has a free slot, and holds at most as many players as `0x6D` says, if the search has it.
- `0x6C` and `0x6E` are equal to the search's. Cross-mode drops the `0x6C` rule only.
- `0x69` and `0x6A` are ignored, as in Go. Every other parameter must be equal if the session has that property.

**Rules of a streak**
- An odd `query_mode` is a search before the player has a session, an even one a search with a session (1 and 2 on 1.0, 3 and 4 on 1.05).
- Searches without a session count up. From the second on, the mode is widened, and stays so for the searches with a session that follow.
- It starts again after 30 s without a search, when the mode changes, or at a search without a session that follows one with a session. With `cross_mode` off nothing is widened.

**Arrivals and departures**
- `arrive` drops the player from earlier sessions, forgets its streak, then adds it.
- `depart` does nothing but remove the registration if the principal has another one. Otherwise it drops the player from its sessions and forgets its streak and invitations.
- An invitation goes only to a recipient who is online, and each keeps the newest 20. `session_type` 0 is any type, `size` 0 is no limit.

- [ ] **Step 1: Write the failing tests**, one per rule, the cases of `TestMatchesQueryCountsTheSessionsOwnPool` and of `crossmode_test.go`, and these:

```python
def test_a_captured_search_finds_a_captured_session():   # parameters 6D 6C 6E 64 68 67 69 6A 70, properties 3 4 7 64-68 6B 6C 6E 6F 70
@pytest.mark.parametrize(("ours", "theirs"), [(V1, OTHER), (V1, None), (None, V1), (None, None)])
def test_builds_do_not_mix(ours, theirs): assert found == []
def test_a_dead_host_is_not_found():                     # the host departs while a guest stays
def test_an_incomplete_session_is_not_found():
def test_the_fullest_comes_first_then_the_oldest():
def test_at_most_100_are_returned():
def test_a_restarted_game_leaves_its_old_session():
    matchmaking.arrive(again)                            # same principal, another registration
    assert list(matchmaking.sessions) == []
    new = matchmaking.sessions.create(again, V1, 1, PROPERTIES)
    assert matchmaking.depart(first) == Departure([], [])
    assert list(matchmaking.sessions) == [new]
```

- [ ] **Step 2: Run** `python -m pytest tests/game tests/test_config.py`. Expected: FAIL on the import.
- [ ] **Step 3: Implement.** The example file says what cross-mode does for a player: someone who pressed Play Now may land in another mode than the one drawn.
- [ ] **Step 4: Run** the full checks. Expected: pass.
- [ ] **Step 5: Commit** `game: search, arrivals and departures`.

### Task 4: The session calls

**Files:** Create `src/acb/services/game_session.py`, `src/acb/services/contacts.py`. Modify `src/acb/services/lobby.py` (its contacts handler moves out), `src/acb/services/__init__.py`. Test: `tests/services/test_game_session.py`, `tests/services/test_contacts.py`. Read `internal/services/contacts.go`.

**Interfaces:**
- Consumes: `Matchmaking` and its parts.
- Produces: `GameSessionService(matchmaking: Matchmaking, correct_port: Callable[[Url], Url])`, `ContactsService(matchmaking: Matchmaking, players: Players)`. `menu_services` is renamed `game_services` and takes `matchmaking: Matchmaking` too. `tests/services/conftest.py` gets the fixture `lobby`: several registered callers on one dispatcher, with a list of what was pushed to each.

**Rules**

| Situation | Answer |
|---|---|
| `UnknownSession` | `0x80120003` |
| `SessionFull` | `0x80120006`, or `0x80120007` if private |
| `NotInSession` | `0x8012000A` |
| `CreateSession` or `MigrateSession` by a caller who is not registered | `ACCESS_DENIED` |
| `RegisterUrls` without a session to take them | empty success, and a warning |

- The services find the caller's registration with `players.find(caller.principal)`. Until Task 5 nobody arrives through a call, so the fixture calls `matchmaking.arrive` itself, and `game_services` passes a `correct_port` that changes nothing.
- All 13 calls of `0x2A` have a handler. `AbandonSession` does what `LeaveSession` does.
- `CreateSession` logs a warning if the build is unknown, or if `0x70` is not the build's `session_marker`. Creation, takeover and end of a session are logged at INFO with id, mode and type; a search at DEBUG with the number found.
- `RegisterUrls` corrects each URL before it is stored.
- Contacts: one `ContactSession` for each name whose player is in a complete session of the caller's build, with `has_session` and `unknown_flag` true, as the Go server sent. Other names are left out. The session may be private.

- [ ] **Step 1: Write the failing tests**, one per row and rule, through `Dispatcher.answer`, and:

```python
def test_every_game_session_call_has_a_handler():       # for kind in game_session.CALLS
def test_host_search_join(lobby):                       # create, add, publish, search by the second: one result with key, host, URLs, 5 == 1
def test_a_friends_session_of_another_build_is_not_shown(lobby):
def test_an_invitation_comes_back_and_goes_when_accepted(lobby):
```

- [ ] **Step 2: Run** `python -m pytest tests/services`. Expected: FAIL on the import.
- [ ] **Step 3: Implement.** The three exceptions become `CallRefused` in one place.
- [ ] **Step 4: Run** the full checks. Expected: pass.
- [ ] **Step 5: Commit** `services: sessions and contacts`.

### Task 5: Registration and introductions

**Files:** Create `src/acb/services/nat_traversal.py`. Modify `src/acb/services/caller.py`, `src/acb/services/secure.py`, `src/acb/services/dispatcher.py`, `src/acb/services/__init__.py`, `src/acb/config.py`, `acb.example.toml`. Test: `tests/services/test_nat_traversal.py`, `tests/services/test_menu.py`. Read `internal/services/nattraversal.go`, `secure.go` and their tests, and "NATTraversalRelay" in `docs/services.md`.

**Interfaces:**
- Consumes: `Matchmaking.arrive`, `OnlinePlayers.find`.
- Produces: `encode_call(request: ServerRequest, call_id: int) -> bytes` in `dispatcher.py`; `Caller.push: Callable[[ServerRequest], bool]`, which by default returns False; `Caller.player: OnlinePlayer | None = None`, set by the registration; `NatTraversalService(players: OnlinePlayers)`; `port_correction(remap: bool) -> Callable[[Url], Url]` in `secure.py`.

**Rules**
- `Register` and `RegisterEx` with a principal make an `OnlinePlayer` and call `arrive`. Without a principal the reply is the same and nobody arrives. Who was dropped from what is logged as a warning.
- With `rpcs3.peer_port_remap`, `port=3658` becomes `3659` in the registered URLs and in `RegisterUrls`, and nothing else changes. The public URL keeps the port we saw. `game_services` makes the one correction for all services from `remap_peer_port`. The comments in `config.py`, `acb.example.toml` and `services/__init__.py` that say it has no effect yet go.
- `RequestProbeInitiation`: for each target URL, its `PID` names a player. 0, the caller and a repeated one are skipped. The player's newest registration gets an `InitiateProbe` with the caller's first registered URL, or its public one if there is none. The reply is always empty. More than 16 targets are refused with `ACCESS_DENIED`, as in Go.
- A target that is offline, or whose `push` returned False, is logged at INFO, and the next one is tried.
- `RequestProbeInitiationExt` stays without a handler: it was never seen, and its meaning is a guess. It is refused and logged, as now.

- [ ] **Step 1: Write the failing tests.**

```python
def test_a_probe_reaches_the_target(lobby):             # pushed == [InitiateProbe(url=<caller's first URL>)], reply empty
def test_a_probe_skips_nobody_oneself_and_a_repeat(lobby):
def test_a_target_that_is_gone_does_not_stop_the_next(lobby):  # first offline, second refuses the push, third gets it
def test_a_probe_goes_to_the_newest_registration(lobby):
def test_seventeen_targets_are_refused(lobby):
@pytest.mark.parametrize(("remap", "port"), [(True, "3659"), (False, "3658")])
def test_the_port_other_players_get(lobby, remap, port): # in the probe and in a search result; "port=3074" stays in both
def test_a_registration_without_a_player(menu):          # principal 0: same reply, nobody online
def test_registering_again_ends_the_old_session(lobby):
```

- [ ] **Step 2: Run** `python -m pytest tests/services`. Expected: FAIL on the import.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the full checks. Expected: pass.
- [ ] **Step 5: Commit** `services: introduce players to each other`.

### Task 6: Into the server

**Files:** Modify `src/acb/app.py`. Test: `tests/test_app.py`. Read `internal/gateway/reap.go`, `reap_test.go`, and "Reaping" in `docs/services.md`.

**Interfaces:**
- Consumes: `Transport.push`, `encode_call`, `Caller.push`, `Caller.player`, `Matchmaking.depart`.
- Produces: an `App` whose `matchmaking: Matchmaking` is readable, for tests.

**Rules**
- One `Matchmaking` for the server. Each connection numbers its own server calls from 1.
- `closed` calls `depart` with the caller's player, if it has one, whatever the reason. The login port has none, so Tracking and the login connection never touch a session.
- A departure that ended or left a session is a WARNING with the ids and the reason. For "disconnected" and "the server stopped" it is INFO. One that changed nothing is not logged.

- [ ] **Step 1: Write the failing tests** with real UDP, `SimulatedClient`, and the transport's 60 s and 10 s set to 1 s and 0.2 s where silence is needed.

```python
def test_a_silent_host_disappears_from_the_search():
def test_a_goodbye_ends_the_session_at_once():
def test_a_guest_takes_over_from_a_silent_host():        # and the guest is then found by a third player
def test_the_end_of_the_old_connection_leaves_the_new_session():  # same player from another port, then the old one goes silent
def test_the_login_port_does_not_touch_sessions():       # Tracking and the login connection come and go during a match
def test_stopping_the_server_closes_everything_quietly(): # no WARNING, no ERROR
```

- [ ] **Step 2: Run** `python -m pytest tests/test_app.py`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the full checks and `python -m acb check`. Expected: pass, and "the server can start".
- [ ] **Step 5: Commit** `app: keep track of who is online`.

### Task 7: Our replies next to the Go server's

**Files:** Create `tests/services/test_sessions_against_go.py`. Modify `docs/services.md` (a pointer to the decisions above), `research/notes/open-questions.md`.

**Interfaces:**
- Consumes: `game_services`, the fixture `captured_files`, and `_differing` from `tests/services/test_against_go.py`, which moves to `tests/services/conftest.py`.

A whole capture is replayed in order through one dispatcher: every request on `0x0B`, `0x03`, `0x2A` and `0x72`, and `GetItem`, each from its own peer. Session ids are translated from the captured ones to ours, by the replies to `CreateSession`. The players' names and numbers come from the capture and are never printed.

- [ ] **Step 1: Write the test** for `20260823-095535-rdv`, `20260824-042944-rdv`, `20260824-060736-rdv` and `20260824-072418-rdv`. For each reply it compares what `_differing` compares, and for each captured `InitiateProbe` that we send one to the same player with the same URL. Differences are allowed only through a table with a reason each, as in `DIFFERENCES`.
- [ ] **Step 2: Run** it. Expected: failures that name fields. Read each one: a mistake of ours is fixed, and a decision from this plan or a known old Go bug gets a row.
- [ ] **Step 3: Check** that the test can fail: with the rule for `0x6D` turned round, it must.
- [ ] **Step 4: Update** the open questions: the rows on removing from an unknown session and on a full session name the Python server's answer.
- [ ] **Step 5: Run** the full checks. Expected: pass.
- [ ] **Step 6: Commit** `services: compare sessions with the Go server's`.

### Task 8: Two simulated players

**Files:** Create `src/acb/sim/match.py`, `tests/sim/test_match.py`. Modify `src/acb/sim/client.py`, `src/acb/sim/scenario.py`, `src/acb/__main__.py`, `tests/sim/test_client.py`, `README.md`.

**Interfaces:**
- Consumes: `signed_in`, `Player.ask`, `Player.register`, `Player.download`.
- Produces: `SimulatedClient.next_call[C: ServerRequest](kind: type[C]) -> C`, awaitable, which fails after 15 s like `call`; `play_match(server: ServerAddress, links: tuple[LossyLink, LossyLink, LossyLink], report: Report, *, mode: int = 4, host_port: int = 15) -> None`; the option `--players {1,2}` of `simulate`, default 1.

**Rules of the client**
- It acknowledges a server call, answers it with an empty reply under the same call id, and hands it out once, also when it arrives twice. A server call it cannot decode is a `ScenarioFailed`.

**The scenario**, in the order of the captures. The third player only looks.
1. Both players sign in, register and download. The host searches and finds nothing. It creates, adds itself and publishes its URLs, with the 13 captured properties.
2. The guest searches and finds one session with every property that the game reads. It asks for the introduction, and the host gets a probe with the guest's URL.
3. The host adds the guest. The third player finds two players in the session. `RetrieveGameSessionFromContact` for the guest's name shows the session.
4. The host updates `0x6F`, and the third player reads the new value.
5. The guest migrates, publishes its URLs, updates and removes the old host. The old host abandons. The third player finds the session with the guest as host and one player.
6. The guest says goodbye. The third player finds nothing.

- [ ] **Step 1: Write the failing tests.**

```python
def test_a_match():
@pytest.mark.parametrize("seed", range(10))
def test_a_match_under_loss(seed):               # 20 % lost, 5 % doubled, 10 % swapped
def test_a_match_hosted_on_port_14():            # host_port=14; `signed_in` takes the virtual port of the secure connection
def test_a_guest_that_vanishes_frees_its_seat():  # short silence limit, as in Task 6
def test_two_matches_at_once_do_not_mix():       # different modes
def test_a_server_that_sends_no_probe_fails_the_scenario():
```

- [ ] **Step 2: Run** `python -m pytest tests/sim`. Expected: FAIL on the import.
- [ ] **Step 3: Implement.** The README names the new option and says "simulated".
- [ ] **Step 4: Run** the full checks, then `python -m acb simulate --players 2 --loss 0.2 --seed N` for N from 1 to 50. Expected: 50 passes. A failure is a bug to find with superpowers:systematic-debugging, not a reason to loosen the client.
- [ ] **Step 5: Commit** `sim: two players share a match`.

### Task 9: Live test 2

This needs the owner and two consoles. Live test 1 must have passed, and the whole branch has been reviewed.

**Files:** Create `research/notes/live-test-2.md`. Modify `research/notes/open-questions.md`.

- [ ] **Step 1: Write the note** in the form of `live-test-1.md`, with what to look for in `events.log` after each step.
  1. Both consoles on 1.0 without title updates, signed in as two different users. For RPCS3: `patches/BLUS30537_minplayers.yml` on both, and `peer_port_remap = true`. For real consoles: false, and six players are needed for a ranked match.
  2. `server.address` is this PC's address on the network, `traffic_log = true`. Then `python -m acb check` and `python -m acb serve`.
  3. Player Match on both, the same mode, the second console half a minute after the first. Play to the end of the match.
  4. The same again. In the lobby, the host leaves through the menu. Does the other stay?
  5. The same again. In the match, the host's emulator is closed. Within two minutes the session has a new host or is gone.
  6. Play Now on both at the same time. The game should merge the two lobbies by itself after about 20 to 30 seconds.
  7. A private match, and what the friend's console shows. "UNREACHABLE" is known and not a failure.
- [ ] **Step 2: Give it to the owner**, and read the run together. It passes when step 3 ends with both consoles on the results screen of one match, and no known call was without a handler.
- [ ] **Step 3: Record** date, what was shown and what was not, without online IDs. Look for `0x70` MetaSession, `0x0B` 2 and `0x03` 3 in the traffic, and update their rows. Commit `research: record live test 2`.

## Not in this step

- `0x70` MetaSession. No call was ever captured, and what its numbers mean is unknown. The server refuses and logs one, and live test 2 looks for it.
- Notifications (`0x0E`), declining and cancelling invitations (`0x2A` 18 and 19), and rich presence: the 1.0 program sends none of them.
- Filtering by level. The client widens its own search, and the Go server never filtered.
- The Messaging and Friends answers of the Go server (`0x17`, `0x14`): no 1.0 program sends these calls.
- Presence in the database, which only told the separate Uplay process who was online: step 5 asks `OnlinePlayers`.
- Statistics after a match: step 4. Until then a match gives no lasting experience.

## Done when

- `python -m acb simulate --players 2 --loss 0.2` passes for 50 seeds.
- Four captured sessions replayed through our services give the Go server's replies, and each difference has a reason.
- A player who vanishes, restarts or takes over leaves no session that leads nowhere.
- Two consoles share a match, recorded in `research/notes/live-test-2.md`.
