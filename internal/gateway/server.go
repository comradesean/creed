// Package gateway carries the UDP endpoints the game connects to and speaks
// PRUDP with the console: it answers the SYN/CONNECT handshake, dispatches
// decoded RMC calls to the registered services, splits large responses into
// fragments and reassembles inbound ones, retransmits reliable packets until
// they are acknowledged, and pushes server-initiated requests into a client's
// connection.
//
// A diagnostic facility remains alongside that: every datagram can be
// recorded verbatim (see Capture), and the first one a server receives is
// analysed against the configured codec settings, so a wrong byte order or
// checksum base surfaces as an explicit report rather than as opaque decode
// failures.
package gateway

import (
	"context"
	"fmt"
	"log/slog"
	"net"
	"runtime/debug"
	"sync"
	"sync/atomic"

	"github.com/comradesean/acb-server/internal/obs"
	"github.com/comradesean/acb-server/internal/prudp"
)

// Responder sends a datagram back to a peer.
type Responder interface {
	Send(peer net.Addr, data []byte) error
}

// Handler processes decoded packets. It may be nil while the server is being
// used purely to capture traffic.
//
// The interface is narrower than what the server actually does with it: when
// the handler is a *Handshake, ListenAndServe starts its retransmission loop
// and handleDatagram attributes traffic to its connection registry, both via
// type assertion. Any other implementation still receives every packet, but
// silently loses retransmission and per-connection accounting.
type Handler interface {
	HandlePacket(ctx context.Context, r Responder, peer net.Addr, p *prudp.Packet) error
}

// Server listens on one UDP port.
type Server struct {
	// Name distinguishes this endpoint in logs, e.g. "auth" or "rdv".
	Name string

	// Codec decodes traffic. Its settings may be provisional.
	Codec *prudp.Codec

	// Capture, when set, records every datagram before decoding is attempted.
	Capture *Capture

	// Handler, when set, is given each successfully decoded packet.
	Handler Handler

	Log *slog.Logger

	// conn is written once the socket is bound and read from other goroutines
	// -- by Send from a handler, by Close from a caller, and by Addr from
	// anything that needs the port that was actually chosen. An atomic keeps
	// those readers off the receive path's back.
	conn atomic.Pointer[net.UDPConn]

	once sync.Once
}

// Addr returns the address the server bound, or nil before it has bound one.
// Binding port 0 is the only way to run two servers in one process, and this is
// how the caller finds out which port that produced.
func (s *Server) Addr() net.Addr {
	if c := s.conn.Load(); c != nil {
		return c.LocalAddr()
	}
	return nil
}

// ListenAndServe binds addr and serves until ctx is cancelled or the connection
// fails.
//
// Cancellation returns nil rather than an error: a server that was asked to
// stop and did so has succeeded, and reporting that as a failure would make a
// clean shutdown indistinguishable from a crash in the logs.
func (s *Server) ListenAndServe(ctx context.Context, addr string) error {
	udpAddr, err := net.ResolveUDPAddr("udp", addr)
	if err != nil {
		return fmt.Errorf("resolving %s: %w", addr, err)
	}
	conn, err := net.ListenUDP("udp", udpAddr)
	if err != nil {
		return fmt.Errorf("listening on %s: %w", addr, err)
	}
	s.conn.Store(conn)

	s.log().InfoContext(ctx, "listening", "endpoint", s.Name, "addr", conn.LocalAddr().String())

	// A blocked read does not notice a cancelled context, so closing the socket
	// is what actually unblocks it. The read then fails, and the check below
	// distinguishes that from a real error.
	stopped := make(chan struct{})
	defer close(stopped)
	go func() {
		select {
		case <-ctx.Done():
			conn.Close()
		case <-stopped:
		}
	}()

	// Reliable packets are resent until acknowledged. Without this a single
	// dropped fragment stalls a large transfer permanently.
	//
	// The reaper runs beside it: a client that vanishes without a DISCONNECT
	// otherwise leaves its connection -- and the sessions hanging off its
	// principal -- behind for the life of the process. See reap.go.
	//
	// The presence flush runs beside both, and only where a recorder was
	// wired: it publishes who is currently connected here, off the packet
	// path, for the Uplay server's benefit. See presence.go.
	if h, ok := s.Handler.(*Handshake); ok {
		go h.RunRetransmit(ctx, s)
		go h.RunReaper(ctx)
		go h.RunPresence(ctx)
	}

	buf := make([]byte, prudp.MaxDatagram)
	for {
		n, peer, err := conn.ReadFromUDP(buf)
		if err != nil {
			if ctx.Err() != nil {
				s.log().InfoContext(ctx, "stopped", "endpoint", s.Name)
				return nil
			}
			return err
		}
		s.handleDatagram(ctx, peer, buf[:n])
	}
}

// Close stops the server. Cancelling the context passed to ListenAndServe does
// the same thing and is usually what a caller wants; this remains for a caller
// holding no context.
func (s *Server) Close() error {
	c := s.conn.Load()
	if c == nil {
		return nil
	}
	return c.Close()
}

// Send transmits a datagram, recording it if capture is enabled.
func (s *Server) Send(peer net.Addr, data []byte) error {
	if s.Capture != nil {
		if err := s.Capture.Record(Outbound, peer.String(), data); err != nil {
			s.log().Warn("recording outbound datagram failed", "peer", peer, "err", err)
		}
	}
	udpPeer, ok := peer.(*net.UDPAddr)
	if !ok {
		return fmt.Errorf("peer %v is not a UDP address", peer)
	}
	c := s.conn.Load()
	if c == nil {
		return fmt.Errorf("%s is not listening", s.Name)
	}
	_, err := c.WriteToUDP(data, udpPeer)
	return err
}

func (s *Server) handleDatagram(ctx context.Context, peer *net.UDPAddr, data []byte) {
	// This runs on the read loop, not its own goroutine, so an unrecovered
	// panic here would take the whole endpoint down over one datagram -- and
	// an adversarial or merely malformed one is exactly the input a peer
	// controls. Recovering and logging keeps the loop alive to serve every
	// other peer; the datagram that caused it is simply dropped, same as one
	// that fails to decode.
	defer func() {
		if rec := recover(); rec != nil {
			s.log().ErrorContext(ctx, "panic handling datagram",
				"endpoint", s.Name, "peer", peer, "bytes", len(data),
				"recover", rec, "stack", string(debug.Stack()))
		}
	}()

	// Record first. If decoding is wrong or panics, the bytes are still safe.
	if s.Capture != nil {
		if err := s.Capture.Record(Inbound, peer.String(), data); err != nil {
			s.log().WarnContext(ctx, "recording inbound datagram failed", "err", err)
		}
	}

	// The very first datagram from a client is the most informative one we
	// will ever get: it is a SYN, so it is unencrypted, and its checksum lets
	// the byte order and checksum base be determined outright.
	s.once.Do(func() { s.reportAnalysis(ctx, peer, data) })

	packets, err := s.Codec.DecodeAll(data)
	if err != nil {
		s.log().WarnContext(ctx, "decode failed",
			"endpoint", s.Name, "peer", peer, "bytes", len(data),
			"decoded", len(packets), "err", err, "hex", fmt.Sprintf("%x", data))
	}

	// Counted before the packets are handled, not after.
	//
	// Both orderings are tempting and both are wrong in one direction. Counting
	// first with a Lookup misses the SYN, because the connection does not exist
	// until that packet opens it. Counting afterwards misses the DISCONNECT,
	// because handling it removes the connection and logs the summary -- so a
	// count that arrives later has nowhere to go and would be too late to
	// appear in the summary anyway. Resolving the connection up front, once
	// there is something valid to attribute to it, is what makes the totals
	// agree with the capture taken alongside.
	if conn := s.connectionFor(peer, len(packets)); conn != nil {
		conn.Counters.PacketsIn.Add(uint64(len(packets)))
		conn.Counters.BytesIn.Add(uint64(len(data)))
		// Stamped alongside the counters, for the same reason they are counted
		// here: this is the one place every valid inbound datagram passes.
		// ByPID uses it to tell a live connection from an orphaned one.
		conn.touch()
	}

	for _, p := range packets {
		if err := s.Codec.VerifyChecksum(p, data); err != nil {
			// A checksum failure on the very first packets almost certainly
			// means the codec settings are wrong, not that the packet is
			// damaged, so say so rather than silently dropping it.
			s.log().WarnContext(ctx, "checksum mismatch",
				"endpoint", s.Name, "peer", peer, "type", p.Type, "err", err)
		}

		// Per-packet detail is traffic, not a decision, and on a live
		// connection it never stops -- a keepalive every ten seconds for as
		// long as the client is running. At info level it buries everything
		// that actually explains what the server did.
		obs.Trace(ctx, s.log(), "packet",
			"endpoint", s.Name, "peer", peer,
			"type", p.Type, "flags", p.Flags,
			"from", p.Source, "to", p.Dest,
			"session", p.SessionID, "seq", p.SequenceID,
			"payload", len(p.RawPayload))

		if s.Handler != nil {
			if err := s.Handler.HandlePacket(ctx, s, peer, p); err != nil {
				s.log().ErrorContext(ctx, "handler failed", "endpoint", s.Name, "peer", peer, "type", p.Type, "err", err)
			}
		}
	}

}

// connectionFor returns the connection to attribute a datagram to, opening one
// if this is the peer's first contact.
//
// It returns nil when the handler does not keep connections, or when nothing in
// the datagram decoded. Traffic that yields no packets is not evidence of a
// peer worth remembering, and opening a connection for it would let malformed
// or stray datagrams accumulate state.
func (s *Server) connectionFor(peer net.Addr, packets int) *Connection {
	h, ok := s.Handler.(*Handshake)
	if !ok || packets == 0 {
		return nil
	}
	return h.Registry.Get(peer)
}

// reportAnalysis logs what the first datagram implies about the wire format.
func (s *Server) reportAnalysis(ctx context.Context, peer *net.UDPAddr, data []byte) {
	log := s.log()

	log.InfoContext(ctx, "first datagram received, analysing wire format",
		"endpoint", s.Name, "peer", peer, "bytes", len(data),
		"hex", fmt.Sprintf("%x", data))

	var plausible int
	for _, cand := range prudp.AnalyzeDatagram(data) {
		level := "rejected"
		if cand.Plausible() {
			level = "PLAUSIBLE"
			plausible++
		}
		log.InfoContext(ctx, "wire format candidate", "verdict", level, "detail", cand.String())
	}

	// A lone SYN carries no explicit payload size and few large fields, so
	// both byte orders usually parse it. Say so, rather than letting an
	// ambiguous result read as a confirmation.
	if plausible > 1 {
		log.WarnContext(ctx, "byte order is still ambiguous",
			"plausible", plausible,
			"why", "this datagram is too small to distinguish; a multi-packet or sized payload will settle it")
	}

	// Compare against what we are currently configured to believe, so a
	// mismatch is obvious rather than something to be inferred from failures.
	if base, ok := s.Codec.SolveChecksumBase(data); ok {
		if base == s.Codec.ChecksumBase {
			log.InfoContext(ctx, "checksum base confirmed against live traffic", "base", fmt.Sprintf("%#02x", base))
		} else {
			log.WarnContext(ctx, "checksum base disagrees with live traffic",
				"configured", fmt.Sprintf("%#02x", s.Codec.ChecksumBase),
				"observed", fmt.Sprintf("%#02x", base))
		}
	}
}

func (s *Server) log() *slog.Logger {
	if s.Log != nil {
		return s.Log
	}
	return slog.Default()
}
