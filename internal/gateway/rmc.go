package gateway

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"net"
	"runtime/debug"
	"time"

	"github.com/comradesean/acb-server/internal/obs"
	"github.com/comradesean/acb-server/internal/prudp"
	"github.com/comradesean/acb-server/internal/rmc"
)

// defaultFragmentDelay paces the packets of a fragmented response.
//
// Sending too fast overruns the receiver, whose socket buffer is drained only
// when the emulated game next runs, and that bound is established: bursting a
// large response is what caused the fragment loss this pacing exists to avoid.
//
// The lower bound is less certain than it once appeared. Two milliseconds is
// known to work and six was observed to fail, but the explanation originally
// given for the failure -- a quarter-second client deadline, inferred from a
// session that restarted 267ms after requesting the settings archive -- does
// not survive scrutiny. The binary has no such deadline, and that interval
// matches the client's own retransmission schedule instead. So the value below
// is empirical: it is what has been seen to work, not what has been shown to be
// required. See docs/implementation-notes.md.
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
func (h *Handshake) onData(ctx context.Context, r Responder, peer net.Addr, p *prudp.Packet) error {
	if err := h.reply(r, peer, h.ack(peer, p)); err != nil {
		return fmt.Errorf("acknowledging DATA: %w", err)
	}

	if h.Router == nil {
		return nil
	}

	conn := h.Registry.Get(peer)
	log := conn.logger()

	if err := h.Codec.Unseal(p); err != nil {
		log.WarnContext(ctx, "could not decrypt DATA payload", "err", err)
		return nil
	}

	// A request larger than one packet arrives in fragments, exactly as our
	// replies go out. Decoding a fragment on its own yields a size prefix that
	// disagrees with the buffer, which is how this gap first showed itself.
	payload, err := conn.reassemble(p.Source.Port, p)
	if err != nil {
		log.WarnContext(ctx, "could not reassemble a fragmented request",
			"err", err, "part", p.PartNumber)
		return nil
	}
	if payload == nil {
		obs.Trace(ctx, log, "buffered a request fragment",
			"part", p.PartNumber, "bytes", len(p.Payload))
		return nil
	}

	msg, err := h.rmcCodec().Decode(payload)
	if err != nil {
		log.WarnContext(ctx, "could not decode RMC message",
			"err", err, "bytes", len(payload), "hex", fmt.Sprintf("%x", payload))
		return nil
	}

	if !msg.IsRequest {
		// The client answering one of our own calls. Nothing consumes these
		// yet, but seeing them is useful.
		log.InfoContext(ctx, "RMC response from client", "msg", msg.String())
		return nil
	}

	// Everything about this call carries the same identifiers, so a fragmented
	// response can be tied back to the request that produced it. Two large
	// responses running at once is a fault this project has already hit twice,
	// and it is invisible unless the fragments say which call they belong to.
	call := h.Router.Describe(msg)
	log = log.With("vport", p.Source.Port, "call", call, "callID", msg.CallID)

	rctx := &rmc.Context{
		Ctx:        ctx,
		Peer:       peer,
		VPort:      p.Source.Port,
		Advertise:  h.Config.Advertise,
		SecurePort: h.Config.SecurePort,
		ServerPID:  h.Config.ServerPID,
		Log:        log,
	}
	// The principal is known either from a login on this port or from the
	// ticket presented at CONNECT, which is how identity reaches the secure
	// port without it having witnessed the login.
	if conn.PrincipalID != 0 {
		rctx.Account = &rmc.Account{PID: conn.PrincipalID, Name: conn.Name}
	}

	conn.Counters.RMCCalls.Add(1)
	log.InfoContext(ctx, "RMC call")

	body, err := h.Router.Dispatch(rctx, msg)

	// A handler may have established who the caller is.
	if rctx.Account != nil {
		conn.identify(rctx.Account.PID, rctx.Account.Name)
	}

	var out []byte
	switch {
	case err == nil:
		out = h.rmcCodec().EncodeResponse(msg, body)

	case isUnimplemented(err):
		// This is the normal way we find out what the client wants next, so
		// report it loudly rather than as a routine failure.
		conn.Counters.Unimplemented.Add(1)
		log.WarnContext(ctx, "UNIMPLEMENTED",
			"protocol", msg.Protocol, "method", msg.MethodID,
			"body", fmt.Sprintf("%x", msg.Body))
		out = h.rmcCodec().EncodeError(msg, rmc.ErrCoreAccessDenied)

	default:
		var rerr rmc.Error
		code := uint32(rmc.ErrCoreAccessDenied)
		if errors.As(err, &rerr) {
			code = rerr.Code()
		}
		conn.Counters.HandlerErrors.Add(1)
		log.ErrorContext(ctx, "RMC handler failed",
			"err", err, "code", fmt.Sprintf("%#08x", code))
		out = h.rmcCodec().EncodeError(msg, code)
	}

	return h.sendRMC(ctx, log, r, peer, conn, p, out)
}

// sendRMC transmits an RMC message as a DATA packet, fragmenting if needed.
//
// log is expected to already name the call this is a response to, so that every
// line about the transfer identifies what is being transferred.
func (h *Handshake) sendRMC(ctx context.Context, log *slog.Logger, r Responder, peer net.Addr, conn *Connection, req *prudp.Packet, body []byte) error {
	// A message that fits goes out unfragmented on the unreliable substream.
	if len(body) < prudp.MaxRMCPayload {
		return h.sendFragment(r, peer, conn, req, body, 0, false)
	}

	// Anything larger is paced, which takes long enough that it must not run on
	// the receive path: blocking there would drop the acknowledgements the
	// client sends back during the transfer.
	go func() {
		// This goroutine has no caller left to propagate a panic to by the
		// time it runs, so an unrecovered one here is silent right up until it
		// crashes the whole process. Recover and log instead: the one transfer
		// is lost, not the server.
		defer func() {
			if rec := recover(); rec != nil {
				log.ErrorContext(ctx, "panic in fragmented send",
					"recover", rec, "stack", string(debug.Stack()))
			}
		}()
		if err := h.sendFragments(ctx, log, r, peer, conn, req, body); err != nil {
			log.ErrorContext(ctx, "fragmented send failed", "err", err)
		}
	}()
	return nil
}

// sendFragments splits a large message across several packets.
func (h *Handshake) sendFragments(ctx context.Context, log *slog.Logger, r Responder, peer net.Addr, conn *Connection, req *prudp.Packet, body []byte) error {
	// Only one fragmented message may be in flight per connection.
	conn.sending.Lock()
	defer conn.sending.Unlock()

	// The send may have waited on that lock while the server was asked to stop.
	// Starting a transfer that will be cut off part-way leaves the client
	// holding an incomplete message, so check before committing to it.
	if err := ctx.Err(); err != nil {
		return err
	}

	// This response supersedes anything still queued for the port.
	if n := conn.dropPending(req.Source.Port); n > 0 {
		conn.Counters.Superseded.Add(uint64(n))
		log.InfoContext(ctx, "abandoning a superseded response", "packets", n)
	}

	total := (len(body) + prudp.MaxRMCPayload - 1) / prudp.MaxRMCPayload
	conn.Counters.Fragmented.Add(1)
	log.InfoContext(ctx, "sending a fragmented response",
		"bytes", len(body), "fragments", total, "delay", h.fragmentDelay())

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
			if err := h.pause(ctx); err != nil {
				return err
			}
		}
	}

	obs.Trace(ctx, log, "fragmented response sent", "fragments", total, "bytes", len(body))
	return nil
}

// fragmentDelay is the pacing between fragments.
func (h *Handshake) fragmentDelay() time.Duration {
	if h.FragmentDelay > 0 {
		return h.FragmentDelay
	}
	return defaultFragmentDelay
}

// pause waits between fragments, giving up early if the server is stopping.
func (h *Handshake) pause(ctx context.Context) error {
	timer := time.NewTimer(h.fragmentDelay())
	defer timer.Stop()

	select {
	case <-timer.C:
		return nil
	case <-ctx.Done():
		return ctx.Err()
	}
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

	conn.Counters.PacketsOut.Add(1)
	conn.Counters.BytesOut.Add(uint64(len(raw)))
	return r.Send(peer, raw)
}

func (h *Handshake) rmcCodec() *rmc.Codec {
	return rmc.NewCodec(h.Codec.ByteOrder)
}

func isUnimplemented(err error) bool {
	var u *rmc.ErrUnimplemented
	return errors.As(err, &u)
}
