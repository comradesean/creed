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
