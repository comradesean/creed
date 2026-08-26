package qtypes

import "time"

// PackDateTime encodes a time as a Quazal DateTime, the wire form every
// timestamp the protocols carry takes -- news publication dates, invitation
// creation times, statistics submission times. It is a single 64-bit value
// with the calendar fields bit-packed rather than an offset from an epoch:
//
//	bits 0-5   second
//	bits 6-11  minute
//	bits 12-16 hour
//	bits 17-21 day of month
//	bits 22-25 month
//	bits 26+   year
//
// The value is written with Writer.U64.
func PackDateTime(t time.Time) uint64 {
	return uint64(t.Second()) |
		uint64(t.Minute())<<6 |
		uint64(t.Hour())<<12 |
		uint64(t.Day())<<17 |
		uint64(int(t.Month()))<<22 |
		uint64(t.Year())<<26
}

// UnpackDateTime reads back what PackDateTime wrote.
//
// The packing is calendar fields rather than an offset, so the inverse is
// exact for anything that went through it and there is no epoch to lose. The
// time is built in UTC because the packed value carries no zone -- the client
// never sent one, and inventing the server's own would make the same stored
// number read differently on two machines.
//
// Zero reads back as the zero time, which is what an unset date is stored as:
// month zero is not a date, and time.Date would otherwise roll it into
// December of the previous year.
func UnpackDateTime(v uint64) time.Time {
	if v == 0 {
		return time.Time{}
	}
	return time.Date(
		int(v>>26),
		time.Month((v>>22)&0xF),
		int((v>>17)&0x1F),
		int((v>>12)&0x1F),
		int((v>>6)&0x3F),
		int(v&0x3F),
		0, time.UTC)
}
