package main

import (
	"fmt"
	"os"
	"strings"
)

// Report accumulates the outcome of every step so the run can end with one
// verdict and one exit status.
//
// Steps print as they run rather than at the end: the point of this tool is to
// replace a game launch, and a run that stalls should still have said how far
// it got.
type Report struct {
	steps   []*Step
	verbose bool
}

// Step is one stage of the client's boot sequence.
type Step struct {
	Name string

	checks int
	failed []string
	warned []string

	// skipped records that the step was not selected, so a partial run reads
	// differently from a passing one.
	skipped bool
}

func (r *Report) Begin(name string) *Step {
	s := &Step{Name: name}
	r.steps = append(r.steps, s)
	fmt.Printf("\n=== %s ===\n", name)
	return s
}

// Skip records a step that was not selected.
func (r *Report) Skip(name string) *Step {
	s := &Step{Name: name, skipped: true}
	r.steps = append(r.steps, s)
	return s
}

// Sent describes a request. Every step prints what it sent as well as what came
// back, because a failure is as often the request's fault as the server's.
func (s *Step) Sent(format string, args ...any) {
	fmt.Printf("  --> %s\n", fmt.Sprintf(format, args...))
}

// Got describes a response.
func (s *Step) Got(format string, args ...any) {
	fmt.Printf("  <-- %s\n", fmt.Sprintf(format, args...))
}

// Note records something observed that is neither a check nor a fault.
func (s *Step) Note(format string, args ...any) {
	fmt.Printf("      %s\n", fmt.Sprintf(format, args...))
}

// Check records an assertion the real client would make.
func (s *Step) Check(ok bool, format string, args ...any) bool {
	s.checks++
	what := fmt.Sprintf(format, args...)
	if ok {
		fmt.Printf("   ok  %s\n", what)
		return true
	}
	fmt.Printf("  FAIL %s\n", what)
	s.failed = append(s.failed, what)
	return false
}

// Fail records a fault that is not phrased as an assertion, such as a transport
// error that stopped the step.
func (s *Step) Fail(format string, args ...any) {
	what := fmt.Sprintf(format, args...)
	s.checks++
	fmt.Printf("  FAIL %s\n", what)
	s.failed = append(s.failed, what)
}

// Warn records something the client would tolerate but that is worth seeing --
// a documented call the server does not answer, for instance. Warnings do not
// fail the run unless -strict is given, which is decided at the end.
func (s *Step) Warn(format string, args ...any) {
	what := fmt.Sprintf(format, args...)
	fmt.Printf("  warn %s\n", what)
	s.warned = append(s.warned, what)
}

func (s *Step) OK() bool { return len(s.failed) == 0 }

// Dump prints a body when running verbosely, truncated so a package payload
// cannot bury the report.
func (r *Report) Dump(label string, body []byte) {
	if !r.verbose {
		return
	}
	const limit = 4096
	text := string(body)
	if len(text) > limit {
		text = text[:limit] + fmt.Sprintf("\n      ... (%d bytes total)", len(body))
	}
	fmt.Printf("      %s:\n%s\n", label, indent(text))
}

func indent(s string) string {
	lines := strings.Split(s, "\n")
	for i, l := range lines {
		lines[i] = "        " + l
	}
	return strings.Join(lines, "\n")
}

// Finish prints the summary and returns the process exit status.
func (r *Report) Finish(strict bool) int {
	fmt.Printf("\n=== summary ===\n")

	failed, warned := 0, 0
	for _, s := range r.steps {
		switch {
		case s.skipped:
			fmt.Printf("  SKIP %s\n", s.Name)
			continue
		case s.OK():
			fmt.Printf("  PASS %s (%d checks", s.Name, s.checks)
		default:
			failed++
			fmt.Printf("  FAIL %s (%d checks, %d failed", s.Name, s.checks, len(s.failed))
		}
		if len(s.warned) > 0 {
			warned += len(s.warned)
			fmt.Printf(", %d warnings", len(s.warned))
		}
		fmt.Printf(")\n")
		for _, f := range s.failed {
			fmt.Printf("       - %s\n", f)
		}
	}

	switch {
	case failed > 0:
		fmt.Fprintf(os.Stdout, "\n%d step(s) failed\n", failed)
		return 1
	case strict && warned > 0:
		fmt.Fprintf(os.Stdout, "\n%d warning(s), and -strict was given\n", warned)
		return 1
	}
	fmt.Fprintf(os.Stdout, "\nall selected steps passed\n")
	return 0
}
