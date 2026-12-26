# Adding an RMC handler

How a documented protocol in [`services.md`](services.md) becomes a working Go handler in this
server. This is an engineering guide, not a protocol reference — it assumes the shape of the call is
already known (method ID, request layout, response layout) and covers only how this codebase wires
that shape up. Establishing the shape in the first place is [`methodology.md`](methodology.md)'s job.

**This page describes the Go server.** The one part about the Python server is
[A handler that takes long](#a-handler-that-takes-long-python).

Two real services are used throughout as the standard: [`SonyNP`](../internal/services/sonynp.go),
the smallest complete example — which also carries the one method currently *named* before it is
*handled* — and [`GameSession`](../internal/services/gamesession.go), which shows the pattern under
real complexity — shared state, several methods, and a method mapped under two names
(`LeaveSession`/`AbandonSession` share one handler).

## The four places a new handler touches

1. **`internal/rmc/protocol.go`** — the protocol ID, if this is a new protocol rather than a new
   method on an existing one. Add a `Proto<Name> ProtocolID = 0x..` constant and an entry in
   `protocolNames`. Cite where the identifier comes from, the way `ProtoSonyNP`'s comment does:
   *"The identifier is not inferred: `SonyNPClient.cpp` calls `SetProtocolID(83)` at `0x1408f14`."*
   An identifier that is inferred rather than observed says so instead.

2. **`internal/services/<name>.go`** — one file per protocol cluster (see the existing files for what
   "cluster" means; a protocol with several related methods is one file, not one file per method).
   This is where the actual work happens:
   - Method ID constants: `Method<Service><Name> = <id>` (`MethodSecureRegister`,
     `MethodGameSessionRegisterURLs`), so every constant names its service in the package-wide
     namespace. IDs are the DDL declaration's one-based order, not invented.
   - A struct holding whatever state or dependencies the handlers need (`SonyNP.Names`,
     `GameSessionService.Sessions`/`.Stations`). A stateless service can skip this and use a bare
     `&services.X{}` at registration, the way `ContactsExtensions` and several others do.
   - A `Service() *rmc.Service` method returning `{Protocol, Methods, Names}` — see
     [`internal/rmc/dispatch.go`](../internal/rmc/dispatch.go) for the exact shape.
   - The handler functions themselves, one per method: `func (s *X) methodName(ctx *rmc.Context, req
     *rmc.Message) ([]byte, error)`.

3. **`cmd/acbserver/main.go`** — construct the service (if it needs dependencies) and call
   `router.Register(x.Service())`, near where its dependencies already live. This is a one-line
   addition; see the `router.Register(...)` calls already there for the surrounding pattern.

4. **`internal/services/<name>_test.go`** — expected, not optional. See "Testing" below.

## Names versus Methods: documenting before implementing

`Service.Names` and `Service.Methods` are two separate maps on purpose. `Names` is for logging —
`Router.Describe` falls back to `method%d` for anything missing from it — and it can name a method
that has **no handler yet**. `SonyNP.Service()` does exactly this today:

```go
Methods: map[uint32]rmc.MethodHandler{
    MethodSonyNPLookupSceNpIds: s.lookupSceNpIds,
},
Names: map[uint32]string{
    MethodSonyNPLookupSceNpIds:     "LookupSceNpIds",
    MethodSonyNPLookupPrincipalIds: "LookupPrincipalIds", // named, not in Methods
},
```

`LookupPrincipalIds` has no entry in `Methods`, so `Router.Dispatch` answers it with
`ErrUnimplemented` — logged loudly (`UNIMPLEMENTED`, see below) rather than silently, but readably,
because the name is already there. This is a real, current, useful state: it is the honest way to say
"this method is identified, the handler is not written," and it is exactly where
`LookupPrincipalIds` sits in this codebase right now. It is also where `GetSession` and
`SearchSessions` sat for some time before their handlers were written — both live in
`GameSessionService`'s `Methods` map now, which is the intended life cycle: named first, handled
when a client demonstrates the need. Add the method ID and name as soon as the shape is known, even
before writing the handler.

## What a handler returns, and what happens to it

`internal/gateway/rmc.go`'s dispatch loop (around `h.Router.Dispatch(rctx, msg)`) turns a handler's
return into a wire response by a fixed rule — this is the actual contract, not a convention to
rediscover per handler:

| Handler returns | Wire response |
|---|---|
| `nil, nil` | success, empty body |
| `body, nil` | success, `body` |
| `nil, rmc.Error(code)` | failure, `code` |
| `nil, <any other error>` | failure, `rmc.ErrCoreAccessDenied` — and logged at `Error` level as `"RMC handler failed"`, with the real error and code both attached |
| *(no handler registered at all)* | failure, `rmc.ErrCoreAccessDenied` — logged at `Warn` as `UNIMPLEMENTED`, distinctly from the row above |

The distinction in the last two rows matters and is deliberate, per `rmc.ErrUnimplemented`'s own
comment: *"an unimplemented call is the normal way we discover what the client needs next."* A missing
handler is expected and gets a quieter, more specific log line; a handler that exists and returned an
unrecognised error is a bug and gets a louder one. Don't reach for a bare `fmt.Errorf` to signal a
*known* client-facing failure — use `rmc.Error(code)` so the client gets the real result code instead
of the generic access-denied fallback. `GameSessionService.updateSession` and `.addParticipants` do
this correctly against an unknown session key:

```go
session, ok := g.Sessions.Get(sessionID)
if !ok {
    ctx.Logger().Warn("update for an unknown session", "peer", ctx.Peer, "sessionID", sessionID)
    return nil, rmc.Error(rmc.ErrGameSessionInvalidSessionKey)
}
```

If the result code the client needs doesn't have a constant yet, add one to `internal/rmc/protocol.go`'s
result-code block. Cite it the way `ErrUbiAccountNotFound`'s six-line comment does — where the value
was observed or derived, and why it's the right one and not a plausible-looking neighbor. A code typed
in from a guess, with no citation, is exactly the kind of claim this project's own conventions (see
[`README.md`](README.md)'s Conventions section in `docs/`) say to mark as unverified rather than state
as fact.

Malformed input (a body that doesn't parse) should be a plain `fmt.Errorf`, not `rmc.Error` — that's
a real bug-or-attack case, not an expected protocol-level failure, and it belongs in the loud path.
Every read helper in `gamesession.go` (`readSession`, `readSessionKey`, `readPIDList`) does this:
`fmt.Errorf("reading session type: %w", err)`, wrapped and returned as-is.

## `ctx.Account` may be nil

`rmc.Context.Account` is only populated once a connection has logged in (see
[`internal/rmc/context.go`](../internal/rmc/context.go)). Every handler that reads it checks first:

```go
var pid uint32
if ctx.Account != nil {
    pid = ctx.Account.PID
}
```

This exact three-line form appears in `createSession`, `registerURLs`, and `leaveSession`. Copy it
rather than assuming a handler is only ever reached post-login — the telemetry pseudo-connection and
a handful of other paths reach handlers without one.

## Logging

Every handler logs what it did through `ctx.Logger()`, structured, at a level that matches how
surprising the situation is:

- `Info` for a normal state change or a normal answer — `"session created"`, `"network identities
  requested"`.
- `Warn` for something handled but not expected — a call against a session or player that doesn't
  exist. Not an `Error`: the server answered correctly, it just had to say no.
- Attach the fields a reader would want without re-deriving them: `"peer", ctx.Peer` is in nearly
  every line in the codebase; add whatever else identifies the call (`sessionID`, `principals`,
  counts) rather than logging the raw request body.

## Testing

The established pattern builds a real `rmc.Router`, registers the one service under test, and
dispatches a hand-built `rmc.Message` through it — not a direct call to the handler function. See
[`internal/services/privileges_test.go`](../internal/services/privileges_test.go):

```go
router := rmc.NewRouter()
router.Register(p.Service())

out, err := router.Dispatch(&rmc.Context{Account: account}, &rmc.Message{
    Protocol:  rmc.ProtoPrivileges,
    MethodID:  MethodPrivilegesGet,
    IsRequest: true,
    CallID:    27,
})
```

Going through `Dispatch` rather than calling the method directly is what actually exercises the
method-ID lookup and the `Names` map, not just the handler body. Build request bodies with
`qtypes.NewWriter()` the way the client would, the way `playerstats_test.go`'s `submit` helper does —
including, where it matters, the "stack residue" fields a real client leaves uninitialised, so the
test also proves the decoder ignores what it should.

## A handler that takes long (Python)

In the Python server all handlers, the connections and the database share one thread, the event loop. A handler that
computes for half a second stops the game for everybody. It returns a `Later` instead of its reply
(`src/acb/services/later.py`):

```python
@handles(LinkAccount)
def link_account(self, request: LinkAccount, caller: Caller) -> Later[bool]:
    ...
    record = ...  # from the database, now
    return Later(lambda: password_matches(password, record), then)
```

- **`work`** runs on another thread. It gets plain values and returns plain values. It touches neither the database, nor
  the caller, nor anything else that the event loop changes, and it logs nothing.
- **`then`** runs on the event loop with what `work` returned. It returns the reply, or raises what a handler may raise.
  An exception in `work` counts as one in the handler.
- **A player who is gone gets no work done.** The `Dispatcher` looks just before the work would begin.
- **Between the two anything can happen.** `then` reads again what it relies on. The `Dispatcher` has checked that the
  connection stands and belongs to the same player. If not, `then` is not called and nothing is sent.
- **One work runs at a time,** and 16 wait, at most 8 of these 17 from one IP address. The next call gets what `if_storage_fails` has for it, so a service with a
  `Later` needs an entry there if an error would do harm.
- Whatever costs a thread needs a limit for each address, counted before the `Later` is returned.

In a test, a `Dispatcher` without `run_later` does the work at once, and `answer` returns the reply as usual.

## Checklist

- [ ] Method ID(s) and, if new, the protocol ID — both cited, not guessed
- [ ] `Names` entry for every method, including ones with no handler yet
- [ ] `Methods` entry only for the ones actually implemented
- [ ] Malformed input → plain wrapped error; known client-facing failure → `rmc.Error(code)`
- [ ] New result codes cited in `internal/rmc/protocol.go`, same standard as `ErrUbiAccountNotFound`
- [ ] `ctx.Account` nil-checked before use
- [ ] `router.Register(...)` added in `cmd/acbserver/main.go`
- [ ] A `Dispatch`-based test, request bytes built with `qtypes.NewWriter()`
- [ ] `docs/services.md` updated to say the method is implemented, if it previously said otherwise
