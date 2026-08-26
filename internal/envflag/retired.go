package envflag

import "fmt"

// Retired is a setting that no longer exists, and what replaced it.
type Retired struct {
	Name        string
	Replacement string
	Why         string
}

// CheckRetired fails when a setting that has been retired is still set.
//
// The alternative is worse than it sounds. A renamed setting that is merely
// ignored reads as "this line does nothing" only if somebody looks; what
// actually happens is that the server falls back to the default, which for
// every one of these is the permissive one. An operator who had written
// `enforce` would be running with the check off and no indication of it. A
// server that refuses to start says so in the one place they cannot miss.
func CheckRetired(lookup func(string) string, retired ...Retired) error {
	for _, r := range retired {
		if lookup(r.Name) == "" {
			continue
		}
		return fmt.Errorf("%s has been retired: %s. Use %s instead, which takes the same off/log/enforce values",
			r.Name, r.Why, r.Replacement)
	}
	return nil
}
