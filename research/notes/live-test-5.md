# Live test 5: version 1.05 and the templar grades

**Run on 2026-12-27:** see [Results](#results). The text above them is the guide as it was before. [Live test 1](live-test-1.md) must have passed. Setting up RPCS3 is explained there and only named here.

**Do not start your real server from this folder until this test is over and you have a backup.** Your real server is the
one that you start with `serve` and without `--config`. The version in this folder changes the database with all your
players at its first start, and no server from before version 1.05 can open it after that. This guide never starts it.
[At the end](#at-the-end) stands how to make the backup. If you have started it already, the
players are all still there, and this test can be done all the same: it works on a copy.

## Goal

The server knows version 1.05 of the game now, beside 1.0, and makes the weekly templar grades that only 1.05 has. **No
real game with version 1.05 has met this server yet.** This test shows, with one console, how far it gets.

**What was shown so far, and by what:**

| What | Shown by |
|---|---|
| 1.05 signs in, gets its settings, reads its statistics and all boards, and opens a lobby | Simulated players only. With the Go server, the real 1.05 did it in August 2026 |
| A player has the same level and progress in both versions | Simulated players only |
| The grades are made at the set time | This guide's commands, on a server and a database made for the trial, with a simulated player |
| The game draws the pyramid and the grade boards from them | **Nobody.** What the screens should show is read from the game's program |

Lines of the log below are from that trial. `...` stands for a part that will differ, and `testplayer1` for your online
ID. What we only expect of the screens is called a guess.

## The parts

| Part | Answers |
|---|---|
| [1](#part-1-the-menu) | Does 1.05 get to the multiplayer menu? |
| [2](#part-2-level-and-progress) | Does it show the level and the progress from 1.0? |
| [3](#part-3-the-leaderboards) | Do the leaderboards open, with WORLDWIDE, FRIENDS and ME? |
| [4](#part-4-the-pyramid-before-the-grades) | What does the pyramid show before there are grades? |
| [5](#part-5-the-server-makes-the-grades) | Does the server make them at the time that was set? |
| [6](#part-6-the-pyramid-and-the-boards-with-grades) | What do the pyramid and the grade boards show then? |
| [7](#part-7-play-now-up-to-the-lobby) | Does Play Now get to a lobby? |
| [8](#part-8-version-10-again) | Is everything still there in 1.0? |

You need **one console**, RPCS3 on this PC, signed in to RPCN, and about two hours. **Do all parts in this order, in one
go**: the figures below hold only for the week in which you made the folder of the test.

**What one console cannot show:** a match of 1.05, invitations, and the report that 1.05 sends about each match. So
nothing here says whether real matches count for the grades. That needs two consoles.

## When to do it

The game has weeks of its own, from Monday 00:00 to the next Monday 00:00 in UTC, the world's common time. In the first
hour of each week it is busy with its grades. **Begin between Monday 02:00 and Sunday 20:00 in UTC.** This shows
the day and the time in UTC now:

```powershell
(Get-Date).ToUniversalTime().ToString("dddd HH:mm", [cultureinfo]::InvariantCulture)
```

If the test was cut short and it is Monday since, begin anew with a new folder.

## What is private

- **Paste nothing from the log, from a command or from a screenshot anywhere.** They have online IDs and network
  addresses. When a step says "send", write it into [Results](#results), without an online ID, and say which folder in
  `acb_live_test_5\runs` belongs to it.
- `acb_live_test_5\data` is a copy of all that your players have, with e-mail addresses and password hashes. Never send
  it or a file in it.

## Your real players are safe if you keep to this

The test has a folder of its own, `acb_live_test_5`, beside the folder of the repository, with a **copy** of your players.

- **Every command with `-m acb` in this guide ends with `--config ..\acb_live_test_5\acb.toml`. Never leave that out.**
  Without it `serve` opens your real database and brings it to the new form. A server from before version 1.05 then
  refuses it for good. The one exception is `check` in step 3 below and once at the end, which only looks.
- For the test, invented results are written into the copy, for you too. The tool for that refuses every folder without
  the mark of step 6. **Never copy anything from the test folder back into `data`.**

## Preparation

1. **Stop the server that you really use**: click into its window, press Ctrl-C, and wait for `server stopped`. The
   test needs the same ports. If the Go server still runs, stop `acbserver` and `uplayserver` too.
2. **Open PowerShell in the repository folder.** Every command below is typed there, one line at a time.
3. See that no server runs any more:

   ```powershell
   .venv\Scripts\python.exe -m acb check
   ```

   No line may say that a port `is in use`.
4. Make the folder of the test:

   ```powershell
   New-Item -ItemType Directory ..\acb_live_test_5
   ```

   **If it says that the folder exists,** there was an earlier try. Move that folder away in Explorer, and repeat this.
5. Copy your players into it. If your `acb.toml` names another folder at `data`, take that one in place of the first
   `data`, in quotation marks if there is a space in it:

   ```powershell
   Copy-Item data ..\acb_live_test_5\data -Recurse
   ```

   See whether the copy is a good one. The first has to say `True`, and the second usually says `False`:

   ```powershell
   Test-Path ..\acb_live_test_5\data\acb.sqlite
   Test-Path ..\acb_live_test_5\data\acb.sqlite-wal
   ```

   If the first says `False`, the copy is not in its place. Move the test folder away and begin again with step 4.

   If the second says `True`, the server was ended at some time without Ctrl-C. **That does no harm here:** its last
   changes are in the file `acb.sqlite-wal`, and you have copied that too. Go on, and delete no file in the folder.
   **Do not start your real server because of it.**
6. Put the mark into the folder. It is an empty file that says that this folder may be filled with invented results:

   ```powershell
   New-Item ..\acb_live_test_5\THIS-IS-A-TEST
   ```

7. Find the address for the test. In RPCS3 open Settings, Network, and look at the IP swap list. If
   `onlineconfigservice.ubi.com=` stands there with another address than `127.0.0.1`, put that one into the first line of
   step 8.
8. Write the settings of the test, line by line:

   ```powershell
   $address = "127.0.0.1"
   $assets = (Resolve-Path runtime\assets).Path
   Set-Content -Encoding utf8 ..\acb_live_test_5\acb.toml '[server]'
   Add-Content -Encoding utf8 ..\acb_live_test_5\acb.toml "address = '$address'"
   Add-Content -Encoding utf8 ..\acb_live_test_5\acb.toml "assets = '$assets'"
   Add-Content -Encoding utf8 ..\acb_live_test_5\acb.toml 'ticket_trust = "log"'
   Add-Content -Encoding utf8 ..\acb_live_test_5\acb.toml 'traffic_log = false'
   Add-Content -Encoding utf8 ..\acb_live_test_5\acb.toml 'templar_update = "sunday 23:59"'
   Add-Content -Encoding utf8 ..\acb_live_test_5\acb.toml '[logging.file]'
   Add-Content -Encoding utf8 ..\acb_live_test_5\acb.toml 'default = "DEBUG"'
   ```

   The time `sunday 23:59` keeps the server from making grades before part 5. Look at the result, which must have
   these eight lines:

   ```powershell
   Get-Content ..\acb_live_test_5\acb.toml
   ```

9. **Write the invented results into the copy.** The grades are made from a week that is over, and you cannot play one
   today. So this gives last week's results to you and to 24 players who do not exist, `INVENTED_01` to `INVENTED_24`.
   You get some of this week too. **Put your own online ID into the first line**, exactly as RPCS3 shows it for RPCN:

   ```powershell
   $player = "testplayer1"
   .venv\Scripts\python.exe research\tools\invent_week.py ..\acb_live_test_5 $player
   ```

   You should see:

   ```
   24 invented players and testplayer1 have results of last week now, in ...\acb_live_test_5\data\acb.sqlite
   The grades have to be made before Sunday 19:00 by this PC's clock
   ```

   **Note the time in the last line.** Parts 1 to 6 have to be done by then.

   If a line begins with `error:`, nothing was written:

   | What it says | What to do |
   |---|---|
   | `there is no player` | Compare the name with the list that the command below shows, and repeat both lines |
   | `another program has it open` | The server of the test runs. Stop it with Ctrl-C, and repeat both lines |
   | `the invented players are there already` | It was done before. If that was in this week, go on with step 10. If not, move the test folder away and begin again with step 4 |
   | `the grades after last week are made already` | See below |

   ```powershell
   .venv\Scripts\python.exe -m acb accounts list --config ..\acb_live_test_5\acb.toml
   ```

   **`the grades after last week are made already`:** your real server had run with version 1.05 before last week was
   over, and has made them itself. Copying `data` again does not help, as they are in there. If it ran with 1.05
   for the first time only this week, this does not come. One of these does help:

   - **You have a backup from before then.** Move the test folder away and begin again with step 4. In step 5 put the
     folder of that backup in the place of the first `data`, in quotation marks if there is a space in it.
   - **You have none.** Then test with an empty database. Delete nothing. This puts the copy aside, and tells the game
     not to ask for a Ubisoft account, as the empty database has none:

     ```powershell
     Rename-Item ..\acb_live_test_5\data data-not-used
     Add-Content -Encoding utf8 ..\acb_live_test_5\acb.toml '[accounts]'
     Add-Content -Encoding utf8 ..\acb_live_test_5\acb.toml 'sign_in_screen = false'
     ```

     Do steps 10 to 16, open multiplayer once with 1.05, quit the game, and stop the server with Ctrl-C. Now your
     player is there. Do step 9 again, then step 11, and go on with part 1. You begin at level 1, so parts 2, 3 and 8
     can only compare with that.

10. See whether the server can start:

    ```powershell
    .venv\Scripts\python.exe -m acb check --config ..\acb_live_test_5\acb.toml
    ```

    The last line must be `the server can start`. Lines with `note:` are normal, also one about files of the Uplay
    overlay, which this test does not need. **There must be no note that version 1.05 gets no settings archive.**
11. Start the server, and leave its window alone:

    ```powershell
    .venv\Scripts\python.exe -m acb serve --config ..\acb_live_test_5\acb.toml
    ```

    See that the line `server started` ends with `acb_live_test_5\data\acb.sqlite`. **If it names another file, press
    Ctrl-C and do not go on.**
12. Open a second PowerShell window in the repository folder, the **log window**. New lines appear there as they come:

    ```powershell
    .venv\Scripts\python.exe -m acb logs --follow --level info --config ..\acb_live_test_5\acb.toml
    ```

13. Open a third one, the **command window**. All other commands of this guide go into it.
14. **Make a copy of your saves,** before the game is started with version 1.05. Whether 1.0 can read a save that 1.05
    has changed is not known.
    1. Close RPCS3.
    2. In Explorer open the folder of RPCS3, then `dev_hdd0`, `home`, `00000001`. If you made several users in RPCS3
       itself, it can be another number. If you gave `dev_hdd0` another place, look there.
    3. Copy the whole folder `savedata` to a place outside RPCS3, such as the desktop. It has the saves of all games.
       [At the end](#at-the-end) stands how to put it back.
15. **Have version 1.05 in RPCS3.** RPCS3 starts an installed update in place of the disc. In its folder it is
    `dev_hdd0\game\BLUS30537`. If you moved that folder away for an earlier test, close RPCS3 and move it back yourself,
    in Explorer. The game list must then show version 01.05 for the game. If it shows 01.00, the update is not installed,
    and this test cannot be done yet.
16. In RPCS3 check the network settings of [live test 1, step 3](live-test-1.md#3-set-up-rpcs3).

**In every part, before RPCS3 or the game in it is started again, copy its log** if something went wrong:
`log\RPCS3.log` in the folder of RPCS3, into the newest folder in `acb_live_test_5\runs`. A start overwrites it.

## Part 1: The menu

**Do:**

1. Start the game, wait at the single-player menu, and open multiplayer.
2. If it offers a tutorial session, decline it. Wait at the multiplayer menu for two minutes.
3. In the command window see which version the server found:

   ```powershell
   .venv\Scripts\python.exe -m acb logs --event settings.downloaded --config ..\acb_live_test_5\acb.toml
   ```

**You should see** the menu of 1.05, and one line for each time that you opened multiplayer:

```
... DEBUG   player       #3 testplayer1  downloads the settings archive of build 1.05
```

**Note:** whether the menu came, how long it took, and any message.

**If not:**

| What you see | What to do and to send |
|---|---|
| `build 1.0` in that line | RPCS3 started the disc. Look at step 15 of the preparation |
| An `ERROR` line about a settings archive | Send the line. The rest of the test cannot be done |
| "The Assassin's Creed: Brotherhood server is not available at this time" | Send the last lines of the log window, without names, and the time |
| A screen to sign in to a Ubisoft account | Send that it came, and when. Sign in with your account, and go on |
| The game stops or hangs | Copy `RPCS3.log`, note the last screen, and try once more |

## Part 2: Level and progress

**Do:**

1. Look at your level and your experience in the multiplayer menu. Compare them with what 1.0 showed you last.
2. Open PROGRESSION and look at your statistics, such as sessions played and kills.

**You should see** the same level and the same figures as in 1.0. The invented results change none of these.

**Note:** level, experience, and two or three of the figures. You need them in part 8.

**If not:** level 1 with 1000 experience means that you came as a new player. Compare your name in the log window with
the list of step 9 of the preparation, capitals too.

## Part 3: The leaderboards

**Do:**

1. In PROGRESSION open the ranked leaderboards, and there two different boards, such as ALL-TIME SCORE and KILLS.
2. On each switch between WORLDWIDE and FRIENDS, and press the button for ME. Wait for up to half a minute each time.
3. Open the player leaderboards, and one board there.
4. Open TEMPLAR GRADE LEADERBOARD, and all four boards in it, under WORLDWIDE and FRIENDS.

**You should see:**

- In steps 1 to 3 the same rows as in 1.0. Below the last player there can be lines of dashes, or rows of zeros without
  a name after ME. No invented player is on these boards. FRIENDS shows you, and those of your friends in RPCN who have played here.
- In step 4 empty boards, as nobody has a grade yet. What the game draws for an empty board is not known. That it does
  not offer ME there is a guess.

**Note:** for each board and each filter whether it opened, and what an empty one looks like.

**If not:** a board that waits for more than half a minute, or a crash: note which board and which filter, whether you
could leave the screen, and copy `RPCS3.log`.

## Part 4: The pyramid before the grades

**Do:**

1. In PROGRESSION, look for the templar pyramid. It has four entries: free for all, co-op, team, and all modes.
2. Open each one that opens, and write down every number on it.

**You should see,** by what we read in the program:

| Entry | Grade | Best three of this week | Total of the week | Average | Current score | Score on next update |
|---|---|---|---|---|---|---|
| Free for all | No grade yet | 1500, 1000, 0 | 2500 | 0 | 0 | 2500 |
| Co-op | No grade yet | 800, 0, 0 | 800 | 0 | 0 | 800 |
| Team | **Locked**: no points and no grade | | | | | |
| All modes | No grade yet | | | | 0 | 3300 |

**Note:** each entry, open or locked, its picture and its numbers. Every difference from the table is worth
knowing.

**If all four are locked or 0,** see whether the game reads another week than the server. Send the date and the time that
RPCS3 or the game shows, and go on.

## Part 5: The server makes the grades

**Do:**

1. Quit the game in RPCS3. Click into the server's window, press Ctrl-C, and wait for `server stopped`.
2. In the command window set the time of the grades to 15 minutes from now. The server counts in UTC, and the first
   line does that for you:

   ```powershell
   $time = (Get-Date).ToUniversalTime().AddMinutes(15).ToString("dddd HH:mm", [cultureinfo]::InvariantCulture)
   $lines = (Get-Content ..\acb_live_test_5\acb.toml) -replace '^templar_update = .*', "templar_update = '$time'"
   Set-Content -Encoding utf8 ..\acb_live_test_5\acb.toml $lines
   Select-String templar_update ..\acb_live_test_5\acb.toml
   ```

   The last line shows the new time, such as `templar_update = 'Sunday 09:14'`.
3. Start the server again in its window, at once:

   ```powershell
   .venv\Scripts\python.exe -m acb serve --config ..\acb_live_test_5\acb.toml
   ```

4. Start the game, open multiplayer, and open the pyramid. It should look as in part 4.
5. **Stay on that screen** until this line comes in the log window. That is at the full minute of the time you set:

   ```
   ... INFO    statistics   the templar grades after the week of 2026-12-14 are made, in 4 ms: players with a grade: free for all 25, co-op 21, team 11, all modes 25
   ```

   The date is the Monday on which last week began. It is another one in your test. The four numbers must be the same.
6. Look at the pyramid without leaving multiplayer. Go back a menu, and open it again. Does anything change? A guess is
   that it does not, as the game asks for its grades on the way to the menu.

**Note:** the line, and whether the pyramid changed by itself.

**If not:**

| What you see | What to do and to send |
|---|---|
| The line comes at the start of the server already | More than 15 minutes had passed. That is fine: go on with part 6 |
| The line does not come | Look for `grades` in the server's window. Send the output of `Select-String` in step 2, and the UTC time from [above](#when-to-do-it) |
| `the templar grades could not be made` | Send that line |
| Other numbers than 25, 21, 11 and 25 | Send them. Were there results of 1.05 in your database before the test? |

## Part 6: The pyramid and the boards with grades

**Do:**

1. Quit the game, start it again, and open multiplayer.
2. Open all four entries of the pyramid, and write down every number.
3. Open the four boards under TEMPLAR GRADE LEADERBOARD. On each try WORLDWIDE, FRIENDS and ME.
4. On the board for free for all, compare the pictures of the first eleven rows.

**You should see in the pyramid:**

| Entry | Grade | In your grade | In the pyramid | Average | Current score | Total of this week | Score on next update |
|---|---|---|---|---|---|---|---|
| Free for all | Preceptor | 2 of 3 | 9 of 25 | 2700 | 10800 | 2500 | 10600 |
| Co-op | Cleric | 3 of 3 | 17 of 21 | 1350 | 5400 | 800 | 4850 |
| Team | Commander | 1 of 1 | 4 of 11 | 550 | 2200 | 0 | 1650 |
| All modes | Knight | 1 of 3 | 11 of 25 | | 18400 | | 17100 |

The current score comes from the invented last week. The score on the next update is that, less the average, plus this
week. Team is open now, as it has a grade.

**And on the boards,** with WORLDWIDE:

| Board | Your rank | Your score | Your sessions last week | The first row |
|---|---|---|---|---|
| Free for all | 9 | 10800 | 3 | `INVENTED_01`, 15400 |
| Co-op | 17 | 5400 | 2 | `INVENTED_01`, 11700 |
| Team | 4 | 2200 | 1 | `INVENTED_01`, 2750 |
| All modes | 11 | 18400 | 6 | `INVENTED_01`, 29850 |

- Each row has the picture of its grade. For free for all the grades of the first eleven are 1, 2, 3, 3, 4, 5, 5, 6, 6,
  6 and 7, so the picture changes after rows 1, 2, 4, 5, 7 and 10. Yours, in row 9, is the picture on your pyramid page.
- ME goes to the page with your own row. FRIENDS shows you with rank 1, as no invented player is a friend of yours.

**Note:** each number that differs, the picture of each grade that you see, and for each board which filters worked.

**If not:**

| What you see | What to send |
|---|---|
| The pyramid still says that there is no grade, but you are on the boards | That, and whether you had quit the game before |
| The numbers are right but in other places | Which number stands where. The order was read from the program, never seen |
| A row without a picture, or a wrong one | The row and its picture |
| A board waits for ever, or the game crashes | Which board and filter, and copy `RPCS3.log` |

## Part 7: Play Now up to the lobby

**Do:**

1. In the multiplayer menu choose PLAY NOW. Wait until you are in a lobby. It can take a minute.
2. Wait in the lobby for two minutes. Nobody else comes, and no match can begin.
3. Leave the lobby, back to the menu.

**You should see** in the log window that you made a session, and that it ended. The number of the mode can be another one:

```
... INFO    matchmaking  65536  session 1 created: mode 4, type 1
... INFO    matchmaking  65536  session 1 left by 65536: asked to leave
... INFO    matchmaking  session 1 (mode 4, type 1) ended: its last player went
```

**Note:** the name of the mode on the screen and its number in the log, and whether you could leave. PLAY NOW draws a mode
by chance. If you like, do it two or three times: each new pair of name and number helps.

**If not:** send the last screen, and what this shows:

```powershell
.venv\Scripts\python.exe -m acb logs --area matchmaking --config ..\acb_live_test_5\acb.toml
```

## Part 8: Version 1.0 again

**Do:**

1. Quit the game and close RPCS3. Leave the server running.
2. **In Explorer, move the folder `dev_hdd0\game\BLUS30537` out of `dev_hdd0\game`**, such as to the desktop. Do not
   delete it: it is the update. Note where you put it. No command of this guide does that for you. Give it a place of
   its own, and do not put it into a folder that has other files.
3. Start RPCS3. The game list must show version 01.00. Start the game with **the same user of RPCN**, and open
   multiplayer.
4. Compare level, experience and statistics with part 2.
5. Open one ranked leaderboard, under WORLDWIDE, FRIENDS and ME.
6. See that the server knows the version:

   ```powershell
   .venv\Scripts\python.exe -m acb logs --event settings.downloaded --config ..\acb_live_test_5\acb.toml
   ```

**You should see** all as it was in part 2, and `build 1.0` in the last line. 1.0 has no pyramid and no grades.

**Note:** level, experience, and every figure that differs.

**If 1.0 does not load your save,** or says that it is damaged, note what it says. Then put the copy of your saves back,
as step 3 [below](#at-the-end) tells, and begin this part again with step 3.

## At the end

1. Quit the game. Press Ctrl-C in the server's window, wait for `server stopped`, and press Ctrl-C in the log window.
2. If you want to go on with 1.05, close RPCS3. Version 1.0 has made a folder `BLUS30537` of its own in
   `dev_hdd0\game` meanwhile. Move that one away first, and then move yours back. Never let Explorer merge the two.
3. If you want your old saves back: close RPCS3. In the folder from which you copied `savedata`, rename the present
   `savedata` to `savedata-test-5`. Copy your copy there, with the name `savedata`. What you played since the copy, in
   any game, is then only in `savedata-test-5`. If you did this in part 8 already, that name is taken: use
   `savedata-test-5b` now.
4. Keep the folder `acb_live_test_5` until we have looked at it together. Then delete it by hand in Explorer: it holds
   online IDs and password hashes. The invented players are only in there.

### Before you start your real server again

Its players in `data` are as they were before the test. The first start of the version in this folder brings them to the
new form, and **no server from before version 1.05 can open the database afterwards**. Only a backup leads back. So make
one first. If your `acb.toml` names another folder at `data`, take that one in place of `data`, in quotation marks if
there is a space in it:

1. See that no server runs. No line may say that a port `is in use`:

   ```powershell
   .venv\Scripts\python.exe -m acb check
   ```

2. Copy the whole folder, under the date and the time:

   ```powershell
   New-Item -ItemType Directory -Force ..\acb-backups
   Copy-Item data "..\acb-backups\$(Get-Date -Format yyyy-MM-dd-HHmmss)" -Recurse
   ```

3. See that the newest copy has the database. It has to say `True`:

   ```powershell
   $newest = (Get-ChildItem ..\acb-backups -Directory | Sort-Object CreationTime | Select-Object -Last 1).FullName
   Test-Path "$newest\acb.sqlite"
   ```

   If there is a file `acb.sqlite-wal` in it too, it belongs to the copy. Keep all files together.
4. Now you can start the server as you always do. If you ever want the older server again,
   [go back](../../docs/running.md#go-back-to-the-version-before) with this copy. The number of the version before is
   `846bdb8`.

## When something fails

These read the newest run, also while the server runs. For an earlier one add `--run` and the name of its folder in
`acb_live_test_5\runs`:

```powershell
.venv\Scripts\python.exe -m acb logs --level warning --config ..\acb_live_test_5\acb.toml
.venv\Scripts\python.exe -m acb logs --area statistics --config ..\acb_live_test_5\acb.toml
.venv\Scripts\python.exe -m acb logs --event call.no_handler --config ..\acb_live_test_5\acb.toml
```

The first shows everything that went wrong. The second is about statistics and grades. The third lists calls that the
server does not know, and should only say `nothing in the run ... is what was asked for`. **Send:** the part and the
step, what the screen showed, the time on the clock, and the folder in `runs`. [The log](../../docs/logging.md) explains every line, and
[The templar grades](../../docs/templar-grades.md) the rules behind the numbers.

## Results

Never write an online ID here: this file is shared.

| | |
|---|---|
| Date, and the time in UTC at the start | 2026-12-27, 09:56 |
| Commit (`git log -1 --oneline`) | `51d9ca0` |
| RPCS3 version and renderer | 0.0.44-20783, Vulkan |
| Folders in `acb_live_test_5\runs`, by part | Parts 1 to 4: `04-56-49`. Part 5: `05-08-39` to `05-16-03`, as the server was started four times. Parts 6 to 8: `05-16-03` |

| Part | What happened |
|---|---|
| 1. The menu of 1.05: came or not, how long, messages | Came at the first try. The log says build 1.05. Project Legacy said that no new awards are available |
| 2. Level, experience and figures: the same as in 1.0 | The same experience was seen in 1.0 afterwards. The figures were not told one by one |
| 3. Ranked and player boards: WORLDWIDE, FRIENDS, ME | One board opened with all three filters |
| 3. The empty grade boards: what is drawn, is ME offered | Not opened before the grades were made, so still not known |
| 4. The pyramid before: which entries are open, their numbers | It opened. The numbers were not told |
| 5. The line of the grades; did the open pyramid change | 25, 21, 11 and 25, as expected, at the full minute. The game was not signed in at that time, so the second question is open |
| 6. The pyramid after: grades, pictures, numbers | All four grades as in the table, and the scores on the next update: 10600, 4850, 1650, 17100. The other numbers were not told |
| 6. The four grade boards: order, pictures, WORLDWIDE, FRIENDS, ME | All four look right, WORLDWIDE and ME. FRIENDS was not tried on them |
| 7. Play Now: name and number of the mode, lobby, leaving | Mode 12, lobby made, left after 86 seconds, and the session ended. The name on the screen was not told |
| 8. 1.0 again: level, experience, figures, a board | Build 1.0 in the log, the same experience, and the boards are right. **It offered the tutorial again.** The server had no error, and no call of the game asks about the tutorial. The options save was written anew at that time, so the mark is probably in it, and 1.0 did not take it over from 1.05. That is not proven |

What was not tried:

- The empty grade boards, the pyramid while the grades are made, and FRIENDS on a grade board.
- Matches of 1.05, which need two consoles. So the results that a real 1.05 sends after a match are still unseen.
