package services

import (
	"testing"

	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

// callFacebook runs one method and returns its reply body.
func callFacebook(t *testing.T, f *ACBProxyGameProfile, method uint32, body []byte) []byte {
	t.Helper()
	svc := f.Service()
	h, ok := svc.Methods[method]
	if !ok {
		t.Fatalf("method %d is not registered", method)
	}
	out, err := h(testContext(), &rmc.Message{
		Protocol: rmc.ProtoACBProxyGameProfile, MethodID: method, Body: body,
	})
	if err != nil {
		t.Fatalf("method %d failed: %v", method, err)
	}
	return out
}

// All nine methods must be registered and named. The client walks the chain
// strictly in order and stops at the first one that does not answer, so a gap
// anywhere silently truncates everything after it.
func TestEveryProjectLegacyMethodIsAnswered(t *testing.T) {
	svc := (&ACBProxyGameProfile{Profile: DefaultFacebookProfile()}).Service()
	for m := uint32(1); m <= 9; m++ {
		if _, ok := svc.Methods[m]; !ok {
			t.Errorf("method %d is not registered", m)
		}
		if svc.Names[m] == "" {
			t.Errorf("method %d has no name", m)
		}
	}
}

// The reply to method 1 is a bare u64, and it must not be zero: the client tests
// it for nothing else, and zero leaves the page on FacebookNotLinked so no other
// call is ever made.
func TestRegisterSaveGameAnswersANonZeroHandle(t *testing.T) {
	f := &ACBProxyGameProfile{Profile: DefaultFacebookProfile()}

	// i8 slot, string label, u32 last save time -- the body a live console sent.
	req := qtypes.NewWriter().I8(0).String("playerseven").U32(1786571273).Bytes()
	body := callFacebook(t, f, MethodGameProfileRegisterSaveGame, req)

	if len(body) != 8 {
		t.Fatalf("replied with %d bytes, want 8", len(body))
	}
	sgid, err := qtypes.NewReader(body).U64()
	if err != nil {
		t.Fatalf("the handle did not decode: %v", err)
	}
	if sgid == 0 {
		t.Error("answered sgid 0, which leaves the page on FacebookNotLinked forever")
	}
}

// The four scalar getters each answer with exactly one u32 and nothing else. A
// longer body is as wrong as a shorter one: the client reads a flat primitive
// with no header.
func TestTheScalarGettersAnswerOneU32(t *testing.T) {
	f := &ACBProxyGameProfile{Profile: FacebookProfile{
		SGID: 1, Cash: 500, Collections: 1, Landmarks: 0x0F, Contracts: 0x03,
	}}
	sgid := qtypes.NewWriter().U64(1).Bytes()

	for _, c := range []struct {
		name   string
		method uint32
		req    []byte
		want   uint32
	}{
		{"cash", MethodGameProfileGetACPLCash, nil, 500},
		{"collections", MethodGameProfileGetACPLCollections, nil, 1},
		{"landmarks", MethodGameProfileGetACPLLandmarks, nil, 0x0F},
		{"contracts", MethodGameProfileGetACPLContracts, sgid, 0x03},
	} {
		body := callFacebook(t, f, c.method, c.req)
		if len(body) != 4 {
			t.Errorf("%s replied with %d bytes, want 4", c.name, len(body))
			continue
		}
		got, err := qtypes.NewReader(body).U32()
		if err != nil {
			t.Errorf("%s did not decode: %v", c.name, err)
			continue
		}
		if got != c.want {
			t.Errorf("%s = %d, want %d", c.name, got, c.want)
		}
	}
}

// The recruit list is a count followed by that many {id, xp} pairs, flat, with
// no per-element header.
func TestGetAssassinsIsACountThenFlatPairs(t *testing.T) {
	f := &ACBProxyGameProfile{Profile: FacebookProfile{
		SGID:      1,
		Assassins: []FacebookAssassin{{ID: 3, XP: 1200}, {ID: 7, XP: 40}},
	}}

	body := callFacebook(t, f, MethodGameProfileGetACPLAssassins, qtypes.NewWriter().U64(1).Bytes())
	if len(body) != 4+2*8 {
		t.Fatalf("replied with %d bytes, want %d", len(body), 4+2*8)
	}

	r := qtypes.NewReader(body)
	n, err := r.ListLen()
	if err != nil || n != 2 {
		t.Fatalf("count = %d (%v), want 2", n, err)
	}
	for i, want := range f.Profile.Assassins {
		id, err := r.U32()
		if err != nil {
			t.Fatalf("recruit %d id: %v", i, err)
		}
		xp, err := r.U32()
		if err != nil {
			t.Fatalf("recruit %d xp: %v", i, err)
		}
		if id != want.ID || xp != want.XP {
			t.Errorf("recruit %d = {%d, %d}, want {%d, %d}", i, id, xp, want.ID, want.XP)
		}
	}
	if r.Remaining() != 0 {
		t.Errorf("%d bytes left over", r.Remaining())
	}
}

// An empty roster is a valid answer and must still carry its zero count, not an
// empty body.
func TestGetAssassinsAnswersAZeroCountWhenEmpty(t *testing.T) {
	f := &ACBProxyGameProfile{Profile: DefaultFacebookProfile()}
	body := callFacebook(t, f, MethodGameProfileGetACPLAssassins, qtypes.NewWriter().U64(1).Bytes())
	if len(body) != 4 {
		t.Fatalf("replied with %d bytes, want 4", len(body))
	}
	if n, _ := qtypes.NewReader(body).ListLen(); n != 0 {
		t.Errorf("count = %d, want 0", n)
	}
}

// The three writes answer with nothing, which is what the client expects and
// what it ignores.
func TestTheWritesAnswerWithNothing(t *testing.T) {
	f := &ACBProxyGameProfile{Profile: DefaultFacebookProfile()}

	roster := qtypes.NewWriter().U64(1).ListLen(1)
	for i := 0; i < 9; i++ {
		roster.U32(uint32(i))
	}

	for _, c := range []struct {
		name   string
		method uint32
		req    []byte
	}{
		{"assassins", MethodGameProfileUpdateAssassins, roster.Bytes()},
		{"contracts", MethodGameProfileUpdateContracts, qtypes.NewWriter().U64(1).U32(3).U32(1).Bytes()},
		{"save game", MethodGameProfileUpdateSaveGame, qtypes.NewWriter().U64(1).U32(1786571273).Bytes()},
	} {
		if body := callFacebook(t, f, c.method, c.req); len(body) != 0 {
			t.Errorf("%s replied with %d bytes, want none", c.name, len(body))
		}
	}
}

// Nothing on this protocol may fail on a body it cannot read. A failure is
// survivable -- it shows "server unavailable" and stops the chain -- but there
// is no reason to take it, and a truncated body is what an unexpected build
// would send.
func TestNoMethodFailsOnAnUnreadableBody(t *testing.T) {
	svc := (&ACBProxyGameProfile{Profile: DefaultFacebookProfile()}).Service()
	for m := uint32(1); m <= 9; m++ {
		for _, body := range [][]byte{nil, {}, {0x01}, {0xFF, 0xFF, 0xFF, 0xFF, 0xFF}} {
			if _, err := svc.Methods[m](testContext(), &rmc.Message{
				Protocol: rmc.ProtoACBProxyGameProfile, MethodID: m, Body: body,
			}); err != nil {
				t.Errorf("method %d failed on a %d-byte body: %v", m, len(body), err)
			}
		}
	}
}

// The default profile links successfully and grants nothing. The second half is
// the one that matters: the cape grant is one-shot per save and cannot be undone
// from this server, so it must never be the by-product of running unconfigured.
func TestTheDefaultProfileGrantsNothing(t *testing.T) {
	p := DefaultFacebookProfile()
	if p.SGID == 0 {
		t.Error("the default sgid is zero, so the page would never leave FacebookNotLinked")
	}
	if p.Collections != 0 {
		t.Error("the default grants the capes, which is irreversible and must be deliberate")
	}
	if p.Cash != 0 || p.Landmarks != 0 || p.Contracts != 0 || len(p.Assassins) != 0 {
		t.Errorf("the default grants something: %+v", p)
	}
}

func TestFacebookProfileFromEnv(t *testing.T) {
	env := func(m map[string]string) func(string) string {
		return func(k string) string { return m[k] }
	}

	t.Run("an empty environment is the default", func(t *testing.T) {
		got, err := FacebookProfileFromEnv(env(nil))
		if err != nil {
			t.Fatalf("unexpected error: %v", err)
		}
		if got.SGID != DefaultFacebookSGID || got.Collections != 0 {
			t.Errorf("got %+v, want the default", got)
		}
	})

	t.Run("every field is read", func(t *testing.T) {
		got, err := FacebookProfileFromEnv(env(map[string]string{
			EnvFacebookSGID:        "42",
			EnvFacebookCash:        "500",
			EnvFacebookCollections: "1",
			EnvFacebookLandmarks:   "0xFF",
			EnvFacebookContracts:   "0b1010",
			EnvFacebookAssassins:   "3:1200, 7:40",
		}))
		if err != nil {
			t.Fatalf("unexpected error: %v", err)
		}
		want := FacebookProfile{
			SGID: 42, Cash: 500, Collections: 1, Landmarks: 0xFF, Contracts: 0b1010,
			Assassins: []FacebookAssassin{{ID: 3, XP: 1200}, {ID: 7, XP: 40}},
		}
		if got.SGID != want.SGID || got.Cash != want.Cash || got.Collections != want.Collections ||
			got.Landmarks != want.Landmarks || got.Contracts != want.Contracts {
			t.Errorf("got %+v, want %+v", got, want)
		}
		if len(got.Assassins) != 2 || got.Assassins[0] != want.Assassins[0] || got.Assassins[1] != want.Assassins[1] {
			t.Errorf("assassins = %+v, want %+v", got.Assassins, want.Assassins)
		}
	})

	t.Run("a zero sgid is refused", func(t *testing.T) {
		if _, err := FacebookProfileFromEnv(env(map[string]string{EnvFacebookSGID: "0"})); err == nil {
			t.Error("a zero sgid was accepted; it makes every other call unreachable")
		}
	})

	for _, c := range []struct {
		name string
		vars map[string]string
	}{
		{"a number that is not one", map[string]string{EnvFacebookCash: "lots"}},
		{"a u32 that overflows", map[string]string{EnvFacebookLandmarks: "0x1FFFFFFFF"}},
		{"a recruit with no colon", map[string]string{EnvFacebookAssassins: "3"}},
		{"a recruit with no id", map[string]string{EnvFacebookAssassins: "x:5"}},
		{"a recruit with no xp", map[string]string{EnvFacebookAssassins: "3:x"}},
	} {
		t.Run(c.name+" is refused", func(t *testing.T) {
			if _, err := FacebookProfileFromEnv(env(c.vars)); err == nil {
				t.Errorf("%v was accepted", c.vars)
			}
		})
	}
}
