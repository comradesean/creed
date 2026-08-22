package main

import (
	"encoding/xml"
	"fmt"
	"strings"
)

// The bootstrap document is the one answer the whole overlay is built from:
// _parseData at Main.feu.as:20975 hands it to five builders in a row and every
// page afterwards reads what they produced. A field the builders miss is not a
// blank on a page -- several of them dereference the result without checking
// it, so the movie throws and the overlay stops with nothing drawn.
//
// Element names are matched case-sensitively, because XMLSA looks children up
// by exact name. A document that spells a child differently is, to the movie,
// a document that does not have it.

// node is a parsed XML element, kept as a tree so children can be looked up the
// way XMLSA looks them up.
type node struct {
	Name     string
	Text     string
	Children []*node
}

func (n *node) all(name string) []*node {
	if n == nil {
		return nil
	}
	var out []*node
	for _, c := range n.Children {
		if c.Name == name {
			out = append(out, c)
		}
	}
	return out
}

// child is XMLSA's dotted access: the first child of that exact name, or nil.
func (n *node) child(name string) *node {
	got := n.all(name)
	if len(got) == 0 {
		return nil
	}
	return got[0]
}

// value is getValue(): the element's text, or the empty string where the movie
// would see undefined.
func (n *node) value(path ...string) string {
	cur := n
	for _, p := range path {
		cur = cur.child(p)
		if cur == nil {
			return ""
		}
	}
	return strings.TrimSpace(cur.Text)
}

func (n *node) has(path ...string) bool {
	cur := n
	for _, p := range path {
		cur = cur.child(p)
		if cur == nil {
			return false
		}
	}
	return true
}

func parseXMLTree(data []byte) (*node, error) {
	dec := xml.NewDecoder(strings.NewReader(string(data)))
	var root *node
	stack := []*node{}
	for {
		tok, err := dec.Token()
		if err != nil {
			break
		}
		switch t := tok.(type) {
		case xml.StartElement:
			n := &node{Name: t.Name.Local}
			if len(stack) > 0 {
				parent := stack[len(stack)-1]
				parent.Children = append(parent.Children, n)
			} else {
				root = n
			}
			stack = append(stack, n)
		case xml.EndElement:
			if len(stack) > 0 {
				stack = stack[:len(stack)-1]
			}
		case xml.CharData:
			if len(stack) > 0 {
				stack[len(stack)-1].Text += string(t)
			}
		}
	}
	if root == nil {
		return nil, fmt.Errorf("the document has no root element")
	}
	return root, nil
}

// judgeBootstrap checks a bootstrap document against everything the movie's
// builders require of it.
func judgeBootstrap(rep *Report, body []byte, o *options) {
	root, err := parseXMLTree(body)
	if err != nil {
		rep.Reject(flashSrc("Main.feu.as:20975"), "the bootstrap document does not parse: %v", err)
		return
	}
	// The movie never looks at the root element's name, so it is reported
	// rather than checked.
	rep.Note("bootstrap root element is <%s>; the movie never reads the root's name", root.Name)

	// The five builders read these children of the root by exact name.
	for _, want := range []struct{ name, why string }{
		{"UplayGames", "every game the player may see, and the only place a game's name and art come from"},
		{"Games", "the games the player already bought, marked on top of UplayGames"},
		{"Actions", "the in-game actions that earn tokens"},
		{"Rewards", "what tokens may be spent on"},
		{"History", "the list on the history page"},
		{"User", "the player: name, e-mail, avatar and opt-ins"},
		{"AccountBalance", "the token count shown on every page"},
	} {
		rep.Check(root.child(want.name) != nil, flashSrc("Main.feu.as:20988-21164"),
			"<%s> must be a direct child of the root -- %s", want.name, want.why)
	}

	// AccountBalance is read from the root, not from inside <User>
	// (Main.feu.as:21164 reads _data.AccountBalance). A server that nests it
	// under <User> leaves the player showing zero tokens and every reward
	// unaffordable.
	if root.child("AccountBalance") == nil && root.has("User", "AccountBalance") {
		rep.Reject(flashSrc("Main.feu.as:21164"),
			"<AccountBalance> is inside <User>, but the movie reads it from the root; the player would show no tokens")
	}

	// _buildGameCollection: every <UplayGames><Game> supplies an id and a name.
	games := map[string]bool{}
	for i, g := range gamesOf(root, "UplayGames") {
		code := g.value("Code")
		// The id is upper-cased on the way in, so lookups later are
		// case-insensitive only because of this one call.
		games[strings.ToUpper(code)] = true
		rep.Check(code != "", flashSrc("Main.feu.as:20995"),
			"UplayGames game %d must carry a <Code>, which becomes the id every later lookup uses", i)
		rep.Check(g.value("Name") != "", flashSrc("Main.feu.as:20996"),
			"UplayGames game %d must carry a <Name>, which is the title shown on the blade", i)
	}

	// The game the console is running must be in that list. _buildUserObject
	// reads getGameById(valGameCode).id without checking the lookup found
	// anything (Main.feu.as:21231), so its absence is not a missing title --
	// it throws and the overlay never finishes building.
	rep.Check(games[strings.ToUpper(o.gameCode)], flashSrc("Main.feu.as:21231"),
		"<UplayGames> must hold a game whose <Code> upper-cases to %q; without it _buildUserObject dereferences an undefined game and the overlay stops",
		strings.ToUpper(o.gameCode))

	// The same unchecked dereference again: every <Games><Game> is looked up in
	// the collection built above and written to.
	for i, g := range gamesOf(root, "Games") {
		code := strings.ToUpper(g.value("Code"))
		rep.Check(games[code], flashSrc("Main.feu.as:21034"),
			"Games entry %d (<Code> %q) must also appear in <UplayGames>; otherwise buyByUser is set on an undefined game and the overlay stops", i, code)
	}

	// _buildRewardCollection reads Code for the identifier and Value for the
	// price. Id and TokenCost are not names the movie knows.
	for i, r := range nodesOf(root, "Rewards", "Reward") {
		rep.Check(r.value("Code") != "", flashSrc("Main.feu.as:21118"),
			"reward %d must carry <Code>, the identifier a purchase is made against", i)
		rep.Check(r.value("Value") != "", flashSrc("Main.feu.as:21122"),
			"reward %d must carry <Value>, the token price shown and checked against the balance", i)
		if r.child("Id") != nil || r.child("TokenCost") != nil {
			rep.Note("reward %d also carries <Id> or <TokenCost>; the movie reads neither name", i)
		}
		if p := r.child("Platforms"); p != nil {
			if c := p.child("RewardPlatformDataContract"); c != nil {
				purchased := c.value("Purchased")
				rep.Check(purchased == "" || purchased == "true" || purchased == "false",
					flashSrc("Main.feu.as:21138"),
					"reward %d's <Purchased> must be \"true\" or \"false\"; it is %q, and the movie compares it against \"true\"", i, purchased)
			}
		}
	}

	// _buildActionCollection and _buildUserHistoryCollection read Code and
	// Value the same way.
	for i, a := range nodesOf(root, "Actions", "Achievement") {
		rep.Check(a.value("Code") != "", flashSrc("Main.feu.as:21044"),
			"action %d must carry <Code>, which is what a completion is recorded against", i)
	}

	// _buildUserObject reads these directly, and splits the birth date on "T".
	user := root.child("User")
	if user == nil {
		return
	}
	rep.Check(user.value("Id") != "", flashSrc("Main.feu.as:21153"),
		"<User><Id> must name the player the overlay acts as")
	rep.Check(user.value("Email") != "", flashSrc("Main.feu.as:21160"),
		"<User><Email> must be present; it is shown on the account page")
	birth := user.value("BirthDate")
	rep.Check(strings.Contains(birth, "T"), flashSrc("Main.feu.as:21161"),
		"<User><BirthDate> %q must carry the T separator the movie splits on; without it the whole timestamp is shown as the date", birth)
	for _, flag := range []string{"IsUplayUser", "OptInUbisoft", "OptInThirdParty"} {
		v := user.value(flag)
		rep.Check(v == "" || v == "true" || v == "false", flashSrc("Main.feu.as:21166-21174"),
			"<User><%s> must be \"true\" or \"false\"; it is %q, and the movie compares it against \"true\" and takes anything else as false", flag, v)
	}
}

func gamesOf(root *node, container string) []*node {
	return nodesOf(root, container, "Game")
}

func nodesOf(root *node, container, item string) []*node {
	c := root.child(container)
	if c == nil {
		return nil
	}
	return c.all(item)
}
