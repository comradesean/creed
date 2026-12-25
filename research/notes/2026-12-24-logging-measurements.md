# What the log costs (2026-12-24)

Measured for `acb.log`, whose [design](../../docs/superpowers/specs/2026-12-24-logging-design.md) asks for
it. All of it was simulated: no real game took part.

## How it was measured

On the development PC (Ryzen 7 9800X3D, Windows 11, CPython 3.12) with other programs open, by scripts that
were not kept. *Before* is commit 1c5b554, the last one that wrote its log on the server's thread. *Now* is
the end of the logging plan. The event is that of an answered call. Its line in the old log had fewer
details.

- **The console** was a real one with its window hidden. Nobody touched it.
- **Each run** made 20,000 events on one thread and timed each call. There were three runs of each kind,
  and six of those marked with *. All events were in the file afterwards, and none was dropped.
- **In a row**: 1,000 events without a pause, then the writer could catch up. **With pauses**: 0.5 ms
  after each event, which is closer to a server with a few players. Everything costs more then, as the
  processor's caches are cold.

## What an event costs the thread that logs it

In microseconds, from the lowest run to the highest:

| Event | Mean before | Mean now | 99th percentile before | 99th percentile now |
|---|---|---|---|---|
| Off, in a row | 0.21 to 0.26 | **0.48 to 0.70** | 0.3 to 0.8 | 0.7 to 2.1 |
| File only, in a row | 16.3 to 26.5 | 18.5 to 20.9 | 62 to 187 | 35 to 59 |
| File and console, in a row | 90 to 108 | 13.7 to 26.7 | 244 to 678 | 33 to 85 |
| Off, with pauses | 1.6 to 4.0 | 2.9 to 4.7 | 3.6 to 12 | 7.0 to 20 |
| File only, with pauses | 52 to 136 | 41 to 72 * | 110 to 1,262 | 89 to 495 * |
| File and console, with pauses | 108 to 216 | 46 to 83 * | 298 to 2,852 | 89 to 533 * |

- An event that is off stays under the limit of 1 µs in the mean, measured in a row as on the day of the
  design (0.2 µs then, and 13.6 µs for a written one). In a row it costs about 2.5 times what it did, as the
  names of the fields are gathered before the level is checked, and with pauses about 1.4 times. **With
  pauses it is above 1 µs**, before as well as now.
- To the file only, there is little difference in the mean.
- With the console it is cheaper now: in a row 3.4 to 7.9 times, and with pauses 1.3 to 4.7 times. Each is
  the least and the most that the runs of the table allow.
- Single calls took much longer, before and now: up to 32 ms now and 65 ms before.

## When the writer works off many events at once

That happens after the console was stuck, or after the file hung, such as on a network drive. The writer
needs Python's interpreter lock for each event, and
the other threads wait for it. Here a pipe that nobody read held the writer up, until 9,800 events
waited, close to the 10,000 that fit. Then the pipe was read. In milliseconds:

| What was timed, until the events were written | 9,800 waited | Nothing waited |
|---|---|---|
| How long it took | 190 to 570 | |
| The longest stop of a thread that never pauses | **17.5** (8 runs) | 2.5 (4 runs) |
| The longest sleep of a thread that wants 2 ms | 59.6 (12 runs) | 5.1 (6 runs) |
| Between two fragments of `UdpPort.send_paced`, in the mean | 18 to 36 | 2.5 |
| The same, the longest | **62.2** (12 runs) | 5.2 (6 runs) |

The last three rows were timed together, so two threads wanted the lock besides the writer. The call that
logs took 16.1 ms at the worst. A reviewer had once seen 19.8 ms.

With fewer events it is shorter: with 2,000 it took about 0.04 to 0.06 s, and the longest gap between two
fragments was 31 ms. With 300 it took about 0.01 s, and the longest was 6 ms.

**What that means for the pace of 2 ms.** The sender does not keep it while many events are worked off. A
settings download has 35 fragments. One that falls into that moment is sent about ten times slower for up to
half a second. Nothing is lost by it, and the longest gap is well below the 300 ms after which a packet is
sent again. But the notes on the Go server say that a pace of 6 ms once failed with the real game, for
reasons that were never proven. So we cannot say that the game takes such a download. It needs three things
together: a console or a file that was stuck, thousands of events since then, and a download at the moment
when it moves again. In normal play thousands take a long time: a run in which two simulated players
did all of live test 2 logged 318 events at `DEBUG`. A flood makes 10,000 in half a second.

**A pause for the writer was tried and left out.** With a backlog it paused for 1 ms after every 50 events.
Between two fragments there were then 2.4 ms in the mean instead of 15, and a backlog was written about
0.15 s later. But in a flood of 10 s the writer did not keep up any more: 56,000 to 106,000 events were
dropped, `server.stopped` among them, and none without the pause. A complete log matters more than the pace
in that rare moment.

## Matches

`python -m acb simulate --players 2 --seed N` for N from 1 to 50, at its usual loss of 20 %: **50 of 50
simulated matches passed**. 5,543 of 28,105 datagrams were lost, which is 19.7 %. Other work ran on the PC
during some of them.

## A console that nobody reads

`tests/log/test_blocked_console.py` has the proof: over 64 KB of lines for a pipe that nobody reads, then
a simulated match, and every event in the file. In five runs each the server ended 2.1 to 2.5 s after its stop on
a quiet PC, and 2.7 to 3.1 s with 32 busy programs on 16 logical processors. The limit is 5 s, and 2 s of it
are the time that the writer has to finish.

What makes a real Windows console wait, such as selecting text in it, was not tried.
