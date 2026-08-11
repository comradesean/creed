package rmc

import (
	"fmt"
	"sync"
)

// Error is a Quazal result code raised by a handler. Returning one produces an
// error response carrying that code rather than a generic failure.
type Error uint32

func (e Error) Error() string { return fmt.Sprintf("rmc error %#08x", uint32(e)) }

// Code returns the underlying result code.
func (e Error) Code() uint32 { return uint32(e) }

// MethodHandler serves one method of one protocol. The returned bytes become
// the response body.
type MethodHandler func(ctx *Context, req *Message) ([]byte, error)

// Service is a protocol implementation: an identifier, a name for each method
// so logs are readable, and the handlers themselves.
type Service struct {
	Protocol ProtocolID

	// Methods maps method ID to handler. Method IDs are the one-based
	// declaration order of the protocol's DDL definition.
	Methods map[uint32]MethodHandler

	// Names maps method ID to name, for logging. Missing entries are fine.
	Names map[uint32]string
}

// MethodName returns a readable name for a method.
func (s *Service) MethodName(id uint32) string {
	if s != nil {
		if n, ok := s.Names[id]; ok {
			return n
		}
	}
	return fmt.Sprintf("method%d", id)
}

// Router dispatches messages to services.
type Router struct {
	mu       sync.RWMutex
	services map[ProtocolID]*Service
}

// NewRouter returns an empty Router.
func NewRouter() *Router {
	return &Router{services: make(map[ProtocolID]*Service)}
}

// Register adds a service, replacing any previous registration.
func (r *Router) Register(s *Service) {
	r.mu.Lock()
	defer r.mu.Unlock()
	r.services[s.Protocol] = s
}

// Service returns the service for a protocol, or nil.
func (r *Router) Service(p ProtocolID) *Service {
	r.mu.RLock()
	defer r.mu.RUnlock()
	return r.services[p]
}

// Describe names a message's protocol and method as far as it can, for logs.
func (r *Router) Describe(m *Message) string {
	return fmt.Sprintf("%s.%s", m.Protocol, r.Service(m.Protocol).MethodName(m.MethodID))
}

// ErrUnimplemented is returned when nothing handles a message. It is
// deliberately distinguishable so the caller can log it prominently: an
// unimplemented call is the normal way we discover what the client needs next.
type ErrUnimplemented struct {
	Protocol ProtocolID
	MethodID uint32
}

func (e *ErrUnimplemented) Error() string {
	return fmt.Sprintf("no handler for %s method %d", e.Protocol, e.MethodID)
}

// Dispatch routes a request to its handler and returns the response body.
func (r *Router) Dispatch(ctx *Context, req *Message) ([]byte, error) {
	svc := r.Service(req.Protocol)
	if svc == nil {
		return nil, &ErrUnimplemented{Protocol: req.Protocol, MethodID: req.MethodID}
	}
	h, ok := svc.Methods[req.MethodID]
	if !ok {
		return nil, &ErrUnimplemented{Protocol: req.Protocol, MethodID: req.MethodID}
	}
	return h(ctx, req)
}
