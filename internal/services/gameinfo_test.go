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
