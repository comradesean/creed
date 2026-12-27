# The commands

Everything the server and its tools can do starts with `python -m acb`. Type the commands in a PowerShell window in the
folder of the server, as [Running the server](running.md#where-to-type-the-commands) explains. Each command says more
about itself with `--help`, such as `.venv\Scripts\python -m acb logs --help`.

## Run the server

```
.venv\Scripts\python -m acb check      # says what would stop the server from starting
.venv\Scripts\python -m acb serve      # runs the server until Ctrl-C
.venv\Scripts\python -m acb status     # says whether the server runs, how many are on and what went wrong; also --follow
.venv\Scripts\python -m acb logs       # shows the log of the newest run; --follow goes on with new events
```

[Running the server](running.md) is the guide to the first three, and [The log](logging.md) to the last.

`logs` can look for a player, a connection, a session, an event or a level, such as
`logs --player testplayer1 --level warning`. The log holds online IDs and network addresses, so do not share it. The
traffic recording, `traffic.acbcap`, also holds tickets, keys and passwords. It is only made with `traffic_log = true`.

## Players and accounts

```
.venv\Scripts\python -m acb accounts list   # shows the players and their Ubisoft accounts
.venv\Scripts\python -m acb grant privilege --list   # shows the extras that a player can be given
.venv\Scripts\python -m acb import-go FILE   # makes the database from the Go server's, runtime\data\acbserver.sqlite
```

`accounts` also sets a new password and lets a player with a changed online ID in, and `grant` gives extras, Uplay units
and rewards. Both work while the server runs. `import-go` moves everybody over from the Go server.
[Players and accounts](players-and-accounts.md) is the guide.

## The Uplay overlay

```
.venv\Scripts\python -m acb overlay build   # makes the files that the Uplay overlay downloads
.venv\Scripts\python -m acb overlay list FILE   # shows what is in the overlay's package, Main.pkz.cpf; also extract and verify
```

[The files of the Uplay overlay](uplay-package.md) is the guide.

## Simulated players

These try the server without the game. They do not show that the game itself works.

```
.venv\Scripts\python -m acb simulate   # takes a simulated player to the menu, losing 20 % of datagrams
.venv\Scripts\python -m acb simulate --players 2   # two simulated players share a match, a third looks on
.venv\Scripts\python -m acb simulate --game both   # players of 1.0 and 1.05 on one server; --game 1.05 for 1.05 alone
.venv\Scripts\python -m acb simulate --overlay   # a simulated Uplay overlay buys a reward, and the game is told
```

At 20 % loss a `simulate` run fails by chance about once in 1,300 runs, and with `--players 2`, where three players sign
in, about once in 550, both measured with version 1.0. On a server given by `--server`, nobody else with the same version
may have a public match of mode 4 meanwhile, or of any mode if `cross_mode_matchmaking` is on.

## Research

Put the name of your file in the place of the word in capitals:

```
.venv\Scripts\python -m acb decode RECORDING   # lists the calls in a recording of the traffic
.venv\Scripts\python -m acb psn-key RECORDING RECORDING   # finds the key that checks the tickets of real PS3s
.venv\Scripts\python -m acb docs   # writes the reference of all calls anew from the classes
```

[Recording the traffic](capture.md) tells how to make a recording, and [Finding the key for this
game](authentication.md#finding-the-key-for-this-game) what `psn-key` is for.
