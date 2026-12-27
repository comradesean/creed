# Adding an RMC handler

How a documented protocol in [`services.md`](services.md) becomes a working handler in this server.
This is an engineering guide, not a protocol reference — it assumes the shape of the call is already
known (method number, request layout, response layout) and covers only how the code wires that shape up.
Establishing the shape in the first place is [`methodology.md`](methodology.md)'s job.

The example throughout is `ContactsExtensions`, protocol `0x72`, the smallest complete one: its message
classes are in [`messages/contacts.py`](../src/acb/messages/contacts.py), its handler is in
[`services/contacts.py`](../src/acb/services/contacts.py), its tests are in
[`test_contacts.py`](../tests/services/test_contacts.py).
[`GameSessionService`](../src/acb/services/game_session.py) shows the pattern under real complexity:
shared state and many methods.

## The places a new handler touches

1. **[`src/acb/rmc/protocols.py`](../src/acb/rmc/protocols.py)** — the number of the protocol, if this
   is a new protocol rather than a new method of an existing one. A comment beside it cites where the
   number comes from: `SONY_NP = 0x53  # console only; mp 0x1408f14` is the address where the
   client sets it. A number that is inferred rather than observed says so instead.

2. **`src/acb/messages/<name>.py`** — one class for the request and one for the reply. The class is the
   schema: the server, the tests and [the reference](protocol/reference.md) all use it.

   ```python
   class RetrieveGameSessionFromContact(Request, protocol=Protocol.CONTACTS_EXTENSIONS, method=3):
       #: Presumably a `SessionKey.type_id`. Always 1.
       session_type = U32(evidence=_REQUEST, meaning="hypothesis")
       names = List(String, evidence=_REQUEST)


   class RetrieveGameSessionFromContactReply(Reply, to=RetrieveGameSessionFromContact):
       #: Only contacts who are in a session.
       contacts = List(ContactSession, evidence="0x139f6a4; capture 20260823-051250-rdv")


   CALLS = (RetrieveGameSessionFromContact,)
   ```

   Every field needs `evidence`; without it the class cannot be created. `meaning` is `"hypothesis"` if
   the purpose is inferred and `"unknown"` if it is not known ([Conventions](../CONVENTIONS.md#evidence)).
   Method numbers are the DDL declaration's one-based order, not invented. The field types are in
   [`src/acb/wire`](../src/acb/wire).

3. **[`src/acb/builds/v1_00.py`](../src/acb/builds/v1_00.py)** — a new module's `*<name>.CALLS` goes into
   the `CallSet`. From then on the server can read the call and name it in the log. A call that only
   1.05 makes goes into [`v1_05.py`](../src/acb/builds/v1_05.py) instead.

4. **`src/acb/services/<name>.py`** — a subclass of `Service`, one for each protocol or group of small
   ones. It gets what it needs in `__init__`. Each method marked with `@handles` answers one call:

   ```python
   @handles(RetrieveGameSessionFromContact)
   def sessions_of_contacts(
       self, request: RetrieveGameSessionFromContact, caller: Caller
   ) -> RetrieveGameSessionFromContactReply:
   ```

5. **`game_services()` in [`src/acb/services/__init__.py`](../src/acb/services/__init__.py)** — a new
   service goes into the list. Two services that handle the same call stop the server at its start.

6. **`tests/services/test_<name>.py`** — expected, not optional. See [Testing](#testing).

## Describing a call before answering it

The class can exist without a handler, and that is a useful state: the call is identified, the answer is
not written. The server then refuses the call with the event `call.no_handler`, which names it. A call
without a class is refused too, as `call.unknown`, with only its numbers to name it. So write the class as soon as
the shape is known, and the handler when a client shows that it needs one.

`research/calls-1.00.json` lists every call that the programs of 1.0 can make, and
`tests/builds/test_audit.py` compares it with the classes. A call whose status there is `open` becomes
`described` when it gets a class. If a capture or a log holds the call, its class goes into
[`src/acb/evidence.py`](../src/acb/evidence.py) as well.

## What a handler returns, and what happens to it

The client waits for a reply forever, so every call gets one. The `Dispatcher` in
[`dispatcher.py`](../src/acb/services/dispatcher.py) makes it:

| The handler | The client gets | The log gets |
|---|---|---|
| returns the reply class of its request | a success with that body | `call.answered`, DEBUG |
| raises `CallRefused(code)` | an error with that code | `call.refused` |
| raises `CallUnreadable` | as if the call could not be read | `call.unreadable` |
| raises `StorageError`, as the database fails | an error, `0x80010009` | `server.storage_failed` |
| raises anything else, which is a bug | an error, `0x80010009` | `call.unhandled`, with the traceback |
| returns a `Later` | the reply when it is ready | see [below](#a-handler-that-takes-long) |

`0x80010009` is `ACCESS_DENIED`, the answer to whatever cannot be answered. Use `CallRefused` for a failure
that the client is meant to understand, with the code it expects. **A new code needs a citation** at its
constant: where the value was observed or derived, and why it is the right one and not a
plausible-looking neighbour.

A body that cannot be decoded never reaches the handler. The `Dispatcher` refuses it and logs
`call.unreadable`. A handler checks only what the layout does not: how many elements a list may have, and
whether a value makes sense.

**Where an error would do harm**, a service names the reply to send instead, by the class of the request:
`if_unreadable`, `if_storage_fails`, `if_handler_fails` and `if_not_vouched`. `PlayersService` does so for the
statistics after a match, because the game takes an error there for a failed match. `if_not_vouched` is for
`ticket_trust = "enforce"`: until a PSN ticket has proved who the player is, no handler runs but those of the
sign-in and the registration.

## Who is asking

`Caller` ([`caller.py`](../src/acb/services/caller.py)) is the connection. `caller.principal` is 0 and
`caller.name` is empty until the player has signed in, and `caller.player` is `None` until the console has
registered on the secure port. Check before you use them. `caller.session.build` is the version of the game.
The settings archive that the game asks for tells it. Before that it is the version that the player had last
since the server started, or `None`. Players of two versions must not be told of
each other's sessions.

## Logging

[Logging](logging.md) has the rules. In short:

- `_log = EventLog("matchmaking")` with the area, then `_log.info("session.created", "text with {fields}",
  who=caller.who, ...)`. `who` adds the player, the address and the connection.
- INFO for a normal change, DEBUG for what is only useful while looking for something, WARNING for what was
  handled but not expected, ERROR for what the operator must look at.
- The name and the text are literals. **Every event needs its row in the table of `docs/logging.md`**, and a
  test compares the two.
- Never log a password, a ticket, a token or a whole body. A protocol that carries one belongs in `_SECRET` in
  `dispatcher.py`; `tests/services/test_secrets.py` finds a class that needs it.
- What a client can cause as often as it likes needs a limit. `Limit` and `LimitByAddress` in `acb.log` do that.

## Testing

[`consoles.py`](../tests/services/consoles.py) has a `Lobby` with three registered players and a database in
memory. `Console.ask` encodes the request, sends it through the real `Dispatcher` and decodes the reply:

```python
def ask(lobby: Lobby, *names: str) -> list[ContactSession]:
    request = RetrieveGameSessionFromContact(session_type=1, names=list(names))
    return lobby.other.ask(request, RetrieveGameSessionFromContactReply).contacts
```

Going through the `Dispatcher` rather than calling the method is what shows that the call is found, read and
answered as on the wire. `Console.refusal` gives the code of a refused call, and `caught` from
`tests/server_log.py` the events. Test the hostile request too: the longest list, the unknown player, a caller
who has not registered. A body from a capture belongs in `tests/fixtures`, with its names replaced.

While you work, run the tests of your service, here those of the example:

```
.venv\Scripts\python -m pytest tests/services/test_contacts.py
```

## A handler that takes long

All handlers, the connections and the database share one thread, the event loop. A handler that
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
- **One work runs at a time,** and 16 wait, at most 8 of these 17 from one IP address. The next call gets what
  `if_storage_fails` has for it, so a service with a `Later` needs an entry there if an error would do harm.
- Whatever costs a thread needs a limit for each address, counted before the `Later` is returned.

In a test, a `Dispatcher` without `run_later` does the work at once, and `answer` returns the reply as usual.

## Before the commit

```
.venv\Scripts\python -m acb docs
.venv\Scripts\python -m pytest -n auto --dist worksteal
.venv\Scripts\python -m mypy
.venv\Scripts\python -m ruff check
.venv\Scripts\python -m ruff format --check
```

The first writes [the reference](protocol/reference.md) anew from the classes. The tests fail if it is out of
date. They take about 10 minutes.

## Checklist

- [ ] Method number and, if new, protocol number — both cited, not guessed
- [ ] `evidence` on every field, and `meaning` where the purpose is not proven
- [ ] The call in the `CallSet` of its version, and in `research/calls-1.00.json`
- [ ] A limit on every list the client can make long, and on every event it can cause
- [ ] New result codes cited
- [ ] `caller.player` and `caller.principal` checked before use
- [ ] The service in `game_services()`
- [ ] A test through the `Dispatcher`, and one for a hostile request
- [ ] A row in `docs/logging.md` for each new event
- [ ] `docs/services.md` says that the method is implemented, if it said otherwise
