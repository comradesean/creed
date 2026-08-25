# This is a generated file! Please edit source .ksy file and use kaitai-struct-compiler to rebuild
# type: ignore

import kaitaistruct
from kaitaistruct import KaitaiStruct, KaitaiStream, BytesIO
from enum import IntEnum


if getattr(kaitaistruct, 'API_VERSION', (0, 9)) < (0, 11):
    raise Exception("Incompatible Kaitai Struct Python API: 0.11 or later is required, but you have %s" % (kaitaistruct.__version__))

class ScimitarContainer(KaitaiStruct):
    """The wrapper around every block of a game settings archive, and around other
    compiled assets in this engine. Each one decompresses to an XML document
    describing a replication class and its members.
    
    Described separately from cxb_archive.ksy because the format is the engine's
    rather than the archive's, and appears elsewhere.
    
    Codes 0 and 1 share one decompressor at 0x10c4b70, a textbook
    lzo1x_decompress. Code 3's decompressor is a stub that returns success and
    writes nothing.
    
    Code 2 is what the archive uses, and the engine's type table calls it LZO2A.
    That name is wrong: the routine at 0x10c6b48 is an LZSS, not any LZO variant.
    The same codec compresses this game's save data, which shares this exact
    container header -- same magic, version, compression byte and chunk size, and
    the same zero-seeded Adler-32.
    
    internal/scimitar implements both directions and reproduces the reference
    archive byte for byte, so the format is settled in both directions rather than
    merely readable.
    """

    class Compression(IntEnum):
        lzo1x_1 = 0
        lzo1x_999 = 1
        lzss = 2
        lzx = 3
    def __init__(self, _io, _parent=None, _root=None):
        super(ScimitarContainer, self).__init__(_io)
        self._parent = _parent
        self._root = _root or self
        self._read()

    def _read(self):
        self.len_uncompressed = self._io.read_u4le()
        self.magic = self._io.read_bytes(8)
        if not self.magic == b"\x33\xAA\xFB\x57\x99\xFA\x04\x10":
            raise kaitaistruct.ValidationNotEqualError(b"\x33\xAA\xFB\x57\x99\xFA\x04\x10", self.magic, self._io, u"/seq/1")
        self.version = self._io.read_u2le()
        self.compression = KaitaiStream.resolve_enum(ScimitarContainer.Compression, self._io.read_u1())
        self.max_chunk_size = self._io.read_u4le()
        self.chunks = []
        i = 0
        while not self._io.is_eof():
            self.chunks.append(ScimitarContainer.Chunk(self._io, self, self._root))
            i += 1



    def _fetch_instances(self):
        pass
        for i in range(len(self.chunks)):
            pass
            self.chunks[i]._fetch_instances()


    class Chunk(KaitaiStruct):
        def __init__(self, _io, _parent=None, _root=None):
            super(ScimitarContainer.Chunk, self).__init__(_io)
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




