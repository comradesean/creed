# This is a generated file! Please edit source .ksy file and use kaitai-struct-compiler to rebuild
# type: ignore

import kaitaistruct
from kaitaistruct import KaitaiStruct, KaitaiStream, BytesIO
from enum import IntEnum


if getattr(kaitaistruct, 'API_VERSION', (0, 9)) < (0, 11):
    raise Exception("Incompatible Kaitai Struct Python API: 0.11 or later is required, but you have %s" % (kaitaistruct.__version__))

class PrudpPacket(KaitaiStruct):
    """PRUDP is Quazal's reliable datagram layer. It carries RMC calls between the
    game and the server on UDP ports 21030 (authentication) and 21031 (secure
    Rendez-Vous services).
    
    Everything is little endian, including on the PlayStation 3, which is a
    big-endian machine. This is confirmed rather than assumed: the client sends a
    Quazal string length of 0x000c ahead of an eleven-character name plus its
    terminator, which only reads correctly little endian.
    
    Several packets may be laid end to end in a single UDP datagram.
    
    .. seealso::
       Verified against captures of the retail PS3 client (BLUS30537) under RPCS3.
    """

    class PacketType(IntEnum):
        syn = 0
        connect = 1
        data = 2
        disconnect = 3
        ping = 4
        user = 5
        route = 6
        raw = 7

    class StreamType(IntEnum):
        unused = 0
        do = 1
        rv = 2
        rv_sec = 3
        sbmgmt = 4
        nat = 5
        session_discovery = 6
        nat_echo = 7
        routing = 8
    def __init__(self, _io, _parent=None, _root=None):
        super(PrudpPacket, self).__init__(_io)
        self._parent = _parent
        self._root = _root or self
        self._read()

    def _read(self):
        self.source_vport = PrudpPacket.Vport(self._io, self, self._root)
        self.dest_vport = PrudpPacket.Vport(self._io, self, self._root)
        self.type_and_flags = self._io.read_u1()
        self.connection_session_id = self._io.read_u1()
        self.signature = self._io.read_u4le()
        self.sequence_id = self._io.read_u2le()
        if  ((self.packet_type == PrudpPacket.PacketType.syn) or (self.packet_type == PrudpPacket.PacketType.connect)) :
            pass
            self.connection_signature = self._io.read_u4le()

        if self.packet_type == PrudpPacket.PacketType.data:
            pass
            self.part_number = self._io.read_u1()

        if self.has_size:
            pass
            self.payload_size = self._io.read_u2le()

        self.payload = self._io.read_bytes((self.payload_size if self.has_size else (self._io.size() - self._io.pos()) - 1))
        self.checksum = self._io.read_u1()


    def _fetch_instances(self):
        pass
        self.source_vport._fetch_instances()
        self.dest_vport._fetch_instances()
        if  ((self.packet_type == PrudpPacket.PacketType.syn) or (self.packet_type == PrudpPacket.PacketType.connect)) :
            pass

        if self.packet_type == PrudpPacket.PacketType.data:
            pass

        if self.has_size:
            pass


    class ConnectChallenge(KaitaiStruct):
        """What the CONNECT ciphertext decrypts to. The server proves it holds the
        session key by replying with the challenge plus one.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(PrudpPacket.ConnectChallenge, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.principal = self._io.read_u4le()
            self.connection_id = self._io.read_u4le()
            self.challenge = self._io.read_u4le()


        def _fetch_instances(self):
            pass


    class ConnectPayload(KaitaiStruct):
        """The body of a CONNECT packet on the secure stream, after decryption.
        
        The ticket body is the opaque blob the client received inside its Kerberos
        ticket and forwards without inspecting. It is meant for the server being
        connected to, which is how a session key reaches the secure port from the
        authentication port without the two sharing any state.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(PrudpPacket.ConnectPayload, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.len_ticket_body = self._io.read_u4le()
            self.ticket_body = self._io.read_bytes(self.len_ticket_body)
            self.len_sealed = self._io.read_u4le()
            self.ciphertext = self._io.read_bytes(self.len_sealed - 16)
            self.hmac = self._io.read_bytes(16)


        def _fetch_instances(self):
            pass


    class PayloadLayout(KaitaiStruct):
        """The shape of a payload once decrypted. This type is not reachable by
        parsing, because recovering the bytes requires RC4 with the title key
        "CD&ML", which Kaitai cannot perform. It is here to document the framing.
        
        The leading byte is a compression count: zero means the remainder is
        stored verbatim, and any other value means the remainder is a single zlib
        stream.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(PrudpPacket.PayloadLayout, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.compression_count = self._io.read_u1()
            self.body = self._io.read_bytes_full()


        def _fetch_instances(self):
            pass


    class Vport(KaitaiStruct):
        """A virtual port: a stream type in the high nibble and a port number in the
        low nibble. Port 15 is the player connection and port 14 is telemetry;
        they are independent connections over the same socket.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(PrudpPacket.Vport, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.raw = self._io.read_u1()


        def _fetch_instances(self):
            pass

        @property
        def port(self):
            if hasattr(self, '_m_port'):
                return self._m_port

            self._m_port = self.raw & 15
            return getattr(self, '_m_port', None)

        @property
        def stream(self):
            if hasattr(self, '_m_stream'):
                return self._m_stream

            self._m_stream = KaitaiStream.resolve_enum(PrudpPacket.StreamType, self.raw >> 4)
            return getattr(self, '_m_stream', None)


    @property
    def flag_ack(self):
        if hasattr(self, '_m_flag_ack'):
            return self._m_flag_ack

        self._m_flag_ack = self.flags & 1 != 0
        return getattr(self, '_m_flag_ack', None)

    @property
    def flag_need_ack(self):
        if hasattr(self, '_m_flag_need_ack'):
            return self._m_flag_need_ack

        self._m_flag_need_ack = self.flags & 4 != 0
        return getattr(self, '_m_flag_need_ack', None)

    @property
    def flag_reliable(self):
        if hasattr(self, '_m_flag_reliable'):
            return self._m_flag_reliable

        self._m_flag_reliable = self.flags & 2 != 0
        return getattr(self, '_m_flag_reliable', None)

    @property
    def flag_v(self):
        if hasattr(self, '_m_flag_v'):
            return self._m_flag_v

        self._m_flag_v = self.flags & 16 != 0
        return getattr(self, '_m_flag_v', None)

    @property
    def flags(self):
        if hasattr(self, '_m_flags'):
            return self._m_flags

        self._m_flags = self.type_and_flags >> 3
        return getattr(self, '_m_flags', None)

    @property
    def has_size(self):
        if hasattr(self, '_m_has_size'):
            return self._m_has_size

        self._m_has_size = self.flags & 8 != 0
        return getattr(self, '_m_has_size', None)

    @property
    def is_encrypted(self):
        """Only the secure stream is RC4 encrypted."""
        if hasattr(self, '_m_is_encrypted'):
            return self._m_is_encrypted

        self._m_is_encrypted = self.source_vport.stream == PrudpPacket.StreamType.rv_sec
        return getattr(self, '_m_is_encrypted', None)

    @property
    def packet_type(self):
        if hasattr(self, '_m_packet_type'):
            return self._m_packet_type

        self._m_packet_type = KaitaiStream.resolve_enum(PrudpPacket.PacketType, self.type_and_flags & 7)
        return getattr(self, '_m_packet_type', None)


