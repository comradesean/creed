package gateway

import (
	"fmt"

	"github.com/comradesean/acb-server/internal/prudp"
)

// PRUDP fragments a message that does not fit one packet, and it does so in
// both directions. We had only ever built the sending half, because until the
// client had real content to talk about it never sent a request large enough to
// split. When it finally did, each fragment was decoded as though it were a
// whole message and failed with a size prefix that disagreed with the buffer.
//
// Fragments are numbered from one and the LAST carries zero, which is the same
// scheme sendFragments uses outbound. An unfragmented message is therefore
// indistinguishable from a final fragment -- both are part zero -- so the rule
// is to accumulate while the part is non-zero and flush when it is.

// maxReassembly bounds how much a peer can make us hold for one virtual port
// before we give up on it.
//
// A message that grows past this is either a fault or an attempt to make us
// allocate without bound. The largest request seen from a real client is around
// a kilobyte, so this is generous by three orders of magnitude and still
// bounded.
const maxReassembly = 1 << 20

// reassembly is the partial message accumulating on one virtual port.
type reassembly struct {
	data []byte

	// next is the part number expected next. Fragments arrive in order on a
	// reliable substream, so a gap means something was lost or reordered and
	// the message cannot be trusted.
	next uint8
}

// reassemble adds a fragment and reports the complete payload once the message
// ends, or nil while it is still arriving.
//
// The error case is a fragment that does not continue the message in progress.
// Dropping the partial message is the right response: a payload assembled from
// a gap decodes into nonsense, and nonsense that parses is worse than an error.
func (c *Connection) reassemble(vport uint8, p *prudp.Packet) ([]byte, error) {
	c.mu.Lock()
	defer c.mu.Unlock()

	if c.inbound == nil {
		c.inbound = make(map[uint8]*reassembly)
	}
	r := c.inbound[vport]

	// Part zero with nothing in progress is an ordinary whole message, which is
	// the overwhelmingly common case and never touches the map.
	if p.PartNumber == 0 && r == nil {
		return p.Payload, nil
	}

	if r == nil {
		if p.PartNumber != 1 {
			return nil, fmt.Errorf("fragment %d begins a message that did not start at 1", p.PartNumber)
		}
		r = &reassembly{next: 1}
		c.inbound[vport] = r
	}

	// Zero is the terminator, not a position, so it is exempt from the order
	// check: the final fragment of a message expecting part N arrives as part
	// zero. Server logs show the client doing exactly that -- part 1 then part
	// 0 for a two-fragment request -- which this check used to reject as out
	// of order, discarding every fragmented request the client ever sent.
	if p.PartNumber != 0 && p.PartNumber != r.next {
		delete(c.inbound, vport)
		return nil, fmt.Errorf("fragment %d arrived where %d was expected; discarding %d buffered bytes",
			p.PartNumber, r.next, len(r.data))
	}

	if len(r.data)+len(p.Payload) > maxReassembly {
		delete(c.inbound, vport)
		return nil, fmt.Errorf("message exceeded %d bytes while reassembling", maxReassembly)
	}
	r.data = append(r.data, p.Payload...)

	// Part zero ends the message.
	if p.PartNumber == 0 {
		delete(c.inbound, vport)
		return r.data, nil
	}

	r.next++
	return nil, nil
}

// dropReassembly discards whatever is part-way through on a virtual port.
//
// A SYN restarts the port, so anything half-assembled belongs to the session
// that just ended and would otherwise be prepended to the next message.
func (c *Connection) dropReassembly(vport uint8) {
	delete(c.inbound, vport)
}

// pendingReassembly reports how many bytes are held part-way through, for the
// session summary. A connection that ends mid-message is worth noticing.
func (c *Connection) pendingReassembly() int {
	c.mu.Lock()
	defer c.mu.Unlock()

	total := 0
	for _, r := range c.inbound {
		total += len(r.data)
	}
	return total
}
