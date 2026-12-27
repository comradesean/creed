# Object-oriented cleanup

**Goal:** close the gaps that the design review of 2026-12-26 found against the owner's requirement
("object oriented design wherever possible"), before version 1.05 is added and before publishing.

**Rule for all of it:** no change that a player or the owner of the server can see. Same replies,
same event names, fields, levels and limits in the log, same order of start and stop, same command
line, help texts, output and exit codes. No new dependency. No class for its own sake: a pure
function stays a function.

Checks before each commit: `-m pytest`, `-m mypy`, `-m ruff check`, `-m ruff format --check`,
`-m acb docs --check`, all with `.venv\Scripts\python.exe`.

## 1. The limits of the log belong to objects

Today `web/overlay_events.py` and `services/dispatcher.py` keep them as globals of the module, and
`app.py` ticks and closes state that it does not own. Two `App`s in one process share it.

- `OverlayEvents` in `web/overlay_events.py` owns its eleven limits and the lock. Methods: `opened`,
  `unknown_call`, `missing_file`, `bought`, `profile_changed`, `credentials_changed`,
  `fields_left_out`, `refused`, `storage_failed`, `tick(now)`, `close()`. `App` makes one and gives
  it to `OverlayApi` and `ContentFolder`, as both count unknown calls together.
- `StorageFailures` in the new `services/storage_failures.py` owns one `Limit` for each call.
  Methods: `log(call, caller, error)`, `tick(now)`, `close()`. `App` makes one and gives it to the
  `Dispatcher`, to `game_services` for the services that catch a `StorageError` themselves
  (account, authentication, leaderboards, rewards, secure), and to the handler of the ports.
- The arguments are required, so that nobody gets a separate count without noticing.
- Both are closed where the functions are closed today: after the ports, before the log.
- The fixtures that reset the globals between tests go. A test proves that two instances do not
  share a count.

## 2. `app.py` keeps only the server as a whole

- `startup.py`: what is read from the settings and tried before the start (`settings_archives`,
  `privacy_text`, `catalog_file`, `uplay_catalog`, `content_folder`, `missing_content`, `news_file`,
  `psn_keys_folder`, `ticket_checker`, `try_runs`, `try_data`, `database_file`, `open_udp`,
  `open_http`, `StartError` and their helpers). `check`, `admin` and the others import from there.
  These stay functions of a `Config`, unless one object that holds the `Config` reads clearly better.
- `ports.py`: `_Port` and `_Calls` with `_Shared`, as `UdpPort` and `PortCalls`.
- `upkeep.py`: a class `Upkeep` that owns what runs again and again: it has the ports, the budget,
  the matchmaking, the dispatcher, the two counters of part 1, the live numbers and their rounds.
  `_look`, `_tick`, `_close_rounds` and `_cancel` become its methods.
- `App._open_parts` is split into methods that each open one group of parts, in today's order. No
  method of `App` is longer than about 50 lines, but for the one event `server.started`.
- Names of modules may differ if one of these is taken or misleading.

## 3. Commands are objects

- A package `commands/`, or modules beside `__main__.py`: a small base class `Command` with its name,
  `add_to(commands, settings)`, `check_usage` where argparse is not enough, and `run(arguments)`.
  One class for each command of today, and one list of them. A new command is then one class and one
  line. `__main__.py` only builds the parser, picks the command and runs it.
- `admin.py`: a class `Admin` with `config` and `say` for what the commands `accounts` and `grant` do.
  What only formats text stays a function.

## Not touched

`prudp/transport.py`, `builds/`, `sim/` (that comes with version 1.05), `import_go.py`, `docs.py`,
`status.py`, `overlay/`, `formats/`, and the Go code.

## Review focus

- the order in which the parts are closed, and what is closed when a start fails half way
- threads: the overlay's requests come on their own threads, `StorageFailures` is used on the loop
- the password in `accounts set-password` that must never be repeated in an error message
- `except` clauses for `CommandFailed`, `ConfigError` and `StartError`: the same text and exit code
- events that `App` logs under its own logger area keep that area
