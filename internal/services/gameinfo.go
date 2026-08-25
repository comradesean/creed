package services

import (
	"fmt"

	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

// GameInfo method IDs.
const MethodGameInfoGetFileListOnGameStorage = 5

// An item the store does not know is advertised as zero bytes, because zero is
// what the client is about to be given.
//
// This used to advertise 58484 -- the size of the PC 1.05 reference archive,
// and of what a recorded session of the retail service listed. That was a lie
// in both of the cases that reach it. PersistentStore.GetItem answers an
// uncatalogued settings archive with an error, so the client receives nothing
// at all; any other unknown name it answers with an empty buffer, so the client
// receives exactly zero bytes. Advertising a plausible five-figure length for
// either one promises a file that does not exist and moves the failure to the
// next call, where it reads as a truncated download rather than a missing item.
//
// The listing must agree with what the store will actually serve. Zero agrees.

// GameFile is an entry in the game storage listing.
type GameFile struct {
	Name string
	Size uint32
}

// GameInfo implements protocol 0x71.
//
// The client uses it to look up the settings blob for its build. Assassin's
// Creed Brotherhood on PS3 asks for a name of the form
// gamesettings_C<n>_D<n>_S<n>.cxb, where the numbers identify the content, data
// and settings revisions the client was built against.
type GameInfo struct {
	// Sizes reports the size of a stored item, and whether it exists. The
	// listing must agree with what the store will actually serve: reporting a
	// size we then fail to deliver is a difference the client could notice, and
	// would be an awkward way to fail an experiment.
	Sizes func(name string) (uint32, bool)

	// Files overrides Sizes for particular names, for testing.
	Files map[string]uint32
}

// NewGameInfo builds the service, sizing entries from a store.
func NewGameInfo(sizes func(string) (uint32, bool)) *GameInfo {
	return &GameInfo{Sizes: sizes, Files: map[string]uint32{}}
}

// sizeOf reports the size to advertise for an item.
func (g *GameInfo) sizeOf(name string) (uint32, bool) {
	if size, ok := g.Files[name]; ok {
		return size, true
	}
	if g.Sizes != nil {
		if size, ok := g.Sizes(name); ok {
			return size, true
		}
	}
	return 0, false
}

// Service returns the RMC registration.
func (g *GameInfo) Service() *rmc.Service {
	return &rmc.Service{
		Protocol: rmc.ProtoGameInfo,
		Methods: map[uint32]rmc.MethodHandler{
			MethodGameInfoGetFileListOnGameStorage: g.getFileList,
		},
		Names: map[uint32]string{
			// Only method 5 is answered; the rest are named so an unexpected
			// call identifies itself. None has been observed.
			1:                                      "SetSessionMember",
			2:                                      "RemoveSessionMember",
			3:                                      "GetSessionMembersCount",
			4:                                      "GetParticipantsFromParameter",
			MethodGameInfoGetFileListOnGameStorage: "GetFileListOnGameStorage",
		},
	}
}

// getFileList handles
// GetFileListOnGameStorage(uint32 minElements, uint32 maxElements, string name).
func (g *GameInfo) getFileList(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	r := qtypes.NewReader(req.Body)

	minElements, err := r.U32()
	if err != nil {
		return nil, fmt.Errorf("reading minimum element count: %w", err)
	}
	maxElements, err := r.U32()
	if err != nil {
		return nil, fmt.Errorf("reading maximum element count: %w", err)
	}
	name, err := r.String()
	if err != nil {
		return nil, fmt.Errorf("reading file name: %w", err)
	}

	size, known := g.sizeOf(name)

	if !known {
		// The listing is a promise: the client asks for these bytes next, over
		// PersistentStore.GetItem, and that runs off the same loader this size
		// came from. So a fallback here is not a smaller answer -- it is an
		// advertisement for a file this server has already established it
		// cannot produce, and the failure lands one call later where it is
		// harder to read. Say so now.
		ctx.Logger().Warn("game storage lookup found nothing to advertise",
			"peer", ctx.Peer, "name", name, "advertised", size,
			"why", "the settings store does not have this item",
			"note", "listed as zero bytes because that is what GetItem will deliver -- "+
				"an uncatalogued settings archive fails outright, anything else returns an empty buffer")
	}

	ctx.Logger().Info("game storage lookup",
		"peer", ctx.Peer, "name", name,
		"min", minElements, "max", maxElements,
		"known", known, "size", size)

	files := []GameFile{{Name: name, Size: size}}
	if maxElements > 0 && uint32(len(files)) > maxElements {
		files = files[:maxElements]
	}

	w := qtypes.NewWriter()
	w.ListLen(len(files))
	for _, f := range files {
		w.String(f.Name)
		w.U32(f.Size)
	}
	return w.Bytes(), nil
}
