# Capturing the first session

The goal of this run is not to get the game online. It is to answer the two questions the binaries
cannot: the **header byte order** and the **RC4 key** for secure-stream payloads. Both are settled by
looking at real packets.

Run the server on **Windows**, alongside RPCS3. Running it under WSL adds a network hop and an extra
address to reason about for no benefit.

## 1. Build

From WSL, both binaries — the bootstrap only reaches the client through `uplayserver`, and the PRUDP
traffic this capture is actually for only reaches it through `acbserver`, so both have to be running:

```
GOOS=windows GOARCH=amd64 go build -o bin/acbserver.exe ./cmd/acbserver
GOOS=windows GOARCH=amd64 go build -o bin/uplayserver.exe ./cmd/uplayserver
```

The results are at `F:\ClaudeHole\acb_server\bin\acbserver.exe` and `...\bin\uplayserver.exe`.

## 2. Start the server

Two processes, two command prompts. `uplayserver.exe` needs an **Administrator** prompt — binding
port 80 requires it; `acbserver.exe` does not, since 21030/21031 are unprivileged:

```
cd F:\ClaudeHole\acb_server
bin\uplayserver.exe -advertise 127.0.0.1
```

```
cd F:\ClaudeHole\acb_server
bin\acbserver.exe -advertise 127.0.0.1 -capture ref\captures
```

`acbserver.exe` prints the checksum base it derived from the access key (`0x94`) and the exact RPCS3
setting to apply. If port 80 is already taken, find the owner with `netstat -ano | findstr :80`.

Use `-advertise 127.0.0.1` on both when RPCS3 is on the same machine. For a real console or another
host, pass that machine's LAN address instead — and pass the *same* address to both, since
`uplayserver`'s bootstrap reply is what tells the client where `acbserver` is.

## 3. Point RPCS3 at it

**Settings → Network**:

| Setting | Value |
|---|---|
| Internet enabled | `Connected` |
| IP swap list | `onlineconfigservice.ubi.com=127.0.0.1` |
| PSN status | `RPCN` or `Simulated` |

The IP swap list intercepts the hostname at the `sys_net` resolver, which is why no binary patching
is needed. Nothing else in the game's configuration has to change.

Optionally set **Settings → Advanced → Log** `sys_net` to `Trace` to see the resolution happen from
the emulator's side.

## 4. Run the game and read the output

Boot Assassin's Creed Brotherhood and enter multiplayer. Expect, in order:

1. `online config requested` — the client found us instead of Ubisoft. The bootstrap works.
2. `first datagram received, analysing wire format` — the client is speaking PRUDP to us.
3. `wire format candidate` lines, one per byte order.

### Reading the analysis

**Checksum base.** `checksum base confirmed against live traffic` means the derived `0x94` is right
and the access key extraction is correct. If it instead reports a disagreement, the observed value is
the truth — pass it through and reopen the question of which access key this build uses.

**Byte order.** If both orders are marked plausible, the datagram was too small to distinguish them,
and the server says so. Keep playing: a datagram carrying several packets, or one with an explicit
payload size, will eliminate one of them. Little endian is expected even though the PS3 is a
big-endian machine, because Quazal serialises little endian on every platform.

**RC4 key.** Once the client sends a CONNECT with a payload, run the analyser over the capture.
`CD&ML` is what the PC server uses for this title, but that literal does not appear anywhere in the
PS3 binaries, so it may well be wrong here. A correct key is unambiguous: the decrypted payload
begins with a compression count that is either zero, with the rest stored verbatim, or non-zero, with
the rest a valid zlib stream. A wrong key essentially never satisfies either.

## 5. What to keep

Captures land in `ref\captures\` as `<timestamp>-auth.acbcap` and `<timestamp>-rdv.acbcap`. Records are
flushed as they are written, so a capture stays valid even if the emulator or the server is killed.

Keep the files. They are the regression corpus: once the format is settled they get replayed against
the server in tests, which is what stops a later change from silently breaking the handshake.

## Troubleshooting

**Nothing is logged at all.** The client never reached us. Check the IP swap list spelling, confirm
`Internet enabled` is `Connected`, check Windows Firewall is not blocking inbound UDP on 21030 and
21031 or TCP on 80, and confirm both `acbserver.exe` and `uplayserver.exe` are actually running.

**The config service is hit but no UDP follows.** The client did not accept the configuration.
Compare the served JSON against `docs/bootstrap.md`; the client's reader scans for the exact literals
`"Name":"` and `","Values":[`, so stray whitespace breaks it.

**Checksum mismatches on every packet.** Either the base or the byte order is wrong. The analysis
lines say which, and the observed values take priority over anything derived.
