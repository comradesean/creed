# Live test 1: the game reaches the multiplayer menu on the Python server

**Passed on 2026-12-24.** What was seen is under [Results](#results).

## Goal

`.venv\Scripts\python.exe -m acb serve` takes the real game, version 1.0 under RPCS3, from its first request to the
multiplayer menu. So far only a simulated player has done that (`.venv\Scripts\python.exe -m acb simulate`). The
simulated player follows our captures, so this test is the first proof that the game accepts the
new server.

## Known limits for this test

- Uplay's overlay does not work. It comes with step 5 of the rewrite.
- Hosting, joining and searching for matches are not part of this test. Live test 2 covers them.
- Nothing is kept: players and statistics are gone when the server stops. *Changed in step 4, after this
  test: the server now keeps the players in `data\acb.sqlite`.*
- A new player starts with 1000 XP (the setting `starting_xp`).

## Preparation

1. **Stop the Go server**, both `acbserver` and `uplayserver`: close their windows, or press Ctrl-C in
   each. With Docker, `docker compose down`.
2. **Have version 1.0 without title updates.** RPCS3 starts an installed update in place of the disc.
   If the game list shows a version above 01.00 for the game, move the folder
   `dev_hdd0\game\BLUS30537` out of `dev_hdd0\game` for the test, and move it back afterwards. It
   holds the update; anything else installed there is away for the test too.
3. **Open PowerShell in the repository folder.** Every command below is typed there.
4. **Write `acb.toml`** in the repository folder (`notepad acb.toml`). If you already have one, keep
   a copy of it, to put back at the end. This is all it needs for RPCS3 on the same PC; everything
   left out keeps its default, and `acb.example.toml` lists the settings.

```toml
[server]
# The address the game is told to use. RPCS3 on this PC: leave 127.0.0.1.
address = "127.0.0.1"
# Records every datagram in the run's folder. The file holds tickets: never share it.
traffic_log = true

[game]
starting_xp = 1000

[logging.file]
# Every event, for the searches of this guide. The window shows less.
default = "DEBUG"
```

### If the address is not 127.0.0.1

You need another address only if RPCS3 runs on another PC. `ipconfig` shows this PC's "IPv4
Address" on your network. Put it in `address`, for example (**replace it, this one is an example**):

```toml
address = "192.0.2.10"
```

- Enter the same address in RPCS3's IP swap list (step 3 below). That also holds when RPCS3 is on
  this same PC and you chose a network address anyway.
- `address` is what the game is told to connect to. `listen` is where the server accepts
  connections. Leave `listen` out: with a network address the server then listens on every network
  of the PC.
- Windows may ask to allow Python through the firewall when `serve` starts. Allow it on private
  networks. If you decline, the game on another PC cannot reach the server.

## Steps

### 1. Stop the Go servers

See Preparation.

### 2. Check, then start the server

```powershell
.venv\Scripts\python.exe -m acb check
```

When all is well, it prints:

```
note: server.ticket_trust is "log": a PSN ticket with a wrong signature is only logged, so anyone can log in under any name. So is one for a title that is not in server.titles: UP0001-BLUS30537_00
the server can start
```

A line that begins with `error:` names what is in the way. `UDP port 21030 is in use or reserved` or
`HTTP port 80 is in use` usually means that the Go server still runs. `netstat -ano | findstr ":80 "`
shows the number of the process that holds port 80.

```powershell
.venv\Scripts\python.exe -m acb serve
```

When all is well, it prints these two lines and then waits (with your date, time and folder). The
warning is expected.

```
... INFO    server       server started: login on UDP 21030, secure server on UDP 21031, HTTP on 80; listening on 127.0.0.1, the game is told 127.0.0.1; logs in runs\<date and time>
... WARNING server       players and statistics are not kept: they are gone when the server stops
```

*Since step 4 there is no such warning. The first line ends with the number of players and the file they
are kept in instead, such as `; 0 players in data\acb.sqlite`.*

Leave this window open. Ctrl-C in it stops the server. It then prints a line that contains `closed, the
server stopped, after` for each connection that is still open, and `server stopped` as the last line.

To copy lines, or to look for some, open a **second** PowerShell window in the repository folder. This
shows there what the server's window shows, from the start of the run, and new lines as they come:

```powershell
.venv\Scripts\python.exe -m acb logs --follow --level info
```

Ctrl-C ends it, and the server goes on. After a restart of the server it goes on with the new run by
itself. A server whose output nobody reads goes on too: a test with simulated players shows that, with
a full pipe in the place of the window. Selecting text in the server's own window was never tried, so
select in the second one. [The log](../../docs/logging.md) describes `logs`.

### 3. Set up RPCS3

Settings, Network:

| Setting | Value |
|---|---|
| Internet (network status) | `Connected` |
| PSN status | `RPCN` |
| IP swap list | `onlineconfigservice.ubi.com=127.0.0.1` |

If `address` in `acb.toml` is not 127.0.0.1, put that address after the `=` instead. If the game has
its own custom configuration in RPCS3, make the change there.

### 4. Start the game and open multiplayer

Start 1.0 and open multiplayer. The game may offer a tutorial session on the way: decline it, as this
test does without sessions. When the menu is there, **wait at it for two minutes**.

The game is two programs, and **each signs in on its own**. The single-player program comes first and
asks `GetAccount`. When you open multiplayer, the multiplayer program signs in again and asks `GetItem`.
For each of the two you should see in the server window:

- a line of `web` ending in `200, single-player program` or `200, multiplayer program`: the program
  fetched its configuration;
- one pair of `signed in as principal ...` lines, for your name and for `Tracking`, in either order,
  usually your name first;
- `registered as connection ...`.

So one pair for each program is normal. After that, **`Tracking` signs in again about once a minute**, all
by itself; our captures show it hundreds of times. What counts is a `signed in` line **with your name**
that comes while you wait at the menu: there should be none.

**Uplay.** Since step 4 the Python server tells a player without a Ubisoft account so, and the game is
expected to open its sign-in screen. For this test set `sign_in_screen = false` under `[accounts]` in
`acb.toml`. Then the server says that an account is linked to you, so no sign-in or account screen
should come. The overlay may try to load instead and find nothing, because the server has none of its
files. That is a guess. What to note:

- **The overlay tries to load** (`web` lines ending in `404`, or a Uplay panel on screen that is
  empty or shows an error): the paths in those lines, what the screen showed, and whether you could
  get back to the menu. A line `which has no handler` after it goes into the results too.
- **A sign-in or account screen comes all the same:** that it did, and at what point. If you try the
  screen, type **made-up values only**, never a real e-mail address or password: the traffic log
  records what is sent. An account that you make there is kept in the database. Then back out.

### 5. Restart the server under the game

With the game still at the menu, press Ctrl-C in the server window. Each open connection leaves a line
like this one (from a simulated player); its counts say how the time at the menu went:

```
... INFO    connection   #6 testplayer1  port 15 closed, the server stopped, after 1.8 s: 10 calls, 0 packets sent again, 0 given up, 0 still waiting
```

Wait ten seconds and run `serve` again. Watch whether the game finds the server again. A game that
waits at the menu drops to single player by itself and signs in again after 80 to 90 seconds.
`Tracking` may come back first: the time to note is when **your name** signs in. Wait at least two minutes for it.

The new run has its own folder. A warning that the game sent something `on a connection that is not
open here` is expected.

### 6. Leave multiplayer, then quit the game

Leaving multiplayer starts the single-player program again, which signs in once more: another pair of
`signed in` lines, and then `Tracking` each minute as before. Both are normal.

Wait two minutes after quitting, then stop the server with Ctrl-C. A program that ends without a word is
noticed only after 60 seconds of silence, and the server looks every 10 seconds. Each connection that
closes leaves a line with the reason, such as `closed, disconnected`, `closed, silent`, `closed,
restarted` or `closed, the server stopped`, that ends in `... given up, ... still waiting`. For
`Tracking`, `silent` and `restarted` are normal at any time.

About 20 seconds after a program ends, when you switch between the two or quit, a line may say `a reply
was never acknowledged`, with packets given up: nobody was left to acknowledge it. That is normal.

### 7. Optional: the question about zeros

*Since step 4 the server keeps the players, and `starting_xp` counts only for a **new** one. So this step needs a
player who was never on this server, or an empty data folder: stop the server and add `data = "data/zero"` under
`[server]` for this step. Afterwards take that line out again, and your players are back.*

In `acb.toml` set `starting_xp = 0`, start `serve` again and open multiplayer again. Note whether the
menu opens as before, or whether the game loads the lobby over and over. Afterwards set it back to
1000.

### 8. Put your settings back

If you kept a copy of an earlier `acb.toml`, copy it back over the one of this test. If the download
needed another `fragment_pace_ms`, add that line under `[server]` there too. If you moved a title update
away, move it back.

## What passes

All of these, in the runs of steps 4 to 6. The commands show the newest run. For an earlier one add
`--run` and the name of its folder in `runs`, such as `--run 2026-12-24-21-14-04`. One that prints
nothing found nothing.

- The multiplayer menu opens.
- `GetItem` was answered in full, and calls such as `GetNewsChannel` come after it:

  ```powershell
  .venv\Scripts\python.exe -m acb logs --event call.answered
  ```

  Among its lines must be these two (other sizes if you edited the settings documents):

  ```
  ... DEBUG   call         #6 testplayer1  GetItem of 43 bytes answered with 33504 in 0.081 ms
  ... DEBUG   call         #6 testplayer1  GetNewsChannel of 0 bytes answered with 72 in 0.043 ms
  ```

- No packet was given up during the download or at the menu: the closing lines of that time say
  `0 given up`, and none says `a reply was never acknowledged`. About 20 seconds after a program ended (a
  switch or quitting) such a line does not count. This lists them:

  ```powershell
  .venv\Scripts\python.exe -m acb logs --event connection.closed
  ```

- No known call was without a handler: this prints no line.

  ```powershell
  .venv\Scripts\python.exe -m acb logs --event call.no_handler
  ```

  When this test was made, the server did not answer the Uplay calls of protocol 0x78 other than
  `GetRewards` yet, so they did not count. Now they do.
- **Your name** did not sign in again by itself while the game waited at the menu. `Tracking` does not
  count, nor does the pair of each program, nor the restart of step 5, which is ours. This lists every
  sign-in with its time:

  ```powershell
  .venv\Scripts\python.exe -m acb logs --event player.signed_in
  ```

## What to watch

- **`LookupSceNpIds`.** No reply that we captured from a server holds an identity, so the game has
  not been seen to read ours. Watch for a hang, a crash or a wrong name right after it, or anywhere
  your name is shown.
- **Calls with no captured reply:** `LoginEx`, `Register`, `CreateAccount`, `LinkAccount`, `GetTOS`,
  `ValidateUsername`, `ValidatePassword`, `ValidateEmail` and `GetCountryList`. If the game makes one,
  this is the first real check of our reply. The account calls come from the Uplay sign-in screen, which
  should not come up.
- **Given up packets.** The slowest acknowledgement in our captures took 2.5 s, and the server gives a
  packet up after 10 attempts, about 3 s. Any `given up` that is not 0 during the download or at the menu
  matters; note it even if the game went on.

## When it fails

The logs of each start of `serve` are in their own folder under `runs\`. **Both files are private**:
never share or commit them.

| File | Holds |
|---|---|
| `events.jsonl` | Everything the server says, also the `DEBUG` lines that name each answered call. It holds your online ID and network addresses, as the server window does. `.venv\Scripts\python.exe -m acb logs` shows it |
| `traffic.acbcap` | Every datagram. It also holds tickets |

To look at the newest run:

```powershell
.venv\Scripts\python.exe -m acb logs --level warning
.venv\Scripts\python.exe -m acb logs --area call
$run = (Get-ChildItem runs -Directory | Sort-Object Name | Select-Object -Last 1).FullName
.venv\Scripts\python.exe -m acb decode "$run\traffic.acbcap"
```

For an earlier run, add `--run` and the name of its folder to the first two, and set `$run` to its folder
in `runs`. The first shows what went wrong, the second the order of the calls with their names. `decode`
lists every call with its protocol, method number and full contents. Its output is as private as the
file.

| What you see | Look at |
|---|---|
| No line of `web` | The game never reached the server: the IP swap list, `Connected`, and whether `serve` runs |
| A line of `web`, then nothing | The firewall, and the address in `acb.toml` against the one in the IP swap list |
| `expects the signature ...` | `address` is not the address by which the game reaches the server |
| `sent an unknown call`, `which has no handler`, `which only a server sends`, `cannot be read`, `bytes left over`, `refused with`, or an `ERROR` | The call named in the line. Copy its protocol and method to [open-questions.md](open-questions.md) if it is unknown or unhandled |
| `404` in a line of `web` | A file or page the server does not serve, which is expected for Uplay |
| The download fails (no `GetNewsChannel` after `GetItem`, or `given up` there) | See below |

**If the download fails**, change only `fragment_pace_ms` under `[server]` in `acb.toml`: first to 1,
then to 3. Restart the server each time, and write down each result before you change anything else.

## Results

Never write an online ID here: this file is shared.

These results come from the log as it was before `events.jsonl`: an `events.log` of plain text, whose lines
looked different and were found by searching text.

| | |
|---|---|
| Date | 2026-12-24 |
| Commit (`git log -1 --oneline`) | a6580b7, the end of step 2 |
| RPCS3 version | v0.0.41-19598 |
| `address` used | network, with RPCS3 on the same PC |

| Step | What happened |
|---|---|
| 2. `check` and `serve` | As described |
| 4. Menu, two minutes of waiting | The menu opened in all three tries. On the first way there the game offered a tutorial session. Accepted, it said "An internal error occured during the creation of the session", because step 2 has no handler for `CreateSession`. The menu came all the same |
| 4. Uplay: a sign-in screen, or the overlay loading (`404` lines), and what followed | Neither. No `404` line |
| 5. Server restart: did the game come back, after how long | Twice. It sent five and four more `PING`, 10 s apart, went to single player by itself, and signed in 88 and 79 s after the start of the server, 40 to 46 s after its last `PING`. After the second restart multiplayer opened again without a new start of the game. After the first it was not tried |
| 6. Leaving and quitting | As described. `Tracking` closed as silent |
| 7. `starting_xp = 0` | Not tried |

| Pass criterion | Met? |
|---|---|
| The menu opens | Yes |
| `GetItem` answered in full | Yes, three times: 33504 bytes, and `GetNewsChannel` after it |
| No packet given up, during the download or at the menu | Yes. 15, 10 and 19 packets were sent again on the three multiplayer connections. Most of them were sent again in the download, where the first acknowledgement took up to 0.66 s |
| No known call without a handler, except 0x78 | Yes, but for `CreateSession` of the tutorial, which comes with step 3 |
| No sign-in with your name while waiting at the menu | Yes |

Unknown or unhandled calls, also those of 0x78: `SetActionsCompleted` (`0x78` 9), once at each start of the
single-player program, and `CreateSession` (`0x2A` 1), once. The body of that one was given to the code of
step 3 afterwards: it makes a session of mode 5 and type 2 with one private slot.

`fragment_pace_ms` values tried and their results: 2 only, which worked.

What was not tried: `starting_xp = 0`, the game on another PC, a real PS3.
