package main

import (
	"context"
	"encoding/xml"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"testing"
	"time"

	"github.com/comradesean/acb-server/internal/qtypes"
	playerstore "github.com/comradesean/acb-server/internal/store"
	"github.com/comradesean/acb-server/internal/ubiid"
	"github.com/comradesean/acb-server/internal/uplay"
)

// One player, described by the two protocols that describe players, has to
// come out the same on both.
//
// They did not. The profile lived in ubi_profile as name/value rows, which the
// RMC side had no way to read, so its ACCOUNT structure carried an empty first
// name, an empty last name and whatever date registration happened to send,
// while the overlay's REST document showed what the player had actually
// entered. Both now read the one account row -- this is the test that says so,
// and it goes through the real wiring rather than a copy of it.
func TestBothProtocolsDescribeOnePlayerTheSameWay(t *testing.T) {
	ctx := context.Background()
	db, err := playerstore.Open(ctx, filepath.Join(t.TempDir(), "test.sqlite"))
	if err != nil {
		t.Fatalf("opening the store: %v", err)
	}
	defer db.Close()

	player, err := db.AccountFor(ctx, "playerseven", 1)
	if err != nil {
		t.Fatal(err)
	}
	account, err := db.CreateUbiAccount(ctx, playerstore.UbiAccount{
		Username: "playerseven", Email: "1@example.com", Password: "hash", Status: 2,
	}, 100)
	if err != nil {
		t.Fatal(err)
	}
	if err := db.LinkUbiAccount(ctx, player.Principal, account.ID, 100); err != nil {
		t.Fatal(err)
	}
	// What the player entered on the overlay's edit page.
	if _, err := db.UpdateUbiProfile(ctx, account.ID, map[string]string{
		"firstname":   "Sean",
		"lastname":    "Streight",
		"dateofbirth": "01-01-1980",
	}, 200); err != nil {
		t.Fatal(err)
	}

	// The RMC side, through the hook cmd/acbserver actually wires.
	rmcSide, err := registeredAccount(db)(ctx, player.Principal)
	if err != nil || rmcSide == nil {
		t.Fatalf("the RMC side reported nobody: %v", err)
	}

	// The REST side, through the handler the overlay actually calls.
	svc := uplay.New(uplay.Config{Store: db}, slog.New(slog.NewTextHandler(io.Discard, nil)))
	mux := http.NewServeMux()
	svc.Mount(mux)
	token, err := db.MintUplaySession(ctx, player.Principal, time.Now().Unix())
	if err != nil {
		t.Fatal(err)
	}
	rec := httptest.NewRecorder()
	mux.ServeHTTP(rec, httptest.NewRequest(http.MethodGet,
		uplay.SessionPrefix+token+uplay.Prefix+ubiid.Format(player.Principal)+"/", nil))
	if rec.Code != http.StatusOK {
		t.Fatalf("the user document answered %d", rec.Code)
	}
	var restSide struct {
		FirstName string `xml:"FirstName"`
		LastName  string `xml:"LastName"`
		BirthDate string `xml:"BirthDate"`
	}
	if err := xml.Unmarshal(rec.Body.Bytes(), &restSide); err != nil {
		t.Fatalf("reading the user document: %v", err)
	}

	if rmcSide.FirstName != restSide.FirstName || rmcSide.LastName != restSide.LastName {
		t.Errorf("names differ: RMC %q %q, REST %q %q",
			rmcSide.FirstName, rmcSide.LastName, restSide.FirstName, restSide.LastName)
	}
	if restSide.FirstName != "Sean" || restSide.LastName != "Streight" {
		t.Errorf("REST reported %q %q, want what the player entered", restSide.FirstName, restSide.LastName)
	}
	// The same date in the two forms the two protocols carry: packed on RMC,
	// yyyy-mm-ddT00:00:00 on REST.
	if got := qtypes.UnpackDateTime(rmcSide.DateOfBirth).Format("2006-01-02T15:04:05"); got != restSide.BirthDate {
		t.Errorf("dates differ: RMC %s, REST %s", got, restSide.BirthDate)
	}
	if restSide.BirthDate != "1980-01-01T00:00:00" {
		t.Errorf("REST date = %q, want the one the player entered", restSide.BirthDate)
	}
}
