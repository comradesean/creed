# Accounts, credentials and the unit ledger

How a player registers a Ubisoft account on the console, how the password is stored and checked, and
how Uplay progress is bound to the account rather than to the console.

**Which server this describes.** The registration, the passwords, the sign-in and `GetAccount` are those of
the Python server, `src/acb/services/account.py` and `src/acb/storage/accounts.py`. So are the units, the
rewards, the actions and the welcome page: `src/acb/services/rewards.py` and `src/acb/storage/units.py`. That
was shown with simulated players only; what is said to be live or observed was seen with the Go server. The
pages of the overlay and the session token still describe the Go server, as do all settings called `ACB_...`. What
the Python server does there is in uplay.md, [Buying a reward](uplay.md#buying-a-reward) and
[Editing the profile](uplay.md#editing-the-profile). [Live test 4](../research/notes/live-test-4.md) is the guide to try
it with the real overlay.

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
language, on registration, and the login field on sign-in. A live registration arrived carrying
`"qweer@gmail.com "`: the on-screen keyboard left a trailing space in the field. Stored as it came,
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

Both were reported unchecked however they had been ticked. `OptInUbisoft` and `OptInThirdParty` were
hardcoded `false` on the user document and never assigned at all on the bootstrap document, so the
answer was written down at registration and then never read.

They round-trip through the same columns in both directions. An edit posted from the overlay arrives
as an ordinary `KeyValuePair`, and `UpdateUbiProfile` recognises the two names and writes the columns
rather than filing them as profile rows — otherwise registration and the edit page would write to
different places and the page would keep showing whatever was ticked at registration.

The wire value is the literal **`"true"` or `"false"`**, lower case, in both directions. The
notifications page builds `optIn = checkbox.selected ? "true" : "false"` and posts it as a
`KeyValuePair`; the bootstrap parser compares `getValue() == "true"`, and Go's XML encoder writes a
bool as exactly that. Other spellings are accepted as tolerance rather than guesswork, and anything
that does not read as a boolean is stored as a profile field instead of being dropped, so an
unexpected one can be found by looking.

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

This is worth stating plainly because the Go server used to answer method 7 with the catalog every time,
so every sign-in claimed the account was new and had just earned units it had not.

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
to the account. A sign-in that checked the old password while the new one was set is refused. The Go server used
argon2id, which the standard library does not have, so its hashes cannot be checked here.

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
- **The memory.** A hash needs 16 MB. Without them the call gets an error and the log has `call.unhandled`: it says
  nothing about the password, so there is no `account.sign_in_refused`.
- **The name and the e-mail address** of a new account. If somebody else took one, the reply says so as usual.

One hash is made at a time and 16 more can wait, so the last of them waits about 15 seconds. One IP address has at most 8
of these 17 places at once, so that it cannot keep all others from signing in. A call without a place is answered
at once as if the database had failed, with `call.no_room` in the log. No limit is known for how long the game waits for a
reply. When the server stops, it waits for the hash that is being made and forgets the others. A new password from the
Uplay overlay has [threads of its own](uplay.md#editing-the-profile).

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

The Go server at first answered a wrong password with success and signed nobody in. **The console believed it
and congratulated the player on an account they had not signed in to**, for a username that did not exist
too.

## `GetAccount` and the sign-in screen

A player with a link gets the stored account and `exists` true. The password is always empty and the gender
0. The identifier is made from the principal, not from the account, as the overlay gives it back to say
which player asks.

A player without one is told the truth: only the identifier, and `exists` false. That sends the console to
its sign-in screen. The Uplay overlay does the same: it stops at its login screen, asks for no token and never
gets to its menu (seen with version 1.0 in RPCS3 on 2026-12-25). **That a player can sign in there with the Python
server has not been shown**; [live test 4](../research/notes/live-test-4.md#part-6-the-screens-to-sign-in), part 6,
tries it. If players get stuck there:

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

In the Go server, `MigrateProgressToAccount` moves older progress, which was kept by principal, onto the
linked account.

## Profile editing over REST

This is the Go server. For the Python server see [Editing the profile](uplay.md#editing-the-profile).

The overlay's account pages became reachable once the bootstrap was restored, and they were live and
broken — they POST to routes that only answered GET, so every submission 404'd with an empty body.

```
POST {userId}/UserInfos   <ArrayOfKeyValuePair><KeyValuePair><Key>…</Key><Value>…</Value></…>
POST {userId}/Profile     <ArrayOfUserProfileData><UserProfileData><Field>Quote|Avatar</Field>…</…>
```

**The reply contract is inverted, and this is the part that wastes an afternoon.** A bare scalar root
reading `"0"` means *failure*; the page silently navigates back. Anything else is success. A refusal
needs a non-200 status **and** a non-empty body:

```
<FaultNum>26</FaultNum><FaultDesc>ns: EmailNotAvailable</FaultDesc>
```

An empty body falls off the end of the client's fault table with no log and no alert, which is how a
rejection becomes a page that simply does nothing. `FaultNum` 26 is validation and 12 is the age
restriction; **every other value raises a fatal dialog that exits the browser.**

**Every field lands in a column of its own on `ubi_accounts`. An unrecognised one is reported to the
log and not stored.**

There used to be a `ubi_profile` catch-all holding the unknown ones, on the grounds that the client
can post a field no page here has implemented and losing it silently would be worse. The table is
gone — it was the same key/value workaround as everything else in this section, and once nothing read
it, it was a second answer waiting to disagree with the first. What replaced it is the half that
mattered: `UpdateUbiProfile` returns the names it did not recognise and the handler logs them at
Warn. The value does not survive; the fact that the client sent it does, which is what makes anyone
look. An unreadable date or opt-in arrives the same way.

The first half used to be the whole story, and it was a workaround for constraint 5 rather than a
design. It cost a second read on every page, a second write path, and an RMC side that described the
same player differently because it could not reach the rows at all — `FirstName`, `LastName` and
`DateOfBirth` were fields on the wire structure that nothing ever assigned. All three now come off
the account row, so both protocols answer with one player.

| Posted field | Where it goes |
|---|---|
| `FirstName`, `LastName`, `Gender`, `Timezone`, `Avatar`, `Quote` | their own columns |
| `DateOfBirth` | `ubi_accounts.date_of_birth`, packed on the way in |
| `Email` | `ubi_accounts`, with its folded twin, because it carries the uniqueness |
| `OptInUbisoft`, `OptInThirdParty` | their own columns, as registration writes them |
| `Password` | a real password change, re-hashed through `auth.HashPassword` |
| anything else | reported to the log, not stored |

Inbound, `dateOfBirth` is `dd-mm-yyyy` and names are `escape()`d. **A date that will not parse is
left in `ubi_profile` rather than stored as a date**, because a wrong packed value is
indistinguishable from a real one on both protocols and goes out on both, while a leftover row is
visible and fixable.

### What a new account is created holding

Nothing is invented at serving time. Every field the overlay reads exists from the moment the account
does, so an empty value is a value the player has not set rather than a gap something downstream
fills in. The registration screen asks for none of these — username, e-mail, password and two
checkboxes is the whole form; the country and language that arrive with it are the console's own, not
fields of the form ([port note](../research/notes/2026-12-24-message-port.md), "The account calls") — which is how the same field came to be served as
`"UTC"` from one document and `"0"` from another.

| Field | Seeded | Why |
|---|---|---|
| date of birth | `01-01-1980` | the overlay is believed to refuse players it reads as under age, and an empty date is what that gate would see |
| avatar | `9` | an identifier the overlay resolves through `iconCollection`; an unresolvable one shows nothing. Nine is the Brotherhood Ezio |
| gender | `M` | the letter a live edit through the overlay actually posted, which is what establishes the format. The one seed that asserts something about the player rather than standing in for a missing setting |
| first name, last name, timezone, quote | *(empty)* | the honest answer to a question the player has not been asked |

A one-time `CarryProfilesToColumns` moved the old rows into the columns at startup and was removed
once it had run — see the note below on why that was safe here and would not be elsewhere.

**Gender is the one field the two protocols still answer differently.** The column is the letter the
overlay posts; the RMC `ACCOUNT` structure carries a `u32`, and no mapping between them is
established, so the RMC field stays zero rather than being given an invented number. What would
settle it: a retail `ACCOUNT` capture for a player whose gender is known, or the client code that
reads the field.

## Constraints that shaped this

1. **A `0x1D` call must not be answered with an error, except to refuse a sign-in.** Method 4's reply is
   empty, so its refusal is the error `0x80090004` ([port note](../research/notes/2026-12-24-message-port.md), "The account calls"). For the others an
   error kills the client's sequencer, so `if_unreadable` has a reply for each, and that error for method 4. Every method answers with a well-formed
   body, including on failure — and a failure reply still writes a complete, zeroed `ACCOUNT` before
   the problems list, because the client decodes the structure before it reaches them.
2. **An empty list is safe; an empty string is not.** A count of zero is just a count. Three
   zero-length strings on method 5 crashed the console outright, faulting on `stdu r1,-0x80(r1)` —
   a function recursing until the stack is gone, which is what the chunker that cuts the document
   into screen-sized pieces does when given nothing to consume. See below.
3. **In the Go server, `internal/services` never imports `internal/store`.** Services take function hooks wired in
   `cmd/acbserver/main.go`. `internal/uplay` is the exception and takes the store directly — wired in
   `cmd/uplayserver/main.go`, a separate process from the RMC services, sharing only the database file
   (see the WAL note in `internal/store/store.go`).
4. **Credentials cannot ride the Quazal transport.** The client derives its ticket key from a
   compile-time placeholder plus the principal ID, so the transport authenticates nothing about the
   player. Only `0x1D` can carry a real credential.
5. **~~The migration mechanism cannot express `ALTER TABLE`.~~ Retired.** It shaped the schema for
   a long time, so it is left here rather than deleted: the schema was a `[]string` of
   `CREATE ... IF NOT EXISTS` re-run on every open, which meant new state could only go in new
   tables, and `ubi_profile` being key/value was a consequence of that rather than a preference.
   The trap is worth remembering — editing a `CREATE TABLE IF NOT EXISTS` to add a column works on a
   fresh database and silently does nothing on one that already has the table, so it passes every
   test and fails in the field.

   `internal/store` now also carries a `columns` list of `{table, column, definition}`, applied by
   `addColumns` after the schema loop: it reads `pragma_table_info` and issues `ALTER TABLE ... ADD
   COLUMN` for what is missing. Idempotence comes from asking the database what it has rather than
   from a version counter that can disagree with it, and a column is declared once, in that list,
   never also in the `CREATE` — so a fresh database and a four-month-old one take the same path.
   SQLite wants a constant default on `ADD COLUMN`, which is why each is `TEXT NOT NULL DEFAULT ''`.

## Still open

- **~~PS3 identity has no production caller.~~** Closed. `secure.go:recordNPAccount` records it and
  `cmd/acbserver/main.go:431` wires the hook; a live row reads `principal=65536 online_id="comradesean"
  np_account=334697`. What remains is that a principal which never registers a station keeps a NULL,
  as `mgnomad2` does.
- **~~`Authentication.RequestTicket` seals whatever source principal its caller names.~~** Closed
  2026-08-26. A ticket is now issued only for the principal that logged in on that connection, and a
  connection that never logged in is refused too -- there is nothing there to check a claim against.
  Logged-and-issued from 2026-08-25 through every live session first, and the mismatch never fired:
  the console asks in the name it logged in under. `ErrCoreAccessDenied` in both cases.

  The other half is built too, under the same setting: `ACB_TICKET_TRUST` also
  decides whether a CONNECT may identify itself as a principal its ticket does not name. **Enforcing
  means preferring the sealed principal, not refusing the connection**: a disagreement this server
  can answer correctly is not worth stranding a console over, and the claim is the half with no
  evidence behind it. A claim with no openable ticket behind it identifies nobody -- that CONNECT was
  decrypted with the fixed fallback key every client has, so the claim is asserted and nothing more,
  and an expired ticket reads the same way.
- **~~Whether an RPCN-issued ticket can be verified against a published RPCN key.~~** Answered
  2026-08-26: **yes**, and it is built. RPCN signs the ticket's body section with ECDSA on
  **secp224k1** and ships the public half as `ticket_public.pem` in its own repository. The digest is
  **SHA-224**, measured rather than documented — every candidate was tried against a real captured
  ticket and only SHA-224 verified. The signed message is the body section *including* its four-byte
  `0x3000` + length header, because rpcn's `TicketData::write` emits the tag and length before
  recursing. Verified independently twice, in two implementations.

  `ACB_TICKET_TRUST` (`off` | `log` | `enforce`, default `off`) and `ACB_TICKET_KEY` govern it,
  and both places a ticket is trusted honour it — `RegisterEx`, and the online-config request that
  mints an Uplay session token. Go's standard library cannot do this curve: `secp224k1` is a Koblitz
  curve and `crypto/elliptic` only implements the a=-3 NIST ones, so `internal/npticket/secp224k1.go`
  carries its own verify-only arithmetic.

  **What it does not establish**, and the reason `enforce` is not a default: the digest is per-RPCN-instance
  configuration, so a console pointed at a private instance signing with SHA-256 reads as invalid and
  is indistinguishable in the log from a forgery. The Go server admits a ticket of Sony's even under
  `enforce`, because it has no key for it. This document called that key unobtainable, which is wrong: it
  can be computed from genuine tickets ([Sony's signature](authentication.md#sonys-signature)). The Python
  server refuses such a ticket until it has the key. And a verified ticket proves RPCN issued it, not that the connection
  presenting it is the one it was issued to — it stays replayable within its validity window by
  anyone who observes it, which on the Uplay path means a query string over plaintext HTTP.
  `ACB_UPLAY_REQUIRE_SESSION` is what narrows that, and the two should be read together.
- **Whether a *real* PS3 keeps its keepalives going while the overlay is on screen.** Measured under
  RPCS3 and answered there -- see the live measurement under [Binding the token to a live RMC
  session](#binding-the-token-to-a-live-rmc-session) -- but the console this emulates has never been
  asked. Retail hardware suspending the game harder than the emulator does is the way this answer
  stops holding, and it is the reason the grace window has not been tightened.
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

**This is the Go server.** The Python server puts nothing into the path. It gives the overlay a random token in the
reply to `GetUserToken`, and the overlay sends it back as the header `Token`, as seen with the real one on
2026-12-25. It is valid until the game connection that it was given to ends. A restart of the server ends it too, and
the overlay must then be opened again. See
[Authentication on the REST surface](uplay.md#authentication-on-the-rest-surface). What is said below about the
path as the only carrier was written before that header was found.

The Uplay overlay is a separate process from the game and **never says who it is.** It puts the
literal string `UplayUserId` where a player identifier belongs -- a compile-time constant, three
writes in the whole SWF and all three the same literal -- and the command line the game launches it
with carries no identity either. See [`uplay.md`](uplay.md) for the decode.

So the server tells it. Every online config request carries a PSN ticket; the ticket names a player;
this server mints a **session token** for that player and folds it into the
`uplay_WebServiceBaseUrl` it hands back.

### Cookies were tried, and ruled out

A session cookie looked like the better carrier and probably what retail used: it stays out of the
request path, and so out of logs, out of `Referer`, and out of every line that records a URI. The
overlay's binary is full of libcurl's cookie machinery -- the jar, the parser, the domain matching,
even the "failed to save cookies" warning.

**That was the wrong stack.** The overlay's REST transport is **cellHttp**, the PS3 system HTTP
library: `cellHttpCreateTransaction`, `cellHttpSendRequest`, `cellHttpRecvResponse`. libcurl is
linked in but is not what carries these requests, and its cookie strings are dead code in a
statically linked library.

On PS3, cellHttp only handles cookies if the application initialises that subsystem --
`cellHttpInitCookie`, the send and receive callbacks, the export/import pair. `UPlayBrowser.ppu.elf`
references **none of them**, while explicitly setting `cellHttpClientSetAutoRedirect`,
`SetProxy`, `SetSslCallback`, `SetUserAgent` and `SetVersion`. It configures what it wants, and
cookies are not on the list.

Confirmed live by elimination: served the cookie alone, with the path segment removed, the overlay
returned nothing and identified nobody (`identifiedBy="no session token"`). **This is not an
emulator gap** -- a real console would do the same, because the application never turns cookies on.
Nor is it a matter of how the cookie was spelled: there is no cookie handling active on the
transport at all.

So the path segment is the carrier, and it is the only one available.

TLS is not an option and never was: the overlay's binary has no SSL library of any kind -- no
`SSL_CTX`, no `openssl`, no `sceSsl`, no `TLSv1` -- which is why the cookie is not marked `Secure`.
Marking it so would stop it ever being sent. The overlay reads that base URL as a host variable and
prefixes it onto every REST call, so its requests carry an identity it has no idea it is carrying.
The channel is proven independently: the project's own `uplay-probe` marker is injected in the same
place and comes back on every request.

**There is no fallback.** No token, no identity, no answer. Three rules that inferred the player from
server-side state were written and all three removed -- most recent sign-in, most recent of two
signals, and source address -- because a guess that loses hands one player another player's balance,
purchases and profile.

### What the token is, and is not

It is a **bearer credential**: whoever holds it is treated as that player until it expires. So:

- 192 bits from `crypto/rand`, base64url, checked against a fixed charset before it is looked up,
  logged, or joined into a path. Never derived from the principal -- those are handed out
  sequentially, and a guessable segment would be an enumerable one.
- **Only the hash is stored.** A dump of the database must not hand anybody a live credential.
- One live token per player, minted afresh on every online config fetch and replacing the last, with
  a hard ceiling on top. The overlay fetches on every launch, so a copy taken from a log or the wire
  dies with the launch it was made for.
- **Never logged.** Every line that prints a request URI is redacted centrally in `dispatch`; logs
  carry a short non-reversible session id instead. A tokened path is also refused by the upstream
  content fetcher, which would otherwise put it in a `GET` line to Ubisoft's CDN.
- An explicit `{userId}` in the path is still checked against the token and refused on mismatch. It
  is a consistency check, not a second way in.

**It is not authentication.** The PSN ticket it is minted from was not verified when this was written. RPCN's can be, and
Sony's once its key for this game is known ([authentication.md](authentication.md#sonys-signature)).
Reading a name out of an unchecked one is exactly as trustworthy as reading the name a client types into `Login`,
which is what the RMC side already does, so this inherits that weakness rather than adding one. The
ticket path deliberately **never creates an account**: it looks players up and nothing more, because
account creation behind an unauthenticated HTTP GET would let anyone mint principals at will.

The residual risk cannot be removed: plaintext HTTP, an unverifiable ticket, and a client that
cannot be patched. Anyone with access to the network can take a token off the wire, or skip it
entirely and log in over RMC as any player they can name. The token does not make this server secure
against that. It makes it **correct for multiple honest players**, which is the problem it exists to
solve.

### A better carrier is wanted, and none exists

The path segment works, and it is the weakest part of this design. A token in a URL is a token in
every log line, every proxy record and every `Referer` that URL touches. This project redacts it
centrally, refuses it at the upstream fetcher and rotates it on every launch precisely because the
carrier cannot be made safe -- the mitigations exist to bound a leak, not to prevent one.

**What would be better, in rough order of preference:**

| Carrier | Why it would be better | Why it is not available |
|---|---|---|
| A cookie | Out of the path entirely, so out of logs and `Referer` | Ruled out by experiment -- see above. The client never initialises cellHttp's cookie subsystem |
| An `Authorization` or custom header | Same benefit; standard; trivially rotatable | **It is available**, which was found later: the overlay sends the text of `GetUserToken` as the header `Token`. The Python server uses it, the Go server does not |
| TLS, with the token in the request rather than the path | Stops a passive listener on the LAN reading it | `UPlayBrowser.ppu.elf` has no TLS library at all -- no `SSL_CTX`, `openssl`, `sceSsl` or `TLSv1`. It sets `cellHttpClientSetSslCallback` but nothing behind it |
| Binding the token to a live RMC session | A captured token would die when the player stops playing, forcing an attacker to be concurrent rather than patient | **Built**, and off by default -- it observes rather than refuses until the keepalive question below is measured. See the section after this one |

The cookie and TLS are blocked by the client, not by this server. The overlay cannot
be patched into cooperating: it is a separate process whose HTTP layer is compiled into a host binary
this project does not modify, and whose Flash layer sends a compile-time literal where an identity
belongs.

**So this stays the carrier until something changes**, and the honest summary is the one at the end
of the previous section: the token does not make this server secure against anyone with access to
the network. It makes it correct for multiple honest players. The RMC-session binding in the last
row is now built, and it does not change that summary -- it expires what leaked rather than
authenticating anybody.

### Binding the token to a live RMC session

The last row of that table is the only entry not blocked by the client, so it is the one that gets
built if this ever leaves a LAN. What it is worth, and what it is not, is written down here rather
than left to be rediscovered.

**It is not a carrier, and it replaces nothing.** The three rows above it are alternatives to the
path segment; this one is not. The token still travels in the path, still rotates on every launch,
still lives in `uplay_sessions`. What changes is a single place -- `store.UplaySessionPrincipal`,
which today admits a token on three conditions (the shape matches, the hash is on file, the expiry
has not passed) and would admit it on a fourth: that the principal has lately been seen on a live
connection. Same carrier, one more condition at the door.

**It bounds a leak. It is not authentication, and it cannot become authentication**, because there is
nothing authenticated to bind *to*. The RMC session's identity is asserted by the client at every
layer this server can see:

| Layer | What establishes identity | What checks it |
|---|---|---|
| `Authentication.Login` | a name the client types | nothing -- an unseen name mints a principal |
| the Quazal transport | a ticket key from a compile-time placeholder plus the principal ID | nothing about the player (constraint 4) |
| `Secure.RegisterEx` | a PlayStation Network ticket | nothing -- `describeLogin` decodes and logs it, and says so |
| CONNECT | a claimed `PrincipalID` | nothing -- the ticket's sealed PID is never compared, see Still open |

So "bound to a live RMC session" reads, in full, as "bound to a session whose identity anyone on the
network can claim". Chaining an unverified assertion to a second unverified assertion does not
produce a verified one. An attacker who can take a token off the wire already has a cheaper route:
open a connection, `Login` under the player's name, fetch the online config, and be minted a token of
their own. Session binding puts nothing at all in front of that attacker.

#### What it does buy, precisely

One attacker, and a real one: **the patient, non-concurrent one.** Somebody who reads a token out of
a proxy record, a `Referer`, or an archived capture, weeks after the console that made it was
switched off. Today that token lives until `store.UplaySessionTTL` -- twelve hours -- or until the
next launch re-mints. Binding shrinks it to *while the console is actually connected*.

That aims at the right thing. The path segment's whole weakness is that it leaks into durable
records, and this is the mitigation that expires what leaked. It also hands over revocation on
disconnect for free, and gives one obvious place to notice a token arriving from a second address.
It does not make the carrier safe, and it stops nobody who is on the LAN at the time.

#### The RPCN chain, and where it actually breaks

The honest version of "the authentication is the RPCN login" is that **for an honest client it is
true, and this server cannot tell an honest client from any other.** The chain is real: a player logs
in to RPCN, RPCN issues a ticket naming them, `npticket` reads `AccountID` out of it,
`AccountByNPAccount` resolves that to a principal, and `ubi_links` resolves the principal to the
Ubisoft account whose progress this all exists to protect. Nothing in that chain is invented. Online
IDs are exclusive within one RPCN instance, so the name in a genuine ticket is not one a second
player could have registered.

Two things break it, and only the first is about encryption:

1. **The signature is retained and never checked** (`npticket.Ticket.Signature`). A ticket is
   therefore an assertion, not a credential, and a hand-made one is indistinguishable from an issued
   one. Whether an RPCN-issued ticket could be verified against a published RPCN key is **not
   established and is worth establishing** -- it would upgrade the HTTP side of this from "a name the
   client asserts" to "a name RPCN vouched for", which is a genuine step up and does not depend on
   TLS. It would still not bind a client to *one* RPCN instance.
2. **The RMC side never presents a ticket at all.** `Login` takes a name. So even a fully verified
   ticket on the HTTP side would be walked around by the other door, which is wide open and is where
   the progress actually lives.

Which is the useful correction to "this is the most secure we can make this path": **it is, and the
path is not the weak one.** Hardening the overlay's carrier past where it already stands has sharply
diminishing returns while `Authentication.Login` accepts a bare name. Plaintext HTTP is a real
exposure, but it is not the reason an attacker gets in; it is only the reason they need not bother
logging in.

#### The measurement that has to come first

The token is minted at the online config fetch, which happens **before any login exists** --
`cmd/uplayserver/main.go` says so where it handles the not-found case. The overlay then runs as a
separate process from the game. So:

**Do the client's keepalives continue while the overlay is on screen?** The reaper drops a connection
after sixty seconds of silence, measured against a ten-second keepalive and a worst observed live gap
of 20.02 s (`internal/gateway/reap.go`). If the game stops pinging while the player browses the
overlay, strict binding reaps the session out from under a browse that is still going, and a security
nicety becomes a functional regression. This is unmeasured. Nothing should be built on it until a
live session answers it.

#### What was built

`ACB_UPLAY_REQUIRE_SESSION`, taking `off`, `log` and `enforce`, **defaulting to `log`**:

| Value | What happens |
|---|---|
| `off` | presence is never consulted; the three original conditions decide |
| `log` | presence is consulted, a token that would have been refused is reported at Warn, and **admitted anyway** |
| `enforce` | such a token resolves to nobody, indistinguishable from expired or unknown, with no fallback |

An unrecognised value parses to `off` and fails the start, so a typo can never land on the one mode
that refuses players.

`internal/gateway` already stamped when it last heard from each connection -- that is what the reaper
reads -- so this publishes state that existed rather than tracking anything new. `presence.go` flushes
`(principal, last_seen)` on the reaper's ten-second cadence through two nil-by-default hooks, and
clears a row through `principalGone`, the point where a goodbye and a silence reap already converge.
The gateway does not import `internal/store`; `cmd/acbserver` wires the closures, as constraint 3
requires. Per-packet writes were rejected: WAL admits one writer, the Uplay server holds the same
file open, and the read is against a window of minutes.

`store.UplaySessionPrincipal` gained the fourth condition after the expiry check. Its signature did
not change, so `internal/uplay` needed no edit.

**`UplayPresenceGrace` is fifteen minutes**, and the generosity is the design rather than an
oversight -- see the measurement above. Tighten it only once that measurement exists.

**A failed presence lookup refuses nobody unless `enforce` was asked for.** This was got wrong first
time and is worth stating: `internal/uplay` turns any error from resolution into a refused request,
so propagating a query failure out of `log` mode would have locked every player out of the overlay
the moment the query broke -- from the mode whose entire purpose is to refuse nobody. WAL contention
with the game server writing the same file is the case that will actually arrive.

Two things the log cannot yet tell apart, both deliberate and both cheap to change if they bite:
a refusal under `enforce` reads in `uplayserver`'s log exactly like a genuinely expired token, since
the reason does not travel back to the caller; and presence is recorded for the secure endpoint only,
not the authentication one, matching `OnPrincipalGone`.

#### What the live console said

Measured 2026-08-25, 23:19--23:23, one console idling in the overlay for four minutes while presence
was sampled every ten seconds:

```
23:19:12  last_seen=23:19:07 (5s ago)
23:20:03  last_seen=23:19:57 (6s ago)
23:21:14  last_seen=23:21:07 (7s ago)
23:22:25  last_seen=23:22:17 (8s ago)
23:23:06  last_seen=23:22:57 (9s ago)
```

**`last_seen` advanced by exactly ten seconds on all twenty-four samples and never once stalled**, so
the game keeps sending its keepalives while the overlay has focus, and the failure this feature was
most likely to cause does not happen. The drift from five seconds to nine is the sampler's own, not
the console's: each sample costs about half a second and they accumulate against a flush on a fixed
tick.

The reading is only worth what the field it reads is worth, so: `flushPresence` records
`conn.lastIn`, which `handshake.go` stamps on each received datagram and which the reaper judges
silence by. An advancing stamp therefore means packets arrived. Had the flush recorded the wall clock
against whatever connections were in the registry, this table would look identical for a console that
had said nothing for four minutes.

Two things it does not establish. It was measured **under RPCS3, not on retail hardware**, and a real
console suspending the game harder is exactly how this answer would stop holding. And the console was
**idle in the overlay rather than navigating it**; that should not matter, since keepalives come from
the game and not from the overlay's HTTP traffic, but it was not varied.

So the grace stays at fifteen minutes. The measurement says it could be far tighter; nothing yet says
it should be, and the cost of it being too tight is a player locked out of a store page.

#### What the three log lines said on a real console

Measured 2026-08-25, 23:42--23:53, one signed-in session. All three observation-only lines ran and
**none of them fired**:

| Signal | Count | What ran |
|---|---:|---|
| a ticket asked for in another principal's name | 0 | `RequestTicket source=65536`, on a connection logged in as `comradesean` principal 65536 |
| CONNECT claims a principal the ticket was not sealed for | 0 | two ticketed CONNECTs, `fromTicket=true`, both claiming 65536 |
| CONNECT claims a principal with no ticket behind it | 0 | the fallback path was never taken by a challenge-carrying CONNECT |

Zero would mean nothing if the paths had not run, so: they ran. An honest client asks for a ticket in
its own name and claims that same name at CONNECT. Nothing here argues against enforcing either
comparison eventually; it is one session, on one emulator, in single player.

**One nuance the logs turned up, and enforcement has to handle it.** A connection's account is
reassigned by a later `Login` on the same virtual port. Port 14 logged in as `Tracking` (105) at
23:51:14 and again as `comradesean` (65536) at 23:52:16, and the `RequestTicket` that followed
carried the second identity. So "the principal that logged in on this connection" means *the most
recent* login, not the first. A refusal written against a pinned first identity would reject the
console's own normal sequence.

#### Presence is keyed on the wrong identity for a second game

Recorded now because the schema is cheap to change today and expensive later.

`presence.principal` is a principal, and a principal is **this** server's allocation -- minted by
ACB's own `Authentication.Login` into its own `accounts` table. The Uplay overlay is not ACB's; it is
Ubisoft's, shared across titles, and a second game server standing beside this one would allocate its
own principals for the same human being.

So as built, presence stamped by game B does not vouch for a token minted against game A's principal,
and the rule a player would meet is *"each title's overlay works only while that title is running"* --
stricter than intended, and stricter than it needs to be. The player is one person with one console.

The identity that crosses titles is **`np_account`**, the PlayStation Network account id out of the
ticket, which is now actually recorded (see Still open). The resolution that would hold up is token →
principal → `np_account` → presence for *any* principal sharing it. Then one live title vouches for
the console, and a title being down means that title does not work rather than the overlay does not.

Not built, and deliberately not built yet: there is one game, and a second one would bring its own
questions about whether the two share an `accounts` table at all. But `enforce` is on, and the day a
second title appears this is the row that decides whether its players can reach the store.

#### One setting, three mechanisms

This is the Go server. What `ticket_trust` does in the Python server is in
[authentication.md](authentication.md#strict-mode); it refuses more.

`ACB_TICKET_TRUST` governs all three checks that decide who a connection is, because they answer one
question and an operator who wants one of them wants all three. Three separate settings only invited
a deployment that enforced the easy one and logged the rest.

| Mechanism | What `enforce` does |
|---|---|
| the signature on a PSN ticket | a ticket that is unsigned or badly signed names nobody; one of Sony's is still admitted, as the Go server has no key for it |
| the CONNECT-claimed principal vs the sealed one | the sealed principal wins; a claim with no openable ticket identifies nobody |
| the principal vs the account in its ticket | refuses a registration whose verified ticket names a different account, or that has no usable ticket for a principal already bound |

The third is the one the other two cannot make. **A player logging in under somebody else's name and
presenting their own entirely genuine, correctly signed ticket forges nothing** -- `Login` takes an
unauthenticated name, so there is nothing there to refuse, and the signature is real because the
ticket is real. Only the account id gives them away, and only if something compares it. Before this,
`recordNPAccount` noticed the name disagreed, declined to *record* it, and let the impostor keep the
principal for the session.

The binding is **trust on first use**: the first ticket a principal presents binds it, and everything
after has to match. That does not establish who the first ticket belonged to -- only that the
principal cannot change hands afterwards. A lookup this server cannot run refuses nobody, the same
rule the Uplay presence check follows: a failure of ours is not evidence against a player.

`ACB_TICKET_SIGNATURES`, `ACB_CONNECT_PRINCIPAL` and `ACB_TICKET_IDENTITY` were the three settings
this replaced, and setting any of them now **fails the start**. Ignoring them would have been worse
than it sounds: every one of their defaults was the permissive value, so an operator who had written
`enforce` would have been running with the check off and nothing saying so.

#### A note on how freely this schema is changed

The profile went from key/value rows to columns, the rows were carried over, and the carry-over and
the old table were then deleted — all in one night. That is only defensible because of something
worth writing down: **this database holds one operator's test data.** There is one real account. A
migration that runs once, is verified against a copy of the live file, and is then deleted costs
nothing here.

It would be wrong anywhere else, and one piece of it was wrong here. A `DROP TABLE IF EXISTS
ubi_profile` was added to the schema list, which executes on **every** open -- so a database restored
from a backup made before 2026-08-26 would have come up with its profile rows deleted, years later,
by a statement nobody remembered adding. It has been removed. Nothing creates that table any more, so
an old database simply carries a few dead rows, which is the cheaper mistake by a wide margin.

**The rule that leaves behind: a destructive statement does not belong in a list that runs on every
open.** The schema list is re-executed forever; anything in it must be safe to run against a database
in any state, at any time in the future. `CREATE ... IF NOT EXISTS` and `ADD COLUMN` are. `DROP` is
not. A one-time migration is a one-time migration, and deleting it when it has served its purpose is
the correct end of its life -- not moving it somewhere that keeps firing.

#### What retail's security actually rested on

Worth stating, because "there is nothing we can do about `Login`" is right for the wrong reason and
the right reason changes what to build.

`Authentication.Login` takes a bare username and issues a ticket for whatever principal that name
resolves to. That is not a shortcut this project took -- it is what the protocol does. Retail's
`Login` was a name too. The security was never in that call: it was in the PlayStation Network ticket
being **signed by Sony** and checked by whoever cared. So this server reproduces retail's shape
faithfully and is missing only the half that did the work.

Which is why hardening `Login` is not on the list and never will be. There is nothing to harden; the
call is not where identity was ever established. The only thing on the board that could close this is
verifying the ticket's signature -- and for an RPCN-issued ticket that is an open question rather
than a known impossibility. See Still open.

The consequence for everything above: the RMC transport can be made internally consistent -- a
connection identifying as the principal its own sealed ticket names, rather than one it typed -- and
that is worth doing, because it is a real control against a client on the LAN asserting somebody
else's principal. It is not the same as knowing who that principal is. Those are two different
questions and only the first is answerable here.

#### What is still not done

**The prerequisite moved rather than closed.** The CONNECT comparison is built and logs at both the
mismatch and the no-ticket-behind-it case, changing nothing. But it turned out to rest on something
that does not hold: `Authentication.RequestTicket` seals whatever source principal the caller asks
for, so both sides of the comparison are the client's to choose. A ticket asked for in another
principal's name is now logged too, and also refuses nothing.

So `enforce` on the session binding still binds a token to a session whose principal anyone can
claim, and the order of work is: watch these three log lines on a real console, close `RequestTicket`
first, then the CONNECT comparison, and only then consider `enforce` a control rather than a
lifetime bound.

### Credential edits are off by default, and why this deployment turned them on

This is the Go server. In the Python server the setting is `credential_edits` under `[uplay]`, also off by default, and
a refused submission changes nothing.

Changing the Ubisoft password or e-mail through the overlay is refused unless
`ACB_UPLAY_ALLOW_CREDENTIAL_EDITS` is set. Everything else the surface exposes is bounded damage;
taking the password is account takeover, and it is the highest-value thing a leaked token could buy.
The overlay's edit form posts only the new value, so there is no current password to
re-authenticate against -- if a client ever supplies one it is verified and decides, regardless of
the setting.

**Two things changed on 2026-08-26.**

The first is a bug that made the setting a liar. With edits off, a password change was refused with a
visible fault, but an e-mail change **dropped the field, logged a line the player cannot see, and
answered with the success reply** -- so the page reported the new address and the account kept the
old one. A player cannot tell that apart from a server that lost their edit. It is the same mistake
the sign-in path made, and the fix is the same: refuse out loud. The whole submission is now refused
with `NoPrivilege`, because a fault applies to a submission and not to a field within it.

The second is that the argument for the default weakened. It rests on a leaked token being worth
having, and `ACB_UPLAY_REQUIRE_SESSION=enforce` shortened that from the twelve-hour session ceiling
to the minutes a console is actually connected. Taking an account now needs somebody on the network
**while the player is playing**, rather than somebody patient with an old proxy log. This deployment
runs with credential edits on for that reason.

The default stays off, and the reasoning is worth keeping straight: the binding bounds a leak, it
does not authenticate anybody, and the token is still a bearer string in a URL over plaintext HTTP.
Turning edits on is a judgement about *this* network, not a statement that the surface became safe.
