package services

import (
	"bytes"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/comradesean/acb-server/internal/qtypes"
)

var testNow = time.Date(2026, 8, 24, 12, 0, 0, 0, time.UTC)

func parse(t *testing.T, body string) ([]NewsItem, []string) {
	t.Helper()
	items, problems, err := ParseNewsFile([]byte(body), testNow)
	if err != nil {
		t.Fatalf("parsing: %v", err)
	}
	return items, problems
}

// The fields an operator leaves out are the ones most likely to be left out, so
// what fills them in is worth pinning: a body defaults to the title and a link
// to the standing text, because neither may reach the client empty.
func TestOmittedFieldsAreFilledInRatherThanLeftEmpty(t *testing.T) {
	items, problems := parse(t, `{"version":1,"items":[{"title":"Servers are up"}]}`)
	if len(problems) != 0 {
		t.Fatalf("problems = %v, want none", problems)
	}
	if len(items) != 1 {
		t.Fatalf("items = %d, want 1", len(items))
	}
	if items[0].Body != "Servers are up" {
		t.Errorf("body = %q, want it to fall back to the title", items[0].Body)
	}
	if items[0].Link != newsLink {
		t.Errorf("link = %q, want the standing text", items[0].Link)
	}
	if !items[0].Date.IsZero() {
		t.Errorf("date = %v, want the zero value so it is backdated at send time", items[0].Date)
	}
}

// An empty title is the one thing that must never reach the client, and a hand
// edited file is exactly where one comes from.
func TestAnItemWithoutATitleIsRefusedAndTheRestSurvive(t *testing.T) {
	items, problems := parse(t,
		`{"version":1,"items":[{"title":"  "},{"title":"Real item"}]}`)
	if len(items) != 1 || items[0].Title != "Real item" {
		t.Fatalf("items = %+v, want only the real one", items)
	}
	if len(problems) != 1 || !strings.Contains(problems[0], "title is empty") {
		t.Errorf("problems = %v, want one naming the empty title", problems)
	}
}

// A future date makes the console hide the item, which looks exactly like a
// broken feed. Refusing it turns a silent nothing into a log line.
func TestAFutureDateIsRefused(t *testing.T) {
	items, problems := parse(t,
		`{"version":1,"items":[{"title":"Tomorrow","date":"2026-08-25"}]}`)
	if len(items) != 0 {
		t.Errorf("items = %+v, want none", items)
	}
	if len(problems) != 1 || !strings.Contains(problems[0], "future") {
		t.Errorf("problems = %v, want one naming the future date", problems)
	}
}

func TestDatesAreReadInEveryDocumentedFormat(t *testing.T) {
	for _, written := range []string{"2026-08-23", "2026-08-23 14:30", "2026-08-23T14:30:00Z"} {
		items, problems := parse(t,
			`{"version":1,"items":[{"title":"Dated","date":"`+written+`"}]}`)
		if len(items) != 1 {
			t.Errorf("date %q: items = %d, problems = %v", written, len(items), problems)
			continue
		}
		if got := items[0].Date.Format("2006-01-02"); got != "2026-08-23" {
			t.Errorf("date %q parsed to %s", written, got)
		}
	}
}

// A version this server does not read is refused outright rather than
// misinterpreted, which is the whole reason the field exists.
func TestAnUnknownVersionIsRefused(t *testing.T) {
	if _, _, err := ParseNewsFile([]byte(`{"version":2,"items":[]}`), testNow); err == nil {
		t.Fatal("a version 2 file was accepted")
	}
}

// The reply has to fit one packet: a fragmented reply that never completes is a
// known way to hang this client on a loading screen. Items are dropped from the
// end so that the operator's ordering -- the order every screen reads them in --
// survives the trim.
func TestItemsAreTrimmedFromTheEndToFitOnePacket(t *testing.T) {
	long := strings.Repeat("x", 400)
	items := []NewsItem{
		{Title: "first", Body: long, Link: newsLink},
		{Title: "second", Body: long, Link: newsLink},
		{Title: "third", Body: long, Link: newsLink},
	}
	fitted, dropped := fitNewsItems(items)
	if len(fitted) == 0 || fitted[0].Title != "first" {
		t.Fatalf("fitted = %+v, want the first item kept", fitted)
	}
	if dropped != len(items)-len(fitted) {
		t.Errorf("dropped = %d with %d fitted of %d", dropped, len(fitted), len(items))
	}
	total := newsReplyOverhead
	for _, item := range fitted {
		total += item.wireCost()
	}
	if total > 963 {
		t.Errorf("the kept items need %d bytes, over the %d a packet holds", total, 963)
	}
}

// An item too long to ever send is refused at load, where somebody is watching,
// rather than silently trimmed away on every request.
func TestAnItemTooLongToSendIsRefused(t *testing.T) {
	_, problems := parse(t,
		`{"version":1,"items":[{"title":"`+strings.Repeat("x", 1200)+`"}]}`)
	if len(problems) != 1 || !strings.Contains(problems[0], "could never be sent") {
		t.Errorf("problems = %v, want one saying it cannot be sent", problems)
	}
}

// The point of the file: edit it and the running server serves the change.
func TestEditingTheFileRepublishesWithoutARestart(t *testing.T) {
	path := filepath.Join(t.TempDir(), "news.json")
	write := func(title string) {
		if err := os.WriteFile(path, []byte(`{"version":1,"items":[{"title":"`+title+`"}]}`), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	write("Before")

	file := &NewsFile{Path: path}
	if items, _ := file.Items(); len(items) != 1 || items[0].Title != "Before" {
		t.Fatalf("items = %+v, want the original title", items)
	}

	// Size differs here, but mtime is what carries a same-length edit, and
	// filesystem timestamps are coarse enough that a fast test can write twice
	// within one tick -- so the check has to see this as a change either way.
	write("After!")
	items, _ := file.Items()
	if len(items) != 1 || items[0].Title != "After!" {
		t.Fatalf("items = %+v, want the edited title", items)
	}
}

// Breaking the file while editing it must not blank the console's news: the
// last good copy keeps going out and the operator is told what is wrong.
func TestABrokenFileKeepsServingTheLastGoodCopy(t *testing.T) {
	path := filepath.Join(t.TempDir(), "news.json")
	if err := os.WriteFile(path, []byte(`{"version":1,"items":[{"title":"Good"}]}`), 0o644); err != nil {
		t.Fatal(err)
	}
	file := &NewsFile{Path: path}
	file.Items()

	if err := os.WriteFile(path, []byte(`{"version":1,"items":[{"title":`), 0o644); err != nil {
		t.Fatal(err)
	}
	items, notes := file.Items()
	if len(items) != 1 || items[0].Title != "Good" {
		t.Errorf("items = %+v, want the last good copy", items)
	}
	if len(notes) == 0 || !strings.Contains(strings.Join(notes, " "), "last good copy") {
		t.Errorf("notes = %v, want one explaining what happened", notes)
	}
}

// Deleting the file is the same case: the news that was published stays
// published rather than vanishing mid-session.
func TestADeletedFileKeepsServingTheLastGoodCopy(t *testing.T) {
	path := filepath.Join(t.TempDir(), "news.json")
	if err := os.WriteFile(path, []byte(`{"version":1,"items":[{"title":"Good"}]}`), 0o644); err != nil {
		t.Fatal(err)
	}
	file := &NewsFile{Path: path}
	file.Items()
	if err := os.Remove(path); err != nil {
		t.Fatal(err)
	}
	if items, _ := file.Items(); len(items) != 1 {
		t.Errorf("items = %+v, want the last good copy", items)
	}
}

// Several items reach the client as several headers, each with its own body on
// the message call -- the whole point of the file over the single setting.
func TestSeveralItemsArePublishedWithTheirOwnBodies(t *testing.T) {
	n := NewNews()
	n.Source = FixedNews{
		{Title: "First", Body: "First body", Link: newsLink},
		{Title: "Second", Body: "Second body", Link: newsLink},
	}

	out := newsReply(t, n, MethodNewsGetHeaders, headersRequest(NewsChannelID, NewsRecipientGathering, 0, 20))
	if count := int(out[0]); count != 2 {
		t.Fatalf("header count = %d, want 2", count)
	}
	for _, want := range []string{"First", "Second"} {
		if !bytes.Contains(out, []byte(want)) {
			t.Errorf("the headers do not carry %q", want)
		}
	}

	out = newsReply(t, n, MethodNewsGetMessages, mustWriteIDs(2))
	for _, want := range []string{"Second", "Second body"} {
		if !bytes.Contains(out, []byte(want)) {
			t.Errorf("the message for item 2 does not carry %q", want)
		}
	}
	if bytes.Contains(out, []byte("First body")) {
		t.Error("the message for item 2 carries item 1's body")
	}
}

// The file is served as the shipped default, so it has to be a file this server
// accepts -- a typo there is a broken news feed on every deployment.
func TestTheShippedNewsFileIsValid(t *testing.T) {
	data, err := os.ReadFile(filepath.Join("..", "..", "runtime", "assets", "news.json"))
	if err != nil {
		t.Skipf("no shipped news file: %v", err)
	}
	items, problems, err := ParseNewsFile(data, time.Now().UTC())
	if err != nil {
		t.Fatalf("the shipped news file does not parse: %v", err)
	}
	for _, p := range problems {
		t.Errorf("the shipped news file: %s", p)
	}
	if len(items) == 0 {
		t.Error("the shipped news file publishes nothing")
	}
}

// mustWriteIDs builds a News method 9 request naming item identifiers.
func mustWriteIDs(ids ...uint32) []byte {
	w := qtypes.NewWriter().ListLen(len(ids))
	for _, id := range ids {
		w.U32(id)
	}
	return w.Bytes()
}
