package auth

import (
	"errors"
	"strings"
	"testing"
)

func TestPasswordRoundTrip(t *testing.T) {
	// The password a real registration actually carried.
	const password = "1234567a"

	encoded, err := HashPassword(password)
	if err != nil {
		t.Fatalf("hashing: %v", err)
	}
	if strings.Contains(encoded, password) {
		t.Fatal("the stored form contains the password itself")
	}

	ok, err := VerifyPassword(encoded, password)
	if err != nil {
		t.Fatalf("verifying: %v", err)
	}
	if !ok {
		t.Error("the right password did not verify")
	}
}

// A wrong password is an ordinary answer, not a failure. Reporting it as an
// error would make a failed sign-in indistinguishable from a corrupt record.
func TestWrongPasswordIsFalseNotAnError(t *testing.T) {
	encoded, err := HashPassword("1234567a")
	if err != nil {
		t.Fatalf("hashing: %v", err)
	}

	ok, err := VerifyPassword(encoded, "1234567b")
	if err != nil {
		t.Errorf("a wrong password reported an error: %v", err)
	}
	if ok {
		t.Error("a wrong password verified")
	}
}

// Two hashes of the same password must differ, or the salt is not doing its
// job and identical passwords would be visible as identical records.
func TestSaltIsPerHash(t *testing.T) {
	first, err := HashPassword("hunter2")
	if err != nil {
		t.Fatalf("hashing: %v", err)
	}
	second, err := HashPassword("hunter2")
	if err != nil {
		t.Fatalf("hashing: %v", err)
	}
	if first == second {
		t.Error("the same password hashed to the same string twice")
	}
}

// The parameters are read back out of the record rather than taken from the
// constants, so that raising the cost later does not invalidate what is stored.
func TestParametersTravelWithTheHash(t *testing.T) {
	encoded, err := HashPassword("hunter2")
	if err != nil {
		t.Fatalf("hashing: %v", err)
	}
	if !strings.HasPrefix(encoded, "$argon2id$v=19$m=65536,t=3,p=2$") {
		t.Errorf("encoded = %q, which does not carry its own parameters", encoded)
	}
}

// A record this build cannot read must say so rather than quietly answering
// "wrong password", which would look like every player forgetting theirs at
// once.
func TestAMalformedRecordIsAnError(t *testing.T) {
	for _, encoded := range []string{
		"not a hash",
		"$argon2id$v=19$m=65536,t=3,p=2$onlyfourfields",
		"$bcrypt$v=19$m=65536,t=3,p=2$c2FsdA$a2V5",
		"$argon2id$v=1$m=65536,t=3,p=2$c2FsdA$a2V5",
		"$argon2id$v=19$m=notanumber$c2FsdA$a2V5",
		"$argon2id$v=19$m=65536,t=3,p=2$!!!$a2V5",
	} {
		ok, err := VerifyPassword(encoded, "hunter2")
		if ok {
			t.Errorf("%q verified something", encoded)
		}
		if !errors.Is(err, ErrPasswordFormat) {
			t.Errorf("%q gave %v, want ErrPasswordFormat", encoded, err)
		}
	}
}

// An account with no credential set cannot be signed into, least of all by
// sending nothing.
func TestAnAccountWithNoPasswordNeverVerifies(t *testing.T) {
	encoded, err := HashPassword("")
	if err != nil {
		t.Fatalf("hashing an empty password: %v", err)
	}
	if encoded != "" {
		t.Errorf("an empty password hashed to %q, want an empty record", encoded)
	}

	for _, attempt := range []string{"", "hunter2"} {
		ok, err := VerifyPassword("", attempt)
		if err != nil {
			t.Errorf("verifying against no credential: %v", err)
		}
		if ok {
			t.Errorf("%q signed in to an account with no password", attempt)
		}
	}
}
