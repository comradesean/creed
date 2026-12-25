# Logging: design

Status: decided on 2026-12-24; the owner left the choice to us. It belongs between step 3 and live
test 2 of the
[rewrite](2026-12-24-python-rewrite-design.md).

## Why

- The owner wants logging that is modern, covers every feature, and can be turned up and down, also to save
  work.
- **A window that nobody reads stops the server.** Log lines are written on the thread that answers the
  players. Measured on 2026-12-24 with a full output pipe.
- `events.log` grows without a limit, and following one player through it means searching text.

## Goals

1. Every event has a name and its details as data, and can be searched by player, connection and session.
2. The console and the file each have a level, for everything and for each area.
3. No log output can hold up the game, and what is switched off costs next to nothing.
4. Limited disk use, without ever deleting a traffic recording.
5. The rules hold for the features of the later steps: accounts, statistics and Uplay.

Not goals: live numbers such as players online (step 6), sending logs to another program, changing levels
without a restart, and the way the traffic recording is written. While `traffic_log` is on, a slow disk can
still delay packets.

## Approaches

| | For | Against |
|---|---|---|
| **1. One structured file and a viewer** (chosen) | One thing to write and keep; every detail can be searched | The raw file is hard on the eyes, so a command is needed |
| 2. Readable file with a structured copy | Opens anywhere | Everything is written twice, and the two can differ |
| 3. Better text only | Least work | Searching stays guesswork |

A writer for each output was considered too. It would keep the file up to date while a window is stuck, for a
second queue and thread. The owner asked for one, and nothing is lost by it except after a kill.

The owner left the choice to us and asked for current practice. It agrees on three things: events with
names and fields instead of sentences, writing on another thread, and one summary for each unit of work. The
standard library has what this needs, so there is no new dependency, as the rewrite demands.

## What it looks like

The console, and the viewer:

```
17:23:01.722 INFO    matchmaking  #4 PlayerA  session 1 created: mode 5, type 2
17:23:40.018 INFO    matchmaking  #4 PlayerA  session 1 ended
```

The same first event in `runs/<start>/events.jsonl`, on one line:

```json
{"time": "2026-12-24T22:23:01.722Z", "level": "INFO", "area": "matchmaking", "event": "session.created",
 "connection": 4, "player": "PlayerA", "principal": 65536, "session": 1, "mode": 5, "type": 2}
```

- `connection` counts from 1 in each run. Every event about a connection has it, and it never changes hands.
- Event names have the form `thing.happened` and are part of the format: tests and guides rely on them.
- The levels and the event name fit the OpenTelemetry log model, so an export later needs no new format.

## Settings

```toml
[logging.console]
default = "INFO"
matchmaking = "DEBUG"    # any area can differ
connection = "WARNING"

[logging.file]
default = "INFO"         # the live test guides set "DEBUG"

[logging]
keep_runs = 30           # event logs of older runs are deleted
run_megabytes = 100      # for one run; its oldest part goes first
```

- Levels: `DEBUG`, `INFO`, `WARNING`, `ERROR`, and `OFF`.
- Areas: `server`, `web`, `connection`, `call`, `matchmaking`, `player`. Later `account`, `statistics`, `uplay`.
- `server.log_level` goes away. `acb check` names the new setting when it finds the old one.

## Events for every feature

| Area | Events, besides those of today |
|---|---|
| server | The settings it started with, without secrets; dropped log lines |
| web | As today |
| connection | Resent and given up packets as they happen (`DEBUG`); the closing summary also with its duration |
| call | Each call with its name, sizes and time taken (`DEBUG`); a refusal with its reason |
| matchmaking | Session updated, joined, left; search with its mode and number of results; introductions |
| player | Signed in, registered, online, offline |

A test goes through the message handlers and fails if a call can be answered without an event.

## Rules

1. **One writer for everything**: one queue of 10,000 events and one thread, which writes each batch to the file
   first and then to the console. A stuck window makes the writer wait, never the game. What comes meanwhile
   stays in the queue and is written when the window moves again.
2. **A full queue drops the new event and counts it.** When there is room again, one `log.dropped` warning
   gives the number.
3. **The level is checked first.** Nothing is formatted, copied or turned to hex for an event that nobody
   takes. A fixed limit in a test guards this.
4. **When the server stops**, the writer has 2 seconds to finish. If the window is still stuck then, the rest goes
   to the file only. If the process is killed, what was in the queue is missing.
5. **Private things stay out at every level**: tickets, keys, passwords, tokens and codes. The rules of today
   about sizes instead of contents stay, with their tests. Online IDs and addresses are in the log, so it is
   private too.
6. **Text from outside cannot fake a line** in either output.
7. **Cleaning up** happens when the server starts. It deletes only `events*.jsonl`, and only of runs beyond
   `keep_runs`. A run with a traffic recording is left whole. Nothing else in `runs` is touched, and a folder
   goes only when it is empty.
8. **What comes from outside has limits.** Text from a client is logged with a limit on its length. Events
   that anybody can cause are limited by time: the first few are logged, the rest is counted, and one event
   gives the number. This holds for the later steps too. What somebody does on an open connection has no limit
   by time yet; step 6 looks at it.

## The viewer

`python -m acb logs` shows the newest run in the console's form.

| Option | Shows |
|---|---|
| `--run NAME` | another run |
| `--player`, `--connection`, `--session` | only what belongs to it |
| `--area`, `--event`, `--level` | only these; the level is a minimum |
| `--follow` | new events as they come |

A line that is damaged, such as the last one after a crash, is counted and skipped.

## Done when

- With the console's output blocked, the simulated match passes, and after the stop the file has every event.
- The time of a switched-off event and of a written one is measured before and after, and recorded.
- Both live test guides use the viewer, and their warning about the server's window is gone.
- The rewrite's design names this document, and puts the live numbers into step 6.

## Sources

- [Python logging cookbook](https://docs.python.org/3/howto/logging-cookbook.html): handlers that block, and asyncio
- [Python logging handlers](https://docs.python.org/3/library/logging.handlers.html): what a full queue does
- [OpenTelemetry logs data model](https://opentelemetry.io/docs/specs/otel/logs/data-model/): severity and event names
- [structlog: logging best practices](https://www.structlog.org/en/stable/logging-best-practices.html)
