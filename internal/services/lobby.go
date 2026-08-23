package services

import (
	"fmt"

	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

// The services the client calls while bringing up the multiplayer lobby. They
// are grouped here because each is small and none carries state worth its own
// file yet.
//
// Where a call returns a collection and we have nothing to report, the answer
// is an empty list rather than an error. Refusing a lobby call stops the client
// dead, whereas an empty friends list is a situation the game is built to
// handle.

// Localization method IDs.
const MethodSetLocaleCode = 2

// Messaging method IDs.
const (
	MethodGetMessagesHeaders = 3
	MethodRetrieveMessages   = 5
)

// Friends method IDs.
const (
	MethodGetDetailedList  = 12
	MethodGetRelationships = 13
)

// Localization implements protocol 0x27.
type Localization struct{}

// Service returns the RMC registration.
func (l *Localization) Service() *rmc.Service {
	return &rmc.Service{
		Protocol: rmc.ProtoLocalization,
		Methods: map[uint32]rmc.MethodHandler{
			MethodSetLocaleCode: l.setLocaleCode,
		},
		Names: map[uint32]string{
			MethodSetLocaleCode: "SetLocaleCode",
		},
	}
}

// setLocaleCode handles SetLocaleCode(string locale) and returns nothing.
//
// The locale selects which language the server should use for text it sends
// back, such as privilege descriptions and news.
func (l *Localization) setLocaleCode(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	locale, err := qtypes.NewReader(req.Body).String()
	if err != nil {
		return nil, fmt.Errorf("reading locale: %w", err)
	}
	ctx.Logger().Info("locale set", "peer", ctx.Peer, "locale", locale)
	return nil, nil
}

// Messaging implements protocol 0x17.
type Messaging struct{}

// Service returns the RMC registration.
func (m *Messaging) Service() *rmc.Service {
	return &rmc.Service{
		Protocol: rmc.ProtoMessaging,
		Methods: map[uint32]rmc.MethodHandler{
			MethodGetMessagesHeaders: emptyList("message headers"),
			MethodRetrieveMessages:   emptyList("messages"),
		},
		Names: map[uint32]string{
			MethodGetMessagesHeaders: "GetMessagesHeaders",
			MethodRetrieveMessages:   "RetrieveMessages",
		},
	}
}

// Friends implements protocol 0x14.
//
// Friend lists are not yet stored, so every player appears to have none. The
// calls still have to be answered, because the lobby will not open otherwise.
type Friends struct{}

// Service returns the RMC registration.
func (f *Friends) Service() *rmc.Service {
	return &rmc.Service{
		Protocol: rmc.ProtoFriends,
		Methods: map[uint32]rmc.MethodHandler{
			MethodGetDetailedList:  emptyList("friends"),
			MethodGetRelationships: emptyList("relationships"),
		},
		Names: map[uint32]string{
			MethodGetDetailedList:  "GetDetailedList",
			MethodGetRelationships: "GetRelationships",
		},
	}
}

// emptyList answers with a collection of no elements.
func emptyList(what string) rmc.MethodHandler {
	return func(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
		ctx.Logger().Info("returning an empty collection", "peer", ctx.Peer, "of", what)
		return qtypes.NewWriter().ListLen(0).Bytes(), nil
	}
}
