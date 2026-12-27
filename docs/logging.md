# The log

What the Python server says about itself. Every line is an event with a name and its details as
data.

A running server writes each event to two outputs:

- **The console**, one short line for each event:
  `17:23:01.722 INFO    connection   #4 testplayer1  port 15 connected, identified by its ticket`.
  `#4` is the number of the connection. After it comes the first that is known of the player's name,
  the principal and the address.
- **The file** `events.jsonl` in the folder of the run, `runs/<start>/`, one line of JSON for each
  event. It has everything that is known.

Beside it, `status.json` has [the live numbers](#the-live-numbers) of the run.

The log holds online IDs and addresses, so it is private. Tickets, keys, passwords, tokens and codes
are never in it, at any level, and neither is what a player types to make a Ubisoft account or to sign
in to one. Of a call that can carry any of these, only the size is logged.

## Looking into it

From the repository folder, also while the server runs:

```
.venv\Scripts\python -m acb logs                                 # the server that runs, or the newest run
.venv\Scripts\python -m acb logs --follow                        # and new events as they come, until Ctrl-C
.venv\Scripts\python -m acb logs --player testplayer1 --level warning
.venv\Scripts\python -m acb logs --run 2026-12-24-17-22-58 --session 1
```

| Option | Shows |
|---|---|
| `--run NAME` | Another run. `NAME` is that of its folder in `runs`, not a path |
| `--player NAME` | The events that name this player: a name, in capitals or not, or a principal |
| `--connection N` | The events of this connection |
| `--session N` | The events about this session, also those that have it in a list |
| `--area AREA` | Only this area. May be given more than once |
| `--event NAME` | Only this event. `session` stands for every `session.*`. May be given more than once |
| `--level LEVEL` | This level and above |
| `--follow` | Also what comes later |
| `--config FILE` | The runs of the server with these settings, instead of `acb.toml` |

With several options, only what fits all of them is shown. It can only show what the file got: for the
events of `DEBUG`, set that under `[logging.file]` before the server starts.

- **A player by name:** many events of sessions have only the principal. They are shown from the first
  event on that has the name and the principal together, usually `player.signed_in`. Events in which
  another player acts on this one are shown too, such as the `session.joined` in which a host seats a
  guest. The fields of principals are `principal`, `previous`, `source`, `signed_in_as`, `claimed`,
  `ticket_for` and `taken_for`, and the lists `principals`, `introduced`, `unreachable` and `offline`.
- **Two players with one name:** for the server, names that differ only in case are two players. A name
  shows both, a principal only the one.
- **Following:** when a newer run appears, the rest of the old one is shown, then
  `a newer run has started: <name>`, and then the new one. A start that fails is a run too. To stay with
  one run, name it with `--run`. Connections and sessions are numbered anew in each run. A
  player keeps the principal for as long as the server keeps its database.
- **Damaged lines**, such as the last one after a crash, are skipped, and their number is told at the end.
  If the server is just writing a line, that one can count too. If parts of the log were deleted before
  they could be read, it says so where they are missing.
- Events go to the standard output, and everything else it says to the error output. If there is no run or
  no event, the exit code is 1. With `--follow`, a run without events is waited for. If the run has events, but
  none that you asked for, it says so, and the exit code is 0.
- **Without `--run` it shows the server that runs,** even if a later start failed, such as a second one by mistake. It
  says so then and names the later run. If no server runs, it shows the newest run.
- Runs of earlier versions have an `events.log`, which is plain text. The command says where it is; open it
  in an editor.

The command only reads, and the server can write and delete its files meanwhile. A part that the server
deletes while the command still has to read it takes up space until then.

## Settings

In `acb.toml`; [`acb.example.toml`](../acb.example.toml) has all of them with their defaults.

```toml
[logging.console]
default = "INFO"
matchmaking = "DEBUG"    # any area can differ

[logging.file]
default = "INFO"

[logging]
keep_runs = 30
run_megabytes = 100
```

The levels are `DEBUG`, `INFO`, `WARNING`, `ERROR`, and `OFF` for nothing. An output takes the events
of its level and above. The areas are `server`, `web`, `connection`, `call`, `matchmaking`,
`player`, `account`, `overlay` and `statistics`.

`run_megabytes` limits the log of one run. A long log continues in `events.2.jsonl` and so on, and
the oldest part is deleted first.

## When a window is stuck

The server writes its log on a thread of its own, the file first and then the console. If its window
takes nothing more, only that thread waits, and the game goes on. A test shows this with simulated
players and a full pipe in the place of the window. What makes a real Windows console wait, such as
selecting text in it, was not tried.

- **Meanwhile the file gets nothing new either**, and so `logs --follow` shows nothing new. Up to 10,000
  events wait, and are written when the window moves again. Of what comes after that, `log.dropped` tells
  the number.
- **When many waited**, the server is slower for a moment while they are written: 0.2 to 0.6 seconds for
  10,000. The [measurements](../research/notes/2026-12-24-logging-measurements.md) have what that means
  for a game that is just downloading its settings.
- **If the server is stopped** while its window is stuck, it ends after about 2 seconds, and the rest goes to
  the file only. If it is killed instead, what waited is missing.
- **A file on a drive that hangs**, such as a network drive, does not stop the game either, and events wait
  in the same way. But it can hold up the stop of the server for as long as it hangs.

## What strangers can do to the log

Whoever reaches the server's ports can make it log something, also without signing in. So that nobody can quickly
push the rest out of the file with that, seventeen kinds of events have a limit:

- **Packets of no open connection:** 20 events in 10 seconds for each UDP port. They are `datagram.*`,
  `packet.*`, `connection.not_open` and `connection.without_offer`. One that is damaged or cannot be read counts
  here too, whoever sent it. A `packet.unexpected` of an open connection does not.
- **Connections that find no place:** 5 `connection.no_place` in 10 seconds for each UDP port. They have a count
  of their own, so that damaged packets do not hide them.
- **Calls:** 200 events of the area `call` in 10 seconds for each IP address, without those of the level DEBUG.
  Those about calls that are answered later, after a hash, count here too.
  An unknown call is answered all the same.
- **Warnings about connections:** 200 in 10 seconds for each IP address and UDP port, such as those about a
  ticket, and a `packet.unexpected` of an open connection.
- **Connections that come and go:** 100 `connection.opened`, `connection.closed` and
  `connection.calls_forgotten` of the level INFO in 10 seconds for each UDP port, of all addresses together.
  The end of a player's connection that [never gives way](transport.md#places-for-connections) and made a call
  does not count, and is always logged.
- **Addresses that keep the server too busy:** one `port.address_over_budget` and one
  `port.address_over_share` in 60 seconds for each IP address, and 5 in 10 seconds of both and of all
  addresses together.
- **Errors in the server over a datagram:** 5 `server.step_failed` with the step `a datagram` in 10 seconds for each UDP
  port, and 5 of `port.receiver_failed` and `port.sender_failed` together.
- **HTTP requests:** 100 events in 10 seconds, of all `web.*` together but the next three, which have counts of their
  own so that no flood of requests hides them:
  - 5 `web.request_failed` in 10 seconds.
  - 5 `web.too_many` in 10 seconds for each IP address that has all its 32 places, and 5 for all 256 places. A
    connection that is closed for this leaves no other event.
  - 5 `web.made_room` in 10 seconds.
- **Failures of the database:** one `server.storage_failed` in 10 seconds for each kind of call, and
  for each player one `statistics.not_stored` and one `statistics.challenge_not_stored`. At most 1,000 players are
  known at a time for each of the two, and all others share one limit.
- **Ubisoft accounts:** within a minute, ten sign-ins (`account.signed_in` or `account.sign_in_refused`) and
  ten `account.created` for each IP address. Then `account.too_many_attempts` comes once, and the attempts
  after it leave only their event of the area `call`.
- **Calls of players without a verified ticket:** 10 `player.not_vouched_for` in 10 seconds, of all
  connections together. With `ticket_trust = "enforce"` such a call is refused and leaves no event of the
  area `call`. With `"log"` it is answered, and only the first of each connection leaves this event.
- **Refused registrations:** the events of 5 within a minute for each IP address, which are the warnings
  about the ticket, `player.psn_ticket_checked` and `call.refused`. As each address has its own count, a
  flood from one does not hide why a player at another was refused. A registration that succeeds is always
  logged.
- **Addresses with the number of another player:** 10 `addresses.of_another` in 10 seconds of all registrations
  together, and 10 of all hosts that publish theirs.
- **New players:** one `player.too_many_new` in an hour for each IP address. The refused sign-ins after it
  leave only their event of the area `call`.
- **Statistics that find no place:** 5 `statistics.no_place` in 60 seconds for each IP address, and 5 more
  for the scores of challenges.
- **Tokens of the Uplay overlay:** 20 `overlay.token_given` in 10 seconds, of all connections together.
- **Web requests of the Uplay overlay:** in 10 seconds for each account 5 `overlay.credentials_changed` with a new
  password and 5 without, and of all together 20 `overlay.opened`, 20 `overlay.unknown_call`,
  5 `overlay.storage_failed`, 20 `overlay.content_missing`,
  20 `overlay.reward_bought`, 20 `overlay.refused`, 20 `overlay.profile_changed` and 20 `overlay.fields_left_out`. Each has
  its own count, so that none hides another. The `overlay.content_missing` of the level DEBUG are counted
  apart from the warnings. At most 1,000 accounts are known at a time, and all others share one limit.

Of all but the Ubisoft accounts and the new players the rest is counted. When the time is over, or at the stop, `port.events_left_out`,
`connection.events_left_out`, `connection.no_place_left_out`, `call.events_left_out`,
`port.budget_events_left_out`, `port.failures_left_out`, `server.datagram_failures_left_out`,
`web.events_left_out`, `server.storage_failures_left_out`,
`statistics.not_stored_left_out`, `statistics.no_place_left_out`, `player.not_vouched_for_left_out`,
`player.refusals_left_out`, `addresses.of_another_left_out` or `overlay.events_left_out` tells the number.

The limits for each IP address of calls, connections, HTTP connections, refused registrations, new players and
statistics without a place know at most 1,000 addresses at a time.
All that come while so many are known share one limit, and its number has no address.

**What remains possible.** Somebody who means harm can still fill `run_megabytes`, only more slowly, and the
oldest events go first:

- **From many addresses.** The sender address of a UDP packet can be invented, and a limit for each address
  does not stop who has a thousand. In a trial a flood from ever new addresses left 1,200 warnings about
  connections and 1,200 about calls in 10 seconds, about 1 MB. An event about an honest player can then be
  among those left out.
- **By signing in.** A Login needs no password, and each leaves a `player.signed_in` without a limit. So do
  other things that a player does on purpose, such as registering or creating sessions. One address can keep
  the server busy for a fifth of the time at most, which slows this down.

So keep a copy of a log that matters.

## The live numbers

While the server runs, it writes `status.json` in the folder of the run every 5 seconds, and once more
when it stops. The file holds counts and times only: no online ID, no address and no path. Every
5 minutes the most important of them go into the log too, as `server.numbers`, if anybody was online or
made a call since.

From the repository folder, also while the server runs:

```
.venv\Scripts\python -m acb status            # whether it runs, who is on, how fast it is, what went wrong
.venv\Scripts\python -m acb status --follow   # the same, shown anew every 5 seconds until Ctrl-C
.venv\Scripts\python -m acb status --check    # only whether it runs, on one line
.venv\Scripts\python -m acb status --json     # the file as it is, for a program
```

`--config FILE` takes the runs of the server with these settings, instead of `acb.toml`. Only one of the
other three can be given.

- **It only reads the file.** So it needs no running server, and opens neither the database nor a port.
- **The exit code** is 0 if the server runs and 1 if not, also with `--follow` and `--json`. Without any
  numbers to show it is 1 too, and the reason goes to the error output. `--follow` shows the reason and waits
  for a server.
- **A window that is too small** for all of `--follow` gets what matters most: whether the server runs, how many
  are online and what went wrong. The slowest kinds of calls go first, then the explanations.
- **A server that does not answer** has not stopped, but its numbers are older than 20 seconds.
- **The run** that is shown is the newest that still writes, or else the newest that has numbers. The
  text names it. If a newer run without numbers is there, such as after a start that failed, it says so.
- **Times** are in the local time of this PC. If its clock was set back since the numbers were written, the
  command waits up to 6 seconds for new ones, and without any the server does not answer.
- **"Turned away, as the server was busy"** is `requests_refused_busy` in the table below, and "the longest
  standstill" is `loop_late_ms`. A call that was dropped is in no number.

"In all" means since the start of the server. "Lately" means the last 5 minutes, in steps of 5 seconds.
Times in milliseconds are 0 if there was nothing to measure.

| Field | What it is |
|---|---|
| `version` | Of this file, 1. A change that a reader has to know of makes it 2 |
| `started` | When the server started, in UTC |
| `written` | When these numbers were collected, in UTC. If that is more than some seconds ago and `stopped` is false, the server hangs or was killed, or the disk takes nothing |
| `stopped` | Whether these are the last numbers of a server that has stopped as it should, or was ended by an error that it noticed |
| `players_online` | Players who are registered now |
| `most_players_online` | The most that were at a time, in all |
| `sessions` | Sessions that there are now: matches, and the lobbies before them |
| `players_in_sessions` | Players who are in one now |
| `connections` | Connections on both UDP ports now, also those that only began. A console has several, and strangers can open some |
| `calls` | Calls of the game that were answered, in all, also with an error. One whose player left before its answer was ready is in none of these numbers, and neither is a message that is no call |
| `calls_last_minute` | Of these, the ones of the last minute |
| `calls_refused` | Of `calls`, those that the server did not do: not known, not readable, not allowed, or without a place for their work. A sign-in with a wrong password can be among them. A reply that says no in its own way counts as answered |
| `calls_refused_last_minute` | Of these, the ones of the last minute |
| `calls_failed` | Of `calls`, those with an error in the server or its database |
| `calls_failed_last_minute` | Of these, the ones of the last minute |
| `call_ms_half` | Half of the calls lately took no longer than this, from their arrival to their answer. Such a number is one of 0.5, 1, 2, 5, 10, 20, 50, 100, 200, 500, 1000 and 2000, the next above the exact one. Above 2000 it is the longest time |
| `call_ms_95` | The same for 95 % of the calls |
| `call_ms_longest` | The longest time of a call lately. A sign-in to a Ubisoft account takes about a second by design, and longer if others wait too |
| `slowest_calls` | Up to 5 kinds of calls lately, the one with the longest time first. Each has its `kind`, the name of its class or `unknown`, its `count` and its `longest_ms` |
| `web_requests` | Web requests that were answered, in all, also with an error |
| `web_failed` | Of these, those in which something went wrong in the server itself: an error in it, its database, or no memory. A server that is only too busy (503) does not count, and neither does a request that it does not understand, such as the 501 and 505 that scanners get |
| `loop_late_ms` | The longest time lately that the server stood still for everybody: how much later than planned it came to its work of every 100 ms. Up to about 20 is normal on Windows, and more after a write to the database |
| `warnings` | Events of the level WARNING, in all, that the console or the file takes. Those that a limit left out are not among them |
| `warnings_last_minute` | Of these, the ones of the last minute, to within 5 seconds |
| `errors` | The same as `warnings` for the level ERROR |
| `errors_last_minute` | Of these, the ones of the last minute, to within 5 seconds |
| `datagrams_dropped` | UDP packets that were dropped in all, as their address was over its budget, or as too many waited for the server already, in all or of their address. The game sends them again. It is not about the places for connections, which `connection.no_place` tells of |
| `requests_refused_busy` | Web connections that were closed as all places were taken, and calls without a place for their work (`call.no_room`), in all |
| `players_known` | Players in the database |
| `accounts_known` | Ubisoft accounts in the database |
| `log_events_lost` | Events that are missing in the file of the log, in all, as too many waited or it could not be written |

- **Who reads the file** finds a whole one at any time. It is written to `status.json.tmp` first, which then
  takes its place. On Windows a program that has `status.json` open holds that up, and one that opens it in
  just that moment can be refused: try again.
- **If it cannot be written**, the game goes on. `server.status_not_written` says why, once.
- **If the disk is slow**, a round is left out. After three in a row `server.status_not_written` says that
  the disk does not answer. One that hangs holds up the stop for 3 seconds at most, and
  `stopped` then stays false.

## What is deleted, and what is kept

Each time the server has started, it deletes the event logs and the live numbers of older runs, so that
`keep_runs` runs keep theirs, the new one included.

- **Deleted:** files called `events.jsonl`, `events.2.jsonl` and so on, `status.json` and
  `status.json.tmp`, in older runs beyond that number. The folder of such a run goes too if nothing else is in it.
- **Kept:** everything else. A run with a traffic recording (`traffic.acbcap`) keeps its event log
  and its live numbers too. The `events.log` files of earlier versions stay, and so does any file or folder that the
  server did not make.

Two things to know:

- **A start that fails counts as a run.** It has a folder with an event log that says why. It deletes
  nothing itself, but after 30 failed starts in a row the next good one deletes the logs from before
  them.
- **Two servers with the same `runs` folder** count each other's runs. In rare cases the second can
  delete the event log of the first while that is still running, if the first has been running for more
  than `keep_runs` starts. Give each server a folder of its own.

## An event in the file

```json
{"time": "2026-12-24T22:23:01.722Z", "level": "INFO", "area": "connection",
 "event": "connection.opened", "text": "port 15 connected, identified by its ticket",
 "connection": 4, "address": "192.0.2.1:3074", "player": "testplayer1", "principal": 65536,
 "vport": 15, "identity": "identified by its ticket"}
```

It is on one line in the file. These can be in every event, besides the fields of the table below:

| Name | What it is |
|---|---|
| `time` | In UTC. The console shows local time |
| `level`, `area`, `event` | As in the table below |
| `text` | What the console shows. A list, such as of players, reads `1, 2` there, and an empty one `none`; as a field it stays a list |
| `connection` | The number of the connection. It counts from 1 in each run, over both UDP ports. A game that connects again gets a new one |
| `address`, `player`, `principal` | Whom the event is about, as far as it is known by then |
| `trace` | After an error in the server: the type of each exception and where it was raised. Their messages can quote what a client sent, so they are left out; only `call.unhandled` has them, and not for a call that can carry a secret |

A text in a field, also in a list, has at most 2,000 characters. A longer one is cut and ends with its length, as
in `... (60000 characters)`.

## All events

A test compares this table with the code.

| Event | Area | Level | Fields | Meaning |
|---|---|---|---|---|
| `server.started` | server | INFO | `login_port`, `secure_port`, `http_port`, `listen`, `told_address`, `run_folder`, `database`, `players`, `console_levels`, `file_levels`, `keep_runs`, `run_megabytes`, `traffic_log`, `ticket_trust`, `titles`, `fragment_pace_ms`, `templar_update`, `peer_port_remap`, `starting_xp`, `cross_mode`, `sign_up_units`, `granted_privileges`, `sign_in_screen`, `credential_edits`, `project_legacy`, `python` | The server is ready, with these settings. `database` is the file with the players, and `players` how many it has |
| `server.not_started` | server | ERROR | `reason` | The start failed. After an error that the server does not expect, there is a `trace` in the place of the `reason` |
| `server.settings_missing` | server | WARNING | `folder`, `build` | The folder with the settings of the version `build` of the game is not there. The server goes on without: a game of that version is refused its settings archive, see `settings.archive_missing`, and the other version is served. Without the folder of any version the server does not start |
| `server.catalog_missing` | server | WARNING | `file` | The file with the Uplay rewards and actions is not there. The server goes on without: no action earns units, and an owned reward has only its code |
| `server.overlay_files_missing` | server | WARNING | `count`, `file`, `command` | So many files that the Uplay overlay cannot do without are not in the folder `content` of `server.data`, and `file` is the first of them. The server goes on, but the overlay does not open, or lacks pictures. `command` makes them, and the server needs no new start after it |
| `server.news_changed` | server | INFO | `file`, `count` | The menu shows other news than before, and so many items: the server has started, the file was edited, or the time of an item has come. A `count` of 0 means that the list in the file is empty. The server looks at each call for news, so this comes with the first one after an edit |
| `server.news_item_left_out` | server | WARNING | `file`, `item`, `reason` | One item of the news file is not shown, and the others are. `item` is its place in the file, from 1. Told once, and again if it comes back after it was repaired |
| `server.news_unusable` | server | WARNING | `file`, `kept`, `reason` | The news file is missing or damaged, or none of its items can be shown. The menu keeps the `kept` items it had; only an empty list, `"items": []`, clears the news. Right after an edit this can come because the editor was not done, and then nothing is wrong. Told once for each `reason`, and again if it comes back after the file could be used |
| `server.storage_failed` | server | ERROR | `call`, `reason` | The database could not be used for this call, for example because the disk is full or another program holds the file. What the call was to keep is lost. A known player can still sign in, and only the time of it is not kept. `CONNECT` stands for the look for a player's name when a game connects |
| `server.storage_failures_left_out` | server | WARNING | `call`, `count` | So many more calls of this kind failed in the same way within 10 seconds and were not logged |
| `server.numbers` | server | INFO | `players_online`, `most_players_online`, `sessions`, `connections`, `calls`, `calls_refused`, `calls_failed`, `call_ms_half`, `call_ms_95`, `call_ms_longest`, `loop_late_ms`, `web_requests`, `web_failed`, `datagrams_dropped`, `requests_refused_busy` | [The live numbers](#the-live-numbers), every 5 minutes if anybody was online or made a call since |
| `server.status_not_written` | server | WARNING | `reason` | The live numbers could not be written to `status.json`, so those in it are old. The server tries again every 5 seconds. The reason `the disk does not answer` means that one write has been under way for 15 seconds, and nothing more is tried before it ends. Told once, and again only if it worked in between. A file that another program has open is told only after three tries in a row |
| `server.stopped` | server | INFO | none | The server has stopped as it should |
| `server.failed` | server | ERROR | none | The server was ended by an error, and this stands in the place of `server.stopped` |
| `server.runs_cleaned` | server | INFO | `count` | The event logs of so many older runs were deleted |
| `server.runs_not_cleaned` | server | WARNING | `count`, `kind` | Those of so many older runs could not be deleted, or not all. `kind` is the type of the first error |
| `server.runs_not_listed` | server | WARNING | `kind` | The folder of the runs could not be read, so nothing was deleted |
| `server.step_failed` | server | ERROR | `step` | An error in the server while it did `step`. It goes on |
| `server.datagram_failures_left_out` | server | WARNING | `port`, `count` | So many more datagrams of this UDP port failed in this way within 10 seconds and were not logged |
| `server.loop_error` | server | ERROR | none | An error in the server that nothing else caught. It goes on |
| `server.datagrams_waiting` | server | WARNING | `port`, `count` | The server cannot keep up: so many datagrams of one kind wait on this UDP port, and more of it are dropped. There are places for 4,096 of those with a connection, for 256 of those without one, and for 256 of those whose address may be invented although they have one. Told once for each of the three |
| `server.datagrams_dropped` | server | WARNING | `port`, `count` | How many this UDP port dropped because too many waited for the server already, in all or of their address, told at the stop. In a flood most are of addresses that may be invented. Those of an address that is over its budget are not among them |
| `traffic.stopped` | server | WARNING | `reason` | The traffic recording could not be written and ends here |
| `log.dropped` | server | WARNING | `count` | So many events are missing here, as too many waited to be written |
| `log.missed` | server | WARNING | `count` | So many events are missing here, as the file could not be written then. Only the file has this |
| `log.failed` | server | WARNING | `output`, `kind` | The console or the file could not be written. The other one says so |
| `log.unreadable` | that of the event | WARNING | `name`, `kind` | The event `name` could not be written, for an error of the type `kind`. This stands in its place |
| `log.message` | server | DEBUG, INFO, WARNING, ERROR | none | A line without a name of its own, such as from Python's libraries |
| `web.request` | web | INFO | `method`, `path`, `status`, `token_label`, `note` | An HTTP request was answered. The path is without its query. `token_label` stands for the token that the Uplay overlay sent, as in `overlay.token_given`, or is `-` without one. The status 503 means that the server was too busy, or was stopping, and did nothing. `note` names the program that asked, if that is known |
| `web.answer_cut_off` | web | INFO | `method`, `path`, `status`, `token_label`, `sent`, `size` | It stands in the place of `web.request` for an answer that did not go out whole: the client hung up, took nothing for 10 seconds or was not done after 5 minutes, or the server stopped. A connection that [makes room](uplay.md#how-many-connections-at-once) for another address ends so too. The request was answered with `status` all the same: 200 means that it was carried out, and 4xx or 503 that nothing was done. Of the `size` bytes, with the head, the system took `sent`, and the client may have got fewer |
| `web.too_slow` | web | INFO | none | A client did not send its whole request in time |
| `web.too_many` | web | WARNING | `limit` | A connection was closed at once and got no answer, as too many are open: `limit` is 32 if this IP address has as many, and 256 if all together have and no other address has enough more than this one to give it a place. An open connection counts even if its client says nothing. One overlay needs few of them for milliseconds each, so this is a client that is slow or means harm. See [how many connections at once](uplay.md#how-many-connections-at-once) |
| `web.made_room` | web | WARNING | `limit` | All `limit` places for connections were taken, and somebody came from an address with fewer than the one named here. So this one, which had the most, loses the connection that has been answering longest. It is a client with many slow downloads, or one that means harm. The `address` is without a port. See [how many connections at once](uplay.md#how-many-connections-at-once) |
| `web.hung_up` | web | DEBUG | none | A client was gone before its request was read |
| `web.request_failed` | web | ERROR | none | An error in the server while it answered a request |
| `web.events_left_out` | web | WARNING | `port`, `count`, `kind`, `limit` | So many more events about requests came within 10 seconds and were not logged. `kind` is `web.request_failed`, `web.too_many` or `web.made_room`, and is missing for all others together. `limit` is that of `web.too_many` and `web.made_room`. For 32 the `address`, without a port, is the one that was refused, and if it is missing there were many. For 256 there is none |
| `connection.opened` | connection | INFO | `vport`, `identity` | A game connected. `vport` is its virtual port, 14 or 15, and `identity` says how the player is known |
| `connection.closed` | connection | INFO, WARNING | `vport`, `reason`, `seconds`, `calls`, `sent_again`, `given_up`, `still_waiting` | A connection ended after so many seconds. `sent_again`, `given_up` and `still_waiting` count packets. A warning if the game may have missed something. The reason `gave way` means that all places were taken, see [the places for connections](transport.md#places-for-connections) |
| `connection.resent` | connection | DEBUG | `sequence`, `part`, `reliable`, `attempt` | A packet was not acknowledged in time and was sent again, for the `attempt`th time |
| `connection.given_up` | connection | DEBUG | `sequence`, `part`, `reliable`, `attempt`, `optional` | A packet was never acknowledged. The connection ends, unless it was `optional`, a call of the server's own |
| `connection.calls_forgotten` | connection | INFO | `vport`, `count` | So many of the server's own calls were never acknowledged. The connection goes on |
| `connection.call_too_long` | connection | WARNING | `vport`, `size` | A call of the server's own does not fit in a packet and was not sent |
| `connection.not_open` | connection | WARNING | `vport`, `kind` | A game uses a connection that is not open here, for example after a restart of the server. Told once; the game signs in again by itself |
| `connection.without_offer` | connection | WARNING | `vport`, `limit` | Somebody asked for a connection without the signature that the server gives in its answer to the first packet, while `limit` or more are open on this UDP port. It gets no answer. Usually the address is invented. If it is a game, the server was restarted between its first two packets, or its router gave it another port between them, and the game signs in again by itself. See [the places for connections](transport.md#places-for-connections) |
| `connection.too_much_waiting` | connection | WARNING | `vport`, `waiting`, `limit` | A client asks for more while it has yet to acknowledge `waiting` bytes of earlier replies. Its request gets no answer until fewer than `limit` wait, and a game sends it again by itself. Each packet counts as 512 bytes more than it has, as it takes them in memory. The limit is 208 KB for one connection, 3 MB for all together whose address may be invented, and 16 MB for all of this UDP port. Told once for each connection. See [what waits for an acknowledgement](transport.md#what-waits-for-an-acknowledgement) |
| `connection.no_place` | connection | WARNING | `vport`, `limit` | A game gets no connection, as players who signed in have all places: the 2,048 of this UDP port, or the 128 of this IP address. It gets no answer, and tries again by itself. See [the places for connections](transport.md#places-for-connections) |
| `connection.no_place_left_out` | connection | WARNING | `port`, `count` | So many more times a connection found no place on this UDP port within 10 seconds, and that was not logged |
| `connection.events_left_out` | connection | WARNING | `port`, `count` | So many more events about connections on this UDP port came within 10 seconds and were not logged. With an `address` they are the warnings about this IP address. Without one they are what was normal about connections of nobody we know, or warnings about many addresses together |
| `connection.other_signature` | connection | WARNING | `vport`, `signature`, `expected` | The game reached the server at another address than the one in the settings |
| `connection.challenge_unreadable` | connection | WARNING | `vport`, `reason` | The proof of the ticket in a CONNECT cannot be read |
| `connection.wrong_hmac` | connection | WARNING | `size` | The proof of the ticket is wrong |
| `connection.ticket_of_another` | connection | WARNING | `vport`, `claimed`, `ticket_for`, `taken_for` | A game names another principal than its ticket. `taken_for` is whom the server believes |
| `connection.ticket_unknown` | connection | WARNING | `vport`, `claimed`, `taken_for` | The ticket is unknown or expired. `taken_for` is 0 if the game stays nobody |
| `connection.handler_failed` | connection | ERROR | `vport` | An error in the server while it dealt with this connection |
| `datagram.too_long` | connection | WARNING | `size` | A datagram was too long and was dropped |
| `datagram.too_many_packets` | connection | WARNING | `limit` | A datagram held more packets than the limit, and the rest was dropped |
| `packet.unreadable` | connection | WARNING | `reason` | A packet, or something that is none, cannot be read |
| `packet.wrong_checksum` | connection | WARNING | none | A packet was damaged and dropped |
| `packet.unexpected` | connection | WARNING | `vport`, `kind`, `size` | A packet of a type that the game never sends was dropped |
| `port.events_left_out` | connection | WARNING | `port`, `count` | So many more warnings about packets of no open connection came to this UDP port within 10 seconds and were not logged |
| `port.address_over_budget` | connection | WARNING | none | The calls and packets of this IP address took more time than one address may have: 5 seconds at once, and 0.2 seconds in each second after that. What it sends is dropped without an answer until it has time again, and a game sends it again by itself. The `address` is without a port, as all games behind one router share the budget. Told once in 60 seconds for each address |
| `port.address_over_share` | connection | WARNING | none | This IP address has as many datagrams waiting on a UDP port as one may have: 1,024 of 4,096, and fewer while others have many too, as it may not have more than are free. What it sends beyond that is dropped without an answer, so that there is room for others, and a game sends it again by itself. The `address` is without a port. Told once in 60 seconds for each address |
| `port.budget_events_left_out` | connection | WARNING | `count` | So many more of `port.address_over_budget` and `port.address_over_share` came within 10 seconds and were not logged. Each is counted once in 60 seconds for each address, however much it sent |
| `port.socket_errors` | connection | INFO | `port`, `count` | So many errors of the socket of this UDP port, told at the stop. The usual one is a game that is gone |
| `port.receiver_failed` | connection | ERROR | `port` | An error in the server while it took a datagram |
| `port.sender_failed` | connection | ERROR | `port` | An error in the server while it sent a datagram. It goes on |
| `port.failures_left_out` | connection | WARNING | `port`, `count` | So many more of these two came on this UDP port and were not logged. Told with the next one after 10 seconds, or at the stop |
| `port.recording_ended` | connection | ERROR | `port` | An error in the traffic recording. This UDP port records nothing more |
| `call.answered` | call | DEBUG | `call`, `protocol`, `method`, `size`, `reply_size`, `milliseconds`, `waited_ms` | A call was answered. The sizes are in bytes. `milliseconds` is the whole time, and `waited_ms` the part of it in which the server did other things: the hash of a password is made beside them, one at a time. It is 0 for all other calls |
| `call.left_over` | call | WARNING | `call`, `protocol`, `method`, `size`, `left_over`, `reply_size`, `milliseconds`, `waited_ms`, `body`, `body_cut` | A call was answered, but had more bytes than we know of |
| `call.no_room` | call | WARNING | `call`, `protocol`, `method`, `size` | A call needs the hash of a password, but one is being made and 16 more wait already, or 8 of them are from this IP address. It is answered at once, as if the database had failed: a sign-in to a Ubisoft account is refused, and a new account is not made |
| `call.dropped` | call | INFO | `call`, `protocol`, `method`, `size`, `reason` | A call gets no reply and nothing was done for it, as the player was gone when the hash of the password was to begin or was ready. `reason` says how: the connection is closed, it belongs to another player by now, or the server stopped. The event names who made the call |
| `call.refused` | call | WARNING | `call`, `protocol`, `method`, `code`, `size`, `reason`, `left_over`, `body`, `body_cut` | A call was answered with the error `code`. `reason` is there if a player registered or published more addresses than fit, and says which limit that was. The last three only if bytes were left over, and there is no `reason` |
| `call.unhandled` | call | ERROR | `call`, `protocol`, `method`, `size`, `left_over`, `body`, `body_cut` | An error in the server while it answered a call. The game got an error, an empty list for `GetRewards` and `GetPrivileges`, or the usual answer for Project Legacy |
| `call.unreadable` | call | WARNING | `call`, `protocol`, `method`, `size`, `reason`, `body`, `body_cut` | A known call whose contents cannot be read. `reason` is missing if the call can carry a secret |
| `call.unknown` | call | WARNING | `call`, `protocol`, `method`, `size`, `body`, `body_cut` | A call that this version of the game does not have |
| `call.no_handler` | call | WARNING | `call`, `protocol`, `method`, `size`, `body`, `body_cut` | A known call that the server cannot answer yet |
| `call.server_only` | call | WARNING | `call`, `protocol`, `method`, `size`, `body`, `body_cut` | A game sent a call that only the server makes |
| `call.reply_received` | call | INFO | `call`, `protocol`, `method`, `call_id`, `size` | A game answered a call of the server's own |
| `call.error_received` | call | WARNING | `service`, `protocol`, `call_id`, `code` | A game answered a call of the server's own with an error |
| `call.events_left_out` | call | WARNING | `count` | So many more events about calls from this IP address came within 10 seconds and were not logged. Without an `address` they are of many addresses together |
| `call.malformed` | call | WARNING | `size`, `reason` | A message that is no call at all |
| `session.created` | matchmaking | INFO | `principal`, `session`, `mode`, `type` | A player made a session and hosts it. `mode` and `type` are those the host named; either may be missing |
| `session.updated` | matchmaking | DEBUG | `principal`, `session`, `properties` | A player changed these properties of a session. Only their numbers are logged |
| `session.joined` | matchmaking | INFO, WARNING | `principal`, `session`, `principals`, `offline`, `public`, `public_slots`, `private`, `private_slots` | `principal` seated the players `principals`. `public` and `private` are the players who are now in slots of each kind. It is a warning, with the other fields, if `offline` more were not online and were not seated, or if there are more players than slots |
| `session.nobody_joined` | matchmaking | WARNING | `principal`, `session`, `offline`, `public`, `public_slots`, `private`, `private_slots` | The same warning, but nobody new was seated |
| `session.taken_over` | matchmaking | INFO | `principal`, `session`, `mode`, `type`, `previous`, `reason` | `principal` is now the host, and `previous` was the last one. `reason` is the way it was done. If `previous` never joined its own session, this is the only event that tells that it is out of it |
| `session.not_taken_over` | matchmaking | WARNING | `principal`, `session` | A player who is not in the session asked to be its host. Nothing changed |
| `session.left` | matchmaking | INFO | `principal`, `session`, `principals`, `reason`, `waits` | The players `principals` are out of the session. `principal` is whose doing it was. `waits` tells that the session has no host now and waits for a new one, for 5 minutes at most |
| `session.ended` | matchmaking | INFO | `session`, `mode`, `type`, `reason` | The session is gone: its last player went, nobody took it over in time, its host left another one without a host too, or more than 512 waited for a new host |
| `session.searched` | matchmaking | DEBUG | `mode`, `found` | A player searched for sessions of this mode and got so many |
| `session.build_unknown` | matchmaking | WARNING | `session` | A player made a session, but the server does not know its version of the game, so nobody finds the session |
| `addresses.dropped` | matchmaking | WARNING | none | A player published addresses, but has no session to take them |
| `addresses.of_another` | matchmaking | WARNING | `call`, `count`, `claimed` | A game registered or published `count` addresses with a `PID` that is not its player's. The server put the player's own there. `claimed` is the first of the others, or 0 if it is no number. Our captures have no such call |
| `addresses.of_another_left_out` | matchmaking | WARNING | `count` | So many more of these within 10 seconds were not logged |
| `invitation.recipients_offline` | matchmaking | INFO | `principal`, `session`, `count` | `principal` invited players of whom so many are not online and got no invitation. `session` is the number that the game named; the server does not check it |
| `introduction.requested` | matchmaking | INFO | `introduced`, `offline`, `unreachable` | A player asked to be introduced to others, so that they can connect. The lists tell who was told, who is offline and to whom nothing can be sent. A request that names nobody else leaves no such event |
| `introduction.unregistered` | matchmaking | WARNING | none | A game asked for that before it registered |
| `contacts.looked_up` | matchmaking | DEBUG | `names`, `found` | A player asked in which sessions so many contacts are, each name counted once, and got so many. Who they are is not logged |
| `player.signed_in` | player | INFO | `signed_in_as` | A Login succeeded. The field is the principal, by which the events of sessions name the player |
| `player.name_refused` | player | WARNING | `length` | A Login with a name of so many characters that no player can have |
| `player.too_many_new` | player | WARNING | none | A Login with a name that this server does not know was refused, and no player was made. From this IP address 20 new players came within an hour. Or new players came from more than 900 addresses within an hour, and the 1,000 more that the server then takes from all the others are used up too. Who has played here before can always sign in. Told once in an hour for each address |
| `player.ticket_refused` | player | WARNING | `source` | A game asked for a ticket of the principal `source`, which it did not sign in as |
| `player.registered` | player | INFO | `connection_id` | A game registered, usually on the secure port. `connection_id` is the number it was given, not that of the connection in this log |
| `player.no_psn_ticket` | player | WARNING | `size` | It registered without a PSN ticket. With `ticket_trust = "enforce"`, this and every other WARNING up to `player.psn_account_not_bound` means that the registration was refused. Otherwise none of them stops it |
| `player.psn_ticket_unreadable` | player | WARNING | `size` | Its PSN ticket cannot be read |
| `player.psn_ticket_refused` | player | WARNING | none | Its PSN ticket has a name that no player can have |
| `player.psn_ticket_checked` | player | INFO, WARNING | `signature`, `admitted` | What the check of the signature found, and whether `ticket_trust` admits that. `foreign_issuer` means that there is no key for who signed it |
| `player.psn_ticket_expired` | player | WARNING | none | Its PSN ticket is expired |
| `player.psn_ticket_of_another` | player | WARNING | none | Its PSN ticket has another name than the player |
| `player.psn_ticket_of_another_title` | player | WARNING | `title`, `length` | Its PSN ticket is for a game that is not in the setting `server.titles`. `title` is the start of its service ID, up to 40 characters, and `length` tells how many it has. It comes from the client, so with a signature that is not valid it can be invented |
| `player.psn_account_differs` | player | WARNING | none | Its PSN ticket is valid and has the right name, but is of another account than the player is bound to |
| `player.psn_account_not_bound` | player | WARNING | `reason` | Its PSN ticket is valid and has the right name, but its account cannot be bound to this player. The reason is that another player has it, whose number it tells, that the ticket has the account number 0, or that the name is no player's. [Strict mode](authentication.md#strict-mode) tells what to do |
| `player.psn_account_bound` | player | INFO | `issuer` | Its valid PSN ticket is the first of this player, who belongs to that PSN account from now on. `issuer` is who signed the ticket: `RPCN`, or the number of a key of Sony's |
| `player.known_player_bound` | player | WARNING | `issuer` | Comes with `player.psn_account_bound` if a Ubisoft account, statistics, scores, match reports or privileges were already stored for this player. They belong to whoever has that PSN account now. If that is not the player you know, see [strict mode](authentication.md#strict-mode) |
| `player.not_vouched_for` | player | WARNING | `call`, `protocol`, `method`, `size`, `refused` | A call from a connection that no valid PSN ticket vouches for. With `ticket_trust = "enforce"` it was not looked at, and `refused` is false only for the few calls that the game waits for, which get an empty or general answer. With `"log"` it was answered as usual, `refused` is false, and only the first such call of each connection is told |
| `player.refusals_left_out` | player | WARNING | `count` | So many more registrations from this IP address were refused within a minute, without an event for each. Without an `address` they are of many addresses together |
| `player.not_vouched_for_left_out` | player | WARNING | `count` | So many more of these within 10 seconds were not logged |
| `player.online` | player | INFO | none | A registration of a player began, and others can reach the player |
| `player.offline` | player | INFO, WARNING | `reason`, `ended`, `left` | A registration ended, once for each `player.online`. The reason is why its connection closed, that the connection registered as somebody else, or that the player registered again and so is still online. `ended` and `left` are the numbers of the sessions that ended with it and that go on without the player. A warning if it cost a session and the player did not say goodbye |
| `player.recruits_reported` | player | INFO | `count`, `recruits` | After a sync with Project Legacy the single-player game told which recruits the player has: the id, level and experience of each, of 50 at most. The ids are those that `[project_legacy.assassins]` takes. Nothing is stored |
| `player.contracts_reported` | player | INFO | `unlocked`, `succeeded` | The same for the contracts, with one bit for each of the 25. Nothing is stored |
| `player.save_reported` | player | INFO | `save_time` | The single-player game wrote a save that is linked to Project Legacy. `save_time` is the number it sent. Nothing is stored |
| `settings.downloaded` | player | DEBUG | `build` | A game downloaded its settings archive, which tells its version |
| `settings.file_unknown` | player | WARNING | `file`, `length` | A game asked for a file that is no settings archive. `file` is the start of its name, up to 100 characters, and `length` tells how many it has |
| `settings.archive_missing` | player | ERROR | `file`, `length` | A game asked for the settings archive of a version that the server does not have. `file` and `length` are as above |
| `account.created` | account | INFO | `account`, `units`, `privileges` | A player made a Ubisoft account, and is signed in to it. `account` is its number in the database, `units` are the Uplay units that it starts with, and `privileges` the numbers of what the player was granted with it |
| `account.action_completed` | account | INFO | `action`, `units`, `account` | A player did a Uplay action for the first time, and the Ubisoft account got these units for it. `action` is its code in `uplay/catalog.json`. The game reports its actions again at each start, which leaves no such event |
| `account.signed_in` | account | INFO | `account` | A player signed in to a Ubisoft account. The next `GetAccount` of this player finds it |
| `account.sign_in_refused` | account | WARNING | none | A player could not sign in to a Ubisoft account. The log does not tell why, or with which name |
| `account.too_many_attempts` | account | WARNING | `call`, `count` | From this IP address there were `count` sign-ins, right or wrong, or as many new accounts, within a minute. For now more calls of this kind are refused without a look at them, also a sign-in with the right password. Told once |
| `overlay.token_given` | overlay | INFO | `token_label` | The Uplay overlay asked for its token over its game connection and got one, which is valid until this connection ends, asks again, signs in as another player or is no longer vouched for. `token_label` is the start of its SHA-256, never the token itself. The `web.request` of this overlay have the same |
| `overlay.opened` | overlay | INFO | `token_label`, `player_known`, `reason` | A Uplay overlay asked for its menu, which is all that it shows, and got it. `player_known` is false for a menu without a player, and `reason` tells why: no valid token of this player (it is missing or has ended, or the request named another player), the database failed, or the server was too busy. For a known player `reason` tells whether they have a Ubisoft account. Without one the menu has only their number. `overlay.token_given` with the same `token_label` tells who it is |
| `overlay.reward_bought` | overlay | INFO | `token_label`, `reward`, `price`, `balance`, `account` | A player bought a reward in the Uplay overlay. `reward` is its code, `price` what it cost, and `balance` what the Ubisoft account `account` has left. A repeated purchase costs nothing and has only its `web.request` |
| `overlay.refused` | overlay | INFO | `token_label`, `call`, `reason` | A web request of a Uplay overlay was understood but not done. `call` is `BuyReward`, `History`, `Profile` or `UserInfos`. `reason` tells why: no valid token of this player, no Ubisoft account or another one than before, too few units, an unknown reward, another platform, a body or a value that is not what the overlay sends, a new password or e-mail address that is against the rules, taken or not allowed (`uplay.credential_edits` is false, or the account is locked), too many new passwords at once, not enough memory for the hash of a new password, or a server that was too busy or was stopping. A failure of the database is `overlay.storage_failed` |
| `overlay.profile_changed` | overlay | INFO | `token_label`, `fields`, `account` | A player changed the profile of the Ubisoft account `account` in the Uplay overlay. `fields` has only the names of what changed, never a value |
| `overlay.credentials_changed` | overlay | WARNING | `token_label`, `fields`, `account` | A player changed the `password` or the `email` of the Ubisoft account `account` in the Uplay overlay, which `uplay.credential_edits` allows. If it was not the owner of the account, `overlay.token_given` with the same `token_label` tells who |
| `overlay.fields_left_out` | overlay | WARNING | `token_label`, `fields`, `count`, `account` | An edit of the profile had `count` fields that the server does not know or whose value it could not read. They were not stored, all else was. `fields` has the names of the first 10, each up to the first character that none of the overlay's names has, and at most 40 characters |
| `overlay.unknown_call` | overlay | WARNING | `method`, `segments` | A Uplay overlay, or somebody else, asked its web service for something that the server does not know, and got a 404. `segments` is the number of parts of the path. The path itself is in `web.request`. If that begins with `/u/Uplay/`, the overlay had no address for its services and asked where its files are |
| `overlay.storage_failed` | overlay | ERROR | `call`, `reason` | A web request of a Uplay overlay could not use the database. The menu then has no player, and every other call is refused. `call` names the request, and `reason` says what is wrong |
| `overlay.content_missing` | overlay | DEBUG, WARNING | `file` | A Uplay overlay, or somebody else, asked for a file that is not in the folder `content` of `server.data`, cannot be read or has more than 64 MB, and got a 404. `file` is its path in that folder, up to the first character that none of the overlay's files has, and at most 100 characters. For another language without texts it is `en-us.xml`, which would have been sent instead. DEBUG is for what is normally missing: the films (`.bik`) that the overlay asks for beside each picture |
| `overlay.events_left_out` | overlay | DEBUG, WARNING | `kind`, `count`, `field`, `account` | So many more events of this kind came within 10 seconds and were not logged. `kind` is `overlay.token_given`, `overlay.opened`, `overlay.unknown_call`, `overlay.storage_failed`, `overlay.content_missing`, `overlay.reward_bought`, `overlay.refused`, `overlay.profile_changed`, `overlay.credentials_changed` or `overlay.fields_left_out`. `account` is the Ubisoft account of `overlay.credentials_changed`, and is missing if there were many. Those with a new password and those without are counted apart: `field` is `password` or `email`. DEBUG is only for `overlay.content_missing` of the level DEBUG |
| `statistics.too_many` | statistics | WARNING | `parts` | A game asked for more statistics at once than the server gives |
| `statistics.more_boards` | statistics | WARNING | `count` | A game asked for so many leaderboards of its friends in one call, which we have never seen. It gets only the first |
| `statistics.stored` | statistics | INFO | `statistics`, `parts`, `experience`, `total` | What a game sent after a match is stored: so many parts of so many statistics. `experience` is what the match earned, and `total` what the player has now. It stops at 4,294,967,295 |
| `statistics.not_stored` | statistics | ERROR | `statistics`, `parts`, `experience`, `reason` | The database could not be used, and what this player sent after a match is lost: so many parts of so many statistics, and this experience |
| `statistics.not_stored_left_out` | statistics | WARNING | `call`, `count` | So many more results that this player sent with this call were lost within 10 seconds and were not logged. Without a player they are of many players together |
| `statistics.no_place` | statistics | WARNING | `call`, `count`, `too_long`, `limit` | A game sent `count` values with this call that are not stored. `too_long` of them have a text of more than 256 characters. Any others are new, and the player has as many as one can have, which is `limit`: 5,000 for the statistics of matches and for those of the single-player game each, or scores of 1,000 different challenges. What the player had already stays, and is still updated. No real game should come near this |
| `statistics.no_place_left_out` | statistics | WARNING | `count` | So many more calls from this IP address had such values within 60 seconds and were not logged. Without an `address` they are of many addresses together |
| `statistics.negative_increment` | statistics | WARNING | `count`, `statistic`, `part`, `value` | After a match a game sent so many negative values of experience, or of the matches of a week in version 1.05, which we have never seen. They are not added. The last three are those of the first |
| `statistics.grades_from_client` | statistics | WARNING | `count`, `statistic`, `part` | After a match a game sent so many values of the templar grades (statistics 3, 13, 23 and 33), which no version does by itself. They are not stored, as only the server calculates grades. The rest of the result is stored. The last two are those of the first |
| `statistics.unknown_week` | statistics | WARNING | `week` | After a match, version 1.05 sent this number of its week, and by the server's clock it is neither this week nor the last one. The result is stored, but does not count for a templar grade. The clock of the server may be wrong |
| `statistics.late_week` | statistics | INFO | `week` | A result of version 1.05 came after the templar grades of its week were made. It does not count for them, and the rest of it is stored |
| `grades.updated` | statistics | INFO | `monday`, `free_for_all`, `co_op`, `team`, `all_modes`, `milliseconds` | The templar grades of version 1.05 are made, after the week that began on this `monday`. The next four tell how many players have a grade in these modes now, and the last how long it took. It comes once for each week, at the time that `server.templar_update` sets. For a week that ended while the server was off it comes at the next start, before `server.started` |
| `grades.update_failed` | statistics | ERROR | `reason` | The templar grades could not be made, for example because the disk is full or another program holds the database. Everybody keeps the old ones. The server tries again every 10 minutes, and this comes each time that it fails. At the start of the server it does not come: then `server.not_started` tells the reason |
| `grades.clock_was_ahead` | statistics | WARNING | `monday` | The templar grades after the week that began on this `monday` are made already, and by the PC's clock that week is not over yet. So the clock is behind now, or it was ahead before. No grades are made until the date has passed that week. If the clock is behind, set it right. If it was ahead, results of the weeks that are taken as over do not count, and only a [backup](running.md#back-up) from before helps. It comes at the start of the server and then about once a week |
| `statistics.single_player_stored` | statistics | INFO | `board`, `properties` | So many values that the single-player game reported are stored |
| `statistics.unknown_type` | statistics | WARNING | `count`, `statistic`, `part`, `type` | After a match a game sent so many values of a type that we have never seen it send. They are left out, and what was stored before stays. The last three are those of the first |
| `statistics.unexpected_policy` | statistics | WARNING | `count`, `statistic`, `part`, `policy` | After a match a game asked for so many values to be stored in another way than we expect: `policy` is not 0 for experience and for the matches of a week in version 1.05, or not 2 for the rest. The first are added and the rest replaced all the same. This would be the first sign that the rule is wrong. The last three are those of the first |
| `statistics.result_too_long` | statistics | WARNING | `statistics`, `parts` | After a match a game sent more than 64 statistics, or more than 256 parts in one. Nothing of it is stored |
| `statistics.of_nobody` | statistics | WARNING | `call` | Statistics came from somebody who is no stored player, such as the telemetry user. Nothing is stored |
| `statistics.of_another` | statistics | WARNING | `call`, `claimed` | A report, of the single-player game or about a match, names the player `claimed`, and not who sent it. It is stored for who sent it |
| `statistics.challenge_stored` | statistics | INFO | `mission`, `score`, `friends` | What the single-player game sent for a challenge is stored. `score` is points if `mission` is 100 or more, else a time, [most likely in hundredths of a second](services.md#ac2romeleaderboard-0x73). `friends` is how many friends the game named |
| `statistics.challenge_not_stored` | statistics | ERROR | `mission`, `score`, `reason` | The database could not be used, and what this player sent for a challenge is lost |
| `statistics.match_reported` | statistics | INFO | `session`, `ended`, `has_quit`, `score`, `kills` | A game of version 1.05 reported a match, which is stored. It does so when a match begins, and with `ended` true when it is over. That the last three mean what their names say is not proven |

Each message of a game leaves exactly one event of the area `call`. In these, `body` is the start of
the message as hex, up to 512 bytes, and `body_cut` tells whether there was more. For a call that can
carry a secret it is empty or missing.

To follow one session, use `--session` with its number. Every event about one session has it as `session`, from
`session.created` to `session.ended`. `player.offline` can be about several, and has their numbers in
`ended` and `left`; each session that a player leaves has its own `session.left` too. Many of these
events have no connection and no name, only the `principal` of who acted. `player.signed_in` tells
whose that is.
