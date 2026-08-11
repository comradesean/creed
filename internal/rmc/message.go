// Package rmc implements Quazal's Remote Method Call layer, which rides on top
// of PRUDP and carries the actual service calls.
//
// A message is a length-prefixed blob:
//
//	u32 size          length of everything that follows
//	u8  protocol      bit 7 set on requests; low 7 bits are the protocol,
//	                  or 0x7F to indicate a 16-bit protocol ID follows
//	u16 protocol      only when the low 7 bits were 0x7F
//
// then, for a request:
//
//	u32 callID
//	u32 methodID
//	... parameters
//
// and for a response:
//
//	u8  success
//	u32 callID        on success
//	u32 methodID|0x8000
//	... results
//
//	u32 errorCode     on failure
//	u32 callID
//
// The call ID lets the client match a response to the request that produced
// it, and the 0x8000 bit distinguishes a method's response from its request.
package rmc

import (
	"encoding/binary"
	"errors"
	"fmt"
)

// escapeProtocol is the value in the low seven bits of the protocol byte that
// means "the real protocol ID follows as 16 bits".
const escapeProtocol = 0x7F

// responseMethodBit is set on the method ID in a success response.
const responseMethodBit = 0x8000

var (
	// ErrShortMessage means the buffer ended mid-message.
	ErrShortMessage = errors.New("rmc: short message")

	// ErrSizeMismatch means the length prefix disagreed with the buffer.
	ErrSizeMismatch = errors.New("rmc: size prefix does not match buffer")
)

// Message is a decoded RMC request or response.
type Message struct {
	Protocol  ProtocolID
	IsRequest bool

	CallID   uint32
	MethodID uint32

	// Success and ErrorCode apply to responses only.
	Success   bool
	ErrorCode uint32

	// Body is the parameter or result data following the header.
	Body []byte
}

func (m *Message) String() string {
	kind := "response"
	if m.IsRequest {
		kind = "request"
	}
	s := fmt.Sprintf("%s.%d %s callID=%d", m.Protocol, m.MethodID, kind, m.CallID)
	if !m.IsRequest && !m.Success {
		s += fmt.Sprintf(" error=%#08x", m.ErrorCode)
	}
	return s
}

// Codec encodes and decodes RMC messages. The byte order must match the one
// used by the PRUDP layer.
type Codec struct {
	ByteOrder binary.ByteOrder
}

// NewCodec returns a Codec using the given byte order, defaulting to little
// endian when nil.
func NewCodec(order binary.ByteOrder) *Codec {
	if order == nil {
		order = binary.LittleEndian
	}
	return &Codec{ByteOrder: order}
}

// Decode parses an RMC message from a PRUDP payload.
func (c *Codec) Decode(data []byte) (*Message, error) {
	if len(data) < 5 {
		return nil, fmt.Errorf("%w: %d bytes", ErrShortMessage, len(data))
	}

	size := c.ByteOrder.Uint32(data[:4])
	body := data[4:]
	if int(size) != len(body) {
		return nil, fmt.Errorf("%w: prefix says %d, have %d", ErrSizeMismatch, size, len(body))
	}

	m := &Message{}
	pos := 0

	protoByte := body[pos]
	pos++
	m.IsRequest = protoByte&0x80 != 0

	if protoByte&0x7F == escapeProtocol {
		if len(body) < pos+2 {
			return nil, fmt.Errorf("%w: truncated extended protocol ID", ErrShortMessage)
		}
		m.Protocol = ProtocolID(c.ByteOrder.Uint16(body[pos : pos+2]))
		pos += 2
	} else {
		m.Protocol = ProtocolID(protoByte & 0x7F)
	}

	need := func(n int) error {
		if len(body) < pos+n {
			return fmt.Errorf("%w: truncated %s header", ErrShortMessage, m.Protocol)
		}
		return nil
	}

	if m.IsRequest {
		if err := need(8); err != nil {
			return nil, err
		}
		m.CallID = c.ByteOrder.Uint32(body[pos : pos+4])
		m.MethodID = c.ByteOrder.Uint32(body[pos+4 : pos+8])
		pos += 8
		m.Success = true
	} else {
		if err := need(1); err != nil {
			return nil, err
		}
		m.Success = body[pos] == 1
		pos++

		if err := need(8); err != nil {
			return nil, err
		}
		if m.Success {
			m.CallID = c.ByteOrder.Uint32(body[pos : pos+4])
			m.MethodID = c.ByteOrder.Uint32(body[pos+4:pos+8]) &^ responseMethodBit
		} else {
			m.ErrorCode = c.ByteOrder.Uint32(body[pos : pos+4])
			m.CallID = c.ByteOrder.Uint32(body[pos+4 : pos+8])
		}
		pos += 8
	}

	if pos < len(body) {
		m.Body = append([]byte(nil), body[pos:]...)
	}
	return m, nil
}

// EncodeResponse builds a success response to req carrying body.
func (c *Codec) EncodeResponse(req *Message, body []byte) []byte {
	inner := c.protocolPrefix(req.Protocol, false)
	inner = append(inner, 1)
	inner = c.appendUint32(inner, req.CallID)
	inner = c.appendUint32(inner, req.MethodID|responseMethodBit)
	inner = append(inner, body...)
	return c.frame(inner)
}

// EncodeError builds a failure response to req.
//
// The client only needs the code and the call ID to fail the pending call, so
// no body is carried.
func (c *Codec) EncodeError(req *Message, code uint32) []byte {
	inner := c.protocolPrefix(req.Protocol, false)
	inner = append(inner, 0)
	inner = c.appendUint32(inner, code)
	inner = c.appendUint32(inner, req.CallID)
	return c.frame(inner)
}

// EncodeRequest builds a server-initiated request. The server calls into the
// client for notifications and for NAT probe initiation.
func (c *Codec) EncodeRequest(proto ProtocolID, callID, methodID uint32, body []byte) []byte {
	inner := c.protocolPrefix(proto, true)
	inner = c.appendUint32(inner, callID)
	inner = c.appendUint32(inner, methodID)
	inner = append(inner, body...)
	return c.frame(inner)
}

// protocolPrefix writes the protocol byte, escaping to 16 bits when the ID is
// too large to fit in seven.
func (c *Codec) protocolPrefix(proto ProtocolID, request bool) []byte {
	var requestBit byte
	if request {
		requestBit = 0x80
	}

	if proto < escapeProtocol {
		return []byte{byte(proto) | requestBit}
	}

	out := []byte{escapeProtocol | requestBit}
	return c.appendUint16(out, uint16(proto))
}

// frame prepends the length prefix.
func (c *Codec) frame(inner []byte) []byte {
	out := c.appendUint32(make([]byte, 0, len(inner)+4), uint32(len(inner)))
	return append(out, inner...)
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
