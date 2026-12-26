# The replies of step 4 next to those of the Go server

> Paths under `internal` and `cmd` are those of the Go server. Once it is removed, they are in
> the tag `go-final`.

Compared on 2026-12-25. For the calls that got real contents in step 4 of the rewrite: does the Python server give the
reply that the Go server gives for the same request and the same state?

**Yes, but for the differences [below](#where-the-replies-differ), and each of them is meant.** Neither server was
asked by a real game for this.

## How it was compared

| With | What | Where |
|---|---|---|
| Recorded replies of the Go server | The newest one of each call is answered again, field by field | `tests/services/test_against_go.py`, needs the private recordings |
| The Go tests | Their requests, states and expected values, given to the Python server. The replies are read byte by byte, without our message classes | `tests/services/test_go_values.py` |
| The Go tests of the news file, and the failures of the database | Read, and compared with the tests that we have already | the tables below |

The Go tests were read and not run, and no Go code was executed. Where they have a real name, ours has an invented
one.

## Call by call

"Recorded" is the first row above, "values" the second.

| Call | Recorded | Values of the Go tests | Result |
|---|---|---|---|
| `GetAccount` (`0x1D` 3) | yes, a player with an account | `ubiaccount_test.go`: an account that is empty but for its id; after `CreateAccount` name, e-mail, country, both opt-ins, and that it exists | Equal |
| `ReadPlayerStats` (`0x6C` 3) | yes | None: no Go test reads this reply. They test how `SendPlayerStats` is read: five figures, the last of two equal parts, part 1 of two statistics | Equal, but for a failing database |
| `GetNewsChannel`, `GetChannelsByTypes` | yes | None | Equal |
| `GetNumberOfNews`, `GetNewsHeaders`, `GetNewsMessages` (`0x1F` 10, 8, 9) | yes, with the news file of git | `news_test.go`, `newsfile_test.go`: one and more items, another recipient, unknown ids, an empty list, texts that were left out, edits, a damaged file | Equal, but for the limit and future dates |
| `GetRewards` (`0x78` 5) | yes, without a reward | `uplaywin_test.go`: one bought reward, none, no database | Equal, but for the platform |
| `GetPrivileges` (`0x23` 1) | yes | `privileges_test.go`: two granted ones, none, no database | Equal, but for the description |
| Leaderboards by range, for a player, by names (`0x6C` 4, 5, 6) | never recorded | `playerstats_test.go`: every case but one is repeated: order, pages, an empty board, the ME button on short, deep and part-filled boards, friends, a ratio without a divisor, the columns of all boards | Equal |
| Challenge boards (`0x73` 2 to 6) | never recorded | `ac2romeleaderboard_test.go`: size, page, past the end, named players, the rows near one, a player who is missing | Equal below 100 |
| `SubmitStats` (`0x73` 1) | the requests only | An empty reply, stored for the caller | Equal |

The one case that is not repeated is a leaderboard with a failing database, which
`tests/services/test_leaderboards.py` has: an empty list and a total of 0, as in the Go server.

## Where the replies differ

| Call | Go server | Python server | Why |
|---|---|---|---|
| `GetRewards` | The platform that is stored with the reward | Always `PS3`, and each code once | The game skips every other platform, so a reward that was stored with another one would never arrive |
| `GetPrivileges` | A description in words, empty for a number that it does not know | The name of the number, such as `PLAY_ONLINE`, or the number itself | Nothing shows it. It is never empty, as an empty text has crashed a console |
| News | Items may need 946 bytes together | 945 | The header of a reply has 14 bytes, and the Go server counted 13. So one byte more would have made two packets |
| News | An item with a future date is dropped when the file is read, and comes only after the next edit | It is left out until its time, and then comes by itself | It is what somebody who writes a date expects |
| News | A file in which no item can be used clears the news | The old news stay. Only `"items": []` clears them | A mistake in an edit should not empty the menu |
| `ReadPlayerStats` with a failing database | Zeros | An error | The game adds its next match to what it was sent and sends the sum back. Zeros would become permanent |
| `ReadPlayerStats` for more than 10,000 parts in all | Answered. Only 64 players, 256 queries and 256 parts each are the limits | Refused, besides the same three limits | Within the three limits one short request could ask for four million figures |
| `SendPlayerStats`, a value of another type than `int32` | Its `int32` member is stored whatever the type, so mostly a 0 | It is left out, with a warning | The game never sends one. A 0 would erase a total |
| `SendPlayerStats`, experience above 4,294,967,295 | The sum starts again at 0 | It stops there | Nobody loses everything by earning more |
| `GetAccount` with a failing database | "No account" | "There is an account", with the name of the player | "No account" opens the screen to sign in, which could not work either |
| `GetAccount` with `sign_in_screen = false` | "There is an account" with empty texts (its setting for that) | The same with the name of the player | An empty name is what a player without an account has |
| Challenge boards from 100 up | The lowest figure first | The highest first | They hold points: [note](2026-12-25-challenge-replies.md) |
| Challenge boards, equal figures | Ahead is who first sent any figure | Ahead is who first had this one | Nobody loses a rank to somebody who gets as far later |
| Challenge boards with a failing database | An empty board | An error | An empty one would show the player as first of one. The game can handle the error |
| Challenge boards, more than 256 rows or named players in one request | Answered | Refused | As for the other leaderboards, in both servers. No reason was seen to ask for more |
| Challenge boards, a row without a name | Dropped | Cannot happen | Every player in the database has a name |
| Any of these in strict mode, without a valid ticket | Answered | Refused, but `GetRewards` and `GetPrivileges`, which are empty | [Strict mode](../../docs/authentication.md#strict-mode) |

**Sign-ins.** A wrong password is refused with `0x80090004` by both. In the Go server a setting could turn that into a
success, and the Python server has none. It also refuses more than five tries a minute.

## What this does not show

- **No Go test covers these**, so nothing but our own tests stands behind them: the reply of `ReadPlayerStats` for a
  player with results (the recordings have one), the experience of a new player, two rewards at once, `GetNewsHeaders`
  from an offset, and the time of a leaderboard row.
- A Go test says what its author expected, and not what the game accepts. The Go server's leaderboards were drawn by a
  console. No game has opened a challenge board on either server, and none has opened a leaderboard on the Python one:
  [live test 3](live-test-3.md).
