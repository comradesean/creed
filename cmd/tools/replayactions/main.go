// Command replayactions credits Uplay actions the game already reported and
// this server refused.
//
// UplayWin's two completion reports -- SetActionCompleted (8), one code as it
// is earned, and SetActionsCompleted (9), the whole completed set at every
// login -- both went unanswered until 2026-08-25. Every one of them is in the
// logs with its body, so what the player earned is recoverable without them
// having to earn it again.
//
// It reads the codes back out of the recorded bodies and credits them through
// the same store call the live handler uses, which makes each grant once. Safe
// to run twice.
//
//	go run ./cmd/tools/replayactions -db runtime/data/acbserver.sqlite -logs runtime/logs
//	go run ./cmd/tools/replayactions -apply    # without this it only reports
package main

import (
	"context"
	"flag"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"time"

	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/store"
	"github.com/comradesean/acb-server/internal/uplay"
)

// Both reports carry a culture name after the codes; method 8 sends one bare
// code, method 9 a list of them.
var line = regexp.MustCompile(`principal=(\d+).*protocol=UplayWin method=([89]) body=([0-9a-f]+)`)

func main() {
	dbPath := flag.String("db", "runtime/data/acbserver.sqlite", "player database")
	logDir := flag.String("logs", "runtime/logs", "directory of server logs to read")
	catalogPath := flag.String("catalog", "runtime/assets/uplay/catalog.json", "action catalog, for the award")
	apply := flag.Bool("apply", false, "actually credit; without it, only report")
	flag.Parse()

	if err := run(*dbPath, *logDir, *catalogPath, *apply); err != nil {
		fmt.Fprintln(os.Stderr, "error:", err)
		os.Exit(1)
	}
}

func run(dbPath, logDir, catalogPath string, apply bool) error {
	ctx := context.Background()

	catalog, err := uplay.LoadCatalog(catalogPath)
	if err != nil {
		return fmt.Errorf("reading the catalog: %w", err)
	}
	db, err := store.Open(ctx, dbPath)
	if err != nil {
		return fmt.Errorf("opening the database: %w", err)
	}
	defer db.Close()

	logs, err := filepath.Glob(filepath.Join(logDir, "acbserver-*.log"))
	if err != nil {
		return err
	}

	// principal -> the codes it was ever seen reporting
	found := map[uint32]map[string]bool{}
	for _, name := range logs {
		data, err := os.ReadFile(name)
		if err != nil {
			return err
		}
		for _, m := range line.FindAllStringSubmatch(string(data), -1) {
			var principal uint32
			fmt.Sscanf(m[1], "%d", &principal)
			codes, err := decodeCodes(m[2], m[3])
			if err != nil {
				fmt.Printf("  skipping a %s body in %s: %v\n", m[2], filepath.Base(name), err)
				continue
			}
			if found[principal] == nil {
				found[principal] = map[string]bool{}
			}
			for _, c := range codes {
				found[principal][c] = true
			}
		}
	}

	if len(found) == 0 {
		fmt.Println("no completion reports in those logs")
		return nil
	}

	now := time.Now().Unix()
	for _, principal := range sortedKeys(found) {
		account, ok, err := db.AccountOf(ctx, principal)
		if err != nil {
			return err
		}
		if !ok {
			fmt.Printf("principal %d: no Ubisoft account linked, skipping %v\n",
				principal, keys(found[principal]))
			continue
		}

		for _, code := range sortedStrings(found[principal]) {
			entry, known := catalog.Action(code)
			if !known {
				fmt.Printf("principal %d: code %q is not in the catalog, skipping\n", principal, code)
				continue
			}
			if !apply {
				fmt.Printf("principal %d: would credit %q (%s, %d units)\n",
					principal, code, entry.Name, entry.Award)
				continue
			}
			first, err := db.UbiCompleteAction(ctx, account, code, entry.Award, now)
			if err != nil {
				return err
			}
			if first {
				fmt.Printf("principal %d: credited %q (%s, %d units)\n",
					principal, code, entry.Name, entry.Award)
			} else {
				fmt.Printf("principal %d: %q was already recorded\n", principal, code)
			}
		}

		if apply {
			balance, err := db.UbiBalance(ctx, account)
			if err != nil {
				return err
			}
			fmt.Printf("principal %d: balance is now %d units\n", principal, balance)
		}
	}
	if !apply {
		fmt.Println("\nnothing was written; pass -apply to credit these")
	}
	return nil
}

// decodeCodes reads the codes out of a recorded body. Method 8 carries one
// bare string, method 9 a list of them; both are followed by a culture name.
func decodeCodes(method, body string) ([]string, error) {
	raw, err := hexBytes(body)
	if err != nil {
		return nil, err
	}
	r := qtypes.NewReader(raw)

	if method == "8" {
		code, err := r.String()
		if err != nil {
			return nil, err
		}
		return []string{code}, nil
	}

	n, err := r.ListLen()
	if err != nil {
		return nil, err
	}
	out := make([]string, 0, n)
	for i := 0; i < n; i++ {
		code, err := r.String()
		if err != nil {
			return nil, err
		}
		out = append(out, code)
	}
	return out, nil
}

func hexBytes(s string) ([]byte, error) {
	if len(s)%2 != 0 {
		return nil, fmt.Errorf("odd-length body")
	}
	out := make([]byte, len(s)/2)
	for i := range out {
		var v int
		if _, err := fmt.Sscanf(s[i*2:i*2+2], "%02x", &v); err != nil {
			return nil, err
		}
		out[i] = byte(v)
	}
	return out, nil
}

func sortedKeys(m map[uint32]map[string]bool) []uint32 {
	out := make([]uint32, 0, len(m))
	for k := range m {
		out = append(out, k)
	}
	sort.Slice(out, func(i, j int) bool { return out[i] < out[j] })
	return out
}

func sortedStrings(m map[string]bool) []string {
	out := keys(m)
	sort.Strings(out)
	return out
}

func keys(m map[string]bool) []string {
	out := make([]string, 0, len(m))
	for k := range m {
		out = append(out, k)
	}
	return out
}
