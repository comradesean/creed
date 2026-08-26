package npticket

import (
	"crypto/sha256"
	"encoding/pem"
	"errors"
	"fmt"
	"log/slog"
	"os"
	"strings"
)

// EnvTicketKey and EnvTicketMode name the two settings that govern signature
// checking. They live here rather than in either server command because both
// commands read them and this is where the check is applied, the same reason
// store.EnvUplayRequireSession lives beside the condition it controls.
//
// Neither has a command-line flag: one is a path and the other a long-lived
// policy value, set once in .env.
const (
	EnvTicketKey  = "ACB_TICKET_KEY"
	EnvTicketMode = "ACB_TICKET_SIGNATURES"
)

// DefaultKeyPath is what ACB_TICKET_KEY falls back to when unset. Nothing is
// shipped at that path: the key is RPCN's, published in its repository, and an
// operator who wants checking fetches it rather than trusting a copy that
// arrived with this server.
//
//	gh api repos/RipleyTom/rpcn/contents/ticket_public.pem --jq .content | base64 -d > runtime/assets/ticket_public.pem
const DefaultKeyPath = "runtime/assets/ticket_public.pem"

// Mode is how hard a failed signature is applied.
type Mode int

const (
	// ModeOff does not check signatures at all. The default, and the
	// behaviour this server had before there was a checker: the ticket is
	// decoded for its identity and believed.
	ModeOff Mode = iota

	// ModeLog checks and reports, but admits the player either way. This is
	// the mode to deploy first: a real console's ticket comes from whatever
	// RPCN instance the player uses, and an instance with signing switched off
	// -- or one signing with a different digest -- would lock its players out
	// under ModeEnforce with nothing in the log to say why until it was too
	// late.
	ModeLog

	// ModeEnforce refuses a ticket whose signature does not check out. The
	// ticket then names nobody, exactly as an expired or malformed one does.
	ModeEnforce
)

// ParseMode reads the setting's value. An empty value is the default, ModeOff;
// anything unrecognised is reported as such and must fail the start.
//
// The failure returns ModeOff and not some middle ground, so a caller that
// ignores the second result cannot be handed a mode that refuses players over
// a typo.
func ParseMode(raw string) (Mode, bool) {
	switch strings.ToLower(strings.TrimSpace(raw)) {
	case "", "off":
		return ModeOff, true
	case "log":
		return ModeLog, true
	case "enforce":
		return ModeEnforce, true
	default:
		return ModeOff, false
	}
}

// String names the mode as the setting spells it, for logging.
func (m Mode) String() string {
	switch m {
	case ModeLog:
		return "log"
	case ModeEnforce:
		return "enforce"
	default:
		return "off"
	}
}

// Result is what checking one ticket found.
type Result int

const (
	// Unchecked means no check was attempted, because the mode is off or no
	// verifier was wired. It is not evidence either way.
	Unchecked Result = iota

	// Unsigned means the ticket carries no signature to check: the issuer
	// declined to sign. This is a distinct answer from Invalid on purpose --
	// the ticket claims nothing rather than claiming something false, and an
	// operator seeing it in the log is looking at an RPCN instance with
	// signing switched off, not at an attack.
	Unsigned

	// ForeignIssuer means the ticket is signed, but by an issuer this server
	// holds no key for -- a retail "np" ticket, whose signer is Sony.
	ForeignIssuer

	// Valid means the signature checked out against the configured key.
	Valid

	// Invalid means the signature did not check out. Either the body was
	// altered after signing or it was never signed by the holder of this key.
	Invalid
)

func (r Result) String() string {
	switch r {
	case Unsigned:
		return "unsigned"
	case ForeignIssuer:
		return "foreign-issuer"
	case Valid:
		return "valid"
	case Invalid:
		return "invalid"
	default:
		return "unchecked"
	}
}

// Verifier checks ticket signatures against one issuer's public key.
//
// It is safe for concurrent use: nothing in it changes after LoadVerifier
// returns.
type Verifier struct {
	mode Mode
	key  *PublicKey
}

// LoadVerifier reads the public key and returns a verifier in the given mode.
//
// A mode other than off with no usable key is a failed start, not a quiet
// downgrade: an operator who asked for enforcement and got silence would
// believe tickets were being checked when they were not, which is worse than
// not asking at all.
func LoadVerifier(mode Mode, path string) (*Verifier, error) {
	if mode == ModeOff {
		return &Verifier{mode: ModeOff}, nil
	}
	if strings.TrimSpace(path) == "" {
		return nil, fmt.Errorf("npticket: %s is %s but %s names no key file", EnvTicketMode, mode, EnvTicketKey)
	}

	raw, err := os.ReadFile(path)
	if err != nil {
		return nil, fmt.Errorf("npticket: %s is %s and the key file is unreadable: %w", EnvTicketMode, mode, err)
	}
	key, err := ParsePublicKeyPEM(raw)
	if err != nil {
		return nil, fmt.Errorf("npticket: reading %s: %w", path, err)
	}
	return &Verifier{mode: mode, key: key}, nil
}

// ParsePublicKeyPEM decodes a PEM-wrapped SubjectPublicKeyInfo.
func ParsePublicKeyPEM(data []byte) (*PublicKey, error) {
	block, _ := pem.Decode(data)
	if block == nil {
		return nil, errors.New("npticket: no PEM block in the key file")
	}
	if block.Type != "PUBLIC KEY" {
		return nil, fmt.Errorf("npticket: PEM block is %q, want PUBLIC KEY", block.Type)
	}
	return ParsePublicKey(block.Bytes)
}

// Mode reports the configured mode. A nil verifier is off, so callers that
// never wired one behave as though the operator had left the setting alone.
func (v *Verifier) Mode() Mode {
	if v == nil {
		return ModeOff
	}
	return v.mode
}

// Check verifies a ticket's signature and says what it found.
//
// The digest is SHA-224. RPCN's digest is per-instance configuration
// (SignTicketsDigest in rpcn.cfg), so this is not the format speaking: it is
// what the public instance is measurably using. A real captured ticket from
// this project's own session verifies under SHA-224 and under none of SHA-1,
// SHA-256, SHA-384 or SHA-512 -- see TestVerifyCapturedTicket. An instance
// configured differently would fail here, which is the first reason to deploy
// in ModeLog.
func (v *Verifier) Check(t *Ticket) Result {
	if v == nil || v.mode == ModeOff || v.key == nil || t == nil {
		return Unchecked
	}
	if t.Unsigned() {
		return Unsigned
	}
	if !t.FromRPCN() {
		// Sony's key is not in this repository and is not obtainable, so a
		// retail ticket cannot be checked here at all.
		return ForeignIssuer
	}
	if len(t.SignedBytes) == 0 || len(t.Signature) == 0 {
		return Invalid
	}

	digest := sha256.Sum224(t.SignedBytes)
	if v.key.verifyECDSA(digest[:], t.Signature) {
		return Valid
	}
	return Invalid
}

// Admit checks a ticket and reports what it found and whether the caller may
// go on believing it. Both are returned because the caller wants the result in
// its own log line about the registration or the request, not only in the
// warning this raises.
//
// The decision is deliberately spelled out per result rather than folded into
// "valid or not", because the results do not all mean the same thing:
//
//   - Invalid is refused under enforce. A signature that does not check out is
//     the one case where somebody is actively claiming to be a player they are
//     not, which is what enforcement exists for.
//   - Unsigned is also refused under enforce, and this is the choice worth
//     arguing. An unsigned ticket is not a forgery, but it is not evidence
//     either -- anyone can mint one -- and an operator who set enforce asked
//     for identity to be proven. Admitting unsigned tickets would leave the
//     mode trivially bypassable: a forger would simply stop signing. It is
//     logged distinctly so that an operator who locked out their own players
//     this way can see it is their RPCN instance's signing setting, not an
//     attack.
//   - ForeignIssuer is admitted even under enforce. A retail "np" ticket is
//     signed by Sony, whose key nobody here has; refusing it would refuse
//     every real console rather than every forgery.
//   - Unchecked is admitted: the operator did not ask for checking.
//
// attrs are appended to whatever is logged, so a caller can say which player
// and which request this was about.
func (v *Verifier) Admit(log *slog.Logger, t *Ticket, attrs ...any) (Result, bool) {
	result := v.Check(t)
	if result == Unchecked || result == Valid {
		return result, true
	}
	if log == nil {
		log = slog.Default()
	}

	refused := v.Mode() == ModeEnforce && (result == Invalid || result == Unsigned)
	attrs = append([]any{
		"signature", result.String(),
		"issuer", t.IssuerName,
		"npAccountID", t.AccountID,
		"npOnlineID", t.OnlineID,
		"mode", v.Mode().String(),
		"refused", refused,
	}, attrs...)

	switch result {
	case Invalid:
		log.Warn("a ticket's signature did not check out", attrs...)
	case Unsigned:
		log.Warn("a ticket carries no signature at all", append(attrs,
			"note", "the issuing RPCN instance has ticket signing switched off")...)
	case ForeignIssuer:
		log.Info("a ticket is signed by an issuer this server has no key for", attrs...)
	}
	return result, !refused
}

// LogStartup says at startup what is and is not being checked.
//
// The off case is a Warn on purpose. It is the default, so most runs take it,
// and its consequence is not obvious from anywhere else: without the check,
// the ticket is a self-declaration, and anyone who can reach this server can
// present one naming any player and be taken for them.
func (v *Verifier) LogStartup(log *slog.Logger, keyPath string) {
	if log == nil {
		log = slog.Default()
	}
	switch v.Mode() {
	case ModeOff:
		log.Warn("ticket signatures are not being checked",
			"setting", EnvTicketMode, "mode", "off",
			"note", "anyone who can reach this server can present a ticket naming any player and be taken for them; set "+
				EnvTicketMode+"=log to find out what real tickets do, then enforce")
	case ModeLog:
		log.Info("ticket signatures are being checked but not enforced",
			"setting", EnvTicketMode, "mode", "log", "key", keyPath,
			"note", "a bad signature is reported and the player is admitted anyway")
	case ModeEnforce:
		log.Info("ticket signatures are being enforced",
			"setting", EnvTicketMode, "mode", "enforce", "key", keyPath,
			"note", "a ticket that is unsigned or badly signed names nobody")
	}
}
