# What the transport has to cope with (2026-12-24)

Measured for `acb.prudp`. Addresses are in the 1.0 multiplayer program.

## How it was counted

Over all 124 files in `ref/captures` (62 of port 21030, 62 of port 21031), read with
`acb.capture.read_capture` and `acb.prudp.split` by scripts that were not kept. Two files are
damaged at the end; their complete records count. A *connection* is one client address and one
client virtual port, from one SYN to the next. A *repeat* is a client DATA packet, not an
acknowledgement, whose sequence number its connection has used before.

The plan for step 2 has numbers of an earlier count. Everything was counted a second time for this
note. Where the two differ, both are given.

## Measured

| Found | Count | Consequence |
|---|---|---|
| The client's CONNECT is always sequence 1. Its data starts at 2 and goes up by 1 | 1,159 CONNECT packets; 1,156 connections with data after a SYN; 6,089 steps, all of 1 | A sequence number identifies a request |
| A repeat has identical bytes | All 1,711. The plan has 1,557: it is the same count without the 154 repeats on connections whose SYN is not in the records | The same |
| The client sends DATA only as reliable packets | 8,969 of 8,969 | The inbox needs one counter |
| The client acknowledges small unreliable replies too, and repeats the fragment number of what it answers | 34,146 acknowledgements: 25,778 fit only a fragment by number and part, 8,061 only a small reply, 307 both, none neither | Small replies can be sent again until acknowledged |
| Both counters start at 1, and an acknowledgement does not say which one it means | 2,321 have a sequence number that both a small reply and a fragment used. The part settles all but 307, which have part 0 and fit both. The plan says that all 2,321 fit both | `Outbox.acknowledge` retires a packet only when more came than the other kind can have caused. The Go server retires the fragment, which can lose it |
| The slowest first acknowledgement of a fragment took 2.5 s | Of 25,693 whose first acknowledgement fits only the fragment; 145 took more than 1 s, 11 more than 2 s. With the ambiguous ones there are 25,955. The plan has 25,428, and how it chose them is not known | 10 attempts, about 3 s, are enough but not by much |
| Two virtual ports of one address are in use at the same time: `Tracking` and the player | 46 of the 62 files of port 21030. The names were not read again for this count | Identity belongs to a connection, not to an address |
| `RetrieveGameSessionFromContact` comes between the sign-in and the first `CreateSession` | All 20 files that have both. The plan has 17, and how it chose them is not known | It is answered in step 2 |
| The largest that a client sent | A datagram of 292 bytes with 1 packet; a request of 1,033 bytes, which is the only one in fragments | Our limits are 4096 bytes, 8 packets and 16 KiB |

As a check of `acb.prudp.Inbox`, the client's side of all 124 files was put through it. It gave the
same 7,256 messages as `acb.capture.Replay` in every file, and gave none up.

## asyncio on Windows

A small script on loopback, run on 2026-12-24 with Python 3.12.16 and 3.14.7. It opens an endpoint
with `create_datagram_endpoint` on the default event loop (`ProactorEventLoop`). A client sends one
datagram, which arrives, and closes its socket. The endpoint sends three datagrams to the closed
port, and `error_received` gets one `ConnectionResetError`. Five new clients then send one datagram
each: none arrives, in both versions.

Any client that closes its socket can cause this. So each port has a receiver thread, not an
asyncio endpoint.

## Read from the program, not measured

From docs/transport.md, not read again here:

- The client drops an unreliable number that is behind the one it expects (`0x146c664`). So a small
  reply gets a new number each time it is sent again.
- The client buffers a reliable packet that is ahead of a gap and never delivers it (`0x146c408`).
  So a fragment that has a number is never dropped.
