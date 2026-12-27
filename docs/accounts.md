# Accounts, credentials and the unit ledger

How a player registers a Ubisoft account on the console, how the password is stored and checked, and
how Uplay progress is bound to the account rather than to the console.

**What this describes.** The registration, the passwords, the sign-in and `GetAccount` are in
`src/acb/services/account.py` and `src/acb/storage/accounts.py`, the units, the rewards, the actions and the welcome page
in `src/acb/services/rewards.py` and `src/acb/storage/units.py`. That was shown with simulated players only; what is
said to be live or observed was seen with the Go server, unless it says otherwise.
[Live test 4](../research/notes/live-test-4.md) is the guide to try it with the real overlay. What the overlay buys and
edits is in uplay.md, [Buying a reward](uplay.md#buying-a-reward) and [Editing the profile](uplay.md#editing-the-profile).

[auth-model.md](auth-model.md) is the investigation that preceded this: it establishes the five state
bytes, which assertions send the console to the link app, and what is fatal. This document records what
was built on top of it. Where the two disagree, this one is current.

## The shape of the thing

Three identities exist and they are not the same:

| Identity | What it is | Where it lives |
|---|---|---|
| **principal** | A console login. Minted by `Authentication.Login` for any name it has not seen. | `players` |
| **Ubisoft account** | What the player registers: username, e-mail, password. | `accounts` |
| **PSN identity** | The account number from the PSN ticket. | `players.psn_issuer` and `psn_account`, filled by a [valid ticket](authentication.md#strict-mode) |

A **link** row binds a principal to a Ubisoft account. Units, rewards and actions hang off the Ubisoft
account, so they survive a change of console login. Experience and statistics hang off the principal.

**One console, one player.** A principal is linked to exactly one account at a time, and signing in to
a second replaces the link rather than adding one. `account_links.principal` is the primary key, and the
upsert is a replace. Several principals may be linked to one account. Who is no stored player, such as the
telemetry user, can have none.

## Registration

The link app's create page. The console drives a validation cascade before it creates anything, and
each step is a separate `0x1D` call:

| Method | Sends | Means |
|---|---|---|
| 6 | username | Is this username free? |
| 7 | password, username | Is this password acceptable for this username? |
| 8 | e-mail | Is this e-mail free? |
| 1 | the whole account | Create it. |

Each answers with a list of *problems*; an empty list means "fine". Method 6 additionally answers a
list of suggested alternatives, which we leave empty.

**A problem is its number, not its string.** Each entry is a `{u32, String}` pair, and the client
reads only the `u32`: the accessor at `0x2FAF7C` returns the field at `+4`, that value indexes a
switch at `0x13AD48`–`0x13ADAC` which picks one of nine keys compiled into the overlay, and the
string at `+8` is touched by nothing but the destructor. So the token cannot reach the player, and an
unrecognised number renders as `InvalidParameter`.

| code | what the player is told |
|---:|---|
| 0 or 9 | the username rules — 3 to 15 characters, letters and numbers, and so on |
| 2 | the password is the wrong format |
| 3 | the e-mail is the wrong format |
| 5 | a generic validation failure |
| 7 | the password contains the username |
| 8 | the username is not available — **and only this code appends method 6's suggested alternatives**, newline separated |
| 10 | the e-mail is not available |
| anything else | `InvalidParameter` |

This was got backwards for a long time: every problem went out as code `0`, so whatever the token
said, the screen showed the username-length rules. `MissingParameter` and `LspError` have strings in
the link app but no code of their own — only the error formatter reaches those, from an RMC error.

**What the player typed is UTF-8**, and is decoded before anything else: trimming the raw bytes as Latin-1
could cut an "à" in half. A call with text that is no UTF-8 is treated as one that cannot be read.

**Names and addresses are compared in one spelling:** without surrounding whitespace, in Unicode's form
NFKC, and without regard to capitals (NFKC, `casefold`, NFKC again). `Élodie`, `éLODIE` and an `É` made of two characters are the same
name. The database refuses a second one (`username_key`, `email_key`).

**What the player typed is trimmed of surrounding whitespace** — username, e-mail, country and
language, on registration, and the login field on sign-in. A live registration arrived with a space behind the
e-mail address: the on-screen keyboard had left it in the field. Stored as it came,
that is an address nobody can type again, because sign-in matches the whole string. The validation
below would not have caught it either — it checks where the last `@` and `.` fall, and a trailing
space passes both. The availability checks on methods 6 and 8 trim as well, or a name would be
reported free and then collide.

**The password is deliberately not trimmed.** A space in a password is a character like any other,
and trimming at registration but not at sign-in would lock out anyone who used one.

**The server's validation has to be a superset of the client's**, or a rejection appears out of nowhere
on a field the player cannot see is wrong: username 3–15 bytes of UTF-8; e-mail at least 5 characters with
the last `@` at index ≥1 and the last `.` at ≥4 and behind the `@`; password with at least one digit and
one non-digit, at most 16 characters, and without the username in it. The field itself ends a password at
16 characters. The server refuses a longer new one with code 2, and does so in the overlay and in
`accounts set-password` too: whether the sign-in screen takes more is not known. At a sign-in it still takes an
older password that is longer.

The server refuses some things that the form may let through, so that it is harder to pass for another player
or to block one: a username or an e-mail with a character that Python's `isprintable` refuses, such as a control
character or a zero-width space (0 and 3), an e-mail of more than 254 characters (3), and a username with an `@`
(0), as it could be somebody else's e-mail. Letters that look alike, and a few invisible characters that count as printable, are still let in. A country or language with such a character, or with more than 16 characters, gets code 1. The
longest code in the game's programs has five, as in `en-US`.

All that is wrong with the form is told at once, in the order 0, 3, 2, 7. Only for a form without such a
problem does the server look whether the name (8) or else the e-mail (10) is taken. Code 1 answers a call
that cannot be read, a failure of the database, and too many new accounts, see [below](#too-many-attempts).

### The notification checkboxes

The two boxes on the registration screen — "exclusive content and offers about Ubisoft titles" and
"exclusive content from Ubisoft partners" — are stored on the account as `opt_in` and
`third_party_opt_in`, and shown back to the player under **Uplay > Account > Notifications**.

They are the same columns in both directions: the overlay's edit page writes them too, so it and the registration
cannot disagree.

The wire value is the literal **`"true"` or `"false"`**, lower case, in both directions. The
notifications page builds `optIn = checkbox.selected ? "true" : "false"` and posts it as a
`KeyValuePair`; the menu's parser compares `getValue() == "true"`. A posted value that is neither is left out and named
in the log (`overlay.fields_left_out`).

### The welcome page, and why it needs a memory

After a registration *and* after a sign-in, the link app shows the same page. Its heading is
unconditional — "Congratulations, you now have your very own Ubisoft account!" is shown to a returning
player too, on retail as here, and it is in the disc's own locale table so it is not ours to change.
The paragraph below it is what differs: `IGA_Confirmation_textbody` says "you've just earned 10 Uplay
Units", `IGA_Reconfirmation_textbody` says "Thanks for playing with us!".

Which one is chosen comes down to **the number of elements in `UplayWin` method 7's reply**. The
completion callback at `0x13EF94` stores `count != 0` into the controller at `+0x6C` and frees the
list unread. The controller's constructor initialises that byte to 1 (`0x1456C4`), matching the Flash
default `UbiUserFirstWelcom = "1"`, so the new-account text is what you get unless we say otherwise.

The client asks the identical question from both paths, so only the server can tell them apart.
`NewAccounts` in `src/acb/services/account.py` remembers the principal of a player who made an account.
Method 7 takes that mark and answers with the catalog of actions for such a player, and with an empty list
for everyone else. The mark is in memory and is gone after the first reading — the two calls are seconds
apart in one session, and a mark that outlived a restart would tell a returning player they had just signed
up. **The text can come late, once:** if the player makes an account and never reaches the welcome page, the
mark stays, and the next sign-in gets the text for a new account, unless the server was restarted in between. Only the
last 1,000 are remembered. Without `uplay/catalog.json` the list is always empty, so every
player gets the text for a returning one.

An answer with the catalog every time, as the Go server gave at first, makes every sign-in claim that the account is new
and has just earned units it has not.

### The privacy statement

Method 5 is called last, after the three checks, with the player's country and language — and the page
it then shows is headed **"Ubisoft Online Privacy Statement"**. So its three strings are that document,
chosen by country and language. It was recorded here as terms of use until somebody read the heading.

The document is `privacy.txt` in the folder that `server.assets` names, by default
[`runtime/assets/privacy.txt`](../runtime/assets/privacy.txt). It is sent in all three slots: **the second is the one the screen renders**, established by wording them
distinctly and seeing which appeared, and what the other two are for is still unknown.

Every word of the file reaches the player, so it holds no operator notes. The heading above it is the
game's own and cannot be changed, which is why the shipped file opens by saying this server is not
Ubisoft's. A missing or blank file falls back to a single line saying the server publishes none —
**never to an empty string**, which is the crash in constraint 2.

On success the account is created and **linked to the calling principal immediately**, and the reply has
the whole account. The linking is not optional: `GetAccount` is called again within a second or two, and
an account that reports itself unlinked one call after being created produces "Uplay could not be
initialized".

The account starts with 10 Uplay units, the number in the game's own text, and the player can be granted
privileges at the same moment:

```toml
[game]
sign_up_units = 10
granted_privileges = []
```

With 0 units the ledger gets no entry. The privileges go to the player and not to the account; see
[`services.md`](services.md)'s Privileges section for what each number stands for. Account, link, units and
privileges are written in one transaction: if one fails, there is no account.

## Passwords

`src/acb/storage/passwords.py`. **scrypt** from Python's standard library, with N = 2^14, r = 8, p = 5, a
random salt of 16 bytes and a key of 32. The parameters travel with the hash, so changing them later does
not invalidate what is already stored:

```
scrypt$14$8$5$<salt>$<key>      salt and key in base64
```

The comparison is `hmac.compare_digest`. What never matches: an empty password, a record that cannot be read, and an
account without a password. Such an account is **locked**: nobody can sign in to it, and its name and e-mail stay
taken. The owner unlocks it, or replaces a forgotten password, with
`.venv\Scripts\python.exe -m acb accounts set-password` ([guide](players-and-accounts.md#a-new-password)). By itself
that signs nobody out, as the password is only asked for at a sign-in; `--sign-out` also ends the links of all players
to the account. A sign-in that checked the old password while the new one was set is refused. Accounts that came
[from the Go server](players-and-accounts.md#moving-from-the-go-server) are locked at first: it used argon2id, which the
standard library does not have, so its hashes cannot be checked here.

**A password is never logged**, nor its length, nor a name or an e-mail address. The log has the number of
the account.

### Too many attempts

One hash took 0.8 to 0.9 seconds on the PC this was made on. It is made beside the event loop, so the game goes
on for all others ([below](#while-the-hash-is-made)), but only one at a time. So after 10 sign-ins within 60
seconds from one IP address, more are refused without hashing. It does not matter whether
the 10 had the right password, as each may cost a hash. One that is refused in this way does not count
itself. New accounts have a limit of their own, also
10 in 60 seconds. A form that is refused, or a name that is taken, costs no hash and does not count. Everything that
gets as far as the hash counts from then on, also if there is no room for it or the name is taken meanwhile.

Right sign-ins count because they cost as much. The 8 consoles of a full match can all be behind one router and sign in
within the same minute, with two attempts to spare. Whoever is over the limit is told that the account does not exist, and
has to try again a minute later. A link stays in the database, so a console needs this only once, and not at each start.

### While the hash is made

The server looks at the call, has the hash made on another thread, and does everything else again on the event loop when
that is ready. What it relies on is checked then, not before:

- **The connection and its player.** If the player has left, or came back on a new connection, or signed in as somebody
  else, nothing is stored and nothing is sent. The log has `call.dropped`. This is also checked just before the hash
  begins, and then none is made.
- **The password.** If the account has another one by now, or is locked, the sign-in is refused.
- **The memory.** A hash needs 17 MB. Without them the log has `call.unhandled`. A sign-in gets an error that says
  nothing about the password, so there is no `account.sign_in_refused`. A new account is not made, and the screen shows
  its general message.
- **The name and the e-mail address** of a new account. If somebody else took one, the reply says so as usual.

One hash is made at a time and 16 more can wait, so the last of them waits about 15 seconds. One IP address has at most 8
of these 17 places at once, so that it cannot keep all others from signing in. A call without a place is answered
at once as if the database had failed, with `call.no_room` in the log. No limit is known for how long the game waits for a
reply. When the server stops, it waits for the hash that is being made and forgets the others. A new password from the
Uplay overlay has [threads of its own](uplay.md#editing-the-profile), at most two at a time. So up to three hashes are
made at once, one for the sign-ins and two for the overlay. Together they take 51 MB while they last.

## Signing in

`0x1D` method 4. The login field is matched against the **e-mails first, then the usernames**, because the link app's
intro field is named `email_mc` and labelled `IGA_Username`, so what arrives is whichever the player
believed it was.

The method's entire reply is its emptiness — success is signalled *by* the empty body — so **refusing
means returning an RMC error**. Which error is the whole question, and the intuitive answer is wrong.

The tolerated pair `{0x80030064, 0x80030065}` is registered on the online-services instance during
Connect (`0x13614C`) and consulted by the generic completion poll (`0x13ABC8`), so it does cover this
method — that was the open question and the answer is yes. But **a tolerated error is reported to the
caller as success.** The filter's match arm at `0x13ACD4` writes `+0x84 = 2`, the success value, after
clearing the linked flag and raising a message event. The sign-in step then reads success and advances,
so the message appears and the screen moves on behind it — to the `welcome` frame, whose title is
"Congratulations, you now have your very own Ubisoft account!". Answering success outright produced the
same congratulation; so did refusing with a tolerated code. Two different bugs, one symptom.

So the refusal is **`0x80090004`**, whatever the reason, a failure of the database included. Facility 9's identity is not
established, but the overlay's error formatter at `0x13BC8C` maps three of its codes onto link app
messages, and code 4 is `UbiAccountNotFound` — *"The Ubisoft account you entered does not exist. Please
double check the username and password, then try again."* — the same sentence the RendezVous pair
renders. It is not on the tolerated list, so `+0x84 = 3`, and the sign-in step's failure arm returns
the link app controller to idle without advancing.

**An error here is survivable, and the blanket rule that a `0x1D` error is fatal is too strong.** It
holds for method 3, which the boot sequencer owns and which has no failure handling. Methods 1, 4, 5
and 6 belong to `LinkAppController::Update` (`0x14844C`), which branches on the failure state
explicitly in every step it owns. The historical "method 6 killed the console" was a *hang*, not a
fatal: step 13's failure arm returns without changing the step, so the controller re-polls it forever
behind a spinner that has no timeout.

All failures answer with the same code, because the client says the same thing for each. The log does not say
which half was wrong either. A login that nobody has, and one of a locked account, costs a hash as well, against a record
that no password is known for. So the time of the reply does not tell which of the two it was. **Which names exist is no
secret all the same:** methods 6 and 8 tell anybody what is taken.

**A wrong password must not be answered with success.** The Go server at first did that and signed nobody in. **The console
believed it and congratulated the player on an account they had not signed in to**, for a username that did not exist
too.

## `GetAccount` and the sign-in screen

A player with a link gets the stored account and `exists` true. The password is always empty and the gender
0. The identifier is made from the principal, not from the account, as the overlay gives it back to say
which player asks.

A player without one is told the truth: only the identifier, and `exists` false. That sends the console to
its sign-in screen. The Uplay overlay does the same: it stops at its login screen, asks for no token and never
gets to its menu (seen with version 1.0 in RPCS3 on 2026-12-25). On 2026-12-26 a player without an
account made one with version 1.0, had its 10 units, and the overlay opened. **Signing in to an account that is there
has not been shown yet**; [live test 4](../research/notes/live-test-4.md#part-6-the-screens-to-sign-in), part 6, tries
it. If players get stuck there:

```toml
[accounts]
sign_in_screen = false
```

Then a player without an account is said to have one, with the name of the player, as before. The same is
answered if the database fails, whatever the setting says.

## Progress belongs to the account

`owned_rewards`, `done_actions` and `ledger` are all keyed on the Ubisoft account. Players who are signed in to
the same one share them.

**The balance is not stored.** It is `SUM(delta)` over the ledger, so the wallet and its history cannot
disagree — there is no second copy to drift. A sum below 0 is shown as 0. Every movement of units writes a
row with the amount of that day, so a new price in the catalog does not change the past:

| Column | Purpose |
|---|---|
| `account` | whose units |
| `delta` | signed; negative is a purchase |
| `kind` | `action`, `reward`, or `grant` for what nothing in the game caused |
| `code` | the code of the action or the reward |
| `note` | why, for a grant — `registration bonus`, or `changed by the owner of the server` after [`grant units`](players-and-accounts.md#extras-units-and-rewards) |
| `at` | when |

That is what makes "when did I get these points, and what did I spend them on" answerable, which a
stored integer never could.

An action is paid once and a reward bought once, each in one transaction with its row. What costs or pays
nothing has no row, and neither has a reward that the owner gives with `grant reward`.
Rewards are bought in the overlay, see [uplay.md](uplay.md#buying-a-reward).

## Profile editing over REST

Which fields the overlay posts, what is stored and what is refused: [Editing the profile](uplay.md#editing-the-profile).

**The reply contract is inverted, and this is the part that wastes an afternoon.** A bare scalar root
reading `"0"` means *failure*; the page silently navigates back. Anything else is success. A refusal
needs a non-200 status **and** a non-empty body:

```
<FaultNum>26</FaultNum><FaultDesc>Uplay: EmailNotAvailable</FaultDesc>
```

An empty body falls off the end of the client's fault table with no log and no alert, which is how a
rejection becomes a page that simply does nothing. `FaultNum` 26 is validation and 12 is the age
restriction; **every other value raises a fatal dialog that exits the browser.**

**Every field has a column of its own in `accounts`.** One that is not recognised is named in the log and not stored,
and so is a date that cannot be read: a wrong packed value is indistinguishable from a real one, and would go out on
both protocols.

**A fault applies to a submission and not to a field within it.** The Go server once dropped a changed e-mail address
and answered with success, so the page showed the new address and the account kept the old one. A player cannot tell
that apart from a server that lost their edit. So the server refuses the whole form, out loud.

### What a new account is created holding

Nothing is made up when it is served, but for the country `US` in the menu of an account that has none. Every field the overlay reads exists from the moment the account
does, so an empty value is a value the player has not set rather than a gap something downstream
fills in. The registration screen asks for none of these — username, e-mail, password and two
checkboxes is the whole form; the country and language that arrive with it are the console's own, not
fields of the form ([port note](../research/notes/2026-12-24-message-port.md), "The account calls").

| Field | Seeded | Why |
|---|---|---|
| date of birth | `01-01-1980` | the overlay is believed to refuse players it reads as under age, and an empty date is what that gate would see |
| avatar | `9` | an identifier the overlay resolves through `iconCollection`; an unresolvable one shows nothing. Nine is the Brotherhood Ezio |
| gender | `M` | the letter a live edit through the overlay actually posted, which is what establishes the format. The one seed that asserts something about the player rather than standing in for a missing setting |
| first name, last name, timezone, quote | *(empty)* | the honest answer to a question the player has not been asked |

**Gender is the one field the two protocols still answer differently.** The column is the letter the
overlay posts; the RMC `ACCOUNT` structure carries a `u32`, and no mapping between them is
established, so the RMC field stays zero rather than being given an invented number. What would
settle it: a retail `ACCOUNT` capture for a player whose gender is known, or the client code that
reads the field.

## Constraints that shaped this

1. **A `0x1D` call must not be answered with an error, except to refuse a sign-in.** Method 4's reply is
   empty, so its refusal is the error `0x80090004` ([port note](../research/notes/2026-12-24-message-port.md), "The account calls"). For the others an
   error kills the client's sequencer, so `if_unreadable` has a reply for each, and that error for method 4. `if_handler_fails` has the same replies for all but
   method 4, which gets the usual error then. Every method answers with a well-formed
   body, including on failure — and a failure reply still writes a complete, zeroed `ACCOUNT` before
   the problems list, because the client decodes the structure before it reaches them.
2. **An empty list is safe; an empty string is not.** A count of zero is just a count. Three
   zero-length strings on method 5 crashed the console outright, faulting on `stdu r1,-0x80(r1)` —
   a function recursing until the stack is gone, which is what the chunker that cuts the document
   into screen-sized pieces does when given nothing to consume. See below.
3. **Credentials cannot ride the Quazal transport.** The client derives its ticket key from a
   compile-time placeholder plus the principal ID, so the transport authenticates nothing about the
   player. Only `0x1D` can carry a real credential.
4. **A destructive statement does not belong in a list that runs on every open.** `src/acb/storage/database.py` runs each
   change of the schema once, by the version that the database has. The Go server ran its whole list at every start. A
   `DROP TABLE` in it would have emptied a backup that somebody restores years later. And a new column in a
   `CREATE TABLE IF NOT EXISTS` works on a fresh database and silently does nothing on one that already has the table, so
   it passes every test and fails in the field.

## Still open

- **What a verified ticket does not say.** That RPCN signs its tickets, and how, is in
  [authentication.md](authentication.md#playstation-network-tickets). It proves that RPCN issued the ticket, not that the
  connection presenting it is the one it was issued to: whoever observes it can use it until it expires, some 15 minutes.
  The online configuration carries the same kind of ticket in a query string over plaintext HTTP.
- **Whether a *real* PS3 keeps its keepalives going while the overlay is on screen.** Measured under
  RPCS3 and answered there -- see [the measurement](#the-game-keeps-pinging-while-the-overlay-is-open) -- but the console
  this emulates has never been
  asked. If retail hardware suspends the game harder than the emulator does, the connection falls silent, the server
  ends it after 60 seconds, and the overlay's token ends with it.
- **Whether the failure message actually reaches the screen.** Both fixes above are traced as far as
  the event the overlay posts — the problem-code path to `0x115384`, the sign-in refusal to the
  formatter at `0x13C9E8`. That the posted event is what the sole `UPlayMessageBox` raiser at
  `0xE8B9C` renders is **inferred**, not walked end to end. A photograph of the screen settles it.
- **A taken username cannot stop registration from inside the reply.** The problem list controls the
  *message* and not the *outcome*: the completion poll writes `+0x84 = 2` before it examines the list,
  and the problem branch never revises it, so the screen shows the right sentence and advances anyway.
  Whether anything else can refuse a registration is not established.
- **The link app never listens for its own error event.** The overlay raises `UplayLinkAppError` from
  two sites; `UplayLinkApp.feu` registers no handler for it and the string does not occur in the file.
  That is a defect in the shipped disc build, with no server involved, and it is why a failure that
  does reach the controller presents as a frozen spinner rather than a message.

## Which player the overlay is asking about

The Uplay overlay is a separate process from the game, and its page **never says who it is.** It puts the
literal string `UplayUserId` where a player identifier belongs -- a compile-time constant, three
writes in the whole SWF and all three the same literal -- and the command line the game launches it
with carries no identity either. See [`uplay.md`](uplay.md#the-overlays-identity-decoded--2026-08-25) for the decode.

What does say it is the native program around the page. It asks for a token with `GetUserToken` (`0x78` method 11), and
sends the text of the reply as the header `Token` with its web requests, as seen on 2026-12-25. See
[Authentication on the REST surface](uplay.md#authentication-on-the-rest-surface).

**There is no fallback.** No token, no identity, no answer. Three rules that inferred the player from
server-side state were written for the Go server and all three removed -- most recent sign-in, most recent of two
signals, and source address -- because a guess that loses hands one player another player's balance,
purchases and profile.

### What the token is, and is not

It is a **bearer credential**: whoever holds it is treated as that player until it ends
(`src/acb/game/overlay_tokens.py`). So:

- It has 192 random bits. It is never derived from the principal -- those are handed out
  sequentially, and a guessable token would be an enumerable one.
- **Only its hash is kept**, and only in memory.
- One live token for each game connection. A new `GetUserToken` replaces it, and it ends with the connection or when the
  server stops. The overlay must then be opened again.
- **Never logged.** The log has a short label that is made from it and leads nowhere.
- An explicit `{userId}` in the path is still checked against the token and refused on mismatch. It
  is a consistency check, not a second way in.

**It is not authentication.** It stands for the player of the game connection, and who that is rests on
`Authentication.Login`, which takes any name, unless `server.ticket_trust` is `enforce`. And HTTP is not encrypted:
whoever can read the traffic can take the token off the wire. It makes the server **correct for multiple honest
players**, which is the problem it exists to solve. That it ends with the connection bounds a leak: somebody who finds it
later, in a recording, has nothing.

### Other carriers, and what became of them

The Go server did not know the header. It put a token into the path of the address that the overlay gets for its
requests, where it is in every line that records an address. What was found while looking for something better:

| Carrier | What was found |
|---|---|
| A cookie | Ruled out by experiment, see below. The client never initialises cellHttp's cookie subsystem |
| TLS | `UPlayBrowser.ppu.elf` has no TLS library at all -- no `SSL_CTX`, `openssl`, `sceSsl` or `TLSv1`. It sets `cellHttpClientSetSslCallback` but nothing behind it |
| A part of the path | Works: what `uplay_WebServiceBaseUrl` has comes back on every request |
| The header `Token` | What the overlay was made for, and what this server uses |

**Cookies.** The overlay's binary is full of libcurl's cookie machinery -- the jar, the parser, the domain matching,
even the "failed to save cookies" warning. **That is the wrong stack.** The overlay's REST transport is **cellHttp**, the
PS3 system HTTP library: `cellHttpCreateTransaction`, `cellHttpSendRequest`, `cellHttpRecvResponse`. libcurl is
linked in but is not what carries these requests, and its cookie strings are dead code in a
statically linked library.

On PS3, cellHttp only handles cookies if the application initialises that subsystem --
`cellHttpInitCookie`, the send and receive callbacks, the export/import pair. `UPlayBrowser.ppu.elf`
references **none of them**, while explicitly setting `cellHttpClientSetAutoRedirect`,
`SetProxy`, `SetSslCallback`, `SetUserAgent` and `SetVersion`. It configures what it wants, and
cookies are not on the list.

Confirmed live by elimination, with the Go server: served the cookie alone, with the path segment removed, the overlay
returned nothing and identified nobody. **This is not an
emulator gap** -- a real console would do the same, because the application never turns cookies on.
Nor is it a matter of how the cookie was spelled: there is no cookie handling active on the
transport at all.

### The game keeps pinging while the overlay is open

The token ends with the game's connection, and the server ends a connection after 60 seconds of silence. So it matters
that the game goes on sending its keepalives while the player browses the overlay.

It does, under RPCS3. Measured with the Go server on 2026-08-25, 23:19 to 23:23, one console idling in the overlay for
four minutes while the time of its last packet was sampled every ten seconds: **it advanced by exactly ten seconds on
all twenty-four samples and never once stalled.**

Two things it does not establish. It was measured **under RPCS3, not on retail hardware**, and a real
console suspending the game harder is exactly how this answer would stop holding. And the console was
**idle in the overlay rather than navigating it**; that should not matter, since keepalives come from
the game and not from the overlay's HTTP traffic, but it was not varied.

### An honest client claims only itself

Measured with the Go server on 2026-08-25, 23:42 to 23:53, one signed-in session under RPCS3 in single player:

| Signal | Count | What ran |
|---|---:|---|
| a ticket asked for in another principal's name | 0 | `RequestTicket` with the player's own principal, on a connection logged in as that player |
| CONNECT claims a principal the ticket was not issued for | 0 | two CONNECTs with a ticket, both claiming the player's own principal |
| CONNECT claims a principal with no ticket behind it | 0 | no CONNECT with a challenge came without a ticket |

So the server gives a ticket only for the principal that logged in on the connection, and with `enforce` prefers the
principal of the ticket to the one that the CONNECT claims.

**A later `Login` on the same virtual port changes who the connection is.** Port 14 logged in as `Tracking` (105) at
23:51:14 and again as the player at 23:52:16, and the `RequestTicket` that followed
carried the second identity. So "the principal that logged in on this connection" means *the most
recent* login, not the first. A refusal written against a pinned first identity would reject the
console's own normal sequence.

### What retail's security actually rested on

`Authentication.Login` takes a bare username and issues a ticket for whatever principal that name
resolves to. That is not a shortcut this project took -- it is what the protocol does. Retail's
`Login` was a name too. The security was never in that call: it was in the PlayStation Network ticket
being **signed by Sony** and checked by whoever cared.

Which is why hardening `Login` is not on the list and never will be. There is nothing to harden; the
call is not where identity was ever established. What closes the gap is checking the ticket's signature, which
[strict mode](authentication.md#strict-mode) does.

**A player logging in under somebody else's name and presenting their own entirely genuine, correctly signed ticket
forges nothing.** Only the name and the account in the ticket give them away, and only if something compares them. Strict
mode does. Its binding is **trust on first use**: the first valid ticket for a name binds the player, and everything
after has to match. That does not establish who the first ticket belonged to -- only that the
player cannot change hands afterwards.

### If a second game comes

Everything here hangs on a principal, and a principal is **this** server's allocation. The Uplay overlay is not ACB's; it
is Ubisoft's, shared across titles, and a second game server beside this one would allocate its
own principals for the same human being. The identity that crosses titles is the PlayStation Network account in the
ticket, `players.psn_issuer` and `psn_account`. Nothing of this is built.

### A link stays, on purpose

The password is only checked when a player is linked to an account. After that the client never asks for it again: a
player cannot log out, and nobody is put out over a wrong password. Ubisoft's system worked like that, and this
server keeps it for the sake of accuracy. Only the owner of the server can end a link, with
`accounts set-password --sign-out`.

### Credential edits are off by default

Changing the Ubisoft password or e-mail through the overlay is refused unless `credential_edits = true` stands under
`[uplay]`. Everything else the surface exposes is bounded damage;
taking the password is account takeover, and it is the highest-value thing a leaked token could buy.
The overlay's edit form posts only the new value, so there is no current password to
re-authenticate against.

A token is good only while the player is connected, so taking an account needs somebody on the network **while the player
is playing**. That bounds a leak, it does not authenticate anybody: below `enforce` anyone can sign in under the player's
name. Turning edits on is a judgement about *your* network, not a statement that the surface became safe.
