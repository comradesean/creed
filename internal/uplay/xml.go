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

// Several element names below are sent under more than one spelling: Code and
// Id for a reward's identity, Value and TokenCost for its price. The
// ActionScript reads each of these through a string constant that its bytecode
// shares with an earlier use, so the name did not survive extraction the way
// the others did. Sending both spellings costs a few bytes and means the first
// live run works; the unread one should be deleted once a capture says which it
// is. See docs/uplay.md.

// rewardList is the response to any of the reward queries.
type rewardList struct {
	XMLName xml.Name `xml:"ArrayOfReward"`
	NS      string   `xml:"xmlns,attr"`
	Rewards []reward `xml:"Reward"`
}

type reward struct {
	Code           string `xml:"Code"`
	ID             string `xml:"Id"`
	Name           string `xml:"Name"`
	Description    string `xml:"Description"`
	GameCode       string `xml:"GameCode"`
	RewardTypeName string `xml:"RewardTypeName"`
	Value          uint32 `xml:"Value"`
	TokenCost      uint32 `xml:"TokenCost"`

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
	ID          string `xml:"Id"`
	Name        string `xml:"Name"`
	Description string `xml:"Description"`
	GameCode    string `xml:"GameCode"`
	Value       uint32 `xml:"Value"`
	TokenValue  uint32 `xml:"TokenValue"`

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

	UserID   string `xml:"UserId"`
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

type userProfile struct {
	Avatar   string `xml:"Avatar"`
	Timezone string `xml:"Timezone"`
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

func newScalarInt(v uint32) scalarInt         { return scalarInt{NS: primitiveNS, Value: v} }
func newScalarDecimal(v uint32) scalarDecimal { return scalarDecimal{NS: primitiveNS, Value: v} }
