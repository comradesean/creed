package auth

import (
	"crypto/aes"
	"crypto/cipher"
	"crypto/rand"
	"encoding/binary"
	"errors"
	"fmt"
	"time"
)

// ErrTicketExpired marks a body that was sealed by this server and has simply
// aged past its lifetime, as opposed to one that does not authenticate at all.
//
// The two mean different things to whoever is reading the log: a body that
// fails to authenticate is what every outstanding ticket turns into when the
// server restarts and regenerates its secret, while an expired one was ours
// all along and the client sat on it for longer than TicketLifetime. Neither
// is refused any differently -- this exists so the difference can be named.
var ErrTicketExpired = errors.New("auth: ticket expired")

// ServiceData is what the ticket's opaque body carries.
//
// A Kerberos ticket has two audiences. The client can read the outer envelope,
// which is encrypted under its own derived key, and takes the session key from
// it. The body is meant for the service the client is being introduced to, and
// the client simply forwards it without looking inside.
//
// Quazal servers in the wild put a captured constant here, because the client
// never inspects it. Carrying the session key instead is what makes the
// handover actually work across two processes, or in our case across two UDP
// ports with independent state: the secure server recovers the session key from
// the blob the client hands it, rather than having to have witnessed the login.
type ServiceData struct {
	// PID is the principal the ticket was issued to.
	PID uint32

	// SessionKey is the key the client will encrypt its challenge with.
	SessionKey []byte

	// Expires is when the ticket stops being accepted.
	Expires time.Time
}

// Sealer seals and opens service data under a server-held secret.
//
// The secret never leaves the server, so the body is opaque to the client in
// fact and not merely by convention.
type Sealer struct {
	aead cipher.AEAD
}

// NewSealer creates a Sealer with a freshly generated secret.
//
// Regenerating the secret on every start invalidates every ticket already
// issued, so a client mid-handover between the two ports is stranded. Prefer
// NewSealerWithSecret over a persisted key; this remains for when there is
// nowhere to persist one.
func NewSealer() (*Sealer, error) {
	secret, err := NewSecret(32)
	if err != nil {
		return nil, err
	}
	return NewSealerWithSecret(secret)
}

// NewSecret returns n random bytes, for a caller that wants to persist the
// secret rather than let it die with the process.
func NewSecret(n int) ([]byte, error) {
	secret := make([]byte, n)
	if _, err := rand.Read(secret); err != nil {
		return nil, fmt.Errorf("auth: generating server secret: %w", err)
	}
	return secret, nil
}

// NewSealerWithSecret creates a Sealer from a 32-byte secret.
func NewSealerWithSecret(secret []byte) (*Sealer, error) {
	if len(secret) != 32 {
		return nil, fmt.Errorf("auth: secret is %d bytes, want 32", len(secret))
	}
	block, err := aes.NewCipher(secret)
	if err != nil {
		return nil, fmt.Errorf("auth: aes: %w", err)
	}
	aead, err := cipher.NewGCM(block)
	if err != nil {
		return nil, fmt.Errorf("auth: gcm: %w", err)
	}
	return &Sealer{aead: aead}, nil
}

// Seal encodes and encrypts service data.
func (s *Sealer) Seal(d *ServiceData) ([]byte, error) {
	if len(d.SessionKey) != SessionKeyLen {
		return nil, fmt.Errorf("auth: session key is %d bytes, want %d", len(d.SessionKey), SessionKeyLen)
	}

	plain := make([]byte, 0, 4+8+SessionKeyLen)
	plain = binary.LittleEndian.AppendUint32(plain, d.PID)
	plain = binary.LittleEndian.AppendUint64(plain, uint64(d.Expires.Unix()))
	plain = append(plain, d.SessionKey...)

	nonce := make([]byte, s.aead.NonceSize())
	if _, err := rand.Read(nonce); err != nil {
		return nil, fmt.Errorf("auth: generating nonce: %w", err)
	}
	return s.aead.Seal(nonce, nonce, plain, nil), nil
}

// Open decrypts and validates service data.
func (s *Sealer) Open(data []byte) (*ServiceData, error) {
	n := s.aead.NonceSize()
	if len(data) < n {
		return nil, fmt.Errorf("auth: sealed data is %d bytes, too short", len(data))
	}

	plain, err := s.aead.Open(nil, data[:n], data[n:], nil)
	if err != nil {
		// This is the expected failure when a client presents a ticket from a
		// previous run of the server.
		return nil, fmt.Errorf("auth: sealed data does not authenticate: %w", err)
	}
	if len(plain) != 4+8+SessionKeyLen {
		return nil, fmt.Errorf("auth: sealed data is %d bytes, want %d", len(plain), 4+8+SessionKeyLen)
	}

	d := &ServiceData{
		PID:        binary.LittleEndian.Uint32(plain[0:4]),
		Expires:    time.Unix(int64(binary.LittleEndian.Uint64(plain[4:12])), 0),
		SessionKey: plain[12:],
	}
	if time.Now().After(d.Expires) {
		return nil, fmt.Errorf("%w at %s", ErrTicketExpired, d.Expires.Format(time.RFC3339))
	}
	return d, nil
}

// TicketLifetime is how long an issued ticket stays valid. It only has to
// cover the gap between logging in and connecting to the secure server.
const TicketLifetime = 10 * time.Minute
