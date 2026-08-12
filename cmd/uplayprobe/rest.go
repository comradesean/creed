package main

import (
	"encoding/xml"
	"fmt"
	"net/url"
	"strconv"
	"strings"
)

// The profile services surface, as recovered from the disc-era client's
// g_uriTemplateList. Every template is relative to uplay_WebServiceBaseUrl with
// the XML/ the client appends, and the whole table is in docs/uplay.md.
//
// The package-era client the overlay actually loads does not use these -- its
// endpoints are assembled at runtime through URLMap -- so exercising them here
// is a test of the service, not a reproduction of a live client's traffic. It
// is still the only executable description of the API the server implements.

// contractNS and primitiveNS are the two namespaces WCF responses carry:
// complex types the service's own, bare scalars the serializer's.
const (
	contractNS  = "http://schemas.datacontract.org/2004/07/Ubisoft.OBD.ProfileServicesFacade.DataContracts"
	primitiveNS = "http://schemas.microsoft.com/2003/10/Serialization/"
)

// call is one template to exercise.
type call struct {
	// Name is the client function the template belongs to.
	Name string

	// Path is the template with its parameters already substituted.
	Path string

	// Post makes this a POST carrying these parameters.
	Post url.Values

	// Root is the element the response must be, which is how a handler that
	// answered the wrong route is caught: a 200 carrying the wrong document is
	// a failure the client would see as missing data.
	Root string

	// Scalar marks a bare value, whose text must parse as a number.
	Scalar bool

	// Optional marks a template the server is not known to answer. It warns
	// rather than fails, so the run still reports the gap without turning a
	// documented-but-unimplemented call into a red build.
	Optional bool

	// Check is an extra assertion on the parsed document.
	Check func(s *Step, body []byte)
}

// stepREST exercises the profile services.
func stepREST(rep *Report, f *fetcher, st *state) {
	s := rep.Begin("6. profile services REST")

	user := st.userID
	if user == "" {
		// Without an RMC session there is no GUID to carry, so use the
		// principal the account name would be given. The server accepts a bare
		// decimal as well as the GUID.
		user = "0"
		s.Note("no user identifier was established; using %q", user)
	}
	s.Note("acting as {userId} = %s", user)

	base := join(st.webBase, "XML/")
	s.Note("templates resolve against %s", base)

	for _, c := range restCalls(st, user) {
		exercise(rep, s, f, base, c)
	}

	if st.opts.buy != "" {
		buyReward(rep, s, f, base, st, user)
	}
	if st.opts.complete != "" {
		completeAction(rep, s, f, base, st, user)
	}
}

// query builds the parameter string the client sends on its list calls. The
// templates carry them empty, which is what the overlay sends when it is not
// filtering, so send them the same way.
func query(st *state, extra ...string) string {
	v := url.Values{}
	v.Set("pCode", st.opts.platform)
	v.Set("gCode", st.opts.gameCode)
	v.Set("sort", "")
	v.Set("max", "")
	v.Set("start", "")
	for i := 0; i+1 < len(extra); i += 2 {
		v.Set(extra[i], extra[i+1])
	}
	return "?" + v.Encode()
}

// countQuery is the shorter parameter set the Count templates carry.
func countQuery(st *state) string {
	v := url.Values{}
	v.Set("pCode", st.opts.platform)
	v.Set("gCode", st.opts.gameCode)
	return "?" + v.Encode()
}

func restCalls(st *state, user string) []call {
	culture := st.opts.culture
	list := []call{
		{Name: "GetUser", Path: user + "/", Root: "User", Check: checkUser},
		{Name: "GetUserProfile", Path: user + "/Profile", Root: "User"},
		{Name: "GetUserProfileFields", Path: "ProfileFields", Root: "ArrayOfProfileField"},

		{Name: "GetVirtualCurrencyAccounts", Path: user + "/Accounts/", Root: "ArrayOfAccount"},
		{Name: "GetVirtualCurrencyUserBalance", Path: user + "/Accounts/Balance/", Root: "decimal", Scalar: true},
		{Name: "GetVirtualCurrencyAccountBalance", Path: user + "/Accounts/Balance/UplayPoint/", Root: "decimal", Scalar: true},
		{Name: "GetVirtualCurrencyAccountId", Path: user + "/Accounts/Id/UplayPoint/", Root: "string"},

		{Name: "GetPlatforms1", Path: user + "/Platforms/" + culture + "/", Root: "ArrayOfPlatform"},
		{Name: "GetPlatforms2", Path: "Platforms/" + culture + "/", Root: "ArrayOfPlatform"},
		{Name: "GetGames1", Path: user + "/Games/" + culture + "/" + countQuery(st), Root: "ArrayOfGame"},
		{Name: "GetGames2", Path: "Games/" + culture + "/" + countQuery(st), Root: "ArrayOfGame"},
	}

	// Actions and rewards have the same nine shapes each, and the server routes
	// them by the same rules, so build them the same way.
	for _, g := range []struct {
		kind, root, countRoot, filter string
	}{
		{"Actions", "ArrayOfAchievement", "int", "Completed"},
		{"Rewards", "ArrayOfReward", "int", "Purchased"},
	} {
		k, root := g.kind, g.root
		list = append(list,
			call{Name: "Get" + k, Path: user + "/" + k + "/" + culture + "/" + query(st), Root: root, Check: checkList(k)},
			call{Name: "Get" + k + g.filter, Path: user + "/" + k + "/" + g.filter + "/" + culture + "/" + query(st), Root: root},
			call{Name: "GetAll" + k, Path: user + "/" + k + "/All/" + culture + "/" + query(st), Root: root},
			call{Name: "Get" + k + "ForAllGames", Path: k + "/" + culture + "/" + query(st), Root: root},
			call{Name: "Get" + k + "Count", Path: user + "/" + k + "/Count/" + countQuery(st), Root: "int", Scalar: true},
			call{Name: "Get" + k + g.filter + "Count", Path: user + "/" + k + "/" + g.filter + "/Count/" + countQuery(st), Root: "int", Scalar: true},
			call{Name: "GetAll" + k + "Count", Path: user + "/" + k + "/All/Count/" + countQuery(st), Root: "int", Scalar: true},
			call{Name: "Get" + k + "ForAllGamesCount", Path: k + "/Count/" + countQuery(st), Root: "int", Scalar: true},
		)
	}

	return append(list,
		call{Name: "GetUserHistory", Path: user + "/History/" + culture + "/" + query(st), Root: "ArrayOfUserHistory"},
		call{Name: "WelcomeUser", Path: user + "/WelcomeUser/" + culture + "/" + countQuery(st), Root: "ArrayOfWelcomeMessage"},
		call{Name: "GetSecureUrl", Path: "GetSecureURL/?url=" + url.QueryEscape("http://example.invalid/asset.jpg"), Root: "string"},

		// The two profile writes. They are in the recovered template table but
		// the server routes neither, so they are marked optional: the overlay
		// only reaches them from a profile page it has never got as far as
		// showing, and failing the run for them would hide everything else.
		call{Name: "EditUserProfile", Path: user + "/Profile/", Post: url.Values{"avatar": {""}}, Optional: true},
		call{Name: "UpdateUser", Path: user + "/UserInfos", Post: url.Values{"countryCode": {"US"}}, Optional: true},
	)
}

// exercise issues one template and checks the answer.
func exercise(rep *Report, s *Step, f *fetcher, base string, c call) {
	var (
		resp *response
		err  error
	)
	if c.Post != nil {
		resp, err = f.PostForm(s, base+c.Path, c.Post)
	} else {
		resp, err = f.Get(s, base+c.Path)
	}
	if err != nil {
		s.Fail("%s: the request failed: %v", c.Name, err)
		return
	}

	if resp.Status != 200 {
		if c.Optional {
			s.Warn("%s is documented but the server answers %d", c.Name, resp.Status)
			return
		}
		s.Fail("%s: status %d, want 200", c.Name, resp.Status)
		return
	}
	resp.CheckLength(s)
	rep.Dump(c.Name, resp.Body)

	root, ns, err := rootElement(resp.Body)
	if err != nil {
		s.Fail("%s: the response is not well-formed XML: %v", c.Name, err)
		return
	}
	if c.Root == "" {
		// A template with no expected root is one nobody has seen answered.
		// Report what came back rather than judging it.
		s.Note("%s answers <%s>", c.Name, root)
		return
	}
	if !s.Check(root == c.Root, "%s answers <%s>, and answered <%s>", c.Name, c.Root, root) {
		return
	}

	// WCF puts complex types in the contract namespace and bare scalars in the
	// serializer's. The client does not check, but a response in the wrong one
	// is a sign the wrong writer produced it.
	want := contractNS
	if c.Scalar || c.Root == "string" {
		want = primitiveNS
	}
	if ns != want {
		s.Warn("%s carries namespace %q, expected %q", c.Name, ns, want)
	}

	if c.Scalar {
		var v struct {
			Value string `xml:",chardata"`
		}
		if err := xml.Unmarshal(resp.Body, &v); err == nil {
			if _, err := strconv.ParseFloat(strings.TrimSpace(v.Value), 64); err != nil {
				s.Fail("%s: %q is not a number", c.Name, v.Value)
			} else {
				s.Note("%s = %s", c.Name, strings.TrimSpace(v.Value))
			}
		}
	}

	if c.Check != nil {
		c.Check(s, resp.Body)
	}
}

// checkUser asserts what the client requires of the user document.
func checkUser(s *Step, body []byte) {
	var u struct {
		UserID      string `xml:"UserId"`
		UserName    string `xml:"UserName"`
		BirthDate   string `xml:"BirthDate"`
		IsUplayUser bool   `xml:"IsUplayUser"`
	}
	if err := xml.Unmarshal(body, &u); err != nil {
		s.Fail("GetUser: the document does not decode: %v", err)
		return
	}
	// IsUplayUser false sends the client into an enrolment flow with nowhere
	// to go, so it is the one field on this document that is load bearing.
	s.Check(u.IsUplayUser, "GetUser reports IsUplayUser")
	s.Check(u.UserName != "", "GetUser carries a user name: %q", u.UserName)
	s.Check(u.BirthDate != "", "GetUser carries a birth date, which the age gate needs: %q", u.BirthDate)
}

// checkList reports what came back in a list, and checks the one field pair the
// game reads: a platform code and the flag beside it.
func checkList(kind string) func(*Step, []byte) {
	return func(s *Step, body []byte) {
		type platform struct {
			PlatformCode string `xml:"PlatformCode"`
			Purchased    bool   `xml:"Purchased"`
			Completed    bool   `xml:"Completed"`
		}
		var doc struct {
			Items []struct {
				Code      string     `xml:"Code"`
				Name      string     `xml:"Name"`
				Value     uint32     `xml:"Value"`
				Platforms []platform `xml:"Platforms>RewardPlatformDataContract"`
				Actions   []platform `xml:"Platforms>AchievementPlatform"`
			} `xml:",any"`
		}
		if err := xml.Unmarshal(body, &doc); err != nil {
			s.Fail("%s: the list does not decode: %v", kind, err)
			return
		}

		s.Note("%s: %d entries", kind, len(doc.Items))
		for _, it := range doc.Items {
			plats := it.Platforms
			state := "purchased"
			if kind == "Actions" {
				plats = it.Actions
				state = "completed"
			}
			var flags []string
			for _, p := range plats {
				flag := p.Purchased || p.Completed
				flags = append(flags, fmt.Sprintf("%s %s=%t", p.PlatformCode, state, flag))
			}
			s.Note("  %-14s %-40s value=%d  %s", it.Code, it.Name, it.Value, strings.Join(flags, ", "))
			if len(plats) == 0 {
				s.Fail("%s: %s carries no platform entry, so nothing can read its state", kind, it.Code)
			}
		}
	}
}

// buyReward exercises the one write the overlay makes that changes the game's
// behaviour: a purchase here is what the game reads back over RMC at its next
// boot.
func buyReward(rep *Report, s *Step, f *fetcher, base string, st *state, user string) {
	before := readBalance(s, f, base, user)

	resp, err := f.PostForm(s, base+user+"/Rewards/"+st.opts.platform, url.Values{"rewardCode": {st.opts.buy}})
	if err != nil {
		s.Fail("BuyReward: the request failed: %v", err)
		return
	}
	rep.Dump("BuyReward", resp.Body)

	switch resp.Status {
	case 200:
		root, _, err := rootElement(resp.Body)
		if err != nil {
			s.Fail("BuyReward: the response is not well-formed XML: %v", err)
			return
		}
		s.Check(root == "decimal", "BuyReward answers the new balance as <decimal>, and answered <%s>", root)

		after := readBalance(s, f, base, user)
		s.Note("balance %d -> %d", before, after)
		s.Check(after <= before, "the purchase did not increase the balance")

		// Buying again must not charge twice: the overlay repeats a purchase
		// it did not see acknowledged.
		if _, err := f.PostForm(s, base+user+"/Rewards/"+st.opts.platform, url.Values{"rewardCode": {st.opts.buy}}); err == nil {
			again := readBalance(s, f, base, user)
			s.Check(again == after, "buying the same reward twice does not charge twice (%d then %d)", after, again)
		}
	case 402:
		s.Note("BuyReward: not enough units, which is an answer rather than a fault")
	case 404:
		s.Fail("BuyReward: %s is not in the catalog, or the player is unknown to the database", st.opts.buy)
	default:
		s.Fail("BuyReward: status %d", resp.Status)
	}
}

// completeAction exercises the action write, which credits units.
func completeAction(rep *Report, s *Step, f *fetcher, base string, st *state, user string) {
	before := readBalance(s, f, base, user)

	path := base + user + "/Actions/" + st.opts.platform + "/" + st.opts.culture
	resp, err := f.PostForm(s, path, url.Values{"achievementCode": {st.opts.complete}})
	if err != nil {
		s.Fail("SetAchievementCompleted: the request failed: %v", err)
		return
	}
	rep.Dump("SetAchievementCompleted", resp.Body)

	if !s.Check(resp.Status == 200, "SetAchievementCompleted returns 200, and returned %d", resp.Status) {
		return
	}
	after := readBalance(s, f, base, user)
	s.Note("balance %d -> %d", before, after)
	s.Check(after >= before, "completing an action did not cost the player units")

	// Completing twice must not pay twice, which is the whole reason the
	// completion is recorded rather than just credited.
	if _, err := f.PostForm(s, path, url.Values{"achievementCode": {st.opts.complete}}); err == nil {
		again := readBalance(s, f, base, user)
		s.Check(again == after, "completing the same action twice pays once (%d then %d)", after, again)
	}
}

func readBalance(s *Step, f *fetcher, base, user string) uint64 {
	resp, err := f.Get(s, base+user+"/Accounts/Balance/")
	if err != nil || resp.Status != 200 {
		return 0
	}
	var v struct {
		Value string `xml:",chardata"`
	}
	if err := xml.Unmarshal(resp.Body, &v); err != nil {
		return 0
	}
	n, _ := strconv.ParseUint(strings.TrimSpace(v.Value), 10, 64)
	return n
}

// rootElement returns the name and namespace of a document's root.
func rootElement(body []byte) (string, string, error) {
	dec := xml.NewDecoder(strings.NewReader(string(body)))
	for {
		tok, err := dec.Token()
		if err != nil {
			return "", "", err
		}
		if start, ok := tok.(xml.StartElement); ok {
			return start.Name.Local, start.Name.Space, nil
		}
	}
}
