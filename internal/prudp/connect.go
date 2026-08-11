package prudp

import (
	"crypto/rc4"
	"encoding/binary"
	"fmt"
)

// This file gives the CONNECT payload named structure rather than parsing it
// inline. Every field below is a field in the eventual Kaitai description, so
// the two stay in step.

// ConnectPayload is the body of a CONNECT packet on the secure stream.
//
// Observed on the wire as, for example:
//
//	10000000                          ticket body length, 16
//	4f5eadd9 9ccdbbbf 147c6126 888e9a0b   ticket body
//	1c000000                          sealed length, 28
//	86315479 8ea31eeb 239ef6c9         ciphertext, 12 bytes
//	e3e945ca 6b4bca44 3816dfdc bcf5b48d   HMAC, 16 bytes
//
// The declared sealed length counts the HMAC, so the ciphertext is sixteen
// bytes shorter than it claims.
type ConnectPayload struct {
	// TicketBody is the opaque blob the client received inside its ticket and
	// forwarded without inspecting. It is meant for the service being
	// connected to, and is where a server can stash what it needs to
	// reconstruct the session.
	TicketBody []byte

	// SealedLen is the length field as it appeared, including the HMAC.
	SealedLen uint32

	// Ciphertext is the RC4-encrypted challenge, encrypted under the session
	// key from the ticket.
	Ciphertext []byte

	// HMAC covers the ciphertext.
	HMAC []byte
}

// ConnectChallenge is what the ciphertext decrypts to.
type ConnectChallenge struct {
	// PrincipalID is who the client claims to be.
	PrincipalID uint32

	// ConnectionID is the client's identifier for this connection.
	ConnectionID uint32

	// Challenge is a nonce the server must answer with Challenge+1, proving it
	// holds the session key.
	Challenge uint32
}

// Answer is the value the server must return to satisfy the challenge.
func (c *ConnectChallenge) Answer() uint32 { return c.Challenge + 1 }

// hmacLen is the length of the trailing HMAC on the sealed challenge.
const hmacLen = 16

// ParseConnectPayload splits a CONNECT payload into its parts without
// decrypting anything, so it can be inspected without holding the key.
func ParseConnectPayload(data []byte, order binary.ByteOrder) (*ConnectPayload, error) {
	pos := 0

	read32 := func(what string) (uint32, error) {
		if pos+4 > len(data) {
			return 0, fmt.Errorf("prudp: CONNECT payload truncated reading %s", what)
		}
		v := order.Uint32(data[pos : pos+4])
		pos += 4
		return v, nil
	}

	ticketLen, err := read32("ticket body length")
	if err != nil {
		return nil, err
	}
	if pos+int(ticketLen) > len(data) {
		return nil, fmt.Errorf("prudp: ticket body length %d exceeds payload of %d", ticketLen, len(data))
	}

	p := &ConnectPayload{TicketBody: data[pos : pos+int(ticketLen)]}
	pos += int(ticketLen)

	if p.SealedLen, err = read32("sealed length"); err != nil {
		return nil, err
	}
	if p.SealedLen < hmacLen {
		return nil, fmt.Errorf("prudp: sealed length %d is too small to contain its HMAC", p.SealedLen)
	}

	cipherLen := int(p.SealedLen) - hmacLen
	if pos+cipherLen > len(data) {
		return nil, fmt.Errorf("prudp: sealed length %d exceeds payload of %d", p.SealedLen, len(data))
	}
	p.Ciphertext = data[pos : pos+cipherLen]
	pos += cipherLen

	// The HMAC is whatever remains, which is normally exactly sixteen bytes.
	if pos+hmacLen <= len(data) {
		p.HMAC = data[pos : pos+hmacLen]
	}
	return p, nil
}

// Open decrypts the challenge under a session key.
func (p *ConnectPayload) Open(sessionKey []byte, order binary.ByteOrder) (*ConnectChallenge, error) {
	cipher, err := rc4.NewCipher(sessionKey)
	if err != nil {
		return nil, fmt.Errorf("prudp: rc4: %w", err)
	}

	plain := make([]byte, len(p.Ciphertext))
	cipher.XORKeyStream(plain, p.Ciphertext)

	if len(plain) < 12 {
		return nil, fmt.Errorf("prudp: decrypted challenge is %d bytes, want at least 12", len(plain))
	}
	return &ConnectChallenge{
		PrincipalID:  order.Uint32(plain[0:4]),
		ConnectionID: order.Uint32(plain[4:8]),
		Challenge:    order.Uint32(plain[8:12]),
	}, nil
}

// EncodeChallengeAnswer builds the CONNECT reply payload: a length-prefixed
// 32-bit answer.
func EncodeChallengeAnswer(answer uint32, order binary.ByteOrder) []byte {
	out := make([]byte, 8)
	order.PutUint32(out[0:4], 4)
	order.PutUint32(out[4:8], answer)
	return out
}

func (p *ConnectPayload) String() string {
	return fmt.Sprintf("ConnectPayload{ticketBody=%d bytes, sealed=%d (cipher=%d, hmac=%d)}",
		len(p.TicketBody), p.SealedLen, len(p.Ciphertext), len(p.HMAC))
}
