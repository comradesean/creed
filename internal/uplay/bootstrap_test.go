package uplay

import (
	"context"
	"encoding/json"
	"encoding/xml"
	"github.com/comradesean/acb-server/internal/store"
	"net/http"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"testing"
)

// bootstrapDoc is a reader for the reply, deliberately written against the
// element names rather than reusing the writer's types. A test that shares the
// producer's struct tags proves only that it is self-consistent, and these
// names are the whole point: the overlay matches them exactly and
// case-sensitively.
type bootstrapDoc struct {
	Balance string `xml:"AccountBalance"`
	Catalog []struct {
		Code   string `xml:"Code"`
		Images []struct {
			Code string `xml:"Code"`
			URL  string `xml:"Url"`
		} `xml:"ImagesLocalized>ImageLocalized"`
	} `xml:"UplayGames>Game"`
	Owned []struct {
		Code string `xml:"Code"`
	} `xml:"Games>Game"`
	Actions []struct {
		Code      string `xml:"Code"`
		GameCode  string `xml:"GameCode"`
		Platforms []struct {
			PlatformCode string `xml:"PlatformCode"`
			Completed    string `xml:"Completed"`
		} `xml:"Platforms>AchievementPlatform"`
	} `xml:"Actions>Achievement"`
	Rewards []struct {
		Code      string `xml:"Code"`
		GameCode  string `xml:"GameCode"`
		Platforms []struct {
			PlatformCode string `xml:"PlatformCode"`
			Purchased    string `xml:"Purchased"`
		} `xml:"Platforms>RewardPlatformDataContract"`
	} `xml:"Rewards>Reward"`
	History []struct {
		Code  string `xml:"Code"`
		Date  string `xml:"Date"`
		Type  string `xml:"Type"`
		Value string `xml:"Value"`
	} `xml:"History>UserHistory"`
	User struct {
		IsUplayUser string `xml:"IsUplayUser"`
		External    []struct {
			Type string `xml:"ExternalAccountType"`
		} `xml:"ExternalAccounts>ExternalAccount"`
	} `xml:"User"`
}

// fetchBootstrapAs fetches the bootstrap as an identified player. The plain
// fetchBootstrap is for the cases that have no store and so no identity to
// establish.
func fetchBootstrapAs(t *testing.T, svc *Service, db *store.Store, principal uint32) bootstrapDoc {
	t.Helper()
	return fetchBootstrapWith(t, mountAs(t, svc, db, principal))
}

func fetchBootstrap(t *testing.T, svc *Service) bootstrapDoc {
	t.Helper()
	return fetchBootstrapWith(t, mount(svc))
}

func fetchBootstrapWith(t *testing.T, mux http.Handler) bootstrapDoc {
	t.Helper()

	rec := do(t, mux, http.MethodGet,
		Prefix+CurrentUserID+"/PS3/ACB/en-US/", "")
	if rec.Code != http.StatusOK {
		// A non-200 is the worst possible answer: CallGlobalServiceCommand
		// never subscribes FAILED, so the overlay stops with nothing logged.
		t.Fatalf("status = %d, want 200", rec.Code)
	}
	if rec.Body.Len() == 0 {
		t.Fatal("empty body, which the overlay treats exactly like a failure")
	}

	var doc bootstrapDoc
	if err := xml.Unmarshal(rec.Body.Bytes(), &doc); err != nil {
		t.Fatalf("the reply is not well-formed XML: %v", err)
	}
	return doc
}

// The overlay builds every list by asking for the game it was configured with,
// and that code arrives in the request. If the document answers with the
// catalog's own game code instead, every list is empty and nothing says why.
func TestBootstrapUsesTheGameCodeFromTheRequest(t *testing.T) {
	svc := New(Config{Catalog: testCatalog()}, discardLogger())
	doc := fetchBootstrap(t, svc)

	if len(doc.Catalog) != 1 || doc.Catalog[0].Code != "ACB" {
		t.Fatalf("catalog games = %+v, want one with code ACB", doc.Catalog)
	}
	// Ownership is what switches the counters and lists on at all.
	if len(doc.Owned) != 1 || doc.Owned[0].Code != "ACB" {
		t.Errorf("owned games = %+v, want one with code ACB", doc.Owned)
	}
	for _, a := range doc.Actions {
		if a.GameCode != "ACB" {
			t.Errorf("action %s has game code %q, want ACB", a.Code, a.GameCode)
		}
	}
	for _, r := range doc.Rewards {
		if r.GameCode != "ACB" {
			t.Errorf("reward %s has game code %q, want ACB", r.Code, r.GameCode)
		}
	}
}

// The collections de-duplicate on Code, and an absent Code reads as undefined
// rather than empty, so every item in a list would share one identity and only
// the first would survive. This is the failure that looks like a working
// document.
func TestBootstrapNeverSendsAnItemWithoutACode(t *testing.T) {
	svc := New(Config{Catalog: testCatalog()}, discardLogger())
	doc := fetchBootstrap(t, svc)

	seen := map[string]bool{}
	for _, a := range doc.Actions {
		if a.Code == "" {
			t.Error("an action was sent with no code")
		}
		if seen["a:"+a.Code] {
			t.Errorf("duplicate action code %q collapses the list", a.Code)
		}
		seen["a:"+a.Code] = true
	}
	for _, r := range doc.Rewards {
		if r.Code == "" {
			t.Error("a reward was sent with no code")
		}
		if seen["r:"+r.Code] {
			t.Errorf("duplicate reward code %q collapses the list", r.Code)
		}
		seen["r:"+r.Code] = true
	}
	if len(doc.Actions) != 1 || len(doc.Rewards) != 2 {
		t.Errorf("sent %d actions and %d rewards, want the catalog's 1 and 2",
			len(doc.Actions), len(doc.Rewards))
	}
}

// Only the first platform child is ever read, and its PlatformCode is not
// compared against anything. Sending more than one is a way to be misread.
func TestBootstrapSendsExactlyOnePlatformPerItem(t *testing.T) {
	svc := New(Config{Catalog: testCatalog()}, discardLogger())
	doc := fetchBootstrap(t, svc)

	for _, a := range doc.Actions {
		if len(a.Platforms) != 1 {
			t.Fatalf("action %s carries %d platforms, want 1", a.Code, len(a.Platforms))
		}
		if a.Platforms[0].PlatformCode != "PS3" {
			t.Errorf("action %s names platform %q, want the requested PS3", a.Code, a.Platforms[0].PlatformCode)
		}
	}
	for _, r := range doc.Rewards {
		if len(r.Platforms) != 1 {
			t.Fatalf("reward %s carries %d platforms, want 1", r.Code, len(r.Platforms))
		}
	}
}

// Every flag is compared against the literal "true" and nothing else counts --
// not "True", not "1". Go writes bools that way, and this is what would catch
// somebody switching a field to a string.
func TestBootstrapWritesFlagsTheClientCanRead(t *testing.T) {
	svc := New(Config{Catalog: testCatalog()}, discardLogger())
	doc := fetchBootstrap(t, svc)

	flags := []string{doc.User.IsUplayUser}
	for _, a := range doc.Actions {
		flags = append(flags, a.Platforms[0].Completed)
	}
	for _, r := range doc.Rewards {
		flags = append(flags, r.Platforms[0].Purchased)
	}
	for _, f := range flags {
		if f != "true" && f != "false" {
			t.Errorf("flag %q is neither true nor false, so it reads as false", f)
		}
	}
	if doc.User.IsUplayUser != "true" {
		t.Error("IsUplayUser must be true or the overlay offers an enrolment flow with nowhere to go")
	}

	// On PS3 the display name comes from the console, and only when an
	// external account of this type is present.
	var psn bool
	for _, e := range doc.User.External {
		psn = psn || e.Type == "psn"
	}
	if !psn {
		t.Error("no psn external account, so the overlay shows no player name")
	}
}

// The balance is passed through Number(). Absent, it becomes NaN, which renders
// as "NaN" and compares false against every price, so nothing can be bought.
func TestBootstrapAlwaysSendsANumericBalance(t *testing.T) {
	svc := New(Config{Catalog: testCatalog()}, discardLogger())
	doc := fetchBootstrap(t, svc)

	if doc.Balance == "" {
		t.Fatal("no AccountBalance, which reads as NaN")
	}
	if _, err := strconv.ParseUint(doc.Balance, 10, 32); err != nil {
		t.Errorf("AccountBalance = %q, which does not survive Number(): %v", doc.Balance, err)
	}
}

// A player we cannot identify still gets a whole document. Answering with a
// status code instead would stop the overlay silently.
func TestBootstrapAnswersEvenWithNoPlayer(t *testing.T) {
	svc := New(Config{Catalog: testCatalog()}, discardLogger())
	doc := fetchBootstrap(t, svc)

	if len(doc.Actions) == 0 || len(doc.Rewards) == 0 {
		t.Error("an unidentified caller was sent an empty catalog")
	}
	if doc.Balance != "0" {
		t.Errorf("balance = %q, want 0 for a player we do not know", doc.Balance)
	}
}

// Progress reaches the document from the same tables the game reads over RMC.
func TestBootstrapReportsProgressAndHistory(t *testing.T) {
	db := testDB(t)
	ctx := context.Background()
	principal, account := testSignedIn(t, db)

	if _, err := db.UbiCompleteAction(ctx, account, "ACBACTION01", 20, 1700000000); err != nil {
		t.Fatalf("completing an action: %v", err)
	}
	if err := db.UbiPurchaseReward(ctx, account, "ACBREWARD02", "PS3", 20, 1700000100); err != nil {
		t.Fatalf("buying a reward: %v", err)
	}

	svc := New(Config{Catalog: testCatalog(), Store: db}, discardLogger())
	doc := fetchBootstrapAs(t, svc, db, principal)

	// Earned twenty for the action, spent twenty on the reward. A balance of
	// zero is the ledger netting out, which is the whole point of holding one:
	// the total is a consequence of the history rather than a number kept
	// beside it that could disagree.
	if doc.Balance != "0" {
		t.Errorf("balance = %q, want 0 -- twenty earned and twenty spent", doc.Balance)
	}
	for _, a := range doc.Actions {
		if a.Code == "ACBACTION01" && a.Platforms[0].Completed != "true" {
			t.Error("the completed action is not reported completed")
		}
	}
	for _, r := range doc.Rewards {
		if r.Code == "ACBREWARD02" && r.Platforms[0].Purchased != "true" {
			t.Error("the owned reward is not reported purchased")
		}
	}

	if len(doc.History) != 2 {
		t.Fatalf("history has %d entries, want the action and the reward", len(doc.History))
	}
	for _, h := range doc.History {
		// Both of the units page's filters drop anything spelled otherwise.
		if h.Type != "Reward" && h.Type != "Achievement" {
			t.Errorf("history type %q is neither of the two the page reads", h.Type)
		}
		// The page splits the date on "T" and then on "-", and shows whatever
		// falls out.
		day, _, found := strings.Cut(h.Date, "T")
		if !found || len(strings.Split(day, "-")) != 3 {
			t.Errorf("history date %q does not split into a date the page can show", h.Date)
		}
		// A purchase spends units; the sign is how the page tells the two
		// apart. A free reward is legitimately zero.
		v, err := strconv.Atoi(h.Value)
		if err != nil {
			t.Errorf("history value %q is not a number", h.Value)
		}
		if h.Type == "Reward" && v > 0 {
			t.Errorf("purchase of %s shows %d units, want a debit", h.Code, v)
		}
		if h.Type == "Achievement" && v < 0 {
			t.Errorf("completing %s shows %d units, want a credit", h.Code, v)
		}
	}
}

// Artwork is optional, but the kind beside it is not: those two words are
// compared literally, and case-sensitively everywhere but on a reward.
func TestBootstrapNamesImageKindsExactly(t *testing.T) {
	svc := New(Config{Catalog: testCatalog()}, discardLogger())
	doc := fetchBootstrap(t, svc)

	if len(doc.Catalog[0].Images) == 0 {
		t.Fatal("the game carries no artwork")
	}
	for _, img := range doc.Catalog[0].Images {
		if img.Code != "background" && img.Code != "packshot" {
			t.Errorf("image kind %q is not one the overlay recognises", img.Code)
		}
		// The overlay prepends dynContentBaseUrl to whatever it is given. An
		// absolute URL therefore comes back as a request for the content base
		// with a whole URL glued on the end, which misses the mirror and then
		// misses the CDN as well.
		if strings.Contains(img.URL, "://") {
			t.Errorf("image URL %q is absolute; the overlay would prepend the content base to it", img.URL)
		}
	}
}

// The help call leads with a verb, not a player, and the bootstrap call is
// matched by shape alone. Without a guard the two collide and the help request
// is answered with a bootstrap document describing a game called PS3.
func TestHelpSectionsIsNotMistakenForTheBootstrapCall(t *testing.T) {
	svc := New(Config{Catalog: testCatalog()}, discardLogger())

	rec := do(t, mount(svc), http.MethodGet,
		Prefix+"getHelpSections/ACB/PS3/en-US/?sectionDepthLevel=2&sectionId=0", "")
	if rec.Code != http.StatusOK {
		// Its error and timeout paths both dispatch nothing, so a non-200
		// stops the bootstrap one link short of the carousel.
		t.Fatalf("status = %d, want 200", rec.Code)
	}
	body := rec.Body.String()
	if strings.Contains(body, "AccountBalance") {
		t.Error("the help call was answered with a bootstrap document")
	}
	if rec.Body.Len() == 0 {
		t.Error("empty body, which the overlay treats as a failure")
	}
}

// The theme carries a download location; nothing else does.
//
// RewardTypeName is the switch and DownloadSpecifications is the payload, and
// the page needs both: "Downloadable" is what makes it draw a Download button
// instead of Back only, and the location is what the button hands to the native
// installer. A reward with the type and no location would draw the button and
// then route the press to the PlayStation Store, which cannot answer here.
func TestOnlyTheThemeCarriesADownload(t *testing.T) {
	doc := bootstrapRewards{Entries: []bootstrapReward{
		{Code: "ACBREWARD01", RewardTypeName: "Downloadable",
			Download: &bootstrapDownload{Spec: bootstrapDownloadSpec{
				Localisation: "ondisk://media/theme/acbtheme.p3t"}}},
		{Code: "ACBREWARD02", RewardTypeName: "Single Player"},
	}}

	out, err := xml.Marshal(doc)
	if err != nil {
		t.Fatalf("marshalling rewards: %v", err)
	}
	got := string(out)

	// The path the client walks, element for element.
	const want = "<DownloadSpecifications><RewardDownloadSpecification>" +
		"<Localisation>ondisk://media/theme/acbtheme.p3t</Localisation>" +
		"</RewardDownloadSpecification></DownloadSpecifications>"
	if !strings.Contains(got, want) {
		t.Errorf("the download location is not where the page looks for it\ngot: %s", got)
	}
	// The prefix is compared without folding case by the command that acts on
	// the press, so it has to be lower case.
	if strings.Contains(got, "OnDisk://") || strings.Contains(got, "ONDISK://") {
		t.Error("the ondisk:// prefix must be lower case or the press routes to the store")
	}
	if n := strings.Count(got, "<DownloadSpecifications>"); n != 1 {
		t.Errorf("%d rewards carry a download element, want exactly the one", n)
	}
}

// The shipped catalogue is what actually reaches the console, so it is asserted
// rather than assumed: the theme is the reward this applies to, and marking any
// other one Downloadable without a location would hang the purchase on a
// PlayStation Store call that never returns.
func TestTheShippedCatalogueMarksOnlyTheTheme(t *testing.T) {
	raw, err := os.ReadFile(filepath.Join("..", "..", "runtime", "assets", "uplay", "catalog.json"))
	if err != nil {
		t.Skipf("no catalogue to check: %v", err)
	}
	var cat struct {
		Rewards []struct {
			Code           string `json:"code"`
			RewardTypeName string `json:"rewardTypeName"`
			Download       string `json:"download"`
		} `json:"rewards"`
	}
	if err := json.Unmarshal(raw, &cat); err != nil {
		t.Fatalf("reading the catalogue: %v", err)
	}

	for _, r := range cat.Rewards {
		downloadable := strings.EqualFold(r.RewardTypeName, "Downloadable")
		if downloadable != (r.Download != "") {
			t.Errorf("%s: type %q with download %q -- the two must agree",
				r.Code, r.RewardTypeName, r.Download)
		}
		if r.Download != "" && !strings.HasPrefix(r.Download, "ondisk://") {
			t.Errorf("%s: download %q is not on the disc, so the press goes to the store",
				r.Code, r.Download)
		}
	}
}
