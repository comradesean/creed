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

const (
	// CompressionNone is the hypothesis that a chunk can be stored verbatim.
	// Every chunk in the reference archive is LZO2A, so this is unconfirmed;
	// see Chunk.Flag.
	CompressionNone Compression = 0

	// CompressionLZO2A is what the reference archive uses. No Go implementation
	// of LZO2A exists, so this package can read the framing of such a container
	// but not its payloads.
	CompressionLZO2A Compression = 2
)

// DefaultChunkSize is the maximum uncompressed chunk size the game uses.
const DefaultChunkSize = 0x8000

// headerSize is the fixed part before the first chunk.
const headerSize = 4 + 8 + 2 + 1 + 4

// chunkHeaderSize is the fixed part before a chunk's payload.
const chunkHeaderSize = 1 + 4 + 4 + 4

// ErrMalformed means the bytes are not a container.
var ErrMalformed = errors.New("scimitar: malformed container")

// ErrCompressed means the payload needs a decompressor we do not have.
var ErrCompressed = errors.New("scimitar: payload is LZO2A compressed")

// Header is a container's fixed prefix.
type Header struct {
	TotalSize   uint32
	Version     uint16
	Compression Compression
	ChunkSize   uint32
}

// Chunk is one piece of the payload.
type Chunk struct {
	// Flag is 1 on every chunk in the reference archive. Whether 0 selects a
	// stored payload is the open question this package exists to test.
	Flag uint8

	// Checksum is a four-byte value that is not CRC-32, Adler-32, or a byte sum
	// of either form of the data. Whether the client verifies it is unknown, so
	// it is preserved on read and written as zero.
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
		if pos+chunkHeaderSize > len(data) {
			return nil, fmt.Errorf("%w: truncated chunk header at %d", ErrMalformed, pos)
		}
		ch := Chunk{
			Flag:     data[pos],
			Checksum: binary.LittleEndian.Uint32(data[pos+9 : pos+13]),
			Size:     binary.LittleEndian.Uint32(data[pos+5 : pos+9]),
		}
		compressed := int(binary.LittleEndian.Uint32(data[pos+1 : pos+5]))
		pos += chunkHeaderSize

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

// Build wraps a payload in a container, storing it uncompressed.
//
// Whether the client accepts a stored chunk is the point of this function. If
// it does, settings can be authored freely, because no LZO2A compressor is
// needed to produce them.
func Build(payload []byte, compression Compression) ([]byte, error) {
	if compression == CompressionLZO2A {
		return nil, fmt.Errorf("scimitar: cannot compress; no LZO2A implementation")
	}

	out := make([]byte, 0, len(payload)+headerSize+chunkHeaderSize*4)
	out = binary.LittleEndian.AppendUint32(out, uint32(len(payload)))
	out = binary.LittleEndian.AppendUint64(out, Magic)
	out = binary.LittleEndian.AppendUint16(out, 1)
	out = append(out, byte(compression))
	out = binary.LittleEndian.AppendUint32(out, DefaultChunkSize)

	// Chunk exactly as the game does, so the only thing that differs from a
	// real archive is whether the payload is compressed.
	for offset := 0; offset < len(payload); {
		end := offset + DefaultChunkSize
		if end > len(payload) {
			end = len(payload)
		}
		piece := payload[offset:end]

		// Flag zero is the stored hypothesis; the compressed size equals the
		// uncompressed size when nothing is compressed.
		out = append(out, 0)
		out = binary.LittleEndian.AppendUint32(out, uint32(len(piece)))
		out = binary.LittleEndian.AppendUint32(out, uint32(len(piece)))
		out = binary.LittleEndian.AppendUint32(out, 0)
		out = append(out, piece...)

		offset = end
	}

	// An empty payload still needs a container, but has no chunks at all.
	return out, nil
}

// Payload returns the uncompressed contents, if they can be recovered.
func (c *Container) Payload() ([]byte, error) {
	out := make([]byte, 0, c.Header.TotalSize)
	for i, ch := range c.Chunks {
		if ch.Flag != 0 && c.Header.Compression == CompressionLZO2A {
			return nil, fmt.Errorf("%w: chunk %d", ErrCompressed, i)
		}
		out = append(out, ch.Data...)
	}
	return out, nil
}
