package services

import (
	"time"

	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

// The two news protocols live together because they cannot be understood
// apart: UbiNews.GetNewsChannel publishes the channel whose Gathering
// identifier News is then asked about, so the one constant joining them --
// NewsChannelID -- has one home and both services read it. Gathering, the
// Quazal base type the channel is described as, sits alongside its only
// current user.

// News method IDs.
//
// 9 is named GetNewsMessages by inference, not from the binary: no method-name
// string survives in either executable. The class its reply carries is named --
// `NewsMessage` and `NewsMessageDDL.cpp` sit in `mp_scimitar_fin.elf`'s name
// pool at file offsets 0x1d1e758 and 0x1d1e7c8 -- and the engine event raised
// when the call completes is `OnlineEventGetNewsBodiesFinished` (0x1ce2128),
// so the number is certain, the payload class is certain, and only the exact
// method name is borrowed from the standard Quazal News DDL.
const (
	MethodNewsGetChannelsByTypes = 2
	MethodNewsGetHeaders         = 8
	MethodNewsGetMessages        = 9
	MethodNewsGetNumberOfNews    = 10
)

// UbiNews method IDs.
const MethodUbiNewsGetChannel = 1

// Gathering is Quazal's base type for anything players congregate around: a
// news channel, a chat room or a game session.
//
// The layout below is established rather than inherited: the client's decoder
// at 0x13d79a0 reads these fields in this order at these widths, and its
// encoder at 0x13d7af0 is the exact mirror.
//
// The four numeric fields after the participant counts are a different matter.
// Nothing in the binary tests ParticipationPolicy, UnknownPolicyArgument,
// UnknownFlags or UnknownState -- there is no comparison against any of them,
// and no participation policy enum exists in the executable at all. The
// values we send come from the PC reference server and cannot be verified
// here; they work because they are never inspected. Two are at least
// corroborated as what the client itself would write: SetDefaults at
// 0x13d7774 stores policy 1, and NewsChannel::Reset at 0x13e6e8c overrides it
// to 9 and sets flags bit 0 at 0x13e6e78.
type Gathering struct {
	ID                    uint32
	OwnerPID              uint32
	HostPID               uint32
	MinParticipants       uint16
	MaxParticipants       uint16
	ParticipationPolicy   uint32
	UnknownPolicyArgument uint32
	UnknownFlags          uint32
	UnknownState          uint32
	Description           string
}

func (g *Gathering) write(w *qtypes.Writer) {
	w.U32(g.ID)
	w.U32(g.OwnerPID)
	w.U32(g.HostPID)
	w.U16(g.MinParticipants)
	w.U16(g.MaxParticipants)
	w.U32(g.ParticipationPolicy)
	w.U32(g.UnknownPolicyArgument)
	w.U32(g.UnknownFlags)
	w.U32(g.UnknownState)
	w.String(g.Description)
}

// UbiNews implements protocol 0x21.
//
// Unlike the other news calls this returns a single channel rather than a list,
// so an empty answer is not available: the structure has to be present even
// when there is nothing to announce.
type UbiNews struct{}

// Service returns the RMC registration.
func (n *UbiNews) Service() *rmc.Service {
	return &rmc.Service{
		Protocol: rmc.ProtoUbiNews,
		Methods: map[uint32]rmc.MethodHandler{
			MethodUbiNewsGetChannel: n.getNewsChannel,
		},
		Names: map[uint32]string{
			MethodUbiNewsGetChannel: "GetNewsChannel",
		},
	}
}

// participationPolicyNewsChannel is the policy a news channel is published
// with. The policies are numbered from one, and this is the last of them.
const participationPolicyNewsChannel = 9

// NewsChannelID is the Gathering identifier the news channel is published
// under, and the value the reference server uses.
//
// It is not decoration: the client quotes it straight back as the recipient
// identifier on News.GetNumberOfNews and News.GetNewsHeaders, which is what
// joins the two protocols. Publishing 1 here made the client ask about
// recipient 1; publishing 2 makes it ask about 2.
const NewsChannelID = 2

func (n *UbiNews) getNewsChannel(ctx *rmc.Context, _ *rmc.Message) ([]byte, error) {
	pid := callerPID(ctx)
	ctx.Logger().Info("news channel requested", "peer", ctx.Peer, "owner", pid)

	// These values follow the reference server exactly. The channel is
	// described rather than invented because the client may well construct it
	// by class name, and an approximation is no use if it does.
	channel := Gathering{
		ID:                  NewsChannelID,
		OwnerPID:            pid,
		MaxParticipants:     64,
		ParticipationPolicy: participationPolicyNewsChannel,
		UnknownFlags:        1,
		Description:         "Description",
	}

	w := qtypes.NewWriter()
	channel.write(w)
	w.String("Name")
	w.String("UbiNews")
	w.String("en-US")
	// Not subscribable: there is nothing to subscribe to, and offering it would
	// invite a call we do not implement.
	w.Bool(false)
	return w.Bytes(), nil
}

// DefaultNewsText is the item published when nothing else is configured.
const DefaultNewsText = "Welcome to Ubisoft news channel"

// EnvNewsText names the setting that carries a single news item, in .env or
// the environment. There is no command-line flag for this; see cmd/acbserver's
// EnvPrivacy-adjacent settings for why.
//
// It predates the news file and still works: one line, published as a title
// that is also its own body. EnvNewsPath is where anything more goes.
const EnvNewsText = "ACB_NEWS_TEXT"

// EnvNewsPath names the setting that carries the path to the news file, which
// is what publishes more than one item, or an item with a body and a date of
// its own. The file wins over EnvNewsText when it exists.
const EnvNewsPath = "ACB_NEWS_PATH"

// MaxNewsText is the longest text that still leaves the reply inside a single
// packet.
//
// A header costs 36 bytes before its three strings, the list count four and the
// RMC response header thirteen, against prudp.MaxRMCPayload of 963. A longer
// reply is not refused -- it fragments -- but a fragmented reply that never
// completes is one of the two ways this client has been seen to hang on a
// loading screen, so the news is kept short enough that the question does not
// arise.
const MaxNewsText = 800

// NewsRecipientGathering is the recipient type the client asks about. A news
// channel is a gathering, and every captured request carries this value.
const NewsRecipientGathering = 2

// newsLink is the URL slot on a header.
//
// Nothing we serve is worth linking to, and the slot cannot be left empty: a
// zero-length string in a text slot is what crashed the console on
// UbiAccountManagement method 5. It is worded to say what it is, so that if it
// ever reaches the screen the screen explains itself.
const newsLink = "This server publishes no news link."

// newsPublisherName goes in the header's middle string.
//
// The title menu decodes that string and never draws it, so this is a label
// with no reader on this screen -- but the slot cannot be dropped, because the
// decoder reads three strings whether or not anything consumes them. It is
// named for what the reference server put in the same position.
const newsPublisherName = "Ubisoft"

// News implements protocol 0x1F.
//
// The client reads news in three steps, and the middle one is why this service
// and UbiNews have to agree. UbiNews.GetNewsChannel names a channel by its
// Gathering identifier; the client then asks GetNumberOfNews and GetNewsHeaders
// about a *recipient* carrying that same identifier, with type 2.
//
// That is read rather than assumed. When this server published channel 1 the
// client asked about recipient 1, and when it published channel 2 the client
// asked about recipient 2 -- captures 20260811-191544 and 20260812-093921. The
// identifier is the link between the two protocols.
//
// So the text a player sees is a news *header*, not the channel. The channel is
// a container with an identifier and a description nothing has been seen to
// draw; the only strings a header carries are its title and its link.
type News struct {
	// Source supplies the items published to the channel.
	//
	// An empty list publishes nothing, and that is deliberate rather than
	// incidental. Three zero-length strings on UbiAccountManagement method 5
	// crashed the console outright: something downstream cuts text into pieces
	// and never terminates when there is nothing to consume. A count of zero is
	// safe because nothing walks it; a string of zero length is read by
	// something that expects to make progress. So "no news" is an empty list,
	// never an empty title.
	//
	// It is an interface because the items may change while the server runs --
	// see NewsFile, which re-reads its file when an operator edits it. Nothing
	// here caches what it returns: a source that reloads has to be asked.
	Source NewsSource

	// Channel is the Gathering identifier UbiNews publishes, and therefore the
	// recipient the client asks about here. Anything else is answered as no
	// news, because we have nothing to say about a channel we did not publish.
	Channel uint32

	// noted remembers which source notes have already been logged, so that a
	// reload's "loaded 3 items" is reported once rather than on every request.
	noted map[string]bool
}

// NewNews builds the service publishing the default text on the channel UbiNews
// publishes.
func NewNews() *News {
	return &News{
		Source:  FixedNews{{Title: DefaultNewsText, Body: DefaultNewsText, Link: newsLink}},
		Channel: NewsChannelID,
	}
}

// NewsTextItem is the one-item list an ACB_NEWS_TEXT setting publishes: a title
// that is also its own body, which is what this server sent when the news was a
// single string and there was nowhere to put anything else.
func NewsTextItem(text string) []NewsItem {
	if text == "" {
		return nil
	}
	return []NewsItem{{Title: text, Body: text, Link: newsLink}}
}

// Service returns the RMC registration.
func (n *News) Service() *rmc.Service {
	return &rmc.Service{
		Protocol: rmc.ProtoNews,
		Methods: map[uint32]rmc.MethodHandler{
			MethodNewsGetChannelsByTypes: n.getChannelsByTypes,
			MethodNewsGetHeaders:         n.getNewsHeaders,
			MethodNewsGetMessages:        n.getNewsMessages,
			MethodNewsGetNumberOfNews:    n.getNumberOfNews,
		},
		Names: map[uint32]string{
			MethodNewsGetChannelsByTypes: "GetChannelsByTypes",
			MethodNewsGetHeaders:         "GetNewsHeaders",
			MethodNewsGetMessages:        "GetNewsMessages",
			MethodNewsGetNumberOfNews:    "GetNumberOfNews",
		},
	}
}

// published returns the items a recipient may see, asking the source afresh so
// that a file edited while the server runs is picked up here.
//
// Anything the source has to say about how it got them is logged, once per
// distinct message: a reload, a bad date, an item too long to send. That
// reporting happens here rather than at startup because a hot-reloading source
// has no startup -- the first anyone hears of a typo is the request that
// re-read the file.
func (n *News) published(ctx *rmc.Context, recipient, recipientType uint32) []NewsItem {
	if n.Source == nil {
		return nil
	}
	items, notes := n.Source.Items()
	for _, note := range notes {
		if n.noted == nil {
			n.noted = map[string]bool{}
		}
		if !n.noted[note] {
			n.noted[note] = true
			ctx.Logger().Info("news source", "note", note)
		}
	}

	if recipientType != NewsRecipientGathering || recipient != n.Channel {
		return nil
	}
	return items
}

// getChannelsByTypes answers with no channels.
//
// The client asks for one channel of type "Maintenance", and for nothing else:
// the request body is identical in all 67 captured calls. That is a downtime
// notice rather than a news feed, so publishing a channel here would announce
// maintenance. Our channel goes out on UbiNews.GetNewsChannel instead.
func (n *News) getChannelsByTypes(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	r := qtypes.NewReader(req.Body)
	count, _ := r.ListLen()
	var types []string
	for i := 0; i < count; i++ {
		t, err := r.String()
		if err != nil {
			break
		}
		types = append(types, t)
	}
	ctx.Logger().Info("news channels requested", "peer", ctx.Peer, "types", types)
	return qtypes.NewWriter().ListLen(0).Bytes(), nil
}

// getNumberOfNews reports how many items the channel holds.
func (n *News) getNumberOfNews(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	r := qtypes.NewReader(req.Body)
	recipient, _ := r.U32()
	recipientType, _ := r.U32()

	count := len(n.published(ctx, recipient, recipientType))
	ctx.Logger().Info("news count requested",
		"peer", ctx.Peer, "recipient", recipient, "recipientType", recipientType, "count", count)
	return qtypes.NewWriter().U32(uint32(count)).Bytes(), nil
}

// getNewsHeaders answers with the items themselves.
//
// The layout below is **read from the client's own decoder**, not inferred, and
// it is not the one the PC reference server writes. `EBOOT.elf` decodes a header
// through an inheritance chain: a shared reader at `0x7483C4` takes the fixed
// fields, and `0x75DF44` appends the last string. Each call to the primitive
// reader at `0x6E7F48` names its own width, so the widths are not guesswork:
//
//	+4 +8 +12 +16 +20   five reads of size 4   -- five u32s
//	+24                 one read of size 8     -- one DateTime
//	+32 +36             two reads of size 4
//	+40 +44 +48         three qStrings (0x750670)
//
// The reference writes four u32s and *three* DateTimes with a string in the
// middle. This build writes five u32s and *one* DateTime with all three strings
// at the end, so a reply in the reference's shape is misread from its fifth
// field onwards. That is what this server sent until it was corrected.
//
// Which string is drawn is also read: the news manager's fill loop at 0x2E3628
// pulls +40 and +48 through the accessors at 0x178D2C8 and 0x15D07EC, and the
// delegate at 0x125CC50 hands them to Flash as `DisplayNewsItem(first, "",
// third)`. So **the first string is the visible one and the third is the link**.
// The middle string is decoded and never read by the title menu.
//
// Three fields are genuinely unknown: the fifth u32 and the two after the
// DateTime. They are written as zero. If they turn out to be display and
// expiration times, zero dates them to 1970 and the item would be filtered as
// lapsed -- which looks identical to the bug this replaces, so it is the first
// thing to vary if the menu still shows nothing.
//
// The item is one class in a family: a sibling reader at 0x75DF78 extends this
// one with a fourth string. That sibling is now identified -- it is the
// NewsMessage that method 9 returns (see getNewsMessages below), which repeats
// these fields and appends the body. This method must write three strings.
func (n *News) getNewsHeaders(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	r := qtypes.NewReader(req.Body)
	recipient, _ := r.U32()
	recipientType, _ := r.U32()
	offset, _ := r.U32()
	size, _ := r.U32()

	items := page(n.published(ctx, recipient, recipientType), offset, size)

	// The publisher is the caller's own principal, for the reason the channel's
	// owner is: it is a principal the client can certainly resolve if it tries,
	// where an invented one sends it looking up somebody who does not exist.
	// The name beside it is ours and is a separate string.
	publisher := callerPID(ctx)

	ctx.Logger().Info("news headers requested",
		"peer", ctx.Peer, "recipient", recipient, "recipientType", recipientType,
		"offset", offset, "size", size, "sent", len(items))

	w := qtypes.NewWriter()
	w.ListLen(len(items))
	for i, item := range items {
		n.writeHeaderFields(w, uint32(i)+offset+1, recipient, recipientType, publisher, item)
	}
	return w.Bytes(), nil
}

// newsPublishedAt is the DateTime an item goes out with.
//
// An item that named no date is backdated by a day, which is what every item
// did before dates could be authored: the console's clock and ours are not
// synchronised, and an item whose display time is in the future is exactly what
// a reader filters out; a day is far more than any plausible skew. An item that
// named one is sent as written -- the file refuses a future date at load, so
// what arrives here is already in the past.
func newsPublishedAt(item NewsItem) uint64 {
	if item.Date.IsZero() {
		return qtypes.PackDateTime(time.Now().UTC().Add(-24 * time.Hour))
	}
	return qtypes.PackDateTime(item.Date.UTC())
}

// writeHeaderFields writes the NewsHeader layout getNewsHeaders documents. It
// is shared with getNewsMessages because a NewsMessage *is* a NewsHeader with
// one string appended -- the client decodes the message's fixed fields with the
// same inherited reader (`0x1417378` in `mp_scimitar_fin.elf`), so the two
// replies must agree about every field or the same item would describe itself
// differently on the two calls.
func (n *News) writeHeaderFields(w *qtypes.Writer, id, recipient, recipientType, publisher uint32, item NewsItem) {
	w.U32(id)
	w.U32(recipient)
	w.U32(recipientType)
	w.U32(publisher)
	w.U32(0)
	w.U64(newsPublishedAt(item))
	w.U32(0)
	w.U32(0)
	w.String(item.Title)
	w.String(newsPublisherName)
	w.String(item.Link)
}

// getNewsMessages answers method 9: the bodies of named news items.
//
// Only the multiplayer binary issues this, once after every GetNewsHeaders that
// returned an item, and both sides of it are now **read out of that binary's
// own code** (`mp_scimitar_fin.elf`, disc build, runtime addresses = file
// offset + 0x10000 throughout):
//
// **The request is a qList<u32> of news item identifiers.** The marshaller at
// `0x13e82f0` writes method 9 into the call (`li r4,9` at `0x13e8598`) and
// hands its one parameter to the list writer at `0x1ad1fe8`, which writes the
// list's count as a u32 and then each node's u32 value. At the one game call
// site (`0x4c4f80`) that list is copied out of the news manager's header
// record, so the identifiers are the ones getNewsHeaders minted. This settles
// the question the doc's earlier "two readings" experiment was designed for:
// the observed `01000000 01000000` is count 1, identifier 1 -- one element
// naming our single item -- and the pair-of-words reading is dead.
//
// **The response is a qList<NewsMessage>, and NewsMessage is NewsHeader plus
// one string.** The client's response dispatch at `0x13e78b4` switches on
// method-1 and routes 9 to `0x13e7a2c`, whose list reader `0x1ad255c` reads a
// u32 count and then, per element, the reader at `0x13e6c14`: the NewsHeader
// chain (`0x1417378`: five u32s at +4..+20, one 8-byte DateTime at +24, two
// u32s at +32/+36, strings at +40/+44; `0x13e6bc0` appends +48) plus **one
// more string at +52** via the qString reader `0x1494370`. `EBOOT.elf` carries
// the identical decoder -- dispatch `0x75e90c`, method-9 case `0x75ea44`, list
// reader `0x191d970`, element reader `0x75def0` -- so both binaries agree.
//
// What the fourth string is *for* is inferred rather than read: no code that
// draws it has been found. The class is named `NewsMessage` in the DDL name
// pool, the completion event is `OnlineEventGetNewsBodiesFinished`, and a
// header-plus-one-string fetched right after the headers arrive is a body by
// every signal available. We publish the item's text there: it is the only
// text this server has, and an empty string is the one thing known to be
// dangerous (the UbiAccountManagement method-5 console crash).
//
// Identifiers we never minted get no element rather than an error -- the reply
// is the subset of requested items that exist, exactly as a list-shaped answer
// allows -- and an unknown-only request yields an empty list, which the news
// manager's state machine already accepts from GetNewsHeaders.
func (n *News) getNewsMessages(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	r := qtypes.NewReader(req.Body)
	count, _ := r.ListLen()
	var ids []uint32
	for i := 0; i < count; i++ {
		id, err := r.U32()
		if err != nil {
			break
		}
		ids = append(ids, id)
	}

	// The request names items, not a recipient, so the published set is our
	// own channel's: the identifiers getNewsHeaders mints are 1..len(items)
	// on that channel, and those are the only ones a client can echo back.
	items := n.published(ctx, n.Channel, NewsRecipientGathering)

	var known []uint32
	for _, id := range ids {
		if id >= 1 && id <= uint32(len(items)) {
			known = append(known, id)
		}
	}

	// The same principal getNewsHeaders published for the item, for the reason
	// writeHeaderFields gives: this is a re-description of the same item, not a
	// new one. Its date comes from the item itself for that same reason.
	publisher := callerPID(ctx)

	ctx.Logger().Info("news messages requested",
		"peer", ctx.Peer, "ids", ids, "sent", len(known))

	w := qtypes.NewWriter()
	w.ListLen(len(known))
	for _, id := range known {
		item := items[id-1]
		n.writeHeaderFields(w, id, n.Channel, NewsRecipientGathering, publisher, item)
		w.String(item.Body) // the string at +52 only this class carries
	}
	return w.Bytes(), nil
}

// page applies the result range the client asked for.
func page(items []NewsItem, offset, size uint32) []NewsItem {
	if offset >= uint32(len(items)) {
		return nil
	}
	items = items[offset:]
	if size < uint32(len(items)) {
		items = items[:size]
	}
	return items
}
