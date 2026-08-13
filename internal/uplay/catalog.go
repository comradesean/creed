package uplay

import (
	"encoding/json"
	"fmt"
	"os"
)

// PlatformPS3 is the platform code the PS3 client identifies itself by.
//
// It matters beyond labelling: the game walks the platform list of each reward
// and compares this string, skipping any entry that does not match, so a
// reward carrying the wrong code is invisible to it.
const PlatformPS3 = "PS3"

// AccountTypeUplayPoint is the currency account the overlay asks for.
//
// It is the literal the ActionScript passes as {accountType}: the startup
// sequence calls sendGetVirtualCurrencyAccountBalance with it, and the string
// sits beside that call in the media file. Uplay units are the only currency
// here, so it is also the only account we report.
const AccountTypeUplayPoint = "UplayPoint"

// Catalog is the set of rewards that exist and the actions that pay for them.
//
// This is content, not player data: it says what may be bought and at what
// price, never who owns what. Ownership lives in the player database, because
// the catalog is reloaded from a file at every startup and progress must not
// be.
type Catalog struct {
	Rewards []Reward `json:"rewards"`
	Actions []Action `json:"actions"`
}

// Reward is one purchasable item.
type Reward struct {
	// Code identifies the reward to the game. Five of these are compiled into
	// EBOOT.elf and compared literally, so they are not ours to rename.
	Code string `json:"code"`

	Name        string `json:"name"`
	Description string `json:"description"`

	// TokenCost is the price in Uplay units. The retail service priced these
	// server side and the client never carries a price of its own, so the
	// numbers here are a decision rather than a recovered fact.
	TokenCost uint32 `json:"tokenCost"`

	// RewardTypeName decides whether the reward can be installed, and it is a
	// boolean wearing a label's clothes.
	//
	// "Downloadable" is the only value the overlay ever tests, at four sites in
	// RewardDetailPage and always case-insensitively against that one literal.
	// With it, a purchased reward gets a Download button and installs itself
	// the moment the purchase succeeds; without it the page falls into
	// back-only mode, which is the correct state for a reward the game unlocks
	// from its own code. It groups nothing.
	//
	// The value is echoed to the game as well, over UplayWin.GetRewards. That
	// is safe: EBOOT.elf contains no reward type name at all -- not
	// "Downloadable", "Theme", "Single Player" or "Bonus Location" -- and
	// compares reward *codes*, of which it carries ACBREWARD02 to 06.
	RewardTypeName string `json:"rewardTypeName"`

	// Download is where the payload lives, for a Downloadable reward.
	//
	// "ondisk://" is a prefix the overlay strips before handing the rest to the
	// native bridge as UplayInstallTheme, which reads the file off the disc and
	// passes it to cellGameThemeInstallFromBuffer. So this is a path relative
	// to /dev_bdvd/PS3_GAME/USRDIR/ and not a URL: nothing is fetched, and no
	// route of ours is involved.
	//
	// The prefix must be lower case. The page folds case before deciding
	// whether to draw the button, but the command that acts on the press does a
	// raw indexOf, so a differently-cased prefix draws a button that then routes
	// the press to the PlayStation Store instead.
	Download string `json:"download,omitempty"`

	// GameCode ties the reward to a title.
	GameCode string `json:"gameCode"`

	// Asset names the game data the reward unlocks. Nothing on the wire
	// carries it -- the game maps its own code to its own content -- so it is
	// recorded here only to say what each code was found to stand for.
	Asset string `json:"asset,omitempty"`

	// Image is the thumbnail the overlay shows, as a path under the content
	// mirror. It is a catalog field rather than a rule in code because which
	// artwork belongs to which reward is **not established**: the mirror holds
	// reward1.jpg to reward7.jpg with nothing naming them, so the mapping here
	// is catalog order and no more. Left empty, the reward simply has no
	// picture, which is the honest state and breaks nothing.
	Image string `json:"image,omitempty"`
}

// Action is something a player can do to earn units.
type Action struct {
	Code        string `json:"code"`
	Name        string `json:"name"`
	Description string `json:"description"`

	// Award is how many units completing it pays, once.
	Award uint32 `json:"award"`

	GameCode string `json:"gameCode"`

	// Image is the thumbnail the overlay shows, as a path under the content
	// mirror. No action artwork was mirrored, so this is normally empty.
	Image string `json:"image,omitempty"`
}

// LoadCatalog reads a catalog from a JSON file.
//
// A malformed or missing catalog is fatal at startup rather than tolerated:
// serving an empty reward list looks identical to a player who owns nothing,
// so a silent failure here would be invisible until someone wondered why the
// store was empty.
func LoadCatalog(path string) (*Catalog, error) {
	data, err := os.ReadFile(path)
	if err != nil {
		return nil, fmt.Errorf("uplay: reading the reward catalog: %w", err)
	}

	var c Catalog
	if err := json.Unmarshal(data, &c); err != nil {
		return nil, fmt.Errorf("uplay: parsing %s: %w", path, err)
	}

	seen := map[string]bool{}
	for _, r := range c.Rewards {
		if r.Code == "" {
			return nil, fmt.Errorf("uplay: %s: a reward has no code", path)
		}
		if seen[r.Code] {
			return nil, fmt.Errorf("uplay: %s: duplicate reward code %q", path, r.Code)
		}
		seen[r.Code] = true
	}

	seen = map[string]bool{}
	for _, a := range c.Actions {
		if a.Code == "" {
			return nil, fmt.Errorf("uplay: %s: an action has no code", path)
		}
		if seen[a.Code] {
			return nil, fmt.Errorf("uplay: %s: duplicate action code %q", path, a.Code)
		}
		seen[a.Code] = true
	}
	return &c, nil
}

// Reward returns the catalog entry for a code.
func (c *Catalog) Reward(code string) (Reward, bool) {
	for _, r := range c.Rewards {
		if r.Code == code {
			return r, true
		}
	}
	return Reward{}, false
}

// Action returns the catalog entry for a code.
func (c *Catalog) Action(code string) (Action, bool) {
	for _, a := range c.Actions {
		if a.Code == code {
			return a, true
		}
	}
	return Action{}, false
}
