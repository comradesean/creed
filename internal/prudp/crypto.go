package prudp

import (
	"bytes"
	"compress/zlib"
	"crypto/rc4"
	"fmt"
	"io"
)

// transforms reports whether a packet's payload is encrypted and compressed.
//
// Handshake packets and NAT probes carry their payload in the clear: the
// former because no key has been agreed yet, the latter because they are
// handled by the transport rather than by a service.
func (p *Packet) transforms() bool {
	return p.Type != TypeSyn && p.Source.Type != StreamNAT
}

// encrypted reports whether the payload is RC4 encrypted. Only the secure
// stream is.
func (p *Packet) encrypted() bool {
	return p.Source.Type == StreamOldRVSec
}

// Unseal decrypts and decompresses p.RawPayload into p.Payload.
//
// It is separate from Decode so that traffic can be captured and inspected
// before the key is known.
func (c *Codec) Unseal(p *Packet) error {
	if len(p.RawPayload) == 0 || !p.transforms() {
		p.Payload = p.RawPayload
		p.Compressed = false
		return nil
	}

	body := p.RawPayload
	if p.encrypted() {
		var err error
		if body, err = c.rc4(body); err != nil {
			return err
		}
	}

	// The leading byte records how many times the payload was compressed.
	// Zero means it is stored as-is; anything else means one zlib stream.
	count := body[0]
	body = body[1:]
	p.Compressed = count != 0

	if !p.Compressed {
		p.Payload = body
		return nil
	}

	plain, err := inflate(body)
	if err != nil {
		return fmt.Errorf("prudp: decompressing payload: %w", err)
	}
	p.Payload = plain
	return nil
}

// Seal is the inverse of Unseal: it compresses and encrypts p.Payload ready
// for transmission.
func (c *Codec) Seal(p *Packet) ([]byte, error) {
	if len(p.Payload) == 0 || !p.transforms() {
		return p.Payload, nil
	}

	body := p.Payload
	prefix := byte(0)

	if p.Compressed {
		deflated, err := deflate(body)
		if err != nil {
			return nil, fmt.Errorf("prudp: compressing payload: %w", err)
		}
		// The prefix carries the compression ratio, rounded up. Only whether
		// it is non-zero matters to the receiver.
		prefix = byte(len(body) / len(deflated))
		if len(body)%len(deflated) != 0 {
			prefix++
		}
		if prefix == 0 {
			prefix = 1
		}
		body = deflated
	}

	out := make([]byte, 0, len(body)+1)
	out = append(out, prefix)
	out = append(out, body...)

	if p.encrypted() {
		return c.rc4(out)
	}
	return out, nil
}

// rc4 applies the stream cipher. RC4 is symmetric, so this both encrypts and
// decrypts. A fresh cipher is keyed per packet.
func (c *Codec) rc4(data []byte) ([]byte, error) {
	if len(c.RC4Key) == 0 {
		return nil, fmt.Errorf("prudp: no RC4 key configured")
	}
	cipher, err := rc4.NewCipher(c.RC4Key)
	if err != nil {
		return nil, fmt.Errorf("prudp: rc4: %w", err)
	}
	out := make([]byte, len(data))
	cipher.XORKeyStream(out, data)
	return out, nil
}

func inflate(data []byte) ([]byte, error) {
	r, err := zlib.NewReader(bytes.NewReader(data))
	if err != nil {
		return nil, err
	}
	defer r.Close()

	// Bound the output so a malformed or hostile stream cannot exhaust memory.
	out, err := io.ReadAll(io.LimitReader(r, MaxDatagram*64))
	if err != nil {
		return nil, err
	}
	return out, nil
}

func deflate(data []byte) ([]byte, error) {
	var buf bytes.Buffer
	w := zlib.NewWriter(&buf)
	if _, err := w.Write(data); err != nil {
		w.Close()
		return nil, err
	}
	if err := w.Close(); err != nil {
		return nil, err
	}
	return buf.Bytes(), nil
}
