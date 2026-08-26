package uplay

import "testing"

// The profile page shows what the player saved, and nothing else.
//
// Every one of these fields was once a constant invented here -- the online ID
// standing in for a first name, an empty last name, a date picked to clear the
// overlay's suspected age gate, a gender letter picked for no reason. The edit
// pages write all of them now, so an invented value would overwrite the
// player's own with something that looks equally real.
func TestStoredProfileFieldsAreServed(t *testing.T) {
	cases := []struct {
		name   string
		stored map[string]string
		want   storedProfile
	}{
		{
			name:   "nothing set is nothing served",
			stored: map[string]string{},
			want:   storedProfile{},
		},
		{
			name: "what the player saved",
			stored: map[string]string{
				"firstname":   "Sean",
				"lastname":    "Streight",
				"gender":      "M",
				"dateofbirth": "01-01-1980",
				"quote":       "noogles",
				"avatar":      "icon_42",
				"timezone":    "UTC",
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
			name:   "the spelling the other page posts",
			stored: map[string]string{"FirstName": "Sean", "DateOfBirth": "27-09-2001"},
			want: storedProfile{
				FirstName: "Sean",
				BirthDate: "2001-09-27T00:00:00",
			},
		},
		{
			name:   "a date that is not one is not passed through",
			stored: map[string]string{"dateofbirth": "1980-01-01"},
			want:   storedProfile{},
		},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			var got storedProfile
			got.Avatar = firstOf(tc.stored, "avatar", "Avatar")
			got.Quote = firstOf(tc.stored, "quote", "Quote")
			got.FirstName = firstOf(tc.stored, "firstname", "FirstName")
			got.LastName = firstOf(tc.stored, "lastname", "LastName")
			got.Gender = firstOf(tc.stored, "gender", "Gender")
			got.Timezone = firstOf(tc.stored, "timezone", "Timezone")
			got.BirthDate = birthDateOnTheWire(firstOf(tc.stored, "dateofbirth", "DateOfBirth", "birthdate", "BirthDate"))

			if got != tc.want {
				t.Errorf("profile = %+v, want %+v", got, tc.want)
			}
		})
	}
}
