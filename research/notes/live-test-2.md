# Live test 2: two consoles share a match on the Python server

Not run yet. Fill in [Results](#results) at the end.

**[Live test 1](live-test-1.md) must have passed first.** Setting up RPCS3, stopping the Go server and
quitting are explained there and only named here.

## Goal

Two real consoles, version 1.0, find each other through `.venv\Scripts\python.exe -m acb serve` and play one match to
its end. So far only simulated players have done that (`.venv\Scripts\python.exe -m acb simulate --players 2`), so
nothing here is known to work with the game. The log lines below are from simulated players on a real server unless
the text says otherwise. `...` stands for a part that will differ. `testplayer1` is console A here and `testplayer2`
console B: you will see their online IDs instead.

## Known limits for this test

- **This was run on 2026-12-29**, with version 1.05: see [Results](#results). With 1.0 no match was played yet.
- Each console sends its statistics at the end of a match, and the server stores them. [Live test 3, part
  4](live-test-3.md#part-4-two-consoles) looks at it closely and needs two consoles too: **do it on the same
  evening**, in place of step 3 here or right after it. Then do [Before the
  matches](live-test-3.md#before-the-matches) there **before step 2 here**: it copies the players, and has the
  settings for both guides together. So leave out steps 2.1 and 2.2 here, and at the end 8.5 and 8.6.
- Leaderboards are answered, but no game has opened one on this server. This test does not need them; live test 3
  opens them.
- "UNREACHABLE" under Join Friends is decided in the game, not by the server. An invitation works all the same: step 7.
- The game wants six players. The RPCS3 patch in `patches` lowers that to two. There is none for real
  consoles, where a ranked match needs six players. Whether a
  Player Match starts there with two is not known.
- Uplay's overlay is not part of this test; [live test 4](live-test-4.md) has it. The server keeps the players and
  what they earn in `data/acb.sqlite`.

## Preparation

1. **Have two consoles**: two PCs or virtual machines with RPCS3, or two PS3s. One of the PCs may be the
   one that runs the server.
2. **Stop the Go server** ([live test 1](live-test-1.md#preparation)).
3. **Open PowerShell in the repository folder** on the server's PC. Every command below is typed there.
4. **Find this PC's address**: type `ipconfig` and note the "IPv4 Address" of your network. Below it is
   `192.0.2.10`, which is only an example. **Replace it everywhere.**

## Steps

**From step 2 on, before RPCS3 or the game in it is started again, copy its log.** Do it whatever the
reason, and whether or not the step passed: a start overwrites it. The log is `log\RPCS3.log` in the RPCS3
folder. Copy it into the newest folder in `runs` on the server's PC, and name the copy after the console
and the step, such as `RPCS3-A-step5.log`.

### 1. Set up both consoles

Do each of these on **both**:

1. Have version 1.0 without title updates (the game list shows 01.00).
2. Sign in to PSN, or RPCN in RPCS3, with a **different user on each**. For step 7 the two should be friends.
3. RPCS3: set the network as in [live test 1](live-test-1.md#3-set-up-rpcs3), with this in the IP swap
   list: `onlineconfigservice.ubi.com=192.0.2.10`. A PS3 has no such list: its DNS server must give that
   address for the name.
4. RPCS3: copy `patches\BLUS30537_minplayers.yml` into the `patches` folder of RPCS3.
5. RPCS3: right-click the game, **Manage Game Patches**, tick *ACB - lobby minimum players = 2 (TESTING
   ONLY)*, **Save**.
6. RPCS3: if Windows asks, allow RPCS3 through the firewall on private networks. The consoles send the
   match to each other directly.

There is no log yet. **Pass:** both are set up. Do not start the game.

### Accounts first, then the recording

Step 2 turns on a recording of everything that the consoles send. **It would hold the e-mail address and the password
that somebody types on the game's own screen to sign in.** So both players sign in to their Ubisoft accounts before,
without it. With live test 3 on the same evening, do [its steps](live-test-3.md#before-the-matches) in place of these,
and then go on here with step 2.3:

1. Do step 2 here as far as 2.4, but with `traffic_log = false` in the settings.
2. Open multiplayer on each console. If the game shows its screen to sign in or to make an account, use it. [Live test
   3, part 2](live-test-3.md#part-2-a-new-player) has the rules for the name and the password, and says what to do if
   the game gets stuck there. If that needed `sign_in_screen = false`, keep it in step 2.2.
3. Quit the game on both. Press Ctrl-C in the server's window, and wait for `server stopped`.

Then do step 2 with the recording, without saving `acb.toml` again. **While it is on, type nothing on a screen to sign
in.** If one comes all the same, quit the game, stop the server and do 1 to 3 again.

### 2. Start the server and sign both in

1. If there is an `acb.toml`, save it. Do this once only: a second time would overwrite the saved one.

   ```powershell
   Copy-Item acb.toml runs\acb.toml.saved
   ```

2. Replace what is in `acb.toml` (`notepad acb.toml`) by the following. If live test 1 ended with a
   `fragment_pace_ms` of its own, add that line under `[server]`.

   ```toml
   [server]
   # This PC's address on the network. REPLACE IT.
   address = "192.0.2.10"
   # Records every datagram. The file holds tickets: never share it.
   traffic_log = true

   [rpcs3]
   # true for two RPCS3. false for real consoles, which could not be reached otherwise.
   peer_port_remap = true

   [logging.file]
   # Every event, for the searches of this guide. The server's window shows less.
   default = "DEBUG"

   # Only if the game got stuck at its screen to sign in: take the # away from both lines.
   # [accounts]
   # sign_in_screen = false
   ```

3. Check:

   ```powershell
   .venv\Scripts\python.exe -m acb check
   ```

   The last line must be `the server can start`.

4. Start:

   ```powershell
   .venv\Scripts\python.exe -m acb serve
   ```

   If Windows asks, allow Python on private networks. Look for your address in this line:

   ```
   ... INFO    server       server started: login on UDP 21030, secure server on UDP 21031, HTTP on 80; listening on 0.0.0.0, the game is told 192.0.2.10; logs in runs\<date and time>; 0 players in data\acb.sqlite
   ```

   Write down the folder name after `logs in runs\`, up to the semicolon. It is the first run folder of
   this test, and each start of `serve` makes another. After it come how many players the server knows
   already, and the file it keeps them in.

5. Open **two more** PowerShell windows in the repository folder. They show the log as it comes, and
   **every line to look for below appears in one of them**. In the first, the **log window**:

   ```powershell
   .venv\Scripts\python.exe -m acb logs --follow --level info
   ```

   In the other, the **session window**, which also shows each search:

   ```powershell
   .venv\Scripts\python.exe -m acb logs --follow --area matchmaking
   ```

   After its time and level, each line names its area. **Look for lines of `matchmaking` in the session
   window, and for all others in the log window.** The session window shows little or nothing until
   step 2.9.

   Read and select in these two, and leave the server's own window alone. A server whose output nobody
   reads goes on: a test with simulated players shows that, with a full pipe in the place of the window.
   Selecting text in a real server window was never tried. If that window ever gets stuck, these two show
   nothing new until it moves again, and then the rest comes.

   If the server is ever restarted, both windows say `a newer run has started: ...` and go on with it by
   themselves. Then do 2.6 to 2.8 again. The players keep their numbers, but the sessions count from
   1 again.

6. Start the game on console A and open multiplayer. Wait for the menu, then look for:

   ```
   ... INFO    player       #2 testplayer1  signed in as principal 65536
   ... INFO    player       #3 testplayer1  registered as connection 1632818786
   ```

7. Write down the number after `principal`. Most lines about sessions call the player by it: it stands
   where others have `#3` and the name. `#3` is the number of the connection, and each new connection gets
   the next one. Your numbers may differ from the ones here, and a player who was on
   this server before keeps the earlier one. `Tracking` with 105 is no player.
8. Do the same on console B, which gets another number, here 65537.
9. The tutorial, on A only. On the way to the menu the game may offer a tutorial session. **Accept it on A
   and decline it on B.** If A is at the menu already, leave multiplayer there and open it again. Look for:

   ```
   ... INFO    matchmaking  65536  session 1 created: mode 5, type 2
   ```

   Note whether the tutorial starts and can be played. Then go back to the menu, and look for:

   ```
   ... INFO    matchmaking  session 1 (mode 5, type 2) ended: its last player went
   ```

   If the game does not offer it, go on: each session below then has a number one lower.

**Pass:** both are at the multiplayer menu, with two different numbers. If the tutorial was offered, its
session was created and ended. Whether the tutorial itself works is a question, not a
condition.

### 3. Play one Player Match to the end

1. On A: Player Match, and choose a mode for single players, not teams. Wanted should be mode 4 in the
   log, which is the one below. Look for:

   ```
   ... INFO    matchmaking  65536  session 2 created: mode 4, type 1
   ... INFO    matchmaking  65536  session 2 joined by 65536; now in it: 1 public and 0 private
   ```

2. Wait half a minute.
3. On B: Player Match, **the same mode**. Look for these four, in this order:

   ```
   ... DEBUG   matchmaking  #6 testplayer2  searched for mode 4 and found 1 sessions
   ... INFO    matchmaking  #6 testplayer2  is introduced to 65536; offline: none; nothing can be sent to: none
   ... INFO    call         #3 testplayer1  answered call 1, InitiateProbe, with 0 bytes
   ... INFO    matchmaking  65536  session 2 joined by 65537; now in it: 2 public and 0 private
   ```

   The third is in the log window, which has them all but the first. The number after `answered call` is
   1 the first time and grows with each introduction.

4. Look at the lobby on both. With the patch the counter should say `(2/2)`; without it, `(2/6)`.
5. Play to the end of the match and wait for the results screen on both. Note what each shows. Look for
   this line from each console. The numbers of statistics and parts are those of our captured match. Note
   the experience, and whether the game shows the same total afterwards:

   ```
   ... INFO    statistics   #3 testplayer1  earned ... experience and now has ...; 2 statistics with 26 parts are stored
   ```

6. Go back to the multiplayer menu on both. In our captured match, B took over the session on the way
   out, so `taken over from` may come. In the end there must be:

   ```
   ... INFO    matchmaking  session 2 (mode 4, type 1) ended: its last player went
   ```

**Pass:** both consoles stood on the results screen of the same match. This is the step that decides
the test.

### 4. The host leaves the lobby

1. Do 3.1 to 3.3 again. The session has a new number. The **host** is the player whose number stands
   before `session ... created`.
2. As soon as both are in the lobby, and before the match starts, leave through the menu **on the host**.
   Look for the host's number after `left by`:

   ```
   ... INFO    matchmaking  65536  session 3 left by 65536: asked to leave
   ```

   `removed by a player of the session` instead means that the other console took the host out first.
   Then the host's own call leaves no line of `matchmaking`. To see it, open one more PowerShell window in
   the repository folder. This lists the host's calls, if you put in the host's online ID.
   `AbandonSession` or `LeaveSession` should be among the last:

   ```powershell
   .venv\Scripts\python.exe -m acb logs --event call.answered --player testplayer1
   ```

   ```
   ... DEBUG   call         #3 testplayer1  AbandonSession of 8 bytes answered with 0 in ... ms
   ```

3. Look at the other console for a minute: does it stay in the lobby? If it takes over, this comes,
   usually before the line above:

   ```
   ... INFO    matchmaking  65537  session 3 (mode 4, type 1) taken over from 65536: asked to be host
   ```

   `asked to be host` is its call `MigrateSession`. `published its addresses` is the other way to become
   the host.

   If it leaves too, this comes instead:

   ```
   ... INFO    matchmaking  session 3 (mode 4, type 1) ended: its last player went
   ```

4. Go back to the menu on both.

**Pass:** one of the two came, taken over or ended. Whether the other console stays is the question, not
a condition. If neither came, write that down: the session then waits without a host, for 5 minutes at
most, and is offered to nobody.

### 5. The host's emulator is closed in a match

1. Do 3.1 to 3.3 again and wait until the match has started.
2. Close the emulator on the host, or switch the console off. Note the time.
3. Watch the log for two minutes. After 60 to 70 seconds the server notices the silence:

   ```
   ... INFO    connection   #3 testplayer1  port 15 closed, silent, after 66.8 s: 24 calls, 0 packets sent again, 0 given up, 0 still waiting
   ```

   If the host was still in the session by then, these follow. The second is a warning, and expected here:

   ```
   ... INFO    matchmaking  65536  session 4 left by 65536: went offline; it waits for a new host
   ... WARNING player       #3 testplayer1  is offline, silent: sessions ended: none, left: 4
   ```

   The port may also be 14, and the reason `disconnected` if the game still said goodbye.

4. Look for one of these, before or after those lines:

   ```
   ... INFO    matchmaking  65537  session 4 (mode 4, type 1) taken over from 65536: asked to be host
   ... INFO    matchmaking  session 4 (mode 4, type 1) ended: its last player went
   ```

5. Note what the other console shows: does the match go on?
6. RPCS3: **copy `RPCS3.log` of the closed console now**, as `RPCS3-A-step5.log` if it was A (see the top
   of [Steps](#steps)), whether or not this step passed.
7. Start the closed emulator again, and open the multiplayer menu on both.

**Pass:** within two minutes the session had a new host or had ended.

### 6. Play Now on both at once

1. Press Play Now on both at the same time. Look for two sessions:

   ```
   ... INFO    matchmaking  65536  session 5 created: mode 4, type 1
   ... INFO    matchmaking  65537  session 6 created: mode 4, type 1
   ```

2. Compare the two `mode` numbers. Play Now draws the mode at random, and two different modes never
   meet. **If they differ**, back out on both and do 6.1 again. If only one session was created, B found
   A at once: back out and do 6.1 again too.
3. With the same mode, touch nothing for a minute. After about 20 to 30 seconds one console should join
   the other by itself. Here B joins A; it may be the other way round:

   ```
   ... DEBUG   matchmaking  #6 testplayer2  searched for mode 4 and found 1 sessions
   ... INFO    matchmaking  #6 testplayer2  is introduced to 65536; offline: none; nothing can be sent to: none
   ... INFO    matchmaking  65536  session 5 joined by 65537; now in it: 2 public and 0 private
   ... INFO    matchmaking  session 6 (mode 4, type 1) ended: its last player went
   ```

4. Go back to the menu on both.

**Pass:** one of the two sessions ended and both players are in the other. It was seen once, with the Go
server. If five tries never gave the same mode, write that down; it is no failure.

### 7. A private match

1. On A: create a private match. Look for mode 1, type 2:

   ```
   ... INFO    matchmaking  65536  session 7 created: mode 1, type 2
   ```

2. On B: open Join Friends. Look for the line below. The number at the end says for how many friends the
   server told B of a session: with 1 or more, A's should be among them, and with 0 it named nobody.

   ```
   ... DEBUG   matchmaking  #6 testplayer2  asked for the sessions of 2 contacts and got 1
   ```

3. Note word for word what B's screen shows beside A, but write A and B, never an online ID. Try
   to join, and note what happens.

4. If B shows "UNREACHABLE", write that down and use the Invite button on A. In RPCS3 the invitation is on B under **PS
   button, Friends, Next List** (press Next List twice). Accept it there.

**Pass:** B is in A's private lobby. The invitation led there on 2026-12-29. Why Join Friends shows "UNREACHABLE" is not
known.

### 8. Stop

1. Quit the game on both and wait two minutes.
2. Press Ctrl-C in the server's window. The last line must be `... INFO    server       server stopped`.
3. Press Ctrl-C in the log window and the session window too. The commands below are typed in the log
   window, all in this one.
4. RPCS3: copy `RPCS3.log` of both consoles into the newest run folder, as `RPCS3-A-end.log` and
   `RPCS3-B-end.log`.
5. **With live test 3 on the same evening, or if you go on with it, leave out this step and the next.** It still needs
   these settings and the patch, and has both steps [at its end](live-test-3.md#at-the-end). Only set
   `traffic_log = false` in `acb.toml` now, and go on with 7.

   Otherwise put the saved settings back. If there were none, delete `acb.toml` instead.

   ```powershell
   Copy-Item runs\acb.toml.saved acb.toml
   ```

6. RPCS3: untick the patch on both. If you moved a title update away, move it back.
7. Fill in the results below.

## What passes

The test passes when both hold:

- Step 3 ended with both consoles on the results screen of one match.
- No known call was without a handler, in any run of the test. This lists them, with the folder. Put the
  folder name from step 2.4 in the first line:

  ```powershell
  $first = "<date and time>"
  $runs = Get-ChildItem runs -Directory | Where-Object Name -ge $first
  $runs | ForEach-Object { $_.Name; .venv\Scripts\python.exe -m acb logs --run $_.Name --event call.no_handler }
  ```

  Each folder is named, and under it come its calls without a handler. A name with nothing under it is
  good.

  The Uplay calls of protocol 0x78 count too, since the server answers them.

Steps 4 to 7 answer questions. A result other than the hoped-for one there is worth as much as a pass,
if it is written down.

## What to keep

Keep **every run folder of the test**, `runs\<date and time>`, one for each start of `serve`. We read them
together on this PC.

| File | Holds |
|---|---|
| `events.jsonl` | Every event, with online IDs and network addresses. Private. A long log goes on in `events.2.jsonl` and so on |
| `traffic.acbcap` | Every datagram, with the login tickets. **Never share it**, with anybody |
| `RPCS3-...log` | Your copies of the emulators' logs, with online IDs. Private |

## What we look for afterwards

Three calls that no capture has. In the log each would be a line with `has no handler`, and `decode`
shows its contents. `$runs` is set under [What passes](#what-passes):

```powershell
foreach ($each in $runs) {
    $each.Name
    .venv\Scripts\python.exe -m acb decode "$($each.FullName)\traffic.acbcap" --protocol 0x70
    .venv\Scripts\python.exe -m acb decode "$($each.FullName)\traffic.acbcap" --protocol 0x0B --method 2
    .venv\Scripts\python.exe -m acb decode "$($each.FullName)\traffic.acbcap" --protocol 0x03 --method 3
}
```

If a call never came, no line with `request` is printed. That is a result too. The warning about private
contents always comes. Lines that begin with `problem:` may come as well: they name a part of the
recording that could not be read, and are no call. The output is as private as the file. The questions are in
[open-questions.md](open-questions.md).

## When it fails

These search the newest run, also while the server runs. Type them in one more PowerShell window in the
repository folder, so that the log window and the session window go on.

```powershell
.venv\Scripts\python.exe -m acb logs --level warning
.venv\Scripts\python.exe -m acb logs --event connection.calls_forgotten
```

The first shows what went wrong, also a connection that was closed because `a reply was never
acknowledged`. The second shows where the server's own calls were never acknowledged, which is no warning.
For an earlier run add `--run` and the name of its folder. [The log](../../docs/logging.md) has more
options, such as `--session 3` for all about one session.

| What you see | Look at |
|---|---|
| A console does not reach the menu | [Live test 1](live-test-1.md#when-it-fails) |
| `expects the signature ...` | `address` in `acb.toml` is not the address in the IP swap list |
| B creates a session of its own in step 3 | The `mode` numbers of the two `created` lines. If they differ, the modes were not the same |
| `nobody finds session ...: the build of its host is unknown`, or `session ... has marker ...` | The version of the game on that console |
| `is introduced to none`, with a number after `offline:` or `nothing can be sent to:` | That player's console lost its connection: look for its `closed` line above |
| B is introduced, but no `joined by` with B's number follows | The consoles do not reach each other: `peer_port_remap`, and the firewall on **both** PCs. `Received a P2P packet with no bound target` in an `RPCS3.log` means the wrong port |
| The lobby waits at `(2/6)` | The patch: `Applied patch` must be in `RPCS3.log` with its name |
| `of the server's own calls never acknowledged` | The console did not answer the introduction. Note whether the two met all the same |
| `refused with`, `cannot be read`, `bytes left over`, or an `ERROR` | The call named in the line |

## Results

Write A and B, never an online ID: this file is shared.

| | |
|---|---|
| Date | 2026-12-29 |
| Commit (`git log -1 --oneline`) | 262625a at first, and from the second folder on with longer waits before a reply is given up ([transport](../../docs/transport.md)) |
| Consoles (RPCS3 version, or PS3) | A: RPCS3 0.0.44-20798 on the PC of the server. B: RPCS3 in a virtual machine on that PC, with 8 GB of memory. Version 1.05 of the game |
| `peer_port_remap` | `true` |
| Run folders, the first one first | `2026-12-29-14-20-27`, `2026-12-29-14-26-33` |

| Step | What happened |
|---|---|
| 2. Both at the menu | Yes. In the first folder B was cut off: it stood still for 3.8 s while the menu loaded, and the server gave up after 3.3 s. It waits about 20 s since then |
| 2. Tutorial: offered or not, started, played | Offered, started and played to its end, with one console in live test 3 on 2026-12-26 |
| 3. The lobby counter; the match; what each screen showed at the end | With 4 GB of memory B was slow, and A removed it from the lobby once and from a match after two minutes. With 8 GB two matches in a row, each of 10 minutes, went to the end on both. Both results are stored. The counter was not noted, but the matches started with two |
| 4. Host left the lobby: did the other stay; taken over or ended | Taken over and stayed, all six times, once in a private lobby. The old host could join again |
| 5. Host closed: seconds until taken over or ended; did the match go on | B was the host. A took over, and nine seconds later its game had ended the match, as too few players were left, and sent the result. The server took the closed console for offline after a minute |
| 6. Play Now: tries until the modes agreed; seconds until they merged | 2 tries, then 24 seconds |
| 7. Private match: what the friend's console showed | "UNREACHABLE" under Join Friends, although the server named the session. The invitation worked: `GetSession`, and two seconds later B was in the lobby |

| Pass criterion | Met? |
|---|---|
| Both consoles on the results screen of one match | Yes |
| No known call without a handler | Yes |

`0x70`, `0x0B` 2 and `0x03` 3: came or not, and in which step: none came

Other calls without a handler: none

What was not tried: a match with version 1.0, more than two players, real consoles, and players on different networks.
