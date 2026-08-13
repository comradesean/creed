package services

import "sync"

// NewRegistrations remembers which consoles have just created an account, so
// that the one question the link app asks about it can be answered truthfully.
//
// The link app shows the same welcome page after a registration and after a
// sign-in, and picks between "Congratulations, you now have your very own
// Ubisoft account!" with "you've just earned 10 Uplay Units" and the returning
// player's "Thanks for playing with us!". It decides from **the number of
// elements in UplayWin method 7's reply and nothing else**: the completion
// callback at 0x13EF94 in UPlayBrowser.ppu.elf reads the list's size, stores
// `count != 0` into the controller at +0x6C, and frees the list without looking
// at it. A non-empty answer means "new account".
//
// The client cannot tell us which it is -- it issues the identical call from
// both paths, its registration tail and its sign-in tail -- so the server has to
// remember. That is all this is.
//
// A mark is consumed by the first reading, because the question being asked is
// "did this console just register", and it stops being true the moment it has
// been answered. Nothing is persisted: a registration and the welcome page that
// follows it are seconds apart in one session, and a mark that outlived a
// restart would tell a returning player they had just signed up.
type NewRegistrations struct {
	mu sync.Mutex
	m  map[uint32]bool
}

// Mark records that this principal has just created an account.
func (n *NewRegistrations) Mark(principal uint32) {
	if n == nil {
		return
	}
	n.mu.Lock()
	defer n.mu.Unlock()
	if n.m == nil {
		n.m = map[uint32]bool{}
	}
	n.m[principal] = true
}

// Take reports whether this principal has just created an account, and forgets
// it. A second reading is false, which is correct: by then they are a returning
// player like any other.
func (n *NewRegistrations) Take(principal uint32) bool {
	if n == nil {
		return false
	}
	n.mu.Lock()
	defer n.mu.Unlock()
	if !n.m[principal] {
		return false
	}
	delete(n.m, principal)
	return true
}
