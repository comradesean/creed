package services

import (
	"context"
	"fmt"
	"time"

	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

// The services the client calls while bringing up the multiplayer lobby. They
// are grouped here because each is small and none carries state worth its own
// file yet.
//
// Where a call returns a collection and we have nothing to report, the answer
// is an empty list rather than an error. Refusing a lobby call stops the client
// dead, whereas an empty friends list or news feed is a situation the game is
// built to handle.

// Localization method IDs.
const MethodSetLocaleCode = 2

// Privileges method IDs.
const MethodGetPrivileges = 1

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
	MethodGetChannelsByTypes = 2
	MethodGetNewsHeaders     = 8
	MethodGetNewsMessages    = 9
	MethodGetNumberOfNews    = 10
)

// Messaging method IDs.
const (
	MethodGetMessagesHeaders = 3
	MethodRetrieveMessages   = 5
)

// Friends method IDs.
const (
	MethodGetDetailedList  = 12
	MethodGetRelationships = 13
)

// Privilege is one entitlement, and the multiplayer counterpart of a Uplay
// reward.
//
// The two are the same idea reaching the game by different routes. A privilege
// is multiplayer content and arrives on Privileges.GetPrivileges as a numeric
// identifier; a reward is single-player content and arrives on
// UplayWin.GetRewards as an ACBREWARD code. Both are the server asserting what
// a player is entitled to, both are held per principal, and both are granted
// the same way. Which of the two a piece of content uses is a property of the
// content, not of how we treat it.
//
// Note that a character can exist on both paths without the two being the same
// thing: Harlequin is the male multiplayer character, privilege 1005, while
// Hellequin is the female single-player unlock, reward ACBREWARD06.
type Privilege struct {
	ID uint32

	// Description is what the client is told the entitlement is. It is sent on
	// the wire and nothing compares it, so it is a label for the player and for
	// us rather than a key.
	Description string

	// Verified records whether this identifier is attested by something other
	// than us. The six the reference server defines are; the four we added from
	// the client's own enumeration are not, and neither is what they unlock.
	Verified bool
}

// KnownPrivileges is the catalogue: every identifier the game may be told about,
// with what it is believed to unlock. It is a catalogue and not a grant --
// nothing here reaches a player until it is recorded against their principal.
//
// The identifiers are the client's PlayerProgressionManager::KeyIDs enumeration
// at 0x2234b08: PLAY_ONLINE is 1, LGS01 to LGS04 are 1000-1003, SKIN01 to
// SKIN04 are 1004-1007, and UPLAY is 1008.
//
// No comparison against a privilege identifier appears anywhere in the game's
// code, so the gating is data-driven and what most of these unlock is inferred
// from their names rather than established. The descriptions for the six marked
// verified are the reference server's own, character for character; the other
// four are ours, and their labels are guesses from the enumeration.
var KnownPrivileges = []Privilege{
	{1, "Online Pass -- allow to play online", true},

	// 1000 and 1001 unlock the Templar Lairs at Trajan's Market and the
	// Aqueducts, per Animus Project Update 3.0 / The Da Vinci Disappearance --
	// cross-checked against the DLC's own naming, not just the reference
	// server's paraphrase ("Trajan Market Map" / "Aqueduct Map").
	{1000, "Trajan's Market", true},
	{1001, "the Aqueducts", true},

	{1002, "Lair of Romulus map", false},
	{1003, "Lair of Romulus map", false},

	// The armor's real name has no "Ezio's" prefix and no "Skin" suffix --
	// both are ours, not the DLC's.
	{1004, "Helmschmied Drachen Armor", true},

	// Harlequin and Officer are two of the six multiplayer characters Animus
	// Project Update 3.0 added; the other four (Dama Rossa, Knight, Marquis,
	// Pariah) are not in this catalogue because nothing has identified which
	// identifiers, if any, they hold.
	{1005, "Harlequin -- male multiplayer character", true},
	{1006, "Officer -- multiplayer character", true},

	{1007, "Multiplayer character skin", false},
	{1008, "Uplay", false},
}

// GrantOnRegister names the settings that grant one privilege to every newly
// registered account, in .env or the environment. No command-line flag; see
// EnvPrivacy in cmd/acbserver.
//
// Each is boolean and defaults to false: a new account starts with nothing,
// same as it always has (there being no row for a principal in the privileges
// table already means "not granted"; these settings are the only way that
// changes at registration time -- there is no other way to grant a privilege
// to an account from outside the game).
var GrantOnRegister = []struct {
	Env string
	ID  uint32
}{
	{"ACB_GRANT_ONLINE_PASS", 1},
	{"ACB_GRANT_TRAJANS_MARKET", 1000},
	{"ACB_GRANT_AQUEDUCTS", 1001},
	{"ACB_GRANT_HELMSCHMIED_ARMOR", 1004},
	{"ACB_GRANT_HARLEQUIN", 1005},
	{"ACB_GRANT_OFFICER", 1006},
}

// Localization implements protocol 0x27.
type Localization struct{}

// Service returns the RMC registration.
func (l *Localization) Service() *rmc.Service {
	return &rmc.Service{
		Protocol: rmc.ProtoLocalization,
		Methods: map[uint32]rmc.MethodHandler{
			MethodSetLocaleCode: l.setLocaleCode,
		},
		Names: map[uint32]string{
			MethodSetLocaleCode: "SetLocaleCode",
		},
	}
}

// setLocaleCode handles SetLocaleCode(string locale) and returns nothing.
//
// The locale selects which language the server should use for text it sends
// back, such as privilege descriptions and news.
func (l *Localization) setLocaleCode(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
	locale, err := qtypes.NewReader(req.Body).String()
	if err != nil {
		return nil, fmt.Errorf("reading locale: %w", err)
	}
	ctx.Logger().Info("locale set", "peer", ctx.Peer, "locale", locale)
	return nil, nil
}

// Privileges implements protocol 0x23.
type Privileges struct {
	// Catalogue is every identifier we can describe. A privilege the player
	// holds but that is missing here is still sent, with an empty description,
	// because withholding an entitlement over a missing label would be the
	// wrong way round.
	Catalogue []Privilege

	// Lookup returns the identifiers a principal holds. It is nil until a
	// player database is configured, exactly as UplayWin.Lookup is, and the two
	// behave the same on purpose.
	Lookup func(ctx context.Context, principal uint32) ([]uint32, error)
}

// NewPrivileges builds the service with the full catalogue and no lookup, which
// grants nothing until one is supplied.
func NewPrivileges() *Privileges { return &Privileges{Catalogue: KnownPrivileges} }

// Service returns the RMC registration.
func (p *Privileges) Service() *rmc.Service {
	return &rmc.Service{
		Protocol: rmc.ProtoPrivileges,
		Methods: map[uint32]rmc.MethodHandler{
			MethodGetPrivileges: p.getPrivileges,
		},
		Names: map[uint32]string{
			MethodGetPrivileges: "GetPrivileges",
		},
	}
}

// getPrivileges answers with what this player holds, and nothing else.
//
// A player who has been granted nothing gets an empty list. That is the honest
// answer and the game handles it -- it is the state every account starts in --
// whereas answering with the whole catalogue would mean the table recording who
// owns what was never consulted.
//
// A failed lookup also answers with an empty list rather than an error, for the
// same reason UplayWin.GetRewards does: refusing this call strands the client,
// where an empty list merely understates what the player owns.
func (p *Privileges) getPrivileges(ctx *rmc.Context, _ *rmc.Message) ([]byte, error) {
	var held []uint32
	switch {
	case p.Lookup == nil:
		ctx.Logger().Warn("privileges requested with no player database",
			"peer", ctx.Peer,
			"note", "nothing is granted without one, so the game will believe this player owns no downloadable content")
	case ctx.Account == nil:
		ctx.Logger().Info("privileges requested before login", "peer", ctx.Peer)
	default:
		var err error
		if held, err = p.Lookup(ctx.Context(), ctx.Account.PID); err != nil {
			ctx.Logger().Error("reading privileges failed", "peer", ctx.Peer, "err", err)
			held = nil
		}
	}

	described := make(map[uint32]string, len(p.Catalogue))
	for _, c := range p.Catalogue {
		described[c.ID] = c.Description
	}

	ctx.Logger().Info("privileges requested", "peer", ctx.Peer, "count", len(held), "ids", held)

	w := qtypes.NewWriter()
	w.ListLen(len(held))
	for _, id := range held {
		// The collection is keyed by ID, so each entry carries it twice: once
		// as the key and once inside the value.
		w.U32(id)
		w.U32(id)
		w.String(described[id])
	}
	return w.Bytes(), nil
}

// DefaultNewsText is the item published when nothing else is configured.
const DefaultNewsText = "Welcome to Ubisoft news channel"

// EnvNewsText names the setting that carries the news item, in .env or the
// environment. There is no command-line flag for this; see cmd/acbserver's
// EnvPrivacy-adjacent settings for why.
const EnvNewsText = "ACB_NEWS_TEXT"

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
	// Text is the single item published to the channel.
	//
	// Empty publishes nothing, and that is deliberate rather than incidental.
	// Three zero-length strings on UbiAccountManagement method 5 crashed the
	// console outright: something downstream cuts text into pieces and never
	// terminates when there is nothing to consume. A count of zero is safe
	// because nothing walks it; a string of zero length is read by something
	// that expects to make progress. So "no news" is an empty list, never an
	// empty title.
	Text string

	// Channel is the Gathering identifier UbiNews publishes, and therefore the
	// recipient the client asks about here. Anything else is answered as no
	// news, because we have nothing to say about a channel we did not publish.
	Channel uint32
}

// NewNews builds the service publishing the default text on the channel UbiNews
// publishes.
func NewNews() *News {
	return &News{Text: DefaultNewsText, Channel: NewsChannelID}
}

// Service returns the RMC registration.
func (n *News) Service() *rmc.Service {
	return &rmc.Service{
		Protocol: rmc.ProtoNews,
		Methods: map[uint32]rmc.MethodHandler{
			MethodGetChannelsByTypes: n.getChannelsByTypes,
			MethodGetNewsHeaders:     n.getNewsHeaders,
			MethodGetNewsMessages:    n.getNewsMessages,
			MethodGetNumberOfNews:    n.getNumberOfNews,
		},
		Names: map[uint32]string{
			MethodGetChannelsByTypes: "GetChannelsByTypes",
			MethodGetNewsHeaders:     "GetNewsHeaders",
			MethodGetNewsMessages:    "GetNewsMessages",
			MethodGetNumberOfNews:    "GetNumberOfNews",
		},
	}
}

// published returns the items a recipient may see.
func (n *News) published(recipient, recipientType uint32) []string {
	if n.Text == "" || recipientType != NewsRecipientGathering || recipient != n.Channel {
		return nil
	}
	return []string{n.Text}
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

	count := len(n.published(recipient, recipientType))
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

	items := page(n.published(recipient, recipientType), offset, size)

	// The publisher is the caller's own principal, for the reason the channel's
	// owner is: it is a principal the client can certainly resolve if it tries,
	// where an invented one sends it looking up somebody who does not exist.
	// The name beside it is ours and is a separate string.
	var publisher uint32
	if ctx.Account != nil {
		publisher = ctx.Account.PID
	}

	// Backdated by a day. The console's clock and ours are not synchronised,
	// and an item whose display time is in the future is exactly what a reader
	// filters out; a day is far more than any plausible skew.
	published := packDateTime(time.Now().UTC().Add(-24 * time.Hour))

	ctx.Logger().Info("news headers requested",
		"peer", ctx.Peer, "recipient", recipient, "recipientType", recipientType,
		"offset", offset, "size", size, "sent", len(items))

	w := qtypes.NewWriter()
	w.ListLen(len(items))
	for i, text := range items {
		n.writeHeaderFields(w, uint32(i)+offset+1, recipient, recipientType, publisher, published, text)
	}
	return w.Bytes(), nil
}

// writeHeaderFields writes the NewsHeader layout getNewsHeaders documents. It
// is shared with getNewsMessages because a NewsMessage *is* a NewsHeader with
// one string appended -- the client decodes the message's fixed fields with the
// same inherited reader (`0x1417378` in `mp_scimitar_fin.elf`), so the two
// replies must agree about every field or the same item would describe itself
// differently on the two calls.
func (n *News) writeHeaderFields(w *qtypes.Writer, id, recipient, recipientType, publisher uint32, published uint64, text string) {
	w.U32(id)
	w.U32(recipient)
	w.U32(recipientType)
	w.U32(publisher)
	w.U32(0)
	w.U64(published)
	w.U32(0)
	w.U32(0)
	w.String(text)
	w.String(newsPublisherName)
	w.String(newsLink)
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
	items := n.published(n.Channel, NewsRecipientGathering)

	var known []uint32
	for _, id := range ids {
		if id >= 1 && id <= uint32(len(items)) {
			known = append(known, id)
		}
	}

	// The same principal and date getNewsHeaders published for the item, for
	// the reason writeHeaderFields gives: this is a re-description of the same
	// item, not a new one.
	var publisher uint32
	if ctx.Account != nil {
		publisher = ctx.Account.PID
	}
	published := packDateTime(time.Now().UTC().Add(-24 * time.Hour))

	ctx.Logger().Info("news messages requested",
		"peer", ctx.Peer, "ids", ids, "sent", len(known))

	w := qtypes.NewWriter()
	w.ListLen(len(known))
	for _, id := range known {
		text := items[id-1]
		n.writeHeaderFields(w, id, n.Channel, NewsRecipientGathering, publisher, published, text)
		w.String(text) // the body, the string at +52 only this class carries
	}
	return w.Bytes(), nil
}

// page applies the result range the client asked for.
func page(items []string, offset, size uint32) []string {
	if offset >= uint32(len(items)) {
		return nil
	}
	items = items[offset:]
	if size < uint32(len(items)) {
		items = items[:size]
	}
	return items
}

// Messaging implements protocol 0x17.
type Messaging struct{}

// Service returns the RMC registration.
func (m *Messaging) Service() *rmc.Service {
	return &rmc.Service{
		Protocol: rmc.ProtoMessaging,
		Methods: map[uint32]rmc.MethodHandler{
			MethodGetMessagesHeaders: emptyList("message headers"),
			MethodRetrieveMessages:   emptyList("messages"),
		},
		Names: map[uint32]string{
			MethodGetMessagesHeaders: "GetMessagesHeaders",
			MethodRetrieveMessages:   "RetrieveMessages",
		},
	}
}

// Friends implements protocol 0x14.
//
// Friend lists are not yet stored, so every player appears to have none. The
// calls still have to be answered, because the lobby will not open otherwise.
type Friends struct{}

// Service returns the RMC registration.
func (f *Friends) Service() *rmc.Service {
	return &rmc.Service{
		Protocol: rmc.ProtoFriends,
		Methods: map[uint32]rmc.MethodHandler{
			MethodGetDetailedList:  emptyList("friends"),
			MethodGetRelationships: emptyList("relationships"),
		},
		Names: map[uint32]string{
			MethodGetDetailedList:  "GetDetailedList",
			MethodGetRelationships: "GetRelationships",
		},
	}
}

// emptyList answers with a collection of no elements.
func emptyList(what string) rmc.MethodHandler {
	return func(ctx *rmc.Context, req *rmc.Message) ([]byte, error) {
		ctx.Logger().Info("returning an empty collection", "peer", ctx.Peer, "of", what)
		return qtypes.NewWriter().ListLen(0).Bytes(), nil
	}
}
