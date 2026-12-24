# Step 2: Transport and Login Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `python -m acb serve` takes the real 1.0 game from its first HTTP request to the multiplayer menu, and a simulated player does the same while packets are lost.

**Architecture:** `acb.prudp` gets the transport: pure logic that is given datagrams and a clock, and one `UdpPort` that owns the socket and its two threads. `acb.services` turns messages into replies through a dispatcher and never sees bytes. `App` connects the parts, and `acb.sim` plays the client over real UDP.

**Tech Stack:** Python 3.12+, standard library only (asyncio, threading, sqlite3, http.server, tomllib). Development: pytest, mypy (strict), ruff.

**Spec:** `docs/superpowers/specs/2026-12-24-python-rewrite-design.md`

## Global Constraints

- Everything in `CONVENTIONS.md` applies. No footers of any kind in commits.
- Python 3.12 or newer, no runtime dependencies. The "may use" table is enforced by `tests/test_imports.py`. Do not widen it.
- Two UDP ports, 21030 for login and 21031 for everything else, and HTTP on 80, in one process.
- Fragments are 963 bytes, 2 ms apart. Resend after 300 ms, checked every 100 ms, at most 8 packets per pass and endpoint, up to 10 attempts.
- Limits on what a client sends: datagram 4096 bytes, 8 packets per datagram, 16 KiB per reassembled request. The largest in our captures are 292 bytes, 1 packet and 1033 bytes.
- Packages log through `logging.getLogger("acb.<package>")`, because the table lets none of them import `capture`.
- Never log a ticket, a key, a password, a query string, or the body of a call on protocols `0x0A`, `0x0B` and `0x1D`. Log its size.
- Tests use `testplayer1` to `testplayer3`, addresses from `192.0.2.0/24` or loopback, and tickets signed with a key made in the test. The ticket in `internal/npticket/npticket_test.go` is a real one: do not copy it.
- Read each Go file named in a task in full. Its reasons go to `evidence`, a comment or `research/notes`. The Go code itself is not changed.
- All work is on the branch `python-step-2`. Before every commit: `python -m pytest`, `python -m mypy`, `python -m ruff check`, `python -m ruff format --check` and `python -m acb docs --check` pass.

## What was measured for this plan

On 2026-12-24, over the captures in `ref/captures` and on this PC. Task 2 records it in `research/notes/2026-12-24-transport-measurements.md`.

| Found | Consequence |
|---|---|
| After one `ConnectionResetError`, an asyncio UDP endpoint on Windows receives nothing more (Python 3.12.16 and 3.14.7). Any client that closes its socket causes one | A receiver thread per port, not `create_datagram_endpoint` |
| The client's CONNECT is always sequence 1, its data starts at 2 and goes up by 1. All 1,557 repeats had identical bytes | A sequence number identifies a request |
| The client acknowledges small unreliable replies too, and every acknowledgement repeats the fragment number of what it answers | Small replies can be resent until acknowledged |
| Both counters start at 1, and an acknowledgement does not say which one it means. 2,321 acknowledgements fit both a small reply and a fragment | The rule in Task 2. The Go server retires the fragment, which can lose it |
| The client buffers a reliable packet that is ahead of a gap and never delivers it (`0x146c408`) | A numbered fragment is never dropped, see Task 2 |
| The slowest acknowledgement of a fragment took 2.5 s, of 25,428 | 10 attempts, about 3 s, are enough but not by much. Live test 1 watches this |
| `Tracking` and the player are logged in at the same address at the same time | Identity belongs to a connection, not to an address |
| All 17 captures that go from sign-in to a session call `RetrieveGameSessionFromContact` first | It is answered in this step, although the design's list leaves it out |

## Review Focus

- **A client that crashes or is closed:** the server keeps receiving from everyone else. (Task 4)
- **A reply lost after its request was acknowledged:** it is sent again without running the request again. The client never repeats an acknowledged request, so it would hang. (Task 2)
- **Port 80 or 21030 already in use, usually by the Go server:** `serve` stops with one line that names the port, and leaves nothing open. (Task 9)
- **Two consoles that download at once, or one console that asks twice:** every download completes, and no fragments of two replies mix on one virtual port. (Tasks 2, 4 and 10)
- **A sign-in with an empty name or one that is too long:** it is refused, and no player is made. (Task 8)

## Files

| File | Holds |
|---|---|
| `src/acb/prudp/packet.py` (extend) | Encoding and sealing a packet |
| `src/acb/prudp/{inbox,outbox}.py` | One connection's received requests, and its replies until acknowledged |
| `src/acb/prudp/tickets.py` | Key derivation, tickets, the CONNECT challenge |
| `src/acb/prudp/transport.py` | `Transport` and `Connection`: SYN to DISCONNECT, without a socket |
| `src/acb/prudp/udp.py` | `UdpPort`: the socket, its receiver thread and its sender thread |
| `src/acb/config.py`, `acb.example.toml` | Settings |
| `src/acb/capture/{event_log,run_folder,traffic}.py` | Logs of a run, and writing `.acbcap` |
| `src/acb/storage/{database,players,statistics}.py` | SQLite, principals, starting statistics |
| `src/acb/formats/{cxb,scimitar,settings_archive,npticket,secp224k1}.py` | Settings archive and PSN ticket |
| `src/acb/builds/all.py` | Every build, and the calls of an unidentified one |
| `src/acb/services/*.py` | Dispatcher, `Caller`, one class per protocol |
| `src/acb/web/{listener,online_config}.py` | HTTP and the bootstrap reply |
| `src/acb/{app,check}.py`, `__main__.py` | `App`; commands `serve`, `check`, `simulate` |
| `src/acb/sim/{link,client,scenario}.py` | A lossy network, a client with the game's rules, the way to the menu |

---

### Task 1: Encoding packets

**Files:** Modify `src/acb/prudp/packet.py`, `src/acb/prudp/__init__.py`. Test: `tests/prudp/test_encode.py`. Read `internal/prudp/{packet,crypto,checksum}.go`.

**Interfaces:**
- Produces: `encode_packet(source: VPort, dest: VPort, type: PacketType, flags: Flag, *, session_id: int = 0, signature: int = 0, sequence: int = 0, connection_signature: int = 0, part: int = 0, payload: bytes = b"") -> bytes`; `checksum_matches(raw: bytes) -> bool`; `VPort.to_byte() -> int`; `rc4(key: bytes, data: bytes) -> bytes`; `FRAGMENT_SIZE = 963`.
- `payload` is plain. It is sealed as stored (a zero byte in front, never compressed: the archive does not shrink) and encrypted on the secure stream. An empty payload stays empty; SYN and the NAT stream are not sealed.

- [ ] **Step 1: Write the failing tests.**

```python
def test_captured_stored_packets_encode_to_the_same_bytes(captured_files):
    # every DATA packet, both directions, whose payload is stored
    assert encoded == raw

def test_round_trip(kind):  # SYN, CONNECT, DATA, PING, DISCONNECT; streams 3 and 5
    [(packet, raw)] = split(encode_packet(...))
    assert unseal(packet) == PAYLOAD and checksum_matches(raw)

def test_two_packets_in_one_datagram_need_a_size():  # HAS_SIZE on the first: both come back

@pytest.mark.parametrize("bad", [{"sequence": 0x10000}, {"part": 256}, {"signature": -1}])
def test_a_number_that_does_not_fit_is_an_encode_error(bad): ...

def test_a_payload_above_the_games_fragment_size_is_an_encode_error():  # 964 bytes
```

- [ ] **Step 2: Run** `python -m pytest tests/prudp/test_encode.py`. Expected: FAIL, `cannot import name 'encode_packet'`.
- [ ] **Step 3: Implement.** The checksum uses the existing `checksum`. `rc4` is the general form of the existing key stream function; the packet key stream stays precomputed.
- [ ] **Step 4: Run** the full checks. Expected: pass.
- [ ] **Step 5: Commit** `prudp: encode packets`.

### Task 2: One connection's inbox and outbox

**Files:** Create `src/acb/prudp/inbox.py`, `src/acb/prudp/outbox.py`, `research/notes/2026-12-24-transport-measurements.md`. Test: `tests/prudp/test_inbox.py`, `tests/prudp/test_outbox.py`. Read `internal/gateway/{reassemble,retransmit}.go` and their tests, and "Reliability" to the end of `docs/transport.md`.

**Interfaces:**
- Produces:

```python
MAX_REQUEST = 16 * 1024

class Inbox:
    def is_repeat(self, sequence: int) -> bool: ...
    def receive(self, sequence: int, part: int, payload: bytes) -> bytes | None:
        """A complete message, or None. Raises DecodeError for one it gives up."""

@dataclass(eq=False)
class Outgoing:
    reliable: bool
    part: int
    sequence: int              # the newest number of a small reply
    body: bytes = field(repr=False)
    attempts: int = 0          # how often it was sent again
    sent_at: float | None = None  # set when it really leaves

class Outbox:
    def queue(self, message: bytes) -> list[Outgoing]: ...
    def acknowledge(self, sequence: int, part: int) -> bool: ...
    def due(self, now: float, limit: int = 8) -> tuple[list[Outgoing], list[Outgoing]]:
        """What to send again, and what is given up after 10 attempts."""
    @property
    def waiting(self) -> int: ...
```

**Rules of the inbox**
- A payload with part 0 whose u32 length prefix equals its own length minus 4 is a whole message and comes out at once, whatever else is missing. Everything else is a fragment, kept by sequence number.
- A message is complete when consecutive sequence numbers, starting at a part 1, hold as many bytes as its prefix announces and end in part 0. So lost and swapped fragments are fine.
- A prefix above `MAX_REQUEST`, or more than `MAX_REQUEST` bytes held, gives everything held up with a `DecodeError`.
- It remembers the last 1024 sequence numbers. After 65535 comes 1.
- `capture/replay.py` is no model for this. It rebuilds recordings and gives up where a live server must recover.

**Rules of the outbox**
- Below 963 bytes: one unreliable packet, part 0. From 963 bytes: reliable fragments numbered from 1, the last 0. Numbers 1 to 65535, one counter for each kind.
- **Another rule than the design's:** a new long reply does not replace the one before it. It is numbered after it and waits behind it. The design took the replacement from the Go server, which needed it because a repeated request ran again; here it does not. Dropping a fragment that has a number would leave a gap, and the client would then deliver nothing more on that connection.
- A fragment is sent again with the same number. A small reply gets a new number each time, because the client drops an unreliable number that is behind (`0x146c664`), and any of its numbers acknowledges it. The Go server had the same effect by running the request again.
- An acknowledgement with a part other than 0 means a fragment. With part 0, if a last fragment waits under that number and a small reply has used it, neither is retired. Both are sent again. The small one is settled by its new number, and after that the old number can only mean the fragment.
- `due` skips what has no `sent_at` yet. A packet that is still in the sender's queue is not late.

- [ ] **Step 1: Write the failing tests.** One for each rule above. Exact cases:

```python
def test_a_captured_request_of_two_fragments():  # shape of 20260812-020939: 963 and 70 bytes, parts 1 and 0
def test_fragments_in_any_order(order):  # all 6 orders of 3 fragments give the same message, once
def test_a_whole_message_passes_a_gap():  # 5 is missing, 6 is whole: it comes out
def test_a_repeat_is_recognised_across_the_wrap():  # 65535, 1, 65535
def test_a_length_of_4_billion_is_refused_without_allocating():

@pytest.mark.parametrize(("size", "parts"), [(962, [0]), (963, [0]), (964, [1, 0]), (1926, [1, 0]), (1927, [1, 2, 0])])
def test_parts(size, parts):  # 963 is one reliable packet; 962 is unreliable

def test_fragment_256_is_numbered_0_and_the_message_goes_on():
def test_an_ambiguous_acknowledgement_loses_neither():
    # a last fragment and a small reply both numbered 3: acknowledge(3, 0) leaves waiting == 2;
    # after 0.3 s both are due and the small one is now 4: acknowledge(3, 0) still retires neither,
    # acknowledge(4, 0) retires the small one, and then acknowledge(3, 0) the fragment
def test_a_lost_small_reply_is_due_with_a_new_number():
def test_given_up_after_ten_attempts():
def test_at_most_eight_per_pass_and_only_those_count_as_attempts():
def test_a_second_long_reply_is_numbered_after_the_first_and_drops_nothing():
```

- [ ] **Step 2: Run** them. Expected: FAIL on the import.
- [ ] **Step 3: Implement** both modules, and write the note with the table above and how each number was counted.
- [ ] **Step 4: Run** the full checks. Expected: pass.
- [ ] **Step 5: Commit** `prudp: follow the requests and replies of a connection`.

### Task 3: Tickets and the CONNECT challenge

**Files:** Create `src/acb/prudp/tickets.py`. Test: `tests/prudp/test_tickets.py`. Read `internal/auth/{kerberos,servicedata}.go`, `internal/prudp/connect.go`, `docs/authentication.md`.

**Interfaces:**
- Consumes: `rc4`.
- Produces:

```python
FALLBACK_KEY = bytes.fromhex("9cb01d7a2c5a6c5bed12684569ae090d")

def derive_key(principal: int, password: bytes = b"PS3NPDummyPwd") -> bytes  # cached; 26 ms when not

@dataclass(frozen=True)
class Login:            # its repr shows no key
    principal: int
    name: str
    session_key: bytes

class TicketOffice:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None
    def issue(self, principal: int, name: str, target: int) -> bytes   # what the game receives
    def find(self, body: bytes) -> Login | None                        # None: unknown or expired

@dataclass(frozen=True)
class Challenge:
    ticket_body: bytes
    principal: int
    connection_id: int
    number: int
    verified: bool      # the HMAC is right for the key

def open_challenge(payload: bytes, key_for: Callable[[bytes], bytes]) -> Challenge  # DecodeError
def seal_challenge(login: Login, body: bytes, connection_id: int, number: int) -> bytes  # simulator
def open_ticket(ticket: bytes, principal: int) -> tuple[bytes, int, bytes]  # key, target, body; simulator
def challenge_answer(number: int) -> bytes  # u32 4, u32 number + 1, which wraps
```

- The ticket body is 32 random bytes, valid for 600 seconds and usable more than once. Expired logins are removed when the next is issued.
- A wrong HMAC is logged and does not refuse, because the Go server never checked it. `verified` tells `Transport` which it was.

- [ ] **Step 1: Write the failing tests.**

```python
@pytest.mark.parametrize(("principal", "key"), [
    (105, "7ce6e06ea5fb20081b92a9bd91defda9"),
    (65536, "b98e723080b2f80ccfd74495608a3ed3"),
    (65537, "b5bea6487e9d2d3dde3c2790aca8f9e5"),
])
def test_derived_key(principal, key):
    assert derive_key(principal).hex() == key

def test_the_game_can_open_its_ticket():     # open_ticket gives key, target 4096, a body of 32 bytes; 72 in all
def test_a_ticket_works_twice_and_not_after_ten_minutes():  # 599 s found, 601 s None
def test_challenge_round_trip():             # and answer(0xFFFFFFFF) == bytes.fromhex("0400000000000000")
def test_a_truncated_payload_is_a_decode_error(cut):  # every length from 0 to full - 1
def test_no_repr_shows_a_key():
```

- [ ] **Step 2: Run** them. Expected: FAIL on the import.
- [ ] **Step 3: Implement.** Compare HMACs with `hmac.compare_digest`, draw secrets with `secrets`.
- [ ] **Step 4: Run** the full checks. Expected: pass.
- [ ] **Step 5: Commit** `prudp: issue tickets and answer the challenge`.

### Task 4: The transport and its socket

**Files:** Create `src/acb/prudp/transport.py`, `src/acb/prudp/udp.py`. Test: `tests/prudp/test_transport.py`, `tests/prudp/test_udp.py`. Read `internal/gateway/{handshake,rmc,server,reap,principal}.go` and their tests, and all of `docs/transport.md`.

**Interfaces:**
- Consumes: Tasks 1 to 3.
- Produces:

```python
Address = tuple[str, int]

class Connection:                 # one address and one client virtual port
    address: Address
    vport: VPort
    principal: int                # 0 until known
    name: str
    context: Any                  # belongs to the handler

class Handler(Protocol):
    def opened(self, connection: Connection) -> None: ...         # after each SYN
    def identified(self, connection: Connection) -> None: ...     # after a CONNECT with a principal
    def message(self, connection: Connection, data: bytes) -> bytes | None: ...
    def closed(self, connection: Connection, reason: str) -> None: ...

class Link(Protocol):
    def send(self, address: Address, data: bytes, packet: Outgoing | None = None) -> None: ...
    def send_paced(self, address: Address, vport: VPort, packets: list[tuple[bytes, Outgoing]]) -> None: ...
    def drop(self, address: Address, vport: VPort) -> int: ...    # after a SYN or a close only

class Transport:
    def __init__(self, handler: Handler, link: Link, *, address: str, port: int,
                 tickets: TicketOffice, enforce: bool) -> None: ...
    def receive(self, data: bytes, address: Address, now: float) -> None: ...
    def tick(self, now: float) -> None: ...                       # called every 100 ms

class PortBusy(OSError): ...

class UdpPort:                    # a Link
    def __init__(self, host: str, port: int, *, pace: float = 0.002,
                 tap: Callable[[bool, Address, bytes], None] | None = None) -> None: ...  # PortBusy
    number: int                   # the real port, also when 0 was asked for
    def start(self, deliver: Callable[[bytes, Address], None]) -> None: ...
    def close(self) -> None: ...  # joins both threads
```

**Rules of `Transport`**
- Drop a datagram above 4096 bytes. Take at most 8 packets, one at a time from `split`, and keep the good ones before a bad one. Drop a packet with a wrong checksum: the client sends it again. Drop and log USER, ROUTE and RAW.
- An acknowledgement goes to the outbox of its *source* virtual port and is never answered.
- SYN: forget that connection alone, `link.drop` it, and offer a signature. Signatures count up from `0x12345678`.
- CONNECT: store the client's signature, answer with it. Without a payload there is no challenge. A CONNECT for an unknown connection opens one, as in Go. A repeated CONNECT gets the same answer and resets nothing.
- DATA and PING on a connection without a stored signature are dropped, never acknowledged, and logged once per connection. DISCONNECT is always answered, then the connection is closed.
- DATA is acknowledged first, then decoded, then given to the handler. A reliable repeat is acknowledged and goes no further, since the outbox is still sending its reply if that is needed.
- An acknowledgement mirrors ports, session id, sequence and **part**, and carries the client's signature. If none is stored it carries `port << 16 | IPv4 of address`. A CONNECT with another signature than that gets a warning.
- Identity follows "Login and tickets" in the design: ticket found and same principal; found and different; not found, with `FALLBACK_KEY`. `enforce` decides the last two.
- 60 seconds of silence closes a connection, checked every 10 seconds. That is routine for `Tracking`, so it is logged at INFO.
- An exception from the handler is logged and does not stop the port.
- When a connection closes, one line gives its calls, packets sent again and packets given up. It is a WARNING if any were given up or still waiting.

**Rules of `UdpPort`**
- The receiver thread blocks in `recvfrom` with a buffer of 65535 bytes and calls `deliver`. Any `OSError` but the one from closing is counted and it goes on.
- The sender thread sends what `send` was given at once. Every `pace` seconds it sends one waiting packet for each address, in order. So one address has one fragmented reply on its way at a time, and others do not wait for it. It waits with `time.sleep`.
- Packets sent again go through `send_paced` too. The sender sets `Outgoing.sent_at` when the packet leaves.

- [ ] **Step 1: Write the failing `Transport` tests** with a fake `Link` and an explicit clock. Port the cases of `handshake_test.go`, `reap_test.go` and `principal_test.go`, and add:

```python
def test_a_repeated_request_runs_once():             # handler called once, acknowledged twice
def test_a_syn_resets_only_its_own_port():           # 14 restarts, 15 keeps its counters and queue
def test_tracking_and_player_at_one_address_keep_their_own_names():
def test_both_ports_can_be_the_player(port):         # 14 and 15
def test_an_unknown_connection_is_never_acknowledged(kind):  # DATA, PING: nothing sent
def test_a_repeated_connect_does_not_reset():
def test_identity(trust, ticket, claimed, expected): # the 6 cases of the design
def test_a_datagram_of_nine_packets_runs_eight():
def test_an_acknowledgement_repeats_the_part():
def test_a_reply_goes_out_again_without_running_the_request():  # request acknowledged, reply lost
```

- [ ] **Step 2: Write the failing `UdpPort` tests** on loopback.

```python
def test_it_still_receives_after_a_client_is_gone():
    # three times: a client sends, closes its socket, the server sends three packets to it.
    # Then a new client's packet must arrive. This is the failure that asyncio has.
def test_an_oversized_datagram_does_not_stop_it():
def test_43_paced_packets_take_at_least_80_ms_and_keep_their_order():
def test_an_acknowledgement_passes_a_download():     # send() during 43 paced packets leaves first
def test_two_addresses_download_side_by_side():      # neither waits for the other's last packet
def test_drop_forgets_what_is_queued():
def test_a_taken_port_raises_port_busy_with_its_number():  # on Windows without SO_REUSEADDR, which would share it
def test_close_ends_both_threads():
```

- [ ] **Step 3: Run** both files. Expected: FAIL on the import.
- [ ] **Step 4: Implement** both modules.
- [ ] **Step 5: Run** the full checks, and `python -m pytest tests/prudp/test_udp.py` ten times in a row. Expected: pass each time.
- [ ] **Step 6: Commit** `prudp: serve connections over UDP`.

### Task 5: Settings, logs and storage

**Files:** Create `src/acb/config.py`, `acb.example.toml`, `src/acb/capture/{event_log,run_folder,traffic}.py`, `src/acb/storage/{__init__,database,players,statistics}.py`. Test: `tests/test_config.py`, `tests/capture/test_logs.py`, `tests/storage/test_storage.py`. Model: expedition's `config.py`, `capture` and `storage`. Read `internal/store/store.go` for how a principal is made, and `internal/gateway/capture.go`.

**Interfaces:**
- Produces:

```python
@dataclass(frozen=True)
class Config: ...                  # one attribute per setting below, paths as Path
class ConfigError(ValueError): ...
def load_config(path: Path | None) -> Config   # None: ./acb.toml if it exists, else the defaults

class RunFolder:                   # runs/<date>-<time>
    @classmethod
    def create(cls, runs: Path, now: datetime) -> RunFolder: ...
    path: Path
def start_event_log(folder: Path, level: str) -> None    # console and events.log
def stop_event_log() -> None

class TrafficLog:                  # an .acbcap that `python -m acb decode` reads
    def __init__(self, path: Path) -> None: ...
    def record(self, inbound: bool, address: tuple[str, int], data: bytes) -> None: ...  # any thread
    def close(self) -> None: ...

class Database:
    def __init__(self, path: Path | None) -> None: ...   # None: ":memory:"
    players: Players
    statistics: Statistics
    def close(self) -> None: ...
class Players:
    def principal_for(self, name: str, *, starting_xp: int = 0) -> int: ...  # made on first sight, from 65536
    def name_of(self, principal: int) -> str | None: ...
class Statistics:
    def of(self, principal: int) -> dict[tuple[int, int], int]: ...  # (statistic, part) to value
```

| Setting | Default | |
|---|---|---|
| `server.address` | `"127.0.0.1"` | IPv4 the game is told to use; `0.0.0.0` is refused |
| `server.listen` | loopback if `address` is, else `"0.0.0.0"` | |
| `server.login_port`, `secure_port`, `http_port` | 21030, 21031, 80 | all different |
| `server.assets` | `"runtime/assets"` | settings trees, privacy text, public key |
| `server.log_level`, `server.runs` | `"INFO"`, `"runs"` | |
| `server.traffic_log` | `false` | the file holds tickets and passwords; the example says so |
| `server.ticket_trust` | `"off"` | or `"log"`, `"enforce"` |
| `server.fragment_pace_ms` | 2 | 1 to 20; to be removed after live test 1 |
| `rpcs3.peer_port_remap` | `false` | 3658 becomes 3659 |
| `game.starting_xp` | 1000 | see Task 8 |

- [ ] **Step 1: Write the failing tests.** Settings: the example file equals the defaults; an unknown table or key, a wrong type, `true` for a number, equal ports and `0.0.0.0` are each a `ConfigError` that names the setting. Logs: control characters in a name are escaped; a second run in the same second gets its own folder; a `TrafficLog` written from two threads reads back with `read_capture` and `problem is None`. Storage: the first two names get 65536 and 65537, a name keeps its number, `starting_xp=1000` gives `{(1, 1): 1000}` once, and `user_version` is 1.
- [ ] **Step 2: Run** them. Expected: FAIL on the import.
- [ ] **Step 3: Implement.** Tables `players` and `statistics` only; the other tables of the design come in step 4. The connection is used by the event loop's thread alone.
- [ ] **Step 4: Run** the full checks. Expected: pass.
- [ ] **Step 5: Commit** in two parts: `config: read acb.toml`, then `capture, storage: logs of a run and the first two tables`.

### Task 6: The settings archive

**Files:** Create `src/acb/formats/{cxb,scimitar,settings_archive}.py`. Test: `tests/formats/test_settings_archive.py`. Delete `protos/{cxb_archive,scimitar_container}.ksy`. Modify `src/acb/messages/persistent_store.py`, whose evidence names one of them, and `protos/README.md`. Read `internal/cxb`, `internal/scimitar`, `internal/settings/build.go`.

**Interfaces:**
- Produces: `cxb.build(blocks: Sequence[tuple[str, bytes]]) -> bytes`; `cxb.parse(data: bytes) -> list[tuple[str, bytes]]`, which checks the trailer's CRC and raises `BadArchive`; `scimitar.pack(document: bytes) -> bytes`; `scimitar.unpack(data: bytes) -> bytes`; `build_settings_archive(folder: Path) -> bytes`.

- [ ] **Step 1: Write the failing tests.** The hashes come from the Go server's own builder, run on 2026-12-24.

```python
@pytest.mark.parametrize(("name", "size", "sha1"), [
    ("gamesettings_C50049_D50041_S6155", 33499, "aae1a90c17b767f47fb05fd3329c754fc001ee9f"),
    ("gamesettings_C60257_D50041_S6155", 55360, "c728e5398b2736a54698d76b3b881afb90aa795b"),
])
def test_same_bytes_as_the_go_server(name, size, sha1): ...

def test_every_block_unpacks_to_its_document():
def test_stored_chunks_unpack():             # flag 0: a header of 5 bytes, no checksum
def test_a_wrong_trailer_or_a_cut_archive_is_refused():
```

- [ ] **Step 2: Run** them. Expected: FAIL on the import.
- [ ] **Step 3: Implement**, including the compressor of `lzss_compress.go`, choice for choice.
- [ ] **Step 4: Move what the two `.ksy` files say** and the code does not into comments or `docs/game-data.md`, then delete them and run `python -m acb docs`. Run `git grep -n "cxb_archive\|scimitar_container"`. Expected: only notes, plans, the findings log and Go files.
- [ ] **Step 5: Run** the full checks, and time one build of the 1.0 archive. Expected: pass, and under 10 seconds, since it runs at each start. Write the time in the report.
- [ ] **Step 6: Commit** `formats: build the settings archive`.

### Task 7: PlayStation Network tickets

**Files:** Create `src/acb/formats/{npticket,secp224k1}.py`. Test: `tests/formats/test_npticket.py`. Delete `protos/npticket.ksy` and `protos/README.md`, the last tracked files there. Modify `src/acb/messages/secure.py`, whose evidence names the first, and `Makefile`, `README.md`, `docs/README.md` and `.gitignore` where they name the folder. Read `internal/npticket/*.go`.

**Interfaces:**
- Produces:

```python
class Trust(StrEnum): OFF = "off"; LOG = "log"; ENFORCE = "enforce"
class Signature(StrEnum):          # each value is its name in lower case
    UNCHECKED; VALID; INVALID; UNSIGNED; FOREIGN_ISSUER
class BadTicket(ValueError): ...

@dataclass(frozen=True)
class NpTicket:                    # its repr shows only the issuer
    online_id: str
    account_id: int
    service_id: str
    issuer: str
    expires: datetime | None
    signed_bytes: bytes
    signature: bytes
    @classmethod
    def from_login_data(cls, data: bytes) -> NpTicket: ...   # the SonyNPTicket contents

class TicketChecker:
    def __init__(self, trust: Trust, key_file: Path) -> None: ...  # BadTicket if trust needs a key it cannot read
    def check(self, ticket: NpTicket) -> Signature: ...
    def admits(self, result: Signature) -> bool: ...  # only ENFORCE refuses, and only INVALID and UNSIGNED
```

- [ ] **Step 1: Write the failing tests.** The test makes a key pair and signs a ticket for `testplayer1` with SHA-224, using `secp224k1.py`'s point arithmetic. Then: it is `VALID`; one changed byte in the body, in `r` or in `s` is `INVALID`; `r = 0` and `s = n` are `INVALID`; an empty issuer is `UNSIGNED`; issuer `np` is `FOREIGN_ISSUER` and admitted under `ENFORCE`; every cut of the ticket is a `BadTicket`; a key on another curve is refused; the tracked `ticket_public.pem` loads. One test reads real tickets from the captures if there are any, and prints nothing about them if it fails.
- [ ] **Step 2: Run** them. Expected: FAIL on the import.
- [ ] **Step 3: Implement**, with plain integers and `pow(x, -1, p)`. The file is `<assets>/ticket_public.pem`.
- [ ] **Step 4: Move what `npticket.ksy` says** and the code does not, then delete both files, as in Task 6. The generated `.py` files in `protos/` are ignored by git: leave them and name them in the report.
- [ ] **Step 5: Run** the full checks. Expected: pass.
- [ ] **Step 6: Commit** `formats: read PSN tickets and check their signature`.

### Task 8: The services on the way to the menu

**Files:** Create `src/acb/builds/all.py`, `src/acb/services/{__init__,dispatcher,caller,authentication,secure,settings,account,news,players,lobby}.py`. Test: `tests/services/test_dispatcher.py`, `tests/services/test_menu.py`, `tests/services/test_against_go.py`. Read the Go service of every call below, and `docs/services.md` for each.

**Interfaces:**
- Consumes: message classes of step 1, `Database`, `TicketChecker`, `build_settings_archive`.
- Produces:

```python
# builds/all.py
ALL_BUILDS: tuple[GameBuild, ...]            # (v1_00.BUILD,) for now
UNIDENTIFIED: CallSet                        # 1.0 plus calls that only later builds have
def build_for_archive(name: str) -> GameBuild | None   # without regard to case

@dataclass
class Session:                               # one address on the secure port
    build: GameBuild | None = None

@dataclass
class Caller:                                # one connection
    address: tuple[str, int]
    session: Session
    principal: int = 0
    name: str = ""

class CallRefused(Exception):
    def __init__(self, code: int) -> None: ...

def handles[T: Request](kind: type[T]) -> ...  # as in expedition
class Service: ...                             # base class of every service
class Dispatcher:
    def __init__(self, services: Sequence[Service]) -> None: ...
    def handles(self, request: type[Request]) -> bool: ...
    def answer(self, data: bytes, caller: Caller) -> bytes | None: ...  # None: nothing to say

@dataclass(frozen=True)
class SecureServer:
    address: str
    port: int
    principal: int = 4096

def menu_services(*, database: Database, secure_server: SecureServer,
                  issue_ticket: Callable[[int, str, int], bytes], checker: TicketChecker,
                  archives: Mapping[str, bytes], privacy: str, starting_xp: int,
                  remap_peer_port: bool) -> list[Service]: ...
```

**Rules of the dispatcher**
- The calls are those of `caller.session.build`, or `UNIDENTIFIED`. Replies and errors from a client are logged and not answered. Undecodable envelopes too.
- An unknown call, a known one without a handler, a `ServerRequest` from a client, parameters that cannot be read and any exception in a handler are logged and answered with `ErrorEnvelope(code=0x80010009)`. `CallRefused` answers with its own code. Leftover bytes are logged and the call is run.
- Logged bodies follow the Global Constraints: protocols `0x0A`, `0x0B` and `0x1D` give only a size, also in the message of an exception.

**Replies.** The layouts are the classes; these are the values.

| Call | Reply |
|---|---|
| `Login`, `LoginEx` | `result=0x00010001`, the principal, a ticket for 4096, URL `prudps:/address=<address>;port=<secure port>;CID=1;PID=4096;sid=1;stream=3;type=2`, everything else empty. `Tracking` is principal 105. Sets the caller. A name that is empty or longer than 16 characters: `CallRefused(0x80030064)` |
| `RequestTicket` | A ticket for the caller. Not logged in, or another source than the caller and 0: `CallRefused(0x80010009)` |
| `Register`, `RegisterEx` | `result=0x00010001`, a random connection id that is never 0, and the client's first URL with the address and port we saw, `type=3`, and `stream=3` if it had none. Unknown keys stay. Forgets `session.build`. Checks the ticket; a refused one is ignored and registration goes on |
| `GetFileListOnGameStorage`, `GetItem` | Set `session.build` from the archive name. The size and bytes of that archive. An unknown `gamesettings_*.cxb`: the list says size 0, `GetItem` is refused with `0x80010009`, and the log has an ERROR with the name. Any other name: size 0, and empty contents with `success=True` |
| `SetLocaleCode` | Empty |
| `GetNewsChannel` | As `getNewsChannel` in `news.go`: id 2, owner the caller, at most 64, policy 9, flags 1, `Description`, `Name`, `UbiNews`, `en-US`, not subscribable |
| `GetChannelsByTypes` | Empty list |
| `GetNumberOfNews`, `GetNewsHeaders`, `GetNewsMessages` | One item, `Welcome to Ubisoft news channel`, dated a day ago, for recipient (2, 2) only; no string empty. `docs/services.md` has the header. Step 4 reads `news.json` |
| `ReadPlayerStats` | For each name (none: the caller) every part that was asked for, in its order, with `type_tag=1` everywhere and the value from `Statistics`, 0 if there is none. `write_policy` 0 on statistic 1, else 2 |
| `GetPrivileges`, `GetRewards`, `RetrieveGameSessionFromContact` | Empty list |
| `LookupSceNpIds` | 36 bytes for each principal with a name: 16 of name, the rest 0. Others are left out |
| `GetTagConfiguration` | `is_vip=True` |
| `GetAccount` | An account whose id is `f"{pid:08x}-0000-4000-8000-{pid:012x}"` and all else empty, `exists=False` |
| `LinkAccount` | `CallRefused(0x80090004)` |
| `CreateAccount` | An empty account and problem 5: accounts come in step 4 |
| `GetTOS` | The privacy text three times. Never empty: an empty text crashed the game. Without a file, `This server publishes no privacy statement.` |
| `ValidateUsername`, `ValidateEmail`, `GetCountryList` | Empty lists |
| `ValidatePassword` | Problem 7 if it contains the username, else no problem |

About two of these:
- **`0x1D`.** The design asks for nine methods. The audit of step 1 found that no 1.0 program can send method 2, and its request has no known layout. So the test is that every `0x1D` class in the call set has a handler, which is eight, and method 2 is answered as an unknown call.
- **`starting_xp`.** The notes disagree on whether statistics that are all 0 reload the lobby (`docs/services.md`), or whether an earlier wrong type tag did (`docs/field-semantics.md`). 1000 is safe under both. Live test 1 can settle it.

- [ ] **Step 1: Write the failing dispatcher tests**, one for each rule, among them:

```python
def test_every_account_call_has_a_handler():
    calls = [c for c in v1_00.BUILD.calls if c.protocol == Protocol.UBI_ACCOUNT_MANAGEMENT]
    assert len(calls) == 8 and all(dispatcher.handles(c) for c in calls)
def test_a_server_request_from_a_client_is_refused():   # InitiateProbe
def test_no_password_is_logged(caplog):
    # LinkAccount with "hunter2 secret": normal, with a byte cut off, and with a handler that raises
def test_a_failing_handler_answers_with_an_error_and_the_next_call_works():
```

- [ ] **Step 2: Write the failing service tests**, one for each row of the table, with its exact values, and one for each refusal in it. After a refused name, `players` is empty.
- [ ] **Step 3: Write the failing comparison with the Go server.** For each call in the table, take the newest captured request that has a reply and compare our reply with it, decoded. `DIFFERENCES` maps a reply class to the fields that may differ and why, such as ticket, connection id, address, date, account and statistics. A difference that is not listed fails. The test is skipped without captures and never prints a captured value.
- [ ] **Step 4: Run** all three. Expected: FAIL on the import.
- [ ] **Step 5: Implement.** Archives are built by the caller, never in a handler.
- [ ] **Step 6: Run** the full checks. Expected: pass.
- [ ] **Step 7: Commit** in two parts: `services: dispatch calls to handlers`, then `services: answer the calls on the way to the menu`.

### Task 9: The bootstrap reply, `App`, `serve` and `check`

**Files:** Create `src/acb/web/{__init__,listener,online_config}.py`, `src/acb/app.py`, `src/acb/check.py`. Modify `src/acb/__main__.py`. Test: `tests/web/test_online_config.py`, `tests/test_app.py`, `tests/test_check.py`. Read `internal/onlineconfig/service.go` and its tests, `docs/bootstrap.md`, and `cmd/acbserver/main.go` for the order of starting.

**Interfaces:**
- Consumes: everything above.
- Produces: `online_config(address: str, login_port: int) -> bytes`; `HttpListener(host: str, port: int, routes: Mapping[str, Callable[[Mapping[str, str]], Response]])` with `start()`, `stop()` and `port`; `App(config: Config)` as an async context manager with `login_port`, `secure_port`, `http_port` and `run_folder`; `StartError`; `serve(config: Config)`; `check(config: Config) -> list[str]`, the problems found.

- [ ] **Step 1: Write the failing bootstrap tests.** `GET /OnlineConfigService.svc/GetOnlineConfig` gives status 200, `application/json; charset=utf-8` and a body with exactly the names, order and values of `entries("")` in `service.go`, starting with:

```python
b'[{"Name":"SandboxUrlPS3","Values":["prudp:/address=192.0.2.10;port=21030"]},'
```

There is no space after `:` or `,` and no `\/`. A request without a ticket gets the same. Other paths are 404. The log has whether `onlineConfigID` is the single-player or multiplayer one of `docs/bootstrap.md`, and never the query.

- [ ] **Step 2: Write the failing `App` tests.**

```python
async def test_it_serves_http_and_both_udp_ports():      # all ports 0, on loopback
async def test_a_busy_port_is_named_and_nothing_stays_open(which):  # each of the three ports
async def test_stopping_leaves_no_thread():              # threading.enumerate() as before
async def test_a_ticket_from_the_login_port_opens_the_secure_port():
async def test_the_traffic_log_replays():                # traffic_log on: Replay finds the Login call
```

- [ ] **Step 3: Run** them. Expected: FAIL on the import.
- [ ] **Step 4: Implement.** Logs open first, then the archives of `ALL_BUILDS` are built, then the ports open. `App` owns one `TicketOffice` for both ports, and maps `Connection.context` to `Caller`. `UdpPort.start` gets a function that hands datagrams to the event loop with `call_soon_threadsafe`. HTTP runs on its own thread and only reads fixed bytes in this step.
- [ ] **Step 5: `check`** reports: settings that cannot be read, a missing settings tree, ports in use, a public key that is needed and missing, and that anyone can log in under any name while `ticket_trust` is `off`. It exits with 1 only for what would stop `serve`.
- [ ] **Step 6: Run** the full checks, then `python -m acb check` and `python -m acb serve` once by hand, stopped with Ctrl-C. Expected: `server started` with three ports, then `server stopped`, exit code 0.
- [ ] **Step 7: Commit** in two parts: `web: answer the bootstrap request`, then `app: serve and check`.

### Task 10: The simulated player

**Files:** Create `src/acb/sim/{__init__,link,client,scenario}.py`. Modify `src/acb/__main__.py`. Test: `tests/sim/test_client.py`, `tests/sim/test_reach_menu.py`. Read `cmd/tools/internal/prudpclient/client.go` and the table "What the client itself does" in `docs/transport.md`.

**Interfaces:**
- Consumes: `encode_packet`, `split`, `unseal`, `open_ticket`, `seal_challenge`, `App`.
- Produces: `LossyLink(loss: float, duplicate: float, reorder: float, seed: int)`, applied in both directions; `SimulatedClient(host: str, port: int, link: LossyLink, vport: int = 15)` with `connect(ticket=None)`, `call(request: Request) -> Reply`, `close()` and `vanish()`; `async reach_menu(server: ServerAddress, link: LossyLink, report: Callable[[str], None], name: str = "testplayer1") -> None`; `ScenarioFailed`.

**The client is as strict as the game**, or it proves nothing:
- It drops packets with another signature than `port << 16 | IPv4`, unreliable ones behind the expected number, and reliable ones already seen. It delivers reliable ones only in order.
- It has at most 8 requests waiting. It sends one again after 250 ms, then later each time, and gives up after 20 attempts.
- It never repeats a request that was acknowledged. A call without a reply after 15 seconds is a `ScenarioFailed` that names the call.
- A SYN and its answer are never delivered late: the game could not tell that from a restart either.

- [ ] **Step 1: Write the failing client tests** against a scripted server, one for each rule. Then a test that each rule matters: with a server that stamps a wrong signature, mixes the two counters, or acknowledges and never replies, `call` fails.
- [ ] **Step 2: Write the failing scenario tests.**

```python
MENU = [RegisterEx, GetFileListOnGameStorage, GetItem, SetLocaleCode, GetNewsChannel,
        GetChannelsByTypes, GetNewsHeaders, GetNewsMessages, ReadPlayerStats, LookupSceNpIds,
        RetrieveGameSessionFromContact]          # the multiplayer program, in captured order
SINGLE_PLAYER = [GetAccount, GetPrivileges, GetRewards, GetTagConfiguration, GetNumberOfNews]

async def test_reach_menu():                    # HTTP, Login on 14 as Tracking and on 15, RequestTicket, MENU
@pytest.mark.parametrize("seed", range(10))
async def test_reach_menu_under_loss(seed):     # 20 % lost, 5 % doubled, 10 % swapped: archive sha1 of Task 6
async def test_two_players_download_at_once():
async def test_asking_for_the_archive_twice():  # the second GetItem while the first is on its way: both complete
async def test_a_player_that_vanishes_does_not_disturb_the_other():
async def test_a_restarted_server_does_not_acknowledge_the_old_connection():  # then a new sign-in works
async def test_an_unknown_version_is_refused(): # gamesettings_C60257_D50041_S6155.cxb
```

- [ ] **Step 3: Run** them. Expected: FAIL on the import.
- [ ] **Step 4: Implement**, with `python -m acb simulate [--server ADDRESS] [--loss 0.2] [--seed 1]`. Without `--server` it starts its own `App` on free ports. It prints a line per step and says "simulated".
- [ ] **Step 5: Run** the full checks, and `python -m acb simulate --loss 0.2 --seed N` for N from 1 to 50. Expected: 50 passes. A failure is a bug to find with superpowers:systematic-debugging, not a reason to loosen the client.
- [ ] **Step 6: Commit** `sim: a player that reaches the menu under packet loss`.

### Task 11: Live test 1

This needs the owner and the game. Everything before it is done first, and the whole branch has been reviewed.

**Files:** Create `research/notes/live-test-1.md`. Modify `research/notes/open-questions.md`, `README.md` (how to start the Python server, marked as not finished).

- [ ] **Step 1: Write the note** with these steps, then give them to the owner.
  1. Stop the Go servers. In `acb.toml` set `server.address` to this PC's address as RPCS3 reaches it, and `traffic_log = true`.
  2. `python -m acb check`, then `python -m acb serve`.
  3. RPCS3, Settings, Network: internet `Connected`, PSN status `RPCN`, IP swap list `onlineconfigservice.ubi.com=<address>`.
  4. Start 1.0 without title updates and open multiplayer. Wait at the menu for two minutes.
  5. Stop the server for ten seconds and start it again. Watch whether the game finds it again; the notes say about 40 seconds.
  6. Leave multiplayer, then quit the game.
  7. Optional: set `game.starting_xp = 0`, restart the server and open multiplayer again. This settles the question about zeros.
- [ ] **Step 2: Read the run with the owner.** It passes when the menu opens, `GetItem` was answered in full, no packet was given up, no known call was without a handler, and the game did not sign in again by itself. `python -m acb decode` on the traffic log shows the order of calls. Every unknown or unhandled call goes to `open-questions.md`.
- [ ] **Step 3: If the download fails**, change only `fragment_pace_ms`, first to 1 and then to 3, and record each result before changing anything else.
- [ ] **Step 4: Record** date, what was shown and what was not, without online IDs or tickets. If it passed, make 2 ms a constant and remove the setting. Commit `research: record live test 1`.

## Not in this step

- The server's own calls, NAT, sessions and cleaning up after a player who left: step 3. `Handler.closed` is where that will attach.
- A database file, `news.json`, accounts, privileges, holding a principal to its PSN account, and the start-up check of edited settings documents (`internal/settings/validate.go`): step 4.
- Uplay content and the session token in the bootstrap reply: step 5.
- Removing the PC archive, which the Go server still serves, and Docker: step 6.
- Version 1.05 and its own evidence object in `acb.evidence`: step 7. Until then its archive is refused.

## Done when

- `python -m acb simulate --loss 0.2` passes for 50 seeds, and two players can download at once.
- The archive has the same bytes as the Go server's.
- Every call in Task 8 is compared with the Go server's captured reply, and each difference has a reason.
- The real game reaches the multiplayer menu, recorded in `research/notes/live-test-1.md`.
