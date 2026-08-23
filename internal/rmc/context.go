package rmc

import (
	"context"
	"log/slog"
	"net"
)

// Account is the identity a connection is acting as.
type Account struct {
	// PID is the Quazal principal ID.
	PID uint32

	// Name is the account name the client logged in with. On PS3 this is the
	// PlayStation Network online ID.
	Name string
}

// Context carries what a handler needs about the caller and the server.
//
// This is deliberately not a [context.Context] itself. It is a bag of
// per-call facts, which is a different job from carrying cancellation, and
// conflating the two would mean every handler that wanted a field had to
// unwrap a value from a context to get it. The standard context is held
// alongside, in Ctx.
type Context struct {
	// Ctx carries cancellation from the server that accepted this call, and is
	// what a handler should pass to anything that can block or that takes a
	// context of its own. Reaching it through [Context.Context] rather than
	// this field directly is safe when it may be unset.
	Ctx context.Context

	// Peer is the client's network address.
	Peer net.Addr

	// VPort is the virtual port the call arrived on -- only the port nibble
	// of the PRUDP virtual port, narrower than prudp.VPort, which also
	// carries the stream type. Each virtual port is an independent connection
	// issuing calls of its own, so log lines carry it to tell them apart. It
	// says nothing about who is calling: 14 and 15 are per-boot choices, not
	// roles, so identity comes from Account, never from this number.
	VPort uint8

	// Account is the caller's identity, populated once it has logged in.
	Account *Account

	// Advertise is the address clients should be told to connect to.
	Advertise string

	// SecurePort is the UDP port of the secure Rendez-Vous server.
	SecurePort uint16

	// ServerPID is the principal ID representing the secure server.
	ServerPID uint32

	Log *slog.Logger
}

// Logger returns the context logger, falling back to the default.
func (c *Context) Logger() *slog.Logger {
	if c.Log != nil {
		return c.Log
	}
	return slog.Default()
}

// Context returns the cancellation context for this call, falling back to
// [context.Background] when there is none. Handlers written before the
// plumbing existed, and tests that build a Context by hand, both leave Ctx
// unset, and neither should have to nil-check it.
func (c *Context) Context() context.Context {
	if c == nil || c.Ctx == nil {
		return context.Background()
	}
	return c.Ctx
}
