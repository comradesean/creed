# uplay_menu.xml

> Paths under `internal` and `cmd` are those of the Go server. Once it is removed, they are in
> the tag `go-final`.

The menu document of the Go server, from invented rows only. `tests/web/test_overlay_api.py` builds the same rows
and compares. It was made with this test, put into `internal/uplay` for one run and removed again:

```
MENU_FIXTURE=<path of uplay_menu.xml> go test ./internal/uplay -run TestWriteMenuFixture
```

```go
package uplay

import (
	"context"
	"net/http"
	"os"
	"testing"

	"MODULE/internal/store" // MODULE is the name in the first line of go.mod
)

func TestWriteMenuFixture(t *testing.T) {
	ctx := context.Background()
	db := testDB(t)
	check := func(err error) {
		t.Helper()
		if err != nil {
			t.Fatal(err)
		}
	}
	player, err := db.AccountFor(ctx, "testplayer1", 0)
	check(err)
	account, err := db.CreateUbiAccount(ctx, store.UbiAccount{
		Username: "testplayer1", Email: "player1@example.com", Status: 2,
		CountryCode: "ca", Language: "en", OptIn: true,
		FirstName: "Zoé", LastName: "O'Test & <Co>", Quote: "Nothing is \"true\"", Timezone: "0",
	}, 0)
	check(err)
	check(db.LinkUbiAccount(ctx, player.Principal, account.ID, 0))

	catalog := &Catalog{
		Rewards: []Reward{
			{Code: "ACBREWARD01", Name: "Invented Theme", Description: "Look at it.", TokenCost: 10,
				RewardTypeName: "Downloadable", GameCode: "AC_BH", Download: "ondisk://media/invented.p3t",
				Image: "Games/ACB/rewards/one.jpg"},
			{Code: "ACBREWARD02", Name: "Robes & <Hoods>", Description: "Wear them.", TokenCost: 20,
				RewardTypeName: "Single Player", GameCode: "AC_BH"},
		},
		Actions: []Action{
			{Code: "1", Name: "Déjà Vu", Description: "Do it again.", Award: 30, GameCode: "AC_BH",
				Image: "Games/ACB/actions/one.jpg"},
			{Code: "2", Name: "Not Yet", Description: "Do it once.", Award: 40, GameCode: "AC_BH"},
		},
	}
	check(db.UbiCredit(ctx, account.ID, 10, "registration bonus", 1700000000))
	for i, code := range []string{"1", "gone"} {
		_, err := db.UbiCompleteAction(ctx, account.ID, code, 30, int64(1700000001+i))
		check(err)
	}
	check(db.UbiPurchaseReward(ctx, account.ID, "ACBREWARD02", "PS3", 20, 1700000003))

	svc := New(Config{Catalog: catalog, Store: db}, discardLogger())
	rec := do(t, mountAs(t, svc, db, player.Principal), http.MethodGet,
		Prefix+CurrentUserID+"/PS3/ACB/en-US/", "")
	if rec.Code != http.StatusOK {
		t.Fatalf("status %d", rec.Code)
	}
	check(os.WriteFile(os.Getenv("MENU_FIXTURE"), rec.Body.Bytes(), 0o644))
}
```
