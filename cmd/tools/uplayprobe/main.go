// Command uplayprobe impersonates the Uplay browser overlay against this
// server, so its behaviour can be checked in seconds rather than by booting the
// game under an emulator and clicking through the store.
//
// It walks the same sequence UPlayBrowser.ppu.self does, in the same order:
//
//  1. GET /OnlineConfigService.svc/GetOnlineConfig -- learn the base URLs
//  2. a Quazal PRUDP/RMC session: Login, RequestTicket, CONNECT with the
//     ticket, Secure.RegisterEx, UbiAccountManagement.GetAccount,
//     UplayWin method 11, UplayWin.GetRewards
//  3. GET <PackageBaseUrl>Main.pkg -- the manifest
//  4. GET <PackageBaseUrl>Main.pkz.cpf -- the zlib-wrapped GEAR BigFile
//  5. GET <DynContentBaseUrl>UPlay10/Localized/en-us.xml and Games/Common/iconList.xml
//  6. the profile services REST templates under <WebServiceBaseUrl>XML/
//
// Each step says what it sent, what came back, and passes or fails the checks
// the real client would make. The process exits non-zero if any selected step
// failed, so this works as a regression test.
//
// Steps can be selected individually: -steps=rest exercises the profile
// services without a Rendez-Vous session, which is what makes the store
// testable while the RMC side is being changed.
package main

import (
	"flag"
	"fmt"
	"os"
	"strings"
	"time"
)

// stepNames are the selectable steps, in the order the client performs them.
var stepNames = []string{"config", "rmc", "manifest", "package", "content", "rest"}

type options struct {
	server   string
	authPort uint
	rc4Key   string
	account  string
	userID   string

	configID  string
	psnTicket string

	// Base URLs. Each is discovered from the online config when the config
	// step runs, and can be overridden so a single step can be run alone.
	webBase string
	pkgBase string
	dynBase string
	sandbox string

	culture  string
	platform string
	gameCode string

	packageName string

	buy      string
	complete string

	vport   uint
	timeout time.Duration
	steps   string
	strict  bool
	verbose bool
}

func main() {
	var o options
	flag.StringVar(&o.server, "server", "127.0.0.1", "server address for HTTP, host or host:port")
	flag.UintVar(&o.authPort, "auth-port", 21030, "UDP port of the authentication server")
	flag.StringVar(&o.rc4Key, "rc4-key", "CD&ML", "RC4 key for secure-stream payloads")
	flag.StringVar(&o.account, "account", "comradesean", "account name to log in as over RMC")
	flag.StringVar(&o.userID, "user", "", "the {userId} the REST calls carry; empty uses the account GUID the RMC session obtained, or -account's principal")
	flag.StringVar(&o.configID, "config-id", "d2f9d73de80e4e10971ff979e9d25649", "onlineConfigID the client sends")
	flag.StringVar(&o.psnTicket, "psn-ticket", "", "base64 psnTicket query parameter; empty sends a placeholder, as the server does not read it")

	flag.StringVar(&o.webBase, "web-base", "", "override uplay_WebServiceBaseUrl instead of taking it from the online config")
	flag.StringVar(&o.pkgBase, "package-base", "", "override uplay_PackageBaseUrl")
	flag.StringVar(&o.dynBase, "dyn-base", "", "override uplay_DynContentBaseUrl")
	flag.StringVar(&o.sandbox, "sandbox", "", "override SandboxUrlPS3, the Rendez-Vous station URL")

	flag.StringVar(&o.culture, "culture", "en-US", "culture name in the REST templates")
	flag.StringVar(&o.platform, "platform", "PS3", "platform code")
	flag.StringVar(&o.gameCode, "game-code", "", "game code sent as gCode; empty omits it, as the overlay does when it has none")
	flag.StringVar(&o.packageName, "package", "Main", "StartupPackage, which names both the manifest and the payload")

	flag.StringVar(&o.buy, "buy", "", "reward code to purchase, exercising the POST path; empty skips it")
	flag.StringVar(&o.complete, "complete", "", "action code to mark completed, exercising the POST path; empty skips it")

	flag.UintVar(&o.vport, "vport", 14, "virtual port to run the RMC session on; captures show the overlay on 14 and the game usually on 15, but either number works -- they are per-boot choices, not roles")
	flag.DurationVar(&o.timeout, "timeout", 10*time.Second, "per-request timeout")
	flag.StringVar(&o.steps, "steps", strings.Join(stepNames, ","), "comma-separated steps to run: "+strings.Join(stepNames, ", "))
	flag.BoolVar(&o.strict, "strict", false, "treat warnings -- documented calls the server does not answer -- as failures")
	flag.BoolVar(&o.verbose, "v", false, "print response bodies")
	flag.Parse()

	os.Exit(run(&o))
}

func run(o *options) int {
	selected := map[string]bool{}
	for _, s := range strings.Split(o.steps, ",") {
		s = strings.TrimSpace(s)
		if s == "" {
			continue
		}
		if !contains(stepNames, s) {
			fmt.Fprintf(os.Stderr, "unknown step %q; known steps are %s\n", s, strings.Join(stepNames, ", "))
			return 2
		}
		selected[s] = true
	}

	rep := &Report{verbose: o.verbose}
	http := newFetcher(o, rep)

	// state carries what one step learned into the ones that follow, which is
	// the whole point of running them in order: the config supplies the URLs,
	// the RMC session supplies the identity the REST calls are made under.
	st := &state{opts: o}
	st.applyOverrides()

	if selected["config"] {
		stepOnlineConfig(rep, http, st)
	} else {
		rep.Skip("1. online config")
		st.fillDefaults()
	}

	if selected["rmc"] {
		stepRMC(rep, st)
	} else {
		rep.Skip("2. Rendez-Vous session")
	}

	var man *manifest
	if selected["manifest"] {
		man = stepManifest(rep, http, st)
	} else {
		rep.Skip("3. package manifest")
	}

	if selected["package"] {
		stepPackage(rep, http, st, man)
	} else {
		rep.Skip("4. package payload")
	}

	if selected["content"] {
		stepDynamicContent(rep, http, st)
	} else {
		rep.Skip("5. dynamic content")
	}

	if selected["rest"] {
		stepREST(rep, http, st)
	} else {
		rep.Skip("6. profile services REST")
	}

	return rep.Finish(o.strict)
}

// state is what the steps discover and share.
type state struct {
	opts *options

	// The four values the overlay reads out of the online config.
	webBase string
	pkgBase string
	dynBase string
	sandbox string

	// userID is what goes in the {userId} position. The RMC session replaces
	// it with the GUID UbiAccountManagement handed out, which is what the
	// overlay would carry.
	userID string

	// principal is the account the RMC session logged in as, when it ran.
	principal uint32
}

func (s *state) applyOverrides() {
	s.webBase = s.opts.webBase
	s.pkgBase = s.opts.pkgBase
	s.dynBase = s.opts.dynBase
	s.sandbox = s.opts.sandbox
	s.userID = s.opts.userID
}

// fillDefaults supplies the retail-shaped paths for any base URL still unknown,
// so that a single step can be run without the config step in front of it.
//
// The paths are the retail ones with only the host replaced; see docs/uplay.md.
func (s *state) fillDefaults() {
	base := "http://" + s.opts.server
	if s.webBase == "" {
		s.webBase = base + "/UplayServices/UplayFacade/ProfileServicesFacadeRESTXML.svc/REST/"
	}
	if s.pkgBase == "" {
		s.pkgBase = base + "/u/Uplay/Packages/1.0.1/"
	}
	if s.dynBase == "" {
		s.dynBase = base + "/u/Uplay/"
	}
}

func contains(list []string, want string) bool {
	for _, s := range list {
		if s == want {
			return true
		}
	}
	return false
}
