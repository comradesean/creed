# The Uplay authentication state model, and where the bypass lives

Every claim below is marked **read** (observed in the disassembly, strings or repo source) or
**inferred**. Things I could not determine are stated plainly at the end.

> **This is the investigation, not the current state.** It was written before the link app was
> reachable, and its recommendations have since been carried out: all nine `0x1D` methods are
> answered, registration and sign-in are real, and a player who has no account is told so (the setting
> `accounts.sign_in_screen`, on by default). For what the server does *now*, read
> [accounts.md](accounts.md). "Our server", its code and its replies are here those of the Go server of
> that time. The analysis below is kept because the state
> model it establishes is what everything since has relied on, and because the option it rejected is
> still the recovery position.

> **Which binary, and which kind of address.** Every address in this document is a **runtime**
> address in **`UPlayBrowser.ppu.elf`** — the overlay process — and not in `EBOOT.elf`. Subtract
> `0x10000` for the file offset (`readelf -l` shows the single `LOAD` at `0x0 → 0x10000`). This was
> never stated and is easy to get wrong, because **both** executables carry a
> `UbiAccountManagementClient.cpp` and so both look like plausible homes for a `0x1D` client. The one
> the link app drives is the overlay's. Reading these as `EBOOT.elf` offsets lands in unrelated code
> that disassembles perfectly and means nothing.

The class is confirmed **read** as `RendezVousOnlineServices`, from the allocator's own file
argument at `0x487E7C`:
`d:\perforce\uplay-browser\release\1.0.1-release-candidate\code\UplayLib\RendezVousOnlineServices.cpp`.
"RVOS" below is an instance of it.

---

## Headline

**Nothing is stubbed. The console considers itself logged in because our server tells it so, in
one boolean, on the designed path.**

The last field of the `GetAccount` reply that the Go server then sent:

```go
// The account exists. Reporting otherwise sends the client into the
// account-creation flow, which has nowhere to go here.
w.Bool(true)
```

That byte is written **directly into `RVOS+0x88`** by the client (the call passes `&RVOS[0x88]`
as an out-parameter). `RVOS+0x88` is "this PlayStation Network user has a linked Ubisoft
account". Because we answer `true`, the boot sequence sets `+0x8B` and goes to the browser.
Answer `false` and it goes to the link app — the login UI — via a **success** path, not an error
path. That is a one-line change and it is the cleanest lever available.

The comment in our source is half right and half wrong: reporting `false` does divert the
client, but not into an account-creation flow — into the **link app**, which is the sign-in
screen, and which offers account creation as one of its two buttons.

---

## 1. The complete authentication state model

### The five bytes

| Field | Meaning | Written by | In response to |
|---|---|---|---|
| `+0x84` | **u32, not a byte.** The state of the RVOS's *current* async operation. `1` = in flight, `2` = completed, `3` = failed. | Every operation and the completion poll | see below |
| `+0x88` | "a Ubisoft account is linked to this user" | (a) the reply byte of protocol `0x1D` **method 3**, stored straight into it; (b) set to 1 on completion of `UplayUbiSignin` (`0x1D` m4) | the server |
| `+0x89` | "connected to Rendez-Vous" | completion of vtable slot 2 (Connect) | RMC connect succeeding |
| `+0x8A` | "logged in to Rendez-Vous" | completion of vtable slot 3 (Login) | `Authentication.Login` + `Secure.RegisterEx` succeeding |
| `+0x8B` | "Uplay session established" | `0x13BC64`, inside `0x13BAF8`, **only if `+0x88 != 0`** | the `0x1D` m3 reply byte |

All five are zeroed together in the constructor at `0x135AF0`–`0x135B08` (`+0x84`, `+0x88`,
`+0x89`, `+0x8A`, `+0x8B` all stored from r29=0). **read**

`+0x8A` and `+0x89` are cleared together at `0x139AE8`/`0x139AEC` by the logout/disconnect
routine `0x1399D8`. `+0x8B` is cleared at `0x139E78` by the teardown routine `0x139C5C`
(vtable slot 21) — that is a destructor-shaped function freeing lists and calling vtable
destructors, so it is a **clearer, not a setter**. The brief listed `0x139E78` as a `+0x8B`
writer; it is, but only of zero. **read**

### The accessors (confirms the brief)

| vtable slot | fn | returns |
|---|---|---|
| 8 | `0x3F77E4` | `&RVOS[0x84]` (`addic r3,r3,132; blr`) |
| 10 | `0x3F77A0` | byte `+0x89` |
| 11 | `0x3F7798` | byte `+0x8A` |
| 12 | `0x3F7790` | byte `+0x8B` |
| 13 | `0x3F799C` | byte `+0x88` |

All **read**, each a two-instruction `lbz`/`blr`.

### The RVOS vtable at 0x4A8888

Entries are 4-byte pointers to 8-byte OPD descriptors; slot N at `vtable+4N`. **read**

| slot | fn | what it is |
|---|---|---|
| 2 | `0x1360CC` | **Connect** — sets `+0x89`; registers the tolerated-error list |
| 3 | `0x136434` | **Login** — sets `+0x8A` |
| 5 | `0x1365BC` | an operation that **requires `+0x89`** (else instant `+0x84=3`) |
| 7 | `0x13661C` | an operation that **requires `+0x8B`** (else instant `+0x84=3`) |
| 19 | `0x1391F8` | clears `+0x88` (`0x139254`) and starts a job |
| 20 | `0x1397F4` | **the step-5 operation** — clears `+0x88`, issues `0x1D` m3 |
| 21 | `0x139C5C` | teardown; clears `+0x8B` |
| 23 | `0x13ABA4` | **the tolerated-error filter** (see §3) |

### The completion poll — `0x13B58C`

This is the generic per-frame poller. It reads the pending CallContext from `RVOS+0x1C` and its
state from `+0x0C`. **read**

- state `<= 1` → still pending, nothing happens.
- state `== 2` (**RMC call succeeded**) → `+0x84 = 2` (`0x13B5E8`), then at `0x13B624`:
  `r3 = *(RVOS+0x90)`; if non-null, **`*r3 = 1`** and `+0x90 = 0`; then the completion callback
  stored at `+0x94`/`+0x98` is invoked.
- state `3` or `4` (**RMC call failed**) → the error path at `0x13B728` (see §3).

So **`+0x90` is a pointer to "the boolean this operation sets on success"**, and `+0x94`/`+0x98`
is "the continuation to run on success". That is the whole mechanism, and it is why `+0x8A` has
no direct store anywhere: it is written through `+0x90`.

Arming sites, all **read**:

| site | arms | inside |
|---|---|---|
| `0x1362FC`/`0x136304` | `+0x90 = &RVOS[0x89]` | slot 2, Connect |
| `0x136588`/`0x136590` | `+0x90 = &RVOS[0x8A]` | slot 3, Login |
| `0x1397A4`/`0x1397B8` | `+0x90 = &RVOS[0x88]` | the `UplayUbiSignin` completion path |

### `+0x8B` decoded fully — `0x13BAF8`

This is the least understood field in the brief, and it is now fully traced. `0x13BAF8` is not
called by any `bl` anywhere in the image — I checked. It is installed as a **completion
callback**: its OPD is at `0x4E98F0`, and `0x139958`–`0x1399A4` (inside vtable slot 20) stores
that descriptor pair into `RVOS+0x94`/`+0x98` immediately after issuing an RMC call. **read**

Slot 20, `0x1397F4`, in order (**read**):

1. `0x139810`: **`+0x88 = 0`** — clear the flag before asking.
2. allocate helper objects (`RendezVousOnlineServices.cpp:718`).
3. `0x139900`: `bl 0x2D39F0`; on failure `+0x84 = 3`.
4. `0x139958`: `addic r6,r31,136` → **`r6 = &RVOS[0x88]`**, then
   `bl 0x2FE36C` with `(r3=*(RVOS+0x30), r4=RVOS+0x1C, r5=RVOS+0x34, r6=&RVOS[0x88])`.
5. on success: `+0x84 = 1` (in flight) and the callback pair from `0x487F10` — i.e.
   **`0x13BAF8`** — is stored into `+0x94`/`+0x98`.

`0x2FE36C` is a thin wrapper: it null-checks its arguments, does **`stb r0,0(r9)`** (zeroes the
out-byte) and tail-calls **`0x2FDFB8`**, which is protocol `0x1D` **method 3**'s client stub.
**read**

Then, when the reply lands, `0x13B58C` runs the callback and `0x13BAF8` executes (**read**):

```
13bb0c: lbz   r3,136(r31)     ; +0x88, just filled in from the server's reply
13bb18: cmpwi r3,0
13bb1c: bne   0x13bb34        ; linked account -> do the real work
13bb20: li    r4,2
13bb2c: stw   r4,132(r31)     ; +0x84 = 2  (SUCCESS)
13bb30: b     0x13bc70        ; return -- +0x8B is NEVER TOUCHED
...
13bb34: (allocate 136-byte obj, RendezVousOnlineServices.cpp:877; call 0x2D39F0)
        on failure -> +0x84 = 3
13bc28: (allocate 60-byte obj, line 891; call 0x2E44C8(a,b,120))
        on failure -> +0x84 = 3
13bc58: li    r4,1
13bc64: stb   r4,139(r31)     ; +0x8B = 1
13bc6c: stw   r5,132(r31)     ; +0x84 = 2
```

**This is the complete answer for `+0x8B`.** It is set by the completion of protocol `0x1D`
method 3, and only when the trailing boolean in that reply is true. When the boolean is false,
the client reports **success with `+0x8B` clear** — which is precisely the "route step 5 to
step 8" condition. The designers built that route deliberately: it is the first-boot
"you have a PSN account but no Uplay account yet" state.

Independent corroboration: a parallel disassembly of the `0x1D` decoder jump table at
`0x2FF9B4` (indexed `methodID-1`, table at `0x2FFA38`, entries self-relative) gives method 3's
handler as `0x2FFA60`, and its reply shape as **a large account structure followed by a single
bool** — with **no request parameters at all**. That matches our `getAccount` field for field.
**read**

---

## 2. Exactly what our server is asserting

Two assertions, in two replies, produce the two flags.

### Assertion A — `+0x8A`, from `Authentication.Login` (protocol `0x0A` method 1)

The login reply, as the Go server wrote it:

```go
w.U32(rmc.ResultSuccess)   // <-- THIS
w.U32(account.PID)
w.Buffer(sealed)
w.String(SecureStationURL(ctx))
w.ListLen(0)
w.String("")
w.String("")
```

The field that grants the session is **`w.U32(rmc.ResultSuccess)`** — the leading retval. A
success retval is what puts the CallContext into state 2, which drives `0x13B58C` down the
`0x13B5DC` arm, which writes `1` through `+0x90` (armed at `0x136590` to `&RVOS[0x8A]`).
**Nothing else in that reply is load-bearing for the flag.** The PID, the ticket, the
`RVConnectionData` and the return message are all consumed but none of them gates `+0x8A`; the
existing source comment already establishes that the trailing string is read and discarded. The
`Secure.RegisterEx` reply (retval, connectionID, StationURL) is part of the same login job and
must also succeed, but again it is the **retval** that matters, not the contents. **read** for
the client mechanism; **inferred** that no *other* field of these two replies can independently
clear `+0x8A` — I traced the flag's only two writers and neither reads reply content.

### Assertion B — `+0x88` and hence `+0x8B`, from `GetAccount` (protocol `0x1D` method 3)

In the Go server: **`w.Bool(true)`**.

This is the trailing boolean of the method-3 reply, and the client writes it into
`&RVOS[0x88]`. It is the single byte that turns "no Uplay account, show the login screen" into
"already signed in, go to the browser".

**The bypass lives here.** It is one boolean, it is ours, and it was chosen on a reasonable but
mistaken guess about what the alternative does.

---

## 3. How to make the console take the link-app path

Ranked by how cleanly a server can cause it, best first.

### Option B (RECOMMENDED) — leave `+0x8B` clear by answering `GetAccount` with `false`

**Change:** the last field of the `GetAccount` reply, `w.Bool(true)` → `w.Bool(false)`.

**What the client does next**, step by step, all **read**:

1. Step 5 (`0x1397F4`) has already zeroed `+0x88` and issued `0x1D` m3.
2. The reply arrives; the out-byte at `&RVOS[0x88]` is written `0`.
3. CallContext state = 2 (the call **succeeded**), so `0x13B58C` sets `+0x84 = 2` and runs the
   callback.
4. `0x13BAF8` reads `+0x88 == 0`, takes the branch at `0x13BB1C`, sets `+0x84 = 2` and returns
   **without touching `+0x8B`**.
5. Step 5 reads `+0x8B == 0` → **step 8 → launch the link app** → the login UI, with its native
   commands now actually registered.

**Why this is the right one:** it is a *success* path. No error is raised, no error dialog is
constructed, no `ErrorMsg` event fires, `+0x84` never reaches 3, and the Rendez-Vous session
(`+0x89`, `+0x8A`) stays fully established — so the link app can make its `0x1D` calls over a
live secure connection. There is no hang risk here that I can see. It is also the state a real
retail PS3 was in on first boot, so it is the path Ubisoft actually tested.

Keep the rest of the `GetAccount` reply as it is. The structure is still decoded before the
boolean (**read**: the m3 handler reads the account structure and *then* the bool), so a
malformed structure would break the decode before the flag is reached.

### Option A — leave `+0x8A` clear by failing `Login` with a *tolerated* error

This one is real and is the other half of the design, but it is second-best.

Vtable slot 2 (Connect, `0x1360CC`) registers exactly **two** error codes into an intrusive
list whose sentinel is at `RVOS+0xA4` (**read**):

```
136148: lis  r3,-32765      ; 0x80030000
136150: ori  r3,r3,100      ; -> 0x80030064
13617c: bl   0x3f608c       ; insert
136184: lis  r3,-32765
13618c: ori  r5,r3,101      ; -> 0x80030065
1361a4: bl   0x3f608c       ; insert
```

The failure path `0x13B728` splits the CallContext's error at `+0x2C` into
`domain = (err>>16)&0xFF` and `code = err&0xFFFF`, and calls the filter `0x13ABA4`. The filter
walks the list, rebuilding `0x80000000 | (domain<<16) | code`, and (**read**, `0x13AC1C`
onward):

- **on a match** — raises an error event via `0x1358E0`, then at `0x13ACB0`:
  `r27 = *(RVOS+0x90)`; if non-null **`*r27 = 0`** (explicitly clears the flag), `+0x90 = 0`,
  and **`+0x84 = 2`** — i.e. **reports the operation as SUCCEEDED with the flag CLEAR**, and
  returns 1.
- **on no match** — returns 0, and the caller sets **`+0x84 = 3`**, builds an error object and
  raises it. That is the fatal path.

So the tolerated set is `{0x80030064, 0x80030065}` and everything else is fatal.

`0x80030064` and `0x80030065` are, **inferred**, `RendezVous::InvalidUsername` and
`RendezVous::InvalidPassword`. The evidence: the rodata error-name block (file offsets
`0x4A0868`+) contains, in this order, `ConnectionFailure`, `Transport`, `RendezVous`,
`NotAuthenticated`, `InvalidUsername`, `InvalidPassword`, `UsernameAlreadyExists`,
`AccountDisabled`, `AccountExpired`, `ConcurrentLoginDenied`, `EncryptionFailure`,
`InvalidPID`, `InvalidOperationInLiveEnvironment` — the standard Quazal RendezVous module
laid out in code order after the module name. **read** that these strings exist in that order;
**inferred** that they bind to `0x01, 0x64, 0x65, 0x66, …`. I could **not** find the numeric
code→name table itself in the image, so the binding is not proven from this binary. It does not
change the recommendation: the two tolerated values are read directly as constants, whatever
they are called.

**What the client does next:** `Authentication.Login` returns error `0x80030064` → CallContext
state 3/4 → `0x13B728` → filter matches → **an error event is raised** (so the player may see a
message) → `*(&RVOS[0x8A]) = 0`, `+0x84 = 2` → step 4 reads `+0x8A == 0` → **step 8, link app**.

**Why it is second-best:** (a) it fires the error-event machinery first, so it is not silent;
(b) it skips step 5 entirely; (c) most importantly, the login job is what obtains the secure
connection, so failing it plausibly leaves the link app with no secure server to send its
`0x1D` calls to. I did **not** verify what transport state the link app inherits after a failed
login, and that is the open risk in this option.

### What is fatal — do not do these

Anything that puts `+0x84` into state 3 stops the boot. Specifically **read**:

- Any RMC error from `Login` **other than** `0x80030064`/`0x80030065`: the filter returns 0,
  `+0x84 = 3` at `0x13B774`, an error object is constructed and raised. The sequencer never
  advances. `0x8003006A` (`EncryptionFailure`), `0x80030002` (`NotAuthenticated`) etc. are all
  in this bucket — they are *not* tolerated despite sounding like login problems.
- Any RMC error from `0x1D` **method 3**: there is no tolerated-error registration for that
  call's error path either; a failure reaches `0x13B728`, misses the list, and sets `+0x84 = 3`.
  So "just don't implement `GetAccount`" is the worst option — it hangs. The flag must be
  delivered as a **successful reply carrying `false`**.
- Malforming the `GetAccount` structure so the decode fails before the bool: same outcome.

This is the distinction the brief asked for, and it is sharp: **the only two error codes in the
entire authentication path that divert rather than abort are the two registered at
`0x136148`–`0x1361A4`, and they apply to the login call only.**

---

## 4. What the link app then needs — protocol `0x1D`

Nine methods, decoder `0x2FF9B4`, jump table at `0x2FFA38` indexed `methodID-1`, entries
self-relative. TOC base `r2 = 0x4F6318`, self-checked. All **read** unless noted.

The protocol's real Quazal name is **`UbiAccountManagement`** — **read** from
`src/Client/UbiAccountManagementClient.cpp` and
`src/Common/UbiAccountManagementProtocolDDL.h`, loaded from inside this exact code cluster.

Composite types (placeholder names — the DDL class-name strings are **not** in the image):

- **`ACCOUNT`** (reader `0x2FBBD4`): String, String, String, {u32, bool, bool, bool}, String,
  DateTime(raw u64), u32, String, bool, bool, String, String, String, qList&lt;{u32,String,String}&gt;.
  This is field-for-field our `UbiAccount.write`.
- **`BASE`** (writer `0x2FB54C`): the first six fields of `ACCOUNT`, at identical offsets.
- **`PAIR`** = {u32, String}; **`TRIPLE`** = {String,String,String}; **`SS`** = {String,String}.

| # | stub | request | reply |
|---|---|---|---|
| 1 | `0x2FE3E0` | all of `ACCOUNT`, not one `BASE` as first read ([port note](../research/notes/2026-12-24-message-port.md)) | `ACCOUNT`, then qList&lt;`PAIR`&gt; |
| 2 | **no stub exists** | **unrecoverable** | `ACCOUNT`, then qList&lt;`PAIR`&gt; (handler `0x2FFEC8`, identical to m1's) |
| 3 | `0x2FDFB8` | **none** | `ACCOUNT`, then **bool** ← the flag that drives `+0x88` |
| 4 | `0x2FDB04` | String, String (`UplayUbiSignin`) | **empty** |
| 5 | `0x2FD5C0` | String, String, 1 byte (bool/u8) | `TRIPLE` |
| 6 | `0x2FE814` | String | { qList&lt;String&gt;, qList&lt;`PAIR`&gt; } |
| 7 | `0x2FD0A4` | String, String | qList&lt;`PAIR`&gt; |
| 8 | `0x2FCC20` | String | qList&lt;`PAIR`&gt; |
| 9 | `0x2FC79C` | String | qList&lt;`SS`&gt; |

Method 4's table entry lands on the bare function epilogue, which independently confirms both
the folding and the index mapping, since `UplayUbiSignin`'s empty reply was already known.

**Method names are not recoverable** from this binary. Quazal only emits per-method signature
strings for the `FindBy…Regex` asserts, and none of the four in the image belong to this
protocol. Do not let anyone put invented names in the source as if they were read.

**The `PAIR` lists are almost certainly error/validation reports**, because the link app's own
error-string table sits at `0x487F40`–`0x4881EC` (**read**, UTF-16BE):

```
LinkApp
UsernameNotAvailable          IGA_Creation_UsernameFormat
EmailNotAvailable             EmailWrongFormat
PasswordWrongFormat           PasswordWithinUsername
IGA_Error_failedvalidation5_5 InvalidParameter
MissingParameter              UbiAccountNotFound
InvalidUniqueKey              UniqueKeyAlreadyActivated
UniqueKeyAlreadyActivatedByAnotherUser
ErrorMsg                      LspError
```

That the `{u32, String}` pairs carry a code and one of these tokens is **inferred**, not read,
but it is the obvious reading and it tells you what shape of failure the UI can render.

`UniqueKey…` suggests one of methods 5–9 is a CD-key/activation call.

### What our server did when this was written — now superseded

*This section described the state before the account work; it is left for the reasoning and corrected
here. See [accounts.md](accounts.md).*

`UplayUbiSignin` (m4) returned `nil`, which is correct: that is the whole reply and it reports
success. Per the model, a successful m4 sets **`+0x88 = 1`** via the `+0x90` mechanism armed at
`0x1397B8`. It now also verifies the password first, and on failure signs nobody in.

Methods 2, 5, 6, 7, 8 and 9 were unimplemented, and the prediction that this would be fatal was
correct — an unhandled `0x1D` error killed the sequencer on the first live registration attempt, at
method 6. **All nine are now answered.** Two things the table above could not have told us, learned
from the console:

- Method 1 sends the full 14-field `ACCOUNT`, not the 6-field `BASE` this document assumed. Confirmed
  against a live 83-byte body.
- Method 5 must answer with **non-empty** strings. Three empty ones crashed the console outright,
  faulting on `stdu r1,-0x80(r1)`. An empty *list* is safe; an empty *string* is not.

---

## 5. Is there a stub? — **No.**

I looked specifically for what the owner suspected and did not find it. Stated plainly:

- **No function on the auth path returns a hardcoded constant.** `0x1360CC`, `0x136434`,
  `0x1397F4`, `0x13BAF8`, `0x13B58C` and `0x13ABA4` all do real work with real branches.
- **The `+0x88 == 0` early-out in `0x13BAF8` is not a stub.** It is the designed
  "no linked account" route, and it reports **success** (`+0x84 = 2`) rather than failure —
  which is only sensible if it is meant to be reached.
- **The tolerated-error list is not a stub either.** It is a deliberate two-entry allowlist that
  converts exactly the two credential errors into "diverted, not failed". Both features exist
  solely to make the link-app path reachable. The binary is built to log in; nothing prevents it.
- **No capability test always fails.** The two gates I found — `0x1365BC` requiring `+0x89` and
  `0x13661C` requiring `+0x8B` — both test flags that the normal flow sets.
- **The one thing that behaves like a stub is on our side**, and there are three:
  the `w.Bool(true)` of `GetAccount`; `signin` returning `nil, nil` (which is correct, but by
  luck of the wire format rather than by design); and `createAccount` returning `nil, nil` with
  its parameters unparsed — the subagent's table now gives that method's request shape
  (one `BASE` structure) and its reply shape, so it can be implemented properly.

The docs are also carrying a claim that should now be withdrawn. `docs/uplay.md` says:

> The login page's buttons | dead by construction: its commands are registered by a boot step we bypass
> ... no reply we could send would have changed it.

That is wrong. A reply we send is exactly what changes it, and it is one boolean.

---

## What I could not determine

- **The numeric error-code table.** I read the two tolerated constants directly
  (`0x80030064`, `0x80030065`) and I read the error-name strings, but I could not locate the
  table binding numbers to names. The `InvalidUsername`/`InvalidPassword` identification is
  inferred from string ordering, not read.
- **The step sequencer itself.** `0x111304` disassembles as string/buffer manipulation, not as a
  step machine, so I could not confirm the step→vtable-slot mapping from that address. I have
  taken the brief's step model as given and matched it to the slots by behaviour
  (slot 2 sets `+0x89` = connect = step 3; slot 3 sets `+0x8A` = login = step 4; slot 20 drives
  `+0x8B` = step 5). That mapping is **inferred**.
- **That an RMC error reply lands in `CallContext+0x2C`** as a full 32-bit Quazal error. The
  failure path reads it from there and the reconstruction arithmetic implies that format, but I
  did not trace the transport code that writes it. **inferred.** This matters for Option A only.
- **What `0x2D39F0` and `0x2E44C8` are** (the two calls inside `0x13BAF8`'s non-empty branch).
  Either failing sets `+0x84 = 3`. They are not reached at all under Option B.
- **What transport state the link app inherits after a *failed* login** — the open risk in
  Option A, and the reason to prefer Option B.
- **Protocol `0x1D` method names**, and **method 2's request shape** (no client stub exists).

## Suggested order of work — done, and how it went

All four steps were carried out. Recorded here because the predictions are worth scoring.

1. **Report the account as unlinked and boot.** Correct, and it worked first time: the console reached
   the link app, with no error dialog. Now the setting `accounts.sign_in_screen`, on by default.
2. **Log every `0x1D` call to learn which methods the link app uses.** This was the step that paid.
   The registration screen made exactly one call before dying — method 6 with a single string, the
   username — which identified 6 as the availability check and, with 7 and 8, the validation cascade.
   It also disproved the guess that 6 was the country-list call: the console's create page has
   no field for a country or a date of birth. That is the PC branch. The console does send its own
   two-letter country, in methods 1 and 5; only the date of birth is 0 ([port note](../research/notes/2026-12-24-message-port.md)).
3. **Implement them before relying on the screen.** The warning was right and was learned the hard
   way first — the unhandled error at method 6 was fatal exactly as predicted.
4. **Leave `Authentication.Login` alone.** Still untouched. Option A has not been needed.

The one thing the plan did not anticipate is that `0x1D` alone was not enough: registration also
needed the account linked to the calling principal *within the same call*, because `GetAccount` is
asked again moments later and an unlinked answer produces "Uplay could not be initialized".
