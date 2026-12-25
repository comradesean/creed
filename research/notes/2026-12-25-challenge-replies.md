# How the 1.0 game reads the challenge boards (2026-12-25)

Protocol `0x73`, `AC2RomeLeaderboard`: what the single-player game does with the replies and what it
submits. Read from `EBOOT.elf` 1.0 without running it, and every address here is in that program.
"Proven" means that the instructions show it, "inferred" is our reading. No call that reads a board was
ever recorded, so a live test is still missing.

In short:

- The replies have the layout of the classes in `acb.messages.rome_leaderboard`.
- Boards from 100 up hold points and higher is better. Those below hold a time and lower is better.
- The time is not in milliseconds, whatever the DDL calls it, but most likely in hundredths of a second.
- Ranks count from 1, the `offset` of a page from 0.
- An empty board, a missing player and an error are all handled. An empty name does no harm.

## The decoders

The dispatcher `0x705f0` takes the methods 1 to 6 by its table at `0x7063c`. All of this is proven.

| Method | Case | Reads |
|---|---|---|
| 1 `SubmitStats` | `0x7068c` | nothing |
| 2 `GetFriendScores` | `0x70694`, `0x15effb0`, `0x15efe98` | list of `StatboardEntry`. The program has no writer for the request |
| 3 `GetPlayerRanks` | `0x706d4`, `0x15efca8`, `0x15efb78` | list of `LeaderboardEntry` |
| 4 `GetRanksCount` | `0x706c4`, `0x15e9154` | one U32 |
| 5 `GetRanks` | `0x706b4`, `0x15efca8` | as 3 |
| 6 `GetRanksNearPlayer` | `0x706a4`, `0x15efca8` | as 3. No writer for the request either |

- `StatboardEntry`, `0x3ad5e8`: U32 (`0x3ad60c`), string (`0x3ad620`), U32 (`0x3ad634`).
- `LeaderboardEntry`, `0x215e2c`: U32 (`0x215e54`), then at once a `StatboardEntry` (`0x215e60`). Neither has
  a header, a length or a version in front.
- A list is a U32 count (`0x15efc08`, `0x15eff28`), then the elements.
- A string is a U16 length (`0x750484`), then that many bytes. With length 0 it stays empty.
- Scores and ranks are compared unsigned (`0x20d898`, `0x20d8b8`, `0x13030bc`, `0x130ebf4`).
- The loops ignore the result of each read, and nothing limits the count. A count larger than the body
  gives rows of junk, not an error.

## What the game does with the values

### The direction

Proven, at four places:

- `0x2761a0` compares the number of the board with 99 before it sorts the friends' rows. Up to 99 it takes the
  comparison `0x20d88c`, smaller score first. Above, `0x20d8ac`, larger score first.
- `0x1302fa4` puts the player's own row among them by the same rule, with the constant 100 at `0x1b89c24`.
- `0x21da98` queues a score for a board. It replaces a queued one only by a smaller one. `0x21e360` adds 100 to
  the number (`0x21e370`) and replaces only by a larger one.
- The menu takes board 100 + `+0x24` of a `VRMissionMissionInfo` if its field `+0x30` is 2 or 3, else board
  `+0x28` (`0x13216f8` to `0x132171c`, `0x1321cd4`).

So of the 23 logged submissions, those for 7 to 31 are times and those for 103 to 107 are points.

### The unit of a time

- Proven, `0x12e2d40` to `0x12e2da4`: the value is ticks / 30000.0 * 100.0 + 0.5, cut to an integer. The constants
  are at `0x1ce64e4`. The game compares it with the medal's requirement times 100 (`0x12e2df4`).
- Inferred: 30000 ticks are a second, so the unit is 1/100 s. The code that fills the clock was not found.
  The logged 2265 to 9210 would then be 22.65 s to 92.10 s, which suits a mission. Milliseconds would make it
  2 to 9 s.
- Proven: a score of 0 or 0xFFFFFFFF is shown blank (`0x130e25c` to `0x130e268`). Any other goes to the Flash
  film as it is (`0x130e158`).

### Rank and page

Proven:

- The game shows the server's rank. A row of a page appears only if `offset < rank < offset + size + 1`
  (`0x130ebf4`, `0x130ebfc`), on line `rank - 1` (`0x130ec28`).
- `size` is 50 and `offset` 0 until the film sets others (`0x130296c`, `0x1302964`).
- The friends' rows are placed by their score, but shown with the server's rank (`0x130e87c`).
- If the server does not have the player's own score, the game makes the row itself with rank and count
  `count + 1` (`0x1302894` to `0x13028b4`). It adds the row to a page that is empty or ends with rank
  `count` (`0x13036ec` to `0x1303720`). So the ranks of a page must rise without gaps, and the count must be
  the last rank.

### What is submitted

- Proven: after a mission the game submits the saved best, also if the new result was worse (`0x12e2ec4`,
  `0x12e3630`). `0x12e5730` queues every saved best at once, without times never set (-1) and points of 0.
- Inferred: its caller `0x77734c` runs when a save is loaded. That would explain the burst of 23.
- Proven: a score leaves the queue whether the call succeeds or fails (`0x227030` to `0x227050`).
- Proven: `friend_ids` are the principals of the PSN friends (`0x226ff0`), the list that `GetPlayerRanks` uses
  too. Only the menu fills it, by `LookupPrincipalIds` (`0x743674`, copied by `0x22dcac`). Before the menu was
  opened it is empty.

## Empty replies and errors

| Reply | What the game does | |
|---|---|---|
| Empty page (5) | No rows, and the own row if the server does not have it (`0x13036d8`) | proven |
| No record (5 with offset 0 and size 1) | No world record (`0x12fe668`) | proven |
| The own player missing (3) | The own row is made from the save (`0x1302840`) | proven |
| No friends (3) | Only the own row (`0x1302fa4`) | proven |
| An error | The own row is shown, the rest is missing, and the flag `+0xae` is cleared (`0x13201e0`) | proven |
| After an error | `VirtualMissionVerifyOnlineServer` (`0x12fb3e8`) opens a dialog with text 0x45f3f | proven |
| | The dialog says that the server is not available | inferred, the text was not found |
| An empty name | The row has an empty text (`0x15c667c`) | proven |
| A principal without an identity | Nothing while a board loads. Only the card of a chosen row asks (`0x22da98`), and then does not open (`0x2763f8`) | proven |

An empty board after a failure of the database would show the player as first of one, which is false. An error
shows the same row, but the game knows that the service failed. So our server answers with an error.

A row that cannot be resolved is a known crash of the multiplayer boards. No path to one was found here.

## The screen

- Proven: the calls hang on commands that the Flash film sends to the class `VRMissionsMenu` (`0x132124c`).
- Inferred: that menu is the "Animus Virtual Training Program". That the film sends every command was not
  checked.

| Command | Calls, in this order (`0x130f3a4`) |
|---|---|
| `LeaderboardPreviewInfo` (`0x13214a0`) | `0x53` 2; 4; 3 for the player; 5 for the record; 3 for the friends |
| `LeaderboardAllInfo`, `LeaderboardAll` (`0x1321780`, `0x1321ff0`) | 4; 3 for the player; 5 for a page |
| `LeaderboardFriendInfo`, `LeaderboardFriend` (`0x1321a20`, `0x1322288`) | `0x53` 2; 4; 3 for the player; 3 for the friends |
| `LeaderboardShowGamercard` (`0x13224dc`) | `0x53` 1 |

`0x53` 2 is sent only if there are friends and the list was not fetched yet. What is still open is in
[open-questions.md](open-questions.md).
