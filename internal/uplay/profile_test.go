package uplay

import (
	"strings"
	"testing"
	"time"

	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/store"
)

// packed is a date as the account column holds it.
func packed(year int, month time.Month, day int) uint64 {
	return qtypes.PackDateTime(time.Date(year, month, day, 0, 0, 0, 0, time.UTC))
}

// The profile page shows what the player saved, and nothing else.
//
// Every one of these fields was once a constant invented here -- the online ID
// standing in for a first name, an empty last name, a date picked to clear the
// overlay's suspected age gate, a gender letter picked for no reason. The edit
// pages write all of them now, so an invented value would overwrite the
// player's own with something that looks equally real.
func TestStoredProfileFieldsAreServed(t *testing.T) {
	cases := []struct {
		name    string
		account store.UbiAccount
		want    storedProfile
	}{
		{
			name:    "nothing set is nothing served",
			account: store.UbiAccount{},
			want:    storedProfile{},
		},
		{
			name: "what the player saved",
			account: store.UbiAccount{
				FirstName:   "Sean",
				LastName:    "Streight",
				Gender:      "M",
				DateOfBirth: packed(1980, time.January, 1),
				Quote:       "noogles",
				Avatar:      "icon_42",
				Timezone:    "UTC",
			},
			want: storedProfile{
				Avatar:    "icon_42",
				Quote:     "noogles",
				FirstName: "Sean",
				LastName:  "Streight",
				Gender:    "M",
				BirthDate: "1980-01-01T00:00:00",
				Timezone:  "UTC",
			},
		},
		{
			name:    "a date the player did set",
			account: store.UbiAccount{DateOfBirth: packed(2001, time.September, 27)},
			want:    storedProfile{BirthDate: "2001-09-27T00:00:00"},
		},
		{
			// An unset date is a real state: the console's registration screen
			// never asks for one, so this is every account until an edit.
			name:    "no date is no date, not a plausible one",
			account: store.UbiAccount{},
			want:    storedProfile{},
		},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			if got := profileOf(tc.account); got != tc.want {
				t.Errorf("profile = %+v, want %+v", got, tc.want)
			}
		})
	}
}

// The edit log must be able to answer "what did the client actually send",
// without writing down a credential.
func TestDescribeEditNamesFieldsButWithholdsCredentials(t *testing.T) {
	got := describeEdit(map[string]string{
		"avatar":   "9",
		"quote":    "noogles",
		"email":    "sean@example.test",
		"password": "hunter2a",
	})
	line := got[3].(string)

	for _, want := range []string{`avatar="9"`, `quote="noogles"`, "email=<withheld>", "password=<withheld>"} {
		if !strings.Contains(line, want) {
			t.Errorf("edit line %q is missing %q", line, want)
		}
	}
	for _, secret := range []string{"hunter2a", "sean@example.test"} {
		if strings.Contains(line, secret) {
			t.Errorf("edit line %q leaked %q", line, secret)
		}
	}
	if got[1].(int) != 4 {
		t.Errorf("count = %v, want 4", got[1])
	}
}
