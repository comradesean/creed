# Recording the traffic

The server can write every datagram between it and the consoles to a file. That answers what a log
cannot: what exactly the game sent. It is off by default, because **the file holds passwords, tickets
and names**. Turn it on for one question and off again.

The first recordings were made with the Go server, in 2026-08, to settle what the binaries could not:
the byte order of the header and the RC4 key. Both are settled, see [What the first recordings
showed](#what-the-first-recordings-showed). The server and its settings are described in
[Running the server](running.md).

## 1. Turn it on

In `acb.toml`, under `[server]`:

```toml
traffic_log = true
```

Start the server anew. The file is `traffic.acbcap` in the folder of the run, which is
`runs\<start>`. Each start begins a new one. The folders `runs` and `ref\captures` are not in git.

## 2. Point RPCS3 at the server

[Bootstrap](bootstrap.md#redirecting-under-rpcs3) has the three network settings. The IP swap list
intercepts the hostname at the `sys_net` resolver, which is why no binary patching is needed. Setting
**Settings → Advanced → Log** `sys_net` to `Trace` shows the resolution from the emulator's side.

## 3. Play, and read the recording

Boot the game, enter multiplayer and do what the question is about. Then:

```
.venv\Scripts\python -m acb decode runs\<start>\traffic.acbcap
.venv\Scripts\python -m acb decode runs\<start>\traffic.acbcap --protocol 0x2A --method 7
```

The first lists every call with its body as hex, the second only the searches for a session.
[The reference](protocol/reference.md) says what the bytes of each call mean. **The output is as
private as the file.** Before a body goes into a note, replace the names in it.

A test finds recordings in `ref\captures`, or in the folder that the environment variable
`ACB_CAPTURES` names, and reads them all:

```
.venv\Scripts\python -m pytest tests/messages
```

## 4. What to keep

Keep a recording that shows something new: copy it to `ref\captures`. They are the regression corpus,
which the tests replay against the server. That is what stops a later change from silently breaking
the handshake.

**The server never removes a run with a recording.** It deletes the logs of old runs by itself, but such a
folder stays whole ([Logging](logging.md#what-is-deleted-and-what-is-kept)). Its file holds passwords and
tickets, so delete the folder by hand when you no longer need it.

A record is written as soon as its datagram comes or goes. So a recording stays readable up to its
last complete record even if the emulator or the server is killed.

## What the first recordings showed

- **Byte order: little endian**, even though the PS3 is a big-endian machine, because Quazal
  serialises little endian on every platform. A small datagram fits both orders. One that carries
  several packets, or a packet with an explicit payload size, fits only one.
- **The checksum base is `0x94`**, as derived from the access key
  ([Transport](transport.md#the-seed)).
- **The RC4 key is `CD&ML`**, as on the PC, though that literal does not appear anywhere in the PS3
  binaries. A correct key is unambiguous: the decrypted payload begins with a compression count that
  is either zero, with the rest stored verbatim, or non-zero, with the rest a valid zlib stream. A
  wrong key essentially never satisfies either.

The Go server analysed the first datagrams by itself and logged which reading fits. The Python server
does not: it knows the answer.

## If nothing arrives

- **Not even the online configuration is asked for** (no `web.request` in the log). The
  game never reached the server. Check the spelling of the IP swap list, that `Internet enabled` is
  `Connected`, and the firewall ([Open the ports](running.md#open-the-ports)).
- **The configuration is asked for but no UDP follows.** The game did not accept it. Compare the JSON
  with [Bootstrap](bootstrap.md#the-response): the game's reader scans for the exact literals
  `"Name":"` and `","Values":[`, so stray whitespace breaks it.
