# This is a generated file! Please edit source .ksy file and use kaitai-struct-compiler to rebuild
# type: ignore

import kaitaistruct
from kaitaistruct import KaitaiStruct, KaitaiStream, BytesIO
from enum import IntEnum


if getattr(kaitaistruct, 'API_VERSION', (0, 9)) < (0, 11):
    raise Exception("Incompatible Kaitai Struct Python API: 0.11 or later is required, but you have %s" % (kaitaistruct.__version__))

class Npticket(KaitaiStruct):
    """The ticket the PS3 client presents when it registers with the secure server,
    as the argument to Secure.RegisterEx.
    
    Two formats are nested. The outer wrapper is Quazal's SonyNPTicket structure
    and is little endian; the ticket inside is Sony's and is big endian.
    
    The ticket carries the player's real network identity, which is more
    trustworthy than the account name sent at login, though under RPCS3 it is
    issued by RPCN rather than by Sony and so proves nothing: anyone can mint one.
    
    .. seealso::
       The body section's entries are positional rather than tagged, so their order
       is the specification:
       
         0  binary     serial
         1  uint32     issuer identifier
         2  timestamp  issued at, milliseconds since the epoch
         3  timestamp  expires at, typically fifteen minutes later
         4  uint64     numeric account identifier; unlike the online ID this never
                       changes, so it is the right key for an account
         5  string     online ID, the visible player name
         6  binary     region, for example "br"
         7  string     domain, for example "un"
         8  binary     service ID, for example "UP0001-BLUS30537_00"
         9  uint32     status; zero for a healthy account
       
       The footer section holds the issuer name, "np" on a retail console and "RPCN"
       under RPCS3, followed by the signature.
       
       Strings are fixed width and padded with NULs, so the padding must be trimmed.
       
       None of these ten positional body fields (serial, issuer, issued-at, region,
       domain, service ID) has a consumer in the client's own code, and that is now
       a checked negative finding rather than an unsearched one: the client's DDL
       tree for SonyNPTicket (Client/SonyNP/SonyNPTicketDDL.cpp, both EBOOT.elf and
       mp_scimitar_fin.elf) declares the whole ticket as a plain qBuffer -- opaque
       bytes, no nested DDL type -- so the client has no reflection-based reader for
       this TLV body at all, and a string search of both binaries for the ticket's
       section markers (0x3000/0x3002) or any per-field parsing turns up nothing.
       The ticket is Sony's own format, produced by the PS3 system software before
       the game ever sees it and forwarded verbatim; the game does not decode it,
       which is exactly what the DDL tree says. A field-by-field purpose for the
       body would have to come from Sony's NP ticket documentation (outside this
       project's sources) or a live capture that correlates a field's value with an
       observed server-side effect -- not from more reading of this game's binary.
       
       RPCN (RPCS3's own PSN emulation server, github.com/RipleyTom/rpcn) is exactly
       that outside source for the format itself: it has to mint real SceNpTicket
       bytes for any PS3/PS4/Vita title to log in at all, so its ticket issuer at
       src/server/client/ticket.rs builds these same ten positional fields, in this
       same order, tagged with this same field_type enum (its TicketData::id()
       mapping at ticket.rs:21-29 matches 0/1/2/4/7/8 and the 0x3000/0x3002 section
       markers above exactly), and stamps the same version tag, 0x21010000
       (ticket.rs:159) -- independent confirmation this is the 2.1 shape this title
       uses, not a different Sony ticket version. Commit
       f45612b43cc53081d79ded169f53c272b8ac976e ("RPCN 1.3", 2024-07-31):
       https://github.com/RipleyTom/rpcn/blob/f45612b43cc53081d79ded169f53c272b8ac976e/src/server/client/ticket.rs
       
       This is Sony's ticket format reimplemented from outside this game, not this
       game's own binary or a capture of it, so per this project's convention for
       evidence inferred from another source (docs/README.md "Conventions") it caps
       these fields at "believed to be understood," not "fully understood," even
       where RPCN's source is completely explicit. Field by field, against the ten
       above:
       
         0  serial: RPCN fills this with an incrementing per-ticket counter,
            formatted as a decimal string and padded to 0x14 bytes
            (ticket.rs:119-122). Its own comment says it used to hardcode
            0x33333333 here "but some games actually check this value (Tony Hawk:
            SHRED)" (ticket.rs:124-125) -- confirmation that a real client can and
            does check this field, though nothing shows this title's client is one
            of them; the DDL finding above still holds for this game specifically.
         1  issuer identifier: this refutes the "np vs RPCN issuer name" guess this
            file previously carried for this field. RPCN's source shows it is a
            numeric network-environment selector (u32): 0x100 "is supposed to be
            the release network," with 8 and 1 believed to be the test and dev
            networks (ticket.rs:124-126). The np/RPCN distinction lives in the
            footer's issuer-name entry, a different field entirely -- see below.
         2  issued at: confirmed as an issuance timestamp. RPCN computes it as the
            current time minus 60000ms (ticket.rs:127), with no comment explaining
            the offset.
         6  region: RPCN hardcodes this to the literal bytes "br" (ticket.rs:143;
            its own comment reads "region (yes you're going to brazil)") --
            confirmation both of the field's role and of the example value this
            file already carried, though RPCN's own value is an arbitrary
            placeholder, not a real per-account geographic lookup.
         7  domain: RPCN hardcodes this to "un" (ticket.rs:144) with no comment
            beyond the field name "domain" -- the same non-explanation this file
            already had. This corroborates the shape and the example value but
            adds no semantic content, so it stays unresolved.
         8  service ID: RPCN takes a per-title service ID string as a constructor
            argument and right-pads it to 0x18 bytes (ticket.rs:133-134,145),
            confirming the field carries exactly the kind of value this title's own
            example already showed ("UP0001-BLUS30537_00") -- a title/service
            scoping string supplied by the caller, not something fixed by the
            ticket format itself.
       
       Fields 3, 4, 5 and 9 (expires at, account identifier, online ID, status)
       were already fully understood from this title's own evidence; RPCN's
       issuer matches all four exactly (a fifteen-minute window at ticket.rs:128;
       the raw account id and online-ID string at ticket.rs:141-142; status always
       zero at ticket.rs:146) without changing their tier or adding anything new.
       
       RPCN's issuer also appends an optional binary "cookie" field after status
       when the caller supplies one, then always two empty (0x0000) trailer fields
       (ticket.rs:149-154), before the footer. Nothing suggests this title's client
       ever supplies a cookie, but a captured ticket with more than ten body fields
       would be this, not a parsing error.
       
       The footer is corroborated in more detail than before: without a signing
       key configured, RPCN's issuer sends four zero bytes where the issuer name
       goes and 56 zero bytes for the signature (ticket.rs:78-79); only when a
       signing key is configured does it write the literal ASCII "RPCN"
       (ticket.rs:114) this file's footer note already described.
    """

    class FieldType(IntEnum):
        empty = 0
        uint32 = 1
        uint64 = 2
        string = 4
        timestamp = 7
        binary = 8
        section_body = 12288
        section_footer = 12290
    def __init__(self, _io, _parent=None, _root=None):
        super(Npticket, self).__init__(_io)
        self._parent = _parent
        self._root = _root or self
        self._read()

    def _read(self):
        self.len_structure = self._io.read_u4le()
        self.len_ticket = self._io.read_u4le()
        self.len_buffer = self._io.read_u2le()
        self._raw_ticket = self._io.read_bytes(self.len_buffer)
        _io__raw_ticket = KaitaiStream(BytesIO(self._raw_ticket))
        self.ticket = Npticket.TicketBody(_io__raw_ticket, self, self._root)


    def _fetch_instances(self):
        pass
        self.ticket._fetch_instances()

    class Field(KaitaiStruct):
        """A tag-length-value entry. Sections nest further entries; everything else
        is a leaf whose interpretation follows from its type.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(Npticket.Field, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.field_type = KaitaiStream.resolve_enum(Npticket.FieldType, self._io.read_u2le())
            self.len_data = self._io.read_u2le()
            _on = self.is_section
            if _on == True:
                pass
                self._raw_data = self._io.read_bytes(self.len_data)
                _io__raw_data = KaitaiStream(BytesIO(self._raw_data))
                self.data = Npticket.Section(_io__raw_data, self, self._root)
            else:
                pass
                self.data = self._io.read_bytes(self.len_data)


        def _fetch_instances(self):
            pass
            _on = self.is_section
            if _on == True:
                pass
                self.data._fetch_instances()
            else:
                pass

        @property
        def is_section(self):
            if hasattr(self, '_m_is_section'):
                return self._m_is_section

            self._m_is_section =  ((self.field_type == Npticket.FieldType.section_body) or (self.field_type == Npticket.FieldType.section_footer)) 
            return getattr(self, '_m_is_section', None)


    class Section(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(Npticket.Section, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.fields = []
            i = 0
            while not self._io.is_eof():
                self.fields.append(Npticket.Field(self._io, self, self._root))
                i += 1



        def _fetch_instances(self):
            pass
            for i in range(len(self.fields)):
                pass
                self.fields[i]._fetch_instances()



    class TicketBody(KaitaiStruct):
        """Sony's format is big endian, unlike the Quazal wrapper around it."""
        def __init__(self, _io, _parent=None, _root=None):
            super(Npticket.TicketBody, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.version = self._io.read_u4be()
            self.len_body = self._io.read_u4be()
            self.sections = []
            i = 0
            while not self._io.is_eof():
                self.sections.append(Npticket.Field(self._io, self, self._root))
                i += 1



        def _fetch_instances(self):
            pass
            for i in range(len(self.sections)):
                pass
                self.sections[i]._fetch_instances()




