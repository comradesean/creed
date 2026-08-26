package gateway

import "strings"

// EnvConnectPrincipal names the setting that decides whether a CONNECT may
// identify itself as a principal its ticket does not name.
//
// It lives here rather than in cmd/acbserver because this is where the
// decision is applied and where the log line that names the setting is
// written.
const EnvConnectPrincipal = "ACB_CONNECT_PRINCIPAL"

// PrincipalMode is how much authority the principal a client claims in its
// CONNECT challenge carries, against the one this server sealed into the
// ticket that client forwards.
type PrincipalMode int

const (
	// PrincipalOff identifies a connection by the claimed principal and does
	// not compare it against the ticket at all. The behaviour this server had
	// before the two were ever compared.
	PrincipalOff PrincipalMode = iota

	// PrincipalLog compares the two and reports a disagreement, identifying by
	// the claim regardless. The default: it changes nothing about who a
	// connection is, and answers whether an honest client ever disagrees.
	PrincipalLog

	// PrincipalEnforce lets the sealed principal decide. A claim that
	// disagrees with the ticket loses to it, and a claim with no openable
	// ticket behind it identifies nobody.
	//
	// This is only worth anything because Authentication.RequestTicket refuses
	// to seal a principal other than the one that logged in on the connection
	// asking. Without that the sealed value would be the client's choice too,
	// and preferring it would secure nothing -- which is why this stayed at
	// PrincipalLog until that refusal existed.
	PrincipalEnforce
)

// ParsePrincipalMode reads the setting's value. An empty value is the default,
// PrincipalLog; anything unrecognised is reported as such and must fail the
// start.
//
// A rejected value returns PrincipalOff rather than the default, so a caller
// that ignores the second result cannot be handed a mode that changes who a
// connection is over a typo.
func ParsePrincipalMode(raw string) (PrincipalMode, bool) {
	switch strings.ToLower(strings.TrimSpace(raw)) {
	case "":
		return PrincipalLog, true
	case "off":
		return PrincipalOff, true
	case "log":
		return PrincipalLog, true
	case "enforce":
		return PrincipalEnforce, true
	default:
		return PrincipalOff, false
	}
}

// String names the mode as the setting spells it, for logging.
func (m PrincipalMode) String() string {
	switch m {
	case PrincipalLog:
		return "log"
	case PrincipalEnforce:
		return "enforce"
	default:
		return "off"
	}
}

func (h *Handshake) principalMode() string { return h.Principals.String() }

// principalSource says where a connection's identity came from, for the
// CONNECT line. An operator reading that line should not have to work out
// whether the number beside it was established or asserted.
func principalSource(opened bool, identified, sealed uint32) string {
	switch {
	case identified == 0:
		return "nobody"
	case opened && identified == sealed:
		return "the ticket"
	case opened:
		return "the claim, against a ticket naming another"
	default:
		return "the claim, with no ticket behind it"
	}
}
