# Step 6: Cutover Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The Python server can stand on the internet, shows live numbers, runs on Linux, and replaces the Go server.

**Architecture:** Limits sit at the two doors, UDP and HTTP, and not in each service. An address has a budget of time on the event loop; a datagram above it is dropped before it is acknowledged, so an honest client simply sends it again. Password hashes leave the event loop for a thread of their own. The server writes its live numbers to a file in the run folder, which `python -m acb status` shows. The Go code goes last, behind a gate.

**Tech Stack:** Python 3.12+, standard library only. Development: pytest, mypy (strict), ruff. Deployment: Docker on Linux.

**Spec:** `docs/superpowers/specs/2026-12-24-python-rewrite-design.md`, "Order of work" and "Repository and documents"

## Two parts

- **Part A, Tasks 1 to 9,** can be built now and merged by itself.
- **Part B, Tasks 10 and 11,** moves the owner's players and removes the Go code. **Gate:** live tests 2, 3 and 4 have passed with the Python server, and the owner has agreed to the list of Task 7. The design's anti-goal is "Replacing the Go server before the new one matches it".

## Global Constraints

- Everything in `CONVENTIONS.md` applies. No footers of any kind in commits.
- Python 3.12 or newer, no runtime dependencies. `tests/test_imports.py` holds the "may use" table.
- Only the event loop's thread touches the database, the matchmaking, the connections and the overlay's tokens.
- **A limit never touches an honest player.** Where the table below shows what one real console needs, a limit leaves room for at least 8 of them. A refused or dropped datagram is never acknowledged: the client would wait forever for the reply (`src/acb/prudp/transport.py`, first lines).
- A limit is a named constant with its reason. No new settings, except those a task names.
- Events follow `docs/logging.md`: literal name and text, a row in its table, a limit on what anybody can cause. Never log or print a ticket, token, password, e-mail address, name of a person, or body with secrets.
- Live numbers hold counts and times only: no online ID, no address.
- The old database `runtime/data/acbserver.sqlite` is private: never opened by a task or a test. Only the owner runs the import, in Task 10.
- Until Task 11 the Go code is not changed. Until Task 10 the owner's `acb.toml`, `data` and `runs` are not touched.
- Tests use `testplayer1` to `testplayer9`, `player1@example.com`, principals from 65536, and never write outside `tmp_path`. No test asserts a time under 1 second.
- A pass by the simulator is written as "simulated", never as "works". End only processes you started. Ports 80, 21030 and 21031 belong to the owner.
- Part A is on the branch `python-step-6`. Before every commit: `python -m pytest`, `python -m mypy`, `python -m ruff check`, `python -m ruff format --check` and `python -m acb docs --check` pass.

## What was measured for this plan

On 2026-12-25 on the owner's PC, with commit `e7022c3`.

| What real players need (122 captures, three runs of the overlay) | Highest seen |
|---|---|
| Requests from one address in 1, 10 and 60 seconds | 15, 45, 116 |
| Datagrams from one address in 1 and 10 seconds, acknowledgements included | 323, 2,170 |
| SYN packets from one address in 10 and 60 seconds, repeats included | 16, 43 |
| Different connections of one address in a whole capture | 14 |
| Web requests in 1 second, and in 10 | 9, 10 |
| Time that the server needs for a call: half of them, 95 %, the longest | 0.2 ms, 1.5 to 51 ms, 83 ms |

| What a stranger can do today | Result |
|---|---|
| 10,000 SYN packets from invented addresses | 8 s of the event loop, then 96 ms for each `tick`, which comes every 100 ms |
| 20,000 of them | 60 s of the event loop, then 1 s for each `tick`: nobody can play. Each SYN looks through all connections (`Transport._open`) |
| One sign-in to a Ubisoft account | 0.7 to 1.05 s for the hash, while the whole server stands still. 5 a minute for each address, and any number of addresses |
| 300 slow downloads | 700 to 870 MB. Each request reads the file anew |
| Calls that the server does not know | 145 µs each, and an event of up to 2 KB, without a limit |
| A `Login` with ever new names | A row in `players` each, without a limit |
| `WritePlayerStats` with ever new numbers | Up to 16,384 rows a call, without a limit |

**This PC has neither Docker nor a Linux** (WSL is there, without a distribution). Task 8 needs one.

## Decisions

All are open to correction in the review.

1. **The budget is time, not a number of calls.** An address may use 0.2 s of the event loop in each second, and 5 s at once after a rest. That covers slow boards, database writes and log lines with one rule. Everything one real console did in the captures fits many times.
2. **Behind one router several players share an address.** So all limits for an address leave room for 8 consoles.
3. **Invented sender addresses cannot be recognised in UDP.** Against them there are totals: when all places are taken, the connection that never made a call and was silent longest gives way. Players who are in are not touched. Somebody with enough bandwidth can still keep newcomers out; only a provider's filter helps there. The guide says so.
4. **Live numbers go into a file, not onto a port.** `status.json` in the run folder is replaced every 5 seconds. Nothing new can be reached from the internet, and it works the same in Docker. One event every 5 minutes keeps the history in the log. Prometheus or OpenTelemetry would each need a dependency, for a server with a handful of players.
5. **Docker uses the host's network, on Linux only.** Behind Docker's own network the server sees every player at one address. That breaks the introduction of two players (`docs/README.md`, "Known rough edges") and would put all of them under one limit. On Windows the server runs without Docker.
6. **One process, one container.** The two Go programs become one server. The image has Python 3.12, which the tests run with.
7. **The Go server's code stays reachable** under the tag `go-final`. Its research tools go too. The list of Task 7 names each with its successor, or with the reason why it needs none.
8. **What stays as it is,** because it needs the owner's own hand or does no harm: a database file that another program locks holds the loop for up to 1.6 s; a player can publish an address that other consoles then probe, as with the Go server.
9. **Ubisoft's splash picture stays in git for now.** `runtime/assets/uplay/splash/uplay-splash.png` is there since the Go project, and `overlay build` needs it. It harms nobody on this PC. Before the repository is ever uploaded, it has to leave the history too, which is a task of its own.

## Review Focus

1. Eight consoles behind one router sign in within the same minute. Expected: all reach the menu; no event about a limit. (Tasks 1 and 2)
2. The server restarts and 50 players come back at once. Expected: all are in within two minutes, though datagrams are dropped meanwhile. (Task 1)
3. A player closes the game while their password is being checked. Expected: no error, no link to the account, and the next sign-in works. (Task 4)
4. Somebody holds 32 slow downloads. Expected: another address still gets the online configuration at once. (Task 3)
5. The disk is full. Expected: the game goes on, `status` says that its numbers are old, and the log or the console says why once. (Task 6)

## Files

| File | Purpose |
|---|---|
| `src/acb/prudp/budget.py` | `Budget`: how much time of the event loop each address used |
| `src/acb/prudp/transport.py` | Places for connections, and who gives way |
| `src/acb/web/{listener,content}.py` | Places for requests; one copy of a file for all |
| `src/acb/web/overlay_events.py` | The overlay's events and their limits, moved out of `overlay_api.py` |
| `src/acb/services/later.py` | `Later`: a reply that needs work on another thread first |
| `src/acb/numbers.py` | `Numbers`: collects, summarises and writes the live numbers |
| `src/acb/status.py` | The command `status` |
| `Dockerfile`, `docker-compose.yml` | The Python server on Linux |
| `docs/running.md` | The owner's guide: start, look after, back up, update, Docker |
| `docs/cutover.md` | From the Go server to this one, and back |
| `research/notes/go-parity.md` | Everything the Go server had, and where it is now |

---

## Part A

### Task 1: A budget of time for each address

**Files:** Create `src/acb/prudp/budget.py`. Modify `src/acb/app.py` (`_Port`), `src/acb/prudp/__init__.py`, `docs/logging.md`. Test: `tests/prudp/test_budget.py`, `tests/test_app.py`.

**Interfaces:**
- Produces: `class Budget(share: float = 0.2, reserve: float = 5.0)`; `allows(host: str, now: float) -> bool`; `spend(host: str, seconds: float, now: float) -> None`; `tick(now: float) -> int`, the number of refusals since the last call; `len()`, the addresses remembered.
- One `Budget` for both UDP ports, by IP address without the port.

**Rules**
- `_Port._take` asks `allows` before `Transport.receive`, and calls `spend` with the measured time (`time.perf_counter`) after it, also after an exception. A refused datagram is dropped with no answer.
- An address starts with the full reserve. It is allowed as long as its reserve is above 0, so one long call may take it below. It refills with `share` seconds each second, up to `reserve`.
- An address with a full reserve is forgotten. At most 10,000 are remembered; then the fullest goes.
- Event `port.address_over_budget` WARNING with `who`, once for each address in 60 s and 5 in 10 s of all together, the rest as `port.events_left_out`.
- `Transport.tick` is not charged to anybody.

- [ ] **Step 1: Write the failing tests.**

```python
def test_a_new_address_has_the_reserve():            # 5 s spent at once: allowed before, not after
def test_it_refills():                               # after 1 s: 0.2 s; never above 5
def test_one_long_call_goes_below_zero():            # reserve 0.1, spend 1.0: allowed again after 4.5 s
def test_addresses_do_not_share():
def test_a_rested_address_is_forgotten():            # len() == 0 after tick
def test_ten_thousand_addresses_and_one_more():      # len() == 10_000, the poorest is still there
async def test_a_dropped_request_is_answered_later():     # over budget: no ack, no reply; the repeat after the refill gets both
async def test_a_flood_from_one_address_leaves_the_others():  # a client on 127.0.0.2 floods, one on 127.0.0.1 reaches the menu
async def test_eight_simulated_players_at_one_address():      # all reach the menu, no port.address_over_budget
```

- [ ] **Step 2: Run** `python -m pytest tests/prudp/test_budget.py`. Expected: FAIL, no module `budget`.
- [ ] **Step 3: Implement.** Then replay the calls of the captures (`ACB_CAPTURES`) against a server in memory and write the highest use of one address into the constant's comment. If it is above 0.6 s in 10 s, stop and report.
- [ ] **Step 4: Run** the full checks. Expected: pass.
- [ ] **Step 5: Commit** `prudp: give each address a budget of time`.

### Task 2: Places for connections

**Files:** Modify `src/acb/prudp/transport.py`, `src/acb/services/{authentication,players,dispatcher}.py`, `src/acb/storage/{players,statistics,leaderboards}.py`, `docs/{logging,transport}.md`. Test: `tests/prudp/test_transport.py`, `tests/services/test_authentication.py`, `test_players.py`, `test_challenges.py`.

**Interfaces:**
- `Transport` keeps its connections also by address: `_by_address: dict[Address, dict[VPort, Connection]]`. `_open`, `tick` and `_send_again` no longer look through all connections for one address.
- Produces: `Limit` by address for the area `call`; `Statistics.count(principal: int) -> int`.

**Limits**

| What | Limit | Above it |
|---|---|---|
| Connections of one port | 2,048 | The one that never made a call and was silent longest is closed, "gave way". If every one made a call, the SYN or CONNECT is dropped |
| Connections of one IP address and port of ours | 128 | The same rule within that address |
| Events of the areas `call` and `connection` at WARNING, for each IP address | 200 in 10 s | Counted: `call.events_left_out`, `connection.events_left_out` |
| `connection.opened` and `connection.closed` at INFO, of connections that never made a call | 100 in 10 s, all together | The same |
| New players from one IP address | 20 in an hour | `Login` is refused as for a name that may not be used; `player.too_many_new` WARNING once an hour for each address |
| Different statistics (statistic and part) of one player | 5,000 | New ones are left out, known ones are still added to; `statistics.too_many` WARNING, limited |
| Scores of one player for one challenge | 100 | The oldest that is not the best goes |

- `tick` with 2,048 idle connections takes under 10 ms on the owner's PC. The report gives the figure; the test asserts only that no work is done for a connection with nothing to send, by counting calls of `Outbox.due`.
- Before setting 5,000 and 100, the implementer counts the largest numbers in the captures and in the replies of the Go server's logs, and puts them beside the constants. If one is above a tenth of its limit, raise the limit.

- [ ] **Step 1: Write the failing tests.**

```python
def test_a_syn_does_not_look_at_other_addresses():       # 2,000 connections; Connection._offered of others is never read
def test_a_full_port_lets_the_most_silent_stranger_go():
def test_a_player_never_gives_way():                     # 2,048 that made a call: a new SYN gets no answer, all stay
def test_one_address_cannot_take_all_places():           # 129 SYNs from one: 128 left, others untouched
def test_the_same_address_after_a_restart_of_the_game(): # SYN on a taken vport replaces it, also when full
def test_a_flood_of_unknown_calls_is_counted(caplog):    # 1,000 calls: 200 events, then call.events_left_out 800
def test_one_flood_does_not_hide_another_players_event(caplog):
def test_new_players_are_limited_known_ones_are_not():   # the 21st new name: refused; a known name: in
def test_too_many_statistics_keep_the_known_ones():
def test_scores_keep_the_best():                         # 150 scores, the best one first: 100 left with it
```

- [ ] **Step 2: Run** the named tests. Expected: FAIL.
- [ ] **Step 3: Implement.** The existing limits stay. Update "What strangers can do to the log" in `docs/logging.md`: the section "What remains possible" is written anew.
- [ ] **Step 4: Run** the full checks and `python -m acb simulate --players 2`. Expected: pass.
- [ ] **Step 5: Commit** `prudp: limit connections and what they can log`, and `storage: limit what one player can store`.

### Task 3: Places for web requests

**Files:** Create `src/acb/web/overlay_events.py`. Modify `src/acb/web/{listener,content,overlay_api,__init__}.py`, `docs/{logging,uplay}.md`. Test: `tests/web/test_listener.py`, `test_content.py`, `test_overlay_api.py`.

**Rules**
- **At most 256 requests at once, and 32 for each IP address, both together.** How many one overlay opens at once is not known: its log shows 9 in a second, each answered in milliseconds. 32 leaves 4 for each of 8 consoles. Above it the connection is closed at once, on the listener's thread, before a thread is made: `process_request` of `_Server`. A place is given back in `finally`, when the request's thread ends. Event `web.too_many` WARNING with `who`, within the limit of the other `web.*` events.
- **One copy of a file for all.** `ContentFolder` keeps the bytes of files that are being sent or were sent last, at most 8 MB, by path, size and `mtime_ns`. A file that the owner replaces is read anew.
- **The hash of a password that fails with `MemoryError`:** `_Refused("LspError", 503, "not enough memory for the hash")`, with its body, and its place given back.
- **`overlay.credentials_changed`** has a limit of 5 in 10 s for each account, and none for all together.
- The limits and the `_log_*` functions of `overlay_api.py` move to `overlay_events.py` without a change in what they log.

- [ ] **Step 1: Write the failing tests.**

```python
def test_the_33rd_request_of_an_address_is_closed():          # 32 slow ones open; no thread is added; web.too_many
def test_another_address_is_still_served():                   # 127.0.0.2 gets the online configuration meanwhile
def test_a_place_is_given_back():                             # after an answer, a hang-up, a time-out and an exception
def test_all_places_are_taken():                              # limit patched to 4, from 4 addresses
def test_slow_readers_share_one_copy():                       # 32 readers of 2 MB: one bytes object
def test_a_replaced_file_is_read_anew():                      # same size, other mtime
def test_large_files_do_not_stay():                           # 9 MB: served, not kept
def test_a_hash_without_memory_is_refused_with_a_body():
def test_one_account_does_not_hide_the_change_of_another(caplog):
```

- [ ] **Step 2: Run** the named tests. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the full checks. Then 300 slow downloads as in the final review of step 5; the report gives the memory before and after. Expected: under 100 MB.
- [ ] **Step 5: Commit** `web: limit simultaneous requests`, and `web: move the overlay's events to their own module`.

### Task 4: Passwords off the event loop

**Files:** Create `src/acb/services/later.py`. Modify `src/acb/services/{dispatcher,account,__init__}.py`, `src/acb/storage/{accounts,__init__}.py`, `src/acb/prudp/transport.py`, `src/acb/app.py`, `docs/{accounts,logging,adding-a-handler}.md`. Test: `tests/services/test_later.py`, `test_account.py`, `tests/storage/test_accounts.py`, `tests/prudp/test_transport.py`, `tests/test_app.py`.

**Interfaces:**
- `Later[T]`: `work: Callable[[], T]`, which runs on another thread and touches neither the database nor the caller; `then: Callable[[T], Reply]`, which runs on the event loop. A handler may return it in place of its reply.
- `Dispatcher(..., run_later: RunLater)` with `type RunLater = Callable[[Callable[[], Any], Callable[[Callable[[], Any]], None]], bool]`: takes the work and what to do with its outcome on the event loop, and says `False` if there is no room. Without it, as in tests, the work runs at once.
- `Dispatcher.answer(data, caller, send_later: Callable[[bytes], None]) -> bytes | None`: `None` also for a reply that comes later. `Transport.reply(connection: Connection, message: bytes) -> bool`: false if this connection is over.
- `Accounts.record_for(login: str) -> tuple[int, str] | None`, `Accounts.link(account: int, record: str, principal: int) -> Account | None`, which links only if the record is still the same; `Accounts.create(new, principal, record)`. `sign_in` goes.

**Rules**
- One hashing thread for the game's calls, with at most 16 waiting. No room: `LinkAccount` and `CreateAccount` get the answers they have for a failing database.
- A login that nobody has costs a hash as well, against an invented record, so that the time does not tell which names exist.
- After the hash, on the loop: the connection still stands, and its principal is the same. Otherwise nothing is stored and nothing sent. For `CreateAccount` the name and the address are checked again.
- An exception in `work` or `then` is treated as one in a handler: `call.unhandled`, and the reply of `if_handler_fails`. `StorageError` in `then` as in a handler.
- `call.answered` has the whole time in `milliseconds`, and `waited_ms` for the part outside the loop.
- The stop of the server does not wait for more than the hash that runs.
- The limits of 5 a minute for each address stay.

- [ ] **Step 1: Write the failing tests.**

```python
async def test_the_loop_runs_during_a_hash():              # hash patched to wait for an event; another player's call is answered
async def test_the_reply_comes_after_the_hash():           # same call id, and it is resent like any reply
async def test_a_player_who_left_during_the_hash():        # no link, no error, no reply
async def test_a_login_as_somebody_else_during_the_hash(): # neither player is linked
async def test_a_password_changed_during_the_hash():       # link() refuses the old record
async def test_two_make_the_same_name_at_once():           # one is made, the other gets NAME_TAKEN
async def test_no_room():                                  # the 18th: refused at once, by the usual codes
async def test_the_server_stops_during_a_hash():           # under 3 s, no loop error in the log
def test_an_unknown_login_is_hashed_too():
def test_a_failing_work_is_logged_without_its_text(caplog):
```

- [ ] **Step 2: Run** the named tests. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the full checks and `python -m acb simulate --overlay`. Expected: pass.
- [ ] **Step 5: Commit** `services: check passwords beside the event loop`.

### Task 5: Collecting the live numbers

**Files:** Create `src/acb/numbers.py`. Modify `src/acb/app.py`, `src/acb/services/dispatcher.py`, `src/acb/web/listener.py`, `src/acb/log/writer.py`, `docs/logging.md`. Test: `tests/test_numbers.py`, `tests/test_app.py`.

**Interfaces:**
- `Numbers(clock: Callable[[], float])` with `call(kind: str, seconds: float, outcome: Outcome)`, `Outcome` being `ANSWERED`, `REFUSED` or `FAILED`; `web(status: int, seconds: float)`, which may come from any thread; `loop_late(seconds: float)`; `summary(now: float) -> Summary`.
- The other packages know only a callable that they are given, so the import table does not change.
- `Summary` is a frozen dataclass and the schema of the file. Its fields: `version` (1), `started`, `written` (both ISO 8601 with zone), `players_online`, `most_players_online`, `sessions`, `players_in_sessions`, `connections`, `calls`, `calls_last_minute`, `calls_refused`, `calls_failed`, `call_ms_half`, `call_ms_95`, `call_ms_longest`, `slowest_calls` (at most 5: kind, count, longest in ms), `web_requests`, `web_failed`, `loop_late_ms`, `warnings`, `errors`, `datagrams_dropped`, `requests_refused_busy`, `players_known`, `accounts_known`, `log_events_lost`.

**Rules**
- The times are of the last 5 minutes, from buckets with fixed borders (0.5, 1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000 ms), so memory does not grow. A percentile is given as the upper border of its bucket.
- A call kind is the name of a class or "unknown", never a number that a client sent.
- `loop_late` is how much later than planned `_tick` woke up.
- Every 5 s the summary is written to `status.json` in the run folder: a temporary file beside it, then `os.replace`, on a thread. If that fails, `server.status_not_written` WARNING once, and again only after it worked in between. The last one is written at the stop, with `stopped`.
- Every 5 minutes, and only if somebody was online or a call came since, `server.numbers` INFO with the most important fields.
- `clean_up` deletes `status.json` together with the event log of an old run.

- [ ] **Step 1: Write the failing tests.**

```python
def test_a_percentile_is_the_border_of_its_bucket():
def test_old_times_leave_after_five_minutes():
def test_memory_does_not_grow():                           # 100,000 calls of 1,000 kinds: at most 5 are named
def test_many_threads_count_right():                       # 16 threads, 1,000 web requests each
def test_the_file_is_always_whole():                       # read in a loop while it is written
def test_a_full_disk_is_told_once(caplog):
async def test_the_numbers_of_a_match(tmp_path):           # two simulated players in a session: 2 online, 1 session
def test_the_file_names_nobody():                          # no online ID, no address of the simulated run in it
```

- [ ] **Step 2: Run** `python -m pytest tests/test_numbers.py`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the full checks. Expected: pass.
- [ ] **Step 5: Commit** `server: collect live numbers`.

### Task 6: The command `status`

**Files:** Create `src/acb/status.py`. Modify `src/acb/__main__.py`, `docs/logging.md`. Test: `tests/test_status.py`.

**Rules**
- `python -m acb status [--config FILE] [--follow] [--json] [--check]` reads the newest run that has a `status.json`. It needs no running server and opens neither the database nor a port.
- The text is for a person: whether it runs, since when, who is on (as numbers), how fast it answers, what went wrong in the last minute and since the start. `--follow` draws it anew every 5 s until Ctrl-C. `--json` prints the file.
- Numbers older than 20 s, without `stopped`: "The server does not answer: its last numbers are from ...". After a stop: "The server was stopped at ...".
- Exit code 0 if the server runs, 1 if not. `--check` prints one line only, for Docker's health check.
- A `status.json` of a later version, or one that cannot be read, is named with its path, without a traceback.

- [ ] **Step 1: Write the failing tests.**

```python
def test_a_running_server(capsys):
def test_old_numbers_are_no_running_server():        # 21 s: exit 1, and the text says so
def test_a_stopped_server():
def test_no_run_at_all():                            # says how to start one, exit 1
def test_a_damaged_file():
def test_follow_ends_with_ctrl_c():
def test_json_is_the_file():
```

- [ ] **Step 2: Run** `python -m pytest tests/test_status.py`. Expected: FAIL.
- [ ] **Step 3: Implement.** Try it beside a server of your own on other ports, with two simulated players.
- [ ] **Step 4: Run** the full checks. Expected: pass.
- [ ] **Step 5: Commit** `server: show the live numbers`.

### Task 7: What the Go server had

**Files:** Create `research/notes/go-parity.md`, `tests/fixtures/go_schema.sql`. Modify `tests/test_import_go.py`, `docs/superpowers/specs/2026-12-24-python-rewrite-design.md` only if a gap needs a decision.

**Rules**
- The note has one table for each kind, and each row is **the same**, **different** (how, and why), **dropped** (why) or **missing**:
  1. every call that a Go handler answers, by protocol and method;
  2. every web address that `uplayserver` answers;
  3. every environment variable `ACB_*` and every flag of both programs (about 55);
  4. every tool in `cmd/tools` and `tools`;
  5. every file that the Go server reads or writes.
- Lists 1 to 3 are taken from the code by a script, not by hand; the script goes into the report, not into git. The Go handlers of list 1 are compared with `Dispatcher.handles`, and any call that only Go answers is **missing**.
- Nothing is called "the same" from its name alone: the row names the test or the note that shows it.
- **Missing** rows go to the owner in the report. They are not built in this task.
- `tests/test_import_go.py` reads the Go server's tables from `internal/store/store.go`. The statements move, unchanged, to `tests/fixtures/go_schema.sql`, with the commit they came from in the first line.
- PC archives (`gamesettings_c1380_d873_s6285.cxb`, and the source tree `C60257`) stay for step 7, and the table says so.

- [ ] **Step 1: Move the schema.** Run `python -m pytest tests/test_import_go.py` before and after. Expected: the same number of tests pass, and nothing in `tests` reads a file under `internal` or `cmd`.
- [ ] **Step 2: Write the lists.**
- [ ] **Step 3: Run** the full checks. Expected: pass.
- [ ] **Step 4: Commit** `research: compare the servers feature by feature`.

### Task 8: Linux and Docker

**Needs the owner first:** a Linux in WSL, with Docker's engine in it. It is a download of about 1 GB, and Windows may want a restart. The commands are given to the owner when this task begins; without them the task waits, and Task 9 goes ahead.

**Files:** Replace `Dockerfile`, `docker-compose.yml`, `.dockerignore`. Modify whatever fails on Linux. Create `docs/running.md`. Test: `tests/test_docker_files.py`.

**Rules**
- **Image:** `python:3.12-slim-bookworm`, installed with `pip install --no-deps .`, a user of its own without a password. Port 80 without root: `setcap cap_net_bind_service=+ep` on the image's Python. `ENTRYPOINT ["python", "-m", "acb"]`, `CMD ["serve", "--config", "/srv/acb/acb.toml"]`. `STOPSIGNAL SIGTERM`, health check `python -m acb status --check`.
- **Compose:** one service, `network_mode: host`, `restart: unless-stopped`, `read_only: true` with a `tmpfs` for `/tmp`, `cap_drop: [ALL]` and `cap_add: [NET_BIND_SERVICE]`, `mem_limit: 512m`. One folder of the host, `/srv/acb`, holds `acb.toml`, `data` and `runs`; the assets are in the image.
- `.dockerignore` keeps out `data`, `runs`, `ref`, `runtime/data`, `runtime/logs`, `runtime/assets/uplay/content`, `runtime/assets/uplay/package-original`, `.env`, `acb.toml`, `.git`. A test reads it and fails if one of them is missing.
- `docs/running.md` is for the owner, one action a step: the settings for a server on the internet (`ticket_trust`, `address`), the ports for the router and the firewall (UDP 21030 and 21031, TCP 80), start and stop, `status`, `logs`, a backup of `data` while the server is stopped, an update, and what no limit can prevent (decision 3).

- [ ] **Step 1: Run the full test suite on Linux** in a copy of the repository inside WSL's own file system. Expected: all pass, with the tests on file links not skipped. Write down each failure before mending it.
- [ ] **Step 2: Mend** what fails, each with a test that also runs on Windows where that is possible.
- [ ] **Step 3: Write the files, and build the image.** Then in the container: `check`, `serve`, `status --check`, and `simulate --server` from beside it. Expected: exit code 0 each, and `docker stop` ends it in under 5 s with `server.stopped` in the log.
- [ ] **Step 4: Search the image** for `.env`, databases, captures and Ubisoft's package files. Expected: none.
- [ ] **Step 5: Run** the full checks on Windows and on Linux. Expected: pass.
- [ ] **Step 6: Commit** `server: run on Linux`, and `docs: guide for running the server`.

### Task 9: Documents that describe this server

**Files:** Modify `README.md`, `docs/README.md` and every file under `docs`, `research/notes`, `patches` and `TODO` that names Go code, `ACB_*` or a Go program (33 files today). Create `tests/test_doc_links.py`.

**Rules**
- **Guides** (`README.md`, `docs/README.md`, `adding-a-handler`, `capture`, `accounts`, `authentication`, `players-and-accounts`, `services`, `uplay`, `uplay-package`, `game-data`, `facebook`, `bootstrap`, `transport`, `matchmaking`, `leaderboards`, `play-now-lifecycle`, `auth-model`, `field-semantics`): they describe the Python server. Where a finding rests on the Go server's behaviour or logs, it says so in one phrase, without a path.
- **Histories** (`findings-log`, `methodology`, `proto-open-questions`, `implementation-notes`, notes with a date): the text stays. A line at the top says that paths under `internal` and `cmd` are in the tag `go-final`.
- `docs/protocol/reference.md` is generated: the sources that cite Go files are changed in the classes, to "Go server, tag go-final" with the file's name.
- `README.md` begins with what the project is, what was shown and by what, and how to start the server in five commands. The status tells live tests 1 to 4 as they stand.
- `tests/test_doc_links.py`: every relative link in a Markdown file outside `docs/superpowers` leads to a file that is there, and every `#` to a heading. No guide has a path under `internal/` or `cmd/`.
- No finding is lost. The report lists every paragraph that was removed, with the reason.

- [ ] **Step 1: Write the failing test** and run it. Expected: FAIL, with the list of files.
- [ ] **Step 2: Rewrite,** one commit for each group: the two READMEs, guides, histories, generated reference.
- [ ] **Step 3: Run** every command in `README.md` and `docs/adding-a-handler.md` as written.
- [ ] **Step 4: Run** the full checks. Expected: pass.

---

## Part B, behind the gate

### Task 10: The move, by the owner

**Files:** Create `docs/cutover.md`. Test: `tests/test_import_go.py` for whatever the move shows.

**Rules**
- The guide has: stop both Go programs; copy `runtime/data` to another drive; `import-go` into a new `data` folder and compare its counts with what the Go server had; `check`; start; sign in with one console and look for level, units and rewards; set new passwords, as imported accounts are locked; then `ticket_trust = "log"`, and later `"enforce"`.
- **The way back** is in it: until the first evening is over, the Go server can be started again with its old folder, which nothing has changed. What was earned meanwhile is then lost, and the guide says so.
- It is tried first with an invented Go database made from `tests/fixtures/go_schema.sql`.

- [ ] **Step 1: Write the guide, and try it** with the invented database. Expected: every command runs as written.
- [ ] **Step 2: Commit** `docs: guide for the move from the Go server`.
- [ ] **Step 3: The owner makes the move** and says what is missing. Whatever it is comes before Task 11.

### Task 11: Removing the Go server

**Starts only when the owner says so in words.**

**Files:** Delete `internal`, `cmd`, `go.mod`, `go.sum`, `Makefile`, `tools/{cxb_toolkit,grant,ppuhash}.py` and those of `tools/feu` that `acb.overlay` replaced, as far as Task 7's list gives them a successor. Modify `.gitignore`, `pyproject.toml` (`extend-exclude`), `README.md`, `CONVENTIONS.md`, the design's status. The branches `uplay-package*` and the folder `runtime/data` are not touched.

- [ ] **Step 1: Tag** the last commit with the Go code: `git tag -a go-final -m "last commit with the Go server"`.
- [ ] **Step 2: Delete, in one commit.** Search the rest for `internal/`, `cmd/`, `.go` and `ACB_`: only histories, dated notes and `docs/superpowers` may have them. `ACB_CAPTURES` stays, as the tests use it.
- [ ] **Step 3: Run** the full checks in a fresh clone, on Windows and on Linux, and build the image. Expected: pass, without Go installed.
- [ ] **Step 4: Commit** `scaffold: remove the Go server`.

---

## Done when

- The floods of the second table are repeated: 20,000 SYN packets from invented addresses, 300 slow downloads, and sign-ins from 50 addresses, each while a simulated player goes to the menu. The player gets there each time, and the server stays under 200 MB. The report has the figures beside those of today.
- `python -m acb status` shows players, sessions, errors and response times while the server runs.
- All tests pass on Linux, and the container starts, answers and stops.
- After Part B: the owner agrees that nothing is missing, and the Go code is gone.

## Not in this step

- Version 1.05, its archive and the PC archives: step 7.
- Translated reward names and the opening film (`TODO`): wishes, not part of the cutover.
- Uploading the repository anywhere.
