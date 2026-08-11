# Implementation notes

Mistakes that cost real time, what they looked like from the outside, and how to tell them apart.
Most of these produced symptoms that pointed somewhere other than the cause.

## Log the server's decisions, from the first session

The single most expensive mistake. For nine test sessions the only evidence gathered was packet
captures, which show what crossed the wire but not what the server *decided*: which archive it chose,
whether it fell back, whether a handler errored, whether retransmission fired.

The call that was blocking everything had been printed to the console every single run:

```
WARN  UNIMPLEMENTED  protocol=UbiAccountManagement  method=3  callID=24   x9
```

Write a log file from the beginning. It answers questions faster than a capture, and the two together
answer questions neither can alone.

## The failure modes look nothing like their causes

Nearly every transport bug presented as a *content* problem, and several hours went into
investigating the settings archive while the actual fault was delivery.

| Symptom | Actual cause |
|---|---|
| Game hangs on the loading screen | A fragmented reply never completed |
| Client downloads an archive then restarts | Fragments were lost and never resent |
| Works on the first attempt, never after | Connection state carried across a reconnect |
| Instant error rather than a stall | A retransmission storm |
| Behaviour differs run to run with no change | Two responses interleaving |

**A client that receives your data and rejects it acknowledges the packets first.** If nothing is
acknowledged, it never saw them. That distinction separates a transport fault from a semantic one and
is visible in any capture.

## Transport faults found, in order

Each was real, and each was initially attributed to something else.

1. **No retransmission at all.** PRUDP is reliable; unacknowledged reliable packets must be resent.
   One session sent 645 fragments and never resent a single one of the 138 that were dropped.

2. **Acknowledgements matched on the wrong field.** Packets are tracked under the client's virtual
   port; an inbound acknowledgement carries that as its *source*, not its destination. Matching on
   the destination retires nothing, so everything was resent until it hit the attempt limit — 86
   sequences transmitted 946 times.

3. **Retransmissions sent as a burst.** Recreating exactly the overrun being recovered from. Pace
   them and cap how many go per pass, and apply the cap inside the queue rather than by truncating
   its result, or packets that were never sent still have an attempt counted against them.

4. **Concurrent fragmented sends.** The client repeats requests it thinks went unanswered, so two
   large responses ran at once, interleaving sequence numbers on one substream. Serialise them, and
   discard whatever is queued when a new one supersedes it.

5. **Acknowledgements sent with the wrong signature.** Every packet to the client carries the
   client's connection signature, and that applies to acknowledgements as much as to data. Echoing
   the incoming signature returns the client its own value, which it discards.

   This one is worth dwelling on, because it does not look like a transport fault at all. The client
   kept resending the same eight requests, which reads as an application-level retry loop — the same
   calls, the same call identifiers, forever. It is not. Those are PRUDP retransmissions, and eight
   is the client's window size. It was blocked, not looping.

   The tell is that `Secure.RegisterEx` reappeared every round. No lobby retry re-registers a
   station. When a repeat includes a call that logically happens once, the repetition is beneath the
   application layer.

6. **Stale state across reconnects.** The client reuses its address and port and renumbers from one;
   one session showed thirteen SYNs from a single endpoint. A SYN must reset that virtual port.

## Tests can confirm the bug instead of the behaviour

Three tests were written for retransmission and all three passed with a live bug present. The
acknowledgement test replayed the server's own outbound packet and read its destination port — which
happens to equal the tracking key — so it exercised the wrong field in a way that agreed with the
wrong code.

Construct the peer's message the way the peer would, and drive it through the real entry point.

## Prefer the reference over invention

Where a response was copied from the PC community server it worked. Where it was invented from a
plausible reading of the structure, it did not:

- Statistics returned as zeros, missing that each value carries a **present flag** the reference
  always sets. "All zeros is what a new account looks like" was wrong: the flag says whether a value
  exists at all, and a new account has present-but-zero statistics.
- A news channel invented rather than copied, including a class name of `UbiNewsChannel` where the
  reference uses `UbiNews`. The client may construct the object from that name.
- List-returning calls assumed to accept an empty list without checking. Correct for `News`, but not
  verified before shipping.

The reference server is known to get a real client into a lobby. That is worth more than a reading of
what a field ought to mean.

## Timing is bounded on both sides

Fragment pacing has to be fast enough to meet the client's deadline and slow enough not to overrun
its buffer. A measured session shows the client requesting the settings archive and restarting 267 ms
later. At 2 ms per fragment a 43-fragment archive takes 86 ms and fits; at 6 ms it takes 258 ms and
does not.

Do not tune one side of that without checking the other.

## Working directory matters more than expected

A relative store path resolved against the working directory alone meant running the server from a
different folder silently served empty settings, with the client's only symptom being a return to the
menu. Resolve relative paths against the executable's directory too, and **state at startup what was
found**, so a misconfiguration is visible before a session rather than after it.

## Experiments are only as good as the layer beneath them

A full ladder of settings-archive experiments — the original, trimmed, rebuilt from XML, empty
blocks, no blocks — was run while the transport was dropping fragments. Every result was
uninterpretable, and a whole line of reasoning was built on them.

Before drawing conclusions from an experiment, confirm the layer underneath is sound. Zero
unacknowledged packets is a cheap thing to check first.
