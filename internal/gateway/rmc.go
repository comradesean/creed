package gateway

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"net"
	"runtime/debug"
	"sync/atomic"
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
	conn.rememberPlayerRoute(p.Source, p.SessionID)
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

// requestCallID hands out call IDs for server-initiated requests. Nothing
// currently correlates a client's reply back to one of these (see onData's
// "RMC response from client" branch), so this only has to be unique enough to
// tell entries apart in a log, not tracked against a pending table the way a
// client's own call IDs are.
var requestCallID atomic.Uint32

// serverVPort is this server's own virtual port on the secure/RVSec stream,
// confirmed from live two-player captures (see docs/services.md's
// NATTraversalRelay section): every ordinary response is stamped
// OldRVSec:1->OldRVSec:15, client requests the mirror image, across every
// connection checked. It is not per-connection or negotiated, the same way
// trackingVPort is not -- it is a fixed identity this server answers as, not
// something a client hands us -- which is why it is a constant here rather
// than something remembered off a packet the way the client's own vport is.
var serverVPort = prudp.VPort{Type: prudp.StreamOldRVSec, Port: 1}

// PushRequest sends a server-initiated RMC request into an already-open
// connection, identified by principal ID rather than by address since the
// caller does not have -- and should not need -- a raw peer address for
// someone else's connection. It reports whether a live connection was found
// to push into; a target who is not connected at all is not an error, just
// nothing to introduce.
//
// This is how NATTraversalRelay introduces two peers that found each other
// through GameSession (see docs/services.md): unlike sendRMC, which answers
// an inbound packet by mirroring its own addressing, there is no inbound
// packet to mirror here. The target's own virtual port and session ID have to
// already be known, which is why Connection remembers them (see
// rememberPlayerRoute) the first time that connection's own RMC traffic is
// seen -- a connection that has never made an RMC call of its own cannot be
// pushed into. Which virtual port that traffic arrives on is the client's
// choice and varies between runs, so it is read off the traffic rather than
// assumed; see rememberPlayerRoute for the capture that establishes it.
//
// This reuses sendRMC rather than calling sendFragment itself specifically to
// inherit its small-message-is-unreliable choice: ref/acb-rdv's own
// SendRequest (RMC.cs) sends exactly this kind of push with FLAG_NEED_ACK but
// *not* FLAG_RELIABLE, and the first version of this method got that wrong by
// hardcoding reliable, which draws the outgoing sequence number from the
// wrong of the two independently-numbered substreams -- see substream's own
// doc comment for why that leaves a client waiting on a sequence number that
// will never arrive. Matching sendRMC's own small-vs-large split keeps this
// from silently drifting from that choice if the payload ever grows past one
// packet.
func (h *Handshake) PushRequest(ctx context.Context, r Responder, targetPID uint32, proto rmc.ProtocolID, methodID uint32, body []byte) (bool, error) {
	conn, ok := h.Registry.ByPID(targetPID)
	if !ok {
		return false, nil
	}

	vport, sessionID := conn.playerRoute()
	if vport == (prudp.VPort{}) {
		return false, fmt.Errorf("gateway: connection for principal %d has no known virtual port yet", targetPID)
	}

	msg := h.rmcCodec().EncodeRequest(proto, requestCallID.Add(1), methodID, body)

	// sendRMC/sendFragment read Source/Dest/SessionID off req and otherwise
	// ignore it, so a packet carrying only those three fields is enough --
	// there is no real inbound request being answered. sendFragment sets its
	// reply's Source to req.Dest and Dest to req.Source (mirroring how it
	// answers an ordinary request), so req.Source here is the target (what
	// the outgoing Dest becomes) and req.Dest is this server's own identity
	// (what the outgoing Source becomes) -- unlike an ordinary response, the
	// two are not the same value.
	fakeReq := &prudp.Packet{Source: vport, Dest: serverVPort, SessionID: sessionID}
	return true, h.sendRMC(ctx, h.logger(), r, conn.Peer, conn, fakeReq, msg)
}

func isUnimplemented(err error) bool {
	var u *rmc.ErrUnimplemented
	return errors.As(err, &u)
}
