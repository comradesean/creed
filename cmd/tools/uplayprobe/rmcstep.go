package main

import (
	"fmt"
	"net"
	"strconv"
	"strings"

	"github.com/comradesean/acb-server/internal/auth"
	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

// The methods this step calls, named here rather than imported so the sequence
// reads as the client's rather than as the server's registration table.
const (
	methodLogin           = 1
	methodRequestTicket   = 3
	methodRegisterEx      = 4
	methodGetAccount      = 3
	methodUplayUnknown11  = 11
	methodUplayGetRewards = 5
)

// stepRMC runs the Rendez-Vous half of the overlay's boot.
//
// The overlay establishes its own identity rather than being handed one: the
// game's launch line carries no login token, so the overlay logs in, asks for a
// ticket to the secure server, and presents it on virtual port 14 -- the port
// the telemetry pseudo-user also happened to use in the sessions then on
// record, which is why a guard treating 14 as telemetry-only once cost the
// overlay its identity.
func stepRMC(rep *Report, st *state) {
	s := rep.Begin("2. Rendez-Vous session")

	authAddr, err := authAddress(st)
	if err != nil {
		s.Fail("%v", err)
		return
	}
	s.Note("authentication server at %s, virtual port %d", authAddr, st.opts.vport)

	// The game parses this URL itself and takes the address field literally, so
	// an address carrying a port would send it to the wrong socket.
	if u, err := qtypes.ParseStationURL(st.sandbox); err == nil && strings.Contains(u.Address(), ":") {
		s.Warn("SandboxUrlPS3 advertises address=%q, which carries a port the address field should not; the game would use it verbatim", u.Address())
	}

	// --- authentication server -------------------------------------------
	ac, err := dial(authAddr, st.opts.rc4Key, uint8(st.opts.vport), st.opts.timeout, s, st.opts.verbose)
	if err != nil {
		s.Fail("%v", err)
		return
	}
	defer ac.Close()

	if err := ac.Handshake(0, nil, nil); err != nil {
		s.Fail("the authentication handshake failed: %v", err)
		return
	}
	s.Check(true, "the authentication server completed the PRUDP handshake")

	// Login(string username)
	s.Sent("Authentication.Login(%q)", st.opts.account)
	msg, err := ac.Call(rmc.ProtoAuthentication, methodLogin, qtypes.NewWriter().String(st.opts.account).Bytes())
	if err != nil {
		s.Fail("Login failed: %v", err)
		return
	}
	login, err := parseLogin(msg)
	if err != nil {
		s.Fail("Login answered something unreadable: %v", err)
		return
	}
	s.Got("Login: result %#08x, principal %d, ticket %d bytes, station %s",
		login.result, login.principal, len(login.ticket), login.station)

	s.Check(msg.Success, "Login succeeded")
	s.Check(login.result == rmc.ResultSuccess, "Login reports ResultSuccess (%#08x)", login.result)
	s.Check(login.principal != 0, "Login assigned a principal: %d", login.principal)
	s.Check(len(login.ticket) > 0, "Login issued a ticket")
	st.principal = login.principal

	secure, err := qtypes.ParseStationURL(login.station)
	if err != nil {
		s.Fail("the secure station URL does not parse: %v", err)
		return
	}
	serverPID := uint32(secure.Int("PID"))
	s.Check(secure.Address() != "" && secure.Port() != 0,
		"the secure station URL names an address and port: %s port %d", secure.Address(), secure.Port())
	s.Check(serverPID != 0, "the secure station URL names the server principal: %d", serverPID)

	// RequestTicket(uint32 source, uint32 target)
	s.Sent("Authentication.RequestTicket(%d, %d)", login.principal, serverPID)
	msg, err = ac.Call(rmc.ProtoAuthentication, methodRequestTicket,
		qtypes.NewWriter().U32(login.principal).U32(serverPID).Bytes())
	if err != nil {
		s.Fail("RequestTicket failed: %v", err)
		return
	}
	r := qtypes.NewReader(msg.Body)
	result, _ := r.U32()
	sealed, err := r.Buffer()
	if err != nil {
		s.Fail("RequestTicket answered something unreadable: %v", err)
		return
	}
	s.Got("RequestTicket: result %#08x, ticket %d bytes", result, len(sealed))
	s.Check(result == rmc.ResultSuccess, "RequestTicket reports ResultSuccess")

	// The client never inspects the ticket, but this tool must: the session key
	// inside is what the CONNECT challenge is encrypted under, and the body is
	// what gets forwarded so the secure server can recover the same key.
	ticket, err := auth.Decode(sealed, login.principal, auth.PasswordPS3NP)
	if err != nil {
		s.Fail("the ticket does not decode under the PS3 password placeholder: %v", err)
		return
	}
	s.Check(true, "the ticket decodes: session key %d bytes, body %d bytes, server principal %d",
		len(ticket.SessionKey), len(ticket.Internal), ticket.ServerPID)
	s.Check(ticket.ServerPID == serverPID,
		"the ticket names the same server principal as the station URL (%d)", serverPID)

	ac.Close()

	// --- secure server ----------------------------------------------------
	if strings.Contains(secure.Address(), ":") {
		s.Warn("the secure station URL advertises address=%q, which carries a port the address field should not", secure.Address())
	}
	secureAddr := net.JoinHostPort(hostOnly(secure.Address()), strconv.Itoa(secure.Port()))
	s.Note("secure server at %s", secureAddr)

	sc, err := dial(secureAddr, st.opts.rc4Key, uint8(st.opts.vport), st.opts.timeout, s, st.opts.verbose)
	if err != nil {
		s.Fail("%v", err)
		return
	}
	defer sc.Close()

	if err := sc.Handshake(login.principal, ticket.Internal, ticket.SessionKey); err != nil {
		s.Fail("the secure handshake failed: %v", err)
		return
	}

	// Secure.RegisterEx(qlist<StationURL> urls, AnyData loginData)
	//
	// The login data is a PlayStation Network ticket, which this tool has none
	// of and the server does not verify. Omitting it exercises the same path
	// with one field less.
	local := qtypes.NewStationURL("prudp")
	local.Set("address", localAddress(sc))
	local.SetInt("port", 0)
	local.SetInt("sid", int(st.opts.vport))
	local.SetInt("type", 3)

	s.Sent("Secure.RegisterEx([%s])", local)
	msg, err = sc.Call(rmc.ProtoSecure, methodRegisterEx,
		qtypes.NewWriter().ListLen(1).StationURL(local).Bytes())
	if err != nil {
		s.Fail("RegisterEx failed: %v", err)
	} else {
		r := qtypes.NewReader(msg.Body)
		result, _ := r.U32()
		connectionID, _ := r.U32()
		public, err := r.String()
		if err != nil {
			s.Fail("RegisterEx answered something unreadable: %v", err)
		} else {
			s.Got("RegisterEx: result %#08x, connection %d, public %s", result, connectionID, public)
			s.Check(result == rmc.ResultSuccess, "RegisterEx reports ResultSuccess")
			s.Check(strings.Contains(public, "address="), "RegisterEx reports the address it saw us on")
		}
	}

	// UbiAccountManagement.GetAccount()
	//
	// This is where the overlay learns the identifier it carries into its REST
	// calls, so a session that reaches here with an all-zeros account is one
	// whose CONNECT never bound an identity.
	s.Sent("UbiAccountManagement.GetAccount()")
	msg, err = sc.Call(rmc.ProtoUbiAccountManagement, methodGetAccount, nil)
	if err != nil {
		s.Fail("GetAccount failed: %v", err)
	} else if acct, err := parseAccount(msg); err != nil {
		s.Fail("GetAccount answered something unreadable: %v", err)
	} else {
		s.Got("GetAccount: id %s, username %q, status %d, exists %t, country %q",
			acct.id, acct.username, acct.status, acct.exists, acct.country)

		s.Check(acct.exists, "the account exists, so the overlay is not sent to enrolment")
		s.Check(acct.status == 2, "the account status is 2 (active), and is %d", acct.status)
		s.Check(acct.username != "", "the account carries a username: %q", acct.username)

		// The identity a ticket carries is a principal and nothing else: the
		// login that named the player happened on the other connection, so the
		// secure port never sees a name and GetAccount falls back to its
		// placeholder. A real console session shows exactly the same thing --
		// the captures answer "Player" too -- so this is reported rather than
		// failed. It is only cosmetic while nothing reads the name; the REST
		// surface takes the player's name from the database instead.
		if acct.username == "Player" {
			s.Warn("GetAccount answers the placeholder username %q rather than %q; a ticket binds a principal but carries no name",
				acct.username, st.opts.account)
		}

		// The identifier is the principal in its first field, so a mismatch
		// means the connection is answering for somebody else -- or for
		// nobody, which is what an unidentified CONNECT looks like.
		if pid, err := principalFromGUID(acct.id); err != nil {
			s.Fail("the account identifier %q is not the expected GUID shape", acct.id)
		} else {
			s.Check(pid == login.principal,
				"the account identifier carries principal %d, the one that logged in (%d)", pid, login.principal)
		}

		// This is the identity the REST step acts under, which is the point of
		// running the two together.
		if st.userID == "" {
			st.userID = acct.id
			s.Note("the REST step will act as {userId} = %s", acct.id)
		}
	}

	// UplayWin method 11, whose return type is unknown. The client accepts an
	// empty body and carries on, so anything but a failure is a pass here.
	s.Sent("UplayWin.11()")
	msg, err = sc.Call(rmc.ProtoUplayWin, methodUplayUnknown11, nil)
	if err != nil {
		s.Fail("UplayWin method 11 failed: %v", err)
	} else {
		s.Got("UplayWin.11: success %t, %d bytes: %x", msg.Success, len(msg.Body), msg.Body)
		s.Check(msg.Success, "UplayWin method 11 answers rather than erroring")
	}

	// UplayWin.GetRewards. The request the game sends is a start index, a
	// count, a sort key and a culture; the answer is the ownership list.
	body := qtypes.NewWriter().U32(0).U32(100).String("Code").String(st.opts.culture).Bytes()
	s.Sent("UplayWin.GetRewards(0, 100, \"Code\", %q)", st.opts.culture)
	msg, err = sc.Call(rmc.ProtoUplayWin, methodUplayGetRewards, body)
	if err != nil {
		s.Fail("GetRewards failed: %v", err)
		return
	}
	s.Check(msg.Success, "GetRewards answers rather than erroring")
	rewards, err := parseRewards(msg.Body)
	if err != nil {
		s.Fail("GetRewards answered something unreadable: %v", err)
		return
	}
	s.Got("GetRewards: %d reward(s)", len(rewards))
	for _, rw := range rewards {
		var plats []string
		for _, p := range rw.platforms {
			plats = append(plats, fmt.Sprintf("%s purchased=%t", p.code, p.purchased))
		}
		s.Note("  %-14s value=%-5d %s  [%s]", rw.code, rw.value, rw.name, strings.Join(plats, ", "))
		// The game reads the platform code, the flag beside it and the reward
		// code, and nothing else. A reward with no platform entry is invisible
		// to it however well formed the rest is.
		s.Check(len(rw.platforms) > 0, "reward %s carries at least one platform entry", rw.code)
	}
}

// authAddress works out where the authentication server is, preferring what the
// online config advertised over anything assumed.
func authAddress(st *state) (string, error) {
	if st.sandbox != "" {
		u, err := qtypes.ParseStationURL(st.sandbox)
		if err != nil {
			return "", fmt.Errorf("SandboxUrlPS3 %q does not parse: %w", st.sandbox, err)
		}
		if u.Address() != "" && u.Port() != 0 {
			return net.JoinHostPort(hostOnly(u.Address()), strconv.Itoa(u.Port())), nil
		}
		return "", fmt.Errorf("SandboxUrlPS3 %q names no address and port", st.sandbox)
	}

	return net.JoinHostPort(hostOnly(st.opts.server), strconv.Itoa(int(st.opts.authPort))), nil
}

// hostOnly drops a port from an address that carries one.
//
// A station URL's address field should be a bare host, since the port is a
// separate parameter. It carries one anyway when the server is told to
// advertise itself as host:port, which is how it has to be run when the HTTP
// listener cannot have port 80. Tolerating it keeps that setup testable; the
// game would not tolerate it, so the RMC step says so.
func hostOnly(addr string) string {
	if h, _, err := net.SplitHostPort(addr); err == nil {
		return h
	}
	return addr
}

func localAddress(c *client) string {
	if a, ok := c.conn.LocalAddr().(*net.UDPAddr); ok {
		return a.IP.String()
	}
	return "0.0.0.0"
}

type loginReply struct {
	result    uint32
	principal uint32
	ticket    []byte
	station   string
}

// parseLogin reads the login response: a result, the caller's principal, the
// ticket, then an RVConnectionData of a station URL, a list of special
// protocols and a URL for them, and finally a return message.
func parseLogin(msg *rmc.Message) (*loginReply, error) {
	r := qtypes.NewReader(msg.Body)
	out := &loginReply{}

	var err error
	if out.result, err = r.U32(); err != nil {
		return nil, fmt.Errorf("reading the result: %w", err)
	}
	if out.principal, err = r.U32(); err != nil {
		return nil, fmt.Errorf("reading the principal: %w", err)
	}
	if out.ticket, err = r.Buffer(); err != nil {
		return nil, fmt.Errorf("reading the ticket: %w", err)
	}
	if out.station, err = r.String(); err != nil {
		return nil, fmt.Errorf("reading the station URL: %w", err)
	}

	n, err := r.ListLen()
	if err != nil {
		return nil, fmt.Errorf("reading the special protocol count: %w", err)
	}
	for i := 0; i < n; i++ {
		if _, err := r.U8(); err != nil {
			return nil, fmt.Errorf("reading special protocol %d: %w", i, err)
		}
	}
	if _, err := r.String(); err != nil {
		return nil, fmt.Errorf("reading the special protocol URL: %w", err)
	}
	if _, err := r.String(); err != nil {
		return nil, fmt.Errorf("reading the return message: %w", err)
	}
	return out, nil
}

type account struct {
	id       string
	username string
	status   uint32
	country  string
	exists   bool
}

func parseAccount(msg *rmc.Message) (*account, error) {
	r := qtypes.NewReader(msg.Body)
	a := &account{}

	var err error
	if a.id, err = r.String(); err != nil {
		return nil, fmt.Errorf("reading the account id: %w", err)
	}
	if a.username, err = r.String(); err != nil {
		return nil, fmt.Errorf("reading the username: %w", err)
	}
	if _, err = r.String(); err != nil { // password, always empty
		return nil, fmt.Errorf("reading the password field: %w", err)
	}
	if a.status, err = r.U32(); err != nil {
		return nil, fmt.Errorf("reading the status: %w", err)
	}
	for _, field := range []string{"missingInfo", "recovering", "pendingDeactivation"} {
		if _, err = r.Bool(); err != nil {
			return nil, fmt.Errorf("reading %s: %w", field, err)
		}
	}
	if _, err = r.String(); err != nil { // email
		return nil, fmt.Errorf("reading the email: %w", err)
	}
	if _, err = r.U64(); err != nil { // date of birth
		return nil, fmt.Errorf("reading the date of birth: %w", err)
	}
	if _, err = r.U32(); err != nil { // gender
		return nil, fmt.Errorf("reading the gender: %w", err)
	}
	if a.country, err = r.String(); err != nil {
		return nil, fmt.Errorf("reading the country: %w", err)
	}
	for _, field := range []string{"optIn", "thirdPartyOptIn"} {
		if _, err = r.Bool(); err != nil {
			return nil, fmt.Errorf("reading %s: %w", field, err)
		}
	}
	for _, field := range []string{"firstName", "lastName", "preferredLanguage"} {
		if _, err = r.String(); err != nil {
			return nil, fmt.Errorf("reading %s: %w", field, err)
		}
	}
	n, err := r.ListLen()
	if err != nil {
		return nil, fmt.Errorf("reading the external account count: %w", err)
	}
	for i := 0; i < n; i++ {
		if _, err := r.U32(); err != nil {
			return nil, fmt.Errorf("reading external account %d: %w", i, err)
		}
		for j := 0; j < 3; j++ {
			if _, err := r.Bool(); err != nil {
				return nil, fmt.Errorf("reading external account %d: %w", i, err)
			}
		}
	}
	if a.exists, err = r.Bool(); err != nil {
		return nil, fmt.Errorf("reading the exists flag: %w", err)
	}
	return a, nil
}

// principalFromGUID recovers the principal the account identifier was built
// from, which is its first field in hex.
func principalFromGUID(id string) (uint32, error) {
	hyphen := strings.IndexByte(id, '-')
	if hyphen <= 0 {
		return 0, fmt.Errorf("no field separator")
	}
	v, err := strconv.ParseUint(id[:hyphen], 16, 32)
	if err != nil {
		return 0, err
	}
	return uint32(v), nil
}

type rmcReward struct {
	code        string
	name        string
	description string
	value       uint32
	rewardType  string
	gameCode    string
	platforms   []rmcRewardPlatform
}

type rmcRewardPlatform struct {
	code      string
	purchased bool
}

func parseRewards(body []byte) ([]rmcReward, error) {
	r := qtypes.NewReader(body)
	n, err := r.ListLen()
	if err != nil {
		return nil, fmt.Errorf("reading the reward count: %w", err)
	}
	if n < 0 || n > 4096 {
		return nil, fmt.Errorf("implausible reward count %d", n)
	}

	out := make([]rmcReward, 0, n)
	for i := 0; i < n; i++ {
		var rw rmcReward
		if rw.code, err = r.String(); err != nil {
			return nil, fmt.Errorf("reward %d code: %w", i, err)
		}
		if rw.name, err = r.String(); err != nil {
			return nil, fmt.Errorf("reward %d name: %w", i, err)
		}
		if rw.description, err = r.String(); err != nil {
			return nil, fmt.Errorf("reward %d description: %w", i, err)
		}
		if rw.value, err = r.U32(); err != nil {
			return nil, fmt.Errorf("reward %d value: %w", i, err)
		}
		if rw.rewardType, err = r.String(); err != nil {
			return nil, fmt.Errorf("reward %d type: %w", i, err)
		}
		if rw.gameCode, err = r.String(); err != nil {
			return nil, fmt.Errorf("reward %d game code: %w", i, err)
		}
		pn, err := r.ListLen()
		if err != nil {
			return nil, fmt.Errorf("reward %d platform count: %w", i, err)
		}
		for j := 0; j < pn; j++ {
			var p rmcRewardPlatform
			if p.code, err = r.String(); err != nil {
				return nil, fmt.Errorf("reward %d platform %d code: %w", i, j, err)
			}
			if p.purchased, err = r.Bool(); err != nil {
				return nil, fmt.Errorf("reward %d platform %d flag: %w", i, j, err)
			}
			rw.platforms = append(rw.platforms, p)
		}
		out = append(out, rw)
	}
	if r.Remaining() != 0 {
		return out, fmt.Errorf("%d bytes left over after %d rewards", r.Remaining(), n)
	}
	return out, nil
}
