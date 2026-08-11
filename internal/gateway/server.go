// Package gateway carries the UDP endpoints the game connects to.
//
// At this stage its job is diagnostic. The byte order and the payload key for
// the PS3 build have not been confirmed against real traffic, so the server
// records every datagram verbatim and analyses the first one it sees, rather
// than assuming an interpretation and failing opaquely.
package gateway

import (
	"fmt"
	"log/slog"
	"net"
	"sync"

	"github.com/comradesean/acb-server/internal/prudp"
)

// Responder sends a datagram back to a peer.
type Responder interface {
	Send(peer net.Addr, data []byte) error
}

// Handler processes decoded packets. It may be nil while the server is being
// used purely to capture traffic.
type Handler interface {
	HandlePacket(r Responder, peer net.Addr, p *prudp.Packet) error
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

	conn *net.UDPConn

	once     sync.Once
	analysed bool
}

// ListenAndServe binds addr and serves until the connection is closed.
func (s *Server) ListenAndServe(addr string) error {
	udpAddr, err := net.ResolveUDPAddr("udp", addr)
	if err != nil {
		return fmt.Errorf("resolving %s: %w", addr, err)
	}
	conn, err := net.ListenUDP("udp", udpAddr)
	if err != nil {
		return fmt.Errorf("listening on %s: %w", addr, err)
	}
	s.conn = conn

	s.log().Info("listening", "endpoint", s.Name, "addr", conn.LocalAddr().String())

	// Reliable packets are resent until acknowledged. Without this a single
	// dropped fragment stalls a large transfer permanently.
	if h, ok := s.Handler.(*Handshake); ok {
		stop := make(chan struct{})
		defer close(stop)
		go h.RunRetransmit(s, stop)
	}

	buf := make([]byte, prudp.MaxDatagram)
	for {
		n, peer, err := conn.ReadFromUDP(buf)
		if err != nil {
			return err
		}
		s.handleDatagram(peer, buf[:n])
	}
}

// Close stops the server.
func (s *Server) Close() error {
	if s.conn == nil {
		return nil
	}
	return s.conn.Close()
}

// Send transmits a datagram, recording it if capture is enabled.
func (s *Server) Send(peer net.Addr, data []byte) error {
	if s.Capture != nil {
		if err := s.Capture.Record(Outbound, peer.String(), data); err != nil {
			s.log().Warn("recording outbound datagram failed", "err", err)
		}
	}
	udpPeer, ok := peer.(*net.UDPAddr)
	if !ok {
		return fmt.Errorf("gateway: peer %v is not a UDP address", peer)
	}
	_, err := s.conn.WriteToUDP(data, udpPeer)
	return err
}

func (s *Server) handleDatagram(peer *net.UDPAddr, data []byte) {
	// Record first. If decoding is wrong or panics, the bytes are still safe.
	if s.Capture != nil {
		if err := s.Capture.Record(Inbound, peer.String(), data); err != nil {
			s.log().Warn("recording inbound datagram failed", "err", err)
		}
	}

	// The very first datagram from a client is the most informative one we
	// will ever get: it is a SYN, so it is unencrypted, and its checksum lets
	// the byte order and checksum base be determined outright.
	s.once.Do(func() { s.reportAnalysis(peer, data) })

	packets, err := s.Codec.DecodeAll(data)
	if err != nil {
		s.log().Warn("decode failed",
			"endpoint", s.Name, "peer", peer, "bytes", len(data),
			"decoded", len(packets), "err", err, "hex", fmt.Sprintf("%x", data))
	}

	for _, p := range packets {
		if err := s.Codec.VerifyChecksum(p, data); err != nil {
			// A checksum failure on the very first packets almost certainly
			// means the codec settings are wrong, not that the packet is
			// damaged, so say so rather than silently dropping it.
			s.log().Warn("checksum mismatch",
				"endpoint", s.Name, "peer", peer, "type", p.Type, "err", err)
		}

		s.log().Info("packet",
			"endpoint", s.Name, "peer", peer,
			"type", p.Type, "flags", p.Flags,
			"from", p.Source, "to", p.Dest,
			"session", p.SessionID, "seq", p.SequenceID,
			"payload", len(p.RawPayload))

		if s.Handler != nil {
			if err := s.Handler.HandlePacket(s, peer, p); err != nil {
				s.log().Error("handler failed", "endpoint", s.Name, "type", p.Type, "err", err)
			}
		}
	}
}

// reportAnalysis logs what the first datagram implies about the wire format.
func (s *Server) reportAnalysis(peer *net.UDPAddr, data []byte) {
	s.analysed = true
	log := s.log()

	log.Info("first datagram received, analysing wire format",
		"endpoint", s.Name, "peer", peer, "bytes", len(data),
		"hex", fmt.Sprintf("%x", data))

	var plausible int
	for _, cand := range prudp.AnalyzeDatagram(data) {
		level := "rejected"
		if cand.Plausible() {
			level = "PLAUSIBLE"
			plausible++
		}
		log.Info("wire format candidate", "verdict", level, "detail", cand.String())
	}

	// A lone SYN carries no explicit payload size and few large fields, so
	// both byte orders usually parse it. Say so, rather than letting an
	// ambiguous result read as a confirmation.
	if plausible > 1 {
		log.Warn("byte order is still ambiguous",
			"plausible", plausible,
			"why", "this datagram is too small to distinguish; a multi-packet or sized payload will settle it")
	}

	// Compare against what we are currently configured to believe, so a
	// mismatch is obvious rather than something to be inferred from failures.
	if base, ok := s.Codec.SolveChecksumBase(data); ok {
		if base == s.Codec.ChecksumBase {
			log.Info("checksum base confirmed against live traffic", "base", fmt.Sprintf("%#02x", base))
		} else {
			log.Warn("checksum base disagrees with live traffic",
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
