package gateway

import "sync/atomic"

// Counters summarise what happened on one connection.
//
// These exist because the transport's health is a question that gets asked
// after every session, and answering it by reading the log line by line is slow
// and easy to get wrong. The cheapest check on a session that misbehaved is
// whether anything went unacknowledged, and that should be a number the server
// states rather than something to be counted by hand from a capture.
//
// They are deliberately cheap. Every one is touched on the receive path, so
// they are atomics rather than anything that takes the connection lock.
type Counters struct {
	PacketsIn  atomic.Uint64
	PacketsOut atomic.Uint64
	BytesIn    atomic.Uint64
	BytesOut   atomic.Uint64

	// AcksIn counts inbound acknowledgements. A connection where this stays at
	// zero while PacketsOut climbs is one where the client is not receiving
	// what we send, which is a different fault from one where it receives and
	// rejects it.
	AcksIn atomic.Uint64

	// RMCCalls counts dispatched calls, and Unimplemented how many of those
	// had no handler. The second is how the next thing to build is discovered.
	RMCCalls      atomic.Uint64
	Unimplemented atomic.Uint64
	HandlerErrors atomic.Uint64

	// Retransmits counts packets sent again, and Abandoned those given up on
	// after exhausting their attempts. Any Abandoned at all means the client
	// was left holding an incomplete message.
	Retransmits atomic.Uint64
	Abandoned   atomic.Uint64

	// Fragmented counts large responses that had to be split, and Superseded
	// those discarded because a newer request replaced them.
	Fragmented atomic.Uint64
	Superseded atomic.Uint64
}

// Summary returns the counters as log attributes, along with how many packets
// are still waiting to be acknowledged.
//
// The order puts the numbers that indicate a fault last, so that reading the
// line left to right ends on whether anything went wrong.
func (c *Connection) Summary() []any {
	return []any{
		"packetsIn", c.Counters.PacketsIn.Load(),
		"packetsOut", c.Counters.PacketsOut.Load(),
		"bytesIn", c.Counters.BytesIn.Load(),
		"bytesOut", c.Counters.BytesOut.Load(),
		"acksIn", c.Counters.AcksIn.Load(),
		"rmcCalls", c.Counters.RMCCalls.Load(),
		"fragmented", c.Counters.Fragmented.Load(),
		"retransmits", c.Counters.Retransmits.Load(),
		"superseded", c.Counters.Superseded.Load(),
		"unimplemented", c.Counters.Unimplemented.Load(),
		"handlerErrors", c.Counters.HandlerErrors.Load(),
		"abandoned", c.Counters.Abandoned.Load(),
		"stillUnacknowledged", c.pendingCount(),
	}
}

// Healthy reports whether the connection closed without any sign of a transport
// fault. It is the one-line version of the summary: nothing abandoned, nothing
// left unacknowledged.
func (c *Connection) Healthy() bool {
	return c.Counters.Abandoned.Load() == 0 && c.pendingCount() == 0
}
