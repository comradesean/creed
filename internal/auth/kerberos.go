// Package auth issues the Kerberos-style tickets Quazal uses to hand a client
// from the authentication server to the secure server.
//
// The scheme is only nominally Kerberos. The client never inspects the ticket
// body: it forwards the blob to the secure server, which is also us. What
// matters is that the envelope is shaped the way the client expects.
package auth

import (
	"crypto/hmac"
	"crypto/md5"
	"crypto/rc4"
	"fmt"

	"github.com/comradesean/acb-server/internal/qtypes"
)

// Password placeholders. Quazal derives a client's key from a fixed
// placeholder rather than from any real credential, so the key depends only on
// the principal ID. Both literals are present in the PS3 binaries.
const (
	// PasswordPS3NP is used on the PlayStation 3, where identity comes from a
	// PlayStation Network ticket.
	PasswordPS3NP = "PS3NPDummyPwd"

	// PasswordUbi is used by the PC build, which authenticates against a
	// Ubisoft account instead.
	PasswordUbi = "UbiDummyPwd"

	// PasswordTracking belongs to the telemetry pseudo-user.
	PasswordTracking = "JaDe!"
)

// SessionKeyLen is the length of a Quazal session key.
const SessionKeyLen = 16

// DeriveKey computes the encryption key for a principal.
//
// The password is hashed repeatedly, with the iteration count varying by
// principal ID. The count is large enough that this is worth caching if it
// ever lands on a hot path; it does not currently.
func DeriveKey(pid uint32, password string) []byte {
	rounds := 65000 + (pid % 1024)

	sum := md5.Sum([]byte(password))
	for i := uint32(1); i < rounds; i++ {
		sum = md5.Sum(sum[:])
	}
	return sum[:]
}

// Ticket is the credential handed to a client for one server.
type Ticket struct {
	// UserPID is the principal the ticket is issued to. It selects the key
	// that encrypts the ticket.
	UserPID uint32

	// ServerPID is the principal the ticket grants access to.
	ServerPID uint32

	// SessionKey is the key the client and the target server will share.
	SessionKey []byte

	// Internal is the opaque body. The client forwards it without inspecting
	// it, so its contents are ours to choose.
	Internal []byte
}

// Encode seals the ticket for the given password placeholder.
//
// The layout is the session key, the target server's principal ID, then the
// length-prefixed body. That is RC4 encrypted under the principal's derived
// key, and an HMAC over the ciphertext is appended.
func (t *Ticket) Encode(password string) ([]byte, error) {
	if len(t.SessionKey) != SessionKeyLen {
		return nil, fmt.Errorf("auth: session key is %d bytes, want %d", len(t.SessionKey), SessionKeyLen)
	}

	plain := qtypes.NewWriter().
		Raw(t.SessionKey).
		U32(t.ServerPID).
		Buffer(t.Internal).
		Bytes()

	key := DeriveKey(t.UserPID, password)

	cipher, err := rc4.NewCipher(key)
	if err != nil {
		return nil, fmt.Errorf("auth: rc4: %w", err)
	}
	sealed := make([]byte, len(plain))
	cipher.XORKeyStream(sealed, plain)

	mac := hmac.New(md5.New, key)
	mac.Write(sealed)

	return append(sealed, mac.Sum(nil)...), nil
}

// Decode reverses Encode, verifying the HMAC.
//
// The server has no need to do this in normal operation, since it issues the
// tickets it later receives, but it makes the encoding testable and lets a
// captured ticket be inspected.
func Decode(data []byte, userPID uint32, password string) (*Ticket, error) {
	if len(data) < md5.Size+SessionKeyLen {
		return nil, fmt.Errorf("auth: ticket is %d bytes, too short", len(data))
	}

	body, mac := data[:len(data)-md5.Size], data[len(data)-md5.Size:]
	key := DeriveKey(userPID, password)

	expected := hmac.New(md5.New, key)
	expected.Write(body)
	if !hmac.Equal(mac, expected.Sum(nil)) {
		return nil, fmt.Errorf("auth: ticket HMAC does not verify")
	}

	cipher, err := rc4.NewCipher(key)
	if err != nil {
		return nil, fmt.Errorf("auth: rc4: %w", err)
	}
	plain := make([]byte, len(body))
	cipher.XORKeyStream(plain, body)

	if len(plain) < SessionKeyLen {
		return nil, fmt.Errorf("auth: decrypted ticket is too short for a session key")
	}

	t := &Ticket{
		UserPID:    userPID,
		SessionKey: plain[:SessionKeyLen],
	}

	r := qtypes.NewReader(plain[SessionKeyLen:])
	if t.ServerPID, err = r.U32(); err != nil {
		return nil, fmt.Errorf("auth: reading server PID: %w", err)
	}
	if t.Internal, err = r.Buffer(); err != nil {
		return nil, fmt.Errorf("auth: reading ticket body: %w", err)
	}
	return t, nil
}
