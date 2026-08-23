package main

import (
	"time"

	"github.com/comradesean/acb-server/cmd/tools/internal/prudpclient"
)

// conn is one PRUDP connection driven from the client's side, one call at a
// time. The transport itself is shared with uplayprobe (prudpclient); it is
// only the medium the replies arrive over, and the judging happens above it.
type conn struct {
	*prudpclient.Conn
}

func dial(addr, rc4Key string, vport uint8, timeout time.Duration) (*conn, error) {
	c, err := prudpclient.Dial(addr, rc4Key, vport, timeout, nil)
	if err != nil {
		return nil, err
	}
	return &conn{Conn: c}, nil
}

// Handshake performs SYN then CONNECT, carrying the ticket when there is one.
//
// The challenge check is the only thing the client verifies about the reply,
// and it proves the server opened the ticket and recovered the same session
// key. Its answer is challenge+1.
func (c *conn) Handshake(principal uint32, ticketBody, sessionKey []byte) (challengeOK bool, err error) {
	if err := c.Syn(); err != nil {
		return false, err
	}
	result, err := c.Connect(principal, ticketBody, sessionKey)
	if err != nil {
		return false, err
	}
	return result.OK(), nil
}
