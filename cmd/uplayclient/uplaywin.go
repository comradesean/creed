package main

import (
	"fmt"
	"strings"
)

// The UplayWin protocol's reply handling, as UPlayBrowser.ppu.elf implements it.
//
// The overlay's UplayWin protocol object is constructed at 0x13f0b0 and given
// the vtable at 0x4a8a88. Slot 23 of that vtable is 0x13f390, which is the
// function that walks a reply's parameters. It selects on a 16-bit identifier
// (0x13f3bc onwards) whose value is the method number with 0x8000 set, so the
// whole table below is the reply side of the protocol.
//
// Anything outside 0x8001..0x800E falls through to 0x13f828, which builds the
// error 0x80010002 and hands it to 0x2e715c. Fourteen methods exist and no
// more.
//
// Each arm reads exactly one parameter: the loops are generated with a trip
// count of one, unrolled by two (for method 11, 0x13f690 `cmpwi r3,1; bge`).
// So a UplayWin reply body carries a single value and nothing else.

// uplayWinReplyParam is what one method's reply parameter is made of, read from
// the arm of 0x13f390 that handles it.
type uplayWinReplyParam struct {
	// codec is the address of the function the arm calls per element.
	codec string
	// shape is what that function does with the bytes, where it is known.
	shape string
}

// uplayWinReplies maps a method number to the parameter its reply carries.
//
// Every entry is the branch target read out of 0x13f390. The three raw entries
// call 0x31d96c directly with element size 4, so they are a single 32-bit value
// with no framing of any kind.
var uplayWinReplies = map[uint32]uplayWinReplyParam{
	1:  {codec: "0x3f8e8c", shape: "generated composite, not decoded here"},
	2:  {codec: "0x3f9148", shape: "generated composite, not decoded here"},
	3:  {codec: "0x31d96c", shape: "one 32-bit value (element size 4, count 1) at 0x13f4e0"},
	4:  {codec: "0x31d96c", shape: "one 32-bit value (element size 4, count 1) at 0x13f564"},
	5:  {codec: "0x3f9d44", shape: "generated composite, not decoded here"},
	6:  {codec: "0x3fa014", shape: "generated composite, not decoded here"},
	7:  {codec: "0x3fa2e4", shape: "generated composite, not decoded here"},
	8:  {codec: "0x3fa5a0", shape: "generated composite, not decoded here"},
	9:  {codec: "0x3fa7f8", shape: "generated composite, not decoded here"},
	10: {codec: "0x3faab4", shape: "generated composite, not decoded here"},
	11: {codec: "0x3046c0", shape: "one String at 0x13f660"},
	12: {codec: "0x304420", shape: "one 28-byte record at 0x13f6f4"},
	13: {codec: "0x31d96c", shape: "one 32-bit value (element size 4, count 1) at 0x13f790"},
	14: {codec: "0x3fb8fc", shape: "generated composite, not decoded here"},
}

// Verdict is one acceptance decision, with the address that made it.
type Verdict struct {
	Accepted bool
	Reason   string
	Trace    []string

	// Unvalidated says how much of the body no check in the binary looked at,
	// so a pass is never mistaken for a full endorsement.
	Unvalidated int
}

func (v Verdict) String() string {
	head := "REJECT"
	if v.Accepted {
		head = "ACCEPT"
	}
	var b strings.Builder
	fmt.Fprintf(&b, "%s: %s", head, v.Reason)
	for _, t := range v.Trace {
		fmt.Fprintf(&b, "\n    %s", t)
	}
	if v.Unvalidated > 0 {
		fmt.Fprintf(&b, "\n    unvalidated beyond offset %d: no check in the binary reads these bytes", v.Unvalidated)
	}
	return b.String()
}

// CheckMethod11Reply judges a candidate reply body for UplayWin method 11 the
// way the overlay would.
//
// The body is one String and nothing else: 0x13f390 selects 0x800B at 0x13f47c,
// branches to 0x13f660, and that arm calls the string codec 0x3046c0 once.
//
// What the ELF does NOT settle, and what this tool therefore does not pretend
// to know: whether the stream 0x13f390 reads from starts at the first byte of
// the RMC response body. The dispatcher gets its selector by reading a 32-bit
// value off the same stream (0x13f3b4 calls 0x2e8a14, which is
// ReadWrite(size 4, count 1)), and the RMC header already carries the method
// number. Either the selector is a second copy of it at the head of the body,
// or the stream is a different one assembled above RMC. Pass msgIDPrefix to
// test the first reading.
func CheckMethod11Reply(body []byte, msgIDPrefix bool) Verdict {
	s := NewStream(body)

	if msgIDPrefix {
		id, ok := s.U32()
		if !ok {
			return Verdict{Reason: "the body is too short to hold the 32-bit selector 0x13f3b4 reads", Trace: s.Trace()}
		}
		if id != 0x0000800B {
			return Verdict{
				Reason: fmt.Sprintf("the selector is %#08x; 0x13f390 matches only 0x8001..0x800E and sends anything else to 0x13f828, which returns error 0x80010002", id),
				Trace:  s.Trace(),
			}
		}
		s.note("0x13f3b4: selector %#08x selects method 11 (0x13f47c branches to 0x13f660)", id)
	}

	res := s.ReadString()

	if res.LengthTruncated {
		// 0x3046c0 hands back success here, but the stream's overrun flag was
		// set at 0x309904 on the way. The code that consults that flag was not
		// located, so this is reported as a rejection with the doubt named:
		// a body this short cannot carry the parameter the arm asks for.
		return Verdict{
			Reason: "the body has fewer than the two bytes the string length needs, so the stream's overrun flag is set at 0x309904 -- note that 0x3046c0 itself returns success on this path (0x304704), and the code that reads the flag was not found",
			Trace:  s.Trace(),
		}
	}
	if !res.Accepted {
		return Verdict{
			Reason: fmt.Sprintf("the string claims %d bytes but only %d remain; 0x304738 fails the bounds check and 0x30474c returns failure", res.LengthRead, len(body)-2),
			Trace:  s.Trace(),
		}
	}

	v := Verdict{Accepted: true, Trace: s.Trace(), Unvalidated: s.Remaining()}
	v.Reason = fmt.Sprintf("the body decodes as the single String method 11's reply carries (0x13f660): %q", res.Value)

	// The length counts the terminator, so a string of n characters arrives as
	// n+1. Nothing at 0x3046c0 checks the last byte, so an unterminated string
	// is reported rather than rejected -- the client would hand the overlay a
	// string whose last character is whatever the server put there.
	if res.LengthRead > 0 && res.Value[len(res.Value)-1] != 0 {
		v.Reason += fmt.Sprintf("\n    warning: the last byte is %#02x rather than a NUL; 0x30475c reserves length+1 so the length is meant to include the terminator, but no address checks it",
			res.Value[len(res.Value)-1])
	}
	return v
}

// DescribeUplayWinReply says what a method's reply must carry, for methods
// other than 11, so a reply this tool cannot fully decode still reports the
// shape the binary expects.
func DescribeUplayWinReply(method uint32) string {
	p, ok := uplayWinReplies[method]
	if !ok {
		return fmt.Sprintf("method %d has no arm in 0x13f390; a reply for it reaches 0x13f828, which returns error 0x80010002", method)
	}
	return fmt.Sprintf("method %d: %s, via codec %s", method, p.shape, p.codec)
}
