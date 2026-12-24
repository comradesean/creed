# Live test 2: two consoles share a match on the Python server

Not run yet. Fill in [Results](#results) at the end.

**[Live test 1](live-test-1.md) must have passed first.** Setting up RPCS3, stopping the Go server and
quitting are explained there and only named here.

## Goal

Two real consoles, version 1.0, find each other through `python -m acb serve` and play one match to its
end. So far only simulated players have done that (`python -m acb simulate --players 2`), so nothing here
is known to work with the game. The log lines below are from simulated players on a real server unless
the text says otherwise. `...` stands for a part that will differ, `<A>` and `<B>` for the online IDs of
the two consoles.

## Do not click in the server's window

Do not click or select text in the window where `serve` runs. Go to it with Alt+Tab. It was measured that
the server stops answering everybody while nobody reads its console output. Selecting text in a Windows
console may do the same; that was not tried. Step 2 opens a second window to read the log in, where
selecting is harmless.

## Known limits for this test

- **The end of a match is sent to a server that refuses it.** Each console sends its statistics
  (`SendPlayerStats`), and the Python server handles them only from step 4 of the rewrite on. Our notes
  say that the game treats a refusal as a failed end of the match. What the screen then shows is not
  known, so write it down.
- Leaderboards do not work either. Do not open them.
- "UNREACHABLE" under Join Friends is decided in the game, not by the server. It is not a failure.
- The game wants six players. The RPCS3 patch in `patches` lowers that to two; our notes have
  no run of it yet. There is none for real consoles, where a ranked match needs six players. Whether a
  Player Match starts there with two is not known.
- Uplay's overlay does not work, and nothing is kept when the server stops, as in live test 1.

## Preparation

1. **Have two consoles**: two PCs or virtual machines with RPCS3, or two PS3s. One of the PCs may be the
   one that runs the server.
2. **Stop the Go server** ([live test 1](live-test-1.md#preparation)).
3. **Open PowerShell in the repository folder** on the server's PC. Every command below is typed there.
4. **Find this PC's address**: type `ipconfig` and note the "IPv4 Address" of your network. Below it is
   `192.0.2.10`, which is only an example. **Replace it everywhere.**

## Steps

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

There is nothing in `events.log` yet. **Pass:** both are set up. Do not start the game.

### 2. Start the server and sign both in

1. Write `acb.toml` (`notepad acb.toml`), and keep a copy of the one you have. If live test 1 ended with
   another `fragment_pace_ms`, keep that line too.

   ```toml
   [server]
   # This PC's address on the network. REPLACE IT.
   address = "192.0.2.10"
   # Records every datagram. The file holds tickets: never share it.
   traffic_log = true

   [rpcs3]
   # true for two RPCS3. false for real consoles, which could not be reached otherwise.
   peer_port_remap = true
   ```

2. Check:

   ```powershell
   .venv\Scripts\python.exe -m acb check
   ```

   The last line must be `the server can start`.

3. Start:

   ```powershell
   .venv\Scripts\python.exe -m acb serve
   ```

   If Windows asks, allow Python on private networks. Look for your address in this line:

   ```
   ... INFO acb.app: server started: login on UDP 21030, secure server on UDP 21031, HTTP on 80; listening on 0.0.0.0, the game is told 192.0.2.10; logs in ...
   ```

4. Open a **second** PowerShell window in the repository folder and paste this. It shows the lines of
   `events.log` that matter here as they come, and **every line to look for below appears in it**.
   After a restart of the server, press Ctrl-C in this window and paste it again.

   ```powershell
   $run = (Get-ChildItem runs -Directory | Sort-Object Name | Select-Object -Last 1).FullName
   $shown = "acb\.game|signed in as|registered as|found [1-9]|introduced|answered call|Participants|MigrateSession|AbandonSession|LeaveSession|FromContact|closed, (silent|disconnected)|is gone| WARNING | ERROR "
   Get-Content "$run\events.log" -Wait -Tail 50 | Select-String $shown
   ```

5. Start the game on console A and open multiplayer. Wait for the menu, then look for:

   ```
   ... INFO acb.services: ... (<A>) signed in as principal 65536
   ... INFO acb.services: ... (<A>) registered as connection ...
   ```

6. Write down the number after `principal`. The lines about sessions call the player by it. Your numbers
   may differ from the ones here. `Tracking` with 105 is no player.
7. Do the same on console B, which gets another number, here 65537.

**Pass:** both are at the multiplayer menu, with two different numbers.

### 3. Play one Player Match to the end

1. On A: Player Match, and choose a mode for single players, not teams. Wanted should be mode 4 in the
   log, which is the one below. Look for:

   ```
   ... INFO acb.game: session 1 (mode 4, type 1) created by player 65536
   ... DEBUG acb.services: ... (<A>): AddParticipants of 20 bytes answered with 0
   ```

2. Wait half a minute.
3. On B: Player Match, **the same mode**. Look for these four, in this order:

   ```
   ... DEBUG acb.services: ... (<B>) searched and found 1 sessions
   ... INFO acb.services: ... (<B>) is introduced to player 65536
   ... INFO acb.services: ... (<A>) answered call 1, protocol 0x03 method 2, with 0 bytes
   ... DEBUG acb.services: ... (<A>): AddParticipants of 20 bytes answered with 0
   ```

4. Look at the lobby on both. With the patch the counter should say `(2/2)`; without it, `(2/6)`.
5. Play to the end of the match and wait for the results screen on both. Note what each shows. Expect
   this line from each console. It is the known limit above; the rest of the line is the statistics:

   ```
   ... WARNING acb.services: ... (<A>) sent SendPlayerStats, which has no handler: protocol 0x6c method 2, ...
   ```

6. Go back to the multiplayer menu on both. In our captured match, B took over the session on the way
   out, so `taken over by player` may come. In the end there must be:

   ```
   ... INFO acb.game: session 1 (mode 4, type 1) ended
   ```

**Pass:** both consoles stood on the results screen of the same match. This is the step that decides
the test.

### 4. The host leaves the lobby

1. Do 3.1 to 3.3 again. The session has a new number. The **host** is the player in its `created by
   player` line.
2. As soon as both are in the lobby, and before the match starts, leave through the menu **on the host**.
   Look for this from the host (`LeaveSession` would do as well):

   ```
   ... DEBUG acb.services: ... (<A>): AbandonSession of 8 bytes answered with 0
   ```

3. Look at the other console for a minute: does it stay in the lobby? If it takes over, these come,
   usually before the line above:

   ```
   ... INFO acb.game: session 2 (mode 4, type 1) taken over by player 65537
   ... DEBUG acb.services: ... (<B>): MigrateSession of 8 bytes answered with 8
   ```

   If it leaves too, this comes instead:

   ```
   ... INFO acb.game: session 2 (mode 4, type 1) ended
   ```

4. Go back to the menu on both.

**Pass:** one of the two came, taken over or ended. Whether the other console stays is the question, not
a condition. If neither came, write that down: the session then waits without a host and is offered to
nobody.

### 5. The host's emulator is closed in a match

1. Do 3.1 to 3.3 again and wait until the match has started.
2. Close the emulator on the host, or switch the console off. Note the time.
3. Watch the log for two minutes. After 60 to 70 seconds the server notices the silence:

   ```
   ... INFO acb.prudp: ... port 15 (<A>) closed, silent: ... calls, ...
   ```

   If the host was still in the session by then, this follows. It is a warning, and expected here:

   ```
   ... WARNING acb.app: player 65536 is gone, silent: sessions ended [], left [3]
   ```

   The port may also be 14, and the reason `disconnected` if the game still said goodbye.

4. Look for one of these, before or after those lines:

   ```
   ... INFO acb.game: session 3 (mode 4, type 1) taken over by player 65537
   ... INFO acb.game: session 3 (mode 4, type 1) ended
   ```

5. Note what the other console shows: does the match go on?
6. Start the closed emulator again, and open the multiplayer menu on both.

**Pass:** within two minutes the session had a new host or had ended.

### 6. Play Now on both at once

1. Press Play Now on both at the same time. Look for two sessions:

   ```
   ... INFO acb.game: session 4 (mode 4, type 1) created by player 65536
   ... INFO acb.game: session 5 (mode 4, type 1) created by player 65537
   ```

2. Compare the two `mode` numbers. Play Now draws the mode at random, and two different modes never
   meet. **If they differ**, back out on both and do 6.1 again. If only one session was created, B found
   A at once: back out and do 6.1 again too.
3. With the same mode, touch nothing for a minute. After about 20 to 30 seconds one console should join
   the other by itself. Here B joins A; it may be the other way round:

   ```
   ... DEBUG acb.services: ... (<B>) searched and found 1 sessions
   ... INFO acb.services: ... (<B>) is introduced to player 65536
   ... DEBUG acb.services: ... (<A>): AddParticipants of 20 bytes answered with 0
   ... INFO acb.game: session 5 (mode 4, type 1) ended
   ```

4. Go back to the menu on both.

**Pass:** one of the two sessions ended and both players are in the other. It was seen once, with the Go
server. If five tries never gave the same mode, write that down; it is no failure.

### 7. A private match

1. On A: create a private match. Look for mode 1, type 2:

   ```
   ... INFO acb.game: session 6 (mode 1, type 2) created by player 65536
   ```

2. On B: open Join Friends. Look for the line below. A number above 4 at the end means that the server
   told B of A's session; 4 means that it named nobody.

   ```
   ... DEBUG acb.services: ... (<B>): RetrieveGameSessionFromContact of ... bytes answered with ...
   ```

3. Note word for word what B's screen shows beside A. Try to join, and note what happens.

**Pass:** the private session was created, and what B showed is written down. "UNREACHABLE" is known and
not a failure.

### 8. Stop

1. Quit the game on both and wait two minutes.
2. Press Ctrl-C in the server's window. The last line must be `... INFO acb.app: server stopped`.
3. Press Ctrl-C in the second window too. The commands below are typed there, as it knows `$run`.
4. Fill in the results below.

## What passes

The test passes when both hold:

- Step 3 ended with both consoles on the results screen of one match.
- No known call was without a handler. This lists them:

  ```powershell
  Select-String -Path "$run\events.log" -Pattern "has no handler"
  ```

  `SendPlayerStats` does not count until step 4 of the rewrite, and the calls of protocol 0x78 not until
  step 5. Every other line counts.

Steps 4 to 7 answer questions. A result other than the hoped-for one there is worth as much as a pass,
if it is written down.

## What to keep

Keep the **whole run folder**, `runs\<date and time>`, one for each start of `serve`. We read it
together on this PC.

| File | Holds |
|---|---|
| `events.log` | Every line, with online IDs and network addresses. Private |
| `traffic.acbcap` | Every datagram, with the login tickets. **Never share it**, with anybody |

If a step fails, also copy `RPCS3.log` of both consoles **before** starting RPCS3 again, which overwrites
it. It holds online IDs too.

## What we look for afterwards

Three calls that no capture has. In `events.log` each would be a line with `has no handler`, and
`decode` shows its contents:

```powershell
.venv\Scripts\python.exe -m acb decode "$run\traffic.acbcap" --protocol 0x70
.venv\Scripts\python.exe -m acb decode "$run\traffic.acbcap" --protocol 0x0B --method 2
.venv\Scripts\python.exe -m acb decode "$run\traffic.acbcap" --protocol 0x03 --method 3
```

If a call never came, only the warning about private contents is printed. That is a result too. The
output is as private as the file. The questions are in [open-questions.md](open-questions.md).

## When it fails

```powershell
Select-String -Path "$run\events.log" -Pattern " WARNING | ERROR "
```

| What you see | Look at |
|---|---|
| A console does not reach the menu | [Live test 1](live-test-1.md#when-it-fails) |
| `expects the signature ...` | `address` in `acb.toml` is not the address in the IP swap list |
| B creates a session of its own in step 3 | The `mode` numbers of the two `created by` lines. If they differ, the modes were not the same |
| `creates a session that nobody finds: its build is unknown`, or `with marker ...` | The version of the game on that console |
| `is not introduced to player ...` | The other console lost its connection: look for its `closed` line above |
| B is introduced, but no `AddParticipants` from A follows | The consoles do not reach each other: `peer_port_remap`, and the firewall on **both** PCs. `Received a P2P packet with no bound target` in an `RPCS3.log` means the wrong port |
| The lobby waits at `(2/6)` | The patch: `Applied patch` must be in `RPCS3.log` with its name |
| `of the server's own calls never acknowledged` | The console did not answer the introduction. Note whether the two met all the same |
| `refused with`, `cannot be read`, `bytes left over`, or an `ERROR` | The call named in the line |

## Results

| | |
|---|---|
| Date | |
| Commit (`git log -1 --oneline`) | |
| Consoles (RPCS3 version, or PS3) | |
| `peer_port_remap` | |
| Run folders | |

| Step | What happened |
|---|---|
| 2. Both at the menu | |
| 3. The lobby counter; the match; what each screen showed at the end | |
| 4. Host left the lobby: did the other stay; taken over or ended | |
| 5. Host closed: seconds until taken over or ended; did the match go on | |
| 6. Play Now: tries until the modes agreed; seconds until they merged | |
| 7. Private match: what the friend's console showed | |

| Pass criterion | Met? |
|---|---|
| Both consoles on the results screen of one match | |
| No known call without a handler, except `SendPlayerStats` and 0x78 | |

`0x70`, `0x0B` 2 and `0x03` 3: came or not, and in which step:

Other calls without a handler:

What was not tried:
