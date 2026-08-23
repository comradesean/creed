package main

import (
	"time"

	"github.com/comradesean/acb-server/cmd/tools/internal/prudpclient"
)

// client is one PRUDP connection driven from the client's side. The transport
// itself is shared with uplayclient (prudpclient); what this wrapper adds is
// the probe's reporting: handshake milestones land in the step, and with -v
// every packet sent or received is traced there too.
type client struct {
	*prudpclient.Conn
	step *Step
}

func dial(addr string, key string, vport uint8, timeout time.Duration, s *Step, trace bool) (*client, error) {
	var tracef func(string, ...any)
	if trace {
		tracef = s.Note
	}
	c, err := prudpclient.Dial(addr, key, vport, timeout, tracef)
	if err != nil {
		return nil, err
	}
	return &client{Conn: c, step: s}, nil
}

// Handshake performs SYN and CONNECT.
//
// ticketBody and sessionKey come from the ticket the authentication server
// issued. With them the CONNECT carries a challenge the server can only answer
// by recovering the same session key, which is the one part of this exchange
// that proves anything about the server's ticket handling. Without them the
// CONNECT is empty, which is what an unauthenticated connection looks like.
func (c *client) Handshake(principal uint32, ticketBody, sessionKey []byte) error {
	if err := c.Syn(); err != nil {
		return err
	}
	c.step.Note("SYN answered, server connection signature %#08x", c.ServerSignature())

	result, err := c.Connect(principal, ticketBody, sessionKey)
	if err != nil {
		return err
	}
	if !result.Challenged {
		c.step.Note("CONNECT answered with no challenge, so the connection is unauthenticated")
		return nil
	}

	// The client verifies challenge+1 and nothing else. Getting it right means
	// the server opened our ticket body and recovered the session key we
	// encrypted the challenge under.
	c.step.Check(result.OK(),
		"the CONNECT challenge %#08x was answered with %#08x, proving the ticket was opened", result.Challenge, result.Answer)
	return nil
}
