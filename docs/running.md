# Running the server

For the owner of the Python server, on Windows: set it up, start and stop it, see how it is doing, keep a copy of what
your players have, and update it. You need not know how to program. What was tried, and what nobody could try yet, is
[at the end](#what-was-shown).

The server is not finished. [The comparison with the old server](../research/notes/go-parity.md) says what works
better, what works differently and what is missing. It was not tried yet on Linux or in Docker.

| I want to | Go to |
|---|---|
| set the server up | [Before the first start](#before-the-first-start) |
| let players in from outside | [Open the ports](#open-the-ports) |
| start or stop it | [Start](#start), [Stop](#stop) |
| know whether all is well | [See how it is doing](#see-how-it-is-doing) |
| keep strangers from using the names of my players | [Let only real players in](#let-only-real-players-in) |
| keep a copy, or go back to one | [Back up](#back-up) |
| get a newer server | [Update](#update) |
| set a password or give somebody extras | [Players and accounts](players-and-accounts.md) |

## Where to type the commands

All commands go into a **PowerShell** window, a window in which you type what Windows should do, and they need the
**folder of the server**, the one with `README.md` and `acb.example.toml` in it.

1. Open that folder in the Explorer.
2. Click into the address line at the top, type `powershell` and press Enter.

A window opens, and the line in it ends with the name of the folder and `>`. Type or paste a command there and press
Enter.

- **`The module '.venv' could not be loaded`** means that the window is in another folder. Do 1 and 2 again. If the
  folder is right, the server is not installed yet: see "The Python package" in the
  [README](../README.md#the-python-package).
- **Some texts of the server name a command that begins with `python -m acb`.** Always type
  `.venv\Scripts\python -m acb` instead. Without `.venv\Scripts\` you get `No module named acb`.

## Before the first start

The settings are in a text file, `acb.toml`. Without it, the server works for a game on this same PC only.

1. See whether there is one already:

   ```powershell
   Test-Path acb.toml
   ```

   If it says `True`, go on with step 3. Step 2 would replace your settings.
2. Make it from the example. This prints nothing:

   ```powershell
   Copy-Item acb.example.toml acb.toml
   ```

3. Find the address of this PC, the number under which others reach it:

   ```powershell
   ipconfig
   ```

   Note the number behind `IPv4 Address`. Here it is `192.168.1.10`, which is only an example. If there are several,
   take the one of the part that also has a `Default Gateway`.
4. Decide which address the players need:
   - **All play in your home network:** the address from step 3.
   - **Players come over the internet:** the public address of your line, which your router shows on its page about
     the internet connection. The server takes only a number here, and no name such as `myserver.example`.
5. Open the settings:

   ```powershell
   notepad acb.toml
   ```

6. Find the line `address = "127.0.0.1"` below `[server]`, and put your address between the quotation marks:

   ```toml
   address = "192.168.1.10"
   ```

   **This is the one setting that you must make.** With `127.0.0.1` only this PC can connect.
7. Save the file with Ctrl+S.
8. Let the server check it:

   ```powershell
   .venv\Scripts\python -m acb check
   ```

   All is well if the last line is `the server can start`. Lines that begin with `note:` are only for you to know. One
   that begins with `error:` has to be mended first:

   | It says | What to do |
   |---|---|
   | `Illegal character '\n' (at line 8, column 24)` | A quotation mark is missing in that line. Your numbers can differ |
   | `Expected newline or end of document after a statement` | The quotation marks around the address are missing |
   | `server.address must be an IPv4 address` | Only a number such as `192.168.1.10` will do, and no name |
   | `UDP port 21030 is in use or reserved`, or the same for 21031 | The server runs already, or the old one does. Stop it |
   | `HTTP port 80 is in use` | The same. If no server runs, another program on this PC has the port, often another web server. Stop that one: the game always asks on port 80 |

9. Tell each console where your server is: [Bootstrap](bootstrap.md#redirecting-under-rpcs3) has the setting of RPCS3.
   A PS3 has no such setting. Its DNS server, the one that turns names into addresses, has to give your address for
   `onlineconfigservice.ubi.com`.

`acb.example.toml` describes all other settings. For a server on the internet, look at these:

| Setting | Why |
|---|---|
| `ticket_trust` | Who may come in under which name. See [below](#let-only-real-players-in) |
| `peer_port_remap` | `true` if your players use RPCS3, `false` for real consoles |
| `traffic_log` | Leave it at `false`. Its file holds passwords |
| `credential_edits` | Leave it at `false`, at least until `ticket_trust` is `enforce` |

The server reads its settings only at the start. So after each change save the file, [stop](#stop) the server, do
step 8 again, and [start](#start) it. While it runs, step 8 says that its ports are in use.

**With a public address,** know this too:

- Many lines get a new public address from time to time. Then `address` has to be changed, and so does what the
  consoles have.
- Consoles in your own home then use the public address as well. Some routers do not let that through. Look for "NAT
  loopback" in the manual of yours.
- If the address that your router shows is not the one that a website for this tells you, your provider shares one
  address among several customers. Then nobody can reach you from outside. Ask the provider for an address of your
  own.

## Open the ports

A port is a numbered door of a PC. The server has three, and all three are needed:

| Port | Kind | What for |
|---|---|---|
| 80 | TCP | The first question of the game, and the Uplay overlay |
| 21030 | UDP | Signing in |
| 21031 | UDP | Everything else |

**Open only these.** For players in your home network the Windows firewall is enough. For the internet you need the
router too.

### In the Windows firewall

The firewall is the part of Windows that turns away what comes from outside. At the first start Windows may ask
whether Python may communicate in networks. If you allow it there, you can leave this part out. **If you once chose
Cancel there,** Windows has rules that block Python, and they win over the ones below. Delete them first, in the list
of step 2: they are called `python` or `python.exe` and have a red sign.

**By hand:**

1. Press the Windows key, type `wf.msc` and press Enter. "Windows Defender Firewall with Advanced Security" opens.
2. Click **Inbound Rules** on the left.
3. Click **New Rule...** on the right.
4. Choose **Port**, then **Next**.
5. Choose **UDP**, and type `21030, 21031` at **Specific local ports**. Then **Next**.
6. Choose **Allow the connection**, then **Next**.
7. Leave all three networks ticked, then **Next**.
8. Give it the name `ACB server UDP`, then **Finish**.
9. Do 3 to 8 again with **TCP**, port `80` and the name `ACB server TCP`.

**Or with commands,** which do the same. They need a PowerShell window with the rights of an administrator:
right-click the Start button and choose **Terminal (Admin)** or **Windows PowerShell (Admin)**.

```powershell
New-NetFirewallRule -DisplayName "ACB server UDP" -Direction Inbound -Action Allow -Protocol UDP -LocalPort 21030,21031
New-NetFirewallRule -DisplayName "ACB server TCP" -Direction Inbound -Action Allow -Protocol TCP -LocalPort 80
```

To close the ports again, delete both rules in the list, or:

```powershell
Remove-NetFirewallRule -DisplayName "ACB server UDP"
Remove-NetFirewallRule -DisplayName "ACB server TCP"
```

### In the router

Only for players from the internet. Each router looks different, so the manual of yours has the exact way. The page is
mostly called "port forwarding", "port sharing" or "virtual server".

1. Open the page of the router in a browser. Its address is mostly the `Default Gateway` that `ipconfig` shows.
2. Have the router always give this PC the same address. That is mostly called "DHCP reservation" or "static lease".
3. Forward UDP 21030 to this PC, `192.168.1.10` in our example, port 21030.
4. Forward UDP 21031 to port 21031 of this PC.
5. Forward TCP 80 to port 80 of this PC.

This is the address from `ipconfig`, also if `address` in `acb.toml` is the public one.

### See whether it works

With the server [started](#start):

1. On another device, open `http://192.168.1.10/` in a browser, with the address from your `acb.toml`. For the
   internet use a phone with Wi-Fi turned off.
2. The browser shows an empty page or says that the page was not found, 404. **That is right:** the server has no page
   there, but it answered.
3. The window of the server shows a line that ends with `GET /: 404`.

If the line does not come, the request never reached the server. In your home network, look at the firewall and at
`address`. If it works there and not from outside, look at the router. This tells nothing about the two UDP ports.
Only a game shows those: if it leaves a line of `web` and then none of `connection`, one of them is closed.

## Start

```powershell
.venv\Scripts\python -m acb serve
```

After some seconds a line like this comes, in one piece:

```
01:30:35.273 INFO    server       server started: login on UDP 21030, secure server on UDP 21031, HTTP on 80; listening on 0.0.0.0, the game is told 192.168.1.10; logs in runs\2026-12-26-01-30-34; 0 players in data\acb.sqlite
```

See that the address behind `the game is told` is yours. **Leave this window open:** the server runs in it. For all
other commands open a second one.

- **`the server did not start`**, and then `error:` with the reason, as in the [table above](#before-the-first-start).
- **`the Uplay overlay lacks 17 of its files`** is a warning and does not stop the game. The overlay is the Uplay page
  inside the game. [The files of the Uplay overlay](uplay-package.md) tells how to make them.
- **The server does not start by itself** after Windows was restarted, such as for an update. Start it again.
- **The PC must not go to sleep.** You find that in the Windows settings under System, Power.

## Stop

Whoever is playing online is cut off. [`status`](#see-how-it-is-doing) tells how many are on.

1. Click into the window of the server.
2. Press Ctrl+C.
3. Wait for the last line, which ends with `server stopped`. It takes a moment only.

Do not just close the window: the server is then ended in the middle of its work. If it happened, start it and stop it
again as it should be. In our trial nothing was lost.

## See how it is doing

In a second window:

```powershell
.venv\Scripts\python -m acb status
```

The first line says most:

| It says | What it means |
|---|---|
| `The server has been running since ...` | All is well |
| `The server was stopped at ...` | It does not run. If nobody stopped it, the command below that line shows why |
| `The server does not answer: its last numbers are from ...` | It was ended without a stop, it hangs, or the disk is full. Look at its window. If it is gone, start the server |
| `error: there is no run with live numbers in runs` | It has never run here |

If the server was just ended by force, it can take 20 seconds until `status` knows.

Then come the players, the speed and the counts:

```
Players
  Online now                1 player
  In a match or a lobby     0 players, in 0 sessions
```

To keep it open and see it anew every 5 seconds:

```powershell
.venv\Scripts\python -m acb status --follow
```

Ctrl+C ends it. That ends only this view, and not the server. Make the window larger if parts are missing. [The live
numbers](logging.md#the-live-numbers) explains each number.

### When a number under "What went wrong" is not 0

**The left column is the last minute, and the right one is everything since the start.** The right one never goes
down, so a small number there is no reason to worry. Look closer if the left one keeps coming back, or if the right
one grows each time you look.

1. See what it was:

   ```powershell
   .venv\Scripts\python -m acb logs --level warning
   ```

   It shows all warnings and errors since the start, the newest last. If it shows nothing more than a line about a
   server that did not start, use the command at the end of `status`, with `.venv\Scripts\` in front of it. It has the
   name of the right run in it.
2. Look here:

| The line | What to do |
|---|---|
| Calls refused, such as a wrong password | Some are normal. Many from one address: somebody is trying things out, and the server turned them away |
| Calls failed by an error in the server | See whether the disk is full. If not, stop the server, [back up](#back-up), and start it. If it comes again, keep the folder of the run in `runs` and ask whoever looks after the program |
| Warnings | One after each start is normal while the overlay lacks its files. Those of players are mostly about their PSN tickets, see [below](#let-only-real-players-in) |
| Errors | As with failed calls. `logs --level error` shows only these |
| Web requests failed by the server | As with failed calls |
| Packets dropped, as too many came | The game sends them again, so some do no harm. `logs --event port` shows from which address. If players have trouble meanwhile, see [what no limit can prevent](#what-no-limit-can-prevent) |
| Turned away, as the server was busy | `logs --event web.too_many --event call.no_room` shows whether it was the web port or the checking of passwords. It passes by itself |
| Events missing in the log | See whether the disk is full, and whether the server's window is stuck: [When a window is stuck](logging.md#when-a-window-is-stuck) |

Every `logs` in the table has `.venv\Scripts\python -m acb` in front. If a command shows nothing at all, there was no
such event.

### The log

The log is what the server writes down about its work. To see that of the newest start, or go on with what comes, or
only what is about one player:

```powershell
.venv\Scripts\python -m acb logs
.venv\Scripts\python -m acb logs --follow
.venv\Scripts\python -m acb logs --player testplayer1
```

Ctrl+C ends the second one. [The log](logging.md) has all the rest. **It holds names and addresses of your players:
never post it.**

## Let only real players in

The game sends no password when it signs in. What proves a name is the **PSN ticket**, a signed note from the
PlayStation Network, or from RPCN if the player uses RPCS3. `ticket_trust` in `acb.toml` says what the server does
with it:

| Value | Who gets in |
|---|---|
| `off`, as at first | Everybody, under any name. **A stranger can write under the name of your player,** such as over the statistics |
| `log` | The same, but the log tells what would be refused, and the server notes which PSN account belongs to which player |
| `enforce` | Only who proves the name |

[Strict mode](authentication.md#strict-mode) has the details. **For a server on the internet the goal is `enforce`.**
Do not set it at once, or players you know may be locked out.

**It is only for players of RPCN so far.** Those with a real PlayStation are all refused until the server has [Sony's
key for this game](authentication.md#finding-the-key-for-this-game), which we do not have yet.

1. Set `ticket_trust = "log"` in `acb.toml`, and stop and start the server.
2. Let it run for some days, until all players you know have been online.
3. See who has the wrong account:

   ```powershell
   .venv\Scripts\python -m acb logs --event player.psn_account_differs
   ```

   It shows only the newest start of the server, and nothing if there was no such case. The names of older ones are
   those of the folders in `runs`:

   ```powershell
   Get-ChildItem runs
   .venv\Scripts\python -m acb logs --event player.psn_account_differs --run 2026-12-26-01-31-47
   ```

   A line of it looks so:

   ```
   01:31:49.995 WARNING player       #6 testplayer1  the PSN ticket is valid, but of another account than the player is bound to. What to do: "Strict mode" in docs/authentication.md
   ```

   After a move from the old server this can well be your own player. The old one stored whichever account came last
   under a name, and the import takes that over.
4. Ask each of these players whether they were online then. If it was somebody else, release nothing, and read
   [Somebody else with the same name](players-and-accounts.md#somebody-else-with-the-same-name-came-first).
5. If it was your player, take the wrong account away:

   ```powershell
   .venv\Scripts\python -m acb accounts release testplayer1
   ```

   It says `is no longer bound to its PSN account`. Have the player start the game soon: the next valid ticket for the
   name gets it.
6. See whether all players you know have something other than `not bound` in the column `BOUND TO`:

   ```powershell
   .venv\Scripts\python -m acb accounts list
   ```

   Who is still `not bound` can come later. But the first one with a valid ticket for that name gets what is stored
   under it.
7. Set `ticket_trust = "enforce"`, and stop and start the server.

If a player you know cannot get in after that, `logs --player testplayer1 --level warning` says why. To let everybody
in again meanwhile, go back to `log`. If **all** are refused, look at the clock of this PC first: it must not be wrong
by 15 minutes.

## Back up

All that your players have is in the folder `data`. A copy of it is a backup. **Stop the server first:** a copy made
while it writes can be useless.

1. [Stop](#stop) the server.
2. Make a folder for the copies, beside the one of the server. If it is there already, this does no harm:

   ```powershell
   New-Item -ItemType Directory -Force ..\acb-backups
   ```

3. Copy `data` into it, under the date and the time:

   ```powershell
   Copy-Item data "..\acb-backups\$(Get-Date -Format yyyy-MM-dd-HHmm)" -Recurse
   ```

   Always copy the whole folder, and not only the file `acb.sqlite`: others beside it can belong to it.
4. Copy the settings too. This replaces the copy from last time:

   ```powershell
   Copy-Item acb.toml ..\acb-backups\acb.toml
   ```

5. Look at the result:

   ```powershell
   Get-ChildItem ..\acb-backups
   ```

   There is a folder with a name such as `2026-12-26-0133`.
6. [Start](#start) the server.

The copies are private like `data` itself. Keep one on another disk as well: a broken disk takes both otherwise.

If `acb.toml` names another folder at `data`, take that one instead.

### Go back to a backup

All that was earned since then is gone for the players.

1. [Stop](#stop) the server.
2. Move the present folder away. Do not delete it:

   ```powershell
   Move-Item data "..\acb-backups\replaced-$(Get-Date -Format yyyy-MM-dd-HHmm)"
   ```

3. Put the copy in its place, with the name of yours:

   ```powershell
   Copy-Item ..\acb-backups\2026-12-26-0133 data -Recurse
   ```

4. See whether your players are there:

   ```powershell
   .venv\Scripts\python -m acb accounts list
   ```

5. [Start](#start) the server.

## Update

**Never leave the backup out.** A new server may change the database, the file with all players, at its first start.
The older server then refuses that file, and only the copy helps you back.

1. [Stop](#stop) the server.
2. [Back up](#back-up), steps 2 to 5.
3. Note the number of the present version, such as `540a90e`:

   ```powershell
   git log -1 --format=%h
   ```

4. Get the new one:

   ```powershell
   git pull
   ```

   - **`Already up to date.`** There is nothing new. Start the server again.
   - **`There is no tracking information for the current branch`:** this folder does not know where new versions come
     from. Whoever gives you the new version has to put it in. Then go on with step 5.
   - **`Your local changes to the following files would be overwritten`:** you changed a file that the new version
     changes too, such as `news.json`. Nothing was updated. Copy the file that it names to another place, type
     `git checkout` and its name, such as `git checkout runtime/assets/news.json`, and do step 4 again. Then put
     your change back in by hand.
5. Install it. This needs the internet:

   ```powershell
   .venv\Scripts\python -m pip install -e .
   ```

   Near the end it says `Successfully installed acb-server`. A `notice` about a new version of pip does not matter.
6. Check:

   ```powershell
   .venv\Scripts\python -m acb check
   ```

   `unknown setting` means that a setting has another name now, or is gone. `acb.example.toml` has the present ones.
7. [Start](#start) the server.

### Go back to the version before

1. [Stop](#stop) the server.
2. Take the number that you noted:

   ```powershell
   git checkout 540a90e
   ```

   It says a lot about a `detached HEAD`. What counts is the last line, `HEAD is now at 540a90e`.
3. Do steps 5 and 6 of the update.
4. If it says `it was made by a newer server`, [go back to the backup](#go-back-to-a-backup) from before the update.
5. [Start](#start) the server.

Before the next update type `git switch -`, which leads back to the newest version that you had.

## What no limit can prevent

The server limits what one address can do, so that one player or one stranger does not stop it for all. This remains:

**Against somebody who means harm**

- **Senders can be forged.** With UDP anybody can write another address on a packet. Who does that with the address of
  your player uses up what the server allows that address, and the player is slowed down or drops out.
- **A flood can fill your line** before anything reaches the server. No setting helps against this or the one before.
  Only your provider can filter it: call them.
- **Invented names can take all places** on UDP port 21031. It takes 256 names, which one address can make in about
  half a day, and many addresses faster. Who is in stays in, but nobody new gets in while it goes on.
- **Who knows the name of a player can push that one out,** by signing in under it and flooding the port. All others
  stay in.
- **Eight addresses with slow downloads** can hold all places on the web port, for up to 5 minutes at a time.
  Meanwhile nobody can start to play online, and the overlay does not load. Who is in plays on.
- **Two addresses can fill the line for the checking of passwords.** Others are then refused when they sign in to
  their Ubisoft account or make one, and have to try again. The game goes on.
- **There is no limit for all players and accounts together,** only for each address. So the database can grow slowly.
  `status` shows both numbers at `Known to the server`.
- **As long as `ticket_trust` is not `enforce`,** a stranger can write under the name of a player. See
  [above](#let-only-real-players-in).

**Without any harm meant**

- **More than 20 new players in an hour behind one address have to wait,** such as at a LAN party, where all share the
  address of one router. Who was here before always gets in. The log has `player.too_many_new`.

## What was shown

- **Tried on 2026-12-26, on one Windows 11 PC:** the commands of the server, of the backup and of the update, with a
  server on other ports that only that PC could reach, and simulated players with invented tickets. In the example of
  a start only the ports and `0.0.0.0` were put in afterwards. Closing the window was tried once, with nobody online.
- **Only read in the program or measured in its tests:** what is under "What no limit can prevent".
- **Tried by nobody yet:** the clicks in the Explorer and in Notepad, the router, the rules of the Windows firewall
  and the way to them, players from the internet, a browser on another device, a PS3, and `enforce` with the real
  game. What is said about providers and routers is general knowledge.
