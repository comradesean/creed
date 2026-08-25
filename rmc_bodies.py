# This is a generated file! Please edit source .ksy file and use kaitai-struct-compiler to rebuild
# type: ignore

import kaitaistruct
from kaitaistruct import KaitaiStruct, KaitaiStream, BytesIO
import quazal_types
from enum import IntEnum


if getattr(kaitaistruct, 'API_VERSION', (0, 9)) < (0, 11):
    raise Exception("Incompatible Kaitai Struct Python API: 0.11 or later is required, but you have %s" % (kaitaistruct.__version__))

class RmcBodies(KaitaiStruct):
    """The argument and result layouts for every call this server answers. These are
    the bodies that follow the RMC header described in rmc_message.ksy; the header
    says which protocol and method, and therefore which type below applies.
    
    Kaitai cannot select among these automatically, because the protocol and
    method live in the enclosing message and a body is only meaningful alongside
    the request that prompted it. Pick the type by hand.
    
    Where a call returns nothing the type is omitted rather than declared empty.
    
    .. seealso::
       Layouts confirmed against captured traffic from the retail PlayStation 3
       client. Field *meanings*, and which fields the client actually reads, are in
       ../docs/field-semantics.md.
    """

    class VariantType(IntEnum):
        empty = 0
        int32 = 1
        int64 = 2
        double = 3
        double_alt = 4
        string = 5
    def __init__(self, _io, _parent=None, _root=None):
        super(RmcBodies, self).__init__(_io)
        self._parent = _parent
        self._root = _root or self
        self._read()

    def _read(self):
        self.placeholder = self._io.read_bytes(0)


    def _fetch_instances(self):
        pass

    class AccountStatus(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.AccountStatus, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.basic = self._io.read_u4le()
            self.missing_required_information = self._io.read_u1()
            self.recovering_password = self._io.read_u1()
            self.pending_deactivation = self._io.read_u1()


        def _fetch_instances(self):
            pass


    class AcplAssassin(KaitaiStruct):
        """One recruit's standing. The id is matched against
        ACFacebookAssassinEntry.Index in the game's own table (0xA04BC4) and an
        id no entry carries is ignored. The xp is a cumulative total, not an
        increment: commit (0x9DD548) gives the recruit xp minus whatever it has
        already applied, through the game's ordinary experience call, so it
        raises the recruit's level in the Brotherhood roster.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.AcplAssassin, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.id = self._io.read_u4le()
            self.xp = self._io.read_u4le()


        def _fetch_instances(self):
            pass


    class AcplSgidRequest(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.AcplSgidRequest, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.sgid = self._io.read_u8le()


        def _fetch_instances(self):
            pass


    class AddParticipantsRequest(KaitaiStruct):
        """The host calls this immediately after creating a session, to place itself
        in it, so it must not also be added during creation.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.AddParticipantsRequest, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.key = quazal_types.QuazalTypes.SessionKey(self._io)
            self.public_participants = quazal_types.QuazalTypes.U4List(self._io)
            self.private_participants = quazal_types.QuazalTypes.U4List(self._io)


        def _fetch_instances(self):
            pass
            self.key._fetch_instances()
            self.public_participants._fetch_instances()
            self.private_participants._fetch_instances()


    class AssassinType(KaitaiStruct):
        """Nine u4s, in this order. Reply ignored."""
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.AssassinType, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.armor = self._io.read_u4le()
            self.id = self._io.read_u4le()
            self.gear = self._io.read_u4le()
            self.gender = self._io.read_u4le()
            self.icon = self._io.read_u4le()
            self.level = self._io.read_u4le()
            self.name = self._io.read_u4le()
            self.weapon = self._io.read_u4le()
            self.xp = self._io.read_u4le()


        def _fetch_instances(self):
            pass


    class ContactSession(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.ContactSession, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.name = quazal_types.QuazalTypes.Qstring(self._io)
            self.principal = self._io.read_u4le()
            self.has_session = self._io.read_u1()
            self.unknown_flag = self._io.read_u1()
            self.session = RmcBodies.SessionSearchResult(self._io, self, self._root)


        def _fetch_instances(self):
            pass
            self.name._fetch_instances()
            self.session._fetch_instances()


    class ContactSessionsRequest(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.ContactSessionsRequest, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.session_type = self._io.read_u4le()
            self.names = quazal_types.QuazalTypes.StringList(self._io)


        def _fetch_instances(self):
            pass
            self.names._fetch_instances()


    class ContactSessionsResponse(KaitaiStruct):
        """Only contacts actually in a session appear, so a reply shorter than the
        request is expected rather than an error.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.ContactSessionsResponse, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.num_entries = self._io.read_u4le()
            self.entries = []
            for i in range(self.num_entries):
                self.entries.append(RmcBodies.ContactSession(self._io, self, self._root))



        def _fetch_instances(self):
            pass
            for i in range(len(self.entries)):
                pass
                self.entries[i]._fetch_instances()



    class CreateSessionRequest(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.CreateSessionRequest, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.type_id = self._io.read_u4le()
            self.num_properties = self._io.read_u4le()
            self.properties = []
            for i in range(self.num_properties):
                self.properties.append(quazal_types.QuazalTypes.SessionProperty(self._io))



        def _fetch_instances(self):
            pass
            for i in range(len(self.properties)):
                pass
                self.properties[i]._fetch_instances()



    class CreateSessionResponse(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.CreateSessionResponse, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.key = quazal_types.QuazalTypes.SessionKey(self._io)


        def _fetch_instances(self):
            pass
            self.key._fetch_instances()


    class GameFile(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.GameFile, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.name = quazal_types.QuazalTypes.Qstring(self._io)
            self.size = self._io.read_u4le()


        def _fetch_instances(self):
            pass
            self.name._fetch_instances()


    class GetAcplAssassinsResponse(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.GetAcplAssassinsResponse, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.num_assassins = self._io.read_u4le()
            self.assassins = []
            for i in range(self.num_assassins):
                self.assassins.append(RmcBodies.AcplAssassin(self._io, self, self._root))



        def _fetch_instances(self):
            pass
            for i in range(len(self.assassins)):
                pass
                self.assassins[i]._fetch_instances()



    class GetAcplCashResponse(KaitaiStruct):
        """Florins earned in Project Legacy, as a lifetime total. Commit (0x9DD230)
        carries the increase over the stored figure and either pays it into the
        purse or banks it in the save's persisted CashFacebook field when no
        character is active.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.GetAcplCashResponse, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.cash = self._io.read_u4le()


        def _fetch_instances(self):
            pass


    class GetAcplCollectionsResponse(KaitaiStruct):
        """Mnemonic sets completed -- and the switch that grants both capes.
        Effectively boolean whatever number is sent: the render at 0xA04868 only
        asks whether it exceeds the stored value and writes the literal 1 when it
        does, after which commit (0x9DD220) calls SetVenetianCape(true) and
        SetMediciCape(true) at 0x9DD638 and 0x9DD644.
        
        Those two setters have exactly one caller each in the whole executable,
        which is that function: this sync is the only thing in the game that can
        set them. The grant is one-shot per save and cannot be undone from the
        server.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.GetAcplCollectionsResponse, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.collections = self._io.read_u4le()


        def _fetch_instances(self):
            pass


    class GetAcplContractsResponse(KaitaiStruct):
        """The same idea over the contract table. A contract is a Brotherhood
        recruit assignment: commit (0x9DD2C0) splits the entry's XP evenly among
        the recruits assigned to it and adds its Reward to the florins.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.GetAcplContractsResponse, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.contracts = self._io.read_u4le()


        def _fetch_instances(self):
            pass


    class GetAcplLandmarksResponse(KaitaiStruct):
        """A bitmask over the game's own landmark table, one bit per entry
        (0xA04CC4 tests 1 << index). A set bit means that landmark was bought in
        Project Legacy; commit (0x9DD284) pays out that entry's own Reward, which
        comes from the shipped game data rather than from the server. This is a
        second and itemised source of florins, independent of get_acpl_cash.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.GetAcplLandmarksResponse, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.landmarks = self._io.read_u4le()


        def _fetch_instances(self):
            pass


    class GetFileListRequest(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.GetFileListRequest, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.min_elements = self._io.read_u4le()
            self.max_elements = self._io.read_u4le()
            self.name = quazal_types.QuazalTypes.Qstring(self._io)


        def _fetch_instances(self):
            pass
            self.name._fetch_instances()


    class GetFileListResponse(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.GetFileListResponse, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.num_files = self._io.read_u4le()
            self.files = []
            for i in range(self.num_files):
                self.files.append(RmcBodies.GameFile(self._io, self, self._root))



        def _fetch_instances(self):
            pass
            for i in range(len(self.files)):
                pass
                self.files[i]._fetch_instances()



    class GetItemRequest(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.GetItemRequest, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.unknown = self._io.read_u4le()
            self.name = quazal_types.QuazalTypes.Qstring(self._io)


        def _fetch_instances(self):
            pass
            self.name._fetch_instances()


    class GetItemResponse(KaitaiStruct):
        """The settings archive; see cxb_archive.ksy."""
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.GetItemResponse, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.contents = quazal_types.QuazalTypes.Buffer(self._io)
            self.success = self._io.read_u1()


        def _fetch_instances(self):
            pass
            self.contents._fetch_instances()


    class GetRewardsRequest(KaitaiStruct):
        """Recorded here as taking no arguments, which was wrong -- that was read
        off an empty capture of method 11 and attributed to the wrong method.
        GetRewards sends a paging window and two strings.
        
        There is no DDL tree for UplayWin in any binary, so the field names below
        are descriptive rather than recovered.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.GetRewardsRequest, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.offset = self._io.read_u4le()
            self.count = self._io.read_u4le()
            self.kind = quazal_types.QuazalTypes.Qstring(self._io)
            self.identifier = quazal_types.QuazalTypes.Qstring(self._io)


        def _fetch_instances(self):
            pass
            self.kind._fetch_instances()
            self.identifier._fetch_instances()


    class GetRewardsResponse(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.GetRewardsResponse, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.num_rewards = self._io.read_u4le()
            self.rewards = []
            for i in range(self.num_rewards):
                self.rewards.append(RmcBodies.UplayReward(self._io, self, self._root))



        def _fetch_instances(self):
            pass
            for i in range(len(self.rewards)):
                pass
                self.rewards[i]._fetch_instances()



    class LeaderboardBoard(KaitaiStruct):
        """The (statistic, part) pair every leaderboard call leads with. It IS the
        board: the statistic is the menu the player is in and the part is the
        column being ranked. Observed across every board of both menus,
        2026-08-24 (docs/leaderboards.md, "The leading pair").
        
        There is no separate board identifier anywhere in these calls -- a
        server ranks whatever it stores under the pair, using the same part
        identifiers ReadPlayerStats speaks.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.LeaderboardBoard, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.statistic = self._io.read_u4le()
            self.part = self._io.read_u4le()


        def _fetch_instances(self):
            pass


    class LeaveSessionRequest(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.LeaveSessionRequest, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.key = quazal_types.QuazalTypes.SessionKey(self._io)


        def _fetch_instances(self):
            pass
            self.key._fetch_instances()


    class LoginExRequest(KaitaiStruct):
        """This build never sends it. Both marshallers exist -- Login at 0x141fd18
        writes method 1, LoginEx at 0x141f8e8 writes method 2 -- and the choice is
        one branch at 0x13fa8a4 on whether a custom-data object is installed. The
        construction path that actually runs stores zero there, so Login always
        wins.
        
        The custom data was documented as UbiAuthenticationLoginCustomData on PC
        and a PlayStation Network ticket on PS3. Both halves are wrong for this
        title: UbiAuthenticationLoginCustomData is dead code with no pointer to
        its class name anywhere in the data segment, surviving only as text in
        the DDL reflection blob, and the network ticket travels on
        Secure.RegisterEx instead.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.LoginExRequest, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.username = quazal_types.QuazalTypes.Qstring(self._io)
            self.custom_data = quazal_types.QuazalTypes.AnyData(self._io)


        def _fetch_instances(self):
            pass
            self.username._fetch_instances()
            self.custom_data._fetch_instances()


    class LoginRequest(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.LoginRequest, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.username = quazal_types.QuazalTypes.Qstring(self._io)


        def _fetch_instances(self):
            pass
            self.username._fetch_instances()


    class LoginResponse(KaitaiStruct):
        """The station URL is the point of this reply: it is how the client
        discovers the secure server it should move to.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.LoginResponse, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.result = self._io.read_u4le()
            self.principal = self._io.read_u4le()
            self.ticket = quazal_types.QuazalTypes.Buffer(self._io)
            self.connection_url = quazal_types.QuazalTypes.Qstring(self._io)
            self.num_special_protocols = self._io.read_u4le()
            self.special_protocols = []
            for i in range(self.num_special_protocols):
                self.special_protocols.append(self._io.read_bytes(1))

            self.special_protocol_url = quazal_types.QuazalTypes.Qstring(self._io)
            self.return_message = quazal_types.QuazalTypes.Qstring(self._io)


        def _fetch_instances(self):
            pass
            self.ticket._fetch_instances()
            self.connection_url._fetch_instances()
            for i in range(len(self.special_protocols)):
                pass

            self.special_protocol_url._fetch_instances()
            self.return_message._fetch_instances()


    class LookupNpIdsRequest(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.LookupNpIdsRequest, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.principals = quazal_types.QuazalTypes.U4List(self._io)


        def _fetch_instances(self):
            pass
            self.principals._fetch_instances()


    class LookupNpIdsResponse(KaitaiStruct):
        """Omitting a principal is not an error: the client inserts a zeroed
        identity on a miss.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.LookupNpIdsResponse, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.num_entries = self._io.read_u4le()
            self.entries = []
            for i in range(self.num_entries):
                self.entries.append(RmcBodies.NpIdEntry(self._io, self, self._root))



        def _fetch_instances(self):
            pass
            for i in range(len(self.entries)):
                pass
                self.entries[i]._fetch_instances()



    class NewsChannelResponse(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.NewsChannelResponse, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.channel = quazal_types.QuazalTypes.Gathering(self._io)
            self.name = quazal_types.QuazalTypes.Qstring(self._io)
            self.class_name = quazal_types.QuazalTypes.Qstring(self._io)
            self.locale = quazal_types.QuazalTypes.Qstring(self._io)
            self.subscribable = self._io.read_u1()


        def _fetch_instances(self):
            pass
            self.channel._fetch_instances()
            self.name._fetch_instances()
            self.class_name._fetch_instances()
            self.locale._fetch_instances()


    class NewsHeader(KaitaiStruct):
        """Read from the client's decoder, not from the PC reference server, and the
        two disagree. EBOOT.elf decodes a header through an inheritance chain --
        0x7483C4 takes the fixed fields and 0x75DF44 appends the last string --
        and every call to the primitive reader at 0x6E7F48 names its own width,
        so these widths are read rather than guessed.
        
        The reference writes four u32s, a string, then three DateTimes. This build
        wants five u32s, one DateTime, two u32s, then all three strings together.
        A reply in the reference's shape is misread from its fifth field onwards,
        which is what this server sent until it was corrected.
        
        A sibling class extends this one with a fourth string: the NewsMessage
        that method 9 returns (news_messages_response below). A header carries
        three strings; only the message carries the fourth.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.NewsHeader, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.id = self._io.read_u4le()
            self.recipient_id = self._io.read_u4le()
            self.recipient_type = self._io.read_u4le()
            self.publisher = self._io.read_u4le()
            self.unknown_5 = self._io.read_u4le()
            self.published = quazal_types.QuazalTypes.Datetime(self._io)
            self.unknown_7 = self._io.read_u4le()
            self.unknown_8 = self._io.read_u4le()
            self.text = quazal_types.QuazalTypes.Qstring(self._io)
            self.publisher_name = quazal_types.QuazalTypes.Qstring(self._io)
            self.link = quazal_types.QuazalTypes.Qstring(self._io)


        def _fetch_instances(self):
            pass
            self.published._fetch_instances()
            self.text._fetch_instances()
            self.publisher_name._fetch_instances()
            self.link._fetch_instances()


    class NewsHeadersRequest(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.NewsHeadersRequest, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.recipient = RmcBodies.NewsRecipient(self._io, self, self._root)
            self.range = RmcBodies.ResultRange(self._io, self, self._root)


        def _fetch_instances(self):
            pass
            self.recipient._fetch_instances()
            self.range._fetch_instances()


    class NewsHeadersResponse(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.NewsHeadersResponse, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.num_headers = self._io.read_u4le()
            self.headers = []
            for i in range(self.num_headers):
                self.headers.append(RmcBodies.NewsHeader(self._io, self, self._root))



        def _fetch_instances(self):
            pass
            for i in range(len(self.headers)):
                pass
                self.headers[i]._fetch_instances()



    class NewsMessage(KaitaiStruct):
        """A NewsHeader with one string appended -- the element reader at 0x13e6c14
        runs the header chain (0x1417378, then 0x13e6bc0 for the third string)
        and adds the fourth string at +52 through the qString reader 0x1494370.
        The class is named NewsMessage in the DDL name pool, and the engine event
        raised when the call completes is OnlineEventGetNewsBodiesFinished. That
        the fourth string is the item's body was inferred from those two signals
        and is now **observed**: on 2026-08-24 a feed whose bodies were worded
        differently from its titles put those bodies on the news screen. The code
        that draws it has still not been located, so what is established is the
        behaviour, not the drawing path.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.NewsMessage, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.header = RmcBodies.NewsHeader(self._io, self, self._root)
            self.body = quazal_types.QuazalTypes.Qstring(self._io)


        def _fetch_instances(self):
            pass
            self.header._fetch_instances()
            self.body._fetch_instances()


    class NewsMessagesRequest(KaitaiStruct):
        """Method 9, issued only by the multiplayer binary, once after every
        GetNewsHeaders that returned an item. Read from the marshaller at
        0x13e82f0 in mp_scimitar_fin.elf (runtime): the one parameter goes
        through the u32-list writer at 0x1ad1fe8 -- count, then values -- and
        the one game call site (0x4c4f80) fills it with the identifiers the
        headers carried. The client asks only for bodies it does not already
        hold: on a three-item feed that replaced a one-item one mid-session it
        asked for ids [2 3], having kept item 1, and an unchanged feed produces
        a request naming none at all.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.NewsMessagesRequest, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.ids = quazal_types.QuazalTypes.U4List(self._io)


        def _fetch_instances(self):
            pass
            self.ids._fetch_instances()


    class NewsMessagesResponse(KaitaiStruct):
        """Read from the response dispatch at 0x13e78b4 (mp_scimitar_fin.elf,
        runtime), which routes method 9 to the list reader at 0x1ad255c;
        EBOOT.elf's dispatch at 0x75e90c reads the same shape via 0x191d970.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.NewsMessagesResponse, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.num_messages = self._io.read_u4le()
            self.messages = []
            for i in range(self.num_messages):
                self.messages.append(RmcBodies.NewsMessage(self._io, self, self._root))



        def _fetch_instances(self):
            pass
            for i in range(len(self.messages)):
                pass
                self.messages[i]._fetch_instances()



    class NewsRecipient(KaitaiStruct):
        """Type 2 is a Gathering, and every captured request carries it: a news
        channel is a gathering, so the identifier is the channel's.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.NewsRecipient, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.id = self._io.read_u4le()
            self.recipient_type = self._io.read_u4le()


        def _fetch_instances(self):
            pass


    class NpIdEntry(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.NpIdEntry, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.principal = self._io.read_u4le()
            self.identity = quazal_types.QuazalTypes.Qbuffer(self._io)


        def _fetch_instances(self):
            pass
            self.identity._fetch_instances()


    class NumberOfNewsRequest(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.NumberOfNewsRequest, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.recipient = RmcBodies.NewsRecipient(self._io, self, self._root)


        def _fetch_instances(self):
            pass
            self.recipient._fetch_instances()


    class NumberOfNewsResponse(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.NumberOfNewsResponse, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.count = self._io.read_u4le()


        def _fetch_instances(self):
            pass


    class Privilege(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.Privilege, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.key = self._io.read_u4le()
            self.id = self._io.read_u4le()
            self.description = quazal_types.QuazalTypes.Qstring(self._io)


        def _fetch_instances(self):
            pass
            self.description._fetch_instances()


    class PrivilegesResponse(KaitaiStruct):
        """Keyed by identifier, so each entry carries it twice. They are the
        client's own PlayerProgressionManager::KeyIDs enumeration.
        
        Identifier 1 was described here as the one that permits online play. It
        does not: PLAY_ONLINE is never tested anywhere in either binary. The
        entries that do gate content are 1000 to 1008, and even those are not
        read from this reply -- the code that consults them reads booleans out of
        the local save file. Nothing here has been shown to change what the
        client will let a player do.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.PrivilegesResponse, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.num_entries = self._io.read_u4le()
            self.entries = []
            for i in range(self.num_entries):
                self.entries.append(RmcBodies.Privilege(self._io, self, self._root))



        def _fetch_instances(self):
            pass
            for i in range(len(self.entries)):
                pass
                self.entries[i]._fetch_instances()



    class ReadPlayerStatsRequest(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.ReadPlayerStatsRequest, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.num_queries = self._io.read_u4le()
            self.queries = []
            for i in range(self.num_queries):
                self.queries.append(RmcBodies.StatQuery(self._io, self, self._root))

            self.players = quazal_types.QuazalTypes.StringList(self._io)


        def _fetch_instances(self):
            pass
            for i in range(len(self.queries)):
                pass
                self.queries[i]._fetch_instances()

            self.players._fetch_instances()


    class ReadPlayerStatsResponse(KaitaiStruct):
        """The reply must mirror the shape of the request: one container per player,
        one entry per query, one value group per requested part. Fewer leaves the
        client reading past the end of what it was given.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.ReadPlayerStatsResponse, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.num_containers = self._io.read_u4le()
            self.containers = []
            for i in range(self.num_containers):
                self.containers.append(RmcBodies.StatContainer(self._io, self, self._root))



        def _fetch_instances(self):
            pass
            for i in range(len(self.containers)):
                pass
                self.containers[i]._fetch_instances()



    class ReadStatsLeaderboardByPlayerNamesRequest(KaitaiStruct):
        """Method 6, the FRIENDS filter (and every PLAYER LEADERBOARDS board, which
        has no worldwide view): the client resolves who the player's friends
        are and names them, the player included, and the server ranks only that
        set. Observed 2026-08-24 with one query and three names.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.ReadStatsLeaderboardByPlayerNamesRequest, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.num_queries = self._io.read_u4le()
            self.queries = []
            for i in range(self.num_queries):
                self.queries.append(RmcBodies.LeaderboardBoard(self._io, self, self._root))

            self.names = quazal_types.QuazalTypes.StringList(self._io)


        def _fetch_instances(self):
            pass
            for i in range(len(self.queries)):
                pass
                self.queries[i]._fetch_instances()

            self.names._fetch_instances()


    class ReadStatsLeaderboardByRangeForPlayerRequest(KaitaiStruct):
        """Method 5, sent in two shapes that want different answers, both
        established (docs/leaderboards.md, "The ME button"):
        
        count = 1, on every board opening: "give me this player's row" -- their
        rank and figure on the full board. An empty reply for a player not on
        the board is read and safe.
        
        count > 1, from the ME button: "give me the window of the board around
        this player". The count is the screen's page size plus 20 (the add at
        0x265508; the observed 30 is the 10-row page). This is NOT a count the
        server may satisfy loosely: the client's completion (0x276ddc) records
        the reply as covering rank-of-row-0 through min(rank-of-row-0 + rows-1,
        trailing board_total), then re-enters its request broker (0x2650f0)
        before clearing its own in-flight flag (cleared after, 0x277138) -- so
        if the recorded window does not reach the end of the player's page, the
        broker's refetch is swallowed and the screen hangs on "Update in
        progress..." forever, issuing nothing. The reply must start at or above
        the player's page and cover the page to its end, and the player's own
        row must be present (or their rank already known) for the scroll target
        to exist.
        
        A board with fewer rows than one page cannot cover the page with real
        rows. What THIS SERVER does about that -- blank placeholder rows through
        the page end, a raised board_total, a named placeholder seat for an
        off-board player -- is a serving convention forced by the client's
        checks, not protocol; it is documented in docs/leaderboards.md and in
        internal/services/playerstats.go, not here.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.ReadStatsLeaderboardByRangeForPlayerRequest, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.board = RmcBodies.LeaderboardBoard(self._io, self, self._root)
            self.player_name = quazal_types.QuazalTypes.Qstring(self._io)
            self.count = self._io.read_u4le()
            self.unknown_a = self._io.read_s4le()
            self.unknown_b = self._io.read_s4le()


        def _fetch_instances(self):
            pass
            self.board._fetch_instances()
            self.player_name._fetch_instances()


    class ReadStatsLeaderboardByRangeRequest(KaitaiStruct):
        """Method 4, WORLDWIDE's window fetch: ranks first_rank through
        first_rank+count-1 of one board, best first, 1-based. The observed call
        is (11, 2, 1, 20, 0, 0).
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.ReadStatsLeaderboardByRangeRequest, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.board = RmcBodies.LeaderboardBoard(self._io, self, self._root)
            self.first_rank = self._io.read_u4le()
            self.count = self._io.read_u4le()
            self.unknown_a = self._io.read_s4le()
            self.unknown_b = self._io.read_s4le()


        def _fetch_instances(self):
            pass
            self.board._fetch_instances()


    class ReadStatsLeaderboardResponse(KaitaiStruct):
        """The one reply shape all three leaderboard reads share -- their response
        cases are a single dispatcher case (disc 0x14b2b88, update 0x14f1668),
        and the per-row element is the same container ReadPlayerStats returns,
        decoded by the same reader (disc 0x14b377c, update 0x14f225c).
        
        This shape is confirmed on the console (2026-08-24): served as described
        below, every board in both menus draws under both filters. Getting there
        took three faults, and each is worth knowing before changing anything
        here -- a missing part crashes the client outright, a reply that does not
        cover the requested page deadlocks its own refetch, and the trailing u32
        means a different thing on method 6 than on 4 and 5.
        
        Unlike ReadPlayerStats, the rank field of each row's entry and the
        trailing board_total are load-bearing here: the paging arithmetic runs
        on them. Each row must also carry every column part its board's screen
        fetches, not just the ranked one -- a missing part is a null
        dereference and a client crash (docs/leaderboards.md, "The screen
        fetches three parts per row").
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.ReadStatsLeaderboardResponse, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.num_rows = self._io.read_u4le()
            self.rows = []
            for i in range(self.num_rows):
                self.rows.append(RmcBodies.StatContainer(self._io, self, self._root))

            self.board_total = self._io.read_u4le()


        def _fetch_instances(self):
            pass
            for i in range(len(self.rows)):
                pass
                self.rows[i]._fetch_instances()



    class RegisterExRequest(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.RegisterExRequest, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.urls = quazal_types.QuazalTypes.StationUrlList(self._io)
            self.login_data = quazal_types.QuazalTypes.AnyData(self._io)


        def _fetch_instances(self):
            pass
            self.urls._fetch_instances()
            self.login_data._fetch_instances()


    class RegisterResponse(KaitaiStruct):
        """The reported address is the one the server observed, not the one the
        client claimed. A client behind NAT cannot know its own public address.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.RegisterResponse, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.result = self._io.read_u4le()
            self.connection_id = self._io.read_u4le()
            self.public_url = quazal_types.QuazalTypes.Qstring(self._io)


        def _fetch_instances(self):
            pass
            self.public_url._fetch_instances()


    class RegisterSaveGameRequest(KaitaiStruct):
        """Which save file is being linked: its slot, its display name and when it
        was last written, read off the save-slot descriptor at 0x9F2FA8. The
        fields exist so the proxy can tell one save from another; nothing
        client-side decides anything on them.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.RegisterSaveGameRequest, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.display_index = self._io.read_s1()
            self.label = quazal_types.QuazalTypes.Qstring(self._io)
            self.last_save_time = self._io.read_u4le()


        def _fetch_instances(self):
            pass
            self.label._fetch_instances()


    class RegisterSaveGameResponse(KaitaiStruct):
        """The handle the server assigns to that save. Tested for nothing but being
        non-zero (0x9F2F44, 0xA04814): not range-checked, not an index, never
        interpreted. Zero leaves the page on FacebookNotLinked and no further
        call is ever made.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.RegisterSaveGameResponse, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.sgid = self._io.read_u8le()


        def _fetch_instances(self):
            pass


    class RegisterUrlsRequest(KaitaiStruct):
        """Carries no session key. The addresses belong to whichever session the
        caller hosts, and this is the last thing the server does before two peers
        talk to each other directly.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.RegisterUrlsRequest, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.urls = quazal_types.QuazalTypes.StationUrlList(self._io)


        def _fetch_instances(self):
            pass
            self.urls._fetch_instances()


    class RequestTicketRequest(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.RequestTicketRequest, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.source_principal = self._io.read_u4le()
            self.target_principal = self._io.read_u4le()


        def _fetch_instances(self):
            pass


    class RequestTicketResponse(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.RequestTicketResponse, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.result = self._io.read_u4le()
            self.ticket = quazal_types.QuazalTypes.Buffer(self._io)


        def _fetch_instances(self):
            pass
            self.ticket._fetch_instances()


    class ResultRange(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.ResultRange, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.offset = self._io.read_u4le()
            self.size = self._io.read_u4le()


        def _fetch_instances(self):
            pass


    class SceNpId(KaitaiStruct):
        """The contents of that buffer. The 36-byte layout matches Sony's own
        SceNpId struct exactly -- confirmed against RPCS3's own reconstruction
        of it (rpcs3/Emu/Cell/Modules/sceNp.h, `struct SceNpId` /
        `struct SceNpOnlineId`, `CHECK_SIZE_ALIGN(SceNpId, 0x24, 1)`), which is
        the same PS3 emulator this project runs the game under, not a
        third-party guess. name+terminator+padding together are Sony's
        SceNpOnlineId::{data,dummy}; unknown_opt and reserved are SceNpId's own
        `opt`/`reserved` tail. This is external corroboration of the byte
        layout and the fields' Sony-assigned roles, not a citation to this
        game's own consuming code -- the client's SonyNP reader (0x13d4d50) only
        ever copies the leading 9 words verbatim and never inspects any of the
        three below individually (see field-semantics.md "SceNpId tail").
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.SceNpId, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.name = (self._io.read_bytes(16)).decode(u"ISO-8859-1")
            self.terminator = self._io.read_bytes(1)
            self.padding = self._io.read_bytes(3)
            self.unknown_opt = self._io.read_bytes(8)
            self.reserved = self._io.read_bytes(8)


        def _fetch_instances(self):
            pass


    class SessionSearchResult(KaitaiStruct):
        """Decoder 0x14a3608. Note the properties are two plain u4 each, not the
        0x20-byte variant records the client uses internally.
        
        Whatever describes a session to the client -- this, or a contact's
        session -- goes through 0x13aa0f4, which looks up slot identifiers 3, 4,
        5 and 6 and logs a named complaint for each one it cannot find before
        deriving the free counts from them. All four must be present.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.SessionSearchResult, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.key = quazal_types.QuazalTypes.SessionKey(self._io)
            self.host_principal = self._io.read_u4le()
            self.urls = quazal_types.QuazalTypes.StringList(self._io)
            self.num_properties = self._io.read_u4le()
            self.properties = []
            for i in range(self.num_properties):
                self.properties.append(quazal_types.QuazalTypes.SessionProperty(self._io))



        def _fetch_instances(self):
            pass
            self.key._fetch_instances()
            self.urls._fetch_instances()
            for i in range(len(self.properties)):
                pass
                self.properties[i]._fetch_instances()



    class StatContainer(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.StatContainer, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.principal = self._io.read_u4le()
            self.player_name = quazal_types.QuazalTypes.Qstring(self._io)
            self.num_statistics = self._io.read_u4le()
            self.statistics = []
            for i in range(self.num_statistics):
                self.statistics.append(RmcBodies.StatEntry(self._io, self, self._root))



        def _fetch_instances(self):
            pass
            self.player_name._fetch_instances()
            for i in range(len(self.statistics)):
                pass
                self.statistics[i]._fetch_instances()



    class StatEntry(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.StatEntry, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.statistic = self._io.read_u4le()
            self.rank = self._io.read_u4le()
            self.ratio = self._io.read_f4le()
            self.num_parts = self._io.read_u4le()
            self.parts = []
            for i in range(self.num_parts):
                self.parts.append(RmcBodies.StatPart(self._io, self, self._root))

            self.updated = quazal_types.QuazalTypes.Datetime(self._io)


        def _fetch_instances(self):
            pass
            for i in range(len(self.parts)):
                pass
                self.parts[i]._fetch_instances()

            self.updated._fetch_instances()


    class StatPart(KaitaiStruct):
        """WHAT WE SEND HERE IS NOT A DISPLAY. It is the seed of a read-modify-write
        loop, and that is the single most important thing about this reply.
        
        The client memcpys it into two 100-byte blocks (0x2625b8 / 0x2625d8 with
        r5 = 0x64, filled by the reader at 0x24fab0), adds the finished match to
        that copy at 0x238608, and submits the result back at 0x23caa0 as the new
        lifetime total. So a wrong value is not shown wrong once -- the client
        adds a real match to it and writes it back as truth, and nothing ever
        corrects it. Errors here become permanent.
        
        One useful split: 0x238608 RECOMPUTES every derived part from the block's
        raw counters before submitting, so the derived values we send only affect
        what the screen shows until the next match ends. The raw counters we send
        are what accumulate and persist.
        
        The identifier set is not one set. The client REQUESTS 27 identifiers at
        0x23d064 -- 1,2,3,4,5,6,7,11,22,9,10,12..28 -- and SUBMITS 25 at 0x23caa0
        -- 1,2,3,4,5,9..28. Only 8 is absent from both. This file used to say 6, 7
        and 8 do not exist; 6 and 7 are requested and must be answerable, they are
        simply never submitted. Identifier 21 is the reverse: submitted, never
        requested.
        
        Slot arithmetic in the 100-byte block is slot = id-1 below 6 and id-4
        above 8, agreeing in both directions.
        
        WHAT EACH IDENTIFIER MEANS was recovered by experiment, not from the
        binary: no statistic label of any kind exists in the executable, the UI
        path is index-driven, and the PC reference server calls every field
        UnkInt. Serving each part its own identifier as its value and reading the
        game's own Progression screens is the only source, and it gives:
        
          statistic 1, part 1  Experience. The figure levelxpmanager's curve
                               turns into a level, which becomes the player's
                               matchmaking band -- so this one decides who a
                               player is matched against.
          1   Time Played                      total
          2   All-Time Score                   total
          4   Best Session Score               maximum
          5   Sessions Played -- the match counter, and the divisor under
              every per-session average the screens compute
          9   Sessions Won                     total
          13  All-Time Kills                   total
          14  All-Time Deaths                  total
          15  Best Kills/Deaths Ratio, x100    maximum
          17  All-Time Stuns                   total
          19  Maximum Stuns In A Row           maximum
          20  Maximum Kills Streak             maximum
          23  All-Time Chases and Escapes Won  total
          24  All-Time Chases and Escapes Triggered   total
          26  Escapes Won                      total
          27  Escapes Triggered                total
        
        Part 1 means two different things depending on the board: experience on
        statistic 1, elapsed time on 10 and 11. A decoder must never key a part
        on its identifier alone.
        
        Statistics 10 and 11 are read TOGETHER. Probed with identical values the
        screens showed lifetime figures at 2N and record figures at N, so the
        interface sums the two boards for totals and takes the maximum for bests.
        The doubling is an artefact of the probe, not something the game does to
        real data -- but a server writing the same value to both boards will see
        every lifetime figure display doubled.
        
        Parts 3, 10, 12, 16, 18, 22, 25 and 28 appear on no screen as sent: they
        are the derived figures and the interface recomputes each one. The
        formulas are recovered from 0x238608, whose constants are 100.0 at
        0x1c6743c and 0.5 at 0x1c67440, so every one is trunc(a*100/b + 0.5) --
        a rounded percentage in hundredths -- EXCEPT part 22:
        
          3   round(AllTimeScore * 100 / SessionsPlayed)
          10  round(SessionsWon  * 100 / SessionsPlayed)   win percentage
          12  round(Kills        * 100 / Deaths)           lifetime K/D, x100
          15  max of round(matchKills * 100 / matchDeaths) best K/D, x100
          16  round(Kills        * 100 / SessionsPlayed)
          18  round(Stuns        * 100 / SessionsPlayed)
          22  round(part11 / Kills)                        NO x100
          25  round(ChasesWon    * 100 / ChasesTriggered)
          28  round(EscapesWon   * 100 / EscapesTriggered)
        
        Part 11 is the LIFETIME KILL-SCORE TOTAL: the sum of the points a player
        was awarded for assassinations, and nothing else. The player never sees
        it; its only role is to be the numerator of part 22, "Average Kill
        Score". Established rather than inferred -- 0xa93c1c is the sole write to
        the field among all 146 block-access sites in the binary, it sits inside
        the kill branch under the same guard as the kill counter, and it adds the
        identical value that fed the match score.
        
        What a kill is worth comes from OUR OWN SETTINGS ARCHIVE: 0xa3edf8 sums
        the scorebonusmanager values named by a bonus mask to produce it. So this
        figure and the archive are coupled.
        
        That closes the arithmetic that made this part look anomalous: probed,
        part 11 summed to 22 across both boards and kills to 26, and
        trunc(22/26 + 0.5) is 1, which is what the screen showed. It showed a
        bare 1 rather than 0.01 because part 22 is the one formula without x100.
        
        Part 21 counts AIR ASSASSINATIONS -- kills made from more than two units
        above the victim, which is to say rooftop and ledge drops. Its field has
        one writer (0xa44f5c) with one call site (0x44ab08), at the end of a
        chain of kill-descriptor tests whose last link is geometry rather than a
        flag: fsubs of two world positions against a literal 2.0.
        
        Two inferences inside that, flagged rather than buried: that the
        component differenced is the vertical axis (argued from the fact that a
        single-component difference against a fixed constant is only meaningful
        on the up axis), and that the first position is the killer's rather than
        the victim's. Reversed, it would mean "killed from below".
        
        Part 21 is submitted and never requested, so nothing we send for it can
        be read; it is documented because the submission decoder sees it.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.StatPart, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.part = self._io.read_s1()
            self.value = RmcBodies.StatValue(self._io, self, self._root)
            self.write_policy = self._io.read_s1()
            self.value2 = RmcBodies.StatValue(self._io, self, self._root)
            self.value3 = RmcBodies.StatValue(self._io, self, self._root)


        def _fetch_instances(self):
            pass
            self.value._fetch_instances()
            self.value2._fetch_instances()
            self.value3._fetch_instances()


    class StatQuery(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.StatQuery, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.statistic = self._io.read_u4le()
            self.parts = quazal_types.QuazalTypes.U4List(self._io)


        def _fetch_instances(self):
            pass
            self.parts._fetch_instances()


    class StatValue(KaitaiStruct):
        """A variant. Which field is read depends on the type tag that follows it,
        so tagging a value as a 32-bit integer makes the wider fields inert.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.StatValue, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.int32 = self._io.read_u4le()
            self.int64 = self._io.read_u8le()
            self.double_bits = self._io.read_u8le()
            self.string = quazal_types.QuazalTypes.Qstring(self._io)
            self.type_tag = KaitaiStream.resolve_enum(RmcBodies.VariantType, self._io.read_u1())


        def _fetch_instances(self):
            pass
            self.string._fetch_instances()


    class UbiAccountProblem(KaitaiStruct):
        """One thing wrong with what the player typed.
        
        **The number is the message and the string is never read.** The client's
        accessor at 0x2FAF7C returns the u32 at +4 and nothing else; that value
        indexes a switch at 0x13AD48-0x13ADAC which picks one of nine keys
        compiled into the overlay and looks it up in its own locale section. The
        string at +8 is touched by exactly one piece of code, the destructor that
        frees the list.
        
        So a token of our own cannot reach the player, and an unrecognised number
        renders as InvalidParameter rather than as anything we chose.
        
            0 or 9  the username rules -- 3 to 15 characters, and so on
            2       the password is the wrong format
            3       the e-mail is the wrong format
            5       a generic validation failure
            7       the password contains the username
            8       the username is not available
            10      the e-mail is not available
            other   InvalidParameter
        
        Code 8 is the only one that consults the suggestion list: 0x13ADB0 falls
        through into a loop appending each alternative to the sentence. Send any
        other code and the suggestions are never looked at.
        
        This was got backwards for a long time -- every problem went out as code
        0, so whatever the token said, the screen showed the username rules.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.UbiAccountProblem, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.code = self._io.read_u4le()
            self.token = quazal_types.QuazalTypes.Qstring(self._io)


        def _fetch_instances(self):
            pass
            self.token._fetch_instances()


    class UbiAccountResponse(KaitaiStruct):
        """Every field of the account object is decoded and discarded -- no status
        test, no age check, no parse of the identifier. The trailing `exists`
        flag is the exception, and it is the only part of this reply that does
        anything.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.UbiAccountResponse, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.account_id = quazal_types.QuazalTypes.Qstring(self._io)
            self.username = quazal_types.QuazalTypes.Qstring(self._io)
            self.password = quazal_types.QuazalTypes.Qstring(self._io)
            self.status = RmcBodies.AccountStatus(self._io, self, self._root)
            self.email = quazal_types.QuazalTypes.Qstring(self._io)
            self.date_of_birth = quazal_types.QuazalTypes.Datetime(self._io)
            self.gender = self._io.read_u4le()
            self.country_code = quazal_types.QuazalTypes.Qstring(self._io)
            self.opt_in = self._io.read_u1()
            self.third_party_opt_in = self._io.read_u1()
            self.first_name = quazal_types.QuazalTypes.Qstring(self._io)
            self.last_name = quazal_types.QuazalTypes.Qstring(self._io)
            self.preferred_language = quazal_types.QuazalTypes.Qstring(self._io)
            self.num_external_accounts = self._io.read_u4le()
            self.external_accounts = []
            for i in range(self.num_external_accounts):
                self.external_accounts.append(RmcBodies.AccountStatus(self._io, self, self._root))

            self.exists = self._io.read_u1()


        def _fetch_instances(self):
            pass
            self.account_id._fetch_instances()
            self.username._fetch_instances()
            self.password._fetch_instances()
            self.status._fetch_instances()
            self.email._fetch_instances()
            self.date_of_birth._fetch_instances()
            self.country_code._fetch_instances()
            self.first_name._fetch_instances()
            self.last_name._fetch_instances()
            self.preferred_language._fetch_instances()
            for i in range(len(self.external_accounts)):
                pass
                self.external_accounts[i]._fetch_instances()



    class UbiAccountResult(KaitaiStruct):
        """Methods 1 and 2. A refusal still carries a whole account, zeroed, because
        the client decodes the structure before it reaches the problems -- a short
        body fails the decode, and a failed decode here is fatal.
        
        A non-empty problem list does **not** fail the operation. The completion
        poll writes success before it examines the list and the problem branch
        never revises it, so the message is shown and the screen advances anyway.
        The list controls what the player is told, not what happens next.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.UbiAccountResult, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.account = RmcBodies.UbiAccountResponse(self._io, self, self._root)
            self.num_problems = self._io.read_u4le()
            self.problems = []
            for i in range(self.num_problems):
                self.problems.append(RmcBodies.UbiAccountProblem(self._io, self, self._root))



        def _fetch_instances(self):
            pass
            self.account._fetch_instances()
            for i in range(len(self.problems)):
                pass
                self.problems[i]._fetch_instances()



    class UbiAvailabilityResponse(KaitaiStruct):
        """Method 6's reply: alternatives, then problems.
        
        The alternatives are rendered only when a problem carries code 8; with
        any other code the list is never read. A taken name cannot be made to
        *stop* the registration from here either -- the screen shows the message
        and advances regardless.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.UbiAvailabilityResponse, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.num_suggestions = self._io.read_u4le()
            self.suggestions = []
            for i in range(self.num_suggestions):
                self.suggestions.append(quazal_types.QuazalTypes.Qstring(self._io))

            self.num_problems = self._io.read_u4le()
            self.problems = []
            for i in range(self.num_problems):
                self.problems.append(RmcBodies.UbiAccountProblem(self._io, self, self._root))



        def _fetch_instances(self):
            pass
            for i in range(len(self.suggestions)):
                pass
                self.suggestions[i]._fetch_instances()

            for i in range(len(self.problems)):
                pass
                self.problems[i]._fetch_instances()



    class UbiNameRequest(KaitaiStruct):
        """Method 6 sends a username, method 8 an e-mail. Both ask the same
        question -- is this free -- and both answer with problems.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.UbiNameRequest, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.value = quazal_types.QuazalTypes.Qstring(self._io)


        def _fetch_instances(self):
            pass
            self.value._fetch_instances()


    class UbiPasswordRequest(KaitaiStruct):
        """Method 7. Observed live carrying the password first and the username
        second, which is the opposite of the order the field names suggest.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.UbiPasswordRequest, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.password = quazal_types.QuazalTypes.Qstring(self._io)
            self.username = quazal_types.QuazalTypes.Qstring(self._io)


        def _fetch_instances(self):
            pass
            self.password._fetch_instances()
            self.username._fetch_instances()


    class UbiPrivacyRequest(KaitaiStruct):
        """Method 5, called last in the cascade. The page it precedes is headed
        "Ubisoft Online Privacy Statement", so its three reply strings are that
        document, chosen by country and language. It was recorded as terms of use
        until somebody read the heading on screen.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.UbiPrivacyRequest, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.country_code = quazal_types.QuazalTypes.Qstring(self._io)
            self.language = quazal_types.QuazalTypes.Qstring(self._io)
            self.flag = self._io.read_u1()


        def _fetch_instances(self):
            pass
            self.country_code._fetch_instances()
            self.language._fetch_instances()


    class UbiPrivacyResponse(KaitaiStruct):
        """Three strings, **none of which may be empty**; see the note above the
        problem type. The second is the one the screen renders, established by
        wording them distinctly and seeing which appeared. What the other two are
        for is unknown, so all three carry the same document.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.UbiPrivacyResponse, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.first = quazal_types.QuazalTypes.Qstring(self._io)
            self.second = quazal_types.QuazalTypes.Qstring(self._io)
            self.third = quazal_types.QuazalTypes.Qstring(self._io)


        def _fetch_instances(self):
            pass
            self.first._fetch_instances()
            self.second._fetch_instances()
            self.third._fetch_instances()


    class UbiProblemResponse(KaitaiStruct):
        """Methods 7 and 8, which answer with problems and nothing else."""
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.UbiProblemResponse, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.num_problems = self._io.read_u4le()
            self.problems = []
            for i in range(self.num_problems):
                self.problems.append(RmcBodies.UbiAccountProblem(self._io, self, self._root))



        def _fetch_instances(self):
            pass
            for i in range(len(self.problems)):
                pass
                self.problems[i]._fetch_instances()



    class UbiSigninRequest(KaitaiStruct):
        """Method 4. The login is matched against username *or* e-mail: the link
        app's field is named email_mc and labelled IGA_Username, so what arrives
        is whichever the player believed it was.
        
        **The reply is empty, and the emptiness is the success.** There is no
        field in which to say no, so a refusal is an RMC error -- and which error
        matters. 0x80030064 and 0x80030065 render the right sentence but are the
        pair the client registers as tolerated during Connect, and a tolerated
        error is reported to the caller as *success*: the message appears and the
        screen advances behind it. 0x80090004 renders the same sentence, is not
        tolerated, and leaves the sign-in screen where it was.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.UbiSigninRequest, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.login = quazal_types.QuazalTypes.Qstring(self._io)
            self.password = quazal_types.QuazalTypes.Qstring(self._io)


        def _fetch_instances(self):
            pass
            self.login._fetch_instances()
            self.password._fetch_instances()


    class UpdateAssassinsRequest(KaitaiStruct):
        """The game reporting its own recruits back, built at 0x9DCE60. The reply is
        read by nothing -- the wait state needs only the call to settle.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.UpdateAssassinsRequest, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.sgid = self._io.read_u8le()
            self.num_assassins = self._io.read_u4le()
            self.assassins = []
            for i in range(self.num_assassins):
                self.assassins.append(RmcBodies.AssassinType(self._io, self, self._root))



        def _fetch_instances(self):
            pass
            for i in range(len(self.assassins)):
                pass
                self.assassins[i]._fetch_instances()



    class UpdateContractsRequest(KaitaiStruct):
        """Two bitmasks over the same contract-table indices, built at
        0x9DCDE4-0x9DCE1C: a bit in contract_unlock means the assignment exists,
        a bit in contract_success means its state is 3, completed. Reply ignored.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.UpdateContractsRequest, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.sgid = self._io.read_u8le()
            self.contract_unlock = self._io.read_u4le()
            self.contract_success = self._io.read_u4le()


        def _fetch_instances(self):
            pass


    class UpdateSaveGameRequest(KaitaiStruct):
        """The game saying its save was written again. Reply ignored."""
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.UpdateSaveGameRequest, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.sgid = self._io.read_u8le()
            self.last_save_time = self._io.read_u4le()


        def _fetch_instances(self):
            pass


    class UpdateSessionRequest(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.UpdateSessionRequest, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.key = quazal_types.QuazalTypes.SessionKey(self._io)
            self.num_properties = self._io.read_u4le()
            self.properties = []
            for i in range(self.num_properties):
                self.properties.append(quazal_types.QuazalTypes.SessionProperty(self._io))



        def _fetch_instances(self):
            pass
            self.key._fetch_instances()
            for i in range(len(self.properties)):
                pass
                self.properties[i]._fetch_instances()



    class UplayReward(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.UplayReward, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.code = quazal_types.QuazalTypes.Qstring(self._io)
            self.name = quazal_types.QuazalTypes.Qstring(self._io)
            self.description = quazal_types.QuazalTypes.Qstring(self._io)
            self.value = self._io.read_u4le()
            self.reward_type_name = quazal_types.QuazalTypes.Qstring(self._io)
            self.game_code = quazal_types.QuazalTypes.Qstring(self._io)
            self.num_platforms = self._io.read_u4le()
            self.platforms = []
            for i in range(self.num_platforms):
                self.platforms.append(RmcBodies.UplayRewardPlatform(self._io, self, self._root))



        def _fetch_instances(self):
            pass
            self.code._fetch_instances()
            self.name._fetch_instances()
            self.description._fetch_instances()
            self.reward_type_name._fetch_instances()
            self.game_code._fetch_instances()
            for i in range(len(self.platforms)):
                pass
                self.platforms[i]._fetch_instances()



    class UplayRewardPlatform(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(RmcBodies.UplayRewardPlatform, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.platform_code = quazal_types.QuazalTypes.Qstring(self._io)
            self.purchased = self._io.read_u1()


        def _fetch_instances(self):
            pass
            self.platform_code._fetch_instances()



