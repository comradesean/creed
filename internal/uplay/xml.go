package uplay

import "encoding/xml"

// The retail service was WCF, so its responses are DataContract XML. Two
// namespaces are in play: complex types carry the service's own contract
// namespace, and bare scalars -- the counts and the balance -- carry the
// serializer's primitive namespace and an element named after the type.
const (
	contractNS  = "http://schemas.datacontract.org/2004/07/Ubisoft.OBD.ProfileServicesFacade.DataContracts"
	primitiveNS = "http://schemas.microsoft.com/2003/10/Serialization/"
)

// A reward's identity is Code and its price is Value, and likewise for an
// action. Both were once sent under a second spelling as well, because the
// names had not survived extraction; decompiling the page settled it, so the
// unread spellings are gone. The browser matches these names exactly and
// case-sensitively, which is why the ones here are not negotiable.
// See docs/uplay.md.

// rewardList is the response to any of the reward queries.
type rewardList struct {
	XMLName xml.Name `xml:"ArrayOfReward"`
	NS      string   `xml:"xmlns,attr"`
	Rewards []reward `xml:"Reward"`
}

type reward struct {
	Code           string `xml:"Code"`
	Name           string `xml:"Name"`
	Description    string `xml:"Description"`
	GameCode       string `xml:"GameCode"`
	RewardTypeName string `xml:"RewardTypeName"`
	Value          uint32 `xml:"Value"`

	// Left empty for now, for different reasons each.
	//
	// The artwork does exist: the reward thumbnails are mirrored under
	// Games/ACB/rewards/ and reachable through uplay_DynContentBaseUrl. What
	// is not established is the shape inside ImagesLocalized -- the
	// ActionScript walks ImageLocalized and matches a lowercased "background",
	// so each entry carries a kind alongside its URL, and neither the element
	// names nor which reward maps to which thumbnail is known. Sending a
	// guessed structure would be worse than sending none.
	//
	// DownloadSpecifications stays empty because there is genuinely nothing to
	// download: the game unlocks its own content from the reward code.
	Images    struct{} `xml:"ImagesLocalized"`
	Downloads struct{} `xml:"DownloadSpecifications"`

	Platforms rewardPlatforms `xml:"Platforms"`
}

type rewardPlatforms struct {
	Entries []rewardPlatform `xml:"RewardPlatformDataContract"`
}

// rewardPlatform is the part the game actually reads. It walks this list,
// compares PlatformCode against "PS3" and takes the reward's code only when
// Purchased is set, ignoring every other field on the reward.
type rewardPlatform struct {
	PlatformCode string `xml:"PlatformCode"`
	Purchased    bool   `xml:"Purchased"`
}

// achievementList is the response to any of the action queries. The browser
// calls them achievements on the wire and actions in its UI.
type achievementList struct {
	XMLName xml.Name      `xml:"ArrayOfAchievement"`
	NS      string        `xml:"xmlns,attr"`
	Entries []achievement `xml:"Achievement"`
}

type achievement struct {
	SpecificKey string `xml:"SpecificKey"`
	Code        string `xml:"Code"`
	Name        string `xml:"Name"`
	Description string `xml:"Description"`
	GameCode    string `xml:"GameCode"`
	Value       uint32 `xml:"Value"`

	Images struct{} `xml:"ImagesLocalized"`

	Platforms achievementPlatforms `xml:"Platforms"`
}

type achievementPlatforms struct {
	Entries []achievementPlatform `xml:"AchievementPlatform"`
}

type achievementPlatform struct {
	PlatformCode string `xml:"PlatformCode"`
	Completed    bool   `xml:"Completed"`
}

// user is the response to GetUser, which is what makes the browser consider
// the player signed in.
type user struct {
	XMLName xml.Name `xml:"User"`
	NS      string   `xml:"xmlns,attr"`

	// Id, not UserId. The browser reads this element by exact name, and the
	// name was confirmed by decompiling the page rather than guessed from the
	// template that carries it in its path.
	UserID   string `xml:"Id"`
	UserName string `xml:"UserName"`

	// The browser shows these on the profile page and nothing gates on them.
	// They are synthesised from the PlayStation Network identity: on a console
	// the player has no Ubisoft account unless they linked one, and there is
	// nowhere here to link it to.
	FirstName   string `xml:"FirstName"`
	LastName    string `xml:"LastName"`
	Email       string `xml:"Email"`
	BirthDate   string `xml:"BirthDate"`
	CountryCode string `xml:"CountryCode"`
	Gender      uint32 `xml:"Gender"`

	// IsUplayUser must be true. It is the flag that distinguishes a player
	// with a Uplay account from one who has only ever played offline, and the
	// browser sends the latter to an enrolment flow with nowhere to go.
	IsUplayUser bool `xml:"IsUplayUser"`

	OptInUbisoft    bool `xml:"OptInUbisoft"`
	OptInThirdParty bool `xml:"OptInThirdParty"`

	Profile userProfile `xml:"Profile"`
}

// userProfile is a list of named fields rather than an element per setting.
// The browser walks it and lowercases each Field before comparing, accepting
// only avatar, quote and timezone; anything else it ignores. Sending Avatar and
// Timezone as elements of their own, which is what this was before, produces a
// profile the page reads as empty.
type userProfile struct {
	Entries []userProfileField `xml:"UserProfileData"`
}

type userProfileField struct {
	Field string `xml:"Field"`
	Value string `xml:"Value"`
}

// scalarInt is a bare count, as WCF serialises a primitive return value.
type scalarInt struct {
	XMLName xml.Name `xml:"int"`
	NS      string   `xml:"xmlns,attr"`
	Value   uint32   `xml:",chardata"`
}

// scalarDecimal is a bare balance. The currency is whole units, but the
// contract's type is decimal, so the element is named for it.
type scalarDecimal struct {
	XMLName xml.Name `xml:"decimal"`
	NS      string   `xml:"xmlns,attr"`
	Value   uint32   `xml:",chardata"`
}

// scalarString is a bare string, as WCF serialises a primitive return value.
type scalarString struct {
	XMLName xml.Name `xml:"string"`
	NS      string   `xml:"xmlns,attr"`
	Value   string   `xml:",chardata"`
}

func newScalarInt(v uint32) scalarInt         { return scalarInt{NS: primitiveNS, Value: v} }
func newScalarDecimal(v uint32) scalarDecimal { return scalarDecimal{NS: primitiveNS, Value: v} }
func newScalarString(v string) scalarString   { return scalarString{NS: primitiveNS, Value: v} }

// accountList is the response to the accounts query: the player's one wallet.
type accountList struct {
	XMLName  xml.Name  `xml:"ArrayOfAccount"`
	NS       string    `xml:"xmlns,attr"`
	Accounts []account `xml:"Account"`
}

type account struct {
	AccountType string `xml:"AccountType"`
	Balance     uint32 `xml:"Balance"`
}

// platformList is the response to the platforms query. Only the PS3 exists
// here.
type platformList struct {
	XMLName   xml.Name   `xml:"ArrayOfPlatform"`
	NS        string     `xml:"xmlns,attr"`
	Platforms []platform `xml:"Platform"`
}

type platform struct {
	PlatformCode string `xml:"PlatformCode"`
	PlatformName string `xml:"PlatformName"`
}

// gameList is the response to the games query: the titles the player has
// Uplay data for.
type gameList struct {
	XMLName xml.Name `xml:"ArrayOfGame"`
	NS      string   `xml:"xmlns,attr"`
	Games   []game   `xml:"Game"`
}

type game struct {
	GameCode string `xml:"GameCode"`
	GameName string `xml:"GameName"`
}

// The bootstrap document.
//
// This is the reply to the one call the overlay blocks its whole interface on.
// Its shape was read out of the overlay's own parser rather than recovered from
// the retail service, so a few properties of that parser govern everything
// below. See docs/uplay.md.
//
// Every leaf is element text. Nothing here is ever read as an attribute: the
// five _build* methods that consume this document never touch .attributes at
// all. Lookup is by exact, case-sensitive element name.
//
// Two failure modes are silent and worth naming, because neither produces an
// error anywhere:
//
//   - An empty element reads as undefined rather than "". The collections
//     de-duplicate on Code, so an item with no Code has no identity, and only
//     the first such item in a list survives. A missing Code silently collapses
//     a whole list to one entry.
//   - Only the *first* platform child is read, and its PlatformCode is never
//     compared against anything. So the platform we mean has to be the one we
//     put first, and sending several is a way to be misread rather than a way
//     to be thorough.
type bootstrap struct {
	// The root element's name is never read. This one is ours.
	XMLName xml.Name `xml:"UplayBootstrap"`

	// Balance hangs off the root rather than off User, and is passed through
	// Number(). Leaving it out yields NaN, which then renders as "NaN" and
	// compares false against every price, so it must always be present.
	Balance uint32 `xml:"AccountBalance"`

	Catalog  bootstrapGames   `xml:"UplayGames"`
	Owned    bootstrapOwned   `xml:"Games"`
	Actions  bootstrapActions `xml:"Actions"`
	Rewards  bootstrapRewards `xml:"Rewards"`
	History  bootstrapHistory `xml:"History"`
	UserInfo bootstrapUser    `xml:"User"`
}

type bootstrapGames struct {
	Entries []bootstrapGame `xml:"Game"`
}

// bootstrapGame is the game catalog. Its Code is upper-cased and matched
// against the game code the overlay was configured with, and that match is what
// gives every action and reward a game to belong to: without it the actions and
// rewards pages ask for a game that does not exist and list nothing.
type bootstrapGame struct {
	Code   string           `xml:"Code"`
	Name   string           `xml:"Name"`
	Images []bootstrapImage `xml:"ImagesLocalized>ImageLocalized"`
}

// bootstrapImage carries artwork. Code is a kind rather than an identifier, and
// only two kinds are recognised: "background" and, on a game, "packshot". The
// comparison is case-sensitive everywhere except on a reward, so these are
// written lower case throughout.
type bootstrapImage struct {
	Code string `xml:"Code"`
	URL  string `xml:"Url"`
}

// bootstrapOwned lists the games this player owns. Only Code is read, and it is
// what marks a game as the player's: the counters on the profile page all
// require it, so a game absent from here reports nothing regardless of what the
// player has actually done.
type bootstrapOwned struct {
	Entries []bootstrapOwnedGame `xml:"Game"`
}

type bootstrapOwnedGame struct {
	Code string `xml:"Code"`
}

type bootstrapActions struct {
	Entries []bootstrapAction `xml:"Achievement"`
}

type bootstrapAction struct {
	Code        string                    `xml:"Code"`
	Name        string                    `xml:"Name"`
	Description string                    `xml:"Description"`
	GameCode    string                    `xml:"GameCode"`
	Value       uint32                    `xml:"Value"`
	Images      []bootstrapImage          `xml:"ImagesLocalized>ImageLocalized"`
	Platforms   []bootstrapActionPlatform `xml:"Platforms>AchievementPlatform"`
}

// bootstrapActionPlatform records whether the action is done. Completed is
// compared against the literal "true" and nothing else counts -- not "True",
// not "1" -- which is exactly what Go writes for a bool.
type bootstrapActionPlatform struct {
	PlatformCode string `xml:"PlatformCode"`
	Completed    bool   `xml:"Completed"`

	// SpecificKey is read into a field nothing ever reads back. It is sent
	// because the retail document had it, and costs nothing.
	SpecificKey string `xml:"SpecificKey"`
}

type bootstrapRewards struct {
	Entries []bootstrapReward `xml:"Reward"`
}

type bootstrapReward struct {
	Code           string                    `xml:"Code"`
	Name           string                    `xml:"Name"`
	Description    string                    `xml:"Description"`
	GameCode       string                    `xml:"GameCode"`
	Value          uint32                    `xml:"Value"`
	RewardTypeName string                    `xml:"RewardTypeName"`
	Images         []bootstrapImage          `xml:"ImagesLocalized>ImageLocalized"`
	Platforms      []bootstrapRewardPlatform `xml:"Platforms>RewardPlatformDataContract"`

	// Download is where the reward's payload lives, and it is read only for a
	// reward whose type is Downloadable. It is a pointer so that the element is
	// absent altogether for the rewards that have nothing to download, which is
	// what leaves purchaseUrl undefined on the page -- the state every other
	// reward is already in.
	Download *bootstrapDownload `xml:"DownloadSpecifications,omitempty"`
}

// bootstrapDownload carries one location, not a list.
//
// The page dereferences it as a single child --
// DownloadSpecifications.RewardDownloadSpecification.Localisation -- in the
// same shape as Platforms.RewardPlatformDataContract.
type bootstrapDownload struct {
	Spec bootstrapDownloadSpec `xml:"RewardDownloadSpecification"`
}

type bootstrapDownloadSpec struct {
	Localisation string `xml:"Localisation"`
}

type bootstrapRewardPlatform struct {
	PlatformCode string `xml:"PlatformCode"`
	Purchased    bool   `xml:"Purchased"`
}

type bootstrapHistory struct {
	Entries []bootstrapHistoryEntry `xml:"UserHistory"`
}

// bootstrapHistoryEntry is one line of the units page.
//
// **Code must never be empty.** The list builds each row's drill-in address as
// "/units/" + Code and the detail page looks the row back up by that string. An
// empty element does not read as "": XMLSA.getValue returns nothing at all when
// there is no text node, so the value is undefined, the address becomes
// "/units/undefined", and the detail page renders four fields off a failed
// lookup. See Service.history.
//
// Type selects which catalogue the detail page looks artwork up in --
// "Achievement" the actions, "Reward" the rewards, anything else no artwork --
// and gates nothing else. A comment here used to say the page's two filters
// drop an unrecognised spelling; those filters have no caller.
//
// Beware the two it does recognise: a code missing from the collection does not
// come back empty, it comes back as the *last* entry in that collection, so a
// wrong Type paired with an unknown Code draws some unrelated item's picture.
//
// Value is signed by meaning rather than by field: a purchase spends units and
// is written negative, which is how the page tells a debit from a credit.
//
// PlatformCode and PlatformName are parsed by the client and read by nothing,
// so they are not sent.
type bootstrapHistoryEntry struct {
	Code        string `xml:"Code"`
	Date        string `xml:"Date"`
	Description string `xml:"Description"`
	GameCode    string `xml:"GameCode"`
	GameName    string `xml:"GameName"`
	Name        string `xml:"Name"`
	Type        string `xml:"Type"`
	Value       int32  `xml:"Value"`
}

// bootstrapUser is the player as the overlay's header and profile page show
// them.
//
// On PS3 the display name does not come from UserName -- that field is read
// only on PC. It comes from the console, and only when an ExternalAccount of
// type "psn" is present, so the empty-looking element below is load-bearing.
type bootstrapUser struct {
	ID              string                 `xml:"Id"`
	FirstName       string                 `xml:"FirstName"`
	LastName        string                 `xml:"LastName"`
	Email           string                 `xml:"Email"`
	BirthDate       string                 `xml:"BirthDate"`
	Gender          string                 `xml:"Gender"`
	CountryCode     string                 `xml:"CountryCode"`
	IsUplayUser     bool                   `xml:"IsUplayUser"`
	OptInUbisoft    bool                   `xml:"OptInUbisoft"`
	OptInThirdParty bool                   `xml:"OptInThirdParty"`
	UserName        string                 `xml:"UserName"`
	Profile         []userProfileField     `xml:"Profile>UserProfileData"`
	External        []bootstrapExternalAcc `xml:"ExternalAccounts>ExternalAccount"`
}

type bootstrapExternalAcc struct {
	Type string `xml:"ExternalAccountType"`
}
