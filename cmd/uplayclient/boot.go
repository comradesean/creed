package main

import (
	"encoding/xml"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"strconv"
	"strings"
	"time"

	"github.com/comradesean/acb-server/internal/auth"
	"github.com/comradesean/acb-server/internal/gearbig"
	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

// The overlay's boot, in the order UPlayBrowser.ppu.self performs it.
//
// The Rendez-Vous half is where the ELF-derived judging lives: the replies are
// fed to the same codecs the binary uses, so a reply the overlay would refuse
// is refused here for the reason the binary would give. The HTTP half is judged
// on the file formats alone, and every check there is tagged assumed.

const (
	methodLogin          = 1
	methodRequestTicket  = 3
	methodRegisterEx     = 4
	methodGetAccount     = 3
	methodUplayWin11     = 11
	methodUplayGetReward = 5
)

type bootState struct {
	opts *options

	sandbox string
	pkgBase string
	webBase string

	principal uint32
	accountID string

	// bootstrap is the document the Flash page builds every screen from, kept
	// so the package step and the bridge step can be read together.
	bootstrap []byte
}

// userIDForURL is what the literal "UplayUserId" path segment becomes: the
// account the session logged in as, unless the run asked for the literal the
// Flash side actually emits.
func (s *bootState) userIDForURL() string {
	if s.opts.literalUserID {
		return ""
	}
	if s.opts.userID != "" {
		return s.opts.userID
	}
	return s.accountID
}

func runBoot(o *options) int {
	rep := &Report{}
	st := &bootState{opts: o, sandbox: o.sandbox, pkgBase: o.pkgBase, webBase: o.webBase}

	stepOnlineConfig(rep, st)
	stepSession(rep, st)
	stepPackages(rep, st)
	stepBridgeServices(rep, st)
	return rep.Finish()
}

// stepOnlineConfig fetches the settings the overlay is steered by. Everything
// after it depends on the two values read here, so a config that names neither
// leaves the overlay with nowhere to go.
func stepOnlineConfig(rep *Report, st *bootState) {
	rep.Step("online config")

	if st.sandbox != "" && st.pkgBase != "" && st.webBase != "" {
		rep.Note("every base value was supplied, so the config was not fetched")
		return
	}

	u := "http://" + st.opts.server + "/OnlineConfigService.svc/GetOnlineConfig?onlineConfigID=" +
		url.QueryEscape(st.opts.configID)
	body, err := fetch(u, st.opts.timeout)
	if err != nil {
		rep.Fail("the online config could not be fetched: %v", err)
		return
	}

	var doc struct {
		Settings []struct {
			Key   string `xml:"Key"`
			Value string `xml:"Value"`
		} `xml:"OnlineConfigSetting"`
	}
	if err := xml.Unmarshal(body, &doc); err != nil {
		rep.Fail("the online config is not the XML the overlay parses: %v", err)
		return
	}
	values := map[string]string{}
	for _, s := range doc.Settings {
		values[s.Key] = s.Value
	}

	if st.sandbox == "" {
		st.sandbox = values["SandboxUrlPS3"]
	}
	if st.pkgBase == "" {
		st.pkgBase = values["uplay_PackageBaseUrl"]
	}
	if st.webBase == "" {
		st.webBase = values["uplay_WebServiceBaseUrl"]
	}

	rep.Check(st.sandbox != "", assumed, "the config names SandboxUrlPS3, the station the overlay authenticates against: %q", st.sandbox)
	rep.Check(st.pkgBase != "", assumed, "the config names uplay_PackageBaseUrl, where the overlay's own user interface comes from: %q", st.pkgBase)
	rep.Check(st.webBase != "", assumed, "the config names uplay_WebServiceBaseUrl, which every URL the Flash page composes is built on: %q", st.webBase)
}

// stepSession runs the Rendez-Vous exchange and judges each reply.
func stepSession(rep *Report, st *bootState) {
	rep.Step("Rendez-Vous session")

	authAddr, err := stationAddress(st.sandbox, st.opts.server, int(st.opts.authPort))
	if err != nil {
		rep.Fail("%v", err)
		return
	}
	rep.Note("authentication server at %s, virtual port %d", authAddr, st.opts.vport)

	ac, err := dial(authAddr, st.opts.rc4Key, uint8(st.opts.vport), st.opts.timeout, rep.Note)
	if err != nil {
		rep.Fail("%v", err)
		return
	}
	defer ac.Close()

	if _, err := ac.Handshake(0, nil, nil); err != nil {
		rep.Fail("the authentication handshake failed: %v", err)
		return
	}
	rep.Accept(assumed, "the authentication server completed the PRUDP handshake")

	// Login names the player and is answered with the principal the rest of
	// the session acts as, plus the ticket that gets it onto the secure server.
	msg, err := ac.Call(rmc.ProtoAuthentication, methodLogin, qtypes.NewWriter().String(st.opts.account).Bytes())
	if err != nil {
		rep.Fail("Authentication.Login failed: %v", err)
		return
	}
	r := qtypes.NewReader(msg.Body)
	result, _ := r.U32()
	principal, _ := r.U32()
	_, _ = r.Buffer() // the login ticket, which the overlay forwards untouched
	station, err := r.String()
	if err != nil {
		rep.Fail("Authentication.Login answered something unreadable: %v", err)
		return
	}
	rep.Check(msg.Success && result == rmc.ResultSuccess, assumed, "Authentication.Login reports success (%#08x)", result)
	rep.Check(principal != 0, assumed, "Login assigned the principal the session acts as: %d", principal)
	st.principal = principal

	secure, err := qtypes.ParseStationURL(station)
	if err != nil {
		rep.Fail("the secure station URL does not parse: %v", err)
		return
	}
	serverPID := uint32(secure.Int("PID"))

	msg, err = ac.Call(rmc.ProtoAuthentication, methodRequestTicket,
		qtypes.NewWriter().U32(principal).U32(serverPID).Bytes())
	if err != nil {
		rep.Fail("Authentication.RequestTicket failed: %v", err)
		return
	}
	r = qtypes.NewReader(msg.Body)
	result, _ = r.U32()
	ticketBlob, err := r.Buffer()
	if err != nil {
		rep.Fail("RequestTicket answered something unreadable: %v", err)
		return
	}
	rep.Check(result == rmc.ResultSuccess, assumed, "RequestTicket reports success")

	ticket, err := auth.Decode(ticketBlob, principal, auth.PasswordPS3NP)
	if err != nil {
		rep.Fail("the ticket does not decode: %v", err)
		return
	}
	ac.Close()

	secureAddr := net.JoinHostPort(hostOnly(secure.Address()), strconv.Itoa(secure.Port()))
	rep.Note("secure server at %s", secureAddr)

	sc, err := dial(secureAddr, st.opts.rc4Key, uint8(st.opts.vport), st.opts.timeout, rep.Note)
	if err != nil {
		rep.Fail("%v", err)
		return
	}
	defer sc.Close()

	challengeOK, err := sc.Handshake(principal, ticket.Internal, ticket.SessionKey)
	if err != nil {
		rep.Fail("the secure handshake failed: %v", err)
		return
	}
	// The answer proves the server opened the ticket and recovered the same
	// session key, which is what binds this connection to the player.
	rep.Check(challengeOK, assumed, "the CONNECT challenge came back incremented, so the ticket was opened")

	local := qtypes.NewStationURL("prudp")
	local.Set("address", sc.LocalIP())
	local.SetInt("port", 0)
	local.SetInt("sid", int(st.opts.vport))
	local.SetInt("type", 3)
	if _, err := sc.Call(rmc.ProtoSecure, methodRegisterEx,
		qtypes.NewWriter().ListLen(1).StationURL(local).Bytes()); err != nil {
		rep.Fail("Secure.RegisterEx failed: %v", err)
		return
	}
	rep.Accept(assumed, "Secure.RegisterEx answered")

	// GetAccount is where the overlay learns the identifier its web calls are
	// made under, so an all-zeros answer here is a session with no identity.
	msg, err = sc.Call(rmc.ProtoUbiAccountManagement, methodGetAccount, nil)
	if err != nil {
		rep.Fail("UbiAccountManagement.GetAccount failed: %v", err)
		return
	}
	r = qtypes.NewReader(msg.Body)
	id, err := r.String()
	if err != nil {
		rep.Fail("GetAccount answered something unreadable: %v", err)
		return
	}
	st.accountID = id
	rep.Check(id != "", assumed, "GetAccount named the account the overlay acts as: %s", id)

	// UplayWin method 11, judged with the binary's own codec rather than
	// accepted for arriving.
	//
	// Note what this does not mean: the Flash page makes no network call when
	// the player submits the sign-in form -- it sends UplayUbiSignin over the
	// bridge and waits for the host to answer with UplayLinkAppGoToPage. A
	// spinner that never clears is therefore not evidence about this reply.
	rep.Note("UplayWin reply shapes read from 0x13f390: %s", DescribeUplayWinReply(methodUplayWin11))
	msg, err = sc.Call(rmc.ProtoUplayWin, methodUplayWin11, nil)
	if err != nil {
		rep.Fail("UplayWin method 11 failed: %v", err)
		return
	}
	if !rep.Check(msg.Success, elf("0x13f828"),
		"the reply is a success rather than an error; an error never reaches the parameter walk at 0x13f390") {
		return
	}
	rep.Note("UplayWin.11 reply body (%d bytes): %x", len(msg.Body), msg.Body)
	rep.Verdict(CheckMethod11Reply(msg.Body, st.opts.msgIDPrefix))

	// GetRewards is what the store lists. Its reply is a generated composite
	// this tool does not decode, so its shape is reported and not judged.
	rep.Note("UplayWin reply shapes read from 0x13f390: %s", DescribeUplayWinReply(methodUplayGetReward))
	body := qtypes.NewWriter().U32(0).U32(100).String("Code").String(st.opts.culture).Bytes()
	msg, err = sc.Call(rmc.ProtoUplayWin, methodUplayGetReward, body)
	if err != nil {
		rep.Fail("UplayWin.GetRewards failed: %v", err)
		return
	}
	rep.Check(msg.Success, elf("0x13f828"), "GetRewards is a success rather than an error")
}

// stepPackages fetches the overlay's own user interface. Without it the overlay
// has nothing to draw, however well the session went.
func stepPackages(rep *Report, st *bootState) {
	rep.Step("package download")

	base := st.pkgBase
	if base == "" {
		base = "http://" + st.opts.server + "/u/Uplay/Packages/1.0.1/"
	}
	if !strings.HasSuffix(base, "/") {
		base += "/"
	}

	manifest, err := fetch(base+st.opts.packageName+".pkg", st.opts.timeout)
	if err != nil {
		rep.Fail("the manifest could not be fetched: %v", err)
		return
	}
	rep.Check(len(manifest) > 0, assumed, "%s.pkg is %d bytes", st.opts.packageName, len(manifest))

	payload, err := fetch(base+st.opts.packageName+".pkz.cpf", st.opts.timeout)
	if err != nil {
		rep.Fail("the payload could not be fetched: %v", err)
		return
	}
	inflated, compressed, err := gearbig.Inflate(payload)
	if err != nil {
		rep.Reject(assumed, "%s.pkz.cpf does not inflate: %v", st.opts.packageName, err)
		return
	}
	rep.Check(compressed, assumed, "%s.pkz.cpf is zlib wrapped", st.opts.packageName)

	archive, err := gearbig.Read(inflated)
	if err != nil {
		rep.Reject(assumed, "the inflated payload is not a %s: %v", gearbig.Magic, err)
		return
	}
	rep.Accept(assumed, "the payload is a %s holding %d file(s)", gearbig.Magic, len(archive.Files))

	// Main.feu is the Flash movie the overlay runs; its magic is UEF.
	feu := archive.Find(st.opts.packageName + "/" + st.opts.packageName + ".feu")
	if feu == nil {
		rep.Reject(assumed, "the archive holds no %s/%s.feu, so the overlay has no user interface to run",
			st.opts.packageName, st.opts.packageName)
		return
	}
	rep.Check(len(feu.Data) > 3 && string(feu.Data[:3]) == "UEF", assumed,
		"%s opens with the UEF magic, %d bytes", feu.Name, len(feu.Data))
}

func fetch(u string, timeout time.Duration) ([]byte, error) {
	client := &http.Client{Timeout: timeout}
	resp, err := client.Get(u)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	body, err := readAll(resp)
	if err != nil {
		return nil, err
	}
	if resp.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("%s answered %s", u, resp.Status)
	}
	return body, nil
}

func readAll(resp *http.Response) ([]byte, error) { return io.ReadAll(resp.Body) }

// stationAddress works out where to authenticate, preferring what the config
// advertised over anything assumed.
func stationAddress(sandbox, server string, fallbackPort int) (string, error) {
	if sandbox != "" {
		u, err := qtypes.ParseStationURL(sandbox)
		if err != nil {
			return "", fmt.Errorf("SandboxUrlPS3 %q does not parse: %w", sandbox, err)
		}
		if u.Address() != "" && u.Port() != 0 {
			return net.JoinHostPort(hostOnly(u.Address()), strconv.Itoa(u.Port())), nil
		}
		return "", fmt.Errorf("SandboxUrlPS3 %q names no address and port", sandbox)
	}
	return net.JoinHostPort(hostOnly(server), strconv.Itoa(fallbackPort)), nil
}

// hostOnly drops a port from an address that should carry only a host.
func hostOnly(addr string) string {
	if h, _, err := net.SplitHostPort(addr); err == nil {
		return h
	}
	return addr
}
