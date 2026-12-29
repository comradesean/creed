# Live test 3: what a player earns is kept

**Parts 1 to 3 were run on 2026-12-26, but for the account and the units:** see [Results](#results).
The other parts are open.

**[Live test 1](live-test-1.md) must have passed.** Setting up RPCS3, stopping the Go server and quitting are
explained there and only named here.

## Goal

Since step 4 of the rewrite the Python server keeps players, Ubisoft accounts, experience, units, extras and
boards in one file, `data\acb.sqlite`. **So far only simulated players have shown that.** They made an account, earned
experience, came back after a restart of the server and found it all. This test shows whether the real game does.

Lines of the log below are from simulated players on a real server. `...` stands for a part that will differ, and
`testplayer1` for an online ID. What we only expect of the game's screens is called a guess.

## The parts

| Part | Answers | You need |
|---|---|---|
| [1](#part-1-move-from-the-go-server) | Does the game show the progress from the Go server? | One console, and the Go server's database |
| [2](#part-2-a-new-player) | Can a new player make an account and sign in? | One console, and a second RPCN user |
| [3](#part-3-restart-the-server) | Is everything still there after a restart? Do boards and news open? | One console |
| [4](#part-4-two-consoles) | Does a match add what it earned, and only once? | Two consoles. Do it with [live test 2](live-test-2.md) |
| [5](#part-5-strict-mode) | Can the known players still play when tickets are checked? | One console with RPCN |
| [6](#part-6-a-real-ps3) | With which key does Sony sign the tickets of this game? | A real PS3 on Sony's PSN |
| [7](#part-7-challenge-boards) | Are the boards of the single-player challenges right? | One console, and a save with the Animus Virtual Training Program |
| [8](#part-8-project-legacy) | Does the sync with Project Legacy work? Optional | One console with title update 01.01 |

**Parts 1 to 3 belong together** and fit into one evening with one console. The others can be done at any later time,
but do part 5 only after the players you know have been in the game once.

**The settings change from part to part.** Each part says what to change. This table is for a look at `acb.toml` before
you start a part, above all on another evening:

| Part | `ticket_trust` | `traffic_log` | `address` | Also |
|---|---|---|---|---|
| 1, 2, 3 | `"log"` | `false`, or not there | As in the [preparation](#preparation) | |
| 4 | `"log"` | `false` while you sign in, then `true` for the matches, and `false` at the end | This PC's network address | `peer_port_remap = true` for two RPCS3 |
| 5 | `"log"` at first, then `"enforce"`, and `"log"` at the end | `false`, or not there | The one your consoles use | For the match with a second console: the settings and the patch of part 4 |
| 6 | `"log"` | `false` while you sign in, then `true`, and `false` at the end | This PC's network address | |
| 7 | `"log"` | `false`, or not there | The one your console uses | |
| 8 | `"log"` | `false`, or not there | The one your console uses | `[project_legacy]`, only for this part |

- **Every part needs `default = "DEBUG"` under `[logging.file]`**, as in the [preparation](#preparation). Without it
  the searches of the log can find nothing although all is well.
- A change of `acb.toml` counts only after the next start of the server.
- **`address` must be the same as in the IP swap list of every RPCS3**, and as what the DNS server of a PS3 gives. Once
  a console uses this PC's network address, leave that address in `acb.toml` until [the end](#at-the-end).
- `sign_in_screen = false` stays in all parts, if you needed it in part 2.

## Known limits for this test

- This guide does not use the Uplay overlay. The server has it since then, and [live test 4](live-test-4.md) tries it.
  Here units are looked at with a command.
- **Version 1.0 needs no Ubisoft account for multiplayer**, and showed no screen to sign in or to make one, neither in
  the single-player menu nor on the way to multiplayer (2026-12-26). So steps 2 to 7 of part 2 need the overlay, and
  [live test 4, part 6](live-test-4.md#part-6-the-screens-to-sign-in) looks at it beside the overlay.
- Reward codes, extras and units can be given, but no command takes an extra or a reward back.

## What is private

- **Paste nothing from the log, from a command or from a screenshot anywhere.** They have online IDs and
  network addresses. When a step says "send", write it into [Results](#results) as player A or B, never with an
  online ID, and say which folder in `runs` belongs to it. We look at the folder together on this PC.
- `data` holds e-mail addresses and password hashes. Never send it or a file in it.
- `traffic_log` stays off, but for part 6 and for part 4 together with live test 2. A recording holds what is typed on
  the game's screens to sign in. So **while it is on, type nothing there**: sign in before, with the recording off.
- In the game type only a password that you use nowhere else, and an invented e-mail address such as
  `player1@example.com`.

## Preparation

1. **On the Go server first**, while it still runs: start the game, open multiplayer and write down your level
   and experience as the menu shows them. Do you have an extra, such as a character or the armor? Note that too.
   Quit the game.
2. **Stop the Go server**, both `acbserver` and `uplayserver` ([live test 1](live-test-1.md#preparation)).
3. **Open PowerShell in the repository folder.** Every command below is typed there.
4. If there is an `acb.toml`, save it, once only:

   ```powershell
   Copy-Item acb.toml runs\acb.toml.before-test-3
   ```

5. Replace what is in `acb.toml` (`notepad acb.toml`) by this. If RPCS3 runs on another PC, or a real PS3 plays, put
   the address of this PC there, as in [live test 1](live-test-1.md#if-the-address-is-not-127001).
   If live test 1 ended with a `fragment_pace_ms` of its own, add that line under `[server]` too:

   ```toml
   [server]
   address = "127.0.0.1"
   # Checks the tickets of the players and refuses nobody. Part 5 needs that it was on before.
   ticket_trust = "log"

   [logging.file]
   # Every event, for the searches of this guide.
   default = "DEBUG"
   ```

6. Has the Python server been used here before? Then there is a file `acb.sqlite` in `data`, and the import of
   part 1 does not replace it. If you want the progress of the Go server instead, stop the
   Python server and move the file away:

   ```powershell
   if (New-Item -ItemType Directory data\before-test-3) { Move-Item data\acb.sqlite* data\before-test-3 }
   ```

   What was played on the Python server until now is then only in that folder. If it says that the folder exists,
   nothing was moved: take another name for the folder, in both places.

**In every part, before RPCS3 or the game in it is started again, copy its log** if something went wrong:
`log\RPCS3.log` in the folder of RPCS3, into the newest folder in `runs`. A start overwrites it.

## Part 1: Move from the Go server

**You need:** one console, the online ID that you used on the Go server, and what you noted in the preparation.

**Do:**

1. Follow [Moving from the Go server](../../docs/players-and-accounts.md#moving-from-the-go-server), steps 2 to 5.
   They import the players, start the server and set the passwords.
2. Leave the server's window alone. Open a second PowerShell window in the repository folder, the **log window**:

   ```powershell
   .venv\Scripts\python.exe -m acb logs --follow --level info
   ```

3. Start the game, wait at the single-player menu, then open multiplayer.
4. Compare level, experience and extras with your notes.

**You should see:**

- After the import `All of it is in data\acb.sqlite. The old database is as it was.`
- In the server's first lines the number of your players:

  ```
  ... INFO    server       server started: ... 4 players in data\acb.sqlite
  ```

- Your name with the number that you had on the Go server, usually from 65536 up:

  ```
  ... INFO    player       #5 testplayer1  signed in as principal 65536
  ```

- **No screen to sign in**, as the import keeps you signed in to your Ubisoft account.
- The multiplayer menu with your old level and experience.

**If not:**

| What you see | What to do and to send |
|---|---|
| The import stops | [What it can say, and what to do](../../docs/players-and-accounts.md#if-the-import-stops). Send the table name in the message, without names |
| Experience of 1000, or level 1 | You came as a new player. Compare your number with `.venv\Scripts\python.exe -m acb accounts list`. Send: old and new number, and whether the online ID is spelled the same |
| The game asks you to sign in | Send that it did, and at what point. Sign in with the e-mail address and the password you just set, and go on |
| An empty Uplay panel, or `web` lines that end in `404` | The files of the overlay are not in the folder `content`: `overlay build` was not run, and this test does not need it. Send the paths in those lines, and whether you could go on |
| Anything else | [When something fails](#when-something-fails) |

## Part 2: A new player

**You need:** a user of RPCN whose name was never on this server. Make a second one in RPCS3 if you have only
one. The server from part 1 still runs.

**Do:**

1. Quit the game, sign in to RPCN in RPCS3 as the new user, and start the game.
2. The game should open its own screen to sign in or to make an account. **Note what it shows and when it came**: at
   the start, in the single-player menu or on the way to multiplayer.
3. Choose to make an account. Type an invented name, e-mail address and password. The rules: a name of 3 to 15
   characters, and a password with at least one digit and one letter that does not contain the name.
4. **Read the welcome page** and note its text word for word. Then open multiplayer.
5. Now the sign-in. Quit the game and sign the player out, with a new password. The name is that of the **account**
   you just made:

   ```powershell
   .venv\Scripts\python.exe -m acb accounts set-password testplayer2 --sign-out
   ```

6. Start the game again. Sign in on its screen with the e-mail address and the new password. Read the welcome page
   once more.
7. Try a wrong password too, if you like. After five tries within a minute more are refused for a while, also right
   ones.

**You should see:**

- In step 3, in the log window:

  ```
  ... INFO    account      #9 testplayer2  made the Ubisoft account 5 and is signed in to it; it starts with 10 Uplay units
  ```

- In step 4 a page that speaks of **10 Uplay Units** that you just earned. Its heading, "Congratulations, you now
  have your very own Ubisoft account!", is always the same.
- In step 6 this line, and the page now says "Thanks for playing with us!":

  ```
  ... INFO    account      #15 testplayer2  signed in to the Ubisoft account 5
  ```

  If you never got to the welcome page in step 4, it is normal that the text for a new account comes here, once.

**If you are stuck** on the way, at a black screen, a waiting circle or a screen without an exit:

1. Note the screen, and copy `RPCS3.log`.
2. Quit the game, and stop the server with Ctrl-C.
3. Add this at the end of `acb.toml`. The server then tells the game that everybody has an account, and the screen
   should stay away:

   ```toml
   [accounts]
   sign_in_screen = false
   ```

4. Start the server and the game again. Does it reach the multiplayer menu now?
5. Send: the screen, the folder in `runs` from before the restart, and whether the menu came with this setting.
   Leave the setting there for the other parts, also in the settings of parts 4 and 6.
6. **Skip the rest of part 2.** The new player has no Ubisoft account now, so `set-password --sign-out` is refused.
   Part 3 says what to do instead there.

If the account was refused, the game shows a reason. Send its words, and whether the log window had a line with
`account` or `WARNING`.

## Part 3: Restart the server

**You need:** the players of parts 1 and 2. This part also looks at the boards and the news.

**Do:**

1. Give the new player something that can be seen again later: one unit, and the armor for the single-player game.
   Here the name is the online ID. Write down how many units the first command tells.

   **If you needed `sign_in_screen = false`**, the new player has no account and the first command is refused. Then
   type the online ID of the player of part 1 in it, here and in step 4, as that one has an account from the Go
   server. The armor can still go to the new player:

   ```powershell
   .venv\Scripts\python.exe -m acb grant units testplayer2 1
   .venv\Scripts\python.exe -m acb grant privilege testplayer2 1004
   ```

2. Quit the game. Press Ctrl-C in the server's window, and wait for `server stopped`. Start it again:

   ```powershell
   .venv\Scripts\python.exe -m acb serve
   ```

3. Start the game as the new player. There should be **no** screen to sign in. Is the armor among the outfits in
   single player? Do level and experience in multiplayer look as before?
4. Give one unit more. The command must tell **one more** than before the
   restart. If a line `completed Uplay action` came in between, add its units:

   ```powershell
   .venv\Scripts\python.exe -m acb grant units testplayer2 1
   ```

5. In multiplayer open PROGRESSION, then the leaderboards. Open two different boards. On each, switch between
   WORLDWIDE and FRIENDS, and press the button for ME. Wait for up to half a minute each time.
6. Do step 5 again as the player from part 1, who has old results.
7. The news. Save the file, once only, and open it:

   ```powershell
   Copy-Item runtime\assets\news.json runs\news.json.before-test-3
   notepad runtime\assets\news.json
   ```

   Near its end, change the text after `"title":` to another one, save, and **leave the server running**. In the game
   go from multiplayer back to single player and look at the news in the menu.
8. Now an empty list. Replace everything from `"items": [` to the end of the file by the following, save, and change
   to the other menu once more:

   ```
   "items": []
   }
   ```

9. Put the file back:

   ```powershell
   Copy-Item runs\news.json.before-test-3 runtime\assets\news.json
   ```

**You should see:**

- After the restart the server names at least as many players as before.
- Every board opens. ME shows a page with your own name on it, and rows of zeros without a name below the last
  player. For a player without results the game does not offer ME.
  FRIENDS may be empty if neither you nor a friend has a result.
- In the log window, when the game asks for news after each edit:

  ```
  ... INFO    server       the menu now shows 1 news items, from runtime\assets\news.json
  ... INFO    server       the menu now shows 0 news items, from runtime\assets\news.json
  ```

  The first also comes at each start of the server. The menu shows your text, and after step 8 no news: the
  bar for them is gone from both menus.

**If not:**

| What you see | What to send |
|---|---|
| A board turns or waits for more than half a minute | Which board, which of WORLDWIDE, FRIENDS and ME, and whether you could leave the screen |
| The game crashes on a board | The same, and copy `RPCS3.log` |
| "The Assassin's Creed: Brotherhood server is not available at this time" | Which screen, and the time on the clock |
| The screen to sign in comes again, or experience is back at 1000 | The number of the player in the log before and after the restart |
| Old news stays | Whether a `the menu now shows` line came. `the news file ... cannot be used` tells what is wrong with the edit |

## Part 4: Two consoles

**You need:** two consoles, and [live test 2](live-test-2.md), which has the way to a match. Do this part in place of
its step 3, or after it. The two players must have been on this server before, so that their experience is known.

This also answers an old question. The game marks experience with a 0 and everything else with a 2. We believe that 0
means "add this to what there is", and the server does so.

### Before the matches

Do this before step 2 of live test 2, which starts the server. If you have not done the [preparation](#preparation) of
this guide yet, do it first.

1. Stop the server if it runs. **Replace what is in `acb.toml` by this.** The address is the one that you found for live
   test 2. If you have a `fragment_pace_ms` or `titles` line of your own, put it under `[server]` again:

   ```toml
   [server]
   # This PC's address on the network. REPLACE IT.
   address = "192.0.2.10"
   # The recording. It stays off until both players have signed in.
   traffic_log = false
   ticket_trust = "log"

   [rpcs3]
   # true for two RPCS3. false for real consoles.
   peer_port_remap = true

   [logging.file]
   default = "DEBUG"

   # Only if you needed it in part 2: take the # away from both lines.
   # [accounts]
   # sign_in_screen = false
   ```

2. **Both players sign in to their Ubisoft accounts now, while nothing is recorded.** Set up both consoles as in step 1
   of live test 2. Start the server:

   ```powershell
   .venv\Scripts\python.exe -m acb serve
   ```

   Open multiplayer once on each console. If the game shows its screen to sign in, use it. Then type in a second
   PowerShell window:

   ```powershell
   .venv\Scripts\python.exe -m acb accounts list
   ```

   Behind each of the two names there must be a number under `ACCOUNT`, not `none`. With `sign_in_screen = false` it
   may be `none`, as the game does not ask then.
3. Quit the game on both. Press Ctrl-C in the server's window, and wait for `server stopped`.
4. **Copy the players**, as a wrong total would stay for good. Do it before the first match:

   ```powershell
   if (New-Item -ItemType Directory data\before-part-4) { Copy-Item data\acb.sqlite* data\before-part-4 }
   Get-ChildItem data\before-part-4
   ```

   The list must have `acb.sqlite`. If the first command says that the folder exists, there is a copy from an earlier
   try, and nothing was copied now. Then type both again with another name for the folder, in all three places, such as
   `before-part-4b`. **Write the name down.**
5. Set `traffic_log = true` in `acb.toml`: live test 2 needs the recording. The file holds tickets, so never share it.
   **You have the settings for both guides now. Leave out steps 2.1 and 2.2 of live test 2** and go on with its step 2.3.
6. **From now on type nothing on a screen to sign in.** If one comes all the same, quit the game on both, stop the
   server and set `traffic_log = false`. Then:
   - **No match was played yet:** do 2 to 5 again. The first copy does not have the account that you make now, so 4
     needs a new copy, with another name for the folder. The new one counts from then on.
   - **A match was played already:** do 2, 3 and 5 again, but not 4. The copy from before the match is the one that
     counts. If you ever go back to it, that player has to sign in once more.

### The matches

**Do:**

1. On each console write down the experience that the menu shows **before** the match.
2. Play a match to its end. On each results screen write down how much experience it gave.
3. Go back to the multiplayer menu. Write down the experience there.
4. Play a second match and write down the same.
5. **The reconnect.** Stay in the multiplayer menu on both. Press Ctrl-C in the server's window, wait ten seconds and
   start it again. The game signs in again by itself after one or two minutes: wait for a `signed in as` line with
   each name. If the game does not come back, open multiplayer again.
6. Look at the experience once more. Nobody played, so it must be the same as after step 4.
7. List what the server added. The first command shows the run since the restart, and **should print nothing**. For
   the run before, put the name of its folder in the second:

   ```powershell
   .venv\Scripts\python.exe -m acb logs --event statistics.stored
   .venv\Scripts\python.exe -m acb logs --event statistics.stored --run "<date and time>"
   ```

8. When live test 2 is over too, stop the server and set `traffic_log = false` in `acb.toml`. **Change nothing else.**
   Both consoles use the network address now, and the match of part 5 needs `peer_port_remap` and the patch for two
   players. So **leave out steps 8.5 and 8.6 of live test 2**, which take them away. [At the end](#at-the-end) of this
   guide has them.

**You should see:** one line for each player and match.

```
... INFO    statistics   #9 testplayer1  earned 250 experience and now has 1250; 2 statistics with 26 parts are stored
```

- `earned` is what the results screen said, and `now has` what the menu says afterwards.
- The total grows by what each match gave, **not more**. After two matches it is: before + first + second.

**If not:**

| What you see | What it means, and what to send |
|---|---|
| `earned` is about as large as the whole experience | 0 does not mean "add": the game sent its total. Send all the numbers you wrote down, and [go back to the copy](#if-the-totals-are-wrong) |
| Two lines for one match, or one after the reconnect | The game sent a result again, and the server added it twice. Send the times of the lines and of the end of the match, and [go back to the copy](#if-the-totals-are-wrong) |
| No line after a match | Send the time the match ended, and whether the results screen came |
| A line with `is lost` | The server could not write. Send the text in the brackets |
| `another write policy than expected`, or another `WARNING` of `statistics` | Send the numbers in the line |

### If the totals are wrong

Go back to the players as they were before the matches. What came after the copy is lost for them, but stays in a
folder for us to look at.

1. Quit the game on both, press Ctrl-C in the server's window, and wait for `server stopped`.
2. Type these four. In the first line put the name of your copy, if it is another one:

   ```powershell
   $copy = "before-part-4"
   $away = "after-part-4"
   if (New-Item -ItemType Directory "data\$away") { Move-Item data\acb.sqlite* "data\$away" }
   if (Test-Path data\acb.sqlite*) { "NOT DONE: nothing was copied" } else { Copy-Item "data\$copy\acb.sqlite*" data }
   ```

3. **If `NOT DONE` comes,** the players of now are still in their place, and the copy was not used. Either the server
   still runs: stop it. Or the folder was there from an earlier time. In both cases type all four again, with another
   name in the second line, such as `after-part-4b`.
4. See that the file is there. This must print `True`:

   ```powershell
   Test-Path data\acb.sqlite
   ```

   If it prints `False`, the name in the first line was wrong. Type the first and the last of the four again, with the
   right one. Do not start the server before.

Start the server again. The menu should show the experience from before the first match. Play no more matches until we
have looked at it. Later, when nobody needs the folders, delete them by hand in Explorer: they hold e-mail
addresses and password hashes.

## Part 5: Strict mode

With `enforce` only who has a valid ticket for a name gets in. [Strict mode](../../docs/authentication.md#strict-mode)
explains it. **You need** RPCS3 with RPCN. A real PS3 cannot get in before part 6 is done.

**The settings:** `ticket_trust = "log"`, and `traffic_log = false` or no such line. For the match of step 6 you need a
second console too, the settings of [part 4](#before-the-matches) with `traffic_log = false`, and on two RPCS3 the patch
for two players ([live test 2](live-test-2.md#1-set-up-both-consoles), steps 1.4 and 1.5). If part 4 was the last part
you did, all of that is there. After a change start the server again.

**Do, still with `ticket_trust = "log"`:**

1. See what `enforce` would have refused. This looks through every run that still has a log:

   ```powershell
   Get-ChildItem runs -Directory | ForEach-Object { $_.Name; .venv\Scripts\python.exe -m acb logs --run $_.Name --area player --level warning }
   ```

   The names of the folders come, and under each the warnings of that run. **Harmless** is
   `is offline, silent: sessions ended: ...`, also with another reason in place of `silent`: a player dropped out of a
   match or a lobby, which has nothing to do with tickets. For every other line see 3. A run from before the test had
   `ticket_trust` at `off` and tells nothing. A folder without a log gives an `error:` line, which does not matter
   here.
2. See who is bound:

   ```powershell
   .venv\Scripts\python.exe -m acb accounts list
   ```

   **Every player you know must have `RPCN` under `BOUND TO`.** Whoever has `not bound` starts the game once and goes
   to the multiplayer menu, still with `log`.
3. Look up each other warning of step 1 here. With any but the first, `enforce` would not have let that player in:

   | The line has | What it means | What to do before you go on |
   |---|---|---|
   | `before its first valid PSN ticket` | A player who had something here was bound only now. It comes once, and after an import it is normal | Ask whether it was them. If not, see [who came first](../../docs/players-and-accounts.md#somebody-else-with-the-same-name-came-first) |
   | `of another account than the player is bound to` | Somebody else with the same name, or the same player with a new RPCN account | [Who came first](../../docs/players-and-accounts.md#somebody-else-with-the-same-name-came-first) |
   | `cannot be bound to this player` | Mostly a changed online ID: the line names the player who has the account | [A changed online ID](../../docs/players-and-accounts.md#a-player-changed-their-online-id) |
   | `registers without a PSN ticket` | The console was not signed in to RPCN | In RPCS3 set the PSN status to `RPCN`, sign in, and start the game again |
   | `the PSN ticket is expired` | The clock of this PC is wrong, or the ticket was older than 15 minutes | Set the clock of Windows, and start the game again |
   | `the PSN ticket is for the title` | Another edition of the game. The line has its ID | If it is your own game, put the ID beside the other under `[server]`: `titles = ["UP0001-BLUS30537_00", "THE ID IN THE LINE"]` |
   | `the PSN ticket is for another name` | The console signed in under one name and has the ticket of another | Quit the game, sign in to RPCN again, and start the game |
   | `PSN ticket signature: foreign_issuer` | A real PS3, whose key is not known yet | Do part 6 first. Until then `enforce` keeps this player out |
   | `PSN ticket signature:` with another word, `cannot be read` or `no player can have its name` | A damaged or a forged ticket | Send the line without the name, and stay with `log` |
   | `no PSN ticket has proved who it is` | A call from a console that did not register with a valid ticket. It mostly comes after one of the lines above, with the same name | Do what that line needs. If there is none, send the line without the name, and stay with `log` |
   | Anything else | | Send it without the name |

   A warning from an old run does not matter any more if the newest run with that player has none, but for the first
   three.

**Then:**

4. Quit the game and stop the server. Set `ticket_trust = "enforce"` in `acb.toml`. Check, and start the server:

   ```powershell
   .venv\Scripts\python.exe -m acb check
   .venv\Scripts\python.exe -m acb serve
   ```

5. Start the game on the same console as before, and open multiplayer. Wait there for two minutes.
6. If you have a second console, play a match.
7. Quit the game and stop the server. **Set `ticket_trust` back to `"log"`** for the other parts. If all went well, you
   can have `enforce` for good [at the end](#at-the-end).

**You should see:** the multiplayer menu as always, and for your name:

```
... INFO    player       #3 testplayer1  PSN ticket signature: valid, admitted: True
```

**If not:** `.venv\Scripts\python.exe -m acb logs --area player --level warning` tells why. Is the clock of this PC
right? A ticket is good for 15 minutes. Send the text of the warning without the name, and what the game showed. Then
do step 7 and start the server: everybody can play again.

## Part 6: A real PS3

**Only with a real PS3 that is signed in to Sony's PSN.** Skip it otherwise. Nobody else may play meanwhile.

If this is the only part you do, do steps 2, 3 and 4 of the [preparation](#preparation) first.

**First sign in, while nothing is recorded:**

1. Find this PC's address: type `ipconfig` and note the "IPv4 Address" of your network. A PS3 cannot reach
   `127.0.0.1`, so it needs this one. Below it is `192.0.2.10`, which is only an example.
2. The PS3 has no IP swap list. In its network settings choose a DNS server that gives this address for
   `onlineconfigservice.ubi.com`. If it played on this server before, that is done.
3. Stop the server if it runs. Replace what is in `acb.toml` by this. If you have a `fragment_pace_ms` or `titles` line
   of your own, put it under `[server]` again:

   ```toml
   [server]
   # This PC's address on the network. REPLACE IT.
   address = "192.0.2.10"
   # Lets the PS3 in, also without the key. With "enforce" it could not sign in.
   ticket_trust = "log"
   # The recording. It stays off until the player has signed in.
   traffic_log = false

   [logging.file]
   default = "DEBUG"

   # Only if you needed it in part 2, or the game gets stuck at its screen to sign in:
   # take the # away from both lines.
   # [accounts]
   # sign_in_screen = false
   ```

4. Check, and start the server. If Windows asks, allow Python on private networks:

   ```powershell
   .venv\Scripts\python.exe -m acb check
   .venv\Scripts\python.exe -m acb serve
   ```

5. Start the game on the PS3 and open multiplayer. If the game shows its screen to sign in or to make an account, use
   it. [Part 2](#part-2-a-new-player) has the rules for the name and the password. Go on when you are at the multiplayer
   menu.
6. Quit the game. Press Ctrl-C in the server's window, and wait for `server stopped`.

**Then the recording:**

7. Set `traffic_log = true` in `acb.toml` and start the server again. **From now on type nothing on a screen to sign
   in.** If one comes, quit the game, stop the server, set `traffic_log = false` and do 4 to 6 again.
8. Start the game, open multiplayer up to its menu, and quit the game. **Do that twice:** one ticket is not enough. Then
   press Ctrl-C in the server's window, wait for `server stopped`, and let the command look at the recording, which is in
   the newest folder in `runs`:

   ```powershell
   $run = (Get-ChildItem runs -Directory | Sort-Object Name | Select-Object -Last 1).FullName
   .venv\Scripts\python.exe -m acb psn-key "$run\traffic.acbcap"
   ```

   [Finding the key for this game](../../docs/authentication.md#finding-the-key-for-this-game) explains what it says.
9. **Turn the recording off:** set `traffic_log = false` in `acb.toml` and start the server again. It also reads the new
   key then. Leave `ticket_trust` at `"log"`.
10. Start the game on the PS3 once more, open multiplayer, and look for the line below. Then quit the game and stop the
    server.

**You should see** that the command says where the key is now, and after step 10 in this list a line with `valid`:

```powershell
.venv\Scripts\python.exe -m acb logs --event player.psn_ticket_checked
```

```
... INFO    player       #3 testplayer1  PSN ticket signature: valid, admitted: True
```

**If not,** send which of the messages of the command came. It prints no names. Do step 9 all the same. **The recording
is the most private file of all:** it holds tickets. Never send it.

## Part 7: Challenge boards

The single-player game has boards for the missions of the Animus Virtual Training Program. **No game has ever opened
one on our servers.** How it reads them was only seen in its program ([note](2026-12-25-challenge-replies.md)), also
that this is the menu for it.

**You need:** one console, signed in to RPCN, and a save in which the Virtual Training is unlocked. If it is not, note
how far the save is. For the order of a board you also need the second user of part 2. RPCS3 may use the same save for
both.

**Do:**

**The game always sends the best result in the save, not the one you just played.** After a slower run the number in
the log is the old best. Compared with the time of that run it would tell us a wrong unit. So the run must be the best
one:

1. As the first player open the Virtual Training from the single-player menu. Choose a mission where **time** counts,
   best one that this save has **never finished**. Otherwise note the best time that the game shows, and play until
   you beat it. If the game shows no best time anywhere, only a mission that was never finished will do.
2. Play it to the end. Write down its name, and two times with their fractions: **the time of this run**, and **the
   best time** that the game shows for the mission afterwards. They must be the same. If they are not, the run was
   slower than the old best: play again.
3. Do the same with a mission where **points** count: never finished, or more points than the old best. Write down the
   points of the run and the best that the game shows afterwards.
4. For each of the two open its leaderboard. Note the order, the ranks, and exactly how your time and your points are
   written there.
5. Sign in to RPCN as the second user and start the game again. If the save is the same, the game may send your old
   results for this user too. So **beat your own best** in both missions, and write down the same as before. Then look
   at both boards again.
6. List what the server got:

   ```powershell
   .venv\Scripts\python.exe -m acb logs --event statistics.challenge_stored
   ```

**You should see:**

- One line for each score. The number of the challenge is below 100 for a time and from 100 up for points. There can
  be many lines at once, for all the old results in the save, most likely when it is loaded. **The line that counts is
  the one from the end of your run**, so note the time on the clock then:

  ```
  ... INFO    statistics   #9 testplayer1  sent 4000 for challenge 7, which is stored
  ... INFO    statistics   #9 testplayer1  sent 900 for challenge 103, which is stored
  ```

- For a time the number is **most likely hundredths of a second**: 40 seconds would be 4000. Your noted time decides
  that, but only if the run was the best one.
- After step 5 the second player is at rank 1 and the first at rank 2, on both boards: the **shortest** time and
  the **most** points lead.

**If not,** send for each of the two missions: its name, the time or points of the run and the best that the game
shows, the number in the log, and the rows of the board as rank and result, with A and B for the names. If the board
stays empty, reports that the server is not available or does not open, look whether the game asked for it at all:

```powershell
.venv\Scripts\python.exe -m acb logs --event call --level debug | Select-String "Ranks"
```

Lines with `GetRanksCount`, `GetPlayerRanks` and `GetRanks` mean that it did. If there are none, this is another menu
than we think.

## Part 8: Project Legacy

Optional. **You need title update 01.01.** Version 1.0 has no menu entry for it. If you moved the update away for live
test 1, move it back for this part. Leave multiplayer closed in this part: the server's multiplayer side is made for
1.0.

**Do:**

1. **Make a copy of your save first.** What the sync gives stays in the save for good.
2. Stop the server, add this to `acb.toml` and start the server. **Leave `collections` out**: any value for it gives
   capes that nothing takes away again.

   ```toml
   [project_legacy]
   cash = 1000
   ```

3. In the single-player game open "Sync to AC: Project Legacy" in the Animus menu. Note your florins before and after.
4. Quit the game and stop the server. Take the two lines out of `acb.toml` again. If you go on with another part, move
   the title update away again: all others need version 1.0.

**You should see** 1000 florins more, once (less if this save was linked to a server before, as only what is above its
old total is paid), and a line of `player` that says which recruits the player has. A second sync gives
nothing. **If not,** send what the page said, and the folder in `runs`.

## At the end

1. Quit the game, wait two minutes and press Ctrl-C in the server's window.
2. Decide which settings stay. To have the old ones back:

   ```powershell
   Copy-Item runs\acb.toml.before-test-3 acb.toml
   ```

   If there was no `acb.toml` before the test, delete the one of the test instead. To keep the settings of the test, see
   that `traffic_log` is `false` or not there. For `ticket_trust = "enforce"`, part 5 must have gone well. With a real
   PS3 it also needs the key of part 6.

   **Is `address` another one now than before?** Then put it into the IP swap list of each RPCS3 too, and into the DNS
   server of a PS3. Otherwise the game does not find the server.

   After part 1 the players are in the Python server's database. What is played on the Go server from now on does not
   get there.
3. If you moved a title update for the test, move it back.
4. RPCS3: if you ticked the patch for two players, untick it on both (**Manage Game Patches**, *ACB - lobby minimum
   players = 2 (TESTING ONLY)*, **Save**).
5. Keep every folder in `runs` of this test. Only the logs of the last 30 starts are kept.

## When something fails

Type these in the log window after Ctrl-C, or in a new one. They read the newest run, also while the server runs. For
an earlier run add `--run` and the name of its folder:

```powershell
.venv\Scripts\python.exe -m acb logs --level warning
.venv\Scripts\python.exe -m acb logs --event call.no_handler
.venv\Scripts\python.exe -m acb logs --event server.storage_failed
```

The first shows everything that went wrong. The second lists calls that the server does not know, and the third is
there if the database could not be used. **Send:** the part and the step, what the screen showed, the time on the
clock, and the folder in `runs`. [The log](../../docs/logging.md) explains every line.

## Results

Write A and B, never an online ID: this file is shared.

| | |
|---|---|
| Date | 2026-12-26, parts 1 to 3. 2026-12-29, parts 4 and 5 |
| Commit (`git log -1 --oneline`) | da30811, and 4ca63e2 from the restart on. Parts 4 and 5: as in [live test 2](live-test-2.md#results) |
| Consoles (RPCS3 version, or PS3) | RPCS3 0.0.44-20783, Vulkan, version 1.0 of the game. Parts 4 and 5: two RPCS3 with version 1.05 |
| Folders in `runs`, by part | 1 and 2: `2026-12-26-18-46-30`. 3: `2026-12-26-19-20-24`. 4 and 5, in the folder of live test 2: `2026-12-29-15-30-01`, and `2026-12-29-15-43-52` after the restart |

| Part | What happened |
|---|---|
| 1. Import: level, experience and extras before and after; did a screen to sign in come | All rows imported. Player A has level 50 and all personas, as the owner remembers it; no figures were noted before. No screen to sign in |
| 2. New player: when the screen came; account made; text of the welcome page after making it and after signing in | No screen came, so no account was made. Player B was in multiplayer at once, with level 1 and 1000 experience. The tutorial was offered, started, and played to its end; its session ended as it should. It sent no statistics |
| 2. Was `sign_in_screen = false` needed | No |
| 3. After the restart: account, experience, units, armor | Experience and level of B as before. The armor was sent to the game, but B has no save to see it in. Account and units: left for live test 4 |
| 3. Boards: WORLDWIDE, FRIENDS, ME, for the new and for the old player | All opened. With da30811 each row had a line of dashes after it, mended with 4ca63e2: [Lines of dashes](../../docs/leaderboards.md#lines-of-dashes-in-version-10). FRIENDS is empty for B. ME right for A, not offered to B |
| 3. News: edited, and empty | Both came without a restart. Without news the bar is gone from both menus |
| 4. Experience on A: before, first match, second match, after | 100000, 3000, no second match, 103000. The results screen and the menu said the same as the server |
| 4. Experience on B: before, first match, second match, after | 100000, 900, no second match, 100900. As above |
| 4. After the reconnect: the same, or more | The same on both |
| 5. `log`: warnings, and who was not bound. `enforce`: the menu came or not | `enforce` let both players in on 2026-12-26, in the folder of live test 4. On 2026-12-29 both came to the menu of 1.05 with it, and played a match to the end. No ticket had a warning |
| 6. The key: found or not, and what the command said | |
| 7. Mission by time: name, old best or never finished, time of the run, best afterwards, number in the log, order and ranks | |
| 7. Mission by points: name, old best or never finished, points of the run, best afterwards, number in the log, order and ranks | |
| 8. Project Legacy: florins before and after | |

Both players had 650000 experience, where level 50 starts, and the game then sends 0 for a match. So for part 4 their
experience was set to 100000 by hand, in the copy for the test.

What was not tried: parts 6 to 8.
