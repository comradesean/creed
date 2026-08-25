# This is a generated file! Please edit source .ksy file and use kaitai-struct-compiler to rebuild
# type: ignore

import kaitaistruct
from kaitaistruct import KaitaiStruct, KaitaiStream, BytesIO
from enum import IntEnum


if getattr(kaitaistruct, 'API_VERSION', (0, 9)) < (0, 11):
    raise Exception("Incompatible Kaitai Struct Python API: 0.11 or later is required, but you have %s" % (kaitaistruct.__version__))

class RmcMessage(KaitaiStruct):
    """RMC is Quazal's remote method call layer. One message sits inside the
    decrypted payload of a PRUDP DATA packet, or spans several of them when it is
    longer than 963 bytes.
    
    The call ID lets the client match a response to the request that produced it.
    A response repeats the method ID with bit 15 set, which is what distinguishes
    a method's response from its request.
    """

    class Protocol(IntEnum):
        remote_log_device = 1
        nat_traversal_relay = 3
        authentication = 10
        secure = 11
        global_notification_event = 14
        health = 18
        monitoring = 19
        friends = 20
        match_making = 21
        messaging = 23
        persistent_store = 24
        account_management = 25
        message_delivery = 27
        ubi_account_management = 29
        news = 31
        news_admin = 32
        ubi_news = 33
        privileges = 35
        tracking = 36
        localization = 39
        localization_admin = 40
        game_session = 42
        game_session_admin = 43
        match_making_ext = 50
        sony_np = 83
        single_player_stats = 101
        hermes_player_stats = 108
        rich_presence = 109
        clans = 110
        tracking_ext = 111
        meta_session = 112
        game_info = 113
        contacts_extensions = 114
        hermes_achievements = 116
        social_networks = 117
        virgin = 118
        ac2_rome_leaderboard = 119
        uplay_win = 120
        acb_proxy_game_profile = 121
        shop_renting = 122

    class ResultCode(IntEnum):
        core_success = 65537
        core_access_denied = 2147549193
        rendezvous_not_authenticated = 2147680355
        rendezvous_invalid_username = 2147680356
        rendezvous_invalid_password = 2147680357
        ubi_account_not_found = 2148073476
        game_session_invalid_session_key = 2148663299
        game_session_no_public_slot_left = 2148663302
        game_session_no_private_slot_left = 2148663303
        game_session_not_a_participant = 2148663306
    def __init__(self, _io, _parent=None, _root=None):
        super(RmcMessage, self).__init__(_io)
        self._parent = _parent
        self._root = _root or self
        self._read()

    def _read(self):
        self.len_body = self._io.read_u4le()
        self._raw_body = self._io.read_bytes(self.len_body)
        _io__raw_body = KaitaiStream(BytesIO(self._raw_body))
        self.body = RmcMessage.MessageBody(_io__raw_body, self, self._root)


    def _fetch_instances(self):
        pass
        self.body._fetch_instances()

    class MessageBody(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcMessage.MessageBody, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.protocol_byte = self._io.read_u1()
            if self.is_extended:
                pass
                self.protocol_extended = self._io.read_u2le()

            if self.is_request:
                pass
                self.request = RmcMessage.RequestHeader(self._io, self, self._root)

            if (not (self.is_request)):
                pass
                self.response = RmcMessage.ResponseHeader(self._io, self, self._root)

            self.parameters = self._io.read_bytes_full()


        def _fetch_instances(self):
            pass
            if self.is_extended:
                pass

            if self.is_request:
                pass
                self.request._fetch_instances()

            if (not (self.is_request)):
                pass
                self.response._fetch_instances()


        @property
        def is_extended(self):
            if hasattr(self, '_m_is_extended'):
                return self._m_is_extended

            self._m_is_extended = self.protocol_byte & 127 == 127
            return getattr(self, '_m_is_extended', None)

        @property
        def is_request(self):
            if hasattr(self, '_m_is_request'):
                return self._m_is_request

            self._m_is_request = self.protocol_byte & 128 != 0
            return getattr(self, '_m_is_request', None)

        @property
        def protocol(self):
            if hasattr(self, '_m_protocol'):
                return self._m_protocol

            self._m_protocol = KaitaiStream.resolve_enum(RmcMessage.Protocol, (self.protocol_extended if self.is_extended else self.protocol_byte & 127))
            return getattr(self, '_m_protocol', None)


    class RequestHeader(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcMessage.RequestHeader, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.call_id = self._io.read_u4le()
            self.method_id = self._io.read_u4le()


        def _fetch_instances(self):
            pass


    class ResponseError(KaitaiStruct):
        """A failed response carries no results. The call ID is still required, or
        the client cannot fail the pending call and waits for its timeout.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcMessage.ResponseError, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.error_code = KaitaiStream.resolve_enum(RmcMessage.ResultCode, self._io.read_u4le())
            self.call_id = self._io.read_u4le()


        def _fetch_instances(self):
            pass


    class ResponseHeader(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcMessage.ResponseHeader, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.success = self._io.read_u1()
            if self.success != 0:
                pass
                self.ok = RmcMessage.ResponseOk(self._io, self, self._root)

            if self.success == 0:
                pass
                self.error = RmcMessage.ResponseError(self._io, self, self._root)



        def _fetch_instances(self):
            pass
            if self.success != 0:
                pass
                self.ok._fetch_instances()

            if self.success == 0:
                pass
                self.error._fetch_instances()



    class ResponseOk(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcMessage.ResponseOk, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.call_id = self._io.read_u4le()
            self.method_id_with_flag = self._io.read_u4le()


        def _fetch_instances(self):
            pass

        @property
        def method_id(self):
            """Bit 15 marks this as a response and is not part of the method ID."""
            if hasattr(self, '_m_method_id'):
                return self._m_method_id

            self._m_method_id = self.method_id_with_flag & 32767
            return getattr(self, '_m_method_id', None)



