# PRUDP, the transport

Quazal's reliable datagram layer. Everything above it rides on this.


> **Which binary these addresses are in.** Every PRUDP address below is a **runtime** address in the
> disc's `mp_scimitar_fin.elf` (file offset = runtime − `0x10000`). It is not `EBOOT.elf`, and the
> document did not say so. The Quazal transport is the same library code in all of them, so the
> findings carry across builds; the addresses do not. The single-player and browser equivalents of the
> signature function, for instance, are `0x6dadb8`, `0x6dd090` and `0x3074c0` — byte-identical
> instructions at three different places.

## Endianness

**Little endian**, including on the PlayStation 3, which is a big-endian machine.

This is confirmed, not assumed. The client sends `0c 00` followed by an online ID of eleven letters and a NUL:
twelve is exactly that string's length including its terminator. Read big endian the length would be 3072.

The one exception is the PlayStation Network ticket, which is Sony's format and is big endian inside
Quazal's little-endian wrapper.

## Ports

| Protocol | Port | Purpose |
|---|---|---|
| TCP | 80 | Online configuration, see [bootstrap.md](bootstrap.md) |
| UDP | 21030 | Authentication |
| UDP | 21031 | Secure Rendez-Vous services |

The secure port is conventionally the sandbox port plus one. Both are announced by the configuration
service, so they are not fixed by the client.

## Packet layout

Every packet begins with ten bytes:

| Offset | Size | Field |
|---|---|---|
| 0 | 1 | Source virtual port |
| 1 | 1 | Destination virtual port |
| 2 | 1 | Type in bits 0-2, flags in bits 3-7 |
| 3 | 1 | Session identifier |
| 4 | 4 | Signature |
| 8 | 2 | Sequence identifier |

Then, conditionally and in this order:

| Present when | Size | Field |
|---|---|---|
| Type is SYN or CONNECT | 4 | Connection signature |
| Type is DATA | 1 | Fragment number |
| Flag `HAS_SIZE` is set | 2 | Payload length |

Then the payload, then one byte of checksum.

Without an explicit length the payload runs to the checksum byte, which is only resolvable when the
packet is last in its datagram. **Several packets may share one datagram**, laid end to end, so a
reader that stops after the first will silently drop traffic.

### Types

```
0 SYN          3 DISCONNECT     6 ROUTE
1 CONNECT      4 PING           7 RAW
2 DATA         5 USER
```

The names above 4 come from the client's own packet-name table, the jump table at `0x14569e8` whose
targets run `0x1456adc`–`0x1456b68`. Type 5 was previously recorded here as `NATPING`, which the
binary does not support.

`RAW` is not merely an unusual type but a different framing: `0x1455e40` skips header serialisation
for it entirely and `0x1455d00` skips the size flag. This server neither sends nor expects 5, 6 or 7.

### Flags

```
0x01 ACK        0x08 HAS_SIZE
0x02 RELIABLE   0x10 V
0x04 NEED_ACK
```

(Positions within the flag nibble; on the wire these sit in the top five bits of the type/flags byte,
so `V` is `0x80` of that byte.)

`V` is the only name the binary gives the last one: Quazal's packet formatter at `0x1456800` prints
one letter per flag — `R`, `A`, `W` — and prints this one as `V`. It does not change a packet's
layout. Its sole effect is at `0x145d338`: when a per-stream setting is enabled and several packets
are coalesced into one datagram, packets carrying it accumulate into a different buffer from those
without. We never set it, and ignoring it on receive is correct.

### Virtual ports

A virtual port packs a stream type in the high nibble and a port number in the low nibble.

```
 0 Unused      3 RVSec     6 SessionDiscovery
 1 DO          4 SBMGMT    7 NATEcho
 2 RV          5 NAT       8 Routing
```

These are the client's own strings, contiguous at `0x1d31408`–`0x1d31468`. Nine names, and no more:
entries this document used to carry beyond them — `Game`, `RVSecure`, `Relay`, and the `OldRVSec`
spelling — are attested nowhere in this binary and came from elsewhere.

The packing is confirmed from the other direction too. The client assembles a virtual port byte at
`0x1443170` as `(stream << 4) | sid`, taking both from the station URL it was given, which is why
every port we see is `0x3n`: stream 3, the secure stream, with the port in the low nibble.

RMC travels on stream type 3, `RVSec`. The ports seen are 14 and 15, and they are **independent
connections over one socket**, each with its own sequence numbering, signature and session
identifier. The client opens both. **The numbers are not roles.** This document used to say port 15
is the player and port 14 is telemetry; the capture of 2026-08-23 09:39
(`ref/captures/20260823-093904-rdv.acbcap`) refutes that — one player's game ran its entire ticketed
session on port 14 after a reconnect, telemetry included. Which number a substream gets is the
client's per-boot choice, so per-port state must be keyed by the number observed on the wire, never
by an assumed role.

## Checksum

One byte. The four-byte "enhanced" variant belongs to a much older SDK revision and is not used by
any Quazal title anyone serves.

```
sum   = the buffer summed as 32-bit words, truncating
folded = the four bytes of sum added together
trailing = any bytes past the last whole word
result = folded + trailing + seed
```

All arithmetic truncates to eight bits. Because folding a word sum into one byte makes this a sum
modulo 255, it cannot distinguish a `0x00` byte from a `0xFF` one. That is a weakness of the design,
not of any implementation; reproduce it faithfully or the client rejects everything.

### The seed

The seed is the byte sum of the title's access key on the secure stream, and **zero on every other
stream** — including the duplicated-objects stream that carries gameplay.

Brotherhood's access key is `HgBfd54p`, giving a seed of **`0x94`**.

That value has never been observed directly; it is derived. The rule is corroborated by three other
titles whose key and constant are both known independently:

| Title | Access key | Seed |
|---|---|---|
| Ghost Recon Online | `8dtRv2oj` | 0xE3 |
| Driver: San Francisco | `w6kAtr3T` | 0xC6 |
| Splinter Cell: Blacklist | `yl4NG7qZ` | 0xB0 |

`0xE3` is a particularly good witness: it appears as a commented-out constant in the PC community
server, inherited from a Ghost Recon codebase, and falls straight out of Ghost Recon's own key.

Confirmed in practice: 219 packets across two sessions all verified with `0x94`, none failed.

## Payload

On the secure stream the payload is **RC4 encrypted** with the key `CD&ML`. A fresh cipher is keyed
per packet; RC4 is symmetric so the same routine encrypts and decrypts.

That key is the same one the PC build uses, which was not a foregone conclusion: the literal appears
nowhere in the PS3 binaries. Confirmed by recovering every encrypted payload in a capture with it.

Inside the decrypted payload:

```
u8   compression count   zero means stored, anything else means one zlib stream
...  the body
```

Handshake packets and NAT probes are exempt: a SYN carries its payload in the clear because no key
has been agreed, and NAT probes are handled by the transport rather than a service.

## Connection lifecycle

```
client  SYN         NEED_ACK
server  SYN         ACK       + our connection signature
client  CONNECT     RELIABLE|NEED_ACK
server  CONNECT     ACK       + the challenge answer
client  DATA        RELIABLE|NEED_ACK   RMC calls from here on
```

A reply mirrors the virtual ports, echoes the session and sequence identifiers, and sets `ACK`.
Acknowledgements are never themselves acknowledged.

**The client carries the connection signature of the server's SYN back** in the signature field of its CONNECT, and in
every packet after it. All 1,159 CONNECTs in `ref/captures` do. So the server can tell by a CONNECT whether its sender
got the answer to the SYN, and [needs no place before that](#places-for-connections). The value itself is ours to choose:
the Go server counted up from `0x12345678`, and this one takes a keyed hash of the address and the time
(`src/acb/prudp/offers.py`). No server was seen to offer a value with the highest bit, so it is never set.

**An acknowledgement carries the same signature as a data reply** — the client's connection
signature, taken from its CONNECT. Echoing back the signature that arrived sends the client its own
value, which it discards. It then never retires the request being acknowledged, resends it on a
timer, fills its outstanding-packet window at eight, and can issue no further call. See
[implementation-notes.md](implementation-notes.md); this is easily mistaken for the application
layer looping.

### How a connection ends

Two ways, and the server treats them as one path with two triggers:

- **DISCONNECT** — the client's own goodbye. It is acknowledged and the connection is removed.
- **Silence** — nothing at all for 60 seconds. That is fixed, and there is no setting for it. The server looks every
  10 seconds. The crash path is this one: a client that is killed, or an emulator that is closed, sends nothing.

Both end in the event `connection.closed`, with the reason `disconnected` or `silent`. It is a warning if a reply was
still waiting to be acknowledged. If the player was registered on this connection, `player.offline` follows: at `WARNING`
if a session ended or was left, or else at `INFO`. After a DISCONNECT it is always `INFO`.

A silent end is not rare: the client re-runs its **Tracking telemetry login on a cycle** — observed every 40 to 100
seconds per console in a log of the Go server (2026-08-25, 02:55–03:00) — and each cycle is a few packets on the login
port that never say DISCONNECT, recreated under the same address and virtual port the next time around.

The threshold is a measurement, not a guess. The client keepalives with a PING every **10.03 s** at
the median, across every capture in `ref/captures`
([the measurements](../research/notes/2026-12-24-transport-measurements.md)), and the
longest silence any connection *survived* is **20.02 s** — one missed ping slot. Every longer gap on
record, 31 s and up, was ended by a SYN or a DISCONNECT: a client restart or a goodbye, not a live
connection. Sixty seconds is three times the worst observed live silence.

Note the disagreement with the binary: the settings table at `0x146ba30` says the ping interval is
1000 ms (see the reliability table below), and the wire says ten seconds. Which layer multiplies it —
or whether that field is something else — has not been traced; the measurement is what the 60 seconds are
built on.

Both endings converge on the same cleanup. A registration belongs to the connection that made it, and ends with it. If
the player has registered again on a newer connection since, nothing happens to the sessions, so a silent orphan does
not tear them out from under a reconnect. Otherwise the player leaves every session. See [services.md](services.md)'s
"Reaping" section for what that removes and why.

The one way the 60 seconds can be wrong is a client alive but unreachable for over a minute. Under an
emulator that is a *paused* emulator; on resume the game believes it is in a session the server has
dropped, which presents exactly like the [server-restart symptom](#after-a-server-restart) and heals the same way, by the
client re-bootstrapping.

### Places for connections

**A SYN takes no place.** Anybody can send one, also from an invented address. The server only answers it, and keeps
nothing. The CONNECT takes the place, and it has to carry the signature from that answer, which only a real address
receives. The signature is good for 2 to 4 minutes; the client repeats its CONNECT for about 65 seconds.

- **While fewer than 1,024 connections are open** on the port, a CONNECT without this signature gets a place too. That is
  for a game whose SYN was answered just before a restart of the server, or whose router gave it another port between
  the two packets. From then on it gets no answer, and the log has
  `connection.without_offer`. So invented addresses can take half of the places and not more.
- **An address that never received anything from the server may be invented.** That is one without a connection, and one
  whose CONNECT came without the signature. It is served, but after all others, until its next SYN and CONNECT. A login
  ticket does not change that, as whoever has one can show it from any number of invented addresses.
- **What goes to such an address is sent last,** and no more than 512 small packets of it wait on a port. In a flood of SYN
  packets the replies to players would otherwise wait behind them. Who gets no answer sends the SYN again. One IP
  address has at most 128 of the 512 and no more than are still free, and they take turns, so a few addresses do not keep
  the answers from others.
- **What comes from such an address waits apart from the rest,** see [whose packet is next](#whose-packet-is-next).

Each UDP port has 2,048 places for connections, and 128 of them for one IP address. A console had at most 14 different
connections in a whole capture. When all are taken, one connection gives way to the new one. It ends as after a
silence, with its session, and the log has `connection.closed` with the reason `gave way`.

- **A player never gives way:** a connection on the secure port whose CONNECT proved a login ticket of this server.
  Of each player that is true for the 8 connections that proved it last. An older one can give way, like one
  that made a call, and stays so when a newer one ends.
- **`Tracking` (105) is no player,** as all consoles share it. A ticket for it protects nothing.
- **Of the others the one goes that was silent longest.** First come those whose address may be invented, as above, then
  those that never made a call. While these
  have less than half of the places, those that did make one come first, so that a newcomer, who has yet to
  make a call, finds a place.
- **On the login port every connection can give way,** also after its Login. A console needs it for seconds
  only.
- **If only players are left,** the SYN or CONNECT gets no answer, and the log has `connection.no_place`. The game
  sends it again.

So who shows one login ticket from many addresses keeps 8 places, and the others give way to newcomers.

What this does not stop: a Login needs no password, so who signs in with many names gets a ticket for each, and with
that 8 places. All places take 256 names. One IP address can make 20 new ones in an hour, and names stay, so with
many addresses or in half a day all can still be taken. Then no newcomer gets in, for as long as it goes on.

Nor does it stop somebody who knows a player's name and signs in as that player from other addresses. 8 newer
connections with such a ticket take the protection from the player's real one. It can then give way, and a flood that
fills the port makes it do so: the player loses the connection in the middle of the game. All other players who are in
stay in.

### Whose packet is next

One thread answers all players. When more comes than it can do, the packets wait, and each UDP port sorts them into
three kinds (`src/acb/prudp/arrivals.py`):

| Kind | Places to wait | Part of the time if all three wait |
|---|---|---|
| of an address with a connection that received something from us | 4,096 | 70 % |
| of an address without a connection, such as a newcomer | 256 | 20 % |
| of an address that has a connection but may be invented | 256 | 10 % |

- **What one kind does not use is for the others.** So however busy the players are, a newcomer gets in, and however
  many strangers knock, the players go on.
- **Among the players the IP address goes first that used least time lately.** What it used counts for half after about
  40 seconds. So a few addresses with costly calls wait for each other, and everybody else goes before them. This is
  about the address without its port, so consoles behind one router share a turn.
- **Packets of one address are taken in the order in which they came,** also if it gets a connection or loses it
  meanwhile: what comes next waits with what is there already.
- **An address gets no place if it has 1,024 already, or as many as are still free.** So one address can take half of the
  places of its kind and not more. What finds no place is dropped, and the game sends it again.

### What the server does by itself

Every 100 ms it sends again what is late, and every 10 seconds it closes the connections that were silent for a minute.

- **Each of the two ends once it has taken 30 ms on a port.** What it does then is still finished: in all it took up to
  45 ms on our PC, and longer when that was busy. The rest goes on 100 ms later. The addresses take turns, so everybody
  has one: with 2,000 addresses that acknowledge nothing, about every 3 seconds. The first of each IP
  address comes before the second of any, so many ports of one do not hold up the others. An address that begins its
  connections anew neither gets ahead nor loses its turn. Without a flood all are done at once.
- **What is sent again counts for the budget of its IP address,** like a packet from there.

### What waits to be sent

One thread of each UDP port sends (`src/acb/prudp/udp.py`). What is short goes at once: acknowledgements and small
replies. Long replies go out in pieces with a pause between them. What is for an address that may be invented goes
last.

- **Each IP address has its turn with 16 of its short packets,** so one that causes many does not hold up the others.
- **Of a long reply each port of a client gets one packet, then comes the pause.** At most 16 ports of one IP address have
  their turn before it, so many ports of one do not hold up what others get.
- **At most 4,096 short packets wait on a port, and 1,024 for one IP address,** which gets no more than are still free.
  What finds no place counts as lost. That does no harm: the game repeats a request that was not acknowledged, and the
  server repeats a reply.

### What waits for an acknowledgement

The server keeps each reply until the client has acknowledged it, to send it again if it was lost. A client that asks
for much and acknowledges nothing would fill the memory with that. So what waits has limits
(`src/acb/prudp/kept.py`). They are about the memory that it takes: each packet counts as 512 bytes more than it has, or
many tiny replies would take far more than the limit. A long reply that still waits to be sent takes up to twice as much:

| For | Limit | Why so much |
|---|---|---|
| one connection | 208 KB | the longest reply on the way to the menu, the settings, counts as 51 KB |
| all connections together whose address may be invented | 3 MB | only a flood has many, or a restart of the server |
| all of one UDP port | 16 MB | 50 players who fetch the settings at once need a sixth |

- **At the limit a request is dropped before it is acknowledged,** so nothing is lost: the game sends it again by itself,
  up to 20 times, and it is carried out as soon as less waits. The log has `connection.too_much_waiting`. One reply may
  be longer than the limit; only the next request waits for it then.
- **When all together have too much,** a request of a connection whose address may be invented is dropped, and so is one
  from the IP address that has most. For anybody else a connection is closed to make room, with the reason `too much
  waited for its acknowledgement`: first one whose address may be invented, then the one with most at the IP address
  that has most. So a player with a slow line keeps a download while somebody else collects them.

### What else a connection leaves here

- **Parts of a request that is not complete:** 16 KB and 32 parts on each connection. A request of the game had 2 at
  most, and the longest that the server takes has 18. With more the connection is closed, and the game signs in again.
- **Login tickets** stay for ten minutes, and anybody gets one for a Login. The server keeps 256 for each IP address
  and 32,768 in all (`src/acb/prudp/tickets.py`). An address that asks for more loses its oldest. It gets no more than
  are still free, so there is room for the others. A console needs 2 or 3, and uses them within seconds.

### The connection signature is our own address

There is no secret in it, and nothing per-session. The client computes the value it will accept from
the address the datagram arrived from, in four instructions:

```
slwi r5,r5,16 ; or r5,r5,r4 ; clrldi r3,r5,32 ; blr        (udp_port << 16) | ipv4
```

at `0x1422410`, which ignores its own `this` argument. Confirmed against captures: `127.0.0.1:21030`
gives `0x7f260001` and `:21031` gives `0x7f270001`.

So the server can compute what the client expects **with no stored state at all**, which is what makes
a restart survivable. The server does, from `server.address` and the port. It compares the client's own value in the
CONNECT against it and warns on a mismatch with `connection.other_signature` — the one thing that breaks the derivation
is a source address differing from what the bootstrap advertised, on a multi-homed host or a wildcard bind.

Three gates decide whether a packet is looked at, and failing any of them means **silent discard** —
no timestamp, no counter, no reply, indistinguishable from the packet never arriving:

| gate | where | what it checks |
|---|---|---|
| signature | `0x146ca9c`–`0x146cacc` | the address-derived value above. SYN and USER are exempt |
| session id | `0x146c3ac` | matches the one stored at CONNECT. A CONNECT with a new one raises `0x80050009` and closes |
| sequence | `0x146c664` unreliable, `0x146c408` reliable | behind the expected number is dropped; ahead of a reliable gap is buffered and never delivered |

DISCONNECT, PING, SYN and CONNECT are dispatched off the type table at `0x146c398` with **no sequence
check at all**.

### After a server restart

The console keeps talking to a session that existed a moment ago. It is not confused about the
session — it has no per-session state to be confused about — it is discarding our replies at the
first gate, because the signature we stamped was the previous process's.

The server notices: a DATA or PING packet for a connection that it does not have is one of these, and it is
**dropped rather than answered**, logged once per address and virtual port as `connection.not_open`. Why it is dropped
rather than acknowledged:

- The client gives up after exactly **20 attempts** (`0x146bb90`) and re-bootstraps about ten seconds
  later, recovering in roughly 40 seconds unaided — but only while it is still retransmitting. An
  acknowledgement it cannot act on stops that, and there is no call deadline above this layer, so the
  self-heal would become a permanent hang.
- A client that **waits at the multiplayer menu** has nothing to retransmit but its `PING`. In [live test 1](../research/notes/live-test-1.md)
  (2026-12-24, two restarts) it sent five and four of them, 10 s apart, went to
  single player by itself, and signed in 88 and 79 s after the server was back.
- Nobody could be told the answer. In the Go server, which at first ran such calls, one was carried out twenty times,
  once for each retransmission. Those were reads; a handler that spends units or writes a save would have applied it
  twenty times to a session that will never see the answer. On an open connection this server carries out a
  request that comes again only once.

### The CONNECT challenge

The CONNECT payload, once decrypted:

```
u32  ticket body length
...  ticket body        opaque to the client; forwarded from its Kerberos ticket
u32  sealed length      counts the trailing HMAC as well as the ciphertext
...  ciphertext         RC4 under the session key, sealed length minus 16 bytes
16   HMAC
```

The ciphertext decrypts to three 32-bit values: principal identifier, connection identifier, and a
challenge. The server proves it holds the session key by replying with `challenge + 1`, framed as a
length-prefixed 32-bit value:

```
u32  4
u32  challenge + 1
```

On the authentication port the client sends CONNECT with **no payload at all**, so no challenge takes
place there. Only the secure port challenges.

## Reliability

This is the part most easily got wrong, and getting it wrong produces symptoms that look like
anything but a transport fault.

**Every reply must be retransmitted until acknowledged.** The client never repeats a request that was
acknowledged, so a reply that is lost once is lost for good, and the game waits for it forever. That holds for a reply
that fits in one packet, too. An earlier text here said that such a one recovers on its own, because the client repeats
the request; it does so only while the request itself is not acknowledged. The Go server sent it once.

Working parameters (`src/acb/prudp/outbox.py`, `src/acb/prudp/transport.py`):

- Resend after **300 ms** without an acknowledgement. Each later wait is 300 ms longer than the one before, as the
  client's waits grow too
- Give up after **10** attempts, which take 20 seconds. **The connection is then closed**, so
  that the client gives up too and signs in again. Only a call of the server's own is forgotten without that
- Examine the queue every **100 ms**
- Send at most **8** per pass and address, those of a long reply paced
- A small reply that is sent again gets a new sequence number, as the client drops an unreliable number that is behind

**What the client itself does**, now read out of the binary rather than inferred. Its own defaults
are built at `0x1422788` and are per stream type:

| | Value | Enforced at |
|---|---|---|
| Outstanding reliable packets | **8** | `0x14544cc`, `0x145451c` — send while `size > seq - base` |
| First retransmission | **250 ms**, as a round-trip *seed* | `0x1422d7c` sets `srtt = 250 × 8` |
| Later retransmissions | `((srtt >> 3) + (rttvar & ~3)) × attempts × 1.25` | `0x146b3c0` |
| Attempts before the connection is declared dead | **20** | `0x146bb90` |
| Ping interval | **1000 ms** — but the wire shows **10.03 s**; see "How a connection ends" | `0x146ba30` |
| Silence before disconnect | **5000 ms** | `0x146b9e0` |

So our window of 8 is right. Our 300 ms resend is close enough to the client's own 250 ms seed, and
our limit of 10 attempts is *stricter* than the client's 20 — which is a choice, not a mismatch.

The waits have to grow, though. With 300 ms each time the server gave up after 3.3 seconds, and in live test 2 a
console stood still for 3.8 seconds while the menu loaded. It acknowledged everything 0.4 seconds after its connection
was closed.

The maximum fragment size is **not** in the binary: the fragmenter `0x146d2a8` takes the chunk size
from a virtual call at vtable offset 112 (`0x146d610`) that was not resolved, and neither `963` nor
`0x3C3` appears as an immediate anywhere. **963 remains an observation.**

There is no RMC-level call deadline either; `CallContextRegister::CheckExpiredCalls` (`0x145a608`)
only sets a 100 ms poll period. And none of these numbers is configurable from the bootstrap — the
settings table is written once from compiled-in defaults and no named setting exists for any of
them. Addresses and confidence in [field-semantics.md](field-semantics.md).

**Pace everything.** The receiver is an emulated console whose socket buffer drains only when the
game next runs, so a burst overruns it. Both the original send and retransmissions need spacing.

**The rate is bounded on both sides in practice**, though only one bound is a real limit. Sending too
fast overruns the receiver, which is genuine. Sending too slowly was originally described here as
missing a client deadline, on the strength of a session where the client requested the settings
archive and restarted 267 ms later; the binary shows no such deadline. That 267 ms is consistent with
the retransmission schedule above rather than with a timeout, and the restart had a different cause.

What is measured and still useful: at 2 ms per fragment a 43-fragment archive takes 86 ms and works;
at 6 ms it takes 258 ms and did not. Treat the fast end as the constraint and 2 ms as a value known
to work, rather than as a deadline being met. `server.fragment_pace_ms` sets it, 2 by default.

**Two fragmented messages must never interleave on one connection.** Their sequence numbers share one
counter, and the client reassembles the mixture. So a long reply is numbered and sent after the one before it, to the
end. **It must not replace the one before it either:** the client keeps a reliable packet that is ahead of a gap and never
delivers it (`0x146c408`), so a fragment that is dropped once it has a number stops the connection. This document used to
advise to discard what is still queued, and the Go server did.

### Sequence numbering

One independent counter per (virtual port, reliability) pair, all starting at one — with the usual
two ports that is four counters:

```
port 15  unreliable      port 14  unreliable
port 15  reliable        port 14  reliable
```

Drawing a reliable packet's number from the unreliable counter leaves the client waiting for a
number that never arrives.

An acknowledgement is matched by the **client's** virtual port, which arrives as the packet's
*source*. Its destination is the server's own port, identical for every connection, and matching on
that retires nothing.

### Reconnection

The client reuses the same address and port across restarts — one session showed thirteen SYNs from a
single endpoint — and begins numbering at one each time.

**A SYN must reset that virtual port**: sequence counters, signature, and anything queued for
retransmission. Carrying state over means everything sent afterwards is numbered far ahead of what
the client expects, and it discards all of it.

The reset is at once, and the new connection begins with the CONNECT. So a SYN in the name of a player's address and port
still ends that connection, as before.

Reset only the port named in the SYN. Each virtual port's connection restarts independently.

## Fragmentation

Messages longer than **963 bytes** are split. Fragments carry the `RELIABLE` flag and are numbered
from one, with the **final fragment numbered zero** to mark the end.

Note that a fragment's payload on the wire is 964 bytes, not 963: the compression count byte is added
when the payload is sealed.
