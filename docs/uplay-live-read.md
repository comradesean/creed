# Reading the overlay's boot state live

Static analysis has taken the login problem as far as it goes. What is left is a runtime question:
**where does the boot sequencer actually stop, and what is in the two bytes that gate login?**

Three outcomes are possible and they call for completely different work, so guessing between them is
the expensive mistake:

| `currentStep` | `RVOS+0x84` | what it means | what to do next |
|---|---|---|---|
| 4 | 1 | parked polling; the login job never finished | find which of the job's two calls never completes |
| 10 | 3 | the job reported failure | the failure code says why; read it |
| 10 | 2 | the job succeeded but `+0x8A` was clear at the transition | the bug is between job completion and the indirect store |

## What to read

RPCS3 exposes a GDB stub. Enable it (`Debug -> Enable GDB server`), then attach while the overlay is
on screen:

```
gdb
target remote 127.0.0.1:2345
```

Guest addresses are readable directly. Start from the application singleton and walk down:

```
# the singleton pointer, held in the global at 0x50868C
x/wx 0x50868C
# -> call it APP

# the boot sequencer is APP+8; the RendezVous services object is APP+0x18
x/wx APP+8            # -> SEQ
x/wx APP+0x18         # -> RVOS

# the two fields that decide everything
x/wx SEQ+0x24         # currentStep   (4 = login, 8 = error branch, 10 = finished)
x/wx SEQ+0x28         # stepStatus    (0 not started, 1 running, 2 ok, 3 failed)

x/wx RVOS+0x84        # login status  (1 pending, 2 success, 3 error)
x/bx RVOS+0x8A        # the login gate -- 0 is why the Login button sends nothing
```

`SEQ+0x54` holds the sequencer's error string when a step failed, which is worth reading whenever
`stepStatus` is 3:

```
x/s *(int*)(SEQ+0x54)
```

## Also worth one look: the command line

Every `bypass` / `usrtoken` style switch comes from argv and nowhere else -- the file-backed getter is
dead code that returns its default. The parsed argv lives in the config singleton at `0x508F44`:

```
x/wx 0x508F44+4       # argc
x/wx 0x508F44+8       # argv array
```

If `usrtoken` is present, steps 4 and 5 are skipped outright and `RVOS+0x8A` is never set, which alone
would explain a permanently dead Login button. This is believed not to be the case and takes one
command to confirm.

## Breakpoints, if the reads are ambiguous

```
b *0x16b8f4     # step 4 entry -- arms the login job
b *0x1690a8     # Advance() -- fires on every step transition
b *0x13b624     # the indirect store that sets RVOS+0x8A
b *0x169a88     # step 8, the error branch
```

`0x13b624` is the one that matters most: if it never fires, the SonyNP login job never reached
CallContext state 2, and the question becomes which of its two RMC calls is outstanding. If it does
fire and the Login button still spins, the fault is after the gate and the whole diagnosis moves.

## Why this beats another experiment against the server

The server already answers both calls the login job makes -- protocol 10 `Login` with all five return
values and protocol 11 `Register` with all three -- so changing replies is guessing at a system whose
inputs we have already matched to the decoders. These six reads say which half of the problem is real,
and cost one launch.
