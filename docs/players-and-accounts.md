# Players and accounts: the owner's commands

How you look after the players of the Python server: see who they are, set a password, let a changed online ID
in, and give somebody extras, units or rewards. And how you [move from the Go server](#moving-from-the-go-server) to
it, with everything your players have. What was tried, and how, is [at the end](#what-was-shown).

Type the commands in a PowerShell window, in the folder of the repository. They use the database that
`acb.toml` names, as `serve` does; `--config FILE` takes other settings.

```
.venv\Scripts\python -m acb accounts list
.venv\Scripts\python -m acb accounts set-password testplayer1
.venv\Scripts\python -m acb accounts set-password testplayer1 --sign-out
.venv\Scripts\python -m acb accounts release testplayer1
.venv\Scripts\python -m acb grant privilege --list
.venv\Scripts\python -m acb grant privilege testplayer1 1000 1004
.venv\Scripts\python -m acb grant units testplayer1 50
.venv\Scripts\python -m acb grant reward --list
.venv\Scripts\python -m acb grant reward testplayer1 ACBREWARD02 ACBREWARD05
```

- **The server may run meanwhile,** and need not be restarted. If it is writing, a command waits for up to 10
  seconds.
- **All or nothing.** If anything is wrong, a command says so in one line that begins with `error:`, changes
  nothing and ends with exit status 1. If it was called in a wrong way, it shows how, with exit status 2.
- **None of these makes or updates the database.** If there is none yet, or it is of an older version of the
  server, start the server once.
- **What they print is private:** it has online IDs. E-mail addresses, passwords and the numbers of PSN accounts
  are never shown.

## Who is who

`accounts list` shows one line for each player:

```
PLAYER  NAME           BOUND TO         ACCOUNT
65536   "testplayer1"  RPCN             1  "testplayer1"
65537   "testplayer2"  issuer 90a1b2c3  2  locked  "testplayer2"
65538   "testplayer3"  not bound        none
```

| Column | What it is |
|---|---|
| `PLAYER` | The number of the player, which never changes |
| `NAME` | The online ID |
| `BOUND TO` | Who issued the ticket that proved the name: `RPCN`, or the number of a key of Sony's. See [Strict mode](authentication.md#strict-mode) |
| `ACCOUNT` | The number of the Ubisoft account that the player is signed in to, and its username. `locked`: it has no password, so nobody can sign in to it |

Accounts that no player is signed in to follow below.

**Two names can look the same**, such as one with a Cyrillic `а` in it, but their numbers differ. A character that
would not be seen is shown as its number, such as `\u{200b}`.

Wherever a command takes a player, give the name exactly as in the list, or the number. If what you give is the
name of one player and the number of another, the command names both and does nothing. Use the number for a name
that begins with `-`.

Experience, statistics and extras belong to the player. Units and rewards belong to the Ubisoft account, and
players who are signed in to the same one share them.

## A new password

```
.venv\Scripts\python -m acb accounts set-password testplayer1
```

`testplayer1` is here the username of the Ubisoft account. Its e-mail address or its number do as well. The command
first shows which account that is and who is signed in to it: if it is not the one you mean, press Ctrl+C.
Then it asks for the password twice, and shows nothing while you type. So it needs a console window: with its input from a
file or another program it stops. Never write the password behind the command, where it would stay in the
history of the window.

The rules are those of the game: at least one digit, something that is no digit, at most 16 characters, and not
the username in it. At a sign-in the server still takes an older password that is longer.
Type it: pasting with Ctrl+V does not work there, and a password with a character that cannot be seen is refused.

This also unlocks a locked account.

**By itself it signs nobody out.** Whoever is signed in to the account stays so, also after a restart of the server,
as the game asks for the password only at a sign-in. The command names them. If somebody else is among them:

```
.venv\Scripts\python -m acb accounts set-password testplayer1 --sign-out
```

This sets the password and signs **every** player out of the account, the rightful one too. They have to sign in again
with the new password.

- **It takes effect at once,** unlike `release`. Until a player signs in again, what they do in the game earns no
  units, and they have no rewards. The account keeps what it has.
- **They need the game's own sign-in screen.** On 2026-12-25 the Uplay overlay stopped at its login screen with this
  server when the player had no account. A new account was made with the real game on 2026-12-26. Signing in to one that
  is there has not been shown yet: [live test 4](../research/notes/live-test-4.md#part-6-the-screens-to-sign-in), part 6.
- With `sign_in_screen = false` under `[accounts]` in `acb.toml` the option is refused: the game would be told that
  everybody has an account, and never ask.

### In the Uplay overlay

Players can set a new password and another e-mail address there themselves, if `credential_edits = true` stands under
`[uplay]` in `acb.toml`. It is false by default, as the overlay does not ask for the old password: whoever is in the
game under a player's online ID could take over the account. A locked account cannot be changed there in any case. As
with `set-password`, a new password signs nobody out. The log has `overlay.credentials_changed`. That was shown with
simulated requests only; what the overlay sends is known from the page's code and the Go server's logs.

## A player changed their online ID

With `ticket_trust` at `enforce` they cannot get in under the new name, and the log has the warning
`player.psn_account_not_bound`: "player 65536 has it". Their PSN or RPCN account still belongs to the player with
the old name.

1. Look up the number from the warning in `accounts list`. Ask them whether that was their old name.
2. Release the **old** name, or its number:

   ```
   .venv\Scripts\python -m acb accounts release testplayer1
   ```

3. They start the game again. Their first registration binds the new name, which `accounts list` then shows.

To the server the new name is a new player: experience, statistics and extras stay with the old one, and no command
moves them. If the game opens its screen to sign in, they can sign in to their Ubisoft account, and have
its units and rewards again.

The old name is not bound now. Whoever comes with a valid ticket for it gets what is stored under it.

## Somebody else with the same name came first

RPCN and Sony's network each have their own names, so two people can have the same one. The first with a valid ticket
is bound. If the player already had something here, the log has the warning `player.known_player_bound`. Ask the
player you know whether that was them. If it was not, they now get `player.psn_account_differs`, and with
`enforce` they cannot get in.

1. Compare the network of your player with `BOUND TO` in `accounts list`.
2. Stop the server, so that the other one is no longer online.
3. Release the name:

   ```
   .venv\Scripts\python -m acb accounts release testplayer1
   ```

4. If the other one came from Sony's network, move the file `<issuer>.pem` out of `psn_keys`, in the folder of
   `server.data`, for now. Then nobody from there can be bound. For RPCN there is no such way: your player has
   to be faster.
5. Start the server, and have your player start the game at once.
6. `accounts list` now has to show the right network. Put the key back and restart the server.

What the other one did as this player stays. They could also see the e-mail address of the Ubisoft account
in the game.

The warning `player.known_player_bound` does not come for a player who had only a Ubisoft account and was signed out
of it: nothing is stored under the name any more.

**After a release without a restart** whoever is online keeps playing until the game registers again, and that can
bind the same account again. That is why step 2 is there.

## Extras, units and rewards

**Extras** (`grant privilege`) go by number, and `--list` shows them. What is known about them is in
[services.md](services.md#privileges-0x23). To give some to everybody who makes a Ubisoft account, use
`granted_privileges` in `acb.toml`.

**Units** (`grant units`) go to the Ubisoft account that the player is signed in to. A number below 0 takes some away:

```
.venv\Scripts\python -m acb grant units testplayer1 -20
```

One command gives or takes up to 1,000,000. If you take more than there are, the account shows 0, and what is
missing is taken from the units that it gets next. The command says how many that are.

**Rewards** (`grant reward`) go by code, to the Ubisoft account too, and cost it nothing. `--list` shows the catalog,
`uplay/catalog.json` in the folder of `server.assets`, with the price in units.

For units and rewards the player must have made a Ubisoft account in the game, or signed in to one. The game asks for
extras and rewards when it starts, so a player who is in the game has to start it again. No command takes an extra or
a reward back.

## Moving from the Go server

`import-go` makes the new database, `data\acb.sqlite`, from the one of the Go server. Players keep their numbers,
experience, statistics, extras, scores and PSN bindings, and accounts keep their units and rewards. **Passwords
cannot be taken over.** The old database is only copied, never opened and never changed.

1. Stop the Go server, and the Uplay server if you run it, with Ctrl+C in its window. The Python server must not run
   either.
2. Import:

   ```
   .venv\Scripts\python -m acb import-go runtime\data\acbserver.sqlite
   ```

   It shows how many rows of each table were read and written. If the last line does not say `All of it is in`,
   nothing was imported: see [below](#if-the-import-stops).
3. See whether the server can start:

   ```
   .venv\Scripts\python -m acb check
   ```

4. Start it:

   ```
   .venv\Scripts\python -m acb serve
   ```

5. In another window, set a password for each account that the import listed, by its number:

   ```
   .venv\Scripts\python -m acb accounts set-password 1
   ```

   Until then the account is locked, and nobody can sign in to it. **Whoever was signed in to it stays so** and can
   play on, with its units and rewards, so there is no hurry. Tell the players their new passwords.

Keep the old database. What is played on the Go server after the import does not reach the new one.

**Before you set `ticket_trust` to `enforce`:** the Go server did not check whose ticket it was, so somebody else could
have been recorded as the owner of a name. If a player you know gets `player.psn_account_differs`, end the
binding with `accounts release`. A player who had no PSN account in the old database is bound by the first valid ticket,
and the log then has the warning `player.known_player_bound`. So that it also comes for a player who only has the
experience that everybody started with, the import sets the time of that figure one second later.

### If the import stops

It says why in one line. Then there is no new database, and you can try again.

| It says | What to do |
|---|---|
| `acb.sqlite is there already` | The Python server has run before. If nobody needs what is in that file, stop the server and move the file away |
| a file such as `acb.sqlite-wal` is there without `acb.sqlite` | It belongs to a database that was moved away. Move it to that database |
| `changed while it was copied` | The Go server or the Uplay server still runs. Stop it |
| `The old server may still run` | Windows did not let the import read the old file, mostly because the Go server or the Uplay server is writing to it. Stop both, and import again. If neither runs, another program has the file open, or you may not read it |
| `Start the old server once` | The file is from before there were Ubisoft accounts. Start the Go server, stop it, and import again. Once it is removed from the repository, it is in the tag `go-final` |
| `uplay_wallet`: `The account had other units already` | The player's units from before there were accounts. The old server never added them to this account, so its own balance did not contain them either. If the player used another account before, that one can have them already. [Change a copy](#change-a-copy), and give them after the import if they are nowhere |
| `uplay_wallet`, `uplay_rewards` or `uplay_actions`: `The player is signed in to no Ubisoft account` | What the player had before there were accounts. The old server showed none of it to a player without an account either. [Change a copy](#change-a-copy) |
| `progression`: `The statistics have less experience` | A figure from a very old version. The old server did not use it any more: what the player saw there is in the statistics, and is taken over. [Change a copy](#change-a-copy) |
| `is not a text in UTF-8` | A game sent a text that cannot be read, such as in a registration, and nobody can say what it was. For a row of `ubi_accounts` replace it in [a copy](#change-a-copy). For any other table keep the file, and ask, with the message |
| two players `have the same PSN account` | Mostly somebody who changed their online ID. Decide which of the two keeps the binding, and [change a copy](#change-a-copy) |
| two accounts `have the same username` or `e-mail address` | The new server takes two spellings for one, such as those that differ in the width of the letters. Rename one in [a copy](#change-a-copy) |
| anything else | The file is damaged, or holds something that the Go server does not write. Nothing is lost: keep the file, and ask |

After an import that was ended by force, a folder `import-go-...` can be left in `data`, and one in the folder
of temporary files (`%TEMP%`). Both hold private data. Delete them.

### Change a copy

Never change the old database itself. With the Go server stopped, copy it into the new folder `data\old-copy`,
together with the files that belong to it, such as `acbserver.sqlite-wal`. The first command removes the copy of an
earlier try, and does nothing if there is none:

```
if (Test-Path data\old-copy) { Remove-Item data\old-copy -Recurse }
New-Item -ItemType Directory data\old-copy
Copy-Item runtime\data\acbserver.sqlite, runtime\data\acbserver.sqlite-* data\old-copy
```

**Always run all three, and stop if one of them reports an error.** An old `acbserver.sqlite-wal` beside a newer
database brings old data back, and the import cannot notice it.

Then run the commands that fit, with the number that the import named in the place of the one here. Each changes only
the copy.

**A PSN account that two players have.** This ends the binding of player 65541:

```
.venv\Scripts\python -c "import sqlite3; c = sqlite3.connect('data/old-copy/acbserver.sqlite'); c.execute('UPDATE accounts SET np_account = NULL WHERE principal = 65541'); c.commit(); c.close()"
```

**Two accounts with one username.** This renames account 2. For an e-mail address write `email` in the place of
`username`:

```
.venv\Scripts\python -c "import sqlite3; c = sqlite3.connect('data/old-copy/acbserver.sqlite'); c.execute('UPDATE ubi_accounts SET username = ? WHERE id = 2', ['testplayer2b']); c.commit(); c.close()"
```

**A wallet that is in no ledger.** First note the player and the units that the import named. This empties the wallet
of player 65537:

```
.venv\Scripts\python -c "import sqlite3; c = sqlite3.connect('data/old-copy/acbserver.sqlite'); c.execute('UPDATE uplay_wallet SET tokens = 0 WHERE principal = 65537'); c.commit(); c.close()"
```

If the player is to have the units after all, give them after the import, but not if an account that the player used
before has them already. The player needs a Ubisoft account for that:

```
.venv\Scripts\python -m acb grant units testplayer2 50
```

**Rewards and actions of a player without an account.** The import names all of the player's in the table, or the first
ten and how many there are. Note them. Each command removes one, which it names in full: here a reward of player 65538
with its platform, and an action:

```
.venv\Scripts\python -c "import sqlite3; c = sqlite3.connect('data/old-copy/acbserver.sqlite'); c.execute('DELETE FROM uplay_rewards WHERE principal = ? AND code = ? AND platform_code = ?', [65538, 'ACBREWARD02', 'PS3']); c.commit(); c.close()"
.venv\Scripts\python -c "import sqlite3; c = sqlite3.connect('data/old-copy/acbserver.sqlite'); c.execute('DELETE FROM uplay_actions WHERE principal = ? AND code = ?', [65538, 'ACBACTION01']); c.commit(); c.close()"
```

When the player has an account on the new server, `grant reward` gives a reward. An action earns its units when the
player completes it again.

**Experience that is not in the statistics.** This removes the old figure of player 65536:

```
.venv\Scripts\python -c "import sqlite3; c = sqlite3.connect('data/old-copy/acbserver.sqlite'); c.execute('DELETE FROM progression WHERE principal = 65536'); c.commit(); c.close()"
```

**A text of an account that is not UTF-8.** The import names the row of `ubi_accounts` and the column. This empties the
column `country_code` of account 2:

```
.venv\Scripts\python -c "import sqlite3; c = sqlite3.connect('data/old-copy/acbserver.sqlite'); c.execute('UPDATE ubi_accounts SET country_code = ? WHERE id = 2', ['']); c.commit(); c.close()"
```

Do not empty a username or an e-mail address, but write another one, as above.

Then import the copy. If it stops again, for another row, change the same copy again:

```
.venv\Scripts\python -m acb import-go data\old-copy\acbserver.sqlite
```

When all of it is in, delete the folder `old-copy` by hand, in Explorer, as it holds e-mail addresses and password
hashes. Look twice at what you delete: the new database, `acb.sqlite`, and the folder `psn_keys` are beside it in
`data`.

### The tools of the Go server

`tools/grant.py` is for the old database only, and must not be used on `acb.sqlite`. The commands above are not for the
old one.

## What was shown

Every command here was run as written against a database with invented players, `set-password` in a console window of
its own. That a running server sees a grant and a sign-out, and a new name gets in after a release, was shown with simulated
players. **None of it was tried with the real game** and this server. With the Go server, the armor (1004) and the
rewards appeared in the game after they were granted ([uplay.md](uplay.md)).

The move from the Go server was run as written, step by step, on an invented old database, with a simulated player who
then signed in and found what was theirs. So was every command for a copy, on a file that
stops the import in each of those ways. The Go server itself was not started for it.
