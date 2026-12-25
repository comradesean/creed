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

The log holds online IDs and addresses, so it is private. Tickets, keys, passwords, tokens and codes
are never in it, at any level. Of a call that can carry one, only the size is logged.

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
of its level and above. The areas are `server`, `web`, `connection`, `call`, `matchmaking` and
`player`.

`run_megabytes` limits the log of one run. A long log continues in `events.2.jsonl` and so on, and
the oldest part is deleted first.

## What is deleted, and what is kept

Each time the server has started, it deletes the event logs of older runs, so that `keep_runs` runs
keep theirs, the new one included.

- **Deleted:** files called `events.jsonl`, `events.2.jsonl` and so on, in older runs beyond that
  number. The folder of such a run goes too if nothing else is in it.
- **Kept:** everything else. A run with a traffic recording (`traffic.acbcap`) keeps its event log
  too. The `events.log` files of earlier versions stay, and so does any file or folder that the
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

## All events

A test compares this table with the code.

| Event | Area | Level | Fields | Meaning |
|---|---|---|---|---|
| `server.started` | server | INFO | `login_port`, `secure_port`, `http_port`, `listen`, `told_address`, `run_folder`, `console_levels`, `file_levels`, `keep_runs`, `run_megabytes`, `traffic_log`, `ticket_trust`, `fragment_pace_ms`, `peer_port_remap`, `starting_xp`, `cross_mode`, `python` | The server is ready, with these settings |
| `server.not_started` | server | ERROR | `reason` | The start failed |
| `server.nothing_kept` | server | WARNING | none | Players and statistics are only in memory |
| `server.stopped` | server | INFO | none | The server has stopped as it should |
| `server.runs_cleaned` | server | INFO | `count` | The event logs of so many older runs were deleted |
| `server.runs_not_cleaned` | server | WARNING | `count`, `kind` | Those of so many older runs could not be deleted, or not all. `kind` is the type of the first error |
| `server.runs_not_listed` | server | WARNING | `kind` | The folder of the runs could not be read, so nothing was deleted |
| `server.step_failed` | server | ERROR | `step` | An error in the server while it did `step`. It goes on |
| `server.loop_error` | server | ERROR | none | An error in the server that nothing else caught. It goes on |
| `server.datagrams_waiting` | server | WARNING | `port`, `count` | The server cannot keep up: so many datagrams wait on this UDP port, and more are dropped. Told once |
| `server.datagrams_dropped` | server | WARNING | `port`, `count` | How many this UDP port dropped, told at the stop |
| `traffic.stopped` | server | WARNING | `reason` | The traffic recording could not be written and ends here |
| `log.dropped` | server | WARNING | `count` | So many events are missing here, as too many waited to be written |
| `log.failed` | server | WARNING | `output`, `kind` | The console or the file could not be written. The other one says so |
| `log.unreadable` | that of the event | WARNING | `name`, `kind` | The event `name` could not be written, for an error of the type `kind`. This stands in its place |
| `log.message` | server | DEBUG, INFO, WARNING, ERROR | none | A line without a name of its own, such as from Python's libraries |
| `web.request` | web | INFO | `method`, `path`, `status`, `note` | An HTTP request was answered. The path is without its query. `note` names the program that asked, if that is known |
| `web.too_slow` | web | INFO | none | A client did not send its whole request in time |
| `web.hung_up` | web | DEBUG | none | A client was gone before its answer |
| `web.request_failed` | web | ERROR | none | An error in the server while it answered a request |
| `connection.opened` | connection | INFO | `vport`, `identity` | A game connected. `vport` is its virtual port, 14 or 15, and `identity` says how the player is known |
| `connection.closed` | connection | DEBUG, INFO, WARNING | `vport`, `reason`, `seconds`, `calls`, `sent_again`, `given_up`, `still_waiting` | A connection ended after so many seconds. `sent_again`, `given_up` and `still_waiting` count packets. A warning if the game may have missed something; `DEBUG` if it only repeated its first packet |
| `connection.resent` | connection | DEBUG | `sequence`, `part`, `reliable`, `attempt` | A packet was not acknowledged in time and was sent again, for the `attempt`th time |
| `connection.given_up` | connection | DEBUG | `sequence`, `part`, `reliable`, `attempt`, `optional` | A packet was never acknowledged. The connection ends, unless it was `optional`, a call of the server's own |
| `connection.calls_forgotten` | connection | INFO | `vport`, `count` | So many of the server's own calls were never acknowledged. The connection goes on |
| `connection.call_too_long` | connection | WARNING | `vport`, `size` | A call of the server's own does not fit in a packet and was not sent |
| `connection.not_open` | connection | WARNING | `vport`, `kind` | A game uses a connection that is not open here, for example after a restart of the server. Told once; the game signs in again by itself |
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
| `port.socket_errors` | connection | INFO | `port`, `count` | So many errors of the socket of this UDP port, told at the stop. The usual one is a game that is gone |
| `port.receiver_failed` | connection | ERROR | `port` | An error in the server while it took a datagram |
| `port.recording_ended` | connection | ERROR | `port` | An error in the traffic recording. This UDP port records nothing more |
| `call.answered` | call | DEBUG | `call`, `protocol`, `method`, `size`, `reply_size`, `milliseconds` | A call was answered. The sizes are in bytes |
| `call.left_over` | call | WARNING | `call`, `protocol`, `method`, `size`, `left_over`, `reply_size`, `milliseconds`, `body`, `body_cut` | A call was answered, but had more bytes than we know of |
| `call.refused` | call | WARNING | `call`, `protocol`, `method`, `code`, `size`, `left_over`, `body`, `body_cut` | A call was answered with the error `code`. The last three only if bytes were left over |
| `call.unhandled` | call | ERROR | `call`, `protocol`, `method`, `size`, `left_over`, `body`, `body_cut` | An error in the server while it answered a call. The game got an error |
| `call.unreadable` | call | WARNING | `call`, `protocol`, `method`, `size`, `reason`, `body`, `body_cut` | A known call whose contents cannot be read. `reason` is missing if the call can carry a secret |
| `call.unknown` | call | WARNING | `call`, `protocol`, `method`, `size`, `body`, `body_cut` | A call that this version of the game does not have |
| `call.no_handler` | call | WARNING | `call`, `protocol`, `method`, `size`, `body`, `body_cut` | A known call that the server cannot answer yet |
| `call.server_only` | call | WARNING | `call`, `protocol`, `method`, `size`, `body`, `body_cut` | A game sent a call that only the server makes |
| `call.reply_received` | call | INFO | `call`, `protocol`, `method`, `call_id`, `size` | A game answered a call of the server's own |
| `call.error_received` | call | WARNING | `service`, `protocol`, `call_id`, `code` | A game answered a call of the server's own with an error |
| `call.malformed` | call | WARNING | `size`, `reason` | A message that is no call at all |
| `player.gone` | player | INFO, WARNING | `reason`, `ended`, `left` | A player who was in a session is gone. `ended` and `left` are the numbers of the sessions. A warning if the player did not say goodbye |

Each message of a game leaves exactly one event of the area `call`. In these, `body` is the start of
the message as hex, up to 512 bytes, and `body_cut` tells whether there was more. For a call that can
carry a secret it is empty or missing.

The areas `matchmaking` and `player` still log most of their lines as `log.message`, without fields.
These are in the area `server` until they get names.
