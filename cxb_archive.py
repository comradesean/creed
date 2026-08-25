# This is a generated file! Please edit source .ksy file and use kaitai-struct-compiler to rebuild
# type: ignore

import kaitaistruct
from kaitaistruct import KaitaiStruct, KaitaiStream, BytesIO
from enum import IntEnum


if getattr(kaitaistruct, 'API_VERSION', (0, 9)) < (0, 11):
    raise Exception("Incompatible Kaitai Struct Python API: 0.11 or later is required, but you have %s" % (kaitaistruct.__version__))

class CxbArchive(KaitaiStruct):
    """The multiplayer configuration the client downloads before the lobby opens,
    over PersistentStore.GetItem after looking its name up through
    GameInfo.GetFileListOnGameStorage.
    
    The name encodes the client's network replication schema version, built from
    the format string `gamesettings_C%d_D%d_S%d.cxb` in netproxyclass.cpp, so it
    differs per build:
    
      PS3 BLUS30537 v1.0   gamesettings_C50049_D50041_S6155.cxb
      PC v1.05             gamesettings_c1380_d873_s6285.cxb
    
    The archive is a directory followed by the blocks it describes, concatenated
    in the same order. There is no element count: the directory ends at the first
    record whose SIZE field is an empty string. The client's parser at 0x46e064
    walks records taking strlen of the size and stops when it is zero.
    
    That is not the same as "the first name that is not a name", which is what
    this file used to say -- a block recording a size of "0" would not terminate
    the directory.
    
    The trailer's identifier is a CRC-32 of the entire file with its own
    thirty-two bytes zeroed, and the client verifies it: it zeroes them in place
    at 0x46e768, hashes the whole archive at 0x46e7f4, and rejects the file at
    0x46e7fc on a mismatch, so the settings never load. Any archive built by hand
    has to recompute it. The check is skipped only when the field's first byte is
    NUL or the parsed value is zero.
    
    Each block is a scimitar_container wrapping an XML document that describes one
    replication class and its members.
    
    What the archive is FOR: it is the multiplayer ruleset and content
    catalogue. The executable holds no game modes, no maps, no ability tuning,
    no XP curve and no scoring table -- all of it arrives here, so a client that
    does not load this archive has zero modes and zero maps. That is why the
    size advertised in GameInfo's file list (see rmc_bodies.ksy) and the trailer
    CRC below are both hard failures rather than warnings.
    
    .. seealso::
       Verified by parsing the reference archive and rebuilding it byte for byte:
       28 blocks totalling 57324 bytes in a 58484-byte file, whose trailer
       identifier 781866825 is the CRC-32 of itself with bytes 0x460..0x47f zeroed.
       
       That reference is the PC 1.05 archive, not shipped at a fixed path in this repo -- point
       ACB_CXB_REFERENCE (see internal/settings/reference_test.go) at a copy, such as the one already in
       ref/acb-rdv, to re-verify. The archive this server now builds is
       a 1.0-native one of 18 blocks (five modes with their parameter blocks, plus
       eight managers) assembled from runtime/assets/gamesettings; the 1.05-only documents
       are parked under TODO/1.05. Both are the same format.
    """

    class Compression(IntEnum):
        lzo1x_1 = 0
        lzo1x_999 = 1
        lzss = 2
        lzx = 3
    def __init__(self, _io, _parent=None, _root=None):
        super(CxbArchive, self).__init__(_io)
        self._parent = _parent
        self._root = _root or self
        self._read()

    def _read(self):
        self.directory = CxbArchive.Directory(self._io, self, self._root)


    def _fetch_instances(self):
        pass
        self.directory._fetch_instances()

    class Block(KaitaiStruct):
        """One settings block. Not reachable by parsing from the top level, because
        the blocks follow the whole directory rather than each entry, and their
        offsets depend on the sum of every preceding size. Reaching them requires
        the directory to have been read first, which is done in code.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(CxbArchive.Block, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.container = CxbArchive.ScimitarContainer(self._io, self, self._root)


        def _fetch_instances(self):
            pass
            self.container._fetch_instances()


    class Chunk(KaitaiStruct):
        """A chunk header is thirteen bytes when compressed and FIVE when stored.
        ReadChunkHeader at 0x1074cf4 branches on the leading byte and, for a
        stored chunk, reads a single size and synthesises the rest. Writing the
        long header for a stored chunk desynchronises the parser immediately.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(CxbArchive.Chunk, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.flag = self._io.read_u1()
            if self.flag != 0:
                pass
                self.len_data = self._io.read_u4le()

            if self.flag != 0:
                pass
                self.len_expanded = self._io.read_u4le()

            if self.flag != 0:
                pass
                self.checksum = self._io.read_u4le()

            if self.flag == 0:
                pass
                self.len_stored = self._io.read_u4le()

            self.data = self._io.read_bytes((self.len_data if self.flag != 0 else self.len_stored))


        def _fetch_instances(self):
            pass
            if self.flag != 0:
                pass

            if self.flag != 0:
                pass

            if self.flag != 0:
                pass

            if self.flag == 0:
                pass



    class Directory(KaitaiStruct):
        """Kaitai cannot express "read records until one stops looking like a
        record", so the terminating condition is written as a repeat-until on the
        entry's own view of whether it is the trailer.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(CxbArchive.Directory, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.entries = []
            i = 0
            while True:
                _ = CxbArchive.Entry(self._io, self, self._root)
                self.entries.append(_)
                if _.is_trailer:
                    break
                i += 1


        def _fetch_instances(self):
            pass
            for i in range(len(self.entries)):
                pass
                self.entries[i]._fetch_instances()



    class Entry(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(CxbArchive.Entry, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.name_raw = self._io.read_bytes(32)
            self.size_raw = self._io.read_bytes(8)


        def _fetch_instances(self):
            pass

        @property
        def is_trailer(self):
            """An empty size field, which is the client's own terminating condition
            at 0x46e064. The trailer also happens to carry a decimal identifier
            where a name would be, but that is not what stops the walk.
            """
            if hasattr(self, '_m_is_trailer'):
                return self._m_is_trailer

            self._m_is_trailer = KaitaiStream.byte_array_index(self.size_raw, 0) == 0
            return getattr(self, '_m_is_trailer', None)

        @property
        def name(self):
            if hasattr(self, '_m_name'):
                return self._m_name

            self._m_name = (self.name_raw).decode(u"ASCII")
            return getattr(self, '_m_name', None)

        @property
        def trailer_id(self):
            """The CRC-32 described at the top of this file, in decimal.
            """
            if hasattr(self, '_m_trailer_id'):
                return self._m_trailer_id

            if self.is_trailer:
                pass
                self._m_trailer_id = (self.name_raw).decode(u"ASCII")

            return getattr(self, '_m_trailer_id', None)


    class ScimitarContainer(KaitaiStruct):
        """The compressed container each block is wrapped in. See
        scimitar_container.ksy for the full description; it is repeated here so
        this file can stand alone.
        """
        def __init__(self, _io, _parent=None, _root=None):
            super(CxbArchive.ScimitarContainer, self).__init__(_io)
            self._parent = _parent
            self._root = _root
            self._read()

        def _read(self):
            self.uncompressed_size = self._io.read_u4le()
            self.magic = self._io.read_bytes(8)
            if not self.magic == b"\x33\xAA\xFB\x57\x99\xFA\x04\x10":
                raise kaitaistruct.ValidationNotEqualError(b"\x33\xAA\xFB\x57\x99\xFA\x04\x10", self.magic, self._io, u"/types/scimitar_container/seq/1")
            self.version = self._io.read_u2le()
            self.compression = KaitaiStream.resolve_enum(CxbArchive.Compression, self._io.read_u1())
            self.max_chunk_size = self._io.read_u4le()
            self.chunks = []
            i = 0
            while not self._io.is_eof():
                self.chunks.append(CxbArchive.Chunk(self._io, self, self._root))
                i += 1



        def _fetch_instances(self):
            pass
            for i in range(len(self.chunks)):
                pass
                self.chunks[i]._fetch_instances()




