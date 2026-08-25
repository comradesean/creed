# This is a generated file! Please edit source .ksy file and use kaitai-struct-compiler to rebuild
# type: ignore

import kaitaistruct
from kaitaistruct import KaitaiStruct, KaitaiStream, BytesIO
from enum import IntEnum


if getattr(kaitaistruct, 'API_VERSION', (0, 9)) < (0, 11):
    raise Exception("Incompatible Kaitai Struct Python API: 0.11 or later is required, but you have %s" % (kaitaistruct.__version__))

class QuazalTypes(KaitaiStruct):
    """The primitives every RMC message is built from. Imported by the per-service
    descriptions rather than parsed on its own.
    
    All little endian, including on the PlayStation 3. Strings are single-byte
    characters, effectively Latin-1 rather than UTF-8.
    """

    class ParticipationPolicy(IntEnum):
        open = 1
        group = 2
        on_invitation = 3
        password_protected = 4
        capability_based = 5
        news_channel_default = 9

    class SessionAttribute(IntEnum):
        query_mode = 0
        max_public_slots = 3
        max_private_slots = 4
        current_public_slots = 5
        current_private_slots = 6
        free_public_slots = 50
        free_private_slots = 51
        opaque_caller_value = 100
        map = 101
        level_band = 102
        language = 103
        country_index = 104
        level_band_minimum = 105
        level_band_maximum = 106
        constant_one = 107
        game_mode = 108
        required_free_slots = 109
        session_type = 110
        session_flags = 111
        opaque_caller_value_2 = 112
    def __init__(self, _io, _parent=None, _root=None):
        super(QuazalTypes, self).__init__(_io)
        self._parent = _parent
        self._root = _root or self
        self._read()

    def _read(self):
        pass


    def _fetch_instances(self):
        pass

    class AnyData(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(QuazalTypes.AnyData, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.class_name = QuazalTypes.Qstring(self._io, self, self._root)
            self.contents = QuazalTypes.Buffer(self._io, self, self._root)


        def _fetch_instances(self):
            pass
            self.class_name._fetch_instances()
            self.contents._fetch_instances()


    class Buffer(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(QuazalTypes.Buffer, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.len_data = self._io.read_u4le()
            self.data = self._io.read_bytes(self.len_data)


        def _fetch_instances(self):
            pass


    class Datetime(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(QuazalTypes.Datetime, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.packed = self._io.read_u8le()


        def _fetch_instances(self):
            pass

        @property
        def day(self):
            if hasattr(self, '_m_day'):
                return self._m_day

            self._m_day = self.packed >> 17 & 31
            return getattr(self, '_m_day', None)

        @property
        def hour(self):
            if hasattr(self, '_m_hour'):
                return self._m_hour

            self._m_hour = self.packed >> 12 & 31
            return getattr(self, '_m_hour', None)

        @property
        def minute(self):
            if hasattr(self, '_m_minute'):
                return self._m_minute

            self._m_minute = self.packed >> 6 & 63
            return getattr(self, '_m_minute', None)

        @property
        def month(self):
            if hasattr(self, '_m_month'):
                return self._m_month

            self._m_month = self.packed >> 22 & 15
            return getattr(self, '_m_month', None)

        @property
        def second(self):
            if hasattr(self, '_m_second'):
                return self._m_second

            self._m_second = self.packed & 63
            return getattr(self, '_m_second', None)

        @property
        def year(self):
            if hasattr(self, '_m_year'):
                return self._m_year

            self._m_year = self.packed >> 26
            return getattr(self, '_m_year', None)


    class Gathering(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(QuazalTypes.Gathering, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.id = self._io.read_u4le()
            self.owner_principal = self._io.read_u4le()
            self.host_principal = self._io.read_u4le()
            self.min_participants = self._io.read_u2le()
            self.max_participants = self._io.read_u2le()
            self.participation_policy = KaitaiStream.resolve_enum(QuazalTypes.ParticipationPolicy, self._io.read_u4le())
            self.unknown_policy_argument = self._io.read_u4le()
            self.unknown_flags = self._io.read_u4le()
            self.unknown_state = self._io.read_u4le()
            self.description = QuazalTypes.Qstring(self._io, self, self._root)


        def _fetch_instances(self):
            pass
            self.description._fetch_instances()


    class Qbuffer(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(QuazalTypes.Qbuffer, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.len_data = self._io.read_u2le()
            self.data = self._io.read_bytes(self.len_data)


        def _fetch_instances(self):
            pass


    class Qstring(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(QuazalTypes.Qstring, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.len_value = self._io.read_u2le()
            self.value = (self._io.read_bytes(self.len_value - 1)).decode(u"ISO-8859-1")
            self.terminator = self._io.read_bytes(1)
            if not self.terminator == b"\x00":
                raise kaitaistruct.ValidationNotEqualError(b"\x00", self.terminator, self._io, u"/types/qstring/seq/2")


        def _fetch_instances(self):
            pass


    class SessionKey(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(QuazalTypes.SessionKey, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.type_id = self._io.read_u4le()
            self.session_id = self._io.read_u4le()


        def _fetch_instances(self):
            pass


    class SessionProperty(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(QuazalTypes.SessionProperty, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.id = KaitaiStream.resolve_enum(QuazalTypes.SessionAttribute, self._io.read_u4le())
            self.value = self._io.read_u4le()


        def _fetch_instances(self):
            pass


    class StationUrl(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(QuazalTypes.StationUrl, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.url = QuazalTypes.Qstring(self._io, self, self._root)


        def _fetch_instances(self):
            pass
            self.url._fetch_instances()


    class StationUrlList(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(QuazalTypes.StationUrlList, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.num_entries = self._io.read_u4le()
            self.entries = []
            for i in range(self.num_entries):
                self.entries.append(QuazalTypes.StationUrl(self._io, self, self._root))



        def _fetch_instances(self):
            pass
            for i in range(len(self.entries)):
                pass
                self.entries[i]._fetch_instances()



    class StringList(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(QuazalTypes.StringList, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.num_entries = self._io.read_u4le()
            self.entries = []
            for i in range(self.num_entries):
                self.entries.append(QuazalTypes.Qstring(self._io, self, self._root))



        def _fetch_instances(self):
            pass
            for i in range(len(self.entries)):
                pass
                self.entries[i]._fetch_instances()



    class U4List(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(QuazalTypes.U4List, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.num_entries = self._io.read_u4le()
            self.entries = []
            for i in range(self.num_entries):
                self.entries.append(self._io.read_u4le())



        def _fetch_instances(self):
            pass
            for i in range(len(self.entries)):
                pass




