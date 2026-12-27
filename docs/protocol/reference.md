# Protocol reference: version 1.0

This file is generated from the classes in `src/acb/`. Do not edit it. Change the class, then
run `python -m acb docs`.

How to read it:

- Numbers are little-endian. A call's fields are in wire order. There are no offsets, as many
  fields have no fixed length.
- **Meaning** is `confirmed` if the purpose of the field is proven, `hypothesis` if it is
  inferred, and `unknown` if it is not known.
- **Evidence** says where the layout comes from. An address in a program of the game, a capture
  and a body that a server logged show what the game does. A file of our Go server or a document
  shows only what was worked out, or what our server does. Once the Go server is removed, its files
  are in the tag `go-final`. A docstring says which program an
  address belongs to where it is not the 1.0 multiplayer program.
- The notes under a table are the remarks on its fields.
- `String` is Latin-1 text behind a u16 length that counts its closing zero. `Buffer` and
  `QBuffer` are bytes behind a u32 and a u16 length. A list or map starts with a u32 count.
- Each call says what backs its request. Every captured reply but that of `InitiateProbe` is
  our own server's, so it shows what the game accepts, not what the game's own service sent.

Calls that only another version of the game has are at the end: `SendInformation`.

## REMOTE_LOG_DEVICE (0x01)

Protocols 0x0E and 0x01: what the server may tell a client of its own accord.

Neither was ever captured, and our Go server sends neither. The layouts are those that the 1.0
multiplayer program decodes; it holds no writer for a request of either.

### RemoteLog (0x01 method 1)

server → client. No capture and no logged body: the layout rests on the evidence below alone.

Handed to a log device, if one is set (0x13ed9c0). The constructor sets none.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `line` | String | hypothesis | handler 0x1416f38, read at 0x1417000 |

Reply: `RemoteLogReply`

Success with an empty body (0x141703c).

No results.

## NAT_TRAVERSAL_RELAY (0x03)

Protocol 0x03, NATTraversalRelay: the server introduces two peers to each other.

The protocol's name is in the program (0x14c47a4). The method and parameter names are
ref/acb-rdv's.

### RequestProbeInitiation (0x03 method 1)

client → server. The request is in our captures.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `target_urls` | list of StationUrl | hypothesis | capture 20260823-052809-rdv; Go server, nattraversal.go |

- `target_urls`: The peers to be introduced to; their `PID` says who they are.

Reply: `RequestProbeInitiationReply`

No results.

### InitiateProbe (0x03 method 2)

server → client. The request is in our captures.

Sent by the server to each target, which answers with nothing.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `url` | StationUrl | hypothesis | capture 20260823-054755-rdv; Go server, main.go of acbserver |

- `url`: The address of the peer that asked: what that peer registered with us.

Reply: `InitiateProbeReply`

No results.

### RequestProbeInitiationExt (0x03 method 3)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

Never captured or logged. The name is that of Quazal's library in other games.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `target_urls` | list of StationUrl | hypothesis | count 0x14c43a4, URLs 0x14c43cc |
| `probe_url` | StationUrl | hypothesis | 0x14c43f4 |

- `probe_url`: The peer that the targets are to probe.

Reply: `RequestProbeInitiationExtReply`

The writer registers no place for a result.

No results.

## AUTHENTICATION (0x0a)

Protocol 0x0A, Authentication (the DDL calls it TicketGranting).

Addresses are in the 1.0 multiplayer program unless they name another one.

### Login (0x0a method 1)

client → server. The request is in our captures.

Sent for the player, and again for the telemetry pseudo-user `Tracking`.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `username` | String | confirmed | Login marshaller 0x141fd18; filled from the online ID at 0x13efec0 |

Reply: `LoginReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `result` | U32 | confirmed | UPlayBrowser.ppu.elf 1.0 0x44ad84; Login reply in capture 20260811-164152-auth |
| `principal` | U32 | confirmed | UPlayBrowser.ppu.elf 1.0 0x44ad84; Login reply in capture 20260811-164152-auth |
| `ticket` | Buffer | confirmed | UPlayBrowser.ppu.elf 1.0 0x44ad84; Login reply in capture 20260811-164152-auth; the game reserves 1024 bytes at 0x13f146c |
| `connection_url` | StationUrl | confirmed | RVConnectionData decoder 0x141d3c4; Login reply in capture 20260811-164152-auth |
| `special_protocols` | list of U8 | hypothesis | RVConnectionData decoder 0x141d3c4; Login reply in capture 20260811-164152-auth |
| `special_protocol_url` | String | hypothesis | RVConnectionData decoder 0x141d3c4; Login reply in capture 20260811-164152-auth |
| `return_message` | String | hypothesis | reader 0x1ae783c; Login reply in capture 20260811-164152-auth |

- `ticket`: Sealed; see docs/authentication.md.
- `connection_url`: Where the secure server is.
- `return_message`: Has to be there; nothing reads it.

### LoginEx (0x0a method 2)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

The 1.0 game never sends it: the branch at 0x13fa8a4 always takes `Login`.

No PSN ticket travels here (see `RegisterEx`), and `UbiAuthenticationLoginCustomData`
is dead code.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `username` | String | confirmed | LoginEx marshaller 0x141f8e8 |
| `custom_data` | AnyData | confirmed | LoginEx marshaller 0x141f8e8 |

Reply: `LoginExReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `result` | U32 | confirmed | UPlayBrowser.ppu.elf 1.0 0x44ad84; Login reply in capture 20260811-164152-auth |
| `principal` | U32 | confirmed | UPlayBrowser.ppu.elf 1.0 0x44ad84; Login reply in capture 20260811-164152-auth |
| `ticket` | Buffer | confirmed | UPlayBrowser.ppu.elf 1.0 0x44ad84; Login reply in capture 20260811-164152-auth; the game reserves 1024 bytes at 0x13f146c |
| `connection_url` | StationUrl | confirmed | RVConnectionData decoder 0x141d3c4; Login reply in capture 20260811-164152-auth |
| `special_protocols` | list of U8 | hypothesis | RVConnectionData decoder 0x141d3c4; Login reply in capture 20260811-164152-auth |
| `special_protocol_url` | String | hypothesis | RVConnectionData decoder 0x141d3c4; Login reply in capture 20260811-164152-auth |
| `return_message` | String | hypothesis | reader 0x1ae783c; Login reply in capture 20260811-164152-auth |

- `ticket`: Sealed; see docs/authentication.md.
- `connection_url`: Where the secure server is.
- `return_message`: Has to be there; nothing reads it.

### RequestTicket (0x0a method 3)

client → server. The request is in our captures.

A ticket for one principal to show another, in practice the secure server.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `source_principal` | U32 | confirmed | capture 20260811-164152-auth; docs/authentication.md |
| `target_principal` | U32 | confirmed | capture 20260811-164152-auth; docs/authentication.md |

Reply: `RequestTicketReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `result` | U32 | confirmed | capture 20260811-164152-auth; Go server, authentication.go |
| `ticket` | Buffer | confirmed | capture 20260811-164152-auth; docs/authentication.md |

## SECURE (0x0b)

Protocol 0x0B, Secure (SecureConnection).

A client publishes the addresses that peers can reach it on, and learns the one the server saw.

### Register (0x0b method 1)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

Not in any capture. All three programs of 1.0 can send it.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `urls` | list of StationUrl | confirmed | mp_scimitar_fin.elf 1.0 count 0x141f694, URLs 0x141f6bc |

Reply: `RegisterReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `result` | U32 | confirmed | Register reply decoder UPlayBrowser.ppu.elf 1.0 0x2eddf0; RegisterEx reply in capture 20260811-170559-rdv |
| `connection_id` | U32 | confirmed | Register reply decoder UPlayBrowser.ppu.elf 1.0 0x2eddf0; RegisterEx reply in capture 20260811-170559-rdv |
| `public_url` | StationUrl | confirmed | Register reply decoder UPlayBrowser.ppu.elf 1.0 0x2eddf0; RegisterEx reply in capture 20260811-170559-rdv |

- `connection_id`: Must not be 0: it becomes the RVCID, and at 0 NAT traversal is never attempted.
- `public_url`: The client's own URL with only address and port corrected, as peers use the rest as sent. Without a `stream` no peer can reach it.

### RequestConnectionData (0x0b method 2)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

Never captured or logged. Both 1.0 programs hold a writer; the name is that of its step
in the program (`StRequestConnectionData`).

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `connection_id` | U32 | hypothesis | mp_scimitar_fin.elf 1.0 0x141f39c |
| `principal` | U32 | hypothesis | mp_scimitar_fin.elf 1.0 0x141f3b4 |

Reply: `RequestConnectionDataReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `success` | Bool | hypothesis | mp_scimitar_fin.elf 1.0 0x141c7ac |
| `connections` | list of ConnectionData | confirmed | mp_scimitar_fin.elf 1.0 0x141c864, 0x141c920 |

### RegisterEx (0x0b method 4)

client → server. The request is in our captures.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `urls` | list of StationUrl | confirmed | capture 20260811-164942-rdv |
| `login_data` | AnyData | confirmed | capture 20260811-164942-rdv; src/acb/formats/npticket.py |

- `login_data`: On PS3 the class is `SonyNPTicket`.

Reply: `RegisterExReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `result` | U32 | confirmed | Register reply decoder UPlayBrowser.ppu.elf 1.0 0x2eddf0; RegisterEx reply in capture 20260811-170559-rdv |
| `connection_id` | U32 | confirmed | Register reply decoder UPlayBrowser.ppu.elf 1.0 0x2eddf0; RegisterEx reply in capture 20260811-170559-rdv |
| `public_url` | StationUrl | confirmed | Register reply decoder UPlayBrowser.ppu.elf 1.0 0x2eddf0; RegisterEx reply in capture 20260811-170559-rdv |

- `connection_id`: Must not be 0: it becomes the RVCID, and at 0 NAT traversal is never attempted.
- `public_url`: The client's own URL with only address and port corrected, as peers use the rest as sent. Without a `stream` no peer can reach it.

## GLOBAL_NOTIFICATION_EVENT (0x0e)

The notes under REMOTE_LOG_DEVICE (0x01) are about these calls too.

### ProcessNotificationEvent (0x0e method 1)

server → client. No capture and no logged body: the layout rests on the evidence below alone.

Decoded at 0x13f49b0 and handed to the listeners. The members follow ref/acb-rdv's
`NotificationEvent`, where `text` is `ParamStr`.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `source_principal` | U32 | hypothesis | decoder 0x1417100 |
| `type` | U32 | hypothesis | decoder 0x1417100 |
| `param1` | U32 | hypothesis | decoder 0x1417100 |
| `param2` | U32 | hypothesis | decoder 0x1417100 |
| `text` | String | hypothesis | decoder 0x1417100 |
| `param3` | U32 | hypothesis | decoder 0x1417100 |

- `type`: Said to be a type times 1000 plus a subtype; 1002 is said to be MetaSession's type.

Reply: `ProcessNotificationEventReply`

Success with an empty body (0x13f49f4).

No results.

## PERSISTENT_STORE (0x18)

Protocol 0x18, PersistentStore. Addresses are in the 1.0 multiplayer program.

### InsertItem (0x18 method 2)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

Never captured or logged, though the program has a task that sends it (0x13cba64). The
names are those of Quazal's library in other games.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `group` | U32 | hypothesis | request writer 0x13da474, 0x13da768 |
| `name` | String | hypothesis | request writer 0x13da474, 0x13da778 |
| `contents` | Buffer | hypothesis | request writer 0x13da474, 0x13da788 |
| `replace` | Bool | hypothesis | request writer 0x13da474, 0x13da798 |

- `replace`: The task always sends true (0x13cbae4).

Reply: `InsertItemReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `success` | Bool | hypothesis | dispatcher 0x13d8910, 0x13d8b58 |

### GetItem (0x18 method 4)

client → server. The request is in our captures.

How the game asks for the settings archive; its reply carries it.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `always_zero` | U32 | confirmed | request writer 0x13da310; read at 0x13cbac8 |
| `name` | String | confirmed | request writer 0x13da310 |

- `always_zero`: A zero-init at 0x13d71dc is its only writer.

Reply: `GetItemReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `contents` | Buffer | confirmed | capture 20260811-172318-rdv; docs/game-data.md |
| `success` | Bool | hypothesis | stub 0x13da43c passes no place for it |

- `success`: Thrown away: false does not stop a load. The size in the file list is the gate.

## ACCOUNT_MANAGEMENT (0x19)

Protocol 0x19, AccountManagement: Quazal's own accounts, beside Ubisoft's (0x1D).

Never captured or logged. The DDL (docs/ddl/mp_scimitar_fin.ddl.md) declares 27 methods, and
the 1.0 programs hold writers for the six below. Their order was read from those writers and from
the reply decoder 0x140b578 of the multiplayer program. The names are the DDL's.

### CreateAccount (0x19 method 1)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `principal_name` | String | confirmed | written at 0x13fbcc8; DDL, docs/ddl/mp_scimitar_fin.ddl.md |
| `key` | String | confirmed | written at 0x13fbcd8; DDL, docs/ddl/mp_scimitar_fin.ddl.md |
| `groups` | U32 | confirmed | written at 0x13fbcf0; DDL, docs/ddl/mp_scimitar_fin.ddl.md |
| `email` | String | confirmed | written at 0x13fbd00; DDL, docs/ddl/mp_scimitar_fin.ddl.md |

Reply: `CreateAccountReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `result` | U32 | confirmed | 0x140b788; DDL, docs/ddl/mp_scimitar_fin.ddl.md |

### ChangePassword (0x19 method 4)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `new_key` | String | confirmed | written at 0x13fb720; DDL, docs/ddl/mp_scimitar_fin.ddl.md |

Reply: `ChangePasswordReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `result` | Bool | confirmed | 0x140b7b8; DDL, docs/ddl/mp_scimitar_fin.ddl.md |

### CreateAccountWithCustomData (0x19 method 21)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `principal_name` | String | confirmed | written at 0x13fe9d0; DDL, docs/ddl/mp_scimitar_fin.ddl.md |
| `key` | String | confirmed | written at 0x13fe9e0; DDL, docs/ddl/mp_scimitar_fin.ddl.md |
| `groups` | U32 | confirmed | written at 0x13fe9f8; DDL, docs/ddl/mp_scimitar_fin.ddl.md |
| `email` | String | confirmed | written at 0x13fea08; DDL, docs/ddl/mp_scimitar_fin.ddl.md |
| `public_data` | AnyData | confirmed | written at 0x13fea3c; DDL, docs/ddl/mp_scimitar_fin.ddl.md |
| `private_data` | AnyData | confirmed | written at 0x13fea6c; DDL, docs/ddl/mp_scimitar_fin.ddl.md |

Reply: `CreateAccountWithCustomDataReply`

No results.

### UpdateAccount (0x19 method 23)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `key` | String | confirmed | written at 0x1403340; DDL, docs/ddl/mp_scimitar_fin.ddl.md |
| `email` | String | confirmed | written at 0x1403350; DDL, docs/ddl/mp_scimitar_fin.ddl.md |
| `public_data` | AnyData | confirmed | written at 0x1403384; DDL, docs/ddl/mp_scimitar_fin.ddl.md |
| `private_data` | AnyData | confirmed | written at 0x14033b4; DDL, docs/ddl/mp_scimitar_fin.ddl.md |

Reply: `UpdateAccountReply`

No results.

### ChangePasswordByGuest (0x19 method 24)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `principal_name` | String | confirmed | written at 0x1402da4; DDL, docs/ddl/mp_scimitar_fin.ddl.md |
| `email` | String | confirmed | written at 0x1402db4; DDL, docs/ddl/mp_scimitar_fin.ddl.md |
| `key` | String | confirmed | written at 0x1402dc4; DDL, docs/ddl/mp_scimitar_fin.ddl.md |

Reply: `ChangePasswordByGuestReply`

No results.

### CustomCreateAccount (0x19 method 26)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `principal_name` | String | confirmed | written at 0x140366c; DDL, docs/ddl/mp_scimitar_fin.ddl.md |
| `key` | String | confirmed | written at 0x140367c; DDL, docs/ddl/mp_scimitar_fin.ddl.md |
| `groups` | U32 | confirmed | written at 0x1403694; DDL, docs/ddl/mp_scimitar_fin.ddl.md |
| `email` | String | confirmed | written at 0x14036a4; DDL, docs/ddl/mp_scimitar_fin.ddl.md |
| `auth_data` | AnyData | confirmed | written at 0x14036d8; DDL, docs/ddl/mp_scimitar_fin.ddl.md |

Reply: `CustomCreateAccountReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `pid` | U32 | confirmed | 0x140b8ac; DDL, docs/ddl/mp_scimitar_fin.ddl.md |

## UBI_ACCOUNT_MANAGEMENT (0x1d)

Protocol 0x1D, UbiAccountManagement. Addresses are in the 1.0 multiplayer program unless
they name another; the overlay (UPlayBrowser.ppu.elf 1.0) sends all but `GetAccount`.

The multiplayer program decodes the whole account and tests none of it (docs/field-semantics.md).
The field names are not in the program: a name is `confirmed` only where something shows
what the value is.

Only `GetAccount` is captured. The requests of `CreateAccount`, `LinkAccount`, `GetTOS` and
`ValidateUsername` have logged bodies. Those of `ValidatePassword` and `ValidateEmail` were seen
live through our Go handlers, without a body; `GetCountryList` was never captured or logged.
Every reply but `GetAccountReply` rests on the overlay's decoder and our Go server, whose
method names (hypotheses) these are. An RMC error to `GetAccount` stops the client, and an
empty string in `GetTOSReply` crashes it: see research/notes/2026-12-24-message-port.md.

### CreateAccount (0x1d method 1)

client → server. In no capture; a server log holds whole bodies of the request.

The whole account, although the overlay's writer 0x2fb54c was first read as taking the
first six fields only: the logged bodies settle it.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `account` | UbiAccount | confirmed | UPlayBrowser.ppu.elf 1.0 stub 0x2fe3e0; logged bodies; writer 0x2fb54c |

Reply: `CreateAccountReply`

A refusal still carries a whole account, zeroed: a short body fails the decode, which is
fatal. Problems do not stop the screen from advancing.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `account` | UbiAccount | confirmed | UPlayBrowser.ppu.elf 1.0 account reader 0x2fbbd4 |
| `problems` | list of UbiAccountProblem | confirmed | UPlayBrowser.ppu.elf 1.0 decoder 0x2ff9b4 |

### GetAccount (0x1d method 3)

client → server. The request is in our captures.

An error in reply to this stops the client.

No parameters.

Reply: `GetAccountReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `account` | UbiAccount | confirmed | dispatcher case 0x13ec950 |
| `exists` | Bool | confirmed | read at 0x13ec950; UPlayBrowser.ppu.elf 1.0 0x13bb0c |

- `exists`: Whether a Ubisoft account is linked. False is a normal reply, not an error: it is how the player reaches the sign-in screens.

### LinkAccount (0x1d method 4)

client → server. In no capture; a server log holds whole bodies of the request.

Signs in.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `login` | String | confirmed | UPlayBrowser.ppu.elf 1.0 stub 0x2fdb04; logged bodies |
| `password` | String | confirmed | UPlayBrowser.ppu.elf 1.0 stub 0x2fdb04; logged bodies |

- `login`: A username or an e-mail: the screen's field takes either.

Reply: `LinkAccountReply`

Empty, and that is the success. Refuse with error 0x80090004: the client takes 0x80030064
and 0x80030065 as success.

No results.

### GetTOS (0x1d method 5)

client → server. In no capture; a server log holds whole bodies of the request.

Asks for the privacy statement shown before an account is created.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `country_code` | String | confirmed | UPlayBrowser.ppu.elf 1.0 stub 0x2fd5c0; logged bodies |
| `language` | String | confirmed | UPlayBrowser.ppu.elf 1.0 stub 0x2fd5c0; logged bodies |
| `html_version` | U8 | hypothesis | UPlayBrowser.ppu.elf 1.0 stub 0x2fd5c0; logged bodies |

- `html_version`: Asks for HTML. Always 0 as logged, and no reader of it was found.

Reply: `GetTOSReply`

None of the three may be empty: three empty strings crashed a console.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `locale_code` | String | hypothesis | UPlayBrowser.ppu.elf 1.0 decoder 0x2ff9b4 |
| `content` | String | confirmed | UPlayBrowser.ppu.elf 1.0 decoder 0x2ff9b4; seen on screen, Go server, ubiaccount.go |
| `storing_info_question` | String | hypothesis | UPlayBrowser.ppu.elf 1.0 decoder 0x2ff9b4 |

- `content`: The one the screen shows.

### ValidateUsername (0x1d method 6)

client → server. In no capture; a server log holds whole bodies of the request.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `username` | String | confirmed | UPlayBrowser.ppu.elf 1.0 stub 0x2fe814; a logged body |

Reply: `ValidateUsernameReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `suggestions` | list of String | confirmed | UPlayBrowser.ppu.elf 1.0 decoder 0x2ff9b4; read at 0x13adb0 |
| `problems` | list of UbiAccountProblem | confirmed | UPlayBrowser.ppu.elf 1.0 decoder 0x2ff9b4 |

- `suggestions`: Shown only when a problem has code 8.

### ValidatePassword (0x1d method 7)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

The password comes first, against what the names suggest (seen live).

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `password` | String | confirmed | UPlayBrowser.ppu.elf 1.0 stub 0x2fd0a4; Go server, ubiaccount.go |
| `username` | String | confirmed | UPlayBrowser.ppu.elf 1.0 stub 0x2fd0a4; Go server, ubiaccount.go |

Reply: `ValidatePasswordReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `problems` | list of UbiAccountProblem | confirmed | UPlayBrowser.ppu.elf 1.0 decoder 0x2ff9b4 |

### ValidateEmail (0x1d method 8)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `email` | String | confirmed | UPlayBrowser.ppu.elf 1.0 stub 0x2fcc20; Go server, ubiaccount.go |

Reply: `ValidateEmailReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `problems` | list of UbiAccountProblem | confirmed | UPlayBrowser.ppu.elf 1.0 decoder 0x2ff9b4 |

### GetCountryList (0x1d method 9)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

Never captured or logged. The console's create form has no country field
(docs/discfeu-map.md, section 1.3), yet the logged `GetTOS` and `CreateAccount` bodies hold
a two-letter code. docs/accounts.md, which lists country in the form, is wrong there.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `unknown_text` | String | unknown | UPlayBrowser.ppu.elf 1.0 stub 0x2fc79c, docs/auth-model.md |

Reply: `GetCountryListReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `countries` | list of CountryEntry | hypothesis | UPlayBrowser.ppu.elf 1.0 decoder 0x2ff9b4 |

## NEWS (0x1f)

Protocol 0x1F, News: items published to a recipient, the channel that UbiNews names.

Addresses are in the 1.0 multiplayer program unless they name another. The title menu of the
single-player program shows the same items. Captured replies are our own server's.

### GetChannelsByTypes (0x1f method 2)

client → server. The request is in our captures.

The client asks for maintenance notices here (Go server, news.go), so a
channel in the reply would announce maintenance.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `types` | list of String | hypothesis | capture 20260811-192654-rdv |
| `range` | ResultRange | hypothesis | capture 20260811-192654-rdv |

- `range`: Every captured call asks for one.

Reply: `GetChannelsByTypesReply`

Only the empty list was captured. The element reader is that of `GetNewsChannel`'s
reply.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `channels` | list of NewsChannel | confirmed | list reader 0x1ad2cc4, element reader 0x13e6eb4 |

### GetNewsHeaders (0x1f method 8)

client → server. The request is in our captures.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `recipient` | NewsRecipient | confirmed | captures 20260811-191544-rdv, 20260812-093921-rdv |
| `range` | ResultRange | hypothesis | capture 20260811-192654-rdv |

Reply: `GetNewsHeadersReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `headers` | list of NewsHeader | confirmed | decoder 0x13e6bc0 over 0x1417378; EBOOT 1.0 0x75df44; capture 20260823-045319-rdv |

- `headers`: In the order shown, whatever their dates.

### GetNewsMessages (0x1f method 9)

client → server. The request is in our captures.

Only the multiplayer program asks, once after each `GetNewsHeaders` that returned an
item, and only for bodies it does not hold, so the list can be empty.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `ids` | list of U32 | confirmed | encoder 0x13e82f0, list writer 0x1ad1fe8; capture 20260823-045319-rdv |

- `ids`: `NewsHeader.id` values.

Reply: `GetNewsMessagesReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `messages` | list of NewsMessage | confirmed | list reader 0x1ad255c; EBOOT 1.0 0x191d970; capture 20260823-101632-rdv |

### GetNumberOfNews (0x1f method 10)

client → server. The request is in our captures.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `recipient` | NewsRecipient | confirmed | captures 20260811-191544-rdv, 20260812-093921-rdv |

Reply: `GetNumberOfNewsReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `count` | U32 | confirmed | dispatcher 0x13e78b4, docs/services.md; tested at EBOOT 1.0 0x2e2abc; capture 20260811-191544-rdv |

- `count`: With 0 the client never asks for headers.

## UBI_NEWS (0x21)

Protocol 0x21, UbiNews: the one news channel.

Addresses are in the 1.0 multiplayer program. News (0x1F) is then asked about the channel by
`gathering.id`, with recipient type 2. Captured replies are our own server's.

### GetNewsChannel (0x21 method 1)

client → server. The request is in our captures.

No parameters.

Reply: `GetNewsChannelReply`

One channel and not a list, so there is no empty answer.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `channel` | NewsChannel | confirmed | decoder 0x13e6eb4; docs/services.md, UbiNews; capture 20260811-191544-rdv |

## PRIVILEGES (0x23)

Protocol 0x23, Privileges.

### GetPrivileges (0x23 method 1)

client → server. The request is in our captures.

Refusing it strands the client.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `locale_code` | String | hypothesis | capture 20260811-190203-rdv |

Reply: `GetPrivilegesReply`

Nothing shows that it changes what a player can do: PLAY_ONLINE (1) is never tested,
and the gates of 1000-1008 read the local save file, not this reply.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `privileges` | list of Privilege | confirmed | capture 20260811-190203-rdv; Go server, privileges.go |

### ActivateKey (0x23 method 2)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

Redeems a code. Only the single-player program sends it; never captured or logged. The
names are those of Quazal's library in other games.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `unique_key` | String | hypothesis | EBOOT 1.0 0x76297c |
| `locale_code` | String | hypothesis | EBOOT 1.0 0x762988 |

Reply: `ActivateKeyReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `group` | PrivilegeGroup | hypothesis | EBOOT 1.0 0x764c38 |

### ActivateKeyWithExpectedPrivileges (0x23 method 3)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

`ActivateKey` when the caller expects certain privileges (EBOOT 1.0 0x762aac).

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `unique_key` | String | hypothesis | EBOOT 1.0 0x7627a0 |
| `locale_code` | String | hypothesis | EBOOT 1.0 0x7627ac |
| `expected_privilege_ids` | list of U32 | hypothesis | EBOOT 1.0 count 0x7627cc, elements 0x7627fc |

Reply: `ActivateKeyWithExpectedPrivilegesReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `group` | PrivilegeGroup | hypothesis | EBOOT 1.0 0x764c38 |

## TRACKING (0x24)

Protocol 0x24, Tracking: Ubisoft's telemetry. The DDL calls it TrackingProtocol3.

Never captured or logged. Names and types are the DDL's (docs/ddl/mp_scimitar_fin.ddl.md), and
the order was read from the writers and the reply decoder 0x13de760 of the 1.0 multiplayer
program. The single-player program has the same four writers (from 0x7550b4 on).

### SendTag (0x24 method 1)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `tracking_id` | U32 | confirmed | written at 0x13e21e0; DDL, docs/ddl/mp_scimitar_fin.ddl.md |
| `tag` | String | confirmed | written at 0x13e21f0; DDL, docs/ddl/mp_scimitar_fin.ddl.md |
| `attributes` | String | confirmed | written at 0x13e2200; DDL, docs/ddl/mp_scimitar_fin.ddl.md |
| `delta_time` | U32 | confirmed | written at 0x13e2218; DDL, docs/ddl/mp_scimitar_fin.ddl.md |

Reply: `SendTagReply`

No results.

### SendTagAndUpdateUserInfo (0x24 method 2)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `tracking_id` | U32 | confirmed | written at 0x13e1ce4; DDL, docs/ddl/mp_scimitar_fin.ddl.md |
| `tag` | String | confirmed | written at 0x13e1cf4; DDL, docs/ddl/mp_scimitar_fin.ddl.md |
| `attributes` | String | confirmed | written at 0x13e1d04; DDL, docs/ddl/mp_scimitar_fin.ddl.md |
| `delta_time` | U32 | confirmed | written at 0x13e1d1c; DDL, docs/ddl/mp_scimitar_fin.ddl.md |
| `user_id` | String | confirmed | written at 0x13e1d2c; DDL, docs/ddl/mp_scimitar_fin.ddl.md |

Reply: `SendTagAndUpdateUserInfoReply`

No results.

### SendUserInfo (0x24 method 3)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `user_info` | TrackingInformation | confirmed | written at 0x13e1548; DDL, docs/ddl/mp_scimitar_fin.ddl.md |
| `delta_time` | U32 | confirmed | written at 0x13e155c; DDL, docs/ddl/mp_scimitar_fin.ddl.md |

Reply: `SendUserInfoReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `user_info` | TrackingInformation | confirmed | 0x13de8b8; DDL, docs/ddl/mp_scimitar_fin.ddl.md |
| `tracking_id` | U32 | confirmed | 0x13de8e8; DDL, docs/ddl/mp_scimitar_fin.ddl.md |

### GetConfiguration (0x24 method 4)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

Written at 0x13e0d90, without parameters.

No parameters.

Reply: `GetConfigurationReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `tags` | list of String | confirmed | count 0x13dea48, texts 0x13deae0; DDL, docs/ddl/mp_scimitar_fin.ddl.md |

## LOCALIZATION (0x27)

Protocol 0x27, Localization.

### SetLocaleCode (0x27 method 2)

client → server. The request is in our captures.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `locale_code` | String | confirmed | capture 20260811-171031-rdv; Go server, lobby.go |

Reply: `SetLocaleCodeReply`

No results.

## GAME_SESSION (0x2a)

Protocol 0x2A, GameSession: matchmaking. Addresses are in the 1.0 multiplayer program.

A session is described wholly by numbered properties (`common.SessionAttribute`). No DDL for
these types survives. Captured replies are our own server's.

### CreateSession (0x2a method 1)

client → server. The request is in our captures.

The host is not in the new session until its `AddParticipants`.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `type_id` | U32 | hypothesis | capture 20260811-202043-rdv |
| `properties` | list of SessionProperty | confirmed | addAttribute 0x15bd208; capture 20260811-202043-rdv |

- `type_id`: Always 1. `SessionKey.type_id` then repeats it.

Reply: `CreateSessionReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `key` | SessionKey | confirmed | capture 20260811-202544-rdv |

### UpdateSession (0x2a method 2)

client → server. The request is in our captures.

Only the properties that changed.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `key` | SessionKey | confirmed | capture 20260812-030037-rdv |
| `properties` | list of SessionProperty | confirmed | addAttribute 0x15bd208; capture 20260812-030037-rdv |

Reply: `UpdateSessionReply`

No results.

### MigrateSession (0x2a method 4)

client → server. The request is in our captures.

Hands the session to a new host. The caller is that successor, not the old host.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `key` | SessionKey | confirmed | capture 20260823-074312-rdv |

Reply: `MigrateSessionReply`

The client does read it: the call registers one result (0x14a69bc), and the dispatcher
0x14a3db0 decodes it as it decodes `CreateSession`'s.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `key` | SessionKey | confirmed | 0x14a4040, decoder 0x14a2b78 |

### LeaveSession (0x2a method 5)

client → server. The request is in our captures.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `key` | SessionKey | confirmed | capture 20260823-074312-rdv |

Reply: `LeaveSessionReply`

No results.

### GetSession (0x2a method 6)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

In no capture, but our server logged it twice. A search result already carries the
host's addresses.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `key` | SessionKey | confirmed | writer 0x14a6320, which writes it as LeaveSession 0x14a6e08 does; log acbserver-20260824-070907, where it named a live session; never captured |

Reply: `GetSessionReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `session` | SessionSearchResult | hypothesis | decoder 0x14a3608, as for a search result; never captured |

- `session`: One, with no count before it.

### SearchSessions (0x2a method 7)

client → server. The request is in our captures.

A session matches if it satisfies every parameter.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `type_id` | U32 | hypothesis | 1 at 0x13b6020; capture 20260812-024337-rdv |
| `query_mode` | U32 | confirmed | 0x13b607c; capture 20260812-024337-rdv |
| `parameters` | list of SessionProperty | confirmed | addAttribute 0x15bd208; encoder 0x14a4f58; capture 20260812-024337-rdv |

- `type_id`: Always 1, as on `CreateSession`.
- `query_mode`: Attribute 0, never 0 here: the client does not search while it is (0x13b49b8).

Reply: `SearchSessionsReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `sessions` | list of SessionSearchResult | confirmed | decoder 0x14a3608; capture 20260823-052809-rdv |

- `sessions`: Empty is the ordinary answer: the client goes on to its next search.

### AddParticipants (0x2a method 8)

client → server. The request is in our captures.

The host sends it right after `CreateSession`, to place itself in the session.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `key` | SessionKey | confirmed | capture 20260811-202544-rdv |
| `public_participants` | list of U32 | confirmed | ranked or public host: capture 20260823-074312-rdv |
| `private_participants` | list of U32 | confirmed | private host: capture 20260811-202544-rdv |

- `public_participants`: Principals for the public slots, and below for the private ones.

Reply: `AddParticipantsReply`

No results.

### RemoveParticipants (0x2a method 9)

client → server. The request is in our captures.

One list, unlike `AddParticipants`: nothing says which slots a principal had.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `key` | SessionKey | confirmed | capture 20260823-095535-rdv |
| `participants` | list of U32 | confirmed | capture 20260823-095535-rdv |

Reply: `RemoveParticipantsReply`

No results.

### SendInvitation (0x2a method 12)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

Inferred. Neither 1.0 program holds a writer for it: the game's Invite button sends
through PSN (`sceNpBasicSendMessageGui`, docs/services.md).

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `key` | SessionKey | hypothesis | Go server, gamesession.go, and ref/acb-rdv; never captured or logged |
| `recipients` | list of U32 | hypothesis | Go server, gamesession.go, and ref/acb-rdv; never captured or logged |
| `message` | String | hypothesis | Go server, gamesession.go, and ref/acb-rdv; never captured or logged |

Reply: `SendInvitationReply`

No results.

### GetInvitationsReceived (0x2a method 14)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

Inferred, and neither 1.0 program holds a writer for it.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `session_type` | U32 | hypothesis | Go server, gamesession.go, and ref/acb-rdv; never captured or logged |
| `range` | ResultRange | hypothesis | Go server, gamesession.go, and ref/acb-rdv; never captured or logged |

- `session_type`: 0 for any.

Reply: `GetInvitationsReceivedReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `invitations` | list of Invitation | hypothesis | Go server, gamesession.go, and ref/acb-rdv; never captured or logged |

- `invitations`: Most recent first.

### AcceptInvitation (0x2a method 17)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

Inferred, and neither 1.0 program holds a writer for it.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `invitation` | Invitation | hypothesis | Go server, gamesession.go, and ref/acb-rdv; never captured or logged |

Reply: `AcceptInvitationReply`

No results.

### RegisterUrls (0x2a method 21)

client → server. The request is in our captures.

The host's addresses, for those who join. No session key: they belong to the session
that the caller hosts.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `urls` | list of StationUrl | confirmed | capture 20260811-202901-rdv |

Reply: `RegisterUrlsReply`

No results.

### AbandonSession (0x2a method 23)

client → server. The request is in our captures.

The body of `LeaveSession`: how a search attempt ordinarily ends.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `key` | SessionKey | confirmed | capture 20260811-202544-rdv |

Reply: `AbandonSessionReply`

No results.

## SONY_NP (0x53)

Protocol 0x53, SonyNP: principals and PlayStation Network identities, console only.

Addresses are in the 1.0 multiplayer program. The calls and their parameter names are in the
DDL embedded there (docs/ddl/mp_scimitar_fin.ddl.md).

An identity is a `SceNpId` inside a `QBuffer`. The fields here hold the bytes, which
`SceNpId.decode` reads.

### LookupSceNpIds (0x53 method 1)

client → server. The request is in our captures.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `pids` | list of U32 | confirmed | DDL, docs/ddl/mp_scimitar_fin.ddl.md; capture 20260811-200402-rdv |

Reply: `LookupSceNpIdsReply`

No capture holds an identity. A principal may be left out: the client then zeroes its
identity (medium confidence, docs/field-semantics.md).

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `npids` | map of U32 to QBuffer | confirmed | DDL, docs/ddl/mp_scimitar_fin.ddl.md; read at 0x13d4d50 |

- `npids`: Principal to identity.

### LookupPrincipalIds (0x53 method 2)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

Never captured. Only the single-player program sends it.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `npids` | list of QBuffer | confirmed | DDL, docs/ddl/mp_scimitar_fin.ddl.md; EBOOT 1.0 writer 0x740440, element 0x7503f8 |

Reply: `LookupPrincipalIdsReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `pids` | map of QBuffer to U32 | confirmed | DDL, docs/ddl/mp_scimitar_fin.ddl.md |

- `pids`: Identity to principal. Echo the identity byte for byte: our Go server takes it that the client looks the reply up by it.

## SINGLE_PLAYER_STATS (0x65)

Protocol 0x65, PlayerStatisticsProtocol as the single-player program registers it.

Addresses are in EBOOT 1.0, whose embedded DDL names the call and its parameters
(docs/ddl/EBOOT.ddl.md). It is not protocol 0x6C, though the class has the same name.

### WritePlayerStats (0x65 method 1)

client → server. The request is in our captures.

The whole set as current totals, not as events.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `board_id` | I32 | hypothesis | DDL, docs/ddl/EBOOT.ddl.md; capture 20260812-020939-rdv |
| `pid` | U32 | confirmed | DDL, docs/ddl/EBOOT.ddl.md; capture 20260812-020939-rdv |
| `stats` | list of SpStatistic | confirmed | DDL, docs/ddl/EBOOT.ddl.md; capture 20260812-020939-rdv |

- `pid`: The player reported on. The connection says who is calling; do not trust this.

Reply: `WritePlayerStatsReply`

Declared as returning nothing (dispatcher 0x333e54).

No results.

## HERMES_PLAYER_STATS (0x6c)

Protocol 0x6C, HermesPlayerStats: multiplayer statistics and leaderboards.

Addresses are in the 1.0 multiplayer program unless they name another. "mp 01.05" is the
multiplayer program of the title update, where the leaderboard screens were read. A `part`
means something only together with its `statistic`.

### SendPlayerStats (0x6c method 2)

client → server. The request is in our captures.

The caller's figures after a match, believed to be totals except for what is added
(see `SubmittedPart.write_policy`). No player is named.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `statistics` | list of SubmittedStatistic | confirmed | built by 0x13cdc38; capture 20260823-074312-rdv |

Reply: `SendPlayerStatsReply`

No results.

### ReadPlayerStats (0x6c method 3)

client → server. The request is in our captures.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `queries` | list of StatQuery | confirmed | 0x23d064; capture 20260811-192654-rdv |
| `players` | list of String | confirmed | capture 20260811-192654-rdv |

Reply: `ReadPlayerStatsReply`

Must mirror the request: a container per player, an entry per query and a part per
requested part. With fewer the client reads past the end.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `containers` | list of StatContainer | confirmed | decoder 0x14b377c; capture 20260811-193009-rdv |

### ReadLeaderboardByRange (0x6c method 4)

client → server. The request is in our captures.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `board` | LeaderboardBoard | confirmed | marshaller 0x14b2320; capture 20260812-024337-rdv |
| `first_rank` | U32 | confirmed | marshaller 0x14b2320; capture 20260812-024337-rdv; UI 0x2589e4 |
| `count` | U32 | confirmed | marshaller 0x14b2320; capture 20260812-024337-rdv; UI 0x2589e4 |
| `unknown_a` | I32 | unknown | 0 in the wrappers 0x13cf1b8, 0x13cf3fc |
| `unknown_b` | I32 | unknown | 0 in the wrappers 0x13cf1b8, 0x13cf3fc |

- `first_rank`: From 1. The window the screen caches, which is wider than the page it shows.

Reply: `ReadLeaderboardByRangeReply`

Fewer rows than were asked for is safe here. Ranks must be consecutive.

As `Leaderboard`: The results of the three leaderboard reads. No reply to them was captured.

A row without one of its board's three column parts crashes the client (mp 01.05
0x140aab8; the table is in docs/leaderboards.md).

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `rows` | list of StatContainer | confirmed | dispatch 0x14b2b88, decoder 0x14b377c; mp 01.05 0x14f1668 |
| `board_total` | U32 | confirmed | decoder 0x14b2be4; read at mp 01.05 0x276e9c |

- `board_total`: Rows on the whole board, except in `ReadLeaderboardByNamesReply`.

### ReadLeaderboardForPlayer (0x6c method 5)

client → server. The request is in our captures.

Count 1 asks for the player's own row. A larger one is the ME button: the screen's
page size plus 20 (mp 01.05 0x265508), for the rows around the player.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `board` | LeaderboardBoard | confirmed | marshaller 0x14b2078; capture 20260812-024337-rdv |
| `player_name` | String | confirmed | marshaller 0x14b2078; capture 20260812-024337-rdv; qString writer 0x149463c |
| `count` | U32 | confirmed | marshaller 0x14b2078; capture 20260812-024337-rdv; 1 at 0x258864; mp 01.05 0x2658e8 |
| `unknown_a` | I32 | unknown | 0 in the wrappers 0x13cf1b8, 0x13cf3fc |
| `unknown_b` | I32 | unknown | 0 in the wrappers 0x13cf1b8, 0x13cf3fc |

- `player_name`: Only the caller's own name has been seen.

Reply: `ReadLeaderboardForPlayerReply`

For the ME button: consecutive ranks holding the player, from the start of their page or
above to its end, and `board_total` no less, or the screen hangs (mp 01.05 0x276ddc).

As `Leaderboard`: The results of the three leaderboard reads. No reply to them was captured.

A row without one of its board's three column parts crashes the client (mp 01.05
0x140aab8; the table is in docs/leaderboards.md).

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `rows` | list of StatContainer | confirmed | dispatch 0x14b2b88, decoder 0x14b377c; mp 01.05 0x14f1668 |
| `board_total` | U32 | confirmed | decoder 0x14b2be4; read at mp 01.05 0x276e9c |

- `board_total`: Rows on the whole board, except in `ReadLeaderboardByNamesReply`.

### ReadLeaderboardByNames (0x6c method 6)

client → server. In no capture; a server log holds whole bodies of the request.

The FRIENDS filter: rank only these players; one with no standing gets no row. Not in
our captures; only ever seen on console with one query.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `queries` | list of LeaderboardBoard | confirmed | marshaller 0x14b1da0; never captured |
| `names` | list of String | confirmed | marshaller 0x14b1da0; never captured; the player and their friends |

Reply: `ReadLeaderboardByNamesReply`

Here `board_total` must reach the end of the last 10-row page the rows occupy, or the
screen hangs. Rows of rank 0 are dropped (mp 01.05 0x2774c8, 0x277364).

As `Leaderboard`: The results of the three leaderboard reads. No reply to them was captured.

A row without one of its board's three column parts crashes the client (mp 01.05
0x140aab8; the table is in docs/leaderboards.md).

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `rows` | list of StatContainer | confirmed | dispatch 0x14b2b88, decoder 0x14b377c; mp 01.05 0x14f1668 |
| `board_total` | U32 | confirmed | decoder 0x14b2be4; read at mp 01.05 0x276e9c |

- `board_total`: Rows on the whole board, except in `ReadLeaderboardByNamesReply`.

## TRACKING_EXT (0x6f)

Protocol 0x6F, TrackingExt. Only the single-player program registers it.

Addresses are in EBOOT 1.0.

### GetTagConfiguration (0x6f method 1)

client → server. The request is in our captures.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `pid` | String | confirmed | EBOOT 1.0 0x442718 |

- `pid`: A 64-bit identifier, written as decimal text.

Reply: `GetTagConfigurationReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `is_vip` | Bool | confirmed | EBOOT 1.0 stored at 0x45fdfc, read at 0x45f234 |

- `is_vip`: When false, some telemetry tags are dropped.

## META_SESSION (0x70)

Protocol 0x70, MetaSession: a group of players that stays together over several sessions.

No call was ever captured or logged. Every layout was read from the 1.0 multiplayer program:
requests from their writers, replies from the dispatcher 0x14b0b8c. No DDL survives, so the
names follow the tasks that make the calls, such as `TaskRDV_JoinMetaSession`; `ById` and
`WithInformation` are ours, to tell two calls of one task apart. What the values mean was not
traced (research/notes/2026-12-24-call-audit.md, "MetaSession").

### SendConnectionInformation (0x70 method 1)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `information` | QBuffer | hypothesis | written at 0x14ad560 |

Reply: `SendConnectionInformationReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `unknown_first` | U32 | unknown | 0x14b0dd0 |
| `unknown_second` | U32 | unknown | 0x14b0d98 |

### RetrieveSubSessionInformation (0x70 method 2)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

Written at 0x14afd20, without parameters.

No parameters.

Reply: `RetrieveSubSessionInformationReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `information` | QBuffer | hypothesis | 0x14b0e68 |
| `unknown_second` | U32 | unknown | 0x14b0d98 |

### JoinMetaSession (0x70 method 5)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `info` | MetaSessionInfo | hypothesis | written at 0x14af0b4 |
| `unknown_second` | U32 | unknown | written at 0x14af0cc |

Reply: `JoinMetaSessionReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `unknown_first` | U32 | unknown | 0x14b0dd0 |
| `unknown_second` | U32 | unknown | 0x14b0d98 |

### JoinMetaSessionById (0x70 method 6)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

The other branch of the join task (0x13c4184), whose log speaks of "a join by id".

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `id` | U32 | hypothesis | written at 0x14b03ac |

Reply: `JoinMetaSessionByIdReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `unknown_first` | U32 | unknown | 0x14b0d98 |

### ChangeSubSession (0x70 method 7)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `unknown_texts` | list of String | unknown | count written at 0x14af828, texts at 0x14af854 |

Reply: `ChangeSubSessionReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `change` | SubSessionChange | hypothesis | 0x14b0ec8 |
| `unknown_second` | U32 | unknown | 0x14b0ef8 |
| `unknown_third` | U32 | unknown | 0x14b0d98 |

### ValidateConnection (0x70 method 9)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `unknown_first` | Bool | unknown | written at 0x14ad90c |

Reply: `ValidateConnectionReply`

No results.

### ValidateConnectionWithInformation (0x70 method 10)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

The same task as `ValidateConnection` (0x13c4c14), when it has a buffer to send.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `unknown_first` | Bool | unknown | written at 0x14afc38 |
| `information` | QBuffer | hypothesis | written at 0x14afc48 |

Reply: `ValidateConnectionWithInformationReply`

No results.

### LeaveMetaSession (0x70 method 11)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

Written at 0x14b0820, without parameters.

No parameters.

Reply: `LeaveMetaSessionReply`

No results.

### UpdateScores (0x70 method 12)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `scores` | list of MetaSessionScore | hypothesis | count written at 0x14aecbc, elements at 0x14aece4 |

Reply: `UpdateScoresReply`

No results.

### GetRanking (0x70 method 13)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `unknown_first` | U32 | unknown | written at 0x14adcec |
| `unknown_second` | U32 | unknown | written at 0x14add04 |
| `unknown_third` | U32 | unknown | written at 0x14add1c |

Reply: `GetRankingReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `unknown_first` | U32 | unknown | 0x14b0f4c |
| `rankings` | list of MetaSessionRanking | hypothesis | 0x14b0f78, list reader 0x1b0b3e0 |
| `unknown_third` | Bool | unknown | 0x14b0fa0 |
| `unknown_fourth` | U32 | unknown | 0x14b0d98 |

### UpdateNewHost (0x70 method 14)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

Written at 0x14b04a4, without parameters.

No parameters.

Reply: `UpdateNewHostReply`

No results.

### UpdateNewHostWithInformation (0x70 method 15)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

The same task as `UpdateNewHost` (0x13c4b3c), when it has a buffer to send.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `information` | QBuffer | hypothesis | written at 0x14af474 |

Reply: `UpdateNewHostWithInformationReply`

No results.

## GAME_INFO (0x71)

Protocol 0x71, GameInfo. Addresses are in the 1.0 multiplayer program.

### GetFileListOnGameStorage (0x71 method 5)

client → server. The request is in our captures.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `min_elements` | U32 | hypothesis | literal 0 at 0x46eb98 |
| `max_elements` | U32 | confirmed | literal 50 at 0x46eb9c |
| `name` | String | confirmed | file name built at 0x4479dc |

- `max_elements`: The client refuses to ask for more than 50 (0x13ca1d0): never claim more than that.

Reply: `GetFileListOnGameStorageReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `files` | list of GameFile | confirmed | capture 20260811-171031-rdv; docs/services.md |

## CONTACTS_EXTENSIONS (0x72)

Protocol 0x72, ContactsExtensions: which contacts are in a game.

Addresses are in the 1.0 multiplayer program. Captured replies are our own server's.

### RetrieveGameSessionFromContact (0x72 method 3)

client → server. The request is in our captures.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `session_type` | U32 | hypothesis | capture 20260823-051250-rdv; Go server, contacts.go |
| `names` | list of String | confirmed | capture 20260823-051250-rdv; Go server, contacts.go |

- `session_type`: Presumably a `SessionKey.type_id`. Always 1.

Reply: `RetrieveGameSessionFromContactReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `contacts` | list of ContactSession | confirmed | 0x139f6a4; capture 20260823-051250-rdv |

- `contacts`: Only contacts who are in a session.

## AC2_ROME_LEADERBOARD (0x73)

Protocol 0x73, AC2RomeLeaderboard: the boards of the single-player challenges.

The single-player program (EBOOT 1.0, 0x275abc) registers it. Names and types are its own DDL
(docs/ddl/EBOOT.ddl.md). Only `SubmitStats` was ever seen, in server logs. The writers of
methods 1, 3, 4 and 5 were read and agree with the DDL; there is none for 2 and 6, so the
program cannot send those. The reply decoders (dispatcher 0x705f0) were read field by field and
agree too: research/notes/2026-12-25-challenge-replies.md.

A board from 100 up holds points, and higher is better. One below holds a time, and lower is better
(0x2761a0, 0x1302fa4).

### SubmitStats (0x73 method 1)

client → server. In no capture; a server log holds whole bodies of the request.

Returns nothing: the client does not look, whether the call failed or not.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `mission_type` | U32 | confirmed | EBOOT 1.0 writer 0x6fff8; DDL; 12 byte bodies in server logs |
| `friend_ids` | list of U32 | confirmed | EBOOT 1.0 writer 0x6fff8; DDL; 12 byte bodies in server logs |
| `time_in_milliseconds` | U32 | hypothesis | EBOOT 1.0 writer 0x6fff8; DDL; 12 byte bodies in server logs |

- `mission_type`: Which board. 100 and above: points (0x21e360). Below: a time (0x21da98). Which mission belongs to which number is not known.
- `friend_ids`: The principals of the PSN friends, once the menu has fetched them (0x226ff0). Empty before, as in every logged call.
- `time_in_milliseconds`: The DDL's name, which is wrong. It is the player's saved best: points on a board from 100 up, else ticks / 30000 * 100 (0x12e2d40). That is 1/100 s if 30000 ticks are a second, which is inferred.

Reply: `SubmitStatsReply`

No results.

### GetFriendScores (0x73 method 2)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

The 1.0 program holds no writer for it.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `mission_type` | U32 | hypothesis | DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md; never seen |
| `friend_ids` | list of U32 | hypothesis | DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md; never seen |

Reply: `GetFriendScoresReply`

Rows without ranks.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `entries` | list of StatboardEntry | confirmed | EBOOT 1.0 list decoder 0x15efe98; DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md |

### GetPlayerRanks (0x73 method 3)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `mission_type` | U32 | confirmed | EBOOT 1.0 writer 0x6fa1c; DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md |
| `player_ids` | list of U32 | confirmed | EBOOT 1.0 writer 0x6fa1c; DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md |

Reply: `GetPlayerRanksReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `entries` | list of LeaderboardEntry | confirmed | EBOOT 1.0 list decoder 0x15efb78; DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md |

### GetRanksCount (0x73 method 4)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `mission_type` | U32 | confirmed | EBOOT 1.0 writer 0x73fd4; DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md |

Reply: `GetRanksCountReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `count` | U32 | confirmed | EBOOT 1.0 decoder 0x15e9154, stored by 0x276334; DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md |

- `count`: How many players hold a score on the board.

### GetRanks (0x73 method 5)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `mission_type` | U32 | confirmed | EBOOT 1.0 writer 0x74a68; DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md |
| `range` | ResultRange | confirmed | EBOOT 1.0 writer 0x74a68; DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md; encoder 0x603c4 |

- `range`: `offset` counts from 0, and `size` is the number of rows (0x130eb5c to 0x130ec00).

Reply: `GetRanksReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `entries` | list of LeaderboardEntry | confirmed | EBOOT 1.0 list decoder 0x15efb78; DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md |

### GetRanksNearPlayer (0x73 method 6)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

The 1.0 program holds no writer for it.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `mission_type` | U32 | hypothesis | DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md; never seen |
| `player_id` | U32 | hypothesis | DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md; never seen |
| `count` | U32 | hypothesis | DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md; never seen |

Reply: `GetRanksNearPlayerReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `entries` | list of LeaderboardEntry | confirmed | EBOOT 1.0 list decoder 0x15efb78; DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md |

## UPLAY_WIN (0x78)

Protocol 0x78, UplayWin: Uplay rewards and actions.

The multiplayer program never registers it. EBOOT 1.0 and the overlay (UPlayBrowser.ppu.elf
1.0) both do. No DDL for it survives, so the names are inferred or come from outside. Only
`GetRewards` is in our captures.

### GetRewards (0x78 method 5)

client → server. The request is in our captures.

The game asks at every start and waits for the answer.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `offset` | U32 | hypothesis | capture 20260811-190203-rdv |
| `count` | U32 | hypothesis | capture 20260811-190203-rdv |
| `sort_expression` | String | hypothesis | capture 20260811-190203-rdv |
| `culture_name` | String | confirmed | capture 20260811-190203-rdv |

- `culture_name`: A culture code of the form xx-XX in every captured request.

Reply: `GetRewardsReply`

Only our server's empty list was captured; the game accepts it.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `rewards` | list of Reward | confirmed | UPlayBrowser.ppu.elf 1.0 0x3f9d44; EBOOT 1.0 0x4548c8 |

### GetActions (0x78 method 7)

client → server. In no capture; a server log holds whole bodies of the request.

Sent by the overlay in its account-linking role.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `culture_name` | String | hypothesis | UPlayBrowser.ppu.elf 1.0 stub 0x13fb84 |

Reply: `GetActionsReply`

Only whether the list is empty is used: a non-empty one shows the welcome text for a
new account (UPlayBrowser.ppu.elf 1.0 0x13ef94).

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `actions` | list of Action | confirmed | UPlayBrowser.ppu.elf 1.0 list reader 0x3f898c, arm 0x13f610 |

### SetActionCompleted (0x78 method 8)

client → server. In no capture; a server log holds whole bodies of the request.

The game reports an action as the player earns it. The overlay has no stub for it.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `action_code` | String | confirmed | EBOOT 1.0 writer 0x4422b8; body in a server log, docs/uplay.md |
| `culture_name` | String | hypothesis | EBOOT 1.0 writer 0x4422b8; body in a server log, docs/uplay.md |

Reply: `SetActionCompletedReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `action` | Action | confirmed | UPlayBrowser.ppu.elf 1.0 arm 0x13f624, reader 0x170710 |

- `action`: One action, with no count before it.

### SetActionsCompleted (0x78 method 9)

client → server. In no capture; a server log holds whole bodies of the request.

The game repeats every completed action at each start, so recording must tolerate
repeats.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `action_codes` | list of String | confirmed | EBOOT 1.0 writer 0x4420b0; body in a server log, docs/uplay.md; constants at 0x1c6ab20 |
| `culture_name` | String | hypothesis | EBOOT 1.0 writer 0x4420b0; body in a server log, docs/uplay.md |

- `action_codes`: "1" to "4".

Reply: `SetActionsCompletedReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `actions` | list of Action | confirmed | UPlayBrowser.ppu.elf 1.0 list reader 0x3f898c, arm 0x13f638 |

### GetUserToken (0x78 method 11)

client → server. In no capture; a server log holds whole bodies of the request.

The overlay asks at its start. Left unanswered, the game has reported Uplay as
unavailable.

No parameters.

Reply: `GetUserTokenReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `token` | String | confirmed | UPlayBrowser.ppu.elf 1.0 arm 0x13f660, string reader 0x3046c0; asked for at 0x1366c8, kept at RVOS+4, handed on at 0x16a924 to 0xdf2f0, sent as the header at 0x196200 |

- `token`: The overlay sends it as the HTTP header `Token` with all its web requests but the two for its package, which come first. Any string is accepted.

## ACB_PROXY_GAME_PROFILE (0x79)

Protocol 0x79, ACBProxyGameProfile: the link to Project Legacy, a Facebook game.

Single-player only, and sent from title update 01.01 on. Names and types are the program's own
DDL (docs/ddl/EBOOT.ddl.md). The addresses are from docs/facebook.md and were checked against
EBOOT 1.0 (research/notes/2026-12-24-call-audit.md). No capture holds a call. All nine were seen
live through our Go handlers, but only `RegisterSaveGame` has a logged body. Every figure in a
reply is a lifetime total: the game acts only on the rise over the figure in the save.

### RegisterSaveGame (0x79 method 1)

client → server. In no capture; a server log holds whole bodies of the request.

Names the save to be linked, though the client decides nothing on the three fields.
Skipped when the save already holds an `sgid`.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `display_index` | I8 | confirmed | DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md; read off the save slot at EBOOT 1.0 0x9f2fa8; a logged body |
| `label` | String | confirmed | DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md; read off the save slot at EBOOT 1.0 0x9f2fa8; a logged body |
| `last_save_time` | U32 | confirmed | DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md; read off the save slot at EBOOT 1.0 0x9f2fa8; a logged body |

Reply: `RegisterSaveGameReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `sgid` | U64 | confirmed | DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md; tested at EBOOT 1.0 0x9f2f44 and 0xa04814 |

- `sgid`: Only tested for non-zero. With 0 the page stays unlinked and nothing else is sent.

### GetACPLAssassins (0x79 method 2)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `sgid` | U64 | hypothesis | DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md; 1, the handle served, in server logs |

Reply: `GetACPLAssassinsReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `assassins` | list of ACPLAssassin | confirmed | DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md; read at EBOOT 1.0 0xa04bc4 and 0x9dd548 |

### GetACPLCash (0x79 method 3)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

No parameters.

Reply: `GetACPLCashReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `cash` | U32 | confirmed | DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md; committed at EBOOT 1.0 0x9dd230 |

### GetACPLCollections (0x79 method 4)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

No parameters.

Reply: `GetACPLCollectionsReply`

Any figure above 0 grants both capes, once per save, and cannot be taken back.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `collections` | U32 | confirmed | DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md; EBOOT 1.0 0xa04868, committed at 0x9dd220 |

### GetACPLContracts (0x79 method 5)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `sgid` | U64 | hypothesis | DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md; 1, the handle served, in server logs |

Reply: `GetACPLContractsReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `contracts` | U32 | confirmed | DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md; committed at EBOOT 1.0 0x9dd2c0 |

- `contracts`: A bit for each entry of the contract table.

### GetACPLLandmarks (0x79 method 6)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

No parameters.

Reply: `GetACPLLandmarksReply`

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `landmarks` | U32 | confirmed | DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md; tested at EBOOT 1.0 0xa04cc4, committed at 0x9dd284 |

- `landmarks`: A bit for each entry of the landmark table.

### UpdateAssassins (0x79 method 7)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

The game reports its recruits. It reads nothing in the reply.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `sgid` | U64 | hypothesis | DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md; 1, the handle served, in server logs |
| `assassins` | list of AssassinType | confirmed | DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md; built at EBOOT 1.0 0x9dce60 |

Reply: `UpdateAssassinsReply`

No results.

### UpdateContracts (0x79 method 8)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `sgid` | U64 | hypothesis | DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md; 1, the handle served, in server logs |
| `contracts` | ContractType | confirmed | DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md; writer EBOOT 1.0 0x603c4 |

Reply: `UpdateContractsReply`

No results.

### UpdateSaveGame (0x79 method 9)

client → server. No capture and no logged body: the layout rests on the evidence below alone.

The save was written again.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `sgid` | U64 | hypothesis | DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md; 1, the handle served, in server logs |
| `last_save_time` | U32 | hypothesis | DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md |

Reply: `UpdateSaveGameReply`

No results.

## Records

The records inside the calls above, and those that fill one of their buffers.

### ACPLAssassin

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `id` | U32 | confirmed | DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md; matched at EBOOT 1.0 0xa04bc4 |
| `xp` | U32 | confirmed | DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md; applied at EBOOT 1.0 0x9dd548 |

- `id`: `ACFacebookAssassinEntry.Index`; an id that no entry has is ignored.
- `xp`: The recruit's total, not an increment.

### Action

Something a player can do to earn Uplay units: a `Reward` without its type name.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `code` | String | hypothesis | UPlayBrowser.ppu.elf 1.0 element reader 0x170710 |
| `name` | String | hypothesis | UPlayBrowser.ppu.elf 1.0 element reader 0x170710 |
| `description` | String | hypothesis | UPlayBrowser.ppu.elf 1.0 element reader 0x170710 |
| `value` | U32 | hypothesis | UPlayBrowser.ppu.elf 1.0 element reader 0x170710 |
| `game_code` | String | hypothesis | UPlayBrowser.ppu.elf 1.0 element reader 0x170710 |
| `platforms` | list of ActionPlatform | confirmed | UPlayBrowser.ppu.elf 1.0 element reader 0x170710 |

### ActionPlatform

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `platform_code` | String | hypothesis | UPlayBrowser.ppu.elf 1.0 element reader 0x170940 |
| `completed` | Bool | hypothesis | UPlayBrowser.ppu.elf 1.0 element reader 0x170940 |
| `unknown_text` | String | unknown | UPlayBrowser.ppu.elf 1.0 element reader 0x170940 |

- `unknown_text`: A third string that rewards do not have. We send it empty.

### AssassinType

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `armor` | U32 | confirmed | DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md; built at EBOOT 1.0 0x9dce60 |
| `id` | U32 | confirmed | DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md; built at EBOOT 1.0 0x9dce60 |
| `gear` | U32 | confirmed | DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md; built at EBOOT 1.0 0x9dce60 |
| `gender` | U32 | confirmed | DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md; built at EBOOT 1.0 0x9dce60 |
| `icon` | U32 | confirmed | DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md; built at EBOOT 1.0 0x9dce60 |
| `level` | U32 | confirmed | DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md; built at EBOOT 1.0 0x9dce60 |
| `name` | U32 | confirmed | DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md; built at EBOOT 1.0 0x9dce60 |
| `weapon` | U32 | confirmed | DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md; built at EBOOT 1.0 0x9dce60 |
| `xp` | U32 | confirmed | DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md; built at EBOOT 1.0 0x9dce60 |

### ConnectionData

Read at 0x1416ea0 of the 1.0 multiplayer program.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `url` | StationUrl | confirmed | mp_scimitar_fin.elf 1.0 0x1416ec8 |
| `connection_id` | U32 | hypothesis | mp_scimitar_fin.elf 1.0 0x1416ee0 |

### ContactSession

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `name` | String | confirmed | compared at 0x154ef10; capture 20260823-051250-rdv |
| `principal` | U32 | confirmed | stored at 0x139f6a4 |
| `has_session` | Bool | confirmed | tested at 0x139f698 |
| `unknown_flag` | Bool | unknown | copied at 0x1b0eb14 |
| `session` | SessionSearchResult | confirmed | decoder 0x14a3608 |

- `name`: The account name the client knows the contact by. Another name is dropped.
- `principal`: Kept even with no session: it is how the client learns a contact's principal.
- `has_session`: Whether to import `session`, which is sent either way. It is not is-friend, is-online or is-invitable, each of which it was once guessed to be.
- `unknown_flag`: Never read, only copied.

### ContractType

Two bit masks over the contract table.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `contract_unlock` | U32 | confirmed | DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md; built at EBOOT 1.0 0x9dcde4 |
| `contract_success` | U32 | confirmed | DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md; built at EBOOT 1.0 0x9dcde4 |

- `contract_unlock`: The assignment exists.
- `contract_success`: Its state is 3, completed.

### CountryEntry

An element of the country list: two strings, of which nothing more is known.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `unknown_first_text` | String | unknown | UPlayBrowser.ppu.elf 1.0 decoder 0x2ff9b4 |
| `unknown_second_text` | String | unknown | UPlayBrowser.ppu.elf 1.0 decoder 0x2ff9b4 |

### ExternalAccount

A link to another platform's account. Every list captured was empty.

Both game programs read this shape. The overlay's reader was not read: try one there first.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `unknown_number` | U32 | unknown | decoder 0x13ead98, in the loop at 0x13eb484; EBOOT 1.0 0x767bd8 |
| `unknown_first_text` | String | unknown | decoder 0x13ead98, in the loop at 0x13eb484; EBOOT 1.0 0x767bd8 |
| `unknown_second_text` | String | unknown | decoder 0x13ead98, in the loop at 0x13eb484; EBOOT 1.0 0x767bd8 |

### GameFile

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `name` | String | confirmed | capture 20260811-171031-rdv; docs/services.md |
| `size` | U32 | confirmed | download callback 0x46367c reads it at 0x4638b4 |

- `size`: Must be the delivered size, or the checksum fails (0x46e7f4) as for a corrupt file. Never list a size for a file that cannot be served.

### Gathering

Quazal's base for what players gather around: a news channel, a chat room, a session.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `id` | U32 | confirmed | decoder 0x13d79a0, encoder 0x13d7af0 |
| `owner_principal` | U32 | confirmed | decoder 0x13d79a0, encoder 0x13d7af0 |
| `host_principal` | U32 | confirmed | decoder 0x13d79a0, encoder 0x13d7af0 |
| `min_participants` | U16 | confirmed | decoder 0x13d79a0, encoder 0x13d7af0 |
| `max_participants` | U16 | confirmed | decoder 0x13d79a0, encoder 0x13d7af0 |
| `participation_policy` | U32 | hypothesis | decoder 0x13d79a0, encoder 0x13d7af0; client writes 1 at 0x13d7774 and 9 at 0x13e6e8c |
| `unknown_policy_argument` | U32 | unknown | decoder 0x13d79a0, encoder 0x13d7af0; nothing in the program tests it |
| `unknown_flags` | U32 | unknown | decoder 0x13d79a0, encoder 0x13d7af0; nothing in the program tests it |
| `unknown_state` | U32 | unknown | decoder 0x13d79a0, encoder 0x13d7af0; nothing in the program tests it |
| `description` | String | confirmed | decoder 0x13d79a0, encoder 0x13d7af0 |

- `participation_policy`: A `ParticipationPolicy`, or a number we have no name for.
- `unknown_flags`: bit 0 set by 0x13e6e78

### GroupPrivilege

A `Privilege` without the key of the collection.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `id` | U32 | hypothesis | EBOOT 1.0 group reader 0x763914, element reader 0x761ee8 |
| `description` | String | hypothesis | EBOOT 1.0 group reader 0x763914, element reader 0x761ee8 |

### Invitation

A pending invitation, which `AcceptInvitation` sends back whole. Inferred.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `key` | SessionKey | hypothesis | Go server, gamesession.go, and ref/acb-rdv; never captured or logged |
| `sender_principal` | U32 | hypothesis | Go server, gamesession.go, and ref/acb-rdv; never captured or logged |
| `message` | String | hypothesis | Go server, gamesession.go, and ref/acb-rdv; never captured or logged |
| `created` | DateTime | hypothesis | Go server, gamesession.go, and ref/acb-rdv; never captured or logged |

- `created`: Orders the list; nothing else is known to read it.

### Leaderboard

The results of the three leaderboard reads. No reply to them was captured.

A row without one of its board's three column parts crashes the client (mp 01.05
0x140aab8; the table is in docs/leaderboards.md).

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `rows` | list of StatContainer | confirmed | dispatch 0x14b2b88, decoder 0x14b377c; mp 01.05 0x14f1668 |
| `board_total` | U32 | confirmed | decoder 0x14b2be4; read at mp 01.05 0x276e9c |

- `board_total`: Rows on the whole board, except in `ReadLeaderboardByNamesReply`.

### LeaderboardBoard

What a leaderboard ranks: there is no board number.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `statistic` | U32 | confirmed | written by marshallers 0x14b2320 (method 4), 0x14b2078 (5), element writer 0x14a2a60 (6); capture 20260812-024337-rdv (4, 5) |
| `part` | U32 | confirmed | written by marshallers 0x14b2320 (method 4), 0x14b2078 (5), element writer 0x14a2a60 (6); capture 20260812-024337-rdv (4, 5) |

- `statistic`: The menu: 11 ranked, 10 player, 3, 13, 23 and 33 templar grade.
- `part`: The column ranked by. Sent wide, though a part is one byte elsewhere.

### LeaderboardEntry

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `rank` | U32 | confirmed | EBOOT 1.0 decoder 0x215e2c; DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md |
| `entry` | StatboardEntry | confirmed | EBOOT 1.0 decoder 0x215e2c; DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md |

- `rank`: From 1. The game drops a row outside of the page that it asked for (0x130ebf4).

### MetaSessionInfo

`VT_MetaSessionInfo`: ten numbers. Their names are the offsets in the client's object.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `unknown_04` | U32 | unknown | encoder 0x14c3368, decoder 0x14c3220 |
| `unknown_08` | U32 | unknown | encoder 0x14c3368, decoder 0x14c3220 |
| `unknown_0c` | U32 | unknown | encoder 0x14c3368, decoder 0x14c3220 |
| `unknown_10` | U32 | unknown | encoder 0x14c3368, decoder 0x14c3220 |
| `unknown_14` | U32 | unknown | encoder 0x14c3368, decoder 0x14c3220 |
| `unknown_18` | U32 | unknown | encoder 0x14c3368, decoder 0x14c3220 |
| `unknown_1c` | U32 | unknown | encoder 0x14c3368, decoder 0x14c3220 |
| `unknown_20` | U32 | unknown | encoder 0x14c3368, decoder 0x14c3220 |
| `unknown_24` | U32 | unknown | encoder 0x14c3368, decoder 0x14c3220 |
| `unknown_28` | U32 | unknown | encoder 0x14c3368, decoder 0x14c3220 |

### MetaSessionRanking

Believed to be `VT_MetasessionRanking`: one row of the ranking.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `unknown_04` | U32 | unknown | decoder 0x14b1408 |
| `unknown_08` | U32 | unknown | decoder 0x14b1408 |
| `unknown_0c` | String | unknown | decoder 0x14b1408 |
| `scores` | list of MetaSessionScore | hypothesis | decoder 0x14b1408; encoder 0x1416a50, decoder 0x141707c |

### MetaSessionScore

Believed to be `VT_MetasessionScore`.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `unknown_04` | U32 | unknown | encoder 0x1416a50, decoder 0x141707c |
| `unknown_08` | U32 | unknown | encoder 0x1416a50, decoder 0x141707c |
| `unknown_0c` | U32 | unknown | encoder 0x1416a50, decoder 0x141707c |

### NewsChannel

A gathering that news is published to. The values our server sends are the PC
reference server's.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `gathering` | Gathering | confirmed | decoder 0x13d79a0; decoder 0x13e6eb4; docs/services.md, UbiNews; capture 20260811-191544-rdv |
| `name` | String | hypothesis | decoder 0x13e6eb4; docs/services.md, UbiNews; capture 20260811-191544-rdv |
| `class_name` | String | hypothesis | decoder 0x13e6eb4; docs/services.md, UbiNews; capture 20260811-191544-rdv |
| `locale` | String | hypothesis | decoder 0x13e6eb4; docs/services.md, UbiNews; capture 20260811-191544-rdv |
| `subscribable` | Bool | hypothesis | decoder 0x13e6eb4; docs/services.md, UbiNews; capture 20260811-191544-rdv |

- `class_name`: The client may construct the object from this, so send the exact class name.

### NewsHeader

A news item without its body. No string here should be empty: an empty one crashed
the console on UbiAccountManagement method 5.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `id` | U32 | confirmed | decoder 0x13e6bc0 over 0x1417378; EBOOT 1.0 0x75df44; capture 20260823-045319-rdv; copied out at 0x4c4f80 |
| `recipient_id` | U32 | hypothesis | decoder 0x13e6bc0 over 0x1417378; EBOOT 1.0 0x75df44; capture 20260823-045319-rdv |
| `recipient_type` | U32 | hypothesis | decoder 0x13e6bc0 over 0x1417378; EBOOT 1.0 0x75df44; capture 20260823-045319-rdv |
| `parent_id` | U32 | hypothesis | decoder 0x13e6bc0 over 0x1417378; EBOOT 1.0 0x75df44; capture 20260823-045319-rdv |
| `sender_principal` | U32 | hypothesis | decoder 0x13e6bc0 over 0x1417378; EBOOT 1.0 0x75df44; capture 20260823-045319-rdv |
| `published` | DateTime | confirmed | decoder 0x13e6bc0 over 0x1417378; EBOOT 1.0 0x75df44; capture 20260823-045319-rdv; drawn on console 2026-08-24 |
| `life_time` | U32 | hypothesis | decoder 0x13e6bc0 over 0x1417378; EBOOT 1.0 0x75df44; capture 20260823-045319-rdv |
| `flags` | U32 | hypothesis | decoder 0x13e6bc0 over 0x1417378; EBOOT 1.0 0x75df44; capture 20260823-045319-rdv |
| `text` | String | confirmed | EBOOT 1.0 0x2e3628; capture 20260823-045319-rdv |
| `publisher_name` | String | hypothesis | decoder 0x13e6bc0 over 0x1417378; EBOOT 1.0 0x75df44; capture 20260823-045319-rdv |
| `link` | String | confirmed | EBOOT 1.0 0x2e3628; capture 20260823-045319-rdv |

- `id`: What `GetNewsMessages` asks by.
- `recipient_id`: The request's `NewsRecipient`, sent back. Said to be matched on; no address is given.
- `parent_id`: This name and the three like it are another project's (`UserMessage` of acb-docs).
- `published`: Shown as the item's date (seen on console). The game is believed, not shown, to hide an item that it takes for not yet published. Our server's choice, so that clock skew cannot hide one (Go server, news.go): an item without a date is backdated a day, and its news file refuses a future date.
- `text`: The line the player sees.
- `publisher_name`: Read and never drawn by the title menu.
- `link`: Opened by the menu's `LinkNewsItem` event.

### NewsMessage

A header with the body after it.

As `NewsHeader`: A news item without its body. No string here should be empty: an empty one crashed
the console on UbiAccountManagement method 5.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `id` | U32 | confirmed | decoder 0x13e6bc0 over 0x1417378; EBOOT 1.0 0x75df44; capture 20260823-045319-rdv; copied out at 0x4c4f80 |
| `recipient_id` | U32 | hypothesis | decoder 0x13e6bc0 over 0x1417378; EBOOT 1.0 0x75df44; capture 20260823-045319-rdv |
| `recipient_type` | U32 | hypothesis | decoder 0x13e6bc0 over 0x1417378; EBOOT 1.0 0x75df44; capture 20260823-045319-rdv |
| `parent_id` | U32 | hypothesis | decoder 0x13e6bc0 over 0x1417378; EBOOT 1.0 0x75df44; capture 20260823-045319-rdv |
| `sender_principal` | U32 | hypothesis | decoder 0x13e6bc0 over 0x1417378; EBOOT 1.0 0x75df44; capture 20260823-045319-rdv |
| `published` | DateTime | confirmed | decoder 0x13e6bc0 over 0x1417378; EBOOT 1.0 0x75df44; capture 20260823-045319-rdv; drawn on console 2026-08-24 |
| `life_time` | U32 | hypothesis | decoder 0x13e6bc0 over 0x1417378; EBOOT 1.0 0x75df44; capture 20260823-045319-rdv |
| `flags` | U32 | hypothesis | decoder 0x13e6bc0 over 0x1417378; EBOOT 1.0 0x75df44; capture 20260823-045319-rdv |
| `text` | String | confirmed | EBOOT 1.0 0x2e3628; capture 20260823-045319-rdv |
| `publisher_name` | String | hypothesis | decoder 0x13e6bc0 over 0x1417378; EBOOT 1.0 0x75df44; capture 20260823-045319-rdv |
| `link` | String | confirmed | EBOOT 1.0 0x2e3628; capture 20260823-045319-rdv |
| `body` | String | confirmed | decoder 0x13e6c14; capture 20260823-101632-rdv |

- `id`: What `GetNewsMessages` asks by.
- `recipient_id`: The request's `NewsRecipient`, sent back. Said to be matched on; no address is given.
- `parent_id`: This name and the three like it are another project's (`UserMessage` of acb-docs).
- `published`: Shown as the item's date (seen on console). The game is believed, not shown, to hide an item that it takes for not yet published. Our server's choice, so that clock skew cannot hide one (Go server, news.go): an item without a date is backdated a day, and its news file refuses a future date.
- `text`: The line the player sees.
- `publisher_name`: Read and never drawn by the title menu.
- `link`: Opened by the menu's `LinkNewsItem` event.
- `body`: Seen on the news screen on console; its drawing code was not found. Not to be empty.

### NewsRecipient

Whom news is for. Every captured one is the channel's gathering, type 2.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `id` | U32 | confirmed | captures 20260811-191544-rdv, 20260812-093921-rdv |
| `recipient_type` | U32 | hypothesis | captures 20260811-191544-rdv, 20260812-093921-rdv |

- `id`: The channel's `Gathering.id`: the client asks about whichever we published.

### Privilege

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `key` | U32 | confirmed | capture 20260811-190203-rdv; Go server, privileges.go |
| `id` | U32 | confirmed | capture 20260811-190203-rdv; Go server, privileges.go; KeyIDs at 0x2234b08 |
| `description` | String | hypothesis | capture 20260811-190203-rdv; Go server, privileges.go; nothing displays it |

- `key`: The key of the collection; the same number as `id`.
- `id`: A `PrivilegeKey`, or a number we have no name for.

### PrivilegeGroup

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `description` | String | hypothesis | EBOOT 1.0 group reader 0x763914, element reader 0x761ee8 |
| `privileges` | list of GroupPrivilege | confirmed | EBOOT 1.0 group reader 0x763914, element reader 0x761ee8 |

### ResultRange

A page of a longer list.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `offset` | U32 | hypothesis | captures of News 0x1F GetNewsHeaders |
| `size` | U32 | hypothesis | captures of News 0x1F GetNewsHeaders |

### Reward

The game reads the code and the platforms, and nothing else.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `code` | String | confirmed | UPlayBrowser.ppu.elf 1.0 element reader 0x1709ac; EBOOT 1.0 read at 0x45498c |
| `name` | String | hypothesis | UPlayBrowser.ppu.elf 1.0 element reader 0x1709ac |
| `description` | String | hypothesis | UPlayBrowser.ppu.elf 1.0 element reader 0x1709ac |
| `value` | U32 | hypothesis | UPlayBrowser.ppu.elf 1.0 element reader 0x1709ac |
| `reward_type_name` | String | hypothesis | UPlayBrowser.ppu.elf 1.0 element reader 0x1709ac |
| `game_code` | String | hypothesis | UPlayBrowser.ppu.elf 1.0 element reader 0x1709ac |
| `platforms` | list of RewardPlatform | confirmed | UPlayBrowser.ppu.elf 1.0 element reader 0x1709ac; EBOOT 1.0 0x4548c8 |

- `code`: `ACBREWARD02` to `ACBREWARD06` are believed to each unlock something in single player.

### RewardPlatform

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `platform_code` | String | confirmed | UPlayBrowser.ppu.elf 1.0 element reader 0x1709ac; EBOOT 1.0 compared at 0x454968 |
| `purchased` | Bool | confirmed | UPlayBrowser.ppu.elf 1.0 element reader 0x1709ac; EBOOT 1.0 read at 0x45497c |

- `platform_code`: The game takes only "PS3".

### SceNpId

Sony's structure, 36 bytes. A shorter one is read past by the client.

The names are Sony's, by way of RPCS3; the game reads none of them one by one.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `name` | Bytes[16] | hypothesis | 0x13d4d50 copies 36 bytes; Go server, sonynp.go; no identity captured |
| `terminator` | Bytes[1] | hypothesis | 0x13d4d50 copies 36 bytes; Go server, sonynp.go; no identity captured |
| `padding` | Bytes[3] | hypothesis | 0x13d4d50 copies 36 bytes; Go server, sonynp.go; no identity captured |
| `opt` | Bytes[8] | unknown | 0x13d4d50 copies 36 bytes; Go server, sonynp.go; no identity captured |
| `reserved` | Bytes[8] | unknown | 0x13d4d50 copies 36 bytes; Go server, sonynp.go; no identity captured |

- `name`: the online ID, zero padded
- `opt`: Sony's `opt`. RPCS3 takes the second half for a platform type.

### SessionKey

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `type_id` | U32 | confirmed | session search result decoder 0x14a3608 |
| `session_id` | U32 | confirmed | session search result decoder 0x14a3608 |

### SessionProperty

A numbered property of a session: all that matchmaking has to go on.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `id` | U32 | confirmed | addAttribute 0x15bd208; 0x13b607c |
| `value` | U32 | confirmed | result reader 0x11afd0; level bands at 0x20d1520 |

- `id`: A `SessionAttribute`, or a number we have no name for.
- `value`: What it means depends on `id`. A session that lacks one the client reads crashes it.

### SessionSearchResult

A session as `SearchSessions`, `GetSession` and `ContactsExtensions` describe it.

Without a property that the reader at 0x11afd0 looks for, the client crashes (list in
research/notes/2026-12-24-message-port.md). A result must carry slot counts 3 to 6; a
missing one is logged (in 0x13aa0f4, from 0x13aa7dc on).

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `key` | SessionKey | confirmed | decoder 0x14a3608; capture 20260823-052809-rdv |
| `host_principal` | U32 | hypothesis | decoder 0x14a3608; capture 20260823-052809-rdv |
| `urls` | list of StationUrl | confirmed | decoder 0x14a3608; capture 20260823-052809-rdv |
| `properties` | list of SessionProperty | confirmed | decoder 0x14a3608; capture 20260823-052809-rdv |

- `urls`: Where the host can be reached.

### SpStatistic

One property. Which of the three values counts is not known.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `property_id` | I8 | hypothesis | DDL, docs/ddl/EBOOT.ddl.md; capture 20260812-020939-rdv |
| `value_int` | I32 | hypothesis | DDL, docs/ddl/EBOOT.ddl.md; capture 20260812-020939-rdv |
| `value_string` | String | hypothesis | DDL, docs/ddl/EBOOT.ddl.md; capture 20260812-020939-rdv |
| `value_float` | F32 | hypothesis | DDL, docs/ddl/EBOOT.ddl.md; capture 20260812-020939-rdv |
| `type_value` | I8 | unknown | DDL, docs/ddl/EBOOT.ddl.md; capture 20260812-020939-rdv |
| `write_policy` | I8 | unknown | DDL, docs/ddl/EBOOT.ddl.md; capture 20260812-020939-rdv |

- `type_value`: Constant per property. Unlike `StatValue.type_tag`, 1 seems to go with the float.

### StatContainer

One player's statistics.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `principal` | U32 | confirmed | decoder 0x14b377c; capture 20260811-193009-rdv |
| `player_name` | String | confirmed | decoder 0x14b377c; capture 20260811-193009-rdv; mp 01.05 0x276ec8 |
| `statistics` | list of StatEntry | confirmed | decoder 0x14b377c; capture 20260811-193009-rdv |

- `principal`: The client looks up each non-zero one with SonyNP (0x13d4870); 0 asks for nothing.

### StatEntry

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `statistic` | U32 | confirmed | decoder 0x14b3c30; capture 20260811-193009-rdv |
| `rank` | U32 | confirmed | decoder 0x14b3c30; capture 20260811-193009-rdv; accessor 0x13cd1ac; mp 01.05 0x276e84 |
| `ratio` | F32 | hypothesis | loaded at 0x13d316c and never read again |
| `parts` | list of StatPart | confirmed | decoder 0x14b3c30; capture 20260811-193009-rdv |
| `updated` | DateTime | hypothesis | decoder 0x14b3c30; capture 20260811-193009-rdv |

- `rank`: The row's own rank, from 1. A leaderboard needs it; 0 in `ReadPlayerStats`.

### StatPart

The client adds its next match to the `value` it is sent and submits the sum
(0x2625b8, 0x238608), so a wrong figure becomes permanent.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `part` | I8 | confirmed | decoder 0x14b44f8; capture 20260811-193009-rdv; sign extended at 0x13d3910 |
| `value` | StatValue | confirmed | decoder 0x14b44f8; capture 20260811-193009-rdv |
| `write_policy` | I8 | hypothesis | decoder 0x14b44f8; capture 20260811-193009-rdv |
| `value2` | StatValue | confirmed | decoder 0x14b44f8; capture 20260811-193009-rdv |
| `value3` | StatValue | confirmed | decoder 0x14b44f8; capture 20260811-193009-rdv |

- `write_policy`: Never read on this path. The name is the single-player DDL's: docs/field-semantics.md.
- `value2`: Neither this nor `value3` is ever read.

### StatQuery

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `statistic` | U32 | confirmed | 0x23d064; capture 20260811-192654-rdv |
| `parts` | list of U32 | confirmed | 0x23d064; capture 20260811-192654-rdv |

### StatValue

A variant: all four members are sent, and `type_tag` says which one is live.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `int32` | I32 | confirmed | decoder 0x14b459c, read by 0x13ccff4; loaded as signed at 0x13cd068 |
| `int64` | U64 | confirmed | decoder 0x14b459c, read by 0x13ccff4 |
| `double_bits` | U64 | confirmed | decoder 0x14b459c, read by 0x13ccff4 |
| `string` | String | confirmed | decoder 0x14b459c, read by 0x13ccff4 |
| `type_tag` | U8 | confirmed | decoder 0x14b459c, read by 0x13ccff4; getter 0x1397544 |

- `double_bits`: raw, as a float would not keep every NaN
- `type_tag`: A `VariantType`. The getter at 0x1397544 reads nothing unless it is 1.

### StatboardEntry

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `player_id` | U32 | confirmed | EBOOT 1.0 decoder 0x3ad5e8; DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md |
| `player_name` | String | confirmed | EBOOT 1.0 decoder 0x3ad5e8; DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md |
| `score` | U32 | confirmed | EBOOT 1.0 decoder 0x3ad5e8; DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md |

- `player_name`: The only text of the row. The game looks a principal up only for the player's card (0x22da98).
- `score`: Unsigned. 0 and 0xFFFFFFFF are shown blank (0x130e25c).

### SubSessionChange

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `unknown_04` | U32 | unknown | decoder 0x14b1a88 |
| `unknown_08` | U32 | unknown | decoder 0x14b1a88 |
| `unknown_0c` | Bool | unknown | decoder 0x14b1a88 |
| `unknown_0d` | Bool | unknown | decoder 0x14b1a88 |

### SubmittedPart

In a `value` the client sets only `int32` and the tag: `int64` and `double_bits` are
leftover stack bytes.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `part` | U8 | confirmed | built by 0x13cdc38; capture 20260823-074312-rdv |
| `value` | StatValue | confirmed | built by 0x13cdc38; capture 20260823-074312-rdv |
| `write_policy` | U8 | hypothesis | 2 at 0x23caa0, 0 at 0x266310; mp 01.05 0x2733bc |

- `write_policy`: 2, or 0 for experience (0x266310) and for the matches of a week in version 1.05 (0x2733bc). Believed: replace the total, or add to it.

### SubmittedStatistic

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `statistic` | U32 | confirmed | built by 0x13cdc38; capture 20260823-074312-rdv |
| `parts` | list of SubmittedPart | confirmed | built by 0x13cdc38; capture 20260823-074312-rdv |

### TrackingInformation

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `ipn` | U32 | confirmed | encoder 0x13dbf3c, decoder 0x13dbfd8; DDL, docs/ddl/mp_scimitar_fin.ddl.md |
| `user_id` | String | confirmed | encoder 0x13dbf3c, decoder 0x13dbfd8; DDL, docs/ddl/mp_scimitar_fin.ddl.md |
| `machine_id` | String | confirmed | encoder 0x13dbf3c, decoder 0x13dbfd8; DDL, docs/ddl/mp_scimitar_fin.ddl.md |
| `visitor_id` | String | confirmed | encoder 0x13dbf3c, decoder 0x13dbfd8; DDL, docs/ddl/mp_scimitar_fin.ddl.md |
| `uts_version` | String | confirmed | encoder 0x13dbf3c, decoder 0x13dbfd8; DDL, docs/ddl/mp_scimitar_fin.ddl.md |

### UbiAccount

Decoded at 0x13eb1fc.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `account_id` | String | hypothesis | 0x13eb24c |
| `username` | String | confirmed | 0x13eb264; Go server, ubiaccount.go: a registration sent it as typed |
| `password` | String | confirmed | 0x13eb27c; Go server, ubiaccount.go: a registration sent it as typed |
| `status` | UbiAccountStatus | hypothesis | 0x13eb290, decoder 0x13ead10 |
| `email` | String | confirmed | 0x13eb2a0; Go server, ubiaccount.go: a registration sent it as typed |
| `date_of_birth` | DateTime | hypothesis | 0x13eb2bc |
| `gender` | U32 | hypothesis | 0x13eb2f4 |
| `country_code` | String | confirmed | 0x13eb308; two logged CreateAccount bodies |
| `opt_in` | Bool | confirmed | 0x13eb31c; docs/accounts.md: a box on the registration screen |
| `third_party_opt_in` | Bool | confirmed | 0x13eb330; docs/accounts.md: a box on the registration screen |
| `first_name` | String | hypothesis | 0x13eb344 |
| `last_name` | String | hypothesis | 0x13eb35c |
| `preferred_language` | String | hypothesis | 0x13eb36c |
| `external_accounts` | list of ExternalAccount | hypothesis | 0x13eb3d4 |

- `country_code`: Two letters. The console's form has no field for it, so the player does not type it.

### UbiAccountProblem

One thing wrong with what the player typed. `code` picks the message: 0 or 9 username,
2 password, 3 e-mail, 5 validation, 7 password holds name, 8 name taken, 10 e-mail taken.

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `code` | U32 | confirmed | UPlayBrowser.ppu.elf 1.0 accessor 0x2faf7c, switch 0x13ad48 |
| `description` | String | hypothesis | UPlayBrowser.ppu.elf 1.0 decoder 0x2ff9b4 |

- `description`: Read by nothing; only the destructor touches it.

### UbiAccountStatus

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `basic_status` | U32 | hypothesis | 0x13ead3c |
| `missing_required_information` | Bool | hypothesis | 0x13ead50 |
| `recovering_password` | Bool | hypothesis | 0x13ead68 |
| `pending_deactivation` | Bool | hypothesis | 0x13ead78 |

## Named values

Numbers that some fields hold. Another number is allowed on the wire.

### SessionAttribute

The `id` of a `SessionProperty`. A search never carries the slot counts or `LEVEL_BAND`.

| Value | Name | Notes |
| --- | --- | --- |
| 0 | `QUERY_MODE` | never on a session: the client moves it to the search header (0x13b607c) |
| 3 | `MAX_PUBLIC_SLOTS` |  |
| 4 | `MAX_PRIVATE_SLOTS` | a private session has only these |
| 5 | `CURRENT_PUBLIC_SLOTS` |  |
| 6 | `CURRENT_PRIVATE_SLOTS` |  |
| 7 | `IS_PRIVATE` | 1 when SESSION_TYPE is 2, in captures; the name is a hypothesis |
| 50 | `FREE_PUBLIC_SLOTS` |  |
| 51 | `FREE_PRIVATE_SLOTS` |  |
| 100 | `OPAQUE_CALLER_VALUE` | echo what the client sent |
| 101 | `MAP` | not proven: docs/findings-log.md saw it differ on one map |
| 102 | `LEVEL_BAND` | an index into 0x20d1520, not a level |
| 103 | `LANGUAGE` | the PS3 system language id |
| 104 | `COUNTRY_INDEX` | into the table at 0x21aa12c; 0 is no country |
| 105 | `LEVEL_BAND_MINIMUM` | search only: bounds LEVEL_BAND; 0xffffffff was captured |
| 106 | `LEVEL_BAND_MAXIMUM` | search only: 6 is no upper limit |
| 107 | `CONSTANT_ONE` | always 1, and matched in every search |
| 108 | `GAME_MODE` |  |
| 109 | `MAX_CURRENT_SLOTS` | Search only: the most players that the session may hold. It is the capacity of the mode less the players in the caller's own party (0x14d4f8 to 0x14d51c). |
| 110 | `SESSION_TYPE` | 0 ranked, 1 public, 2 private |
| 111 | `SESSION_FLAGS` | A byte of host flags; bit 0 is unexplained (0x13a3b68). The server must echo what the host last sent; absent, it reads as 0. |
| 112 | `DLC_SELECTION` | The downloadable content that the player chose in the menu (mp 01.05 0x4d179c), 0 for none. 1.0 sends 0. |
| 114 | `NAT_TYPE` | The kind of NAT; what it is for is a hypothesis. Only 1.05 has it. A session had 0, 1 or 2 in the logs, from a byte of its task (mp 01.05 0x15da8c). A search sends 2 if that byte is 2, and 1 if it is 3 (0x15e1b4). |

### ParticipationPolicy

The names are the reference server's: hypotheses. The program has no such enum.

| Value | Name | Notes |
| --- | --- | --- |
| 1 | `OPEN` | what the client's SetDefaults stores (0x13d7774) |
| 2 | `GROUP` |  |
| 3 | `ON_INVITATION` |  |
| 4 | `PASSWORD_PROTECTED` |  |
| 5 | `CAPABILITY_BASED` |  |
| 9 | `NEWS_CHANNEL_DEFAULT` | what NewsChannel::Reset stores (0x13e6e8c) |

### VariantType

Which member of a `StatValue` is live (jump table 0x13cd030).

| Value | Name | Notes |
| --- | --- | --- |
| 0 | `EMPTY` |  |
| 1 | `INT32` |  |
| 2 | `INT64` |  |
| 3 | `DOUBLE` |  |
| 4 | `DOUBLE_TOO` | read as DOUBLE is |
| 5 | `STRING` |  |

### PrivilegeKey

`PlayerProgressionManager::KeyIDs`, 1.0 multiplayer program, 0x2234b08.

| Value | Name | Notes |
| --- | --- | --- |
| 1 | `PLAY_ONLINE` |  |
| 1000 | `LGS01` |  |
| 1001 | `LGS02` |  |
| 1002 | `LGS03` |  |
| 1003 | `LGS04` |  |
| 1004 | `SKIN01` |  |
| 1005 | `SKIN02` |  |
| 1006 | `SKIN03` |  |
| 1007 | `SKIN04` |  |
| 1008 | `UPLAY` |  |

## Calls of other versions

These are not calls of version 1.0.

Protocol 0x76, Virgin: the multiplayer game's report about a session.

Title update 01.05 only, so it is in no 1.0 call set. "mp 01.05" is that update's multiplayer
program; its dispatcher (0x78aec0) takes method 1 alone and returns nothing. No DDL survives:
the names come from acb-docs. The layout rests on logged bodies; no capture holds the call.

### SendInformation (0x76 method 1)

client → server.

Two per public match: an opening report with `end` zero and no outcome, and a closing one
with the same `pid` and `session_id`. Nothing in the game reads any of it back.

The game makes them in 0x271030, and only for sessions whose menu says "Everyone" (0x102cd0).
So ranked and private matches should send none, which is inferred. While a report waits for
its reply, the next one is skipped (0x271074).

| Field | Type | Meaning | Evidence |
| --- | --- | --- | --- |
| `pid` | U32 | confirmed | logged bodies of 01.05, Go server, virgin_bodies.hex |
| `session_id` | U64 | hypothesis | logged bodies of 01.05, Go server, virgin_bodies.hex |
| `begin` | DateTime | confirmed | logged bodies of 01.05, Go server, virgin_bodies.hex |
| `end` | DateTime | confirmed | logged bodies of 01.05, Go server, virgin_bodies.hex |
| `host` | Bool | confirmed | logged bodies of 01.05, Go server, virgin_bodies.hex |
| `has_quit` | Bool | confirmed | logged bodies of 01.05, Go server, virgin_bodies.hex; mp 01.05 0x2710f4 |
| `unique_player_max` | I32 | confirmed | logged bodies of 01.05, Go server, virgin_bodies.hex; counter mp 01.05 0xace864 |
| `game_mode` | I8 | confirmed | logged bodies of 01.05, Go server, virgin_bodies.hex; mp 01.05 0x107264 |
| `platform` | I8 | unknown | logged bodies of 01.05, Go server, virgin_bodies.hex; literal 0 at mp 01.05 0x271124 |
| `score` | I32 | hypothesis | logged bodies of 01.05, Go server, virgin_bodies.hex |
| `kill_number` | I32 | hypothesis | logged bodies of 01.05, Go server, virgin_bodies.hex |

- `pid`: The caller's own principal.
- `session_id`: Small numbers, the same from both consoles of a match; reused after a server restart.
- `has_quit`: The session ended before this console came to the final scores.
- `unique_player_max`: How many players were added to the scoreboard, so who comes back may count twice. 0 with `has_quit`, as the scoreboard is empty then.
- `game_mode`: The number of the mode, as in session attribute 0x6C: 4 is Wanted. With `has_quit` it is 4 in any mode, probably as the first in the list of modes: the game has left the real one by then.
- `platform`: The program always sends 0.
- `score`: Neither this nor `kill_number` was checked against a figure seen in game.

Reply: `SendInformationReply`

No results.

## Open questions

The rows of `research/calls-1.00.json` that are open. What is not settled about calls that are described is in [open-questions.md](../../research/notes/open-questions.md).

| Program | Protocol | Method | Call | Registered at |
| --- | --- | --- | --- | --- |
| UPlayBrowser.ppu.elf 1.0 | 0x0e GLOBAL_NOTIFICATION_EVENT | - | protocol registered, its calls unknown | 0x2dc274 |
| UPlayBrowser.ppu.elf 1.0 | 0x15 MATCH_MAKING | - | protocol registered, its calls unknown | 0x302a7c |
| UPlayBrowser.ppu.elf 1.0 | 0x19 ACCOUNT_MANAGEMENT | - | protocol registered, its calls unknown | 0x2e3628 |
| UPlayBrowser.ppu.elf 1.0 | 0x24 TRACKING | - | protocol registered, its calls unknown | 0x2f4a5c |
| UPlayBrowser.ppu.elf 1.0 | 0x32 | - | protocol registered, its calls unknown | 0x302a8c |
