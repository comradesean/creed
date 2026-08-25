package services

import (
	"fmt"

	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

// GameInfo method IDs.
const MethodGameInfoGetFileListOnGameStorage = 5

// defaultGameFileSize is the size reported for a stored file.
//
// The value is taken from a recorded session of the retail service. Whether the
// client treats it as a byte count or as an opaque identifier is not known, and
// it has not so far needed to match anything we actually serve.
const defaultGameFileSize = 58484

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
	return defaultGameFileSize, false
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
