// Package obs owns how this server reports what it is doing.
//
// The logging here serves two different readers. One is a person watching a
// console while a real client connects, who wants to see decisions: which
// archive was chosen, which call went unimplemented, whether a session opened.
// The other is the same person an hour later, correlating a saved log against a
// saved capture to work out why the client gave up. Those readers want
// different things, and the difference is what this package encodes.
//
// Three ideas do most of the work:
//
// A level below debug. Per-packet tracing is the single largest source of
// output — a quiet session is mostly keepalives — and it drowns the decisions
// when it shares a level with them. It lives at [LevelTrace] so the default
// view is decisions and the firehose is opt-in.
//
// A machine-readable format. Every investigation this project has run is a
// correlation between what crossed the wire and what the server decided, and
// text output cannot be queried. JSON is one flag away.
//
// A per-run file. Sessions are compared against each other, so a log that is
// truncated on restart destroys the evidence from the run being compared
// against. Files are stamped with the same run stamp as the captures, which is
// what lets a log and a capture be identified as belonging to the same session.
package obs

import (
	"context"
	"fmt"
	"io"
	"log/slog"
	"os"
	"path/filepath"
	"strings"
	"time"
)

// LevelTrace is for per-packet detail: every datagram, every acknowledgement,
// every retransmission.
//
// This sits below [slog.LevelDebug] because it is not merely more detail of the
// same kind, it is a different kind. Debug explains a decision the server made.
// Trace records traffic whether or not any decision was involved, and on a live
// connection it is continuous — a keepalive arrives every ten seconds forever.
// Anything that repeats on a timer regardless of what the client is doing
// belongs here.
const LevelTrace = slog.Level(-8)

// levelNames gives the custom level a name in output. Without this, slog
// renders it as "DEBUG-4", which is accurate and unreadable.
var levelNames = map[slog.Leveler]string{
	LevelTrace: "TRACE",
}

// Format selects how records are rendered.
type Format string

const (
	// FormatText is for a person reading a console.
	FormatText Format = "text"

	// FormatJSON is for querying a saved log after the fact.
	FormatJSON Format = "json"
)

// ParseFormat converts a flag value to a Format.
func ParseFormat(s string) (Format, error) {
	switch Format(strings.ToLower(strings.TrimSpace(s))) {
	case FormatText:
		return FormatText, nil
	case FormatJSON:
		return FormatJSON, nil
	default:
		return "", fmt.Errorf("unknown log format %q: want %q or %q", s, FormatText, FormatJSON)
	}
}

// Options configures the logger.
type Options struct {
	// Level is the lowest level that is reported. Use [LevelTrace] for the
	// per-packet firehose.
	Level slog.Level

	// Format selects text or JSON rendering. Empty means text.
	Format Format

	// Dir is where the per-run log file is written. Empty writes no file, in
	// which case the log exists only for as long as the terminal keeps it.
	Dir string

	// Stamp identifies this run, and is expected to be the same stamp the
	// captures use so that a log and a capture can be matched up. Empty asks
	// for one to be generated.
	Stamp string

	// Console is where the human-readable copy goes. Nil means os.Stderr.
	// The file copy, when Dir is set, is written in addition to this.
	Console io.Writer

	// AddSource records the file and line that emitted each record. Useful
	// when a message turns out to be ambiguous about which path produced it.
	AddSource bool

	// Prefix names the per-run log file, as "<Prefix>-<stamp>.log". Empty
	// keeps the original "acbserver" name.
	//
	// This has to distinguish binaries, not just runs: cmd/acbserver and
	// cmd/uplayserver can share one ACB_LOG_DIR (Docker mounts the same host
	// directory for both, so their logs sit together for cross-process
	// debugging), and both can start within the same second, so the stamp
	// alone does not make the filename unique between them. Without this
	// they raced on one path -- os.Create truncates, so the second process to
	// open it did not just fail to log, it silently destroyed the first
	// process's log for that run.
	Prefix string
}

// Logger is a configured logger together with the file it is writing to.
type Logger struct {
	*slog.Logger

	// Path is the log file being written, or empty if there is none.
	Path string

	// Stamp is the run stamp, which callers should reuse for any other
	// per-run artefact so that everything from one run shares an identifier.
	Stamp string

	closer io.Closer
}

// Close releases the log file. It is safe to call when there is none.
func (l *Logger) Close() error {
	if l == nil || l.closer == nil {
		return nil
	}
	return l.closer.Close()
}

// NewStamp returns a run stamp for the current time, in the same format the
// capture files use.
func NewStamp() string {
	return time.Now().Format("20060102-150405")
}

// Setup builds the logger described by opts and installs it as the slog
// default, so that code holding no logger of its own still reports through it.
//
// The returned Logger must be closed to flush and release the file.
func Setup(opts Options) (*Logger, error) {
	stamp := opts.Stamp
	if stamp == "" {
		stamp = NewStamp()
	}

	console := opts.Console
	if console == nil {
		console = os.Stderr
	}

	out := console
	var (
		path   string
		closer io.Closer
	)

	// A per-run file rather than a fixed name. Two sessions are routinely
	// compared against one another, and truncating on startup means the second
	// run destroys the evidence from the first at the exact moment it becomes
	// interesting.
	if opts.Dir != "" {
		if err := os.MkdirAll(opts.Dir, 0o755); err != nil {
			return nil, fmt.Errorf("creating log directory %s: %w", opts.Dir, err)
		}
		prefix := opts.Prefix
		if prefix == "" {
			prefix = "acbserver"
		}
		path = filepath.Join(opts.Dir, prefix+"-"+stamp+".log")
		f, err := os.Create(path)
		if err != nil {
			return nil, fmt.Errorf("creating log file: %w", err)
		}
		closer = f
		out = io.MultiWriter(console, f)
	}

	handlerOpts := &slog.HandlerOptions{
		Level:       opts.Level,
		AddSource:   opts.AddSource,
		ReplaceAttr: replaceAttr,
	}

	var h slog.Handler
	switch opts.Format {
	case FormatJSON:
		h = slog.NewJSONHandler(out, handlerOpts)
	default:
		h = slog.NewTextHandler(out, handlerOpts)
	}

	log := slog.New(h)
	slog.SetDefault(log)

	return &Logger{Logger: log, Path: path, Stamp: stamp, closer: closer}, nil
}

// SetupFromFlags builds a Logger from the five logging settings every binary
// in this project exposes -- ACB_LOG_DIR, ACB_LOG_FORMAT, -log-source, -v and
// -trace -- so that cmd/acbserver and cmd/uplayserver share one
// implementation of what those settings mean instead of each carrying its own
// copy that could drift. The first two are env-only now (no command-line
// flag); the caller resolves them from ACB_LOG_DIR/ACB_LOG_FORMAT before
// calling this.
//
// The remaining three stay declared as flags in each main, since their help
// text differs by one string (what -trace's firehose actually contains
// differs between a PRUDP server and an HTTP one) and each binary's flag
// block reads better kept alongside its other flags. This is everything
// downstream of resolving/parsing them.
//
// prefix names the caller for Options.Prefix -- pass the binary's own name
// ("acbserver", "uplayserver"), not a shared default, since the two are
// expected to share one ACB_LOG_DIR.
func SetupFromFlags(logDir, logFormat string, addSource, verbose, trace bool, prefix string) (*Logger, error) {
	format, err := ParseFormat(logFormat)
	if err != nil {
		return nil, err
	}

	// Three tiers, because they answer different questions. Info is what the
	// server decided. Debug is why. Trace is the traffic itself, which is
	// continuous on a live connection and would bury the other two.
	level := slog.LevelInfo
	switch {
	case trace:
		level = LevelTrace
	case verbose:
		level = slog.LevelDebug
	}

	// Stamp is left for Setup to generate: every caller wants a fresh one for
	// its own run, and Logger.Stamp hands it back for anything else in that
	// run -- a capture file, most notably -- that needs to share it.
	logger, err := Setup(Options{
		Level:     level,
		Format:    format,
		Dir:       logDir,
		AddSource: addSource,
		Prefix:    prefix,
	})
	if err != nil {
		return nil, err
	}

	if logger.Path != "" {
		// Not "level": slog writes the record's own level under that key, and a
		// second one collides with it -- silently in text, and as a duplicate
		// key in JSON, where a parser keeps whichever it saw last.
		logger.Info("writing a copy of this log", "file", logger.Path, "format", format, "minLevel", level)
	}

	return logger, nil
}

// replaceAttr names the custom level so it does not render as an offset from a
// standard one.
func replaceAttr(_ []string, a slog.Attr) slog.Attr {
	if a.Key != slog.LevelKey {
		return a
	}
	level, ok := a.Value.Any().(slog.Level)
	if !ok {
		return a
	}
	if name, ok := levelNames[level]; ok {
		a.Value = slog.StringValue(name)
	}
	return a
}

// Trace logs at [LevelTrace].
//
// slog has no method for a custom level, so this stands in for one. The context
// is passed through rather than dropped, so that a handler which reads values
// from it still sees them.
func Trace(ctx context.Context, l *slog.Logger, msg string, args ...any) {
	if l == nil {
		l = slog.Default()
	}
	l.Log(ctx, LevelTrace, msg, args...)
}

// Enabled reports whether a level would be recorded. Worth checking before
// assembling an expensive attribute such as a hex dump of a whole datagram.
func Enabled(ctx context.Context, l *slog.Logger, level slog.Level) bool {
	if l == nil {
		l = slog.Default()
	}
	return l.Enabled(ctx, level)
}
