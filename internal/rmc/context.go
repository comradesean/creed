package rmc

import (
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
type Context struct {
	// Peer is the client's network address.
	Peer net.Addr

	// VPort is the virtual port the call arrived on. The player and telemetry
	// connections both issue calls and must be distinguished, since the
	// telemetry pseudo-user is not a real account.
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
