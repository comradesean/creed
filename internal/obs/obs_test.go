package obs

import (
	"bytes"
	"context"
	"encoding/json"
	"log/slog"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// The whole point of a level below debug is that the packet firehose stays out
// of the way unless it is asked for. If trace records survive at info, the
// default view is still buried and the tier has bought nothing.
func TestTraceIsSuppressedByDefault(t *testing.T) {
	var buf bytes.Buffer
	log, err := Setup(Options{Level: slog.LevelInfo, Console: &buf})
	if err != nil {
		t.Fatal(err)
	}
	defer log.Close()

	Trace(t.Context(), log.Logger, "packet", "seq", 1)
	log.Info("a decision")

	out := buf.String()
	if strings.Contains(out, "packet") {
		t.Errorf("trace output survived at info level:\n%s", out)
	}
	if !strings.Contains(out, "a decision") {
		t.Errorf("info output was dropped:\n%s", out)
	}
}

func TestTraceIsReportedWhenAskedFor(t *testing.T) {
	var buf bytes.Buffer
	log, err := Setup(Options{Level: LevelTrace, Console: &buf})
	if err != nil {
		t.Fatal(err)
	}
	defer log.Close()

	Trace(t.Context(), log.Logger, "packet", "seq", 1)

	out := buf.String()
	if !strings.Contains(out, "packet") {
		t.Errorf("trace output was dropped at trace level:\n%s", out)
	}
	// Rendered as its name, not as an offset from a standard level. "DEBUG-4"
	// is what slog produces without help, and it is unreadable in a log that a
	// person is meant to scan.
	if !strings.Contains(out, "TRACE") {
		t.Errorf("the trace level was not named:\n%s", out)
	}
}

// Every investigation this project runs is a query over a saved log, so the
// records have to survive as data rather than as prose.
func TestJSONOutputIsParseable(t *testing.T) {
	var buf bytes.Buffer
	log, err := Setup(Options{Level: slog.LevelInfo, Format: FormatJSON, Console: &buf})
	if err != nil {
		t.Fatal(err)
	}
	defer log.Close()

	log.Info("RMC call", "call", "Authentication.Login", "callID", 8)

	var rec map[string]any
	if err := json.Unmarshal(bytes.TrimSpace(buf.Bytes()), &rec); err != nil {
		t.Fatalf("output was not valid JSON: %v\n%s", err, buf.String())
	}
	if rec["call"] != "Authentication.Login" {
		t.Errorf("attribute lost: got %v", rec["call"])
	}
	// Numbers must stay numbers, or counting them later means parsing strings.
	if got, ok := rec["callID"].(float64); !ok || got != 8 {
		t.Errorf("callID came through as %T %v, want a number", rec["callID"], rec["callID"])
	}
}

// A log named for the run rather than for the program is what allows two
// sessions to be compared. A fixed name means starting the second run destroys
// the evidence from the first.
func TestEachRunGetsItsOwnFile(t *testing.T) {
	dir := t.TempDir()

	first, err := Setup(Options{Dir: dir, Stamp: "20260811-160137", Console: new(bytes.Buffer)})
	if err != nil {
		t.Fatal(err)
	}
	first.Info("first run")
	if err := first.Close(); err != nil {
		t.Fatal(err)
	}

	second, err := Setup(Options{Dir: dir, Stamp: "20260811-162152", Console: new(bytes.Buffer)})
	if err != nil {
		t.Fatal(err)
	}
	second.Info("second run")
	if err := second.Close(); err != nil {
		t.Fatal(err)
	}

	if first.Path == second.Path {
		t.Fatalf("both runs wrote to %s", first.Path)
	}

	body, err := os.ReadFile(first.Path)
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(string(body), "first run") {
		t.Error("the first run's log did not survive the second run starting")
	}
}

// The stamp is what ties a log to the capture taken alongside it. If the file
// is not named for it, the pairing has to be guessed from timestamps.
func TestLogFileIsNamedForTheRunStamp(t *testing.T) {
	dir := t.TempDir()

	log, err := Setup(Options{Dir: dir, Stamp: "20260811-160137", Console: new(bytes.Buffer)})
	if err != nil {
		t.Fatal(err)
	}
	defer log.Close()

	if got, want := filepath.Base(log.Path), "acbserver-20260811-160137.log"; got != want {
		t.Errorf("log file is %s, want %s", got, want)
	}
	if log.Stamp != "20260811-160137" {
		t.Errorf("stamp is %q, want the one supplied", log.Stamp)
	}
}

// Two binaries sharing one ACB_LOG_DIR -- cmd/acbserver and cmd/uplayserver, in
// Docker -- can start within the same second, so the stamp alone does not
// make the filename unique between them. Without Prefix distinguishing them,
// the second process's os.Create truncates the first process's file instead
// of merely failing to open its own.
func TestPrefixKeepsTwoBinariesFromColliding(t *testing.T) {
	dir := t.TempDir()

	game, err := Setup(Options{Dir: dir, Stamp: "20260811-160137", Prefix: "acbserver", Console: new(bytes.Buffer)})
	if err != nil {
		t.Fatal(err)
	}
	defer game.Close()

	web, err := Setup(Options{Dir: dir, Stamp: "20260811-160137", Prefix: "uplayserver", Console: new(bytes.Buffer)})
	if err != nil {
		t.Fatal(err)
	}
	defer web.Close()

	if game.Path == web.Path {
		t.Fatalf("both processes wrote to %s", game.Path)
	}
	if filepath.Base(game.Path) != "acbserver-20260811-160137.log" {
		t.Errorf("game log file is %s, want the acbserver- prefix", game.Path)
	}
	if filepath.Base(web.Path) != "uplayserver-20260811-160137.log" {
		t.Errorf("web log file is %s, want the uplayserver- prefix", web.Path)
	}
}

func TestSetupWritesToBothConsoleAndFile(t *testing.T) {
	dir := t.TempDir()
	var console bytes.Buffer

	log, err := Setup(Options{Dir: dir, Stamp: "s", Console: &console})
	if err != nil {
		t.Fatal(err)
	}
	log.Info("visible in both")
	if err := log.Close(); err != nil {
		t.Fatal(err)
	}

	if !strings.Contains(console.String(), "visible in both") {
		t.Error("nothing reached the console")
	}
	body, err := os.ReadFile(log.Path)
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(string(body), "visible in both") {
		t.Error("nothing reached the file")
	}
}

func TestParseFormatRejectsUnknown(t *testing.T) {
	if _, err := ParseFormat("yaml"); err == nil {
		t.Error("an unknown format was accepted")
	}
	for _, in := range []string{"json", "JSON", " json "} {
		got, err := ParseFormat(in)
		if err != nil || got != FormatJSON {
			t.Errorf("ParseFormat(%q) = %v, %v", in, got, err)
		}
	}
}

func TestEnabledReportsTheThreshold(t *testing.T) {
	log, err := Setup(Options{Level: slog.LevelInfo, Console: new(bytes.Buffer)})
	if err != nil {
		t.Fatal(err)
	}
	defer log.Close()

	ctx := context.Background()
	if Enabled(ctx, log.Logger, LevelTrace) {
		t.Error("trace reported as enabled at info level")
	}
	if !Enabled(ctx, log.Logger, slog.LevelWarn) {
		t.Error("warn reported as disabled at info level")
	}
}
