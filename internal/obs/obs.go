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
		path = filepath.Join(opts.Dir, "acbserver-"+stamp+".log")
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
