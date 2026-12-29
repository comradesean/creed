# Live test 4: the Uplay overlay opens and spends units

**Run on 2026-12-26, but for part 5 and signing in to an account that is there:** see [Results](#results).

**[Live test 1](live-test-1.md) must have passed.** Setting up RPCS3 is explained there and only named here.

## Goal

The Python server gives the Uplay overlay its pages, its menu, its shop and its profile pages. This test shows whether
the real overlay can use them: open, buy a reward that the game then has, change the profile, and sign in.

**What was shown so far, and by what:**

| What | Shown by |
|---|---|
| The overlay opens with its menu, pictures and button bar | The real overlay with this server, on 2026-12-25 (version 1.0 in RPCS3), for a player without an account and with 0 units. [The letters are clean with two settings of RPCS3](#broken-letters) |
| It stops at its login screen for a player without an account, if `sign_in_screen` is true | The same, once. **Nobody signed in there** |
| Buying, the history, changing the profile, what is refused | Simulated requests only. The Go server has done it with the real overlay |
| The game has the reward afterwards | A simulated game only. With the Go server, the real game had rewards that were granted |
| Signing in and making an account | Simulated calls only. The Go server has done it with the real screens |

Lines of the log below are from simulated players on a real server. `...` stands for a part that will differ, and
`testplayer1` for an online ID. What we only expect of the screens is called a guess.

## The parts

| Part | Answers |
|---|---|
| [1](#part-1-open-the-overlay) | Does the overlay open for a player with an account and units? |
| [2](#part-2-buy-a-reward) | Can a reward be bought, and does the game have it? What if there are too few units? |
| [3](#part-3-change-the-profile) | Are changes of the profile kept? Is a new password refused? |
| [4](#part-4-restart-the-server-under-the-overlay) | What does an open overlay do when the server restarts, and does opening it again help? |
| [5](#part-5-the-code-of-an-action) | Which code does the game send for replaying a memory? |
| [6](#part-6-the-screens-to-sign-in) | Can a player sign in, and make an account? |

You need **one console**, RPCS3 on this PC. Do parts 1 to 4 in this order in one go. For part 5 you need a save in
which no memory was ever replayed. For the end of part 6 you need a second user of RPCN.

**The test has a folder of its own**, `acb_live_test_4`, beside the folder of the repository. Its settings, players and
logs are in there. Your own `acb.toml`, `data` and `runs` are not used and not changed.

## Broken letters

**Before the test, turn on two settings** in the custom configuration of this game in RPCS3: **Write Color Buffers** in
the GPU tab and **Force CPU Blit Emulation** in the Debug tab. Without them most letters in the overlay are noise
([what is known](../../TODO/rpcs3-garbled-text/README.md)). With both the text was clean on 2026-12-25, with RPCS3
0.0.44-20783 and OpenGL. One of them alone was not enough. Turn them off again if the game becomes too slow.

What was seen before that, with neither of them on:

- The letters that were right (`p`, `y`, `d` and the digits) are all on one of the overlay's five pictures of letters,
  `Arial_4.png`. Those on the other four were broken.
- The fonts in our package are byte for byte Ubisoft's, so the server did not change them.
- With the renderer OpenGL everything was distorted, more than with Vulkan. Strict Rendering Mode changed nothing.
- The log of RPCS3 had this message:
  `RSX: Invalid subresource definition for the output texture. Mip level does not exist.`

## What is private

- **Paste nothing from the log, from a command or from a screenshot anywhere.** They have online IDs, network addresses,
  and in the overlay the name and the e-mail address of the account. When a step says "send", write it into
  [Results](#results), without an online ID, and say which folder in `acb_live_test_4\runs` belongs to it.
- `acb_live_test_4\data` holds e-mail addresses and password hashes. Never send it or a file in it.
- In the game and in the overlay type only invented names, an invented e-mail address such as `player1@example.com`, and
  a password that you use nowhere else.
- Leave `traffic_log` at `false`. A recording holds what is typed on the screens to sign in.

## Preparation

1. **Stop every other server**: the Go server, both `acbserver` and `uplayserver`, and a Python server that still runs.
   Press Ctrl-C in its window.
2. **Have version 1.0 without title updates.** RPCS3 starts an installed update in place of the disc. If the game list
   shows a version above 01.00 for the game, move the folder `dev_hdd0\game\BLUS30537` out of `dev_hdd0\game` for the
   test. It holds the update; anything else installed there is away for the test too. Note where you put it.
3. **Make a copy of your saves.** A reward or a replayed memory can stay in a save for good.
   1. Close RPCS3.
   2. In Explorer open the folder of RPCS3, then `dev_hdd0`, `home`, `00000001`. If you made several users in RPCS3
      itself, it can be another number. If you gave `dev_hdd0` another place, look there.
   3. Copy the whole folder `savedata` to a place outside RPCS3, such as the desktop. It has the saves of all games.
4. **Open PowerShell in the repository folder.** Every command below is typed there.
5. **Find the address for the test.** In RPCS3 open Settings, Network, and look at the IP swap list.
   - Does `onlineconfigservice.ubi.com=` stand there with `127.0.0.1`, or is the list empty? Then it is `127.0.0.1`.
   - Is there another address? This shows the addresses of this PC, each after "IPv4 Address":

     ```powershell
     ipconfig
     ```

     If the one in the list is among them, take that one for the test. If not, it is an old one: change the list to
     `127.0.0.1`.

   **All entries of the list and the settings of the test must have the same address.** Otherwise the game asks one
   address first and is then sent to another.
6. Make the folder of the test, and its settings. If your address is not `127.0.0.1`, change it in the first line. Copy
   the whole block at once:

   ```powershell
   $address = "127.0.0.1"
   New-Item -ItemType Directory ..\acb_live_test_4
   $assets = (Resolve-Path runtime\assets).Path
   @(
     '[server]'
     "address = '$address'"
     "assets = '$assets'"
     'ticket_trust = "off"'
     'traffic_log = false'
     '[accounts]'
     'sign_in_screen = true'
     '[uplay]'
     'credential_edits = false'
     '[logging.file]'
     'default = "DEBUG"'
   ) | Set-Content -Encoding utf8 ..\acb_live_test_4\acb.toml
   ```

   If it says that the folder exists, there was an earlier try. To begin anew, move that folder away in Explorer, and
   type the block again. The last setting puts every event into the log, for the searches of this guide.
7. Fill the folder with the files that the overlay downloads. It takes about ten seconds:

   ```powershell
   .venv\Scripts\python.exe -m acb overlay build --config ..\acb_live_test_4\acb.toml
   ```

   The last line must end with `0 left as they are`. If it says that a file is missing, see
   [The files of the Uplay overlay](../../docs/uplay-package.md#making-the-folder).
8. Give your player an account. Otherwise the overlay stops at its login screen. **Put your own online ID into the first
   line**, exactly as RPCS3 shows it for RPCN, with the same capitals:

   ```powershell
   $player = "testplayer1"
   .venv\Scripts\python.exe -c "import sys; from pathlib import Path; from acb.storage import Database, NewAccount, hash_password; d = Database(Path('../acb_live_test_4/data/acb.sqlite')); d.accounts.create(NewAccount('player01', 'player1@example.com'), d.players.principal_for(sys.argv[1], starting_xp=1000), hash_password('invented1')); d.close()" $player
   ```

   It prints nothing. The account is called `player01`, and its password is `invented1`. Do this only once: a second
   time it ends with `NameTaken`, and changes nothing.
9. Give the account 100 units, and look at the player:

   ```powershell
   .venv\Scripts\python.exe -m acb grant units $player 100 --config ..\acb_live_test_4\acb.toml
   .venv\Scripts\python.exe -m acb accounts list --config ..\acb_live_test_4\acb.toml
   ```

   You should see:

   ```
   account 1 "player01" now has 100 units.
   PLAYER  NAME           BOUND TO   ACCOUNT
   65536   "testplayer1"  not bound  1  "player01"
   ```

   **Is the name wrong?** Then move the folder away and begin again with step 6.
10. See what the rewards cost:

    ```powershell
    .venv\Scripts\python.exe -m acb grant reward --list --config ..\acb_live_test_4\acb.toml
    ```

11. See whether the server can start:

    ```powershell
    .venv\Scripts\python.exe -m acb check --config ..\acb_live_test_4\acb.toml
    ```

    You should see a note about `ticket_trust`, which is right for this test, and `the server can start`. A line with
    `error:` names what is in the way. `HTTP port 80 is in use` mostly means that another server still runs. A note that
    the overlay lacks files means that step 7 was left out.
12. Start the server, and leave its window alone:

    ```powershell
    .venv\Scripts\python.exe -m acb serve --config ..\acb_live_test_4\acb.toml
    ```

13. Open a second PowerShell window in the repository folder, the **log window**. New lines appear there as they come:

    ```powershell
    .venv\Scripts\python.exe -m acb logs --follow --level info --config ..\acb_live_test_4\acb.toml
    ```

14. Open a third PowerShell window in the repository folder, the **command window**. Type your online ID there once
    more, as each window has its own memory. All other commands of this guide go into this window:

    ```powershell
    $player = "testplayer1"
    ```

15. In RPCS3 check the network settings of [live test 1, step 3](live-test-1.md#3-set-up-rpcs3). The IP swap list must
    have `onlineconfigservice.ubi.com=` with the address of step 5.

**In every part, before RPCS3 or the game in it is started again, copy its log** if something went wrong:
`log\RPCS3.log` in the folder of RPCS3, into the newest folder in `acb_live_test_4\runs`. A start overwrites it.

## Where things are in the overlay

If the letters are broken, go by the place. **The table is from the page's own files and code**: the panels, their
entries and the order. On 2026-12-25 the real overlay showed panels with pictures, but our notes name none of the
entries.

| Panel | Its entries, from the top |
|---|---|
| Help | None. The server has no help texts. That the panel is then empty is a guess |
| Win | **Actions**, **Rewards**, **Units** |
| Uplay | **Profile**: *View profile*, *Change Icon*, *Change Quote*. **Account**: *Email and Password*, *Personal Information*, *Notifications* |
| Shop and Share | Grey, with "Coming Soon". They are turned off and do not open |

The shop of this test is **Rewards** in the panel Win. The history is **Units** in the same panel.

## Part 1: Open the overlay

**Do:**

1. Start the game and wait at its main menu. Look at the log window: there must be a line `signed in as principal 65536`
   with your name.
2. Open Uplay from the menu of the game. The first picture stays for ten seconds or
   longer: on 2026-12-25 the overlay asked for its menu about ten seconds after its start.
3. Look at the front page. Write down: are there pictures in the panels, a strip with your name and your units at the
   top, and a bar with buttons at the bottom? Are the letters right?
4. Move over all panels once.
5. Open Actions, Rewards and Units, one after the other, and go back each time.

**You should see:**

- 100 units, or more. **What you do in the game can pay units too**, once for each of the four actions. Every payment has
  a line `completed Uplay action` in the log window. Then all numbers of units below are higher by that much.
- Four actions, seven rewards, and in Units one entry with 100 units.
- In the log window, among others:

  ```
  ... INFO    overlay      #2 testplayer1  the Uplay overlay got the token 6cb23df7
  ... INFO    overlay      a Uplay overlay with the token 6cb23df7 got its menu, player known: True (with a Ubisoft account)
  ```

  The token is another one each time. What the log shows is not the token itself, but a short mark for it.

**If not:**

| What you see | What to do and to send |
|---|---|
| The first picture stays for more than a minute | Look for the last lines with `web` in the log window, and send their paths. Quit the game in RPCS3 |
| The login screen | The game's player has no account. Compare the name in the log window with that in `accounts list`: it must be the same, capitals too. Quit the game, press Ctrl-C in the server's window and in the log window, move the folder `acb_live_test_4` away in Explorer, and begin again with step 6 of the preparation |
| 0 units, and `player known: False` in the log | Send the text in the brackets of that line |
| Broken letters | Check the [two settings](#broken-letters), and start the game anew. If they stay broken, go on, and send the version and the renderer |
| A line with `404` | Send its path. Lines with `.bik` are normal |

## Part 2: Buy a reward

**Do:**

1. In Rewards open the second one, "Florentine Noble Attire". It costs 20 units. Buy it.
2. Write down what the screen says. Look at the units at the top: there should be 20 less, so 80.
3. Go back and open the same reward again. Write down whether it can still be bought.
4. Open Units. There should be a new entry with the reward and 20 units less.
5. **Too few units.** Leave the overlay open, with its 80 units on the screen. In the command window take 75 away, or as
   much more as you had more than 80. The overlay should not notice that: by
   its code it asks for the units when it opens and after a purchase, not in between.

   ```powershell
   .venv\Scripts\python.exe -m acb grant units $player -75 --config ..\acb_live_test_4\acb.toml
   ```

   It says `now has 5 units`. It must be less than 20.
6. In the overlay buy the third reward, "Armor of Altaïr", for 20 units. **It must be refused.** Write down the
   message. A guess is: "The submitted information was either empty or invalid." Can you go on after it?
7. Leave the overlay, back to the game. The game asks for its rewards when it starts, as seen with the Go server. That it
   does not ask at other times is a guess. If it does not start anew by itself, quit it and start it again.
8. Wait for its main menu. Load your save and look whether the outfit is there, among the outfits of the single-player
   game. That this reward gives exactly this outfit is a guess, and so is where it is shown. The story may have to be
   further on before outfits can be changed. Note anything that is new.
9. See what the server told the game. Wait some seconds first, as the log is written with a delay:

   ```powershell
   .venv\Scripts\python.exe -m acb logs --event call.answered --config ..\acb_live_test_4\acb.toml | Select-String GetRewards
   ```

**You should see:**

- After the purchase, and after the refused one:

  ```
  ... INFO    overlay      a Uplay overlay with the token 6cb23df7 bought the reward ACBREWARD02 for 20 units; the Ubisoft account 1 has 80 left
  ... INFO    overlay      BuyReward of a Uplay overlay with the token 6cb23df7 was refused: too few units
  ```

- In step 9 a line for each start of the game. Before the purchase the answer has 4 bytes, which is an empty list. After
  it, it has more than 100:

  ```
  ... DEBUG   call         #5 testplayer1  GetRewards of 23 bytes answered with 4 in 0.235 ms
  ... DEBUG   call         #9 testplayer1  GetRewards of 23 bytes answered with 161 in 0.170 ms
  ```

**If not:**

| What you see | What to do and to send |
|---|---|
| Nothing happens after buying | Send whether a line with `POST` and `Rewards` is in the log window, and the number at its end |
| The units on the screen do not fall, but the log has `bought` | Send that. Leave the overlay and open it again: what does it show now? |
| Two lines with `bought` for one purchase | Send both lines |
| The outfit is not there | Send the lines of step 9, and how far the save is. Quit the game, start it again, and look once more |
| The game does not come back after the overlay | Copy `RPCS3.log`. Quit, start the game again, and go on with step 8 |

## Part 3: Change the profile

**Do:**

1. Give the player some units again, so that there are about 100 again:

   ```powershell
   .venv\Scripts\python.exe -m acb grant units $player 95 --config ..\acb_live_test_4\acb.toml
   ```

2. Open Uplay. It should show the number that the command said.
3. *Change Quote*: type `Nothing is true`, and save. Write down what the screen says.
4. *Change Icon*: choose another picture, and save.
5. *Personal Information*: type the first name `Zoé`, with the accent, and the last name `Test`. Change the gender.
   The date of birth is only shown and cannot be changed there. Save. If the keyboard on the screen has no `é`, take another letter with an accent and note it.
6. *Notifications*: change both ticks, and save.
7. *Email and Password*: type a new password, `invented2`, and save. **It must be refused.** Write down the message.
   Again the guess is: "The submitted information was either empty or invalid."
8. In the same place type another e-mail address, `player2@example.com`, and no password. Save. **It must be refused**
   too.
9. Look at each page once more. Is what you saved in 3 to 6 there?
10. Leave the overlay. When the game is at its main menu, press Ctrl-C in the server's window and wait for
    `server stopped`. Start it again there:

    ```powershell
    .venv\Scripts\python.exe -m acb serve --config ..\acb_live_test_4\acb.toml
    ```

11. Quit the game and start it again. Open Uplay, and look at each page: quote, icon, both names, date of birth, gender,
    both ticks, and the e-mail address, which must be the old one.

**You should see** the same in step 11 as in step 9, and in the log window a line for each saved page and for each
refusal:

```
... INFO    overlay      a Uplay overlay with the token 6cb23df7 changed the profile of the Ubisoft account 1: quote
... INFO    overlay      a Uplay overlay with the token 6cb23df7 changed the profile of the Ubisoft account 1: first_name, last_name, date_of_birth, gender
... INFO    overlay      UserInfos of a Uplay overlay with the token 6cb23df7 was refused: uplay.credential_edits is false
```

**If not:**

| What you see | What to do and to send |
|---|---|
| A page goes back without a word, and the log has no line | Send which page |
| `fields for the Ubisoft account 1 that are not known or cannot be read` | Send the names of the fields at the end of the line |
| `was refused:` with another text | Send the text and the page |
| The name with the accent looks different after the restart | Send how it looks. If other letters are broken too, it can be the [two settings](#broken-letters) |
| **The new password or the new address is accepted** | Send that at once, with the folder in `runs` |

## Part 4: Restart the server under the overlay

**Do:**

1. Open Uplay, and stay on its front page.
2. Press Ctrl-C in the server's window, wait for `server stopped`, and start it again at once:

   ```powershell
   .venv\Scripts\python.exe -m acb serve --config ..\acb_live_test_4\acb.toml
   ```

3. In the overlay open Rewards and Units, and try to buy "Altaïr's Robes" for 20 units. **It must be refused**, as the
   server does not know this overlay any more. Write down each message, and whether you can still leave the overlay.
4. Leave the overlay. If you cannot, quit the game in RPCS3 and start it again.
5. When the game is at its main menu, open Uplay again. It should be as before, with all units. Buy the same reward now.
6. Leave the overlay, wait for the main menu, and **open it a second time** without quitting the game. Look at the units
   and at the reward that you just bought.

**You should see:**

- In step 3 the first line, and in steps 5 and 6 a new token each time, with `player known: True`:

  ```
  ... INFO    overlay      BuyReward of a Uplay overlay with the token a1c16b7a was refused: no valid token of this player
  ... INFO    overlay      #2 testplayer1  the Uplay overlay got the token 41d9afaa
  ... INFO    overlay      a Uplay overlay with the token 41d9afaa got its menu, player known: True (with a Ubisoft account)
  ```

- The reward costs its 20 units once.

**If not:** send the step, what the screen showed, and the text of the last lines with `overlay`. If the purchase in step
3 went through, the overlay signed in again by itself: then there is a new line `got the token` before it. Send that too.

## Part 5: The code of an action

The game reports what a player did for the first time by a number from 1 to 4. **Which number is which action is a guess
of ours.** Our list says that `3` is "Déjà Vu", replay a memory.

**You need** a save in which no memory was ever replayed. If you are not sure, start a new game on another save, play
until the first memory can be replayed, and use that.

**Do:**

1. Start the game, and load that save. Wait a minute.
2. List what the game has reported so far, in all runs of this test:

   ```powershell
   Get-ChildItem ..\acb_live_test_4\runs -Directory | ForEach-Object { .venv\Scripts\python.exe -m acb logs --run $_.Name --event account.action_completed --config ..\acb_live_test_4\acb.toml }
   ```

   **If `Uplay action 3` is there already, this player cannot answer the question any more.** Send the numbers that are
   there and what you know of the save, and go on with part 6.
3. Replay one memory to its end. Do nothing else meanwhile. Write down the time on the clock.
4. Type the command of step 2 again.
5. Open Uplay, then Actions. Write down which one is marked as done, and the units.

**You should see** one new line from the time of step 3. The number after `action` is the answer:

```
... INFO    account      #7 testplayer1  completed Uplay action 3, which earned 30 units for the Ubisoft account 1
```

**If not:** another number is an answer too. Send it. If no line comes, look whether the game reported something that is
not new, and send the lines:

```powershell
.venv\Scripts\python.exe -m acb logs --event call.answered --config ..\acb_live_test_4\acb.toml | Select-String Action
```

## Part 6: The screens to sign in

**Nobody has seen anybody sign in with this server.** Two screens may come: one of the game itself, and the login screen
of the overlay. This also answers what part 2 of [live test 3](live-test-3.md#part-2-a-new-player) left open.

### Sign in to an account that is there

**Do:**

1. Quit the game. Sign your player out, with a new password. The command asks for it twice and shows nothing while you
   type. Take `invented3`:

   ```powershell
   .venv\Scripts\python.exe -m acb accounts set-password player01 --sign-out --config ..\acb_live_test_4\acb.toml
   ```

   It ends with `Signed out: 65536` and your name.
2. Start the game, and wait two minutes at its main menu. **Does a screen to sign in come by itself?** Write down when
   and what it shows. If it does, use it for the next steps.
3. If not, open Uplay. The login screen should come.
4. Type the e-mail address `player1@example.com` and a **wrong** password, `wrong1`. Write down the message.
5. Now type the right password, `invented3`. More than five tries within a minute are refused, also right ones: then wait
   a minute.
6. Write down what comes next: a welcome page and its text, the overlay's menu, or the game.
7. If you are not in the overlay, open it. Are the units, the rewards and the quote there again?

**You should see:**

```
... WARNING account      #2 testplayer1  could not sign in to a Ubisoft account
... INFO    account      #2 testplayer1  signed in to the Ubisoft account 1
```

The welcome page should say "Thanks for playing with us!". Both texts of this page are on the game's disc. Which one
comes when is from the program's code; with this server only simulated calls have shown it.

### Make a new account

**Do:**

1. Quit the game. Sign in to RPCN in RPCS3 as a second user, whose name was not used in this test.
2. Start the game. As before, wait two minutes for a screen of the game, and otherwise open Uplay.
3. Choose to make an account: the name `player02`, the address `player2@example.com` and the password `invented1`. Write
   down each screen.
4. **Read the welcome page.** It should speak of 10 Uplay Units: that is the other text from the disc.
5. Open Uplay. It should show 10 units, and in Units one entry.
6. Quit the game, and sign in to RPCN as your first user again.

**You should see:**

```
... INFO    account      #4 testplayer2  made the Ubisoft account 2 and is signed in to it; it starts with 10 Uplay units
```

### If you are stuck at a screen

1. Write down the screen, and copy `RPCS3.log`.
2. Quit the game, and stop the server with Ctrl-C.
3. Open the settings of the test, and change `sign_in_screen = true` to `false`:

   ```powershell
   notepad ..\acb_live_test_4\acb.toml
   ```

   The server then tells the game that everybody has an account, and the screen stays away, as
   seen in the overlay on 2026-12-25.
4. Start the server as in part 3, step 10, and then the game. A player without an account sees the overlay with 0 units
   then, and can buy nothing.

**Send:** which of the two screens came, each message, the last lines with `account` in the log, and whether the
overlay opened afterwards.

## At the end

1. Quit the game, wait two minutes and press Ctrl-C in the server's window. Press Ctrl-C in the log window too.
2. Put back what you changed in RPCS3: the user of RPCN, the renderer and the IP swap list.
3. If you want your old saves back: close RPCS3. In the folder from which you copied `savedata`, rename the present
   `savedata` to `savedata-test-4`. Copy your copy there, with the name `savedata`. What you played since the copy, in
   any game, is then only in `savedata-test-4`.
4. If you moved a title update away, close RPCS3 and move the folder `BLUS30537` back into `dev_hdd0\game`.
5. Keep the folder `acb_live_test_4` until we have looked at it together. Then delete it by hand in Explorer: it holds
   online IDs and password hashes.

Nothing else needs to be put back. Your own server starts as before, without `--config`.

## When something fails

These read the newest run, also while the server runs. For an earlier one add `--run` and the name of its folder in
`acb_live_test_4\runs`:

```powershell
.venv\Scripts\python.exe -m acb logs --level warning --config ..\acb_live_test_4\acb.toml
.venv\Scripts\python.exe -m acb logs --area overlay --config ..\acb_live_test_4\acb.toml
.venv\Scripts\python.exe -m acb logs --event web.request --config ..\acb_live_test_4\acb.toml
.venv\Scripts\python.exe -m acb logs --event call.no_handler --config ..\acb_live_test_4\acb.toml
```

The first shows everything that went wrong. The second has what the overlay did, the third every file and page that was
asked for, with 200 at the end if it was given. The fourth lists calls that the server does not know, and should print
nothing. **Send:** the part and the step, what the screen showed, the time on the clock, and the folder in `runs`.
[The log](../../docs/logging.md) explains every line.

## Results

Never write an online ID here: this file is shared.

| | |
|---|---|
| Date | 2026-12-26 |
| Commit (`git log -1 --oneline`) | 74bdce1 |
| RPCS3 version and renderer | 0.0.44-20783, Vulkan, version 1.0 of the game |
| Folders in `acb_live_test_4\runs`, by part | 1 to 3: `2026-12-26-19-35-39`. 4 and the new account: `2026-12-26-19-50-51`. Strict mode: `2026-12-26-20-06-22` |

| Part | What happened |
|---|---|
| Letters: right or broken, with the two settings on | |
| 1. Front page: panels, strip, units, button bar | Opened, with the pictures of all panels. 110 units: 100, and 10 that the game had earned at its sign-in with action 1, "Technical Difficulties" |
| 1. Actions, Rewards, Units | |
| 2. The purchase: message, units before and after, entry in Units | Bought, 110 before and 90 after |
| 2. The same reward again: can it be bought | |
| 2. Too few units: message, and could you go on | Refused: "Oops! The submitted information was either empty or invalid." |
| 2. The reward in the game: the outfit, and the sizes of `GetRewards` | The outfit is there. 4 bytes before, 161 after |
| 3. Quote, icon, names with an accent, date of birth, gender, ticks: saved | All saved. The date of birth is only shown. A last name with a line break at its end was refused, and saved without it. The icon Shaun White had an X in the strip at the top: we lacked its small picture. The original was added afterwards, and not looked at in the overlay yet |
| 3. The same after the restart | Yes |
| 3. New password: message. New address: message | Both refused, as they should be |
| 4. The open overlay after the restart: Rewards, Units, buying, leaving | Buying was refused, and nothing was taken |
| 4. Opened again, and a second time | The profile and 100 units were there. The robes were bought once, 80 units after it |
| 5. The numbers before, and the new one after the replay | |
| 6. Did the game show a screen of its own, and when | |
| 6. Signing in: wrong password, right password, what came next | On 2026-12-29 with version 1.05, in the folder of live test 2: signed in with the right password, and the overlay opened with the account. No wrong password was tried |
| 6. New account: screens, welcome page, units | Made with the real game, and signed in to at once. 10 units. The overlay opened with it |

Strict mode, beside the parts: with `ticket_trust = "enforce"` both players got in with valid tickets of RPCN, were bound
to their accounts, and opened the overlay without a password. Nobody without a valid ticket tried to get in.

What was not tried: part 5, and signing in with a wrong password.
