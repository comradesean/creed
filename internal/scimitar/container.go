// Package scimitar reads and writes the compressed container that wraps each
// settings block.
//
// Every block inside a .cxb archive is one of these, and every one decodes to
// an XML document describing a replication class and its members. That the
// settings are XML rather than a packed binary layout is what makes authoring
// them feasible at all.
//
// Layout, little endian:
//
//	u32  total uncompressed size
//	u64  magic
//	u16  version
//	u8   compression
//	u32  maximum uncompressed chunk size
//	chunk[]  until the total is reached
//
// and each chunk:
//
//	u8   flag
//	u32  compressed size
//	u32  uncompressed size
//	u32  checksum
//	byte[compressed size]
package scimitar

import (
	"encoding/binary"
	"errors"
	"fmt"
)

// Magic identifies a container.
const Magic uint64 = 0x1004FA9957FBAA33

// Compression identifies how chunk payloads are stored.
type Compression uint8

// The compression byte indexes a four-entry codec table at 0x2351280, built by
// the initialiser at 0x107e4f8 and indexed with no bounds check, so a value
// above 3 reads a garbage function pointer.
//
// None of these means "stored". Storing is chosen per chunk, by a flag of zero,
// which bypasses the codec entirely -- so a container full of stored chunks
// never invokes whichever codec this names.
const (
	// CompressionLZO1X1 and CompressionLZO1X999 share one decompressor at
	// 0x10c4b70, a textbook lzo1x_decompress.
	CompressionLZO1X1   Compression = 0
	CompressionLZO1X999 Compression = 1

	// CompressionLZO2A is what the reference archive uses, and Compress and
	// Decompress in lzss.go implement it. The name is the engine's own label
	// and it is misleading: the routine at 0x10c6b48 is not an LZO variant but
	// an LZSS, whose token layout lzss.go's header describes.
	CompressionLZO2A Compression = 2

	// CompressionLZX names a codec whose decompressor at 0x9d9d58 is a stub:
	// it returns success and writes nothing. Declaring it would silently yield
	// empty blocks.
	CompressionLZX Compression = 3
)

// DefaultChunkSize is the maximum uncompressed chunk size the game uses.
const DefaultChunkSize = 0x8000

// headerSize is the fixed part before the first chunk.
const headerSize = 4 + 8 + 2 + 1 + 4

// chunkHeaderSize is the fixed part before a COMPRESSED chunk's payload.
//
// A stored chunk's header is shorter, and this is the detail that matters most
// when writing one: ReadChunkHeader at 0x1074cf4 branches on the flag byte and
// reads three u32 only when it is non-zero. For a stored chunk it reads a
// single u32 size, then synthesises a checksum of zero and sets the compressed
// length equal to the uncompressed one. There is no checksum on the wire.
const (
	chunkHeaderSize       = 1 + 4 + 4 + 4
	storedChunkHeaderSize = 1 + 4
)

// ErrMalformed means the bytes are not a container.
var ErrMalformed = errors.New("scimitar: malformed container")

// Header is a container's fixed prefix.
type Header struct {
	TotalSize   uint32
	Version     uint16
	Compression Compression
	ChunkSize   uint32
}

// Chunk is one piece of the payload.
type Chunk struct {
	// Flag selects the payload's form: zero means stored, anything else means
	// compressed with the declared codec. The client's ReadChunkHeader at
	// 0x1074cf4 branches on it, and the header's shape changes with it too --
	// see chunkHeaderSize. Every chunk in the reference archive carries a 1.
	Flag uint8

	// Checksum is a zero-seeded Adler-32 over the compressed bytes -- see
	// Adler32 in adler.go, a transcription of the client's lzo_adler32 at
	// 0x10c6e9c called with an initial value of zero. BuildCompressed writes
	// it; a stored chunk has no checksum on the wire at all.
	Checksum uint32

	Data []byte
	Size uint32
}

// Container is a decoded container.
type Container struct {
	Header Header
	Chunks []Chunk
}

// ParseHeader reads a container's framing without touching the payloads, so a
// compressed container can still be inspected.
func ParseHeader(data []byte) (*Container, error) {
	if len(data) < headerSize {
		return nil, fmt.Errorf("%w: %d bytes is too short for a header", ErrMalformed, len(data))
	}

	if got := binary.LittleEndian.Uint64(data[4:12]); got != Magic {
		return nil, fmt.Errorf("%w: magic is %#016x, want %#016x", ErrMalformed, got, Magic)
	}

	c := &Container{Header: Header{
		TotalSize:   binary.LittleEndian.Uint32(data[0:4]),
		Version:     binary.LittleEndian.Uint16(data[12:14]),
		Compression: Compression(data[14]),
		ChunkSize:   binary.LittleEndian.Uint32(data[15:19]),
	}}

	pos := headerSize
	var recovered uint32
	for recovered < c.Header.TotalSize {
		if pos >= len(data) {
			return nil, fmt.Errorf("%w: truncated chunk header at %d", ErrMalformed, pos)
		}

		// The flag chooses the header's shape, as it does in the client at
		// 0x1074cf4: a stored chunk carries one length and no checksum.
		var (
			ch         = Chunk{Flag: data[pos]}
			compressed int
		)
		if ch.Flag == 0 {
			if pos+storedChunkHeaderSize > len(data) {
				return nil, fmt.Errorf("%w: truncated stored chunk header at %d", ErrMalformed, pos)
			}
			ch.Size = binary.LittleEndian.Uint32(data[pos+1 : pos+5])
			compressed = int(ch.Size)
			pos += storedChunkHeaderSize
		} else {
			if pos+chunkHeaderSize > len(data) {
				return nil, fmt.Errorf("%w: truncated chunk header at %d", ErrMalformed, pos)
			}
			ch.Size = binary.LittleEndian.Uint32(data[pos+5 : pos+9])
			ch.Checksum = binary.LittleEndian.Uint32(data[pos+9 : pos+13])
			compressed = int(binary.LittleEndian.Uint32(data[pos+1 : pos+5]))
			pos += chunkHeaderSize
		}

		if pos+compressed > len(data) {
			return nil, fmt.Errorf("%w: chunk payload runs past the end", ErrMalformed)
		}
		ch.Data = data[pos : pos+compressed]
		pos += compressed

		recovered += ch.Size
		c.Chunks = append(c.Chunks, ch)
	}
	return c, nil
}

// Build wraps a payload in a container whose chunks are all stored.
//
// compression is what the header DECLARES, which is not the same as what the
// chunks use. Storing is chosen per chunk by a flag of zero, and a stored chunk
// bypasses the codec entirely, so the declared codec applies only to chunks
// that are compressed -- of which this writer produces none.
//
// That distinction was got wrong here once, and it is worth stating plainly:
// this used to refuse LZO2A on the grounds that no compressor exists, and so
// every archive we built declared LZO1X_1 while containing nothing compressed.
// A container that names one codec and holds no chunk that uses it is
// internally inconsistent, whatever the client makes of it. Declare what the
// reference archive declares.
func Build(payload []byte, compression Compression) ([]byte, error) {
	if compression > CompressionLZX {
		return nil, fmt.Errorf("scimitar: compression %d is past the codec table; "+
			"the client indexes it without a bounds check and would call a garbage pointer", compression)
	}

	sizeHint := len(payload) + headerSize + storedChunkHeaderSize*4
	out := buildFrame(payload, compression, sizeHint, func(out, piece []byte) []byte {
		// A stored chunk: the flag, one length, and the bytes. Nothing else.
		//
		// This used to write the full thirteen-byte compressed header with a
		// zero flag, which the client does not read -- it would take our
		// uncompressed length and checksum as the first eight bytes of the
		// payload and run off the end of the block. Every stored chunk written
		// before this was malformed.
		out = append(out, 0)
		out = binary.LittleEndian.AppendUint32(out, uint32(len(piece)))
		return append(out, piece...)
	})

	// An empty payload still needs a container, but has no chunks at all.
	return out, nil
}

// BuildCompressed wraps a payload in a container whose chunks are compressed,
// which is what the game itself produces.
func BuildCompressed(payload []byte) ([]byte, error) {
	out := buildFrame(payload, CompressionLZO2A, len(payload)/2+headerSize, func(out, piece []byte) []byte {
		packed := Compress(piece)

		out = append(out, 1)
		out = binary.LittleEndian.AppendUint32(out, uint32(len(packed)))
		out = binary.LittleEndian.AppendUint32(out, uint32(len(piece)))
		out = binary.LittleEndian.AppendUint32(out, Adler32(packed))
		return append(out, packed...)
	})
	return out, nil
}

// buildFrame writes the framing both builders share -- the fixed header, then
// the payload cut into DefaultChunkSize pieces exactly as the game cuts it, so
// the only thing that differs from a real archive is what emit writes for each
// piece. emit appends one whole chunk, header and payload, and returns out.
func buildFrame(payload []byte, compression Compression, sizeHint int, emit func(out, piece []byte) []byte) []byte {
	out := make([]byte, 0, sizeHint)
	out = binary.LittleEndian.AppendUint32(out, uint32(len(payload)))
	out = binary.LittleEndian.AppendUint64(out, Magic)
	out = binary.LittleEndian.AppendUint16(out, 1)
	out = append(out, byte(compression))
	out = binary.LittleEndian.AppendUint32(out, DefaultChunkSize)

	for offset := 0; offset < len(payload); {
		end := offset + DefaultChunkSize
		if end > len(payload) {
			end = len(payload)
		}
		out = emit(out, payload[offset:end])
		offset = end
	}
	return out
}

// Payload returns the uncompressed contents.
func (c *Container) Payload() ([]byte, error) {
	out := make([]byte, 0, c.Header.TotalSize)
	for i, ch := range c.Chunks {
		if ch.Flag == 0 {
			out = append(out, ch.Data...)
			continue
		}
		expanded, err := Decompress(ch.Data, int(ch.Size))
		if err != nil {
			return nil, fmt.Errorf("chunk %d: %w", i, err)
		}
		out = append(out, expanded...)
	}
	return out, nil
}
