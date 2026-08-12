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

// accessKey is the Quazal access key the game is launched with (-rvkey=HgBfd54p).
// It sets the packet checksum base, so the wrong one makes every packet this
// tool sends fail the server's own check before any reply is possible.
const accessKey = "HgBfd54p"

// serverVPort is the virtual port the server answers on; both the game and the
// overlay address it as OldRVSec:1.
const serverVPort = 1

// conn is one PRUDP connection driven from the client's side, one call at a
// time. Nothing here is a fidelity claim about the ELF: it is the transport the
// replies arrive over, and the judging happens above it.
type conn struct {
	udp   *net.UDPConn
	codec *prudp.Codec
	rmcc  *rmc.Codec

	vport     uint8
	sessionID uint8
	serverSig uint32
	clientSig uint32

	seq     uint16
	callID  uint32
	timeout time.Duration

	log func(format string, args ...any)
}

func dial(addr, rc4Key string, vport uint8, timeout time.Duration, log func(string, ...any)) (*conn, error) {
	raddr, err := net.ResolveUDPAddr("udp", addr)
	if err != nil {
		return nil, fmt.Errorf("resolving %s: %w", addr, err)
	}
	udp, err := net.DialUDP("udp", nil, raddr)
	if err != nil {
		return nil, fmt.Errorf("dialling %s: %w", addr, err)
	}
	return &conn{
		udp:     udp,
		codec:   prudp.NewCodec(accessKey, []byte(rc4Key)),
		rmcc:    rmc.NewCodec(binary.LittleEndian),
		vport:   vport,
		timeout: timeout,
		callID:  1,
		log:     log,
	}, nil
}

func (c *conn) Close() {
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

func (c *conn) LocalIP() string {
	if a, ok := c.udp.LocalAddr().(*net.UDPAddr); ok {
		return a.IP.String()
	}
	return "0.0.0.0"
}

func (c *conn) send(p *prudp.Packet) error {
	raw, err := c.codec.Encode(p)
	if err != nil {
		return fmt.Errorf("encoding %s: %w", p.Type, err)
	}
	_, err = c.udp.Write(raw)
	return err
}

func (c *conn) receive(deadline time.Time) ([]*prudp.Packet, error) {
	if err := c.udp.SetReadDeadline(deadline); err != nil {
		return nil, err
	}
	buf := make([]byte, prudp.MaxDatagram)
	n, err := c.udp.Read(buf)
	if err != nil {
		return nil, err
	}
	return c.codec.DecodeAll(buf[:n])
}

func (c *conn) ack(p *prudp.Packet) error {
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

func (c *conn) await(want prudp.PacketType) (*prudp.Packet, error) {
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

// Handshake performs SYN then CONNECT, carrying the ticket when there is one.
//
// The challenge check is the only thing the client verifies about the reply,
// and it proves the server opened the ticket and recovered the same session
// key. Its answer is challenge+1.
func (c *conn) Handshake(principal uint32, ticketBody, sessionKey []byte) (challengeOK bool, err error) {
	if err := c.send(&prudp.Packet{
		Source: prudp.VPort{Type: prudp.StreamOldRVSec, Port: c.vport},
		Dest:   prudp.VPort{Type: prudp.StreamOldRVSec, Port: serverVPort},
		Type:   prudp.TypeSyn,
		Flags:  prudp.FlagNeedAck,
	}); err != nil {
		return false, err
	}
	syn, err := c.await(prudp.TypeSyn)
	if err != nil {
		return false, fmt.Errorf("waiting for the SYN reply: %w", err)
	}
	c.serverSig = syn.ConnectionSignature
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
		payload, err := connectPayload(principal, 1, challenge, ticketBody, sessionKey)
		if err != nil {
			return false, err
		}
		connect.Payload = payload
	}
	if err := c.send(connect); err != nil {
		return false, err
	}
	reply, err := c.await(prudp.TypeConnect)
	if err != nil {
		return false, fmt.Errorf("waiting for the CONNECT reply: %w", err)
	}
	if connect.Payload == nil {
		return false, nil
	}
	if err := c.codec.Unseal(reply); err != nil {
		return false, fmt.Errorf("decrypting the CONNECT reply: %w", err)
	}
	if len(reply.Payload) < 8 {
		return false, fmt.Errorf("the CONNECT reply carries %d bytes, want 8", len(reply.Payload))
	}
	answer := binary.LittleEndian.Uint32(reply.Payload[4:8])
	return answer == challenge+1, nil
}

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
	out = binary.LittleEndian.AppendUint32(out, uint32(len(sealed)+len(sum)))
	out = append(out, sealed...)
	return append(out, sum...), nil
}

// Call issues an RMC request and returns the response, reassembling fragments.
func (c *conn) Call(proto rmc.ProtocolID, method uint32, body []byte) (*rmc.Message, error) {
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
			if err := c.ack(p); err != nil {
				return nil, err
			}
			if err := c.codec.Unseal(p); err != nil {
				return nil, fmt.Errorf("decrypting the response: %w", err)
			}
			assembled = append(assembled, p.Payload...)
			if p.PartNumber != 0 {
				deadline = time.Now().Add(c.timeout)
				continue
			}
			msg, err := c.rmcc.Decode(assembled)
			if err != nil {
				return nil, fmt.Errorf("decoding the response (%d bytes): %w", len(assembled), err)
			}
			if msg.CallID != callID {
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
