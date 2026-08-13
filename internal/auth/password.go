package auth

import (
	"crypto/rand"
	"crypto/subtle"
	"encoding/base64"
	"errors"
	"fmt"
	"strings"

	"golang.org/x/crypto/argon2"
)

// Password hashing for Ubisoft accounts.
//
// This is the only real credential anywhere in the server, and it is worth
// being clear about why it can exist here and nowhere else. Quazal derives a
// client's transport key from a placeholder password compiled into the game
// plus the principal ID, so there is nothing per-player to bind a secret to at
// that layer -- see kerberos.go. The account protocol is different: the player
// types a password into the console's own sign-in screen and it arrives as a
// string. That is a real credential, so it is stored the way a real credential
// should be.
//
// A private server for a fifteen-year-old game is not a high-value target, but
// people reuse passwords, and a recoverable one here would be a password
// somewhere that matters.

// The cost parameters. RFC 9106's second recommended setting, which is meant
// for exactly this: a small memory budget on modest hardware.
const (
	argonTime    = 3
	argonMemory  = 64 * 1024 // KiB, so 64 MiB
	argonThreads = 2
	argonSaltLen = 16
	argonKeyLen  = 32
)

// ErrPasswordFormat is returned for a stored hash this build cannot read. It is
// deliberately distinct from a wrong password: one is a corrupt record and the
// other is a failed sign-in, and treating them alike would hide the first.
var ErrPasswordFormat = errors.New("auth: unrecognised password hash")

// HashPassword encodes a password for storage.
//
// The result is the PHC string format, which carries the parameters with the
// hash:
//
//	$argon2id$v=19$m=65536,t=3,p=2$<salt>$<key>
//
// That matters more than it looks. Cost parameters are raised over time, and a
// hash that does not say how it was made can only be verified by a build that
// happens to still agree with it.
//
// An empty password hashes to an empty string rather than to a valid hash of
// nothing, so that an account created without a credential cannot be signed
// into by supplying the empty string.
func HashPassword(password string) (string, error) {
	if password == "" {
		return "", nil
	}

	salt := make([]byte, argonSaltLen)
	if _, err := rand.Read(salt); err != nil {
		return "", fmt.Errorf("auth: reading salt: %w", err)
	}

	key := argon2.IDKey([]byte(password), salt, argonTime, argonMemory, argonThreads, argonKeyLen)
	return fmt.Sprintf("$argon2id$v=%d$m=%d,t=%d,p=%d$%s$%s",
		argon2.Version, argonMemory, argonTime, argonThreads,
		base64.RawStdEncoding.EncodeToString(salt),
		base64.RawStdEncoding.EncodeToString(key)), nil
}

// VerifyPassword reports whether password is the one encoded held.
//
// A false with a nil error is a wrong password. An error means the stored
// record could not be read, which is a different problem and should be logged
// rather than shown to whoever is trying to sign in.
//
// The parameters come from the record rather than from the constants above, so
// that raising the cost does not invalidate every hash already stored.
func VerifyPassword(encoded, password string) (bool, error) {
	// An account with no credential set. Nothing can match it.
	if encoded == "" {
		return false, nil
	}

	parts := strings.Split(encoded, "$")
	if len(parts) != 6 || parts[0] != "" {
		return false, ErrPasswordFormat
	}
	if parts[1] != "argon2id" {
		return false, fmt.Errorf("%w: %s", ErrPasswordFormat, parts[1])
	}

	var version int
	if _, err := fmt.Sscanf(parts[2], "v=%d", &version); err != nil || version != argon2.Version {
		return false, ErrPasswordFormat
	}

	var memory uint32
	var time uint32
	var threads uint8
	if _, err := fmt.Sscanf(parts[3], "m=%d,t=%d,p=%d", &memory, &time, &threads); err != nil {
		return false, ErrPasswordFormat
	}

	salt, err := base64.RawStdEncoding.DecodeString(parts[4])
	if err != nil {
		return false, ErrPasswordFormat
	}
	want, err := base64.RawStdEncoding.DecodeString(parts[5])
	if err != nil || len(want) == 0 {
		return false, ErrPasswordFormat
	}

	got := argon2.IDKey([]byte(password), salt, time, memory, threads, uint32(len(want)))
	return subtle.ConstantTimeCompare(got, want) == 1, nil
}
