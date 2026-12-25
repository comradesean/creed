# Step 4: Players and Progress Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Players, accounts and progress survive a restart, the old database moves over, and strict mode really proves who a player is.

**Architecture:** `acb.storage` gets one SQLite file and one repository class for each group of tables. The services of steps 2 and 3 that answered for a made-up player now answer from it. Tickets are checked in `acb.formats`, and the dispatcher holds unproven players back in strict mode.

**Tech Stack:** Python 3.12+, standard library only (`sqlite3`, `hashlib.scrypt`). Development: pytest, mypy (strict), ruff.

**Spec:** `docs/superpowers/specs/2026-12-24-python-rewrite-design.md`

## Global Constraints

- Everything in `CONVENTIONS.md` applies. No footers of any kind in commits.
- Python 3.12 or newer, no runtime dependencies. `tests/test_imports.py` holds the "may use" table: `storage` may use only `log`. Do not widen it.
- **Principals keep their values.** Friends and sessions refer to them.
- Never log or print a ticket, key, password, password hash, e-mail address, or the body of a call on `0x0A`, `0x0B`, `0x19`, `0x1D` and `0x23`. Text from a client is logged with a length limit. An event that anybody can cause is limited (`acb.log`).
- Events follow `docs/logging.md`: literal name and text, a row in its table, and new areas `account` and `statistics` in `AREAS`, `acb.example.toml` and the viewer.
- The old database `runtime/data/acbserver.sqlite` is private. It is only read, through a copy, and never by a test. Tests make their own old files with invented rows.
- Tests use `testplayer1` to `testplayer9`, `player1@example.com`, principals from 65536, and never write outside `tmp_path`.
- Read each Go file named in a task in full, with its tests. Its reasons go to `evidence`, a comment or `research/notes`. The Go code itself is not changed.
- A pass by the simulator is written as "simulated", never as "works". End only processes you started, by the handle you got.
- All work is on the branch `python-step-4`. Before every commit: `python -m pytest`, `python -m mypy`, `python -m ruff check`, `python -m ruff format --check` and `python -m acb docs --check` pass.

## What was measured for this plan

On 2026-12-24. Task 8 records the ticket rows in `docs/authentication.md`.

| Found | Consequence |
|---|---|
| All 158 registrations in our recordings carry a ticket signed by RPCN, and all are valid. 157 are different tickets, and none had expired before its recording began | Strict mode may refuse a registration without a fresh, valid ticket |
| The game never checks a ticket. PS3 system software makes it and the game passes it on (`docs/authentication.md`) | There is no key in the game to find |
| Sony's tickets **can** be checked. Other revival projects do it: ECDSA on secp192r1 with SHA-1 over the whole ticket without its signature. Each game or series has its own key. The public key can be computed from genuine tickets: one gives two candidates, a second decides ([ticket notes](https://github.com/LBPUnion/ProjectLighthouse/blob/main/Documentation/Tickets.md), [PubKeyFinder](https://github.com/Slendy/PubKeyFinder), [NPTicket](https://github.com/LittleBigRefresh/NPTicket)) | "Sony's key is unobtainable" in our notes is wrong. No project we found publishes the key of this game, and we have no Sony ticket, so Task 9 builds the tool that finds it |
| The old file: 2 players, 2 accounts, 2 links, 124 multiplayer and 72 single-player statistics, 3 privileges, 4 ledger entries, 1 reward, 1 action. All other tables of player data are empty | These are the counts that the import must print |

## Decisions

The first two follow the owner's answers. The others are open to correction in the review.

1. **Strict mode refuses what it cannot verify,** Sony's tickets included until their key is known. Until now `enforce` in Python only logged the result.
2. **A player without a stored account is told the truth,** so the game opens its sign-in screen. Nobody has shown that screen without the Uplay overlay of step 5. `[accounts] sign_in_screen = false` brings today's answer back if players get stuck there.
3. **A player is bound to a PSN account only by a valid signature.** The Go server also bound unchecked tickets, so a forger could have locked a player out of their own name.
4. **Experience stops at 4,294,967,295** instead of starting again at 0. A value of an unknown type is left out instead of stored as 0, which would erase a total.
5. **If the database fails, reading statistics is refused.** The Go server sent zeros. The game adds a match to what it was sent and submits the sum, so zeros could become permanent.
6. **An old password is not carried over,** as the design says: the account is locked until the owner sets a new one.
7. **`0x19`, `0x24`, `0x23` 2 and 3 and `0x1D` 2 stay unanswered.** No recording has them, and the Go server did not serve the first three.

## Changed while it was built

*Added on 2026-12-25.* Where these differ from the text above and below, they hold.

- **Experience of a match** with the top bit set (0x8000_0000 and up) is left out with a warning: a single -1 would have put a player at the maximum for good. A result that cannot be stored is logged with its figures. (Task 2)
- **The ME board** begins at `max(min(rank - 10, start of the page), 1)`, and gets the padded page of an empty board if the database fails. (Task 3)
- **Challenge boards** rank by the highest score from 100 up and by the lowest below, as EBOOT 1.0 does. The column is `score`. If the database fails, they are refused: an empty board would show the player as first of one. (Task 4)
- **Every sign-in counts** towards the five within a minute, correct ones too, as each costs a hash. Usernames and e-mail addresses must be printable, and a new username has no `@`. The key of a spelling is NFKC, casefold and NFKC again. (Task 5)
- **News:** the limit is 945 bytes, measured; 946 makes two packets. An empty list clears the news. (Task 7)
- **Strict mode** also checks the title of a ticket (`server.titles`), and admits only a player whose binding is in the database, except when it cannot be written. The calls of `0x79`, `GetRewards` and `GetPrivileges` are answered before that, with nothing about a player. The first valid ticket for a player with progress logs a warning. (Task 8)
- **The signature of a PSN ticket** may have up to 56 bytes, and what follows the DER in it is ignored. `psn-key` writes nothing by itself if the recording has more than one issuer or account. (Tasks 8 and 9)
- **More commands:** `accounts release`, and `accounts set-password --sign-out`. (Task 10)
- **The import** also stops for a PSN account that two players have and for an empty name, and names every reward and action that it cannot place. (Task 11)

## Review Focus

- **The disk is full or the file is locked in the middle of play:** nobody's progress is replaced by zeros, the end of a match does not fail in the game, and the log says what was lost. (Tasks 1 and 2)
- **The game sends its result again because the reply was lost:** experience is added once. (Task 2)
- **A name or e-mail with accents, capitals or a trailing space from the on-screen keyboard:** the same person can sign in again, and nobody else can take the name in another spelling. (Task 5)
- **Somebody signs in under another player's name in strict mode and never registers:** they can neither read nor write anything. (Task 8)
- **The import is interrupted, or the old server is still running:** no half-filled database is left that looks complete. (Task 11)

## Files

| File | Holds |
|---|---|
| `src/acb/storage/database.py` (extend), `connection.py` | Schema 2; the connection that turns every `sqlite3.Error` into `StorageError`; `transaction` |
| `src/acb/storage/{players,statistics}.py` (extend), `{accounts,units,leaderboards,match_reports}.py` | One repository class each |
| `src/acb/storage/passwords.py` | scrypt |
| `src/acb/services/players.py` (extend), `leaderboards.py`, `challenges.py`, `account.py`, `rewards.py`, `news.py`, `project_legacy.py` | One class per protocol or small group |
| `src/acb/formats/{ecdsa,npticket,psn_key}.py`, `catalog.py`, `news_file.py` | Curves, tickets, the key finder, the rewards file, the news file |
| `src/acb/import_go.py`, `src/acb/admin.py` | The commands `import-go`, `accounts`, `grant` |
| `docs/players-and-accounts.md`, `research/notes/live-test-3.md` | Guides for the owner |

---

### Task 1: A database that stays

**Files:** Create `src/acb/storage/connection.py`. Modify `src/acb/storage/{__init__,database,players,statistics}.py`, `src/acb/services/dispatcher.py`, `src/acb/{app,check,config}.py`, `src/acb/sim/scenario.py`, `acb.example.toml`. Test: `tests/storage/*`, `tests/services/test_dispatcher.py`, `tests/test_{app,check,config}.py`. Read `internal/store/store.go`.

**Interfaces:**
- Produces: `Config.data: Path | None = Path("data")` (setting `server.data`; `None`, which only code can give, keeps all in memory). `Connection.execute(sql, values=()) -> sqlite3.Cursor` and `Connection.transaction()`, a context manager that may be nested, where the outermost decides. `StorageError` from both, without values from the statement in its text. `Service.if_storage_fails: ClassVar[Mapping[type[Request], Reply]] = {}`. `Players.has(principal: int) -> bool`.

**Schema 2,** as a second migration. All times are whole seconds since 1970, UTC. Every table that names a principal or an account refers to it with `ON DELETE CASCADE`.

| Table | Columns (key in bold) |
|---|---|
| `players` | adds `psn_issuer TEXT`, `psn_account TEXT` (a decimal number: it has 64 unsigned bits), `first_seen`, `last_seen` |
| `statistics` | adds `updated` |
| `privileges` | **`principal`, `privilege`**, `granted` |
| `single_player_statistics` | **`principal`, `board`, `property`**, `value_int`, `value_text`, `value_real`, `type_value`, `write_policy`, `updated` |
| `accounts` | **`account`** AUTOINCREMENT, `username`, `username_key` UNIQUE, `email`, `email_key` UNIQUE, `password` (NULL = locked), `status`, `date_of_birth` (as on the wire), `country_code`, `language`, `opt_in`, `third_party_opt_in`, `first_name`, `last_name`, `gender`, `timezone`, `avatar`, `quote`, `created`, `updated` |
| `account_links` | **`principal`**, `account`, `linked`, `last_sign_in` |
| `ledger` | **`entry`** AUTOINCREMENT, `account`, `at`, `delta`, `kind` (`action`, `reward`, `grant`), `code`, `note` |
| `owned_rewards` | **`account`, `code`, `platform`**, `purchased` |
| `done_actions` | **`account`, `code`**, `completed` |
| `challenge_scores` | **`entry`** AUTOINCREMENT, `principal`, `mission`, `milliseconds`, `friends`, `submitted`; index on `mission, milliseconds` |
| `match_reports` | **`principal`, `session`, `begin`**, `end`, `host`, `has_quit`, `unique_player_max`, `game_mode`, `platform`, `score`, `kill_number`, `updated` |

**Rules**
- The file is `acb.sqlite` in the data folder. `check` tries it without creating anything. `simulate` without `--server` and every test use a temporary folder or memory, never `data`.
- A `StorageError` in a handler is logged as `server.storage_failed` at ERROR, limited, with the call. The caller gets the reply from `if_storage_fails`, or else the usual error.
- The start no longer warns `server.nothing_kept`. It says which file it uses and how many players are in it.

- [ ] **Step 1: Write the failing tests.**

```python
def test_schema_1_becomes_schema_2_with_its_rows():
def test_a_player_and_their_experience_survive_a_new_database_object():
def test_a_locked_file_gives_a_storage_error():        # another connection holds BEGIN IMMEDIATE
def test_a_storage_error_shows_no_values():            # a name in a failing INSERT is not in str(error)
def test_an_inner_transaction_does_not_commit_the_outer():
def test_the_reply_of_if_storage_fails_is_sent():      # and server.storage_failed is logged once for 100 calls
def test_the_app_keeps_players_between_two_runs(tmp_path):   # same principal, same statistics
def test_check_creates_no_database(tmp_path):
def test_simulate_touches_no_data_folder(tmp_path, monkeypatch):  # cwd = tmp_path; no "data" in it afterwards
```

- [ ] **Step 2: Run** `python -m pytest tests/storage tests/test_app.py`. Expected: FAIL.
- [ ] **Step 3: Implement.** `last_seen` changes at a sign-in, not at every call.
- [ ] **Step 4: Run** the full checks. Expected: pass.
- [ ] **Step 5: Commit** `storage: keep players in a file`.

### Task 2: Statistics that are kept

**Files:** Modify `src/acb/storage/statistics.py`, `src/acb/services/players.py`, `src/acb/log/event.py`. Test: `tests/storage/test_statistics.py`, `tests/services/test_menu.py`, `tests/services/test_statistics.py`, `tests/test_app.py`. Read `internal/services/{playerstats,singleplayerstats,sonynp}.go`, `internal/store/spstats.go`, `stats.Record` in `cmd/acbserver/main.go`, and "0x6C", "0x65" and "0x53" in `docs/services.md`.

**Interfaces:**
- Produces: `Statistics.record(principal: int, values: Mapping[tuple[int, int], int]) -> None`; `Statistics.record_single_player(principal: int, board: int, values: Sequence[SinglePlayerValue]) -> None` with the frozen dataclass `SinglePlayerValue(property_id, value_int, value_text, value_real, type_value, write_policy)`.

**Rules for `SendPlayerStats`**
- Statistic 1, every part, is **added** to what is stored, up to `0xFFFF_FFFF`. Every other statistic **replaces** it. Parts that were not sent stay. One transaction for the whole call.
- Values are unsigned: `value.int32 & 0xFFFF_FFFF`. `int64` and `double` are leftovers of the game's memory: neither stored nor compared.
- If one call has a part twice, the last one counts, before the addition.
- A part whose type is not `INT32` is left out, with `statistics.unknown_type` as a warning. A `write_policy` other than 0 for statistic 1 and 2 for the rest is stored by the rule above, with `statistics.unexpected_policy` as a warning: it would be the first sign that the rule is wrong.
- More than 64 statistics or 256 parts in one: nothing is stored, and a warning.
- **The reply is an empty success in every case,** also for an unreadable call, for somebody who is no stored player (Tracking) and if storage fails. By the Go notes an error makes the game treat the match as failed.

**Other rules**
- `ReadPlayerStats` stays as it is, but is refused if storage fails (decision 5).
- `WritePlayerStats` (`0x65` 1): one row for each property, always the caller's, whatever `pid` says. Properties that were not sent stay. The policy is stored, not applied. The reply is an empty success in every case.
- `LookupPrincipalIds` (`0x53` 2): the name is the first 16 bytes up to the first zero. The identity goes back byte for byte as it came. Unknown names are left out.

- [ ] **Step 1: Write the failing tests.**

```python
def test_experience_is_added_and_the_rest_replaced():
    # stored (1,1)=1000 (2,1)=7 (2,2)=9; sent (1,1)=250 (2,1)=8 -> 1250, 8, 9
def test_experience_stops_at_its_highest_value():      # 0xFFFF_FFF0 + 100 -> 0xFFFF_FFFF
def test_a_value_above_2_31_is_read_back_the_same():
def test_the_last_of_two_equal_parts_counts():
def test_a_value_of_another_type_changes_nothing():
def test_a_result_that_cannot_be_stored_is_still_a_success():
def test_reading_is_refused_when_storage_fails():
def test_a_resent_result_is_added_once():              # App: the same datagram twice, then ReadPlayerStats
def test_the_captured_single_player_call_is_stored():  # tests/fixtures/writeplayerstats.hex: 72 rows, board 1
def test_tracking_stores_nothing():                    # principal 105, both write calls: success, no rows
def test_an_identity_goes_back_as_it_came():           # 0x53/2 with bytes after the name's zero
```

- [ ] **Step 2: Run** them. Expected: FAIL. `test_menu.py` asserts today that statistics are dropped: replace that test.
- [ ] **Step 3: Implement,** and correct "0x6C" in `docs/services.md` and the known limits in `research/notes/live-test-2.md`, which say that statistics are dropped.
- [ ] **Step 4: Run** the full checks. Expected: pass.
- [ ] **Step 5: Commit** `services: keep what a match earned`.

### Task 3: The multiplayer leaderboards

**Files:** Create `src/acb/services/leaderboards.py`, `src/acb/storage/leaderboards.py`. Test: `tests/storage/test_leaderboards.py`, `tests/services/test_leaderboards.py`. Read the board parts of `internal/services/playerstats.go` with their tests, and all of `docs/leaderboards.md`.

**Interfaces:**
- Produces: `Leaderboards.board(statistic: int, part: int) -> list[Standing]`, best first; frozen dataclass `Standing(principal: int, name: str, rank: int, values: Mapping[int, int])`.

**Rules**
- Everybody with any part of the statistic is on its board. A missing ranked part counts as 0. Highest value first (unsigned), then the lower principal. Ranks go from 1 without gaps or shared places.
- Derived parts are calculated from the counters, for the order as well as for the columns: `(200 * a + b) // (2 * b)` with 3 = 2/5, 10 = 9/5, 12 = 13/14, 16 = 13/5, 18 = 17/5, 25 = 23/24, 28 = 26/27; and 22 = 11/13 as `(2 * a + b) // (2 * b)`. 0 if `b` is 0. At most `0xFFFF_FFFF`.
- **Every row has every column of its board,** 0 if nothing is recorded, padding rows too. A missing one crashes the game.

| Ranked part | Parts in each row |
|---|---|
| 2 | 2, 1, 3 |
| 3 | 3, 1, 4 |
| 12 | 12, 1, 15 |
| 4 | 4, 5, 13 |
| 25 | 25, 24, 28 |
| 13 | 13, 16, 22 |
| 17 | 17, 18, 19 |
| 1 | 1, 6, 2, 7 |
| any other | itself |

- A row is a `StatContainer` with **principal 0** (a real one makes the game look up each page's names), the name, and one entry with the rank, ratio 0 and `updated` a day ago.
- `ReadLeaderboardByRange`: ranks `first_rank` to `first_rank + count - 1`; 0 is taken for 1; past the end the list is empty. `board_total` is the size of the board.
- `ReadLeaderboardForPlayer` with a count of 0 or 1: the player's row, or none. With more (the ME button): `page = count - 20`, or 10 if that is not above 0; `rank` is the player's, or total + 1; `start = max(rank - 10, 1)`; `page_end = (rank - 1) // page * page + page`; `end = max(min(start + count - 1, total), page_end)`. Ranks past the board are nameless rows of zeros, but a player who is not on it gets a named one at total + 1. `board_total = max(total, end)`. With less the screen says "Update in progress..." for ever.
- `ReadLeaderboardByNames`: only the first query is served. The named players who are on the board, ranked from 1 among themselves. `board_total` is the number of rows rounded up to a multiple of 10, or 0. The plain number hung every FRIENDS board.
- No data or failing storage gives an **empty list, not an error**. A part above 255, a count, a number of queries or of names above 256 is refused.
- 10,000 players must not hold the server up for more than 100 ms for one call: measure it and put the number in the report.

- [ ] **Step 1: Write the failing tests:** each case of `playerstats_test.go` about boards, with its numbers, and

```python
def test_the_order_is_by_value_then_by_principal():
def test_a_derived_part_is_calculated_not_read():      # stored part 3 = 1, parts 2 and 5 = 1 and 3 -> 33
@pytest.mark.parametrize("ranked", [2, 3, 12, 4, 25, 13, 17, 1, 9])
def test_every_row_has_every_column(ranked):           # also the padding rows of ME
def test_me_for_somebody_who_is_not_on_the_board():    # 3 players, count 30: rows 1..10, rank 4 named, total 10
def test_friends_total_is_a_multiple_of_ten():         # 1 -> 10, 10 -> 10, 11 -> 20, 0 -> 0
def test_rows_name_no_principal():
```

- [ ] **Step 2: Run** them. Expected: FAIL. **Step 3: Implement.** **Step 4: Run** the full checks. Expected: pass.
- [ ] **Step 5: Commit** `services: serve the multiplayer leaderboards`.

### Task 4: Challenge scores and match reports

**Files:** Create `src/acb/services/challenges.py`, `src/acb/storage/match_reports.py`. Modify `src/acb/storage/leaderboards.py`. Test: `tests/services/test_challenges.py`, `tests/storage/test_{leaderboards,match_reports}.py`. Read `internal/services/{ac2romeleaderboard,virgin}.go`, `internal/store/{leaderboard,virgin}.go`.

**Interfaces:**
- Produces: `Leaderboards.submit(principal, mission, milliseconds, friends) -> None`; `Leaderboards.challenge(mission: int) -> list[ChallengeRank]`, best first, with the frozen dataclass `ChallengeRank(principal, name, rank, milliseconds)`; `MatchReports.record(principal: int, report: MatchReport) -> None`.

**Rules**
- `SubmitStats` keeps every submission: it is unproven that lower is better in every mission. Of `friend_ids` only the number is stored. The reply is an empty success in every case.
- A board has each player once, with the lowest value, from rank 1. Of equal values, the one **that was set first** is ahead. The Go server compared the first submission of any value, against its own comment.
- `GetFriendScores` and `GetPlayerRanks`: the named players in the order of the board; the second with their ranks on the whole board. `GetRanksCount`: its size. `GetRanks`: `range` counts from 0. `GetRanksNearPlayer`: `count` rows from `index - count // 2`, moved to stay inside; the top for somebody who is not on it. At most 256 rows, players or count; more is refused.
- These rows hold real principals. Failing storage gives an empty list or 0.
- `SendInformation` (`0x76` 1, sent by 1.05 only): a second report about the same match replaces the first, but one with `has_quit` keeps the earlier `game_mode` and `unique_player_max`, which it sends as 4 and 0. The key has `begin`, because session numbers start again with the server. **Check first** in `tests/fixtures/virgin_bodies.hex` that both reports of a match have the same `begin`. If not, record that and use the principal, session and day.

- [ ] **Step 1: Write the failing tests:** the rules above, the four logged `SubmitStats` bodies of the Go tests, all bodies in `virgin_bodies.hex`, and `test_a_better_time_set_later_does_not_win_a_tie`.
- [ ] **Step 2: Run** them. Expected: FAIL. **Step 3: Implement.** **Step 4: Run** the full checks. Expected: pass.
- [ ] **Step 5: Commit** `services: keep challenge scores and match reports`.

### Task 5: Ubisoft accounts

**Files:** Create `src/acb/storage/{accounts,passwords}.py`. Modify `src/acb/services/account.py`, `src/acb/config.py`, `acb.example.toml`. Test: `tests/storage/test_accounts.py`, `tests/storage/test_passwords.py`, `tests/services/test_account.py`. Read `internal/services/ubiaccount.go`, `internal/store/ubiaccount.go` and `docs/accounts.md`.

**Interfaces:**
- Produces: `hash_password(password: str) -> str` and `password_matches(password: str, record: str) -> bool`; frozen dataclass `Account` with the columns of the table but the password and the keys, and `locked: bool`; `Accounts` with

```python
def create(self, new: NewAccount, principal: int) -> Account: ...  # links it; raises NameTaken or EmailTaken
def of_player(self, principal: int) -> Account | None: ...
def sign_in(self, login: str, password: str, principal: int) -> Account | None: ...  # links it
def by_username(self, username: str) -> Account | None: ...
def username_taken(self, username: str) -> bool: ...
def email_taken(self, email: str) -> bool: ...
def set_password(self, account: int, password: str) -> None: ...
def all(self) -> list[Account]: ...
```

- Setting: `[accounts] sign_in_screen = true`.

**Rules**
- **Text:** the wire gives one character for each byte. Turn it into UTF-8 before it is trimmed, measured or compared, and refuse what is no UTF-8 as an unreadable call. The key of a name or e-mail is `unicodedata.normalize("NFKC", text.strip()).casefold()`. The database's UNIQUE decides, not a look before it.
- **Passwords:** scrypt with N = 2^14, r = 8, p = 5, a salt of 16 bytes and a key of 32, stored as `scrypt$14$8$5$<salt>$<key>` in base64, compared with `hmac.compare_digest`. Never trimmed. An empty one, and a locked account, never match.
- Hashing holds up the whole server for a moment. So after 5 failed sign-ins or 5 new accounts within 60 seconds from one IP address, more are refused without hashing.
- **`CreateAccount`** collects the problems in this order: username not 3 to 15 bytes: 0. E-mail under 5 characters, last `@` not after the first character, or last `.` before position 4 or before the `@`: 3. Password without a digit or with only digits: 2. Username in the password, capitals or not: 7. Only without any of these: name taken 8, otherwise e-mail taken 10. Unreadable or storage fails: 1.
- Success: account and link in **one transaction**, which Task 6 extends by the sign-up units and privileges. The reply has the whole account and no problems. A refusal has an empty account and the problems. An empty birth date becomes 1 January 1980. Status 2, avatar `9`, gender `M`.
- **`GetAccount`:** a linked player gets their account with `exists=True`, an empty password and gender 0. Without one, only the id, and `exists=False`. With `sign_in_screen = false`, or if storage fails, today's made-up account with `exists=True`. The id is always made from the **principal**.
- **`LinkAccount`:** the login is trimmed and compared with e-mails first, then with names. Success is an empty reply. Every failure is `0x80090004`: the screen takes `0x80030064` and `0x80030065` for success.
- **`ValidateUsername`** 8 and **`ValidateEmail`** 10 if taken; free if storage fails. No suggestions.
- Every call of `0x1D` with a class has an `if_unreadable` reply, but `LinkAccount`, which is refused. No answer at all hung the console behind a spinner.
- Events: `account.created`, `account.signed_in`, `account.sign_in_refused` (never why, never the login), `account.too_many_attempts`.

- [ ] **Step 1: Write the failing tests:** one for each rule above, and

```python
def test_the_same_person_in_another_spelling():
    # created as "Élodie " -> sign_in("éLODIE", ...) works, creating "élodie" gives problem 8
def test_a_failure_halfway_leaves_no_account():       # storage fails at the link: name still free, reply code 1
def test_a_locked_account_cannot_be_signed_in_to_or_taken():
def test_get_account_right_after_registering_says_it_exists():
def test_a_second_console_links_to_the_same_account():
def test_no_event_shows_a_password_an_email_or_a_login():
```

- [ ] **Step 2: Run** them. Expected: FAIL. **Step 3: Implement.** **Step 4: Run** the full checks. Expected: pass.
- [ ] **Step 5: Commit** `services: real Ubisoft accounts`.

### Task 6: Units, rewards, actions and privileges

**Files:** Create `src/acb/storage/units.py`, `src/acb/formats/catalog.py`, `src/acb/services/rewards.py`. Modify `src/acb/storage/players.py`, `src/acb/services/{account,lobby}.py`, `src/acb/{app,check,config}.py`, `acb.example.toml`. Test: beside each. Read `internal/services/{uplaywin,welcome,privileges}.go`, `internal/store/{ubiprogress,privileges}.go`, `internal/uplay/catalog.go`.

**Interfaces:**
- Produces: `Units` with `balance(account) -> int`, `credit(account, delta, note) -> None`, `complete(account, code, award) -> bool` (whether it was new), `buy(account, code, platform, price) -> Purchase` (`BOUGHT`, `OWNED`, `TOO_FEW`), `give(account, code, platform) -> bool`, `owned(account) -> list[OwnedReward]`, `completed(account) -> set[str]`. `Players.privileges(principal) -> list[int]`, `Players.grant(principal, privilege) -> bool`. `load_catalog(path: Path) -> Catalog` with `rewards` and `actions`, ValueError on a damaged file.
- Settings: `[game] sign_up_units = 10`, `granted_privileges = []` (numbers of `PrivilegeKey`; the settings reader learns lists of whole numbers).

**Rules**
- The balance is the sum of the ledger, shown as 0 if it is below. An entry keeps the amount of its day. An action is paid once, a reward bought once, each in one transaction with its entry. Award 0 writes no entry. `buy` is tested here and used in step 5.
- `GetRewards`: every reward the caller's account owns, `purchased=True`, platform `PS3`, with the catalog's texts, or only the code if the catalog lacks it. **Never an error:** the game waits for it at each start.
- `SetActionCompleted`: one action. An unknown code is answered bare and pays nothing. `SetActionsCompleted`: the whole catalog. A player without an account gets the answer, and nothing is stored; the game sends all of them again at its next sign-in.
- `GetActions`: the whole catalog once after an account was created, and nothing otherwise. That is what opens the welcome page. The mark is in memory and does not survive a restart. `GetUserToken`: empty.
- `GetPrivileges`: the caller's, by number, with the names of `PrivilegeKey`; an empty list if storage fails. `granted_privileges` are given to the principal when an account is created on it.
- Sign-up units: kind `grant`, note `registration bonus`; 0 gives none. They and the privileges are written in the transaction of Task 5 that creates the account: if one fails, there is no account.
- A damaged catalog stops the start and shows in `check`; a missing one is an empty catalog with a warning.

- [ ] **Step 1: Write the failing tests:** each rule above, and `test_two_reports_of_an_action_pay_once`, `test_too_few_units_buy_nothing`, `test_a_failing_ledger_leaves_no_account`, `test_a_price_change_does_not_change_the_past`.
- [ ] **Step 2: Run** them. Expected: FAIL. **Step 3: Implement.** **Step 4: Run** the full checks. Expected: pass.
- [ ] **Step 5: Commit** `services: units, rewards and privileges`.

### Task 7: News and Project Legacy

**Files:** Create `src/acb/formats/news_file.py`, `src/acb/services/project_legacy.py`. Modify `src/acb/services/news.py`, `src/acb/{app,check,config}.py`, `acb.example.toml`. Test: `tests/formats/test_news_file.py`, `tests/services/test_{news,project_legacy}.py`. Read `internal/services/{news,newsfile,facebook}.go` and `docs/facebook.md`.

**Interfaces:**
- Produces: `NewsFile(path: Path)` with `items() -> tuple[NewsItem, ...]`; frozen dataclass `NewsItem(title, body, link, date: datetime | None)`.
- Settings: `[project_legacy] save_id = 1, cash = 0, collections = 0, landmarks = 0, contracts = 0`, and the table `[project_legacy.assassins]` of `id = xp`.

**Rules for the news**
- `assets/news.json`: `{"version": 1, "items": [{"title", "body"?, "link"?, "date"?}]}`. Unknown keys are ignored: our own file has `_readme`. Body defaults to the title, link to `This server publishes no news link.` Dates: `YYYY-MM-DD`, `YYYY-MM-DD HH:MM` or RFC 3339, UTC; without one, a day ago. **No text is ever empty:** that crashed a console.
- Left out with a warning, the others kept: an item without a title, with a bad date or one in the future. The list ends before the item that would bring it over 946 bytes, at 55 bytes for each item and the UTF-8 length of its texts. A longer reply hung the loading screen.
- Read again at each call, by its contents. If it is then missing, damaged or has no valid item, the last good items stay, with one warning for each new problem. A file that appears after the start is used. At the start a missing one means no news, and a damaged one stops it.
- `GetNumberOfNews`, `GetNewsHeaders`, `GetNewsMessages`: ids are places in the file from 1; 0 or nothing for another recipient; `GetNewsMessages` leaves out unknown ids. The answers for the present file must equal the Go server's. `GetChannelsByTypes` stays empty: an entry would announce maintenance.

**Rules for Project Legacy** (`0x79`, all nine calls)
- The six reading calls give the settings, the same for every player. The three updates are logged and dropped. None is ever refused, unreadable or not. `save_id` 0 is a settings error: it stops everything in the game. Landmarks has 13 bits and contracts 25.
- 1.0 has no menu entry for it without title update 01.01. Say so in `acb.example.toml`, and that a value above 0 for `collections` gives both capes for good.

- [ ] **Step 1: Write the failing tests:** each rule above, `test_an_edit_of_the_same_length_is_seen` and `test_an_edit_that_breaks_the_file_keeps_the_news`.
- [ ] **Step 2: Run** them. Expected: FAIL. **Step 3: Implement.** **Step 4: Run** the full checks. Expected: pass.
- [ ] **Step 5: Commit** `services: news from a file, and Project Legacy`.

### Task 8: Strict mode that proves who a player is

**Files:** Create `src/acb/formats/ecdsa.py` (replaces `secp224k1.py`). Modify `src/acb/formats/npticket.py`, `src/acb/services/{secure,caller,dispatcher}.py`, `src/acb/storage/players.py`, `src/acb/{app,check}.py`, `acb.example.toml`, `docs/{authentication,accounts}.md`. Test: `tests/formats/test_{ecdsa,npticket}.py`, `tests/services/test_secure.py`, `tests/test_app.py`. Read `internal/services/secure.go` and `internal/npticket/verify.go`.

**Interfaces:**
- Produces: frozen dataclass `Curve` with `SECP224K1` and `SECP192R1` (parameters from SEC 2, the source named); `Curve.multiply`, `Curve.add`, `Curve.verify(key, digest, signature)`, `read_public_key(pem: bytes, curve: Curve)`, `write_public_key(curve, key) -> bytes`. `NpTicket.whole: bytes`, the ticket without its signature, and `issuer`, which is text if it is printable ASCII and otherwise lower-case hex. `TicketChecker(trust, rpcn_key: Path, psn_keys: Path)`. `Players.psn_account(principal) -> tuple[str, str] | None`, `Players.bind(principal, issuer, account)`. `Caller.vouched: bool`.

**Rules**
- RPCN: as now. Any other issuer: the key in `<data>/psn_keys/<issuer>.pem`, SHA-1 on secp192r1 over `whole`. Up to two bytes after the signature's DER are ignored, which Sony pads. The issuer comes from the client: only 1 to 16 letters and digits are ever used as a file name. No such file: `FOREIGN_ISSUER`.
- `off` and `log` never refuse. A valid ticket whose name is the signed-in name binds the player to its issuer and account, in `log` and `enforce`. `log` warns about everything that `enforce` would refuse.
- `enforce` refuses a registration with `ACCESS_DENIED` unless its ticket is readable, `VALID`, not expired, has the signed-in name, and matches the binding if there is one. If the binding cannot be read, it is refused too. `Register` (`0x0B` 1) has no ticket and is refused.
- In `enforce`, every call but those of `0x0A` and `0x0B` is refused with `ACCESS_DENIED` until the connection is vouched for. `player.not_vouched_for`, limited.
- **Measure first,** in `ref/captures`: which calls come before the registration on a connection, and with whose ticket Tracking (principal 105) registers. If a rule above would refuse a captured connection, change the rule by the smallest amount and record it.
- `check` says for `enforce` which issuers have a key, and that others are refused.
- `docs/accounts.md` and `docs/authentication.md` say that Sony's key is unobtainable and its issuer `np`. Correct both, with the sources from this plan. That secp192r1 and SHA-1 hold for **this** game stays "expected" until Task 9 finds a key.

- [ ] **Step 1: Write the failing tests.**

```python
def test_secp192r1_against_published_vectors():        # NIST CAVP SigVer P-192 with SHA-1: one pass, one fail; name the file
def test_a_psn_ticket_with_our_key_is_valid():         # key and ticket made in the test, binary issuer
def test_an_issuer_cannot_name_a_path():               # "..\\x", "a/b", 17 characters -> FOREIGN_ISSUER, no file opened
@pytest.mark.parametrize("ticket", ["none", "unreadable", "unsigned", "forged", "expired",
                                    "another name", "another account", "unknown issuer"])
def test_enforce_refuses(ticket): ...                  # and with "log" the same is admitted with a warning
def test_an_unchecked_ticket_binds_nobody():
def test_who_never_registers_can_do_nothing():         # App, enforce: sign in, connect, SendPlayerStats and ReadPlayerStats refused
def test_every_captured_registration_passes_enforce(captured_calls):  # at the time of its recording
```

- [ ] **Step 2: Run** them. Expected: FAIL. **Step 3: Implement.** **Step 4: Run** the full checks. Expected: pass.
- [ ] **Step 5: Commit** `services: strict mode refuses who it cannot verify`.

### Task 9: Find Sony's key for this game

**Files:** Create `src/acb/formats/psn_key.py`. Modify `src/acb/__main__.py`, `docs/authentication.md`, `research/notes/open-questions.md`. Test: `tests/formats/test_psn_key.py`, `tests/test_private_output.py`.

**Interfaces:**
- Consumes: Task 8's `Curve`, `NpTicket.whole`, `write_public_key`.
- Produces: `candidates(digest: bytes, signature: bytes) -> set[tuple[int, int]]`, `find_key(tickets: Sequence[NpTicket]) -> tuple[int, int] | None`, and `python -m acb psn-key RECORDING...`.

**Rules**
- For a signature `(r, s)` and digest `e`, every curve point R whose x is `r` or `r + n` gives the candidate `r^-1 * (s * R - e * G)`. The key is the candidate that all different tickets of one issuer share. It must also pass `verify` for each.
- The command reads the registrations in `traffic.acbcap` files, needs two different tickets of the same issuer, writes `<data>/psn_keys/<issuer>.pem`, and does not overwrite a file with another key. It prints counts and the issuer, never a name, a ticket or an account. RPCN's tickets are counted and skipped.
- If no candidate is shared, it says that the tickets are not signed as expected and writes nothing.
- The guide says what the owner needs: a real PS3 signed in to Sony's PSN, `traffic_log = true`, and two starts of the game. Add this to the open questions with what to look for.

- [ ] **Step 1: Write the failing tests:** `test_two_tickets_give_the_key`, `test_one_ticket_is_not_enough`, `test_tickets_of_two_keys_give_none`, `test_repeats_of_one_ticket_count_once`, `test_another_key_is_not_overwritten`, `test_the_output_names_nobody`. Tickets and keys are made in the test.
- [ ] **Step 2: Run** them. Expected: FAIL. **Step 3: Implement.** **Step 4: Run** the full checks. Expected: pass.
- [ ] **Step 5: Commit** `tools: find the public key of PSN tickets`.

### Task 10: The owner's commands

**Files:** Create `src/acb/admin.py`, `docs/players-and-accounts.md`. Modify `src/acb/__main__.py`. Test: `tests/test_admin.py`. Read `tools/grant.py`.

**Commands**

| Command | Does |
|---|---|
| `accounts list` | Each player with principal, name and account, and whether it is locked |
| `accounts set-password NAME` | Asks twice without showing it; the same rules as Task 5; unlocks the account |
| `grant privilege PLAYER ID...` | Gives extras; `--list` shows the numbers and names |
| `grant units PLAYER AMOUNT` | Adds a ledger entry of kind `grant`; may be negative |
| `grant reward PLAYER CODE...` | Gives without charge; `--list` shows the catalog |

**Rules**
- `PLAYER` is a name or a principal; a name of digits only is found as a name first. An unknown player, account, number or code is an error in one line, exit 1, and nothing is changed. Units and rewards need an account.
- They work while the server runs. They never create a database. A password is never an argument, and never printed.

- [ ] **Step 1: Write the failing tests:** each command and rule, and `test_a_grant_is_seen_by_a_running_app`.
- [ ] **Step 2: Run** them. Expected: FAIL. **Step 3: Implement,** and run every command of the guide as written.
- [ ] **Step 4: Run** the full checks. Expected: pass.
- [ ] **Step 5: Commit** `tools: accounts and grant`.

### Task 11: The import

**Files:** Create `src/acb/import_go.py`. Modify `src/acb/__main__.py`, `docs/players-and-accounts.md`. Test: `tests/test_import_go.py`. Read all of `internal/store/store.go`, `migrate_test.go` and `internal/store/ubiprogress.go`.

**Interfaces:**
- Produces: `import_go(source: Path, target: Path) -> ImportReport` with `counts: Mapping[str, tuple[int, int]]` (table → read, written) and `left_out: Mapping[str, int]`; `ImportFailed` with one line; `python -m acb import-go FILE`.

**Rules**
- The source is copied with its `-wal` and `-shm` to a temporary folder, and only the copy is opened, then checked with `integrity_check`. If the source changed while it was copied, it stops and says to stop the old server.
- The target is `acb.sqlite` in the data folder. If it exists, it stops. It is written under another name in one transaction and renamed at the end, so an interrupted import leaves no `acb.sqlite`.

| Old | New |
|---|---|
| `accounts` | `players`, same principals; `np_account` becomes `psn_account` with the issuer `RPCN`, which signed every ticket we recorded; 0 or empty means none |
| `allocator` | The next principal is never below the old one |
| `statistics`, `sp_statistics`, `privileges` | the same rows |
| `ubi_accounts`, `ubi_links` | `accounts` with `password` NULL, `account_links`; keys made anew. Columns that an older file lacks are empty |
| `ubi_ledger`, `ubi_owned_rewards`, `ubi_done_actions` | the same rows |
| `leaderboard_submissions`, `virgin_sessions` | `challenge_scores`, `match_reports` |
| `uplay_wallet`, `uplay_rewards`, `uplay_actions`, `progression` | Nothing, but each row must already be in the newer tables; otherwise it stops and names table and principal. An owner with such a file starts the old server once, which moves them |
| `presence`, `uplay_sessions`, `server_keys`, `ubi_profile` | Left out, and the count is said |

- An unknown table with rows, a value of an unexpected type, or two accounts whose new keys are the same: it stops, names table and key, and writes nothing.
- It prints each table with "read" and "written", then which accounts need `accounts set-password`, by name.

- [ ] **Step 1: Write the failing tests:** an invented old file with every table, made from the Go schema, and one test for each rule above; `test_the_source_is_unchanged` compares the hash of all three files.
- [ ] **Step 2: Run** them. Expected: FAIL. **Step 3: Implement.**
- [ ] **Step 4: Run** the full checks. Then import the owner's file into the **scratch folder,** not into `data`. Expected: 2 players, 2 accounts, 2 links, 124 and 72 statistics, 3 privileges, 4 ledger entries, 1 reward, 1 action. Put only the counts in the report, and delete the result.
- [ ] **Step 5: Commit** `tools: import the Go server's database`.

### Task 12: A restart, and live test 3

**Files:** Modify `src/acb/sim/scenario.py`, `README.md`, `docs/{README,accounts,leaderboards,services}.md`, `research/notes/{live-test-2,open-questions}.md`. Create `research/notes/live-test-3.md`. Test: `tests/sim/test_scenario.py`.

- [ ] **Step 1: Write the failing test** `test_progress_survives_a_restart`: a simulated player on a bad network finds no account, creates one, sends a match result of 250 experience, reports an action and reads its board. The server stops and starts again with the same folder. The player signs in again and has the same principal, the account, 1,250 experience, the units and rank 1. In `enforce` with a key of its own the same passes.
- [ ] **Step 2: Run** it. Expected: FAIL. **Step 3: Implement** what the scenario needs.
- [ ] **Step 4: Compare with the Go server.** For the same request and state, compare the replies of `GetAccount`, `ReadPlayerStats`, the news calls, `GetRewards`, `GetPrivileges` and each board with the Go tests' expected bytes or values. Record each difference with its reason in `research/notes/2026-12-24-step-4-replies.md`.
- [ ] **Step 5: Write live test 3** for the owner, with what to look for in `python -m acb logs`:
  1. **One console:** import, `accounts set-password`, start. The game accepts the linked account, and the menu shows the old progress.
  2. **A new PSN user:** does the sign-in screen open without the overlay? Create an account there, then sign in. If it is stuck: `sign_in_screen = false`, start again, and send the log.
  3. **Restart the server:** account, statistics, units and privileges are still there. Boards, ME and FRIENDS open.
  4. **Two consoles, with live test 2:** note the experience before and after two matches. The total grows by what each match earned, not by more. This settles whether 0 means "add".
  5. **`enforce`:** the same console still plays. It needs RPCN.
  6. **Only with a real PS3 on Sony's PSN:** Task 9.
- [ ] **Step 6: Run** the full checks and every command in the changed guides. Expected: pass.
- [ ] **Step 7: Commit** `sim: progress survives a restart`.

## Done when

- `python -m acb import-go` prints the counts above for the owner's file.
- The restart scenario passes, simulated, under packet loss, also in strict mode.
- `research/notes/live-test-3.md` is ready. **Live test 3** itself needs the owner and the game.
