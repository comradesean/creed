package services

import (
	"fmt"

	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

// GameInfo method IDs.
const MethodGetFileListOnGameStorage = 5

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
	// Files is the storage contents. A file that is not present here is still
	// reported back to the client, because refusing the lookup stops the lobby
	// from coming up and the client does not appear to check what it gets.
	Files map[string]uint32
}

// NewGameInfo builds the service with empty storage.
func NewGameInfo() *GameInfo { return &GameInfo{Files: map[string]uint32{}} }

// Service returns the RMC registration.
func (g *GameInfo) Service() *rmc.Service {
	return &rmc.Service{
		Protocol: rmc.ProtoGameInfo,
		Methods: map[uint32]rmc.MethodHandler{
			MethodGetFileListOnGameStorage: g.getFileList,
		},
		Names: map[uint32]string{
			MethodGetFileListOnGameStorage: "GetFileListOnGameStorage",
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

	size, known := g.Files[name]
	if !known {
		size = defaultGameFileSize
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
