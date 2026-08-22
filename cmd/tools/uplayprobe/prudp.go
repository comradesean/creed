package main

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

// serverVPort is the port number the server answers on. Both the game and the
// overlay address it as OldRVSec:1.
const serverVPort = 1

// client is one PRUDP connection, driven from the client's side.
//
// It is deliberately synchronous: a request goes out, the reply is waited for,
// and nothing else happens in between. The real client runs a full transport
// with windows and retransmission, but a test that issues one call at a time
// needs none of that, and a synchronous client makes a stall report as a
// timeout on a named call rather than as silence.
type client struct {
	conn  *net.UDPConn
	codec *prudp.Codec
	rmcc  *rmc.Codec

	vport uint8

	sessionID uint8

	// serverSig is the signature the server offered in its SYN reply and
	// expects quoted back on everything we send.
	serverSig uint32

	// clientSig is ours, which the server quotes back to us.
	clientSig uint32

	seq     uint16
	callID  uint32
	timeout time.Duration

	step  *Step
	trace bool
}

func dial(addr string, key string, vport uint8, timeout time.Duration, s *Step, trace bool) (*client, error) {
	raddr, err := net.ResolveUDPAddr("udp", addr)
	if err != nil {
		return nil, fmt.Errorf("resolving %s: %w", addr, err)
	}
	conn, err := net.DialUDP("udp", nil, raddr)
	if err != nil {
		return nil, fmt.Errorf("dialling %s: %w", addr, err)
	}
	return &client{
		conn:    conn,
		codec:   prudp.NewCodec(accessKey, []byte(key)),
		rmcc:    rmc.NewCodec(binary.LittleEndian),
		vport:   vport,
		timeout: timeout,
		callID:  1,
		step:    s,
		trace:   trace,
	}, nil
}

// accessKey is the Quazal access key for this title. It sets the checksum base,
// so a wrong one makes every packet we send fail the server's own check.
const accessKey = "HgBfd54p"

func (c *client) Close() {
	// A DISCONNECT is not required -- the server times connections out -- but
	// sending one keeps the server's log reading like a real session's, which
	// matters when this tool is used alongside it.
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
	c.conn.Close()
}

func (c *client) send(p *prudp.Packet) error {
	raw, err := c.codec.Encode(p)
	if err != nil {
		return fmt.Errorf("encoding %s: %w", p.Type, err)
	}
	if c.trace {
		c.step.Note("send %s %s seq=%d payload=%d", p.Type, p.Flags, p.SequenceID, len(p.Payload))
	}
	_, err = c.conn.Write(raw)
	return err
}

// receive reads one datagram and returns every packet in it. Several packets
// may share a datagram, so a reader that takes only the first drops traffic.
func (c *client) receive(deadline time.Time) ([]*prudp.Packet, error) {
	if err := c.conn.SetReadDeadline(deadline); err != nil {
		return nil, err
	}
	buf := make([]byte, prudp.MaxDatagram)
	n, err := c.conn.Read(buf)
	if err != nil {
		return nil, err
	}
	packets, err := c.codec.DecodeAll(buf[:n])
	if err != nil {
		return packets, fmt.Errorf("decoding a datagram of %d bytes: %w", n, err)
	}
	for _, p := range packets {
		if c.trace {
			c.step.Note("recv %s %s seq=%d payload=%d", p.Type, p.Flags, p.SequenceID, len(p.RawPayload))
		}
	}
	return packets, nil
}

// ack mirrors a packet back, which is what stops the server retransmitting it.
func (c *client) ack(p *prudp.Packet) error {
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

// Handshake performs SYN and CONNECT.
//
// ticketBody and sessionKey come from the ticket the authentication server
// issued. With them the CONNECT carries a challenge the server can only answer
// by recovering the same session key, which is the one part of this exchange
// that proves anything about the server's ticket handling. Without them the
// CONNECT is empty, which is what an unauthenticated connection looks like.
func (c *client) Handshake(principal uint32, ticketBody, sessionKey []byte) error {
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
	c.step.Note("SYN answered, server connection signature %#08x", c.serverSig)

	c.sessionID = randomByte()
	c.clientSig = randomUint32()
	c.seq = 1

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

	var challenge uint32
	if len(ticketBody) > 0 && len(sessionKey) > 0 {
		challenge = randomUint32()
		payload, err := buildConnectPayload(principal, 1, challenge, ticketBody, sessionKey)
		if err != nil {
			return err
		}
		connect.Payload = payload
	}

	if err := c.send(connect); err != nil {
		return err
	}
	reply, err := c.await(prudp.TypeConnect)
	if err != nil {
		return fmt.Errorf("waiting for the CONNECT reply: %w", err)
	}

	if connect.Payload == nil {
		c.step.Note("CONNECT answered with no challenge, so the connection is unauthenticated")
		return nil
	}

	if err := c.codec.Unseal(reply); err != nil {
		return fmt.Errorf("decrypting the CONNECT reply: %w", err)
	}
	if len(reply.Payload) < 8 {
		return fmt.Errorf("the CONNECT reply carries %d bytes, want 8", len(reply.Payload))
	}
	answer := binary.LittleEndian.Uint32(reply.Payload[4:8])

	// The client verifies challenge+1 and nothing else. Getting it right means
	// the server opened our ticket body and recovered the session key we
	// encrypted the challenge under.
	c.step.Check(answer == challenge+1,
		"the CONNECT challenge %#08x was answered with %#08x, proving the ticket was opened", challenge, answer)
	return nil
}

// buildConnectPayload assembles the CONNECT body: the ticket body the client
// forwards untouched, then the challenge sealed under the session key.
func buildConnectPayload(principal, connectionID, challenge uint32, ticketBody, sessionKey []byte) ([]byte, error) {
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

// await waits for a packet of a type, acknowledging anything else that arrives.
func (c *client) await(want prudp.PacketType) (*prudp.Packet, error) {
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

// Call issues an RMC request and returns the response message.
//
// A response larger than one packet arrives in fragments numbered downwards
// with the last numbered zero, exactly as the server sends them, so they are
// concatenated in arrival order.
func (c *client) Call(proto rmc.ProtocolID, method uint32, body []byte) (*rmc.Message, error) {
	callID := c.callID
	c.callID++

	request := c.rmcc.EncodeRequest(proto, callID, method, body)
	if len(request) > prudp.MaxRMCPayload {
		return nil, fmt.Errorf("the request is %d bytes; this tool does not fragment requests", len(request))
	}

	c.seq++
	packet := &prudp.Packet{
		Source:     prudp.VPort{Type: prudp.StreamOldRVSec, Port: c.vport},
		Dest:       prudp.VPort{Type: prudp.StreamOldRVSec, Port: serverVPort},
		Type:       prudp.TypeData,
		Flags:      prudp.FlagReliable | prudp.FlagNeedAck,
		SessionID:  c.sessionID,
		Signature:  c.serverSig,
		SequenceID: c.seq,
		PartNumber: 0,
		Payload:    request,
	}
	if err := c.send(packet); err != nil {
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
