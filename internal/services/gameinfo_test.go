package services

import (
	"encoding/hex"
	"testing"

	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

// capturedGetFileList is the request body the retail game sent, asking for the
// settings blob matching its build.
const capturedGetFileList = "00000000" + "32000000" +
	"2500" + "67616d6573657474696e67735f4335303034395f4435303034315f53363135352e637862" + "00"

func TestGetFileListFromCapturedTraffic(t *testing.T) {
	body, err := hex.DecodeString(capturedGetFileList)
	if err != nil {
		t.Fatal(err)
	}

	router := rmc.NewRouter()
	router.Register(NewGameInfo(nil).Service())

	out, err := router.Dispatch(&rmc.Context{}, &rmc.Message{
		Protocol:  rmc.ProtoGameInfo,
		MethodID:  MethodGameInfoGetFileListOnGameStorage,
		IsRequest: true,
		CallID:    25,
		Body:      body,
	})
	if err != nil {
		t.Fatalf("Dispatch: %v", err)
	}

	r := qtypes.NewReader(out)
	n, err := r.ListLen()
	if err != nil {
		t.Fatalf("reading list length: %v", err)
	}
	if n != 1 {
		t.Fatalf("returned %d files, want 1", n)
	}

	// The client asked for a specific build's settings and must get that name
	// back; anything else and it keeps asking.
	name, err := r.String()
	if err != nil {
		t.Fatalf("reading file name: %v", err)
	}
	if want := "gamesettings_C50049_D50041_S6155.cxb"; name != want {
		t.Errorf("name = %q, want %q", name, want)
	}
	if _, err := r.U32(); err != nil {
		t.Errorf("reading size: %v", err)
	}
	if r.Remaining() != 0 {
		t.Errorf("%d unread bytes at the end of the response", r.Remaining())
	}
}

// listedSize dispatches the captured request against a GameInfo and returns the
// size it advertises for the item.
func listedSize(t *testing.T, g *GameInfo) uint32 {
	t.Helper()

	body, err := hex.DecodeString(capturedGetFileList)
	if err != nil {
		t.Fatal(err)
	}
	router := rmc.NewRouter()
	router.Register(g.Service())

	out, err := router.Dispatch(&rmc.Context{}, &rmc.Message{
		Protocol:  rmc.ProtoGameInfo,
		MethodID:  MethodGameInfoGetFileListOnGameStorage,
		IsRequest: true,
		CallID:    25,
		Body:      body,
	})
	if err != nil {
		t.Fatalf("Dispatch: %v", err)
	}

	r := qtypes.NewReader(out)
	if _, err := r.ListLen(); err != nil {
		t.Fatal(err)
	}
	if _, err := r.String(); err != nil {
		t.Fatal(err)
	}
	size, err := r.U32()
	if err != nil {
		t.Fatal(err)
	}
	return size
}

// The listing is a promise about the bytes GetItem is about to hand over, so
// the size has to be the store's, never a number chosen here.
func TestListedSizeComesFromTheStore(t *testing.T) {
	g := NewGameInfo(func(string) (uint32, bool) { return 37896, true })
	if got := listedSize(t, g); got != 37896 {
		t.Errorf("advertised %d, want the store's 37896", got)
	}
}

// An item the store does not know is advertised as zero, because zero is what
// the client is about to receive: GetItem answers an uncatalogued settings
// archive with an error and anything else with an empty buffer. This used to
// advertise 58484 -- a real-looking length for a file that does not exist,
// which moves the failure to the next call and disguises it as a truncated
// download.
func TestUnknownItemIsAdvertisedAsZero(t *testing.T) {
	for _, tc := range []struct {
		name  string
		sizes func(string) (uint32, bool)
	}{
		{"no store wired", nil},
		{"store does not have it", func(string) (uint32, bool) { return 0, false }},
	} {
		t.Run(tc.name, func(t *testing.T) {
			if got := listedSize(t, NewGameInfo(tc.sizes)); got != 0 {
				t.Errorf("advertised %d bytes for an item that will not be served, want 0", got)
			}
		})
	}
}
