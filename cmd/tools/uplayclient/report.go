package main

import (
	"fmt"
	"io"
	"os"
	"strings"
)

// Report prints one line per acceptance decision, each carrying where the
// decision came from.
//
// Two sources exist and they are never mixed. "elf 0xNNNN" means the check was
// read out of UPlayBrowser.ppu.elf at that address and fails the way the binary
// fails. "assumed" means the check is this tool's, made because the exchange
// cannot proceed without it, and the binary was not consulted; an assumed check
// is a hint, not a statement about what the real client would accept.
type Report struct {
	step   string
	failed bool
	steps  int

	// out is where the report goes, so a test can read what was decided.
	out io.Writer
}

func (r *Report) w() io.Writer {
	if r.out == nil {
		return os.Stdout
	}
	return r.out
}

// elf tags a check that was read out of the binary at the given address.
func elf(addr string) string { return "elf " + addr }

// assumed tags a check this tool makes on its own account.
const assumed = "assumed"

func (r *Report) Step(name string) {
	r.steps++
	r.step = name
	fmt.Fprintf(r.w(), "\n== %d. %s\n", r.steps, name)
}

// Note records something observed, which carries no verdict.
func (r *Report) Note(format string, args ...any) {
	fmt.Fprintf(r.w(), "   -- %s\n", fmt.Sprintf(format, args...))
}

// Accept records a check that passed.
func (r *Report) Accept(source, format string, args ...any) {
	fmt.Fprintf(r.w(), "   ACCEPT (%s) %s\n", source, fmt.Sprintf(format, args...))
}

// Reject records a check that failed, with the reason the source would give.
func (r *Report) Reject(source, format string, args ...any) {
	r.failed = true
	fmt.Fprintf(r.w(), "   REJECT (%s) %s\n", source, fmt.Sprintf(format, args...))
}

// Check accepts or rejects on a condition.
func (r *Report) Check(ok bool, source, format string, args ...any) bool {
	if ok {
		r.Accept(source, format, args...)
	} else {
		r.Reject(source, format, args...)
	}
	return ok
}

// Verdict prints a decode verdict, indented, and fails the run if it rejected.
func (r *Report) Verdict(v Verdict) {
	for _, line := range strings.Split(v.String(), "\n") {
		fmt.Fprintf(r.w(), "   %s\n", line)
	}
	if !v.Accepted {
		r.failed = true
	}
}

// Fail records that the step could not be carried out at all.
func (r *Report) Fail(format string, args ...any) {
	r.failed = true
	fmt.Fprintf(r.w(), "   ABORT  %s\n", fmt.Sprintf(format, args...))
}

// Finish returns the exit code, so this tool works as a regression test.
func (r *Report) Finish() int {
	fmt.Fprintln(r.w())
	if r.failed {
		fmt.Fprintln(r.w(), "RESULT: the real client would reject this")
		return 1
	}
	fmt.Fprintln(r.w(), "RESULT: every check read out of the binary and the movie was satisfied")
	return 0
}
