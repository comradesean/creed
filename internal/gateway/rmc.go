package gateway

import (
	"errors"
	"fmt"
	"net"
	"time"

	"github.com/comradesean/acb-server/internal/prudp"
	"github.com/comradesean/acb-server/internal/rmc"
)

// defaultFragmentDelay paces the packets of a fragmented response.
//
// This is bounded on both sides. Sending too fast overruns the receiver, whose
// socket buffer is drained only when the emulated game next runs. Sending too
// slowly misses the client's deadline: a measured session shows it requesting
// the settings archive and restarting 267ms later, so a reply has roughly a
// quarter of a second to arrive in full.
//
// At two milliseconds a forty-three fragment archive takes 86ms, which fits
// comfortably. Six milliseconds took 258ms and lost the race.
const defaultFragmentDelay = 2 * time.Millisecond

// ServiceConfig is what handlers need to know about this server.
type ServiceConfig struct {
	// Advertise is the address clients should be told to reach us on.
	Advertise string

	// SecurePort is the UDP port of the secure Rendez-Vous server.
	SecurePort uint16

	// ServerPID is the principal ID representing the secure server.
	ServerPID uint32
}

// onData handles a DATA packet, which carries an RMC call.
//
// The packet is acknowledged first and answered second. The client retransmits
// until it sees the acknowledgement, so delaying it behind a slow handler
// causes duplicate calls.
func (h *Handshake) onData(r Responder, peer net.Addr, p *prudp.Packet) error {
	if err := h.reply(r, peer, h.ack(peer, p)); err != nil {
		return fmt.Errorf("acknowledging DATA: %w", err)
	}

	if h.Router == nil {
		return nil
	}

	if err := h.Codec.Unseal(p); err != nil {
		h.log().Warn("could not decrypt DATA payload", "peer", peer, "err", err)
		return nil
	}

	msg, err := h.rmcCodec().Decode(p.Payload)
	if err != nil {
		h.log().Warn("could not decode RMC message",
			"peer", peer, "err", err, "hex", fmt.Sprintf("%x", p.Payload))
		return nil
	}

	if !msg.IsRequest {
		// The client answering one of our own calls. Nothing consumes these
		// yet, but seeing them is useful.
		h.log().Info("RMC response from client", "peer", peer, "msg", msg.String())
		return nil
	}

	conn := h.Registry.Get(peer)
	ctx := &rmc.Context{
		Peer:       peer,
		VPort:      p.Source.Port,
		Advertise:  h.Config.Advertise,
		SecurePort: h.Config.SecurePort,
		ServerPID:  h.Config.ServerPID,
		Log:        h.log(),
	}
	// The principal is known either from a login on this port or from the
	// ticket presented at CONNECT, which is how identity reaches the secure
	// port without it having witnessed the login.
	if conn.PrincipalID != 0 {
		ctx.Account = &rmc.Account{PID: conn.PrincipalID, Name: conn.Name}
	}

	h.log().Info("RMC call",
		"peer", peer, "vport", p.Source.Port,
		"call", h.Router.Describe(msg), "callID", msg.CallID)

	body, err := h.Router.Dispatch(ctx, msg)

	// A handler may have established who the caller is.
	if ctx.Account != nil {
		conn.PrincipalID = ctx.Account.PID
		conn.Name = ctx.Account.Name
	}

	var out []byte
	switch {
	case err == nil:
		out = h.rmcCodec().EncodeResponse(msg, body)

	case isUnimplemented(err):
		// This is the normal way we find out what the client wants next, so
		// report it loudly rather than as a routine failure.
		h.log().Warn("UNIMPLEMENTED",
			"protocol", msg.Protocol, "method", msg.MethodID,
			"callID", msg.CallID, "body", fmt.Sprintf("%x", msg.Body))
		out = h.rmcCodec().EncodeError(msg, rmc.ErrCoreAccessDenied)

	default:
		var rerr rmc.Error
		code := uint32(rmc.ErrCoreAccessDenied)
		if errors.As(err, &rerr) {
			code = rerr.Code()
		}
		h.log().Error("RMC handler failed",
			"call", h.Router.Describe(msg), "err", err, "code", fmt.Sprintf("%#08x", code))
		out = h.rmcCodec().EncodeError(msg, code)
	}

	return h.sendRMC(r, peer, conn, p, out)
}

// sendRMC transmits an RMC message as a DATA packet, fragmenting if needed.
func (h *Handshake) sendRMC(r Responder, peer net.Addr, conn *Connection, req *prudp.Packet, body []byte) error {
	// A message that fits goes out unfragmented on the unreliable substream.
	if len(body) < prudp.MaxRMCPayload {
		return h.sendFragment(r, peer, conn, req, body, 0, false)
	}

	// Anything larger is paced, which takes long enough that it must not run on
	// the receive path: blocking there would drop the acknowledgements the
	// client sends back during the transfer.
	go func() {
		if err := h.sendFragments(r, peer, conn, req, body); err != nil {
			h.log().Error("fragmented send failed", "peer", peer, "err", err)
		}
	}()
	return nil
}

// sendFragments splits a large message across several packets.
func (h *Handshake) sendFragments(r Responder, peer net.Addr, conn *Connection, req *prudp.Packet, body []byte) error {
	// Only one fragmented message may be in flight per connection.
	conn.sending.Lock()
	defer conn.sending.Unlock()

	// This response supersedes anything still queued for the port.
	if n := conn.dropPending(req.Source.Port); n > 0 {
		h.log().Info("abandoning a superseded response", "peer", peer, "packets", n)
	}

	// Fragments are numbered from one, and the last is numbered zero to mark
	// the end of the message.
	var part uint8
	for offset := 0; offset < len(body); {
		end := offset + prudp.MaxRMCPayload
		last := false
		if end >= len(body) {
			end = len(body)
			last = true
		}

		part++
		number := part
		if last {
			number = 0
		}
		if err := h.sendFragment(r, peer, conn, req, body[offset:end], number, true); err != nil {
			return err
		}
		offset = end

		// Pace the burst. A large response is dozens of packets, and sending
		// them back to back overruns the receiver: under emulation the guest's
		// socket buffer is small and is not drained until the game next runs.
		// The reference server does the same for the same reason.
		if !last {
			h.pause()
		}
	}
	return nil
}

// pause waits between fragments.
func (h *Handshake) pause() {
	delay := h.FragmentDelay
	if delay <= 0 {
		delay = defaultFragmentDelay
	}
	time.Sleep(delay)
}

func (h *Handshake) sendFragment(r Responder, peer net.Addr, conn *Connection, req *prudp.Packet, body []byte, part uint8, reliable bool) error {
	flags := prudp.FlagNeedAck | prudp.FlagHasSize
	if reliable {
		flags |= prudp.FlagReliable
	}

	out := &prudp.Packet{
		Source:     req.Dest,
		Dest:       req.Source,
		Type:       prudp.TypeData,
		Flags:      flags,
		SessionID:  req.SessionID,
		Signature:  conn.SignatureFor(req.Source.Port),
		SequenceID: conn.NextSequence(req.Source.Port, reliable),
		PartNumber: part,
		Payload:    body,
		// Payloads are sent stored. Compressing them was tried and made
		// packets larger: the settings archive is mostly high-entropy, so
		// deflate adds its overhead without finding redundancy to remove.
		Compressed: false,
	}

	raw, err := h.Codec.Encode(out)
	if err != nil {
		return fmt.Errorf("encoding RMC response: %w", err)
	}

	// A reliable packet must survive being dropped, so keep a copy until the
	// client acknowledges it.
	if reliable {
		conn.trackReliable(req.Source.Port, out.SequenceID, raw)
	}
	return r.Send(peer, raw)
}

func (h *Handshake) rmcCodec() *rmc.Codec {
	return rmc.NewCodec(h.Codec.ByteOrder)
}

func isUnimplemented(err error) bool {
	var u *rmc.ErrUnimplemented
	return errors.As(err, &u)
}
