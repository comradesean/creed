# Authentication

The client authenticates on one UDP port and then does everything else on another. The two share no
state, which shapes the whole design.

## The sequence

```
port 21030   SYN, CONNECT (no payload)
             Authentication.Login          on both virtual ports
             Authentication.RequestTicket
port 21031   SYN, CONNECT (with challenge)
             Secure.RegisterEx
             ... every other service
```

The player connection logs in with the player's own name. The telemetry connection, virtual port 14,
logs in as `Tracking`. Both use method 1, `Login`.

Note that the PC reference reserves `Login` for telemetry and has real players use `LoginEx`. The
PS3 build does not follow that, at least not for the first call. Implement both.

## Key derivation

Quazal derives a principal's key from a **placeholder password**, never from a real credential, so
the key depends only on the principal identifier:

```
key = MD5 applied (65000 + pid % 1024) times to the password bytes
```

The first application hashes the password itself; each subsequent one hashes the previous digest.

| Password | Used by |
|---|---|
| `PS3NPDummyPwd` | PlayStation 3 |
| `UbiDummyPwd` | PC |
| `JaDe!` | the `Tracking` pseudo-user |

All three literals are present in the PS3 binaries. `Tracking` / `JaDe!` is byte-identical to the PC
build, confirming a shared lineage.

Note that principals 1024 apart share an iteration count, so the count is not the only thing
distinguishing their keys.

## Ticket format

```
plaintext = session key (16 bytes)
          || u32 target server principal
          || u32 body length || body
sealed    = RC4(derived key, plaintext)
ticket    = sealed || HMAC-MD5(derived key, sealed)
```

The client decrypts the envelope with its own derived key, takes the session key, and forwards the
**body** untouched to the server it is being introduced to.

That body is the important part. Quazal servers in the wild put a captured constant there because the
client never inspects it. **Carry the session key inside it instead.** That is what makes the
handover work: the secure server recovers the session key from the blob the client hands it, rather
than having to have witnessed the login on another port.

Seal the body under a secret only the server knows — authenticated encryption with a principal
identifier and an expiry is sufficient. Clients cannot read it and cannot forge one.

Getting this wrong is easy to diagnose: the CONNECT challenge decrypts to nonsense and the client
disconnects immediately.

## The login response

```
u32     result code, 0x00010001
u32     the caller's principal identifier
buffer  the ticket
                                         -- RVConnectionData, decoded at 0x141d3c4:
string    station URL of the secure server
u32       count of special protocols, zero -- a list of single BYTES, not of words
string    special protocol URL, empty
string  return message, empty
```

Five fields, and the decoder reads exactly three inside `RVConnectionData` before returning, so
there is no fourth hiding in it. The special-protocol list is `list<byte>`: a count followed by one
byte each, which matters only if it is ever non-empty.

The last field was previously described as a server build string the client does not require. It
does require it — it just does not care what is in it. Every path consumes it off the wire, and when
the caller supplies nowhere to put it, `0x1ae783c` still builds a temporary string, reads into it and
destroys it. Nothing in the login job ever dereferences the result. **The field must be present; its
contents are ignored.**

The client reserves 1024 bytes for the ticket buffer before reading it (`0x13f146c`). Ours are far
smaller, so this is headroom rather than a constraint, but it is the one size the client picks in
advance on this path.

The station URL is the entire point of the response — it is how the client discovers the secure
server:

```
prudps:/address=<addr>;port=21031;CID=1;PID=4096;sid=1;stream=3;type=2
```

`RequestTicket(u32 source, u32 target)` returns a result code and a ticket for the target principal,
built the same way.

## Identity

**Nothing is verified, and nothing can be.** There is no way to check a PlayStation Network
signature without Sony's key, and no credential store to check a Ubisoft password against. Login
establishes who the client *claims* to be.

For a private server that is acceptable, but it does mean anyone can log in as anyone.

Principal identifiers must be **stable across reconnects**, or a player's friends list and session
membership break every time they log in. Deriving them from a hash of the name avoids needing
persistence, at the cost of a collision merging two players; a stored mapping is the correct fix.

The PlayStation Network ticket carries a **numeric account identifier** that never changes, unlike
the online name. That is the right key for an account once persistence exists.

## PlayStation Network tickets

The client presents one to `Secure.RegisterEx`. Two formats nest.

The outer wrapper is Quazal's `SonyNPTicket`, little endian:

```
u32  structure size, covering everything after this field
u32  ticket size
u16  buffer length
...  the ticket
```

`ticket size` and `buffer length` are not the same field duplicated: the client's own embedded DDL
tree for `SonyNPTicket` (`Client/SonyNP/SonyNPTicketDDL.cpp`, present in both `EBOOT.elf` and
`mp_scimitar_fin.elf`; `docs/ddl/EBOOT.ddl.md`:826-833, `docs/ddl/mp_scimitar_fin.ddl.md`:577-584)
declares exactly two fields — `uint32 m_uiTicketSize`, then `qBuffer m_oBuffer` — so `ticket size` is
the DDL-declared field and `buffer length` is `qBuffer`'s own wire-length prefix on the bytes that
follow it. The same tree also settles what the client does with the ticket body: `m_oBuffer` is a
plain `qBuffer`, not a further DDL type, so the client has **no reflection-based reader for the TLV
body at all** — it hands the whole ticket to `Secure.RegisterEx` as opaque bytes and never decodes
its own fields. That is a checked negative finding, not an unsearched one: neither binary contains a
comparison against the ticket's section markers (`0x3000`/`0x3002`) or any other per-field parsing of
this ticket. A purpose for an individual body field (serial, issuer, issued-at, region, domain,
service ID) would have to come from Sony's own NP ticket documentation, outside this project's
sources, or from a live capture correlating a field's value with an observed server-side effect —
not from further reading of this game's binary, which structurally cannot answer the question.

The ticket is Sony's format, **big endian**:

```
u32  version, 0x21010000 for the 2.1 format this title uses
u32  body length
...  tag-length-value entries
```

Each entry is a 16-bit type, a 16-bit length, then data. Types `0x3000` and `0x3002` are sections
containing further entries; the rest are leaves.

| Type | Meaning |
|---|---|
| 0x0000 | empty |
| 0x0001 | 32-bit value |
| 0x0002 | 64-bit value |
| 0x0004 | string, NUL padded |
| 0x0007 | timestamp, milliseconds |
| 0x0008 | binary |

The body section's entries are **positional**, so their order is the specification:

```
0  serial            5  online identifier, the visible name
1  issuer            6  region, for example "br"
2  issued at         7  domain, for example "un"
3  expires at        8  service identifier, UP0001-BLUS30537_00
4  account identifier 9 status, zero when healthy
```

The footer section holds the issuer name and the signature. Validity is a fifteen minute window.

**The signature cannot be verified and proves nothing.** Under RPCS3 the issuer is `RPCN` rather than
Sony, and anyone can mint one of those. Decode the ticket for its identity, not for assurance.
