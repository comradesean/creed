package services

import (
	"bytes"
	"encoding/json"
	"fmt"
	"os"
	"strings"
	"sync"
	"time"
)

// News items authored as a file, re-read when the file changes.
//
// The news used to be one line in the environment, which meant a title, a body
// forced to be the same string, no date and a restart to change any of it. This
// is the same idea with room for the fields the client actually carries, and
// without the restart: an operator edits the file and the next request serves
// what they wrote.
//
// One feed, several readers. The client asks about the single channel UbiNews
// publishes from more than one screen, and the request names no surface, only a
// recipient and a result range -- so there is no way to address one of them.
// Every screen sees every item.
//
// The ticker included: it runs the published titles together into one scrolling
// line rather than showing only the first, which was checked on the console
// with a three-item feed. Order is still worth thinking about, because it is
// the order the ticker reads them in, but it is not a choice about what appears
// where.

// NewsItemFileVersion is the `version` a news file must declare.
//
// It exists so that a later format change can refuse an old file by name
// instead of misreading it. Nothing else is versioned in this server, because
// nothing else is edited by hand while it runs.
const NewsItemFileVersion = 1

// NewsItem is one published item.
//
// Title is what the news list and the scrolling ticker draw. Body is what the item's own page
// shows, and the client fetches it separately (News method 9). Both reach the
// client as strings that must never be empty -- see the News type's comment for
// the console crash that taught us that -- so an item without a body publishes
// its title as the body rather than a zero-length string.
type NewsItem struct {
	Title string
	Body  string
	Link  string

	// Date is when the item claims to have been published. The zero value
	// means "a day ago, computed when it is sent", which is what this server
	// did before dates were authorable: the console's clock and ours are not
	// synchronised, and an item dated in the future is what a reader filters
	// out.
	Date time.Time
}

// newsFileItem is the on-disk shape. It is separate from NewsItem because the
// file speaks in strings an operator can type -- a date is `2026-08-23`, not a
// packed 64-bit Quazal DateTime.
type newsFileItem struct {
	Title string `json:"title"`
	Body  string `json:"body,omitempty"`
	Link  string `json:"link,omitempty"`
	Date  string `json:"date,omitempty"`
}

type newsFile struct {
	Version int            `json:"version"`
	Items   []newsFileItem `json:"items"`
}

// newsDateFormats are what a `date` may be written as: a plain day, which is
// what an operator will type, or a full timestamp for when the hour matters.
var newsDateFormats = []string{"2006-01-02", "2006-01-02 15:04", time.RFC3339}

// ParseNewsFile turns a news file's bytes into items.
//
// Problems with one item are reported without discarding the rest: a typo in
// the third item should not take down the feed. The error return is for a file
// that cannot be read as a file at all.
func ParseNewsFile(data []byte, now time.Time) ([]NewsItem, []string, error) {
	var f newsFile
	if err := json.Unmarshal(data, &f); err != nil {
		return nil, nil, fmt.Errorf("news file: %w", err)
	}
	if f.Version != NewsItemFileVersion {
		return nil, nil, fmt.Errorf("news file: version is %d, this server reads %d",
			f.Version, NewsItemFileVersion)
	}

	var items []NewsItem
	var problems []string
	for i, raw := range f.Items {
		item, why := raw.item(now)
		if why != "" {
			problems = append(problems, fmt.Sprintf("item %d (%q): %s", i+1, raw.Title, why))
			continue
		}
		items = append(items, item)
	}
	return items, problems, nil
}

// item validates one file entry and fills in what it left out.
func (raw newsFileItem) item(now time.Time) (NewsItem, string) {
	title := strings.TrimSpace(raw.Title)
	if title == "" {
		return NewsItem{}, "the title is empty, and an empty string is the one thing this client is known to crash on"
	}

	item := NewsItem{
		Title: title,
		Body:  strings.TrimSpace(raw.Body),
		Link:  strings.TrimSpace(raw.Link),
	}
	if item.Body == "" {
		item.Body = title
	}
	if item.Link == "" {
		item.Link = newsLink
	}

	if raw.Date != "" {
		when, ok := parseNewsDate(raw.Date)
		if !ok {
			return NewsItem{}, fmt.Sprintf("the date %q is not one of %s",
				raw.Date, strings.Join(newsDateFormats, ", "))
		}
		// A date the console reads as being in the future is how an item
		// disappears without saying why -- the reader treats it as not yet
		// published. Refusing it here turns a silent nothing into a log line.
		if when.After(now) {
			return NewsItem{}, fmt.Sprintf("the date %s is in the future, and the client hides items it thinks are not published yet",
				when.Format("2006-01-02 15:04"))
		}
		item.Date = when
	}

	if cost := item.wireCost(); cost > maxNewsReply {
		return NewsItem{}, fmt.Sprintf("it needs %d bytes and one reply holds %d, so it could never be sent",
			cost, maxNewsReply)
	}
	return item, ""
}

func parseNewsDate(s string) (time.Time, bool) {
	for _, layout := range newsDateFormats {
		if t, err := time.ParseInLocation(layout, s, time.UTC); err == nil {
			return t, true
		}
	}
	return time.Time{}, false
}

// Wire cost accounting, so that "will this fit" is arithmetic rather than
// hope. A qString costs its length plus three (a 16-bit length, the bytes, a
// terminating NUL); the fixed header fields are five u32s, a DateTime and two
// more u32s.
const (
	newsFixedFields = 5*4 + 8 + 2*4
	newsStringCost  = 3

	// newsReplyOverhead is what a reply spends before its first item: the RMC
	// response header and the list count.
	newsReplyOverhead = 13 + 4

	// maxNewsReply is what is left for the items themselves.
	//
	// A reply larger than one packet is not refused, it fragments -- and a
	// fragmented reply that never completes is one of the two ways this client
	// has been seen to hang on a loading screen. So the feed is trimmed to fit
	// rather than sent hopefully.
	maxNewsReply = 963 - newsReplyOverhead
)

// wireCost is what this item costs in the largest reply that carries it: a
// NewsMessage, which is a NewsHeader plus the body string.
func (i NewsItem) wireCost() int {
	return newsFixedFields +
		len(i.Title) + newsStringCost +
		len(newsPublisherName) + newsStringCost +
		len(i.Link) + newsStringCost +
		len(i.Body) + newsStringCost
}

// fitNewsItems returns the longest run of items from the front that fits one
// packet, and how many were left off.
//
// From the front, because order is the only editorial control the file has --
// it is the order the screens and the ticker read them in -- so an operator's
// ordering is a statement about priority and dropping from the end respects
// it.
func fitNewsItems(items []NewsItem) ([]NewsItem, int) {
	budget := maxNewsReply
	for i, item := range items {
		cost := item.wireCost()
		if cost > budget {
			return items[:i], len(items) - i
		}
		budget -= cost
	}
	return items, 0
}

// NewsFile is a news source backed by a file that may change while the server
// runs.
//
// Reload is by comparing the file's bytes, not its timestamp. Timestamp and
// size was the obvious approach and it is wrong here: an edit that keeps the
// length -- "Before" to "After!", a typo fix, a date corrected in place --
// lands in the same filesystem tick as often as not, and the change is then
// invisible. The file is a few hundred bytes and a news request happens a
// handful of times per session, so reading it is not worth being clever about.
// A watcher would be a goroutine, a platform dependency and a source of missed
// events, for a file that changes when a human edits it.
type NewsFile struct {
	Path string

	mu       sync.Mutex
	loaded   bool
	raw      []byte
	items    []NewsItem
	problems []string
	err      error
}

// NewsSource is where the service gets its items. A test or a single-item
// configuration supplies a fixed list; NewsFile supplies the file's current
// contents.
type NewsSource interface {
	// Items returns what to publish, plus anything worth telling the operator
	// about how it was obtained. Both may be empty.
	Items() (items []NewsItem, notes []string)
}

// FixedNews publishes a list that never changes.
type FixedNews []NewsItem

func (f FixedNews) Items() ([]NewsItem, []string) { return []NewsItem(f), nil }

// Items returns the file's current items, re-reading it if it has changed.
//
// A file that has gone bad -- deleted, unparseable, or newly full of items that
// all fail validation -- does not blank the feed. The last good contents keep
// being served and the problem is reported, because an operator who breaks the
// file while editing it should see an error rather than watch the news vanish
// from the console and have to guess why.
func (n *NewsFile) Items() ([]NewsItem, []string) {
	n.mu.Lock()
	defer n.mu.Unlock()

	data, err := os.ReadFile(n.Path)
	switch {
	case err != nil:
		n.err = err
		if !n.loaded {
			return nil, []string{fmt.Sprintf("no news file at %s: %v", n.Path, err)}
		}
		return n.items, []string{fmt.Sprintf("the news file at %s cannot be read (%v), so the last good copy is still being served", n.Path, err)}

	case n.loaded && bytes.Equal(data, n.raw):
		return n.items, nil
	}

	items, problems, err := ParseNewsFile(data, time.Now().UTC())
	if err != nil {
		n.err = err
		// Remember the bytes so a broken file is reported once rather than on
		// every request until somebody fixes it.
		n.raw = data
		return n.items, []string{fmt.Sprintf("%v -- the last good copy is still being served", err)}
	}

	fitted, dropped := fitNewsItems(items)
	if dropped > 0 {
		problems = append(problems, fmt.Sprintf(
			"%d item(s) past the first %d were left off: one reply holds %d bytes and they did not fit",
			dropped, len(fitted), maxNewsReply))
	}

	n.loaded, n.err = true, nil
	n.raw = data
	n.items, n.problems = fitted, problems

	notes := append([]string{fmt.Sprintf("loaded %d item(s) from %s", len(fitted), n.Path)}, problems...)
	return n.items, notes
}
