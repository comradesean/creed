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
	"time"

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

// mountAs serves the service with every request already carrying a session for
// one player, which is what an overlay configured by this server does.
//
// Identity is mandatory on this surface -- there is no fallback -- so a test
// about what happens *after* a player is known has to establish one first.
func mountAs(t *testing.T, svc *Service, db *store.Store, principal uint32) http.Handler {
	t.Helper()

	token, err := db.MintUplaySession(context.Background(), principal, time.Now().Unix())
	if err != nil {
		t.Fatalf("minting a session: %v", err)
	}
	inner := mount(svc)
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		r.URL.Path = SessionPrefix + token + r.URL.Path
		inner.ServeHTTP(w, r)
	})
}

func mount(svc *Service) *http.ServeMux {
	mux := http.NewServeMux()
	svc.Mount(mux)
	return mux
}

func do(t *testing.T, mux http.Handler, method, target string, body string) *httptest.ResponseRecorder {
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
	mux := mountAs(t, svc, db, pid)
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
	rec := do(t, mountAs(t, svc, db, principal), http.MethodPost,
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
	mux := mountAs(t, svc, db, principal)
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
	mux := mountAs(t, svc, db, principal)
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
	mux := mountAs(t, svc, db, principal)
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
	rec := do(t, mountAs(t, svc, db, pid), http.MethodGet, Prefix+guid(pid)+"/", "")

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
	rec := do(t, mountAs(t, svc, db, principal), http.MethodPost, Prefix+guid(principal)+"/Profile",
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

	svc := New(Config{Catalog: testCatalog(), Store: db, AllowCredentialEdits: true}, discardLogger())
	rec := do(t, mountAs(t, svc, db, principal), http.MethodPost, Prefix+guid(principal)+"/UserInfos",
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
	rec := do(t, mountAs(t, svc, db, principal), http.MethodGet, Prefix+guid(principal)+"/History", "")

	if rec.Code != http.StatusOK {
		t.Fatalf("status = %d, want 200", rec.Code)
	}
	if !strings.Contains(rec.Body.String(), "<UserHistory>") {
		t.Errorf("the history came back empty; a purchase would blank the page:\n%s", rec.Body.String())
	}
}

// The whole point of the token: two players on one server, and neither can be
// served the other's account. This is the regression that started it.
func TestSessionsKeepTwoPlayersApart(t *testing.T) {
	ctx := context.Background()

	db, err := store.Open(ctx, filepath.Join(t.TempDir(), "test.sqlite"))
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()

	us, err := db.AccountFor(ctx, "comradesean", 10)
	if err != nil {
		t.Fatal(err)
	}
	them, err := db.AccountFor(ctx, "mgnomad2", 10)
	if err != nil {
		t.Fatal(err)
	}

	now := time.Now().Unix()
	ourToken, err := db.MintUplaySession(ctx, us.Principal, now)
	if err != nil {
		t.Fatal(err)
	}
	theirToken, err := db.MintUplaySession(ctx, them.Principal, now)
	if err != nil {
		t.Fatal(err)
	}
	if ourToken == theirToken {
		t.Fatal("two players were minted the same token")
	}

	svc := New(Config{Catalog: testCatalog(), Store: db}, discardLogger())

	for _, tc := range []struct {
		name  string
		token string
		want  uint32
	}{
		{"our token names us", ourToken, us.Principal},
		{"their token names them", theirToken, them.Principal},
	} {
		t.Run(tc.name, func(t *testing.T) {
			r := requestWithSession(sessionRequest(), tc.token)
			got, ok, _ := svc.principalFrom(r)
			if !ok {
				t.Fatal("a valid session resolved to nobody")
			}
			if got != tc.want {
				t.Errorf("session resolved to %d, want %d", got, tc.want)
			}
		})
	}
}

// No token, an unknown token and an expired token all mean the same thing:
// this request names nobody. There is no fallback, deliberately -- every rule
// that guessed was removed for serving one player another player's account.
func TestRequestsWithoutAUsableSessionAreRefused(t *testing.T) {
	ctx := context.Background()

	db, err := store.Open(ctx, filepath.Join(t.TempDir(), "test.sqlite"))
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()

	// A single player on the server -- the case the old fallback answered for.
	if _, err := db.AccountFor(ctx, "comradesean", 10); err != nil {
		t.Fatal(err)
	}
	svc := New(Config{Catalog: testCatalog(), Store: db}, discardLogger())

	for _, tc := range []struct{ name, token string }{
		{"no token at all", ""},
		{"a token nobody minted", "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"},
		{"a malformed token", "../../etc/passwd"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			r := sessionRequest()
			if tc.token != "" {
				r = requestWithSession(r, tc.token)
			}
			if _, ok, _ := svc.principalFrom(r); ok {
				t.Error("a request with no usable session was given a player")
			}
		})
	}
}

// Minting again drops the previous token, so a copy taken from a log or the
// wire dies with the overlay launch it was made for.
func TestMintingReplacesTheEarlierSession(t *testing.T) {
	ctx := context.Background()

	db, err := store.Open(ctx, filepath.Join(t.TempDir(), "test.sqlite"))
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()

	us, err := db.AccountFor(ctx, "comradesean", 10)
	if err != nil {
		t.Fatal(err)
	}
	now := time.Now().Unix()
	old, err := db.MintUplaySession(ctx, us.Principal, now)
	if err != nil {
		t.Fatal(err)
	}
	if _, err = db.MintUplaySession(ctx, us.Principal, now); err != nil {
		t.Fatal(err)
	}

	if _, ok, err := db.UplaySessionPrincipal(ctx, old, now); err != nil {
		t.Fatal(err)
	} else if ok {
		t.Error("the previous token still resolves after a new one was minted")
	}
}

// A token in a log file is a live credential in a file that gets pasted into
// bug reports, and this surface answers to whoever holds one.
func TestSessionTokensAreRedactedFromURIs(t *testing.T) {
	const token = "abcdefghijklmnopqrstuvwxyz012345"

	uri := "/uplay-probe" + SessionPrefix + token + "/UplayServices/REST/XML/UplayUserId/Profile"
	got := RedactSession(uri)

	if strings.Contains(got, token) {
		t.Errorf("the token survived redaction: %s", got)
	}
	if !strings.Contains(got, "Profile") {
		t.Errorf("redaction ate the rest of the path: %s", got)
	}
}

func sessionRequest() *http.Request {
	r := httptest.NewRequest(http.MethodGet, "/UplayUserId/Profile", nil)
	r.SetPathValue("userId", CurrentUserID)
	return r
}

// Identity on this surface is a bearer token in a URL, and the overlay has no
// current-password field to re-authenticate against. Reading a balance or
// spending units is bounded damage; taking the password is account takeover,
// so it is refused unless an operator has deliberately allowed it.
func TestCredentialEditsAreRefusedByDefault(t *testing.T) {
	db := testDB(t)
	principal, account := testSignedIn(t, db)

	before, _, err := db.UbiAccountForPrincipal(context.Background(), principal)
	if err != nil {
		t.Fatal(err)
	}

	svc := New(Config{Catalog: testCatalog(), Store: db}, discardLogger())
	rec := do(t, mountAs(t, svc, db, principal), http.MethodPost,
		Prefix+guid(principal)+"/UserInfos",
		`<ArrayOfKeyValuePair><KeyValuePair><Key>Password</Key><Value>a-new-password</Value></KeyValuePair></ArrayOfKeyValuePair>`)

	if rec.Code == http.StatusOK {
		t.Errorf("status = 200; a password change was accepted with credential edits off")
	}

	after, _, err := db.UbiAccountForPrincipal(context.Background(), principal)
	if err != nil {
		t.Fatal(err)
	}
	if after.Password != before.Password {
		t.Error("the stored password changed despite the edit being refused")
	}
	_ = account
}

// The e-mail is what an account is recovered through, so it is a credential in
// everything but name and is gated the same way.
func TestEmailChangesAreRefusedByDefault(t *testing.T) {
	db := testDB(t)
	principal, _ := testSignedIn(t, db)

	before, _, err := db.UbiAccountForPrincipal(context.Background(), principal)
	if err != nil {
		t.Fatal(err)
	}

	svc := New(Config{Catalog: testCatalog(), Store: db}, discardLogger())
	do(t, mountAs(t, svc, db, principal), http.MethodPost,
		Prefix+guid(principal)+"/UserInfos",
		`<ArrayOfKeyValuePair><KeyValuePair><Key>Email</Key><Value>attacker@example.invalid</Value></KeyValuePair></ArrayOfKeyValuePair>`)

	after, _, err := db.UbiAccountForPrincipal(context.Background(), principal)
	if err != nil {
		t.Fatal(err)
	}
	if after.Email != before.Email {
		t.Errorf("e-mail changed to %q despite credential edits being off", after.Email)
	}
}

// A cookie is the better carrier -- it stays out of the request path, and so
// out of every log line that records a URI. It is preferred when both arrive.
func TestTheSessionCookieIsPreferredOverThePath(t *testing.T) {
	ctx := context.Background()
	db := testDB(t)

	// Two distinct players: testAccount always uses the same name, and one
	// live token per player means minting twice for one would drop the first.
	ours, err := db.AccountFor(ctx, "cookie-player", 0)
	if err != nil {
		t.Fatal(err)
	}
	theirs, err := db.AccountFor(ctx, "path-player", 0)
	if err != nil {
		t.Fatal(err)
	}
	us, them := ours.Principal, theirs.Principal

	now := time.Now().Unix()
	ourCookie, err := db.MintUplaySession(ctx, us, now)
	if err != nil {
		t.Fatal(err)
	}
	theirPath, err := db.MintUplaySession(ctx, them, now)
	if err != nil {
		t.Fatal(err)
	}

	svc := New(Config{Catalog: testCatalog(), Store: db}, discardLogger())

	// The path names one player and the cookie another. The cookie decides.
	r := httptest.NewRequest(http.MethodGet, "/UplayUserId/Profile", nil)
	r.SetPathValue("userId", CurrentUserID)
	r = requestWithSession(r, theirPath)
	r.AddCookie(&http.Cookie{Name: SessionCookie, Value: ourCookie})

	got, ok, how := svc.principalFrom(r)
	if !ok {
		t.Fatal("a request carrying a cookie resolved to nobody")
	}
	if got != us {
		t.Errorf("resolved to %d, want the cookie's player %d", got, us)
	}
	if !strings.Contains(how, "cookie") {
		t.Errorf("resolved by %q, want the cookie named", how)
	}
}

// The cookie alone is enough: no path segment involved.
func TestASessionCookieAloneIdentifiesThePlayer(t *testing.T) {
	ctx := context.Background()
	db := testDB(t)
	principal := testAccount(t, db)

	token, err := db.MintUplaySession(ctx, principal, time.Now().Unix())
	if err != nil {
		t.Fatal(err)
	}

	svc := New(Config{Catalog: testCatalog(), Store: db}, discardLogger())
	r := httptest.NewRequest(http.MethodGet, "/UplayUserId/Profile", nil)
	r.SetPathValue("userId", CurrentUserID)
	r.AddCookie(&http.Cookie{Name: SessionCookie, Value: token})

	got, ok, _ := svc.principalFrom(r)
	if !ok || got != principal {
		t.Errorf("cookie resolved to %d (ok=%v), want %d", got, ok, principal)
	}
}

// A cookie that is not a token must not be treated as one.
func TestAMalformedSessionCookieIsIgnored(t *testing.T) {
	db := testDB(t)
	testAccount(t, db)

	svc := New(Config{Catalog: testCatalog(), Store: db}, discardLogger())
	r := httptest.NewRequest(http.MethodGet, "/UplayUserId/Profile", nil)
	r.SetPathValue("userId", CurrentUserID)
	r.AddCookie(&http.Cookie{Name: SessionCookie, Value: "../../etc/passwd"})

	if _, ok, _ := svc.principalFrom(r); ok {
		t.Error("a malformed cookie was accepted as a session")
	}
}
