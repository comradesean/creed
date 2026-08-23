// Package envflag resolves the settings cmd/acbserver and cmd/uplayserver
// read at startup. The two processes share nothing in memory, but the game
// only works when they agree on shared settings -- the advertise address
// handed to clients, the player database, the Uplay catalog -- and every
// setting either binary reads follows the same precedence: an explicit
// command-line flag wins, then a real environment variable, then the .env
// settings file, then the built-in default. That precedence is written once
// here so the two mains cannot drift apart on how a shared name is read.
package envflag

import (
	"flag"
	"fmt"
	"log/slog"
	"net"
	"os"
	"strconv"

	"github.com/comradesean/acb-server/internal/dotenv"
	"github.com/comradesean/acb-server/internal/obs"
)

// EnvLogDir and EnvLogFormat name the settings that say where and how each
// server records its own run -- the log a session's captures and databases
// are read against afterwards. Both server commands resolve them in Setup.
// No command-line flag on either: each is a path or a long-lived policy
// value, set once in .env and left alone rather than typed per invocation.
const (
	EnvLogDir    = "ACB_LOG_DIR"
	EnvLogFormat = "ACB_LOG_FORMAT"
)

// DefaultLogDir and DefaultLogFormat are what the two settings above fall
// back to when unset.
const (
	DefaultLogDir    = "runtime/logs"
	DefaultLogFormat = "text"
)

// Setup is the preamble both server commands start with: read the settings
// file, then build the logger -- in that order, because ACB_LOG_DIR and
// ACB_LOG_FORMAT are themselves settings the logger reads. program names the
// command starting up, so each process keeps its own log files. The caller
// owns closing the returned logger.
func Setup(envPath, program string, logSource, verbose, trace bool) (map[string]string, func(string) string, *obs.Logger, error) {
	envValues, envFound, err := dotenv.Load(envPath)
	if err != nil {
		return nil, nil, nil, fmt.Errorf("reading %s: %w", envPath, err)
	}
	envLookup := dotenv.Lookup(envValues)

	// ResolveOptional, not envLookup: an explicit empty ACB_LOG_DIR disables
	// file logging, which has to stay distinguishable from ACB_LOG_DIR simply
	// being unset.
	logDir, _ := ResolveOptional(EnvLogDir, DefaultLogDir, envValues, envPath)
	logFormat, _ := ResolveOptional(EnvLogFormat, DefaultLogFormat, envValues, envPath)

	logger, err := obs.SetupFromFlags(logDir, logFormat, logSource, verbose, trace, program)
	if err != nil {
		return nil, nil, nil, err
	}

	if envFound {
		logger.Info("settings file read", "path", envPath, "settings", len(envValues),
			"note", "a real environment variable of the same name overrides the file")
	}
	return envValues, envLookup, logger, nil
}

// ResolveAdvertise picks the address the server tells clients to come back
// to -- the one setting the game server and the Uplay server must agree on,
// since the bootstrap replies uplayserver hands out point the game at it.
// The -advertise flag value wins when given; then envName in the real
// environment, then the .env file; when nothing set one, the primary local
// IP is auto-detected and announced as such.
func ResolveAdvertise(flagValue, envName string, envValues map[string]string, envPath string, log *slog.Logger) (string, error) {
	addr := flagValue
	addrSource := "-advertise"
	if addr == "" {
		if v, ok := os.LookupEnv(envName); ok {
			addr, addrSource = v, "the environment"
		} else if v, ok := envValues[envName]; ok {
			addr, addrSource = v, envPath
		}
	}
	if addr == "" {
		ip, err := PrimaryIP()
		if err != nil {
			return "", fmt.Errorf("determining advertise address: %w (pass -advertise, or set %s)", err, envName)
		}
		addr = ip
		log.Info("auto-detected advertise address", "addr", addr)
	} else {
		log.Info("advertise address set", "addr", addr, "from", addrSource)
	}
	return addr, nil
}

// ResolveOptional is for a setting whose empty value means something specific
// -- "disabled", "none of it" -- distinct from being unset. dotenv.Lookup
// (envLookup in the two mains) cannot make that distinction: a real
// environment variable explicitly set to "" and one that was never set both
// read back as "", so a deliberate opt-out would be indistinguishable from
// never having been configured and would silently fall through to the
// default instead. os.LookupEnv's second return value is what tells the two
// apart. The second result names where the value came from, for logging.
func ResolveOptional(envName, def string, envValues map[string]string, envPath string) (string, string) {
	if v, ok := os.LookupEnv(envName); ok {
		return v, "the environment"
	}
	if v, ok := envValues[envName]; ok {
		return v, envPath
	}
	return def, "the built-in default"
}

// ResolveString applies the precedence every dual flag+env setting in the
// two server commands follows: the flag wins if given explicitly, then a
// real environment variable, then the .env file, then the flag's own default
// (flagDefault, its value when not explicitly set). The second result names
// where the value came from, for logging.
func ResolveString(flagName, flagDefault, envName string, envValues map[string]string, envPath string) (string, string, error) {
	if FlagWasSet(flagName) {
		return flagDefault, "-" + flagName, nil
	}
	if v, ok := os.LookupEnv(envName); ok {
		return v, "the environment", nil
	}
	if v, ok := envValues[envName]; ok {
		return v, envPath, nil
	}
	return flagDefault, "the built-in default", nil
}

// ResolvePort is ResolveString for a numeric port: the same flag > environment
// > .env file > default precedence, with the environment-sourced value parsed
// as a 16-bit number so a typo or an out-of-range value fails the start
// instead of binding a wrong port.
func ResolvePort(flagName string, flagDefault uint, envName string, envValues map[string]string, envPath string) (uint, string, error) {
	if FlagWasSet(flagName) {
		return flagDefault, "-" + flagName, nil
	}
	parse := func(raw string) (uint, error) {
		n, err := strconv.ParseUint(raw, 10, 16)
		if err != nil {
			return 0, fmt.Errorf("%s: %q is not a port number", envName, raw)
		}
		return uint(n), nil
	}
	if v, ok := os.LookupEnv(envName); ok {
		n, err := parse(v)
		return n, "the environment", err
	}
	if v, ok := envValues[envName]; ok {
		n, err := parse(v)
		return n, envPath, err
	}
	return flagDefault, "the built-in default", nil
}

// FlagWasSet reports whether a flag was given on the command line, as opposed
// to sitting at its default. It is what lets a setting file supply a value
// without overriding one typed explicitly.
func FlagWasSet(name string) bool {
	var set bool
	flag.Visit(func(f *flag.Flag) {
		if f.Name == name {
			set = true
		}
	})
	return set
}

// PrimaryIP reports the local address that would be used to reach the outside
// world -- the last-resort advertise address when neither a flag nor a
// setting supplied one. No traffic is sent; connecting a UDP socket only
// selects a route.
func PrimaryIP() (string, error) {
	conn, err := net.Dial("udp", "192.0.2.1:9")
	if err != nil {
		return "", err
	}
	defer conn.Close()

	host, _, err := net.SplitHostPort(conn.LocalAddr().String())
	if err != nil {
		return "", err
	}
	return host, nil
}
