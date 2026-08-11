package gateway

import (
	"bufio"
	"encoding/binary"
	"fmt"
	"os"
	"sync"
	"time"
)

// captureMagic identifies a capture file and its format version.
const captureMagic = "ACBCAP01"

// Direction records which way a datagram was travelling.
type Direction uint8

const (
	// Inbound is a datagram received from a client.
	Inbound Direction = iota
	// Outbound is a datagram sent to a client.
	Outbound
)

func (d Direction) String() string {
	if d == Inbound {
		return "in"
	}
	return "out"
}

// Capture appends raw datagrams to a file for later analysis.
//
// Recording happens before any attempt to decode, so a capture is still
// complete and useful when the wire format is not yet understood -- which is
// the situation this exists for.
type Capture struct {
	mu  sync.Mutex
	f   *os.File
	w   *bufio.Writer
	seq uint64
}

// NewCapture creates or truncates a capture file.
func NewCapture(path string) (*Capture, error) {
	f, err := os.Create(path)
	if err != nil {
		return nil, fmt.Errorf("creating capture %s: %w", path, err)
	}

	w := bufio.NewWriter(f)
	if _, err := w.WriteString(captureMagic); err != nil {
		f.Close()
		return nil, err
	}
	return &Capture{f: f, w: w}, nil
}

// Record appends one datagram.
//
// Each record is: nanosecond timestamp, direction, the peer address as a
// length-prefixed string, then the length-prefixed payload. Everything is
// little endian.
func (c *Capture) Record(dir Direction, peer string, data []byte) error {
	c.mu.Lock()
	defer c.mu.Unlock()

	var hdr [8]byte
	binary.LittleEndian.PutUint64(hdr[:], uint64(time.Now().UnixNano()))
	if _, err := c.w.Write(hdr[:]); err != nil {
		return err
	}
	if err := c.w.WriteByte(byte(dir)); err != nil {
		return err
	}

	var length [4]byte
	binary.LittleEndian.PutUint32(length[:], uint32(len(peer)))
	if _, err := c.w.Write(length[:]); err != nil {
		return err
	}
	if _, err := c.w.WriteString(peer); err != nil {
		return err
	}

	binary.LittleEndian.PutUint32(length[:], uint32(len(data)))
	if _, err := c.w.Write(length[:]); err != nil {
		return err
	}
	if _, err := c.w.Write(data); err != nil {
		return err
	}

	c.seq++

	// Flush every record. Captures are small and the interesting case is
	// inspecting one after the emulator or the server has been killed.
	return c.w.Flush()
}

// Count reports how many datagrams have been recorded.
func (c *Capture) Count() uint64 {
	c.mu.Lock()
	defer c.mu.Unlock()
	return c.seq
}

// Close flushes and closes the capture file.
func (c *Capture) Close() error {
	c.mu.Lock()
	defer c.mu.Unlock()

	if c.f == nil {
		return nil
	}
	err := c.w.Flush()
	if cerr := c.f.Close(); err == nil {
		err = cerr
	}
	c.f = nil
	return err
}

// Record is one datagram read back from a capture file.
type Record struct {
	Time      time.Time
	Direction Direction
	Peer      string
	Data      []byte
}

// ReadCapture loads every record from a capture file.
func ReadCapture(path string) ([]Record, error) {
	raw, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}
	if len(raw) < len(captureMagic) || string(raw[:len(captureMagic)]) != captureMagic {
		return nil, fmt.Errorf("%s is not a capture file", path)
	}

	var (
		out []Record
		pos = len(captureMagic)
	)
	for pos < len(raw) {
		need := func(n int) bool { return pos+n <= len(raw) }

		if !need(13) {
			return out, fmt.Errorf("truncated record header at offset %d", pos)
		}
		rec := Record{
			Time:      time.Unix(0, int64(binary.LittleEndian.Uint64(raw[pos:pos+8]))),
			Direction: Direction(raw[pos+8]),
		}
		pos += 9

		peerLen := int(binary.LittleEndian.Uint32(raw[pos : pos+4]))
		pos += 4
		if !need(peerLen + 4) {
			return out, fmt.Errorf("truncated peer address at offset %d", pos)
		}
		rec.Peer = string(raw[pos : pos+peerLen])
		pos += peerLen

		dataLen := int(binary.LittleEndian.Uint32(raw[pos : pos+4]))
		pos += 4
		if !need(dataLen) {
			return out, fmt.Errorf("truncated payload at offset %d", pos)
		}
		rec.Data = raw[pos : pos+dataLen]
		pos += dataLen

		out = append(out, rec)
	}
	return out, nil
}
