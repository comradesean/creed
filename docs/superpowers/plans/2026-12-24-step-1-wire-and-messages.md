# Step 1: Protocol Audit, Wire Types and Messages Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every call the 1.0 programs can make is a Python class that replays our captures byte for byte, or is listed as open with what would settle it.

**Architecture:** `acb.wire` reads and writes ordered, variable-length fields declared on classes. `acb.prudp.packet` and `acb.rmc` unwrap packets and calls. `acb.messages` holds one module per protocol, `acb.builds.v1_00` lists them, and the reference document is generated from them. No server runs in this step.

**Tech Stack:** Python 3.12+, standard library only. Development: pytest, mypy (strict), ruff. Analysis scripts may use capstone.

**Spec:** `docs/superpowers/specs/2026-12-24-python-rewrite-design.md`

## Global Constraints

- Python 3.12 or newer. No runtime dependencies.
- The package is `acb`, in `src/acb`, run as `python -m acb`. Line length 100.
- Everything on the wire is little endian. Text is Latin-1.
- Every field has `evidence`: an address or a capture. An address names its program and version when it is not the 1.0 multiplayer program.
- `meaning` is `confirmed`, `hypothesis` or `unknown`. A name taken from an outside source (`ref/acb-rdv`, other games) is a `hypothesis`.
- Never write a layout from a guess. What cannot be settled goes in `research/notes/open-questions.md`.
- No captures, tickets, online IDs, databases or further game files enter git. Tests use `testplayer1` to `testplayer3`.
- No tool-attribution footers in commits.
- zlib output that must match an original file comes from `acb.formats.deflate`, never from Python's `zlib`.
- The Go code is not changed. All work is on `python-rewrite`.
- Before every commit: `python -m pytest`, `python -m mypy`, `python -m ruff check`, `python -m ruff format --check` all pass.

## Review Focus

- **No capture folder (fresh clone):** replay tests skip with a message that names the setting. They do not fail or pass silently. (Task 4)
- **A capture cut off mid-record, or without a header:** the complete records are still used and the file is reported by name. Two of our 124 files have no header. (Task 4)
- **A list count of 4 billion in a short message:** a `DecodeError` at once, with no large allocation. (Task 2)
- **A string whose length is 0, which is malformed, and one with bytes above 0x7F:** the first is a `DecodeError` and not a crash, the second encodes back to the same bytes. (Tasks 2 and 6)
- **Random bytes in fields the game never sets,** such as the 16 stale bytes in a submitted statistic: kept as raw integers, because a float would not survive as NaN. (Task 8)

## Files

| File | Holds |
|---|---|
| `pyproject.toml`, `CONVENTIONS.md`, `src/acb/py.typed` | Project setup and house rules |
| `src/acb/formats/deflate.py` | Byte-exact stock zlib compression |
| `src/acb/wire/{errors,reader,fields,record}.py` | Field descriptors and `Record` |
| `src/acb/prudp/packet.py` | One packet: header, checksum, unsealing |
| `src/acb/rmc/{envelope,call,protocols}.py` | Call envelope; `Request`, `Reply`, `CallSet`; protocol numbers |
| `src/acb/capture/{files,replay}.py` | `.acbcap` reader, reassembly, matching replies to requests |
| `src/acb/messages/*.py` | One module per protocol, plus `common.py` for shared records |
| `src/acb/builds/{base,v1_00}.py` | `GameBuild` and version 1.0 |
| `src/acb/{docs,__main__}.py` | Reference generator; commands `docs` and `decode` |
| `research/tools/`, `research/notes/` | Program scanners and dated findings |

---

### Task 1: Project setup and byte-exact zlib

**Files:**
- Create: `pyproject.toml`, `CONVENTIONS.md`, `src/acb/__init__.py`, `src/acb/py.typed`, `src/acb/formats/__init__.py`, `src/acb/formats/deflate.py`
- Delete: `research/prototypes/zlib_exact/` (its content moves here)
- Test: `tests/formats/test_deflate.py`

**Interfaces:**
- Produces: `compress(data: bytes, level: int = 6) -> bytes`. Levels 1 to 9; any other level raises `ValueError`.

- [ ] **Step 1: Set up the project.** `pyproject.toml` as in expedition, with name `acb-server`, package `acb`, and `dev = ["pytest", "mypy", "ruff"]`. `CONVENTIONS.md` is expedition's, with `uc3` replaced by `acb`, the `tlou_factions` section replaced by "facts from `ref/acb-rdv` or other games are hypotheses, never evidence", and addresses referring to the 1.0 multiplayer program by default. Add `.venv/`, `__pycache__/`, `/acb.toml`, `/data/` and `/runs/` to `.gitignore`. Create the environment with `uv venv` and `uv pip install -e ".[dev]"`.
- [ ] **Step 2: Write the failing tests.** Copy the 18 hashes from `internal/zlibexact/zlibexact_test.go` into `HASHES`, and its generated inputs into `INPUTS`.

```python
@pytest.mark.parametrize(("name", "level"), [(n, l) for n in HASHES for l in HASHES[n]])
def test_matches_stock_zlib(name, level):
    assert sha1(compress(INPUTS[name], level)).hexdigest() == HASHES[name][level]

@pytest.mark.parametrize("size", [1, 2, 3, 257, 258, 259, 261, 262, 263, 16382, 16383, 16384,
                                  32505, 32506, 32507, 65274, 65275, 65536])
def test_matches_the_go_reference_at_edges(size):  # window, match and block limits
    assert sha1(compress(two_letter_text(size), 6)).hexdigest() == EDGE_HASHES[size]

def test_rebuilds_the_original_package():  # skipped when the file is missing
    packed = PACKAGE.read_bytes()
    assert sha1(packed).hexdigest() == "8414b692172d214638f382cae2429a60e60eef51"
    assert compress(zlib.decompress(packed), 6) == packed

def test_rejects_level_0():
    with pytest.raises(ValueError):
        compress(b"x", 0)
```

  `PACKAGE` is `runtime/assets/uplay/package-original/Main.pkz.cpf`. `two_letter_text(n)` is `bytes(Random(n).choice(b"ab") for _ in range(n))`. Get `EDGE_HASHES` once from the Go reference with `reference.go.txt` in the prototype folder, placed for the run in a scratch clone. Do not take them from the Python port.
- [ ] **Step 3: Run them.** `python -m pytest tests/formats -v`. Expected: FAIL, no module `acb.formats.deflate`.
- [ ] **Step 4: Port `research/prototypes/zlib_exact/deflate.py` to `src/acb/formats/deflate.py`.** The algorithm is proven, so keep every decision in it. Give it readable names, types, and three parts: `_Matcher` (window, hash chains, lazy matching), `_Tree` (code lengths and codes), `_BitWriter`. The module docstring says that it is a port of zlib's algorithm by Jean-loup Gailly and Mark Adler, is not the original software, and that `zlibexact` was the reference. Copy the zlib licence text from `internal/zlibexact/LICENSE` next to it as `deflate.LICENSE`.
- [ ] **Step 5: Run the tests again.** Expected: PASS, the package in under 10 seconds.
- [ ] **Step 6: Commit.** `scaffold: start the Python package with byte-exact zlib`

### Task 2: Wire fields and records

**Files:**
- Create: `src/acb/wire/{__init__,errors,reader,fields,record}.py`
- Test: `tests/wire/test_fields.py`, `tests/wire/test_record.py`

**Interfaces:**
- Produces, all exported from `acb.wire`:
  - `DecodeError`, `EncodeError`, `SchemaError`, all subclasses of `WireError`
  - `Reader(data: bytes)` with `take(n: int) -> bytes`, `remaining: int`
  - `Field[T](*, evidence: str, meaning: Meaning = "confirmed")` with `read(reader) -> T`, `write(value: T) -> bytes`, `new_default() -> T`, `min_size: int`
  - `U8 I8 Bool U16 U32 I32 U64 F32 F64 String Buffer QBuffer DateTime StationUrl AnyData`, `Bytes(size)`, `Nested(record)`, `List(item)`, `Map(key, value)`. `item`, `key` and `value` are a `Record` class or a bare field class such as `U32`
  - `Record(**values)` with `fields() -> tuple[Field, ...]`, `read(reader) -> Self`, `decode(data) -> Self` (uses every byte), `decode_partial(data) -> tuple[Self, bytes]` (also returns the leftover), `encode() -> bytes`, `==`, `repr`
  - `Url(scheme: str, params: dict[str, str])` with `parse(text)`, `str()`, `address`, `port`, `pid`
  - `Moment(packed: int)` with `from_datetime(dt)`, `to_datetime() -> datetime | None`

- [ ] **Step 1: Write the failing tests.** One round trip per type with these bytes, and these rules:

```python
@pytest.mark.parametrize(("field", "value", "data"), [
    (U16, 0x1234, "3412"), (U32, 1, "01000000"), (I8, -1, "ff"), (Bool, True, "01"),
    (String, "", "010000"), (String, "ab", "0300616200"), (String, "\xe9", "0200e900"),
    (Buffer, b"\x01\x02", "020000000102"), (QBuffer, b"\x01\x02", "02000102"),
])
def test_round_trip(field, value, data): ...

def test_a_field_needs_evidence():        # U32(evidence="") raises SchemaError
def test_fields_keep_declaration_order():  # also across a subclass: parent fields first
def test_leftover_bytes_are_an_error():    # decode raises, decode_partial returns them
def test_a_huge_count_is_refused_first():  # List(U32) on ffffffff raises DecodeError
def test_lists_are_not_shared_between_records():
def test_text_outside_latin_1_is_an_encode_error():
def test_a_string_without_its_zero_is_a_decode_error():
def test_a_string_of_length_0_is_a_decode_error():
def test_a_url_keeps_its_order_and_unknown_keys():
    text = "prudp:/address=192.168.1.100;port=3658;sid=15;odd=1"
    assert str(Url.parse(text)) == text
def test_a_moment_packs_its_parts():       # second 6 bits, minute 6, hour 5, day 5, month 4, year
def test_a_moment_that_is_no_date_survives():  # packed 0 round-trips; to_datetime() is None
```

- [ ] **Step 2: Run them.** `python -m pytest tests/wire -v`. Expected: FAIL, no module `acb.wire`.
- [ ] **Step 3: Implement.** Follow expedition's descriptor `Field.__get__`/`__set__`, without `at` and `size`. Rules the tests do not show:
  - `String` is a u16 length that includes the zero, then text, then the zero. A length of 0 is a `DecodeError`, as in `Reader.String` of `internal/qtypes/qtypes.go`: even an empty text has length 1.
  - A list or map count is a u32. It is refused when `count * min_size` is more than what remains.
  - `DateTime` holds a `Moment`, `StationUrl` holds a `Url`, `AnyData` holds a class name (`String`) and contents (`Buffer`).
  - Errors name the path, such as `SearchSessionsReply.results[3].key: needs 4 bytes, 1 left`.
- [ ] **Step 4: Run the tests and mypy.** Expected: PASS.
- [ ] **Step 5: Commit.** `wire: add ordered field descriptors and records`

### Task 3: Packets and call envelopes

**Files:**
- Create: `src/acb/prudp/{__init__,packet}.py`, `src/acb/rmc/{__init__,envelope,protocols}.py`
- Test: `tests/prudp/test_packet.py`, `tests/rmc/test_envelope.py`

**Interfaces:**
- Consumes: `DecodeError` from Task 2.
- Produces:
  - `PacketType` (`SYN CONNECT DATA DISCONNECT PING USER ROUTE RAW` = 0 to 7), `Flag` (`ACK=1 RELIABLE=2 NEED_ACK=4 HAS_SIZE=8 V=16`), `VPort(stream: int, port: int)` from one byte
  - `Packet` dataclass: `source, dest, type, flags, session_id, signature, sequence, connection_signature, part, raw_payload, checksum`
  - `split(datagram: bytes) -> list[tuple[Packet, bytes]]`: each packet with its own bytes
  - `checksum(data: bytes) -> int`, `unseal(packet: Packet) -> bytes`
  - `RequestEnvelope(protocol: int, call_id: int, method: int, body: bytes)`, `ReplyEnvelope(protocol, call_id, method, body)`, `ErrorEnvelope(protocol, call_id, code)`, each with `encode() -> bytes`; `decode_envelope(data: bytes) -> RequestEnvelope | ReplyEnvelope | ErrorEnvelope`
  - `Protocol(IntEnum)`: the names and numbers in `internal/rmc/protocol.go`, without the ones marked phantom

- [ ] **Step 1: Write the failing tests.** Port every case of `internal/prudp/*_test.go` that covers decoding, the checksum or unsealing, and all of `internal/rmc/message_test.go`. Add:

```python
def test_checksum_base():        # sum(b"HgBfd54p") & 0xFF == 0x94, added on the secure stream only
def test_two_packets_in_one_datagram():
def test_a_cut_packet_is_a_decode_error():
def test_reply_method_bit():     # method 7 is sent as 0x8007 and read back as 7
def test_a_wrong_length_prefix_is_a_decode_error():
def test_a_protocol_of_0x7f_or_more_uses_the_16_bit_form():
```

- [ ] **Step 2: Run them.** Expected: FAIL, modules missing.
- [ ] **Step 3: Implement** from `internal/prudp/{packet,checksum,crypto}.go` and `internal/rmc/message.go`. RC4 key `CD&ML`, fresh for every packet: compute 1,024 bytes of key stream at import, extend on demand, and XOR as integers. Only the secure stream is encrypted. A SYN and the NAT stream are never transformed. The first unsealed byte is 0 for plain and anything else for one zlib stream, read with Python's `zlib`. Building packets to send belongs to step 2.
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit.** `prudp: decode packets and call envelopes`

### Task 4: Captures and replay

**Files:**
- Create: `src/acb/capture/{__init__,files,replay}.py`, `src/acb/__main__.py`, `tests/conftest.py`
- Test: `tests/capture/test_files.py`, `tests/capture/test_replay.py`

**Interfaces:**
- Consumes: `split`, `unseal`, `decode_envelope` and the envelopes from Task 3.
- Produces:
  - `Direction.INBOUND = 0`, `Direction.OUTBOUND = 1`, `Datagram(time_ns, direction, peer, data)`
  - `read_capture(path: Path) -> CaptureFile` with `records: list[Datagram]` and `problem: str | None`
  - `calls(records) -> Iterator[Call]`; `Call(direction, peer, envelope, request)`, where `request` is the `RequestEnvelope` a reply or error answers, or `None`
  - pytest fixture `captured_calls: list[Call]`, for the whole session
  - Command `python -m acb decode FILE [--protocol N] [--method N]`

- [ ] **Step 1: Write the failing tests** on small captures built in the test: the magic `ACBCAP01`, then per record u64 time, u8 direction, u32 length and peer, u32 length and data.

```python
def test_a_cut_file_keeps_its_complete_records():   # problem names the offset
def test_a_file_without_the_magic_has_a_problem():
def test_fragments_are_joined():       # parts 1, 2, 0 become one call, also with a resent part 2
def test_a_syn_drops_a_half_received_call():
def test_a_reply_finds_its_request():  # same peer, virtual port, protocol and call ID
def test_all_captures(captured_files):
    assert sum(f.problem is not None for f in captured_files) == 2
    assert inbound_requests == 6486 and bad_checksums == 0
```

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** The folder comes from the environment variable `ACB_CAPTURES`, else `ref/captures`. When it has no `.acbcap` file, tests that use it skip with `no captures: set ACB_CAPTURES`. A resent packet is recognised by identical bytes on the same virtual port since the last SYN. `test_all_captures` counts data packets once in this way. If the count is not 6,486, find out why before changing the number: it is the sum of the client requests counted by the Go code on 2026-12-24.
- [ ] **Step 4: Run the tests, then `python -m acb decode` on one capture.** Expected: PASS, and a readable list of calls. It prints bodies as hex, with a warning that captures are private.
- [ ] **Step 5: Commit.** `capture: read captures and rebuild their calls`

### Task 5: Calls, call sets and builds

**Files:**
- Create: `src/acb/rmc/call.py`, `src/acb/messages/{__init__,common}.py`, `src/acb/builds/{__init__,base,v1_00}.py`
- Test: `tests/rmc/test_call.py`, `tests/messages/test_replay.py`, `tests/test_imports.py`

**Interfaces:**
- Consumes: `Record` (Task 2), `Protocol` (Task 3), `captured_calls` (Task 4).
- Produces:
  - `class Request(Record)` with class arguments `protocol: Protocol, method: int`; `class Reply(Record)` with class argument `to: type[Request]`. An empty reply has no fields
  - `class ServerRequest(Request)` for calls the server makes
  - `CallSet(*requests)` with `find(protocol, method) -> type[Request] | None`, `reply_to(request) -> type[Reply]`, iteration in protocol and method order, `with_calls(*requests) -> CallSet`
  - `GameBuild(name: str, settings_archive: str, calls: CallSet, programs: dict[str, str])`, frozen; `acb.builds.v1_00.BUILD`
  - `messages/common.py`: `SessionKey`, `SessionProperty`, `ResultRange`, `Gathering`, `StatValue`

- [ ] **Step 1: Write the failing tests.**

```python
def test_two_requests_with_one_number_are_refused():   # CallSet raises SchemaError
def test_two_replies_to_one_request_are_refused():     # SchemaError when the class is made
def test_every_request_has_a_reply():                  # over v1_00.BUILD.calls
def test_the_archive_name():  # v1_00: "gamesettings_C50049_D50041_S6155.cxb"

def test_captured_requests_replay(captured_calls):
    """Every request with a class decodes fully and encodes to the same bytes."""

def test_captured_replies_decode(captured_calls):
    """Every reply with a class decodes fully, except those in KNOWN_BAD_REPLIES."""

def test_may_use_table():  # imports between acb packages obey the design's table
```

  `KNOWN_BAD_REPLIES` maps a capture name and protocol/method to a reason. The replies came from our own Go server while it was being developed, so old ones can be wrong. A request is never excused.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement**, and put the 1.0 archive name and the two MD5s from the design in `v1_00`. Give `common.py` the layouts and evidence of `session_key`, `session_property`, `result_range`, `gathering` and `stat_value` from `protos`.
- [ ] **Step 4: Run the tests.** Expected: PASS, with no calls replayed yet.
- [ ] **Step 5: Commit.** `rmc: add call classes, call sets and the 1.0 build`

### How tasks 6 to 9 port a message

These steps are the same for each module, in this order:

1. Add the calls of the module to `EXPECTED_CALLS` in `tests/messages/test_replay.py`. That test asserts that each listed call has a class, and that `captured_calls` holds at least one of it. Run it: FAIL.
2. Write the classes. The layout comes from the `.ksy` type, or from the Go function named in the table. `evidence` comes from the `.ksy` `doc`, `docs/field-semantics.md`, or the comment in the Go code. Keep the address. `meaning` follows `docs/proto-coverage.md`: "fully understood" is `confirmed`, "believed" is `hypothesis`, "completely unknown" is `unknown`.
3. Where Go and the `.ksy` disagree, the captured bytes decide. Write what was found in `research/notes/2026-12-24-message-port.md`.
4. Run `python -m pytest tests/messages`: PASS, nothing left over in any captured request.
5. Commit with the message given.

A reason that is longer than two lines goes to the note, not into the class. Behaviour (which values a reply must hold) is not ported here. It belongs to the service, in later steps.

### Task 6: Messages up to the menu

**Files:** Create `src/acb/messages/{authentication,secure,persistent_store,game_info,ubi_account,privileges,localization,tracking_ext}.py`. Modify `builds/v1_00.py` and `tests/messages/test_replay.py`.

**Interfaces:** Consumes Task 5. Produces the classes below, each with its `...Reply`.

| Protocol | Method | Class | Layout from |
|---|---|---|---|
| `0x0A` | 1, 2, 3 | `Login`, `LoginEx`, `RequestTicket` | `login_*`, `request_ticket_*` |
| `0x0B` | 1, 4 | `Register`, `RegisterEx` | method 1 is a list of station URLs: `secure.go:93`; `register_ex_request`, `register_response` |
| `0x18` | 4 | `GetItem` | `get_item_*` |
| `0x71` | 5 | `GetFileListOnGameStorage` | `get_file_list_*` |
| `0x1D` | 3 | `GetAccount` | empty request; `ubi_account_response` |
| `0x23` | 1 | `GetPrivileges` | `privileges_response`; request from the captures |
| `0x27` | 2 | `SetLocaleCode` | one `String`: `lobby.go:55`; empty reply |
| `0x6F` | 1 | `GetTagConfiguration` | `String pid`; reply `Bool is_vip`; EBOOT 1.0 `0x442718` |

- [ ] **Step 1: Port the messages** by the five steps above. Also add this test: a `Login` whose user name holds `\xe9` encodes back to the same bytes.
- [ ] **Step 2: Commit.** `messages: describe login and start-up calls`

### Task 7: Sessions, NAT and contacts

**Files:** Create `src/acb/messages/{game_session,nat_traversal,contacts,sony_np}.py`. Modify `builds/v1_00.py` and `tests/messages/test_replay.py`.

**Interfaces:** Consumes Task 5. Produces `SessionSearchResult`, `Invitation` and the classes below.

| Protocol | Method | Class | Layout from |
|---|---|---|---|
| `0x2A` | 1, 2, 5, 8, 21 | `CreateSession`, `UpdateSession`, `LeaveSession`, `AddParticipants`, `RegisterUrls` | `.ksy` types of the same names |
| `0x2A` | 4, 6, 7, 9, 23 | `MigrateSession`, `GetSession`, `SearchSessions`, `RemoveParticipants`, `AbandonSession` | `.ksy`, checked against `gamesession.go:1004`, `1148`, `1104`, `1336` and `1396` (leave and abandon share a handler) |
| `0x03` | 1 | `RequestProbeInitiation` | list of `StationUrl`: `nattraversal.go:64`; empty reply |
| `0x03` | 2 | `InitiateProbe`, a `ServerRequest` | one `StationUrl`: see where `cmd/acbserver/main.go` builds the body; checked against 1,106 captured server calls |
| `0x72` | 3 | `RetrieveGameSessionFromContact` | `contact_sessions_*` |
| `0x53` | 1, 2 | `LookupSceNpIds`, `LookupPrincipalIds` | `lookup_np_ids_*`; method 2 from `sonynp.go:113-165` |

`SceNpId` is a `Record` of 36 bytes with `Bytes` fields (16, 1, 3, 8, 8). It travels inside a `QBuffer`.

- [ ] **Step 1: Port the messages** by the five steps above. `0x2A` method 6 and `0x53` method 2 are not in the captures, so they go in `UNCAPTURED` (Task 9) and not in `EXPECTED_CALLS`.
- [ ] **Step 2: Commit.** `messages: describe sessions, probes and contacts`

### Task 8: News, statistics and Uplay

**Files:** Create `src/acb/messages/{news,ubi_news,player_stats,single_player_stats,uplay_win}.py`. Modify `builds/v1_00.py` and `tests/messages/test_replay.py`.

**Interfaces:** Consumes Task 5. Produces `NewsHeader`, `StatContainer`, `Reward`, `Action` and the classes below.

| Protocol | Method | Class | Layout from |
|---|---|---|---|
| `0x1F` | 2, 8, 9, 10 | `GetChannelsByTypes`, `GetNewsHeaders`, `GetNewsMessages`, `GetNumberOfNews` | method 2: list of `String` in, list of channels out, `news.go:287`; the rest from `.ksy` |
| `0x21` | 1 | `GetNewsChannel` | `news_channel_response`; request from the captures |
| `0x6C` | 2 | `SendPlayerStats` | list of (u32 statistic, list of (u8 part, `StatValue`, u8 `unknown_policy`)): `playerstats.go:1049` |
| `0x6C` | 3, 4, 5, 6 | `ReadPlayerStats`, `ReadLeaderboardByRange`, `ReadLeaderboardForPlayer`, `ReadLeaderboardByNames` | `.ksy` |
| `0x65` | 1 | `WritePlayerStats` | `write_player_stats_request` |
| `0x78` | 5 | `GetRewards` | `get_rewards_*` |
| `0x78` | 7, 8, 9, 11 | `GetActions`, `SetActionCompleted`, `SetActionsCompleted`, `GetUserToken` | `uplaywin.go:320-530`, `docs/uplay.md:570-680`; sent by the overlay |

In `StatValue`, the 64-bit and double fields are `U64`, never `F64`. In a submitted statistic they are leftover stack bytes.

- [ ] **Step 1: Port the messages** by the five steps above. Add a test that a `StatValue` whose double bits are `0x7FF0000000000001` encodes to the same bytes. Test `WritePlayerStats` against `internal/services/testdata/writeplayerstats.hex`, copied to `tests/fixtures` after checking that it names no player. `0x6C` method 6 and `0x78` methods 7, 8, 9 and 11 go in `UNCAPTURED`.
- [ ] **Step 2: Assert completeness.** `test_every_captured_call_has_a_class(captured_calls)`: no exceptions. Expected: PASS, for all 32 client calls and `InitiateProbe`.
- [ ] **Step 3: Commit.** `messages: describe news, statistics and Uplay calls`

### Task 9: Described calls that no capture holds

**Files:** Create `src/acb/messages/{rome_leaderboard,virgin,game_profile,friends}.py`, `research/tools/bodies_from_logs.py`, `tests/messages/test_uncaptured.py`. Modify `ubi_account.py`, `game_session.py`, `player_stats.py`, `builds/v1_00.py`.

**Interfaces:** Consumes Task 5. Produces `UNCAPTURED: dict[tuple[int, int], str]` in `test_uncaptured.py`, from call to where its layout comes from.

| Protocol | Methods | Layout from |
|---|---|---|
| `0x1D` | 1, 2, 4 to 9 | `ubi_*` types, `ubiaccount.go`, `docs/accounts.md` |
| `0x2A` | 12 `SendInvitation`, 14 `GetInvitationsReceived`, 17 `AcceptInvitation` | `.ksy`, `gamesession.go:1446-1590` |
| `0x6C` | 7 `ReadLeaderboardFromSlidingTable` | `playerstats.go`; if it only names the call, it stays open |
| `0x73` | all that `ac2_rome_*` describes | `.ksy`, `EBOOT.ddl.json` |
| `0x76` | 1 `SendInformation` | `virgin_information_request`. It exists in 1.05 only, so it is **not** in `v1_00.BUILD.calls` |
| `0x79` | 1 to 9 | `register_save_game_*`, `acpl_*`, `update_*` |
| `0x14` | 12, 13 | `lobby.go`; the element layout is unknown, so both go to the open questions unless Task 10 settles them |

- [ ] **Step 1: Write `bodies_from_logs.py`.** It reads `runtime/logs`, collects request bodies per call (log fields `protocol`, `method`, `body`) and prints calls, sizes and counts. Bodies that name a player are never written to the repository.
- [ ] **Step 2: Write the failing tests.** `test_uncaptured_calls_have_a_class`; a round trip for every class in `UNCAPTURED` with every field set to a non-default value; `test_logged_bodies_replay`, which decodes every logged body and skips without logs; the lines of `virgin_bodies.hex`, checked for names first.
- [ ] **Step 3: Write the classes** by the rules above. Expected: PASS.
- [ ] **Step 4: Commit.** `messages: describe the calls no capture holds`

### Task 10: Audit the game programs

**Files:** Create `research/tools/{program,list_calls,compare_versions}.py`, `research/notes/2026-12-24-call-audit.md`, `research/notes/open-questions.md`, `research/calls-1.00.json`, `tests/builds/test_audit.py`

**Interfaces:**
- Consumes: `v1_00.BUILD`.
- Produces: `research/calls-1.00.json`: a list of `{program, protocol, method, name, registered_at, sent_at, status}`, where `status` is `described`, `open` or `never sent`.

- [ ] **Step 1: `program.py`.** Reads one ELF by runtime address: segments from the program headers, functions from `.opd`, big-endian PowerPC through capstone. Paths come from `ACB_EBOOT`, `ACB_MP`, `ACB_EBOOT_105` and `ACB_MP_105`. It refuses a file whose MD5 is not the one in the design.
- [ ] **Step 2: `list_calls.py`.** For each program:
  - Find the calls to the registration helpers: `EBOOT.elf` `0x7410a8` (number in `r5`), `mp_scimitar_fin.elf` `0x1413914` (`r4`) and `0x1407da8` (`r5`). Add `0x72` and `0x03` by the addresses in `docs/protocol-inventory.md`, because a scan misses one of them.
  - For each protocol client, find the functions that write a method number into a request. Start from a known one: find how `SearchSessions` (`0x2A`, 7) is built, note the shared helper that writes the number, then list all callers of that helper with their constant.
  - Take names and signatures from `docs/ddl/*.ddl.json` where a tree exists. A method number is the position in the declaration, counted from 1.
- [ ] **Step 3: Check the tool against what is known.** It must find all 32 captured client calls and the 24 multiplayer registrations. The overlay is a third program, so `0x78` methods 7, 9 and 11 keep the addresses in `docs/uplay.md`. If it misses one, it is not complete: fix the tool or record exactly why in the note. Do not add the call by hand without that reason.
- [ ] **Step 4: Settle the calls that are new.** For `0x01`, `0x0E`, `0x14`, `0x19`, `0x24`, `0x6D`, `0x6E`, `0x70`, `0x74` and `0x75`: is any method ever sent? If so, read the order of the writes in the request function and in the reply decoder, and write the class with those addresses. If nothing calls the function, the status is `never sent`.
- [ ] **Step 5: `compare_versions.py`.** For each described call without an embedded definition, match the request function and the reply decoder in 1.0 and 1.05 by their instructions, with addresses masked. Report `same`, `different` or `not found`. `different` gets a paragraph in the note. Single-player calls come first, because a single-player connection never tells us its version.
- [ ] **Step 6: Write the open questions.** One row each: the question, what was tried, and the exact live test with what to look for. Move over the rows of `docs/proto-open-questions.md` that are still open.
- [ ] **Step 7: Write `test_audit.py`.** Each call in the JSON with status `described` has a class in `v1_00.BUILD.calls`, each class there has a row, and each `open` row is named in `open-questions.md`. Expected: PASS.
- [ ] **Step 8: Commit.** `research: list every call the 1.0 programs can make`

### Task 11: Fixtures, reference and clean-up

**Files:**
- Create: `src/acb/docs.py`, `docs/protocol/reference.md` (generated), `tools/make_fixtures.py`, `tests/fixtures/calls.json`, `tests/test_docs.py`, `tests/messages/test_fixtures.py`
- Delete: `protos/{prudp_packet,quazal_types,rmc_bodies,rmc_message}.ksy`, `docs/proto-coverage.md`

**Interfaces:**
- Consumes: `v1_00.BUILD`, `captured_calls`.
- Produces: `render_reference(build: GameBuild) -> str`; command `python -m acb docs [--check]`.

- [ ] **Step 1: Write the failing tests.** `test_the_reference_is_current` compares the file with `render_reference(v1_00.BUILD)`. `test_every_captured_call_has_a_fixture` lists the 33 calls. `test_fixtures_replay` decodes and encodes each.
- [ ] **Step 2: Write `make_fixtures.py`.** It takes one captured request per call and size, decodes it, replaces every `String`, `Buffer`, `QBuffer`, `AnyData`, station URL address and principal with an invented value, and encodes it again. A test asserts that no fixture contains a name, address or principal found in the captures.
- [ ] **Step 3: Write `docs.py`**, like expedition's: one section per protocol, each call with its fields, types, meaning and evidence, then the shared records, then the open questions as a list of calls. There are no offsets, because fields have variable length.
- [ ] **Step 4: Remove the four `.ksy` files** once each of their types has a class or a line in the note that says why not. `npticket.ksy`, `cxb_archive.ksy` and `scimitar_container.ksy` stay until steps 2 and 5 replace them. Fix links to the removed files with `grep -rn "rmc_bodies\|quazal_types\|proto-coverage" docs README.md`.
- [ ] **Step 5: Run everything in a clone without captures, logs or programs.** Expected: PASS, with skips that say what is missing.
- [ ] **Step 6: Commit.** `docs: generate the protocol reference from the classes`

## Done when

- Every captured client request (6,486) decodes with nothing left over and encodes to the same bytes.
- Every row in `research/calls-1.00.json` is `described`, `never sent`, or `open` with a live test that would settle it.
- `acb.formats.deflate` rebuilds the original package with sha1 `8414b692172d214638f382cae2429a60e60eef51`.
- `go test ./...` still passes, because nothing in Go changed.
