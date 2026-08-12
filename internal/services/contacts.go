package services

import (
	"fmt"

	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

// ContactsExtensions method IDs.
const MethodRetrieveGameSessionFromContact = 3

// ContactsExtensions implements protocol 0x72.
//
// The lobby uses it to show which of a player's contacts are in a game, so it
// can offer to join them. Friends are not stored yet, so nobody is ever in one.
type ContactsExtensions struct {
	// Sessions resolves a player name to the session they are in, if any. When
	// nil, nobody is reported as playing.
	Sessions func(name string) (GameSessionSummary, bool)
}

// GameSessionSummary is what a contact's session looks like to the lobby.
type GameSessionSummary struct {
	PID uint32

	// TypeID and SessionID identify the session itself.
	TypeID    uint32
	SessionID uint32

	// HostPID is who to contact to join.
	HostPID uint32

	// URLs are the host's addresses, and Attributes describe the session.
	URLs       []string
	Attributes []SessionAttribute
}

// SessionAttribute is one property of a session, such as its map or game mode.
type SessionAttribute struct {
	ID    uint32
	Value uint32
}

// Service returns the RMC registration.
func (c *ContactsExtensions) Service() *rmc.Service {
	return &rmc.Service{
		Protocol: rmc.ProtoContactsExtensions,
		Methods: map[uint32]rmc.MethodHandler{
			MethodRetrieveGameSessionFromContact: c.retrieveGameSessionFromContact,
		},
		Names: map[uint32]string{
			MethodRetrieveGameSessionFromContact: "RetrieveGameSessionFromContact",
		},
	}
}

// retrieveGameSessionFromContact handles
// RetrieveGameSessionFromContact(u32 sessionType, qlist<string> names).
//
// Only contacts who are actually in a session appear in the reply, so a reply
// shorter than the request is expected rather than an error.
func (c *ContactsExtensions) retrieveGameSessionFromContact(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	r := qtypes.NewReader(req.Body)

	sessionType, err := r.U32()
	if err != nil {
		return nil, fmt.Errorf("reading session type: %w", err)
	}

	count, err := r.ListLen()
	if err != nil {
		return nil, fmt.Errorf("reading contact count: %w", err)
	}
	if count < 0 || count > 256 {
		return nil, fmt.Errorf("implausible contact count %d", count)
	}

	names := make([]string, 0, count)
	for i := 0; i < count; i++ {
		name, err := r.String()
		if err != nil {
			return nil, fmt.Errorf("reading contact %d: %w", i, err)
		}
		names = append(names, name)
	}

	type found struct {
		name    string
		session GameSessionSummary
	}
	var playing []found
	if c.Sessions != nil {
		for _, name := range names {
			if s, ok := c.Sessions(name); ok {
				playing = append(playing, found{name, s})
			}
		}
	}

	ctx.Logger().Info("contacts' sessions requested",
		"peer", ctx.Peer, "sessionType", sessionType,
		"contacts", len(names), "playing", len(playing))

	w := qtypes.NewWriter()
	w.ListLen(len(playing))
	for _, f := range playing {
		w.String(f.name)
		w.U32(f.session.PID)
		w.Bool(true)
		w.Bool(true)

		// The session itself, as a search result.
		w.U32(f.session.TypeID)
		w.U32(f.session.SessionID)
		w.U32(f.session.HostPID)
		w.ListLen(len(f.session.URLs))
		for _, u := range f.session.URLs {
			w.String(u)
		}
		w.ListLen(len(f.session.Attributes))
		for _, a := range f.session.Attributes {
			w.U32(a.ID)
			w.U32(a.Value)
		}
	}
	return w.Bytes(), nil
}
