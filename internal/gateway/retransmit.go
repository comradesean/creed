package gateway

import (
	"context"
	"net"
	"time"

	"github.com/comradesean/acb-server/internal/obs"
	"github.com/comradesean/acb-server/internal/prudp"
)

// PRUDP is a reliable protocol: a packet sent with the RELIABLE flag must be
// retransmitted until the peer acknowledges it. Without that, a single dropped
// packet stalls the connection forever, because the peer holds an incomplete
// message and waits for a fragment that will never arrive again.
//
// This matters most for large responses. A reply that fits in one packet
// recovers on its own, since the client eventually repeats the request and gets
// a fresh answer. A reply split across dozens of fragments does not: the client
// has no way to ask for just the piece it missed, so the whole transfer hangs.

const (
	// resendAfter is how long to wait for an acknowledgement before sending a
	// packet again.
	resendAfter = 300 * time.Millisecond

	// maxResends bounds how many times one packet is repeated before the peer
	// is treated as gone.
	maxResends = 10

	// resendInterval is how often the queue is examined.
	resendInterval = 100 * time.Millisecond

	// resendBatch caps how many packets go out in one pass.
	//
	// Retransmissions must be paced for the same reason the original send is:
	// the receiver's buffer is small and a burst overruns it. Resending forty
	// packets back to back is what caused the loss being recovered from, so the
	// recovery defeats itself and every attempt is spent for nothing.
	resendBatch = 8
)

// pending is a reliable packet awaiting acknowledgement.
type pending struct {
	data     []byte
	sentAt   time.Time
	attempts int
}

// pendingKey identifies a packet within a connection. The virtual ports number
// their packets separately, so the sequence alone is ambiguous.
type pendingKey struct {
	vport uint8
	seq   uint16
}

// trackReliable records a packet so it can be resent if it goes unacknowledged.
func (c *Connection) trackReliable(vport uint8, seq uint16, data []byte) {
	c.mu.Lock()
	defer c.mu.Unlock()

	if c.pending == nil {
		c.pending = make(map[pendingKey]*pending)
	}
	c.pending[pendingKey{vport, seq}] = &pending{
		data:   data,
		sentAt: time.Now(),
	}
}

// ackReliable retires a packet the peer has acknowledged.
func (c *Connection) ackReliable(vport uint8, seq uint16) {
	c.mu.Lock()
	defer c.mu.Unlock()
	delete(c.pending, pendingKey{vport, seq})
}

// dropPending discards everything still queued for a virtual port.
//
// A repeated request supersedes whatever was being sent for the previous one.
// Continuing to retransmit the old response wastes the very capacity the new
// one needs, and delivers fragments the client has stopped expecting.
func (c *Connection) dropPending(vport uint8) int {
	c.mu.Lock()
	defer c.mu.Unlock()

	n := 0
	for key := range c.pending {
		if key.vport == vport {
			delete(c.pending, key)
			n++
		}
	}
	return n
}

// pendingCount reports how many packets are awaiting acknowledgement.
func (c *Connection) pendingCount() int {
	c.mu.Lock()
	defer c.mu.Unlock()
	return len(c.pending)
}

// dueForResend returns packets that have waited long enough, marking them as
// sent again. Packets that have been repeated too often are dropped and
// returned separately so the caller can report them.
//
// At most limit packets are returned, and only those are marked as sent again.
// Counting an attempt against a packet that was not actually transmitted would
// exhaust its budget without it ever reaching the wire.
func (c *Connection) dueForResend(now time.Time, limit int) (resend [][]byte, abandoned int) {
	c.mu.Lock()
	defer c.mu.Unlock()

	for key, p := range c.pending {
		if now.Sub(p.sentAt) < resendAfter {
			continue
		}
		// Abandoning is not rate limited: a packet past its budget is dropped
		// whether or not there is room to send others.
		if p.attempts >= maxResends {
			delete(c.pending, key)
			abandoned++
			continue
		}
		if len(resend) >= limit {
			continue
		}
		p.attempts++
		p.sentAt = now
		resend = append(resend, p.data)
	}
	return resend, abandoned
}

// resendDue retransmits every unacknowledged packet that is overdue, across all
// connections.
func (h *Handshake) resendDue(ctx context.Context, r Responder) {
	now := time.Now()

	for _, conn := range h.Registry.snapshot() {
		log := conn.logger()

		packets, abandoned := conn.dueForResend(now, resendBatch)
		if abandoned > 0 {
			// A packet given up on is a message the client will never finish
			// reassembling. Nothing recovers from here, so this is the single
			// most important line in a failed session.
			conn.Counters.Abandoned.Add(uint64(abandoned))
			log.WarnContext(ctx, "giving up on unacknowledged packets",
				"count", abandoned, "afterAttempts", maxResends,
				"stillPending", conn.pendingCount())
		}
		// Pace the batch. Whatever is left over is picked up on the next pass.
		for i, data := range packets {
			if i > 0 {
				if err := h.pause(ctx); err != nil {
					return
				}
			}
			if err := r.Send(conn.Peer, data); err != nil {
				log.WarnContext(ctx, "retransmission failed", "err", err)
				break
			}
			conn.Counters.Retransmits.Add(1)
			conn.Counters.PacketsOut.Add(1)
			conn.Counters.BytesOut.Add(uint64(len(data)))
		}
		if n := len(packets); n > 0 {
			obs.Trace(ctx, log, "retransmitted", "packets", n, "stillPending", conn.pendingCount())
		}
	}
}

// RunRetransmit resends unacknowledged packets until ctx is cancelled. It is
// started by the server that owns this handshake.
func (h *Handshake) RunRetransmit(ctx context.Context, r Responder) {
	ticker := time.NewTicker(resendInterval)
	defer ticker.Stop()

	for {
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
			h.resendDue(ctx, r)
		}
	}
}

// snapshot copies the connection map so it can be walked without holding the
// registry lock while sending.
func (r *Registry) snapshot() map[string]*Connection {
	r.mu.Lock()
	defer r.mu.Unlock()

	out := make(map[string]*Connection, len(r.by))
	for k, v := range r.by {
		out[k] = v
	}
	return out
}

// noteAck retires the acknowledged packet, if it was one of ours.
//
// Packets are tracked under the client's virtual port, because that is what
// distinguishes the player connection from the telemetry one. An inbound
// acknowledgement carries that port as its *source*; its destination is our own
// port, which is the same for every connection and so identifies nothing.
func (h *Handshake) noteAck(peer net.Addr, p *prudp.Packet) {
	conn := h.Registry.Get(peer)
	conn.Counters.AcksIn.Add(1)
	conn.ackReliable(p.Source.Port, p.SequenceID)
}
