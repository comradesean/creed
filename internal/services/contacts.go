package services

import (
	"fmt"

	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

// ContactsExtensions method IDs.
const MethodContactsRetrieveGameSessionFromContact = 3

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

// Service returns the RMC registration.
func (c *ContactsExtensions) Service() *rmc.Service {
	return &rmc.Service{
		Protocol: rmc.ProtoContactsExtensions,
		Methods: map[uint32]rmc.MethodHandler{
			MethodContactsRetrieveGameSessionFromContact: c.retrieveGameSessionFromContact,
		},
		Names: map[uint32]string{
			// Only method 3 is answered. The two PS3-specific lookups above it
			// are named so an unexpected call says what it is; neither has been
			// observed.
			1: "RetrieveContactSessionPS3",
			2: "RetrieveContactsSessionListPS3",
			MethodContactsRetrieveGameSessionFromContact: "RetrieveGameSessionFromContact",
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
		// The name is what the client matches on. It walks its own contact
		// array and strcmps each entry's name (0x154ef10, against the buffer
		// 0xbb4ca8 returns at contact+0xb0); an entry we name that it does not
		// hold is simply never found, so this must be the account name it knows
		// the contact by and not a display name.
		w.String(f.name)

		// The contact's principal identifier, stored straight onto the contact
		// object at +0xa8 (0x139f6a4). That store is on the fall-through path
		// before the gate below, so it happens whether or not a session
		// follows: this is how the client learns a friend's PID at all, which
		// is what it later addresses invites and joins to.
		w.U32(f.session.PID)

		// "A session follows; import it." The consumer reads it at 0x139f698 as
		// the byte at +0xc of the element and branches on it two instructions
		// later; zero jumps to 0x139f620, the list-advance, skipping the whole
		// session-import block and leaving the contact marked as not playing.
		// It is not is-friend, is-online or is-invitable, all of which this was
		// guessed to be at various points.
		//
		// We only report contacts who are in a session, so this is always true.
		// Should that change, note that the session must still be written even
		// when this is false -- the deserialiser runs unconditionally, and
		// omitting it desynchronises the rest of the list.
		w.Bool(true)

		// Decoded into the element at +0x0d, copied around by the container,
		// and never inspected. The only instruction in the binary that touches
		// that offset as a field is the copy inside push_back at 0x1b0eb14.
		// The byte must be present; its value is not read, so what it was meant
		// to mean is unrecoverable from this build.
		w.Bool(true)

		// The session itself, as a search result.
		w.U32(f.session.TypeID)
		w.U32(f.session.SessionID)
		w.U32(f.session.HostPID)
		w.ListLen(len(f.session.URLs))
		for _, u := range f.session.URLs {
			w.String(u)
		}
		// The client turns this description into a session object with the same
		// routine a search result goes through, and that routine requires all
		// four slot counts. Whatever supplied this summary may not know that.
		attrs := WithRequiredSlotAttributes(f.session.Attributes)
		w.ListLen(len(attrs))
		for _, a := range attrs {
			w.U32(a.ID)
			w.U32(a.Value)
		}
	}
	return w.Bytes(), nil
}
