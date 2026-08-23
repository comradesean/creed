// Package prudp implements Quazal's PRUDP transport, the reliable datagram
// layer that carries RMC calls between the game and the server.
//
// A datagram contains one or more packets laid end to end. Each packet is a
// fixed header, a set of type-dependent fields, an optional payload and a
// one-byte checksum. Payloads on the secure stream are RC4 encrypted and may
// be zlib compressed.
//
// Two properties of the wire format are not fixed by the protocol and must
// match the title being served: the byte order of the header fields and the
// checksum base derived from the title's access key. Both live on Codec so
// they can be settled against real traffic.
package prudp

import (
	"encoding/binary"
	"errors"
	"fmt"
)

// StreamType identifies the logical stream a virtual port belongs to.
//
// The nine names are the client's own, contiguous at 0x1d31408-0x1d31468.
// Earlier revisions carried Game, RVSecure and Relay beyond them, and spelled
// stream 3 OldRVSec; none of those is attested in this binary.
type StreamType uint8

const (
	StreamUnused StreamType = iota
	StreamDO
	StreamRV
	StreamRVSec // carries RMC; payloads on this stream are encrypted
	StreamSBMGMT
	StreamNAT
	StreamSessionDiscovery
	StreamNATEcho
	StreamRouting
)

func (s StreamType) String() string {
	names := [...]string{
		"Unused", "DO", "RV", "RVSec", "SBMGMT", "NAT",
		"SessionDiscovery", "NATEcho", "Routing",
	}
	if int(s) < len(names) {
		return names[s]
	}
	return fmt.Sprintf("StreamType(%d)", uint8(s))
}

// PacketType is the packet's role in the connection lifecycle.
type PacketType uint8

const (
	TypeSyn PacketType = iota
	TypeConnect
	TypeData
	TypeDisconnect
	TypePing

	// The names above 4 are the client's own, from the packet-name jump table
	// at 0x14569e8 whose targets run 0x1456adc..0x1456b68. TypeUser was
	// previously called NATPING here, which the binary does not support.
	//
	// TypeRaw is special-cased throughout the client's transport: 0x1455e40
	// skips header serialisation for it entirely and 0x1455d00 skips the size
	// flag. We neither send nor expect any of these three, but a log that names
	// them correctly is worth more than one that guesses.
	TypeUser
	TypeRoute
	TypeRaw
)

func (t PacketType) String() string {
	names := [...]string{"SYN", "CONNECT", "DATA", "DISCONNECT", "PING", "USER", "ROUTE", "RAW"}
	if int(t) < len(names) {
		return names[t]
	}
	return fmt.Sprintf("PacketType(%d)", uint8(t))
}

// Flags is the packet flag set, stored in the upper five bits of the
// type/flags byte.
type Flags uint8

const (
	FlagAck Flags = 1 << iota
	FlagReliable
	FlagNeedAck
	FlagHasSize

	// FlagV is bit 0x80. Quazal's own packet formatter at 0x1456800 prints one
	// letter per flag -- R, A, W -- and this one as V, which is the only name
	// the binary gives it.
	//
	// It does not change a packet's layout. Its sole effect is at 0x145d338:
	// when a per-stream setting is enabled and several packets are coalesced
	// into one datagram, packets carrying this bit accumulate into a different
	// buffer from those without it. We never set it, and ignoring it on receive
	// is correct.
	FlagV
)

// Has reports whether every bit in f is set.
func (f Flags) Has(other Flags) bool { return f&other == other }

func (f Flags) String() string {
	if f == 0 {
		return "-"
	}
	var s string
	for _, e := range []struct {
		bit  Flags
		name string
	}{
		{FlagAck, "ACK"},
		{FlagReliable, "RELIABLE"},
		{FlagNeedAck, "NEED_ACK"},
		{FlagHasSize, "HAS_SIZE"},
		{FlagV, "V"},
	} {
		if f.Has(e.bit) {
			if s != "" {
				s += "|"
			}
			s += e.name
		}
	}
	return s
}

// VPort is a virtual port: a stream type paired with a port number. The client
// opens ports 14 and 15, each an independent connection with its own sequence
// and signature state. The numbers are not roles: which one the game session
// gets is a per-boot choice (the capture of 2026-08-23 09:39 shows a whole
// game session, telemetry included, running on 14 after a reconnect), so state
// must be keyed by the number observed, never by an assumed 14=telemetry,
// 15=player split.
type VPort struct {
	Type StreamType
	Port uint8
}

// DecodeVPort unpacks a virtual port byte.
func DecodeVPort(b byte) VPort {
	return VPort{Type: StreamType(b >> 4), Port: b & 0x0F}
}

// Byte packs the virtual port back into a byte.
func (v VPort) Byte() byte { return byte(v.Type)<<4 | v.Port&0x0F }

func (v VPort) String() string { return fmt.Sprintf("%s:%d", v.Type, v.Port) }

// Header sizes and limits.
const (
	// headerSize covers the fields present on every packet: both virtual
	// ports, type/flags, session ID, signature and sequence ID.
	headerSize = 10

	// MaxDatagram is a comfortable upper bound for a single UDP payload.
	MaxDatagram = 4096

	// MaxRMCPayload is the largest RMC message carried in one packet. Anything
	// longer is split into fragments, with the last one numbered zero.
	//
	// 963 is observed, not derived: retail traffic fragments at this size
	// (docs/findings-log.md), and the community PC server uses the same
	// constant (ref/acb-rdv/QuazalWV/RMC/RMC.cs, MaxRmcPayloadSize). Neither
	// 963 nor 0x3C3 appears as an immediate in the client binary -- the
	// fragmenter takes its chunk size from a virtual call that was never
	// resolved to a concrete implementation (docs/transport.md), so the limit
	// remains observation-only.
	MaxRMCPayload = 963
)

var (
	// ErrShortPacket means the buffer ended before a complete packet did.
	ErrShortPacket = errors.New("prudp: short packet")

	// ErrChecksum means the trailing checksum byte did not match.
	ErrChecksum = errors.New("prudp: checksum mismatch")
)

// Packet is a single PRUDP packet.
type Packet struct {
	Source VPort
	Dest   VPort
	Type   PacketType
	Flags  Flags

	// SessionID is the transport substream id (protos/prudp_packet.ksy calls
	// it connection_session_id) -- unrelated to quazal_types.ksy's
	// session_key.session_id, the 4-byte game-session instance id.
	SessionID  uint8
	Signature  uint32
	SequenceID uint16

	// ConnectionSignature is present on SYN and CONNECT only.
	ConnectionSignature uint32

	// PartNumber is present on DATA only. Fragments of a single RMC message
	// are numbered from one, and the last carries zero to mark the end; an
	// unfragmented message is therefore also part zero. Both directions use
	// this scheme: sendFragments emits it and gateway.reassemble expects it.
	PartNumber uint8

	// RawPayload is the payload exactly as it appeared on the wire, still
	// encrypted and compressed. It is always populated.
	RawPayload []byte

	// Payload is the decrypted, decompressed payload. It is populated by
	// Codec.Unseal and is what the RMC layer consumes.
	Payload []byte

	// Compressed records whether the sealed payload was zlib compressed, so a
	// packet can be re-encoded the way it arrived.
	Compressed bool

	// Checksum is the trailing checksum byte as read from the wire.
	Checksum uint8

	// Size is the number of bytes this packet occupied. Datagrams may carry
	// several packets back to back, so this is how the caller advances.
	Size int
}

// Codec encodes and decodes packets for one title.
type Codec struct {
	// ByteOrder is the byte order of the multi-byte header fields. Quazal uses
	// little endian on the PC build, and the PS3 build is confirmed to match:
	// a retail PS3 capture decodes fully under the little-endian codec -- its
	// encrypted payloads all recover under the confirmed RC4 key (see
	// CandidateKeys in analyze.go), and the gateway's handshake tests validate
	// a real captured SYN's checksum with this setting.
	ByteOrder binary.ByteOrder

	// ChecksumBase is added into the checksum for packets on the secure
	// stream. It is derived from the title's access key; see ChecksumBase.
	ChecksumBase byte

	// RC4Key encrypts payloads on the secure stream.
	RC4Key []byte
}

// NewCodec builds a Codec for a title from its access key, using the defaults
// that apply to Assassin's Creed Brotherhood.
func NewCodec(accessKey string, rc4Key []byte) *Codec {
	return &Codec{
		ByteOrder:    binary.LittleEndian,
		ChecksumBase: ChecksumBase(accessKey),
		RC4Key:       rc4Key,
	}
}

// Decode parses one packet from the front of data. It reads the header and
// captures the raw payload but performs no decryption, so it succeeds even
// when the key is unknown. Use Codec.Unseal to recover the plaintext.
//
// Decode does not verify the checksum; call Packet.VerifyChecksum for that.
func (c *Codec) Decode(data []byte) (*Packet, error) {
	if len(data) < headerSize+1 {
		return nil, fmt.Errorf("%w: have %d bytes, need at least %d", ErrShortPacket, len(data), headerSize+1)
	}

	p := &Packet{
		Source: DecodeVPort(data[0]),
		Dest:   DecodeVPort(data[1]),
		Type:   PacketType(data[2] & 0x07),
		Flags:  Flags(data[2] >> 3),
	}
	p.SessionID = data[3]
	p.Signature = c.ByteOrder.Uint32(data[4:8])
	p.SequenceID = c.ByteOrder.Uint16(data[8:10])

	pos := headerSize

	need := func(n int) error {
		if len(data) < pos+n {
			return fmt.Errorf("%w: %s truncated", ErrShortPacket, p.Type)
		}
		return nil
	}

	if p.Type == TypeSyn || p.Type == TypeConnect {
		if err := need(4); err != nil {
			return nil, err
		}
		p.ConnectionSignature = c.ByteOrder.Uint32(data[pos : pos+4])
		pos += 4
	}

	if p.Type == TypeData {
		if err := need(1); err != nil {
			return nil, err
		}
		p.PartNumber = data[pos]
		pos++
	}

	var payloadSize int
	if p.Flags.Has(FlagHasSize) {
		if err := need(2); err != nil {
			return nil, err
		}
		payloadSize = int(c.ByteOrder.Uint16(data[pos : pos+2]))
		pos += 2
	} else {
		// Without an explicit size the payload runs to the checksum byte.
		payloadSize = len(data) - pos - 1
		if payloadSize < 0 {
			return nil, fmt.Errorf("%w: no room for checksum", ErrShortPacket)
		}
	}

	if err := need(payloadSize + 1); err != nil {
		return nil, err
	}

	if payloadSize > 0 {
		p.RawPayload = append([]byte(nil), data[pos:pos+payloadSize]...)
	}
	pos += payloadSize

	p.Checksum = data[pos]
	pos++
	p.Size = pos

	return p, nil
}

// DecodeAll parses every packet in a datagram. Several packets may share one
// datagram, so callers that only decode the first will silently drop traffic.
func (c *Codec) DecodeAll(data []byte) ([]*Packet, error) {
	var packets []*Packet
	for offset := 0; offset < len(data); {
		p, err := c.Decode(data[offset:])
		if err != nil {
			return packets, fmt.Errorf("packet %d at offset %d: %w", len(packets), offset, err)
		}
		packets = append(packets, p)
		offset += p.Size
	}
	return packets, nil
}

// Encode serialises a packet, sealing its payload and appending the checksum.
func (c *Codec) Encode(p *Packet) ([]byte, error) {
	sealed, err := c.Seal(p)
	if err != nil {
		return nil, err
	}

	buf := make([]byte, 0, headerSize+len(sealed)+8)
	buf = append(buf,
		p.Source.Byte(),
		p.Dest.Byte(),
		byte(p.Type)&0x07|byte(p.Flags)<<3,
		p.SessionID,
	)
	buf = c.appendUint32(buf, p.Signature)
	buf = c.appendUint16(buf, p.SequenceID)

	if p.Type == TypeSyn || p.Type == TypeConnect {
		buf = c.appendUint32(buf, p.ConnectionSignature)
	}
	if p.Type == TypeData {
		buf = append(buf, p.PartNumber)
	}
	if p.Flags.Has(FlagHasSize) {
		buf = c.appendUint16(buf, uint16(len(sealed)))
	}
	buf = append(buf, sealed...)

	sum := c.Checksum(buf)
	p.Checksum = sum
	return append(buf, sum), nil
}

func (c *Codec) appendUint16(b []byte, v uint16) []byte {
	var tmp [2]byte
	c.ByteOrder.PutUint16(tmp[:], v)
	return append(b, tmp[:]...)
}

func (c *Codec) appendUint32(b []byte, v uint32) []byte {
	var tmp [4]byte
	c.ByteOrder.PutUint32(tmp[:], v)
	return append(b, tmp[:]...)
}

// VerifyChecksum reports whether the packet's trailing checksum matches the
// bytes it was decoded from.
func (c *Codec) VerifyChecksum(p *Packet, data []byte) error {
	if p.Size < 1 || len(data) < p.Size {
		return ErrShortPacket
	}
	if got := c.Checksum(data[:p.Size-1]); got != p.Checksum {
		return fmt.Errorf("%w: got %#02x, want %#02x", ErrChecksum, got, p.Checksum)
	}
	return nil
}
