# Implementation notes

> Paths under `internal` and `cmd` are those of the Go server. Once it is removed, they are in
> the tag `go-final`.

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

## A log for reading and a log for querying are not the same log

The first version of the logging served someone watching a console. Every investigation since has
been the other job: correlating a saved log against a saved capture, hours later. Three things
followed from taking that second reader seriously.

**Per-packet output does not belong at the same level as decisions.** A quiet session is mostly
keepalives — 190 of 306 lines in one log were packet traces, 29 of them PINGs from an idle
connection. They now sit at a `TRACE` level below debug, so the default view is what the server
decided and the firehose is one flag away.

**A fixed filename destroys the evidence you are about to want.** The log was truncated on every
start, so the moment a session became interesting enough to compare against the previous one, the
previous one was already gone — while forty captures sat next to it. Logs are now per-run and share
the captures' stamp, which is also what identifies the two as halves of the same session.

**Text cannot be queried.** `ACB_LOG_FORMAT=json` makes a session's history a `jq` filter rather than a
read.

The counters are the same idea applied to the transport: the summary logged when a connection ends
states what happened on it, so "did anything go unacknowledged" is a number the server reports
rather than something to be counted by hand.

## Instrument the entry point, not the layer you happen to be in

The connection summary was wrong twice before it was right, both times because the counting was in
the wrong place, and neither would have been caught by a test that called the handler directly.

Counting inbound packets *before* dispatch missed the SYN, because the connection does not exist
until that packet opens it. Counting *after* dispatch missed the DISCONNECT, because handling one
removes the connection and logs the summary — so a later count had nowhere to go and would have been
too late to appear anyway. Both versions produced a plausible number that disagreed with the capture
beside it.

This is [the earlier lesson about tests](#tests-can-confirm-the-bug-instead-of-the-behaviour) in a
new place. The test that caught it drives a real UDP socket and sends the bytes a real client sent;
a test that called `HandlePacket` directly would have agreed with a version that never counted at
all, because the counting happens a layer above it.

## A name is not evidence

The settings archive was the largest unsolved thing in the project, and what kept it unsolved was a
string.

The engine's type table calls codec 2 `LZO2A`. That was taken at face value, and everything followed
from it: no Go implementation of LZO2A exists, therefore archives could not be compressed, therefore
they had to be served with stored chunks, therefore the client rejected them and the search moved on
to the contents. Weeks of the format being "blocked on a codec nobody has".

The routine at `0x10c6b48` is not any LZO variant. It is an LZSS — and one that had **already been
implemented byte-perfectly**, in a separate project, against this game's save data.

The evidence was there the whole time and pointed the other way:

- the save section header is the settings container header — same magic `0x1004FA9957FBAA33`
- same version, 1
- same compression byte, 2
- same maximum chunk size, `0x8000`
- the same Adler-32, seeded with zero rather than one, over the compressed bytes

Five independent structural facts against one label, and the label won for far too long. When the
token layouts were finally compared they agreed on every field: bit order, literal marker, both match
forms, the extended-length scheme and the end-of-stream marker.

**Weigh a name as the weakest evidence available.** A symbol in a table tells you what a slot was
called by whoever wrote the table, and a name can be stale, aspirational, or copied from the library
the code was cribbed from. What the routine does is a fact; what it is called is a claim.

The compounding error is worse than the original one. Having accepted the name, the project twice
concluded that a byte-perfect round trip was "probably unachievable" — reasoning about LZO in general
while a working, verified encoder for the actual format sat in a sibling repository.

## Two silent failures in the encoder

Both produce a stream that decodes without error and yields the wrong bytes, which is the worst kind:

- **The maximum distance is 8191, not 8192.** A distance of 8192 has a zero low field and a zero high
  byte, and the decoder reads that as distance zero — the end of the stream. The chunk stops early,
  no error, output simply short.
- **The extended length terminator must be strictly greater than 255.** A remainder of exactly 255 is
  the single byte `0xFF`. Emitting `0x00 0x00` makes the decoder take the final zero as another 255
  and the length runs away.

Thirty-four of thirty-seven chunks matched before these were found, which is exactly the state that
invites a conclusion about heuristics. They were not heuristics. **When output is nearly right,
suspect encoding before parsing choices** — a wrong choice costs bytes, a wrong encoding costs
correctness, and the two look alike in a size comparison.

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

## A field that "works" is not a field that is understood

Three values were copied from the reference server, produced working behaviour, and were still wrong:

- The value heading a statistics container was taken for an opaque tag to reproduce. It is the
  subject's **principal identifier**, and the client was being sent looking up a principal that does
  not exist. This only surfaced because a later call quoted it back, and the quickest way to prove it
  was to change the value and watch what the client asked about.
- The byte trailing each statistic value was taken for a **present flag**, on the reasoning that
  zeros made the client restart. It is a **variant type tag**. The reasoning was invention that
  happened to fit, because the value that means "present" is the same one that means "32-bit
  integer".
- Two further value groups were copied verbatim. Nothing reads them.

None of these could be settled by testing, because every one produced a client that behaved
correctly. They were settled by finding the code that reads the field. If the goal is to understand
the protocol rather than to elicit a behaviour, the binary is the only authority.

## What the reference cannot tell you

The PC community server is invaluable and got this project most of the way. But it is a different
platform and build, and three limits showed up:

- **`SonyNP` (0x53) does not exist in it at all.** Console-only protocols have no reference.
- **Its statistic names are its author's guesses.** Eight are `Unk` even there, and the `x2` suffixes
  some carry are unsupported. Repeating them as fact in documentation was a mistake.
- **It omits four privilege identifiers** the client's own enumeration defines.

Where the reference and the binary disagree, the binary wins. Where the reference is the only source,
say so.

## Timing is bounded on both sides

Fragment pacing has to be fast enough to meet the client's deadline and slow enough not to overrun
its buffer. A measured session shows the client requesting the settings archive and restarting 267 ms
later. At 2 ms per fragment a 43-fragment archive takes 86 ms and fits; at 6 ms it takes 258 ms and
does not.

Do not tune one side of that without checking the other.

A correction to the above, and a caution about measurement: the slow bound was originally described
as a client deadline, on the strength of a session where it restarted 267 ms after requesting the
settings archive. **The binary has no such deadline.** That interval matches the client's own
retransmission schedule, and the restart had another cause. A number measured once and explained
plausibly is not a finding.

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

## A wire format copied from another server, and a screen that stays blank

`News.GetNewsHeaders` was implemented from the PC reference server's field order and never displayed
anything. The symptom is the least helpful one available: the client asks for the count, asks for the
headers, accepts the reply, logs nothing, and draws nothing. There is no error to search for, because
from the client's side nothing failed -- it decoded a structure and got values it had no reason to
doubt.

This build's `NewsHeader` has the same field *count* and the same three strings as the reference, and a
different order: five `u32`s and one DateTime where the reference has four and three, and all three
strings at the end where the reference puts one in the middle. Everything from the fifth field on was
misaligned. Then, separately, the visible string is the *first* of the three and this server had put
the publisher name there.

**Two independent mistakes with one symptom.** Fixing either alone would have produced exactly the same
blank screen and made the other look disproven.

The lesson is not "don't use the reference server" -- it is a good starting point and its request
structures match this build byte for byte. It is that a structure copied from another implementation
is a hypothesis, and when a screen stays blank the hypothesis is what to test first. Reading the
client's decoder settled in minutes what a year of plausible field names would not have.

The regression test now walks the reply exactly as the client does and asserts nothing is left over.
A test that checks field *names* would have passed throughout.

## `strings` again: the same trap, a different encoding

`UPlayBrowser.ppu.elf` stores its identifiers as UTF-16**LE**, which cost a theory and a test run once
already. `EBOOT.elf`'s Scaleform keys are UTF-16**BE**, and this is worse, because a little-endian
search still *finds* them -- shifted one byte. The string looks correct in the output and its address
is wrong by one, so every cross-reference silently fails and the conclusion becomes "nothing reads
this".

Search both encodings, and when an address does not cross-reference, suspect the encoding before
suspecting the code.

## A field called "padding" that was an index

`gearbig` read the region between a BigFile's index and its first file, named it `Padding`, and wrote
it back untouched — with a comment saying nothing established what the original writer put there.

It is the name table: `count` CRC-32s of the entry names, ascending, then `count` bytes. The index is
sorted by that hash so the runtime can binary-search it.

Preserving it verbatim is right for every operation that does not change the entry count, which is why
this survived a long time: replacing a file's contents, patching bytecode, swapping a bitmap, all fine.
The moment a file was **added**, the table described the old set and every name past the insertion
point resolved to the wrong entry — silently, because the wrong entry is still a valid file.

Three things made it expensive to find:

- **The symptom was in a different subsystem.** Glyphs disappeared across the whole UI, so the search
  went to the font machinery: `DefineFontAlignZones`, the external `.ffd`, whether inserting a tag had
  shifted something. None of it was involved. The casualty was one entry out of twenty-one that
  misresolved, and it happened to be a font atlas page.
- **Every existing check passed.** The archive round-tripped byte-exact, re-encoded identically, and
  reported `named 122 of 122`. Name resolution uses the file list, which was correct; the *hash table*
  was not, and nothing looked at it.
- **A wrong conclusion got written down as a rule.** "A file added to the archive is never loaded" was
  recorded in the documentation, and a workaround built on it. The rule was a property of our packer,
  not the format. An earlier font failure was mis-attributed the same way.

The lesson is not "read the format more carefully" — it is that **a field you named after what you do
with it, rather than what it is, will eventually be wrong**. `Padding` described the handling. Nothing
about it described the content, and the comment admitted as much and moved on.
