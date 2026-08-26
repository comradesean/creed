package qtypes

import (
	"testing"
	"time"
)

// The packing is calendar fields rather than an offset, so unpacking is exact
// and there is no epoch to lose. Anything stored as a packed date has to come
// back as the date that went in, or a birthday the player entered would read
// back as a different one.
func TestDateTimeRoundTrips(t *testing.T) {
	cases := []struct {
		name string
		when time.Time
	}{
		{"a birthday as the edit page posts it", time.Date(1980, time.January, 1, 0, 0, 0, 0, time.UTC)},
		{"a leap day", time.Date(2004, time.February, 29, 0, 0, 0, 0, time.UTC)},
		{"every field at once", time.Date(2010, time.November, 16, 23, 59, 58, 0, time.UTC)},
		{"midnight, which packs to fewer bits than it looks", time.Date(2001, time.September, 27, 0, 0, 0, 0, time.UTC)},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			if got := UnpackDateTime(PackDateTime(tc.when)); !got.Equal(tc.when) {
				t.Errorf("round trip gave %s, want %s", got, tc.when)
			}
		})
	}
}

// Zero is how an unset date is stored, and it has to read back as unset rather
// than as a date. Month zero is not a month: time.Date would roll it into
// December of the previous year and invent a birthday nobody gave.
func TestUnpackingZeroIsTheZeroTime(t *testing.T) {
	if got := UnpackDateTime(0); !got.IsZero() {
		t.Errorf("zero unpacked to %s", got)
	}
}

// Each field has to come out of the bits it went into. A packed value assembled
// by hand catches a shift that is wrong in both directions, which a round trip
// through this package's own packer cannot.
func TestUnpackReadsEachField(t *testing.T) {
	const packed = uint64(2010)<<26 | uint64(11)<<22 | uint64(16)<<17 |
		uint64(23)<<12 | uint64(59)<<6 | uint64(58)

	got := UnpackDateTime(packed)
	want := time.Date(2010, time.November, 16, 23, 59, 58, 0, time.UTC)
	if !got.Equal(want) {
		t.Errorf("unpacked to %s, want %s", got, want)
	}
	if got.Location() != time.UTC {
		t.Errorf("unpacked into %s; the packed value carries no zone", got.Location())
	}
}
