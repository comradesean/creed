// Package prudpclient is the client half of a PRUDP conversation: it dials a
// server the way the game does, handshakes with or without a ticket, and
// issues RMC calls. The tools that pose as the game -- uplayclient and
// uplayprobe -- share it; the judging of what the server answered happens in
// the tools, above it. Nothing here is a fidelity claim about the ELF: it is
// the transport the replies arrive over.
//
// It is deliberately synchronous: a request goes out, the reply is waited for,
// and nothing else happens in between. The real client runs a full transport
// with windows and retransmission, but a tool that issues one call at a time
// needs none of that, and a synchronous client makes a stall report as a
// timeout on a named call rather than as silence.
package prudpclient

import (
	"crypto/hmac"
	"crypto/md5"
	"crypto/rand"
	"crypto/rc4"
	"encoding/binary"
	"fmt"
	"math/big"
	"net"
	"time"

	"github.com/comradesean/acb-server/internal/prudp"
	"github.com/comradesean/acb-server/internal/rmc"
)

// accessKey is the Quazal access key the game is launched with (-rvkey=HgBfd54p).
// It sets the packet checksum base, so the wrong one makes every packet this
// transport sends fail the server's own check before any reply is possible.
const accessKey = "HgBfd54p"

// serverVPort is the virtual port the server answers on; both the game and the
// overlay address it as OldRVSec:1.
const serverVPort = 1

// Conn is one PRUDP connection driven from the client's side, one call at a
// time.
type Conn struct {
	udp   *net.UDPConn
	codec *prudp.Codec
	rmcc  *rmc.Codec

	vport     uint8
	sessionID uint8

	// serverSig is the signature the server offered in its SYN reply and
	// expects quoted back on everything we send; clientSig is ours, which the
	// server quotes back to us.
	serverSig uint32
	clientSig uint32

	seq     uint16
	callID  uint32
	timeout time.Duration

	// trace, when set, is given one line per packet sent or received, so a
	// probe can show the exchange under a verbose flag.
	trace func(format string, args ...any)
}

// Dial opens the UDP socket and prepares the codecs; no packet is sent until
// the handshake. trace may be nil.
func Dial(addr, rc4Key string, vport uint8, timeout time.Duration, trace func(string, ...any)) (*Conn, error) {
	raddr, err := net.ResolveUDPAddr("udp", addr)
	if err != nil {
		return nil, fmt.Errorf("resolving %s: %w", addr, err)
	}
	udp, err := net.DialUDP("udp", nil, raddr)
	if err != nil {
		return nil, fmt.Errorf("dialling %s: %w", addr, err)
	}
	return &Conn{
		udp:     udp,
		codec:   prudp.NewCodec(accessKey, []byte(rc4Key)),
		rmcc:    rmc.NewCodec(binary.LittleEndian),
		vport:   vport,
		timeout: timeout,
		callID:  1,
		trace:   trace,
	}, nil
}

func (c *Conn) Close() {
	// A DISCONNECT is not required -- the server times connections out -- but
	// sending one keeps the server's log reading like a real session's, which
	// matters when these tools are used alongside it.
	c.seq++
	_ = c.send(&prudp.Packet{
		Source:     prudp.VPort{Type: prudp.StreamOldRVSec, Port: c.vport},
		Dest:       prudp.VPort{Type: prudp.StreamOldRVSec, Port: serverVPort},
		Type:       prudp.TypeDisconnect,
		Flags:      prudp.FlagReliable | prudp.FlagNeedAck,
		SessionID:  c.sessionID,
		Signature:  c.serverSig,
		SequenceID: c.seq,
	})
	c.udp.Close()
}

// LocalIP is the address this side would report as its own station URL, the
// way the game reports its console's address during registration.
func (c *Conn) LocalIP() string {
	if a, ok := c.udp.LocalAddr().(*net.UDPAddr); ok {
		return a.IP.String()
	}
	return "0.0.0.0"
}

// ServerSignature is the connection signature the server offered in its SYN
// reply, for a probe that wants to report it.
func (c *Conn) ServerSignature() uint32 {
	return c.serverSig
}

func (c *Conn) send(p *prudp.Packet) error {
	raw, err := c.codec.Encode(p)
	if err != nil {
		return fmt.Errorf("encoding %s: %w", p.Type, err)
	}
	if c.trace != nil {
		c.trace("send %s %s seq=%d payload=%d", p.Type, p.Flags, p.SequenceID, len(p.Payload))
	}
	_, err = c.udp.Write(raw)
	return err
}

// receive reads one datagram and returns every packet in it. Several packets
// may share a datagram, so a reader that takes only the first drops traffic.
func (c *Conn) receive(deadline time.Time) ([]*prudp.Packet, error) {
	if err := c.udp.SetReadDeadline(deadline); err != nil {
		return nil, err
	}
	buf := make([]byte, prudp.MaxDatagram)
	n, err := c.udp.Read(buf)
	if err != nil {
		return nil, err
	}
	packets, err := c.codec.DecodeAll(buf[:n])
	if err != nil {
		return packets, fmt.Errorf("decoding a datagram of %d bytes: %w", n, err)
	}
	if c.trace != nil {
		for _, p := range packets {
			c.trace("recv %s %s seq=%d payload=%d", p.Type, p.Flags, p.SequenceID, len(p.RawPayload))
		}
	}
	return packets, nil
}

// ack mirrors a packet back, which is what stops the server retransmitting it.
func (c *Conn) ack(p *prudp.Packet) error {
	return c.send(&prudp.Packet{
		Source:     prudp.VPort{Type: prudp.StreamOldRVSec, Port: c.vport},
		Dest:       prudp.VPort{Type: prudp.StreamOldRVSec, Port: serverVPort},
		Type:       p.Type,
		Flags:      prudp.FlagAck,
		SessionID:  c.sessionID,
		Signature:  c.serverSig,
		SequenceID: p.SequenceID,
	})
}

// await waits for a packet of a type, acknowledging anything else that arrives.
func (c *Conn) await(want prudp.PacketType) (*prudp.Packet, error) {
	deadline := time.Now().Add(c.timeout)
	for {
		packets, err := c.receive(deadline)
		if err != nil {
			return nil, err
		}
		for _, p := range packets {
			if p.Type == want && p.Flags.Has(prudp.FlagAck) {
				return p, nil
			}
			if p.Type == prudp.TypePing && !p.Flags.Has(prudp.FlagAck) {
				_ = c.ack(p)
			}
		}
	}
}

// Syn opens the connection: SYN out, SYN acknowledgement back. The server's
// answer carries the connection signature it expects quoted on everything
// after, and a fresh session ID and client signature are chosen here for the
// CONNECT to carry.
func (c *Conn) Syn() error {
	if err := c.send(&prudp.Packet{
		Source: prudp.VPort{Type: prudp.StreamOldRVSec, Port: c.vport},
		Dest:   prudp.VPort{Type: prudp.StreamOldRVSec, Port: serverVPort},
		Type:   prudp.TypeSyn,
		Flags:  prudp.FlagNeedAck,
	}); err != nil {
		return err
	}
	syn, err := c.await(prudp.TypeSyn)
	if err != nil {
		return fmt.Errorf("waiting for the SYN reply: %w", err)
	}
	c.serverSig = syn.ConnectionSignature
	c.sessionID = randomByte()
	c.clientSig = randomUint32()
	c.seq = 1
	return nil
}

// ConnectResult is what the CONNECT exchange proved about the server.
type ConnectResult struct {
	// Challenged is false when the CONNECT went out empty, which is what an
	// unauthenticated connection (the authentication server's own) looks like.
	// Challenge and Answer are then meaningless.
	Challenged bool

	// Challenge went out sealed under the session key; Answer is what came
	// back. The client verifies challenge+1 and nothing else.
	Challenge uint32
	Answer    uint32
}

// OK reports whether the server answered the challenge, which proves it opened
// the ticket and recovered the same session key the challenge was sealed
// under. It is the one part of the handshake that proves anything about the
// server's ticket handling.
func (r ConnectResult) OK() bool {
	return r.Challenged && r.Answer == r.Challenge+1
}

// Connect completes the handshake begun by Syn, carrying the ticket when there
// is one. ticketBody and sessionKey come from the ticket the authentication
// server issued; without them the CONNECT is empty.
func (c *Conn) Connect(principal uint32, ticketBody, sessionKey []byte) (ConnectResult, error) {
	connect := &prudp.Packet{
		Source:              prudp.VPort{Type: prudp.StreamOldRVSec, Port: c.vport},
		Dest:                prudp.VPort{Type: prudp.StreamOldRVSec, Port: serverVPort},
		Type:                prudp.TypeConnect,
		Flags:               prudp.FlagReliable | prudp.FlagNeedAck,
		SessionID:           c.sessionID,
		Signature:           c.serverSig,
		SequenceID:          c.seq,
		ConnectionSignature: c.clientSig,
	}

	var result ConnectResult
	if len(ticketBody) > 0 && len(sessionKey) > 0 {
		result.Challenged = true
		result.Challenge = randomUint32()
		payload, err := connectPayload(principal, 1, result.Challenge, ticketBody, sessionKey)
		if err != nil {
			return result, err
		}
		connect.Payload = payload
	}
	if err := c.send(connect); err != nil {
		return result, err
	}
	reply, err := c.await(prudp.TypeConnect)
	if err != nil {
		return result, fmt.Errorf("waiting for the CONNECT reply: %w", err)
	}
	if !result.Challenged {
		return result, nil
	}
	if err := c.codec.Unseal(reply); err != nil {
		return result, fmt.Errorf("decrypting the CONNECT reply: %w", err)
	}
	if len(reply.Payload) < 8 {
		return result, fmt.Errorf("the CONNECT reply carries %d bytes, want 8", len(reply.Payload))
	}
	result.Answer = binary.LittleEndian.Uint32(reply.Payload[4:8])
	return result, nil
}

// connectPayload assembles the CONNECT body: the ticket body the client
// forwards untouched, then the challenge sealed under the session key.
func connectPayload(principal, connectionID, challenge uint32, ticketBody, sessionKey []byte) ([]byte, error) {
	plain := make([]byte, 12)
	binary.LittleEndian.PutUint32(plain[0:4], principal)
	binary.LittleEndian.PutUint32(plain[4:8], connectionID)
	binary.LittleEndian.PutUint32(plain[8:12], challenge)

	cipher, err := rc4.NewCipher(sessionKey)
	if err != nil {
		return nil, fmt.Errorf("rc4 under the session key: %w", err)
	}
	sealed := make([]byte, len(plain))
	cipher.XORKeyStream(sealed, plain)

	mac := hmac.New(md5.New, sessionKey)
	mac.Write(sealed)
	sum := mac.Sum(nil)

	out := make([]byte, 0, 8+len(ticketBody)+len(sealed)+len(sum))
	out = binary.LittleEndian.AppendUint32(out, uint32(len(ticketBody)))
	out = append(out, ticketBody...)
	// The declared length counts the HMAC, which is why the ciphertext is
	// sixteen bytes shorter than it claims.
	out = binary.LittleEndian.AppendUint32(out, uint32(len(sealed)+len(sum)))
	out = append(out, sealed...)
	return append(out, sum...), nil
}

// Call issues an RMC request and returns the response message.
//
// A response larger than one packet arrives in fragments numbered downwards
// with the last numbered zero, exactly as the server sends them, so they are
// concatenated in arrival order.
func (c *Conn) Call(proto rmc.ProtocolID, method uint32, body []byte) (*rmc.Message, error) {
	callID := c.callID
	c.callID++

	request := c.rmcc.EncodeRequest(proto, callID, method, body)
	if len(request) > prudp.MaxRMCPayload {
		return nil, fmt.Errorf("the request is %d bytes; this tool does not fragment requests", len(request))
	}

	c.seq++
	if err := c.send(&prudp.Packet{
		Source:     prudp.VPort{Type: prudp.StreamOldRVSec, Port: c.vport},
		Dest:       prudp.VPort{Type: prudp.StreamOldRVSec, Port: serverVPort},
		Type:       prudp.TypeData,
		Flags:      prudp.FlagReliable | prudp.FlagNeedAck,
		SessionID:  c.sessionID,
		Signature:  c.serverSig,
		SequenceID: c.seq,
		Payload:    request,
	}); err != nil {
		return nil, err
	}

	var assembled []byte
	deadline := time.Now().Add(c.timeout)
	for {
		packets, err := c.receive(deadline)
		if err != nil {
			return nil, fmt.Errorf("waiting for the response: %w", err)
		}
		for _, p := range packets {
			if p.Flags.Has(prudp.FlagAck) {
				continue
			}
			if p.Type == prudp.TypePing {
				_ = c.ack(p)
				continue
			}
			if p.Type != prudp.TypeData {
				continue
			}

			// Acknowledge before decoding. The server retransmits until it
			// sees the acknowledgement, and a duplicate response is much
			// harder to read than a slow one.
			if err := c.ack(p); err != nil {
				return nil, err
			}
			if err := c.codec.Unseal(p); err != nil {
				return nil, fmt.Errorf("decrypting the response: %w", err)
			}

			assembled = append(assembled, p.Payload...)
			if p.PartNumber != 0 {
				// More to come, and the transfer is paced, so keep waiting.
				deadline = time.Now().Add(c.timeout)
				continue
			}

			msg, err := c.rmcc.Decode(assembled)
			if err != nil {
				return nil, fmt.Errorf("decoding the response (%d bytes): %w", len(assembled), err)
			}
			if msg.CallID != callID {
				// A response to something else, which should not happen with
				// one call in flight. Report rather than silently accept it.
				return nil, fmt.Errorf("response callID %d does not match the request's %d", msg.CallID, callID)
			}
			return msg, nil
		}
	}
}

func randomByte() uint8 {
	n, err := rand.Int(rand.Reader, big.NewInt(255))
	if err != nil {
		return 0x42
	}
	return uint8(n.Int64()) + 1
}

func randomUint32() uint32 {
	var b [4]byte
	if _, err := rand.Read(b[:]); err != nil {
		return 0x11223344
	}
	return binary.LittleEndian.Uint32(b[:])
}
