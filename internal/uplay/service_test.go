package uplay

import (
	"context"
	"encoding/xml"
	"fmt"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"strings"
	"testing"

	"github.com/comradesean/acb-server/internal/store"
)

// testCatalog is small enough to reason about and priced so that a wallet can
// afford one reward and not the other.
func testCatalog() *Catalog {
	return &Catalog{
		Rewards: []Reward{
			{Code: "ACBREWARD02", Name: "Cheap", TokenCost: 20, GameCode: "AC_BH", RewardTypeName: "Single Player"},
			{Code: "ACBREWARD03", Name: "Dear", TokenCost: 500, GameCode: "AC_BH", RewardTypeName: "Single Player"},
		},
		Actions: []Action{
			{Code: "ACBACTION01", Name: "First", Award: 20, GameCode: "AC_BH"},
		},
	}
}

func testDB(t *testing.T) *store.Store {
	t.Helper()
	db, err := store.Open(context.Background(), filepath.Join(t.TempDir(), "test.sqlite"))
	if err != nil {
		t.Fatalf("opening the store: %v", err)
	}
	t.Cleanup(func() { db.Close() })
	return db
}

// testAccount creates a player and returns their principal, so that the
// foreign keys on the Uplay tables have something to point at.
func testAccount(t *testing.T, db *store.Store) uint32 {
	t.Helper()
	a, err := db.AccountFor(context.Background(), "tester", 0)
	if err != nil {
		t.Fatalf("creating an account: %v", err)
	}
	return a.Principal
}

// testSignedIn creates a player, registers a Ubisoft account, and signs the one
// in to the other.
//
// Every test that touches units or rewards needs this now: progress belongs to
// the account rather than to the console, so a console that has not signed in
// owns nothing and can buy nothing. That is the real behaviour, not a fixture
// detail -- an unregistered console cannot reach the store at all.
func testSignedIn(t *testing.T, db *store.Store) (principal uint32, account int64) {
	t.Helper()
	ctx := context.Background()

	principal = testAccount(t, db)
	a, err := db.CreateUbiAccount(ctx, store.UbiAccount{
		Username: "tester", Email: "tester@example.invalid", Status: 2,
	}, 0)
	if err != nil {
		t.Fatalf("registering a Ubisoft account: %v", err)
	}
	if err := db.LinkUbiAccount(ctx, principal, a.ID, 0); err != nil {
		t.Fatalf("signing in: %v", err)
	}
	return principal, a.ID
}

func mount(svc *Service) *http.ServeMux {
	mux := http.NewServeMux()
	svc.Mount(mux)
	return mux
}

func do(t *testing.T, mux *http.ServeMux, method, target string, body string) *httptest.ResponseRecorder {
	t.Helper()
	var r *http.Request
	if body == "" {
		r = httptest.NewRequest(method, target, nil)
	} else {
		r = httptest.NewRequest(method, target, strings.NewReader(body))
	}
	rec := httptest.NewRecorder()
	mux.ServeHTTP(rec, r)
	return rec
}

// guid is the account identifier UbiAccountManagement hands the client, which
// is what arrives in the {userId} segment. It must stay in step with
// services.accountGUID.
func guid(pid uint32) string {
	return fmt.Sprintf("%08x-0000-4000-8000-%012x", pid, uint64(pid))
}

// discardLogger keeps the test output readable. The handlers log every request.
func discardLogger() *slog.Logger {
	return slog.New(slog.NewTextHandler(io.Discard, nil))
}

// A reward list and a user request differ only in the segments after the user
// identifier. If ServeMux resolved "{userId}/" first, every other route would
// be shadowed and the overlay would receive a profile in place of everything
// it asked for.
func TestRoutePrecedence(t *testing.T) {
	// principal() now only accepts an explicit identifier that matches who
	// this server believes the current player is, so a couple of these
	// routes need a real current player behind the store rather than an
	// arbitrary GUID nobody is signed in as.
	db := testDB(t)
	pid := testAccount(t, db)
	svc := New(Config{Catalog: testCatalog(), Store: db}, discardLogger())
	mux := mount(svc)
	id := guid(pid)

	cases := []struct {
		target string
		root   string
	}{
		{Prefix + id + "/", "User"},
		{Prefix + id + "/Rewards/en-US/", "ArrayOfReward"},
		{Prefix + id + "/Rewards/Purchased/en-US/", "ArrayOfReward"},
		{Prefix + id + "/Rewards/Count/", "int"},
		{Prefix + id + "/Actions/en-US/", "ArrayOfAchievement"},
		{Prefix + id + "/Actions/Completed/Count/", "int"},
		{Prefix + id + "/Accounts/Balance/", "decimal"},
		{Prefix + id + "/WelcomeUser/en-US/", "ArrayOfWelcomeMessage"},
	}
	for _, c := range cases {
		rec := do(t, mux, http.MethodGet, c.target, "")
		if rec.Code != http.StatusOK {
			t.Errorf("%s: status = %d, want 200", c.target, rec.Code)
			continue
		}
		if got := rootElement(t, rec.Body.Bytes()); got != c.root {
			t.Errorf("%s: root element = %q, want %q", c.target, got, c.root)
		}
	}
}

func rootElement(t *testing.T, body []byte) string {
	t.Helper()
	dec := xml.NewDecoder(strings.NewReader(string(body)))
	for {
		tok, err := dec.Token()
		if err == io.EOF {
			return ""
		}
		if err != nil {
			t.Fatalf("parsing the response: %v", err)
		}
		if start, ok := tok.(xml.StartElement); ok {
			return start.Name.Local
		}
	}
}

// The game reads three things and no more: the platform code, the purchased
// flag beside it, and the reward's own code. If any of those element names
// drifts, the overlay renders a store the game cannot honour.
func TestRewardXMLCarriesTheFieldsTheClientReads(t *testing.T) {
	svc := New(Config{Catalog: testCatalog()}, discardLogger())
	rec := do(t, mount(svc), http.MethodGet, Prefix+guid(0x10000)+"/Rewards/en-US/", "")

	var parsed struct {
		XMLName xml.Name
		Rewards []struct {
			Code      string `xml:"Code"`
			Platforms struct {
				Entries []struct {
					PlatformCode string `xml:"PlatformCode"`
					Purchased    bool   `xml:"Purchased"`
				} `xml:"RewardPlatformDataContract"`
			} `xml:"Platforms"`
		} `xml:"Reward"`
	}
	if err := xml.Unmarshal(rec.Body.Bytes(), &parsed); err != nil {
		t.Fatalf("parsing the reward list: %v", err)
	}

	if parsed.XMLName.Space != contractNS {
		t.Errorf("namespace = %q, want %q", parsed.XMLName.Space, contractNS)
	}
	if len(parsed.Rewards) != 2 {
		t.Fatalf("rewards = %d, want 2", len(parsed.Rewards))
	}
	first := parsed.Rewards[0]
	if first.Code != "ACBREWARD02" {
		t.Errorf("code = %q, want ACBREWARD02", first.Code)
	}
	if len(first.Platforms.Entries) != 1 {
		t.Fatalf("platform entries = %d, want 1", len(first.Platforms.Entries))
	}
	if got := first.Platforms.Entries[0].PlatformCode; got != PlatformPS3 {
		t.Errorf("platform code = %q, want %q -- the game skips any entry that does not match", got, PlatformPS3)
	}
	if first.Platforms.Entries[0].Purchased {
		t.Error("a reward nobody bought is marked purchased")
	}
}

// A purchase the player cannot afford must leave the wallet alone. Debiting
// and then failing to record ownership would take the units and give nothing.
func TestBuyingBeyondTheBalanceChangesNothing(t *testing.T) {
	db := testDB(t)
	principal, account := testSignedIn(t, db)
	ctx := context.Background()
	if err := db.UbiSetBalance(ctx, account, 100, 0); err != nil {
		t.Fatal(err)
	}

	svc := New(Config{Catalog: testCatalog(), Store: db}, discardLogger())
	rec := do(t, mount(svc), http.MethodPost,
		Prefix+guid(principal)+"/Rewards/PS3", "<rewardCode>ACBREWARD03</rewardCode>")

	if rec.Code != http.StatusPaymentRequired {
		t.Errorf("status = %d, want %d", rec.Code, http.StatusPaymentRequired)
	}
	tokens, err := db.UbiBalance(ctx, account)
	if err != nil {
		t.Fatal(err)
	}
	if tokens != 100 {
		t.Errorf("balance = %d, want 100 -- a refused purchase spent units", tokens)
	}
	owned, err := db.UbiOwnedRewards(ctx, account)
	if err != nil {
		t.Fatal(err)
	}
	if len(owned) != 0 {
		t.Errorf("owned = %d, want 0 -- a refused purchase granted the reward", len(owned))
	}
}

// The whole point of the feature: what the overlay sells over HTTP is what the
// game reads back over RMC.
func TestBuyingDebitsAndGrants(t *testing.T) {
	db := testDB(t)
	principal, account := testSignedIn(t, db)
	ctx := context.Background()
	if err := db.UbiSetBalance(ctx, account, 100, 0); err != nil {
		t.Fatal(err)
	}

	svc := New(Config{Catalog: testCatalog(), Store: db}, discardLogger())
	mux := mount(svc)
	rec := do(t, mux, http.MethodPost,
		Prefix+guid(principal)+"/Rewards/PS3", "<rewardCode>ACBREWARD02</rewardCode>")
	if rec.Code != http.StatusOK {
		t.Fatalf("status = %d, want 200 (body %q)", rec.Code, rec.Body.String())
	}

	tokens, err := db.UbiBalance(ctx, account)
	if err != nil {
		t.Fatal(err)
	}
	if tokens != 80 {
		t.Errorf("balance = %d, want 80", tokens)
	}

	owned, err := db.UbiOwnedRewards(ctx, account)
	if err != nil {
		t.Fatal(err)
	}
	if len(owned) != 1 || owned[0].Code != "ACBREWARD02" || owned[0].PlatformCode != PlatformPS3 {
		t.Fatalf("owned = %+v, want one ACBREWARD02 on PS3", owned)
	}

	// And the overlay now reports it as purchased.
	rec = do(t, mux, http.MethodGet, Prefix+guid(principal)+"/Rewards/Purchased/en-US/", "")
	if !strings.Contains(rec.Body.String(), "ACBREWARD02") {
		t.Error("the purchased list does not contain the reward just bought")
	}
}

// Buying the same thing twice must not charge twice. The overlay re-sends a
// purchase it did not see acknowledged.
func TestBuyingTwiceChargesOnce(t *testing.T) {
	db := testDB(t)
	principal, account := testSignedIn(t, db)
	ctx := context.Background()
	if err := db.UbiSetBalance(ctx, account, 100, 0); err != nil {
		t.Fatal(err)
	}

	svc := New(Config{Catalog: testCatalog(), Store: db}, discardLogger())
	mux := mount(svc)
	for range 2 {
		if rec := do(t, mux, http.MethodPost, Prefix+guid(principal)+"/Rewards/PS3",
			"<rewardCode>ACBREWARD02</rewardCode>"); rec.Code != http.StatusOK {
			t.Fatalf("status = %d, want 200", rec.Code)
		}
	}

	tokens, err := db.UbiBalance(ctx, account)
	if err != nil {
		t.Fatal(err)
	}
	if tokens != 80 {
		t.Errorf("balance = %d, want 80 -- the second purchase charged again", tokens)
	}
}

// Completing an action pays out once. The client has no record of what the
// server knows and re-sends completions freely.
func TestCompletingAnActionCreditsOnce(t *testing.T) {
	db := testDB(t)
	principal, account := testSignedIn(t, db)
	ctx := context.Background()

	svc := New(Config{Catalog: testCatalog(), Store: db}, discardLogger())
	mux := mount(svc)
	target := Prefix + guid(principal) + "/Actions/PS3/en-US"
	for range 3 {
		if rec := do(t, mux, http.MethodPost, target,
			"<achievementCode>ACBACTION01</achievementCode>"); rec.Code != http.StatusOK {
			t.Fatalf("status = %d, want 200", rec.Code)
		}
	}

	tokens, err := db.UbiBalance(ctx, account)
	if err != nil {
		t.Fatal(err)
	}
	if tokens != 20 {
		t.Errorf("balance = %d, want 20 -- the award paid out more than once", tokens)
	}
}

// The overlay is refused a player it cannot name, rather than being served
// somebody else's rewards.
func TestUnknownUserIdentifierIsRefused(t *testing.T) {
	svc := New(Config{Catalog: testCatalog()}, discardLogger())
	rec := do(t, mount(svc), http.MethodGet, Prefix+"not-an-identifier/", "")
	if rec.Code != http.StatusBadRequest {
		t.Errorf("status = %d, want %d", rec.Code, http.StatusBadRequest)
	}
}

// The identifier in the path is not a credential: it must agree with who
// this server independently believes is the current player, or the request
// is refused rather than acted on. Without this, one console could spend or
// read another's balance by naming their principal -- principals are
// sequential and start at 0x10000, so this is enumerable, not guessed.
func TestPlayerCannotActAsAnotherPrincipal(t *testing.T) {
	db := testDB(t)
	ctx := context.Background()

	// Timestamps deliberately differ and are passed explicitly, rather than
	// via the testAccount helper (which hardcodes 0 for both): "current" is
	// resolved by last_seen, so ties there would make which account wins
	// arbitrary instead of proving self is the one this server names.
	victim, err := db.AccountFor(ctx, "victim", 0)
	if err != nil {
		t.Fatalf("creating the victim's account: %v", err)
	}
	self, err := db.AccountFor(ctx, "self", 1)
	if err != nil {
		t.Fatalf("creating self's account: %v", err)
	}
	if self.Principal == victim.Principal {
		t.Fatalf("test setup: self (%d) and victim (%d) must differ", self.Principal, victim.Principal)
	}

	svc := New(Config{Catalog: testCatalog(), Store: db}, discardLogger())
	svc.cfg.Catalog.Rewards = append(svc.cfg.Catalog.Rewards, Reward{Code: "ACBREWARD07", TokenCost: 0})
	mux := mount(svc)

	// self is the most recently touched account, so it is who "current"
	// resolves to; a request naming the victim's principal explicitly must
	// still be refused, not silently redirected to self or honoured as the
	// victim.
	rec := do(t, mux, http.MethodGet, Prefix+guid(victim.Principal)+"/Accounts/Balance/", "")
	if rec.Code != http.StatusBadRequest {
		t.Errorf("reading the victim's balance: status = %d, want %d", rec.Code, http.StatusBadRequest)
	}

	rec = do(t, mux, http.MethodPost,
		Prefix+guid(victim.Principal)+"/Rewards/PS3", "<rewardCode>ACBREWARD07</rewardCode>")
	if rec.Code != http.StatusBadRequest {
		t.Errorf("buying for the victim: status = %d, want %d", rec.Code, http.StatusBadRequest)
	}
}

// A player nobody is signed in as is refused at the identity check in
// principal(), before a handler naming them ever runs -- so this is refused
// earlier and by a different mechanism than it used to be, but the outcome
// this test cares about (nobody's foreign-key boundary gets exercised on
// behalf of a stranger) still holds, and more strongly: this now refuses
// every route for that identifier, not just the ones that write.
func TestBuyingForAnUnknownPlayerIsRefused(t *testing.T) {
	db := testDB(t)
	svc := New(Config{Catalog: testCatalog(), Store: db}, discardLogger())

	// ACBREWARD07 is free, so nothing stops this before the write.
	svc.cfg.Catalog.Rewards = append(svc.cfg.Catalog.Rewards, Reward{Code: "ACBREWARD07", TokenCost: 0})

	rec := do(t, mount(svc), http.MethodPost,
		Prefix+guid(0x99999)+"/Rewards/PS3", "<rewardCode>ACBREWARD07</rewardCode>")
	if rec.Code != http.StatusBadRequest {
		t.Errorf("status = %d, want %d", rec.Code, http.StatusBadRequest)
	}
}

// The signed-in flag is what separates a player with a Uplay account from one
// the overlay sends to an enrolment flow that has nowhere to go here.
func TestUserIsReportedAsAUplayUser(t *testing.T) {
	db := testDB(t)
	pid := testAccount(t, db)
	svc := New(Config{Catalog: testCatalog(), Store: db}, discardLogger())
	rec := do(t, mount(svc), http.MethodGet, Prefix+guid(pid)+"/", "")

	var parsed struct {
		IsUplayUser bool   `xml:"IsUplayUser"`
		UserName    string `xml:"UserName"`
	}
	if err := xml.Unmarshal(rec.Body.Bytes(), &parsed); err != nil {
		t.Fatalf("parsing the user: %v", err)
	}
	if !parsed.IsUplayUser {
		t.Error("IsUplayUser is false; the overlay will not consider the player signed in")
	}
	if parsed.UserName == "" {
		t.Error("the user has no name")
	}
}

// The probe marker exists to prove the overlay read our config and built its
// URL from it. The service has to answer on the marked path as well as the
// plain one, or arming the probe would break the very calls it is watching for.
func TestProbeMarkedPathIsServed(t *testing.T) {
	svc := New(Config{Catalog: testCatalog(), Probe: "uplay-probe"}, discardLogger())
	mux := mount(svc)
	id := guid(0x10000)

	for _, target := range []string{
		Prefix + id + "/Rewards/en-US/",
		"/uplay-probe" + Prefix + id + "/Rewards/en-US/",
	} {
		rec := do(t, mux, http.MethodGet, target, "")
		if rec.Code != http.StatusOK {
			t.Errorf("%s: status = %d, want 200", target, rec.Code)
			continue
		}
		if got := rootElement(t, rec.Body.Bytes()); got != "ArrayOfReward" {
			t.Errorf("%s: root = %q, want ArrayOfReward", target, got)
		}
	}
}

// With no probe configured only the plain path exists, so the marked one must
// not be silently accepted.
func TestUnprobedServiceIgnoresTheMarker(t *testing.T) {
	svc := New(Config{Catalog: testCatalog()}, discardLogger())
	rec := do(t, mount(svc), http.MethodGet,
		"/uplay-probe"+Prefix+guid(0x10000)+"/Rewards/en-US/", "")
	if rec.Code == http.StatusOK {
		t.Error("the marked path answered without a probe configured")
	}
}

// A service call whose base URL was empty resolves relative to wherever the
// movie loaded, which is the content tree. Recognising it is the difference
// between a diagnosis and a confusing 404.
func TestServiceCallOnTheContentPathIsRecognised(t *testing.T) {
	for _, rel := range []string{
		"Packages/1.0.1/XML/00010000-0000-4000-8000-000000010000/PS3/",
		"Packages/1.0.1/XML/UplayUserId/PS3/",
	} {
		if !looksLikeServiceCall(rel) {
			t.Errorf("looksLikeServiceCall(%q) = false, want true", rel)
		}
	}
	for _, rel := range []string{
		"Packages/1.0.1/Main.pkg",
		"Games/ACB/rewards/reward1.jpg",
	} {
		if looksLikeServiceCall(rel) {
			t.Errorf("looksLikeServiceCall(%q) = true, want false", rel)
		}
	}
}

// The quote page submits here, and answering only GET is what made every
// submission 404 with an empty body -- which the overlay renders as LspError,
// "The Uplay server is not available at this time".
func TestQuoteSubmissionIsAccepted(t *testing.T) {
	db := testDB(t)
	principal, account := testSignedIn(t, db)
	ctx := context.Background()

	svc := New(Config{Catalog: testCatalog(), Store: db}, discardLogger())
	rec := do(t, mount(svc), http.MethodPost, Prefix+guid(principal)+"/Profile",
		`<ArrayOfUserProfileData><UserProfileData><Field>Quote</Field><Value>Nothing is true</Value></UserProfileData></ArrayOfUserProfileData>`)

	if rec.Code != http.StatusOK {
		t.Fatalf("status = %d, want 200", rec.Code)
	}
	// A bare scalar reading "0" is how this client spells failure, so a success
	// must not answer with one.
	if strings.Contains(rec.Body.String(), ">0<") {
		t.Errorf("replied %q, which the page reads as a refusal", rec.Body.String())
	}

	profile, err := db.UbiProfile(ctx, account)
	if err != nil {
		t.Fatal(err)
	}
	if profile["quote"] != "Nothing is true" {
		t.Errorf("stored quote = %q, want the one that was submitted", profile["quote"])
	}
}

// A refusal needs a non-200 status and a non-empty body carrying the validation
// fault number. An empty body falls off the end of the client's fault table
// without a log or an alert, which is how a rejection becomes a page that
// simply does nothing.
func TestARefusedEditSaysWhy(t *testing.T) {
	db := testDB(t)
	principal, _ := testSignedIn(t, db)

	svc := New(Config{Catalog: testCatalog(), Store: db}, discardLogger())
	rec := do(t, mount(svc), http.MethodPost, Prefix+guid(principal)+"/Profile",
		`<ArrayOfUserProfileData><UserProfileData><Field>Quote</Field><Value>`+
			strings.Repeat("x", 26)+`</Value></UserProfileData></ArrayOfUserProfileData>`)

	if rec.Code == http.StatusOK {
		t.Errorf("status = 200, want a failure status")
	}
	body := rec.Body.String()
	if body == "" {
		t.Fatal("empty body, which the client reads as nothing at all")
	}
	if !strings.Contains(body, "<FaultNum>26</FaultNum>") {
		t.Errorf("body = %q, want the validation fault number", body)
	}
	// The client splits the description on the colon and drops one character,
	// so exactly one space has to follow it.
	if !strings.Contains(body, ": ") {
		t.Errorf("body = %q, want a colon and one space before the token", body)
	}
}

// A password change over the profile page is a real credential change, so it
// has to be hashed rather than stored as it arrived.
func TestAPasswordChangeIsHashed(t *testing.T) {
	db := testDB(t)
	principal, account := testSignedIn(t, db)
	ctx := context.Background()

	svc := New(Config{Catalog: testCatalog(), Store: db}, discardLogger())
	rec := do(t, mount(svc), http.MethodPost, Prefix+guid(principal)+"/UserInfos",
		`<ArrayOfKeyValuePair><KeyValuePair><Key>Password</Key><Value>hunter2a</Value></KeyValuePair></ArrayOfKeyValuePair>`)
	if rec.Code != http.StatusOK {
		t.Fatalf("status = %d, want 200", rec.Code)
	}

	stored, found, err := db.UbiAccountForPrincipal(ctx, principal)
	if err != nil || !found {
		t.Fatalf("reading the account back: found=%v err=%v", found, err)
	}
	if stored.Password == "hunter2a" {
		t.Fatal("the password was stored as it arrived")
	}
	if !strings.HasPrefix(stored.Password, "$argon2id$") {
		t.Errorf("stored password = %q, want an argon2id record", stored.Password)
	}
	_ = account
}

// Every history row must carry a non-empty Code, and the reason is not the
// obvious one.
//
// The list builds each row's drill-in address as "/units/" + Code, and the
// detail page looks the row back up by that string. An empty <Code> element
// does not read as "": XMLSA.getValue returns nothing when the element has no
// text node, so the value is undefined, the address becomes "/units/undefined",
// the lookup misses and the detail page renders four fields off a failed
// lookup. That is the "undefined, undefined, undefined" a granted row used to
// show -- one missing code, not three missing fields.
//
// Grants are the case that had none: an action or a reward brings a catalogue
// code with it, and a grant has nothing to borrow.
func TestEveryHistoryRowCarriesACode(t *testing.T) {
	db := testDB(t)
	principal, account := testSignedIn(t, db)
	ctx := context.Background()

	// Two grants, because two sharing a code would both open the first one.
	if err := db.UbiCredit(ctx, account, 10, "registration bonus", 100); err != nil {
		t.Fatal(err)
	}
	if err := db.UbiCredit(ctx, account, 5, "a second grant", 200); err != nil {
		t.Fatal(err)
	}

	svc := New(Config{Catalog: testCatalog(), Store: db}, discardLogger())
	entries := svc.history(ctx, principal, "AC_BH").Entries
	if len(entries) != 2 {
		t.Fatalf("got %d history rows, want 2", len(entries))
	}

	seen := map[string]bool{}
	for i, e := range entries {
		if e.Code == "" {
			t.Errorf("row %d has no Code; its detail page would be unreachable", i)
		}
		if seen[e.Code] {
			t.Errorf("row %d repeats the code %q; both rows would open the first", i, e.Code)
		}
		seen[e.Code] = true

		// Not "Achievement" or "Reward": those send the detail page looking in a
		// catalogue this code is not in, and a miss there yields the *last*
		// entry of that collection rather than nothing, so the row would be
		// illustrated with an unrelated item's picture.
		if e.Type == "Achievement" || e.Type == "Reward" {
			t.Errorf("row %d is typed %q, which claims a catalogue entry it does not have", i, e.Type)
		}
		if e.Name == "" || e.GameName == "" {
			t.Errorf("row %d = %+v, want a name and a game name to display", i, e)
		}
	}
}

// The history endpoint answers with the ledger, not with nothing.
//
// BuyRewardCommand.parseHistoryData clears the client's history collection and
// repopulates it from this response, so an empty answer blanked the unit history
// for the rest of the session after any purchase.
func TestTheHistoryEndpointAnswersWithTheLedger(t *testing.T) {
	db := testDB(t)
	principal, account := testSignedIn(t, db)
	if err := db.UbiCredit(context.Background(), account, 10, "registration bonus", 100); err != nil {
		t.Fatal(err)
	}

	svc := New(Config{Catalog: testCatalog(), Store: db}, discardLogger())
	rec := do(t, mount(svc), http.MethodGet, Prefix+guid(principal)+"/History", "")

	if rec.Code != http.StatusOK {
		t.Fatalf("status = %d, want 200", rec.Code)
	}
	if !strings.Contains(rec.Body.String(), "<UserHistory>") {
		t.Errorf("the history came back empty; a purchase would blank the page:\n%s", rec.Body.String())
	}
}

// A sign-in is a deliberate act and a login is not, which is why a sign-in used
// to decide who the overlay is looking at outright. That is right about the two
// acts and wrong about time: on a setup with more than one console, a sign-in
// from days ago outranked the machine playing right now, and the overlay showed
// the other player's balance and none of this one's completed actions.
func TestCurrentPlayerPrefersTheMoreRecentSignal(t *testing.T) {
	ctx := context.Background()

	for _, tc := range []struct {
		name string
		// staleSignIn signs mgnomad2 in first, then has comradesean play.
		staleSignIn bool
		want        string
	}{
		{"a stale sign-in loses to later play", true, "comradesean"},
		{"the signed-in player wins when nothing newer happened", false, "mgnomad2"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			db, err := store.Open(ctx, filepath.Join(t.TempDir(), "test.sqlite"))
			if err != nil {
				t.Fatal(err)
			}
			defer db.Close()

			seen, later := int64(1000), int64(2000)
			them, err := db.AccountFor(ctx, "mgnomad2", seen)
			if err != nil {
				t.Fatal(err)
			}
			us, err := db.AccountFor(ctx, "comradesean", seen)
			if err != nil {
				t.Fatal(err)
			}

			// mgnomad2 is the one who signed in, always.
			acct, err := db.CreateUbiAccount(ctx, store.UbiAccount{
				Username: "them", Email: "them@example.com", Password: "x",
			}, seen)
			if err != nil {
				t.Fatal(err)
			}
			if err := db.LinkUbiAccount(ctx, them.Principal, acct.ID, seen); err != nil {
				t.Fatal(err)
			}

			// Then, only in the stale case, comradesean plays afterwards.
			if tc.staleSignIn {
				if _, err := db.AccountFor(ctx, "comradesean", later); err != nil {
					t.Fatal(err)
				}
			}
			_ = us

			svc := New(Config{Catalog: testCatalog(), Store: db}, discardLogger())
			principal, found, err := svc.currentPrincipal(ctx)
			if err != nil {
				t.Fatal(err)
			}
			if !found {
				t.Fatal("no current player")
			}

			account, _, err := db.AccountByPrincipal(ctx, principal)
			if err != nil {
				t.Fatal(err)
			}
			if account.OnlineID != tc.want {
				t.Errorf("current player is %q, want %q", account.OnlineID, tc.want)
			}
		})
	}
}
