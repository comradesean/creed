package gateway

import "testing"

// A typo must never quietly change who a connection is allowed to be.
func TestParsePrincipalMode(t *testing.T) {
	cases := []struct {
		raw  string
		want PrincipalMode
		ok   bool
	}{
		{"", PrincipalLog, true},
		{"off", PrincipalOff, true},
		{"log", PrincipalLog, true},
		{"enforce", PrincipalEnforce, true},
		{"  ENFORCE  ", PrincipalEnforce, true},
		{"Log", PrincipalLog, true},
		{"yes", PrincipalOff, false},
		{"1", PrincipalOff, false},
		{"enforced", PrincipalOff, false},
	}
	for _, tc := range cases {
		got, ok := ParsePrincipalMode(tc.raw)
		if got != tc.want || ok != tc.ok {
			t.Errorf("ParsePrincipalMode(%q) = %v, %v; want %v, %v", tc.raw, got, ok, tc.want, tc.ok)
		}
		if !ok && got == PrincipalEnforce {
			t.Errorf("ParsePrincipalMode(%q) rejected the value and still returned enforce", tc.raw)
		}
	}
}

// The CONNECT line says where an identity came from, so an operator does not
// have to work out whether the number beside it was established or asserted.
func TestPrincipalSource(t *testing.T) {
	cases := []struct {
		name       string
		opened     bool
		identified uint32
		sealed     uint32
		want       string
	}{
		{"identified by its own ticket", true, 0x10001, 0x10001, "the ticket"},
		{"the claim won over a ticket", true, 0x20002, 0x10001, "the claim, against a ticket naming another"},
		{"no ticket at all", false, 0x30003, 0, "the claim, with no ticket behind it"},
		{"nobody", false, 0, 0, "nobody"},
		{"nobody, even with a ticket", true, 0, 0x10001, "nobody"},
	}
	for _, tc := range cases {
		if got := principalSource(tc.opened, tc.identified, tc.sealed); got != tc.want {
			t.Errorf("%s: got %q, want %q", tc.name, got, tc.want)
		}
	}
}
