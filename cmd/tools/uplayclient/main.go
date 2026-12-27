// Command uplayclient answers one question: would the real Uplay browser accept
// what this server just said?
//
// It is not a server test. Where cmd/tools/uplayprobe reads a reply and reports what
// is in it, this tool feeds the reply to the same decoding steps the real
// client performs, and fails where the client fails, citing what made the
// decision.
//
// The reference binary is
//
//	PS3_GAME/USRDIR/UPlayBrowser.ppu.elf   (AC Brotherhood, BLUS30537)
//
// The client has two layers and this tool replicates both.
//
// The native layer is the ELF: PRUDP, RMC and the package download. The user
// interface layer is Flash -- Main/Main.feu inside the package archive -- and it
// never touches the network. It reaches the native host over an injected
// bridge, Send(cmd, args...) outbound and ExtendedEvents.<Name>.onEvent(...)
// inbound, and the host does the HTTP for it. So the Flash movie, not the ELF,
// is the authority on the web surface: it composes every URL, it generates the
// request identifier, and it decides which replies count.
//
// One consequence worth stating plainly: pressing sign-in sends
// UplayUbiSignin(email, password) over the bridge and nothing else. There is no
// HTTP and no RMC on that path, so a spinner that never clears is not evidence
// about any network reply -- it means the host never answered with
// UplayLinkAppGoToPage.
//
// Checks are tagged by where they were read. "elf 0xNNNN" is an address in the
// binary; "flash Main.feu.as:NNNN" is a line in the decompiled movie;
// "assumed" is this tool's own and says nothing about the console.
//
// Three modes:
//
//	uplayclient -server 127.0.0.1
//	    Walk the whole boot -- online config, the Rendez-Vous session through
//	    UplayWin method 11, the package download, then the bridge-driven web
//	    services with correctly-shaped request identifiers -- and report
//	    ACCEPT or REJECT for each step. Exits non-zero if anything rejected.
//
//	uplayclient -check 05004d61696e00
//	    Judge a candidate UplayWin method 11 reply body without a server. This
//	    is the fast loop: a shape can be tried in a second rather than by
//	    booting the game.
//
//	uplayclient -bootstrap saved.xml
//	    Judge a saved bootstrap document against everything the movie's five
//	    builders read out of it, including the two places where a missing
//	    element makes the movie throw rather than draw a blank.
//
// What the binary says about method 11, and where it says it:
//
//	0x13f0b0   the overlay's UplayWin protocol object is constructed
//	0x4a8a88   its vtable; slot 23 is 0x13f390
//	0x13f390   walks a reply's parameters, selecting on the method number with
//	           0x8000 set; only 0x8001..0x800E have arms
//	0x13f828   anything else returns error 0x80010002
//	0x13f660   method 11's arm: exactly one parameter, one element
//	0x3046c0   that parameter's codec, which is the String codec
//
// So a method 11 reply carries one String and nothing else.
package main

import (
	"encoding/hex"
	"flag"
	"fmt"
	"os"
	"strings"
	"time"
)

type options struct {
	server   string
	authPort uint
	rc4Key   string
	account  string
	configID string

	sandbox string
	pkgBase string
	webBase string

	culture     string
	packageName string

	// The values the Flash page substitutes into the URLs it composes.
	platform  string
	gameCode  string
	maxRows   int
	startRow  int
	secureURL string

	// userID replaces the literal "UplayUserId" path segment; literalUserID
	// keeps it, which is what the Flash side emits.
	userID        string
	literalUserID bool

	// bootstrapFile judges a saved bootstrap document with no server involved.
	bootstrapFile string

	vport   uint
	timeout time.Duration

	check  string
	method uint
	// msgIDPrefix tests the reading in which the reply body opens with the
	// 32-bit selector 0x13f3b4 reads. See CheckMethod11Reply for why this is
	// a question the binary did not settle.
	msgIDPrefix bool
}

func main() {
	var o options
	flag.StringVar(&o.server, "server", "127.0.0.1", "server address for HTTP, host or host:port")
	flag.UintVar(&o.authPort, "auth-port", 21030, "UDP port of the authentication server, used when the config names no station")
	flag.StringVar(&o.rc4Key, "rc4-key", "CD&ML", "RC4 key for secure-stream payloads")
	flag.StringVar(&o.account, "account", "playerseven", "account name to log in as")
	flag.StringVar(&o.configID, "config-id", "d2f9d73de80e4e10971ff979e9d25649", "onlineConfigID the overlay sends")
	flag.StringVar(&o.sandbox, "sandbox", "", "override SandboxUrlPS3 instead of taking it from the online config")
	flag.StringVar(&o.pkgBase, "package-base", "", "override uplay_PackageBaseUrl")
	flag.StringVar(&o.webBase, "web-base", "", "override uplay_WebServiceBaseUrl, which every URL the Flash page composes is built on")
	flag.StringVar(&o.platform, "platform", "PS3", "platform code the Flash page substitutes into its URLs")
	flag.StringVar(&o.gameCode, "game-code", "ACB", "valGameCode; the bootstrap document must list a game whose Code upper-cases to this or the movie throws")
	flag.IntVar(&o.maxRows, "max-rows", 500, "valMaximumRows, the history page size the Flash page asks for")
	flag.IntVar(&o.startRow, "start-row", 0, "valStartRowIndex, the history offset the Flash page asks for")
	flag.StringVar(&o.userID, "user", "", "what the literal \"UplayUserId\" path segment becomes; empty uses the account the RMC session logged in as")
	flag.BoolVar(&o.literalUserID, "literal-userid", false, "send the \"UplayUserId\" segment verbatim, which is what the Flash side emits before the host touches it")
	flag.StringVar(&o.secureURL, "secure-url", "", "a URL to run through GetSecureURL; empty skips that call")
	flag.StringVar(&o.bootstrapFile, "bootstrap", "", "judge this saved bootstrap XML document instead of contacting a server")
	flag.StringVar(&o.culture, "culture", "en-US", "culture the reward list is asked for in")
	flag.StringVar(&o.packageName, "package", "Main", "startup package, which names the manifest, the payload and the movie inside it")
	flag.UintVar(&o.vport, "vport", 14, "virtual port to run on; captures show the overlay on 14 and the game usually on 15, but either number works -- they are per-boot choices, not roles")
	flag.DurationVar(&o.timeout, "timeout", 10*time.Second, "per-request timeout")

	flag.StringVar(&o.check, "check", "", "judge this hex reply body instead of contacting a server; spaces are ignored, and an empty body is written as \"-\"")
	flag.UintVar(&o.method, "method", 11, "the UplayWin method -check judges a reply for")
	flag.BoolVar(&o.msgIDPrefix, "msgid-prefix", false, "read the body as opening with the 32-bit selector 0x13f3b4 reads, rather than with the parameter itself")
	flag.Parse()

	if o.check != "" {
		os.Exit(runCheck(&o))
	}
	if o.bootstrapFile != "" {
		os.Exit(runBootstrapCheck(&o))
	}
	os.Exit(runBoot(&o))
}

// runBootstrapCheck judges a saved bootstrap document against everything the
// Flash page's builders require of it, with no server involved.
func runBootstrapCheck(o *options) int {
	body, err := os.ReadFile(o.bootstrapFile)
	if err != nil {
		fmt.Fprintf(os.Stderr, "%v\n", err)
		return 2
	}
	rep := &Report{}
	rep.Step("bootstrap document")
	judgeBootstrap(rep, body, o)
	return rep.Finish()
}

// runCheck judges a candidate reply body with no server involved.
func runCheck(o *options) int {
	text := strings.NewReplacer(" ", "", "\t", "", "\n", "", "-", "").Replace(o.check)
	body, err := hex.DecodeString(text)
	if err != nil {
		fmt.Fprintf(os.Stderr, "the -check body is not hex: %v\n", err)
		return 2
	}

	fmt.Printf("UplayWin %s\n", DescribeUplayWinReply(uint32(o.method)))
	fmt.Printf("candidate reply body, %d bytes: %x\n\n", len(body), body)

	if o.method != 11 {
		// Only method 11's codec has been read out of the binary. Saying so is
		// the whole point; a guess here would be worse than no answer.
		fmt.Println("REJECT: this tool decodes only method 11's reply; the codec for this method has not been read out of the binary")
		return 2
	}

	v := CheckMethod11Reply(body, o.msgIDPrefix)
	fmt.Println(v.String())
	if !v.Accepted {
		return 1
	}
	return 0
}
