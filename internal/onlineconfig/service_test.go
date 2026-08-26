package onlineconfig

import (
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func testService() *Service {
	return New(Config{Advertise: "192.168.1.100", AuthPort: 21030}, nil)
}

// The client parses the response by scanning for these exact literals in
// Client/OnlineConfig/JsonParser.cpp. If our encoding ever drifts (extra
// whitespace, different key order within an object) the client stops seeing
// any configuration at all, so assert on the raw bytes rather than on a
// decoded structure.
func TestResponseContainsParserLiterals(t *testing.T) {
	body := doRequest(t, Path+"?onlineConfigID=1ebebc7e4d514f60a3f15f90029adf1e&target=client")

	for _, literal := range []string{`"Name":"`, `","Values":[`} {
		if !strings.Contains(body, literal) {
			t.Errorf("response does not contain parser literal %q\nbody: %s", literal, body)
		}
	}
}

// The station URL is what tells the client where the authentication server
// lives. Its syntax comes from Transport/Interface/StationURL.cpp.
func TestSandboxURLPointsAtAuthServer(t *testing.T) {
	body := doRequest(t, Path)

	var entries []Entry
	if err := json.Unmarshal([]byte(body), &entries); err != nil {
		t.Fatalf("response is not valid JSON: %v\nbody: %s", err, body)
	}

	want := "prudp:/address=192.168.1.100;port=21030"
	for _, name := range []string{"SandboxUrlPS3", "TrackingSandboxURLPS3"} {
		got, ok := lookup(entries, name)
		if !ok {
			t.Errorf("missing required PS3 config key %q", name)
			continue
		}
		if got != want {
			t.Errorf("%s = %q, want %q", name, got, want)
		}
	}
}

// Forward slashes must not be backslash-escaped. The client's JSON reader is
// hand-rolled and is not guaranteed to unescape them, whereas a plain slash is
// correct whether or not it unescapes.
func TestURLsAreNotEscaped(t *testing.T) {
	body := doRequest(t, Path)
	if strings.Contains(body, `\/`) {
		t.Errorf("response contains escaped forward slashes:\n%s", body)
	}
}

func TestUplayEndpointsAdvertised(t *testing.T) {
	body := doRequest(t, Path)

	var entries []Entry
	if err := json.Unmarshal([]byte(body), &entries); err != nil {
		t.Fatalf("response is not valid JSON: %v", err)
	}

	for _, name := range []string{
		"uplay_WebServiceBaseUrl",
		"uplay_DownloadServiceUrl",
		"uplay_DynContentBaseUrl",
		"uplay_DynContentSecureBaseUrl",
		"uplay_LinkappBaseUrl",
		"uplay_PackageBaseUrl",
	} {
		got, ok := lookup(entries, name)
		if !ok {
			t.Errorf("missing Uplay config key %q", name)
			continue
		}
		if !strings.HasPrefix(got, "http://192.168.1.100") {
			t.Errorf("%s = %q, want it pointed at our server", name, got)
		}
	}
}

func TestUnknownPathIsNotFound(t *testing.T) {
	rec := httptest.NewRecorder()
	testService().Handler().ServeHTTP(rec, httptest.NewRequest(http.MethodGet, "/something/else", nil))

	if rec.Code != http.StatusNotFound {
		t.Errorf("status = %d, want %d", rec.Code, http.StatusNotFound)
	}
}

func doRequest(t *testing.T, target string) string {
	t.Helper()

	rec := httptest.NewRecorder()
	testService().Handler().ServeHTTP(rec, httptest.NewRequest(http.MethodGet, target, nil))

	res := rec.Result()
	defer res.Body.Close()

	if res.StatusCode != http.StatusOK {
		t.Fatalf("status = %d, want %d", res.StatusCode, http.StatusOK)
	}
	if ct := res.Header.Get("Content-Type"); ct != "application/json; charset=utf-8" {
		t.Errorf("Content-Type = %q", ct)
	}

	body, err := io.ReadAll(res.Body)
	if err != nil {
		t.Fatalf("reading body: %v", err)
	}
	return string(body)
}

func lookup(entries []Entry, name string) (string, bool) {
	for _, e := range entries {
		if e.Name == name && len(e.Values) > 0 {
			return e.Values[0], true
		}
	}
	return "", false
}

// The session is offered as a cookie as well as in the base URL. The cookie is
// the better carrier -- it stays out of the request path -- but whether this
// client's jar is enabled has never been established, so both are sent and the
// REST surface takes whichever comes back.
func TestTheSessionIsOfferedAsACookie(t *testing.T) {
	const token = "abcdefghijklmnopqrstuvwxyz012345"

	svc := New(Config{
		Advertise: "192.168.1.100",
		AuthPort:  21030,
		IdentifyUplay: func(context.Context, string) (string, bool) {
			return token, true
		},
	}, nil)

	rec := httptest.NewRecorder()
	svc.Handler().ServeHTTP(rec, httptest.NewRequest(http.MethodGet,
		"/OnlineConfigService.svc/GetOnlineConfig?onlineConfigID=x&target=client&psnTicket=y", nil))

	if rec.Code != http.StatusOK {
		t.Fatalf("status = %d, want 200", rec.Code)
	}

	var found *http.Cookie
	for _, c := range rec.Result().Cookies() {
		if c.Name == SessionCookie {
			found = c
		}
	}
	if found == nil {
		t.Fatal("no session cookie was set")
	}
	if found.Value != token {
		t.Errorf("cookie carries %q, want the minted token", found.Value)
	}
	if found.Path != "/" {
		t.Errorf("cookie path = %q, want / so it reaches the REST paths", found.Path)
	}
	// This client has no TLS at all, so a Secure cookie would never be sent.
	if found.Secure {
		t.Error("cookie is marked Secure; the overlay has no TLS and would never send it")
	}

	// And it is still in the base URL, for the case where the jar is off.
	if !strings.Contains(rec.Body.String(), SessionPrefix+token) {
		t.Error("the base URL no longer carries the session; the cookie is not yet proven")
	}
}

// A request this server cannot identify still gets its configuration: the game
// needs the station URLs whether or not the overlay can be named.
func TestAnUnidentifiedRequestStillGetsItsConfiguration(t *testing.T) {
	svc := New(Config{Advertise: "192.168.1.100", AuthPort: 21030}, nil)

	rec := httptest.NewRecorder()
	svc.Handler().ServeHTTP(rec, httptest.NewRequest(http.MethodGet,
		"/OnlineConfigService.svc/GetOnlineConfig?onlineConfigID=x&target=client", nil))

	if rec.Code != http.StatusOK {
		t.Fatalf("status = %d, want 200", rec.Code)
	}
	if len(rec.Result().Cookies()) != 0 {
		t.Error("a session cookie was set for a request that named nobody")
	}
	if !strings.Contains(rec.Body.String(), "SandboxUrlPS3") {
		t.Error("the station URLs are missing; a boot needs them regardless of Uplay")
	}
}

// The carrier switch exists to settle whether the overlay's cookie jar is on,
// by taking the other carrier away.
func TestSessionCarrierSelectsHowTheTokenIsHandedOver(t *testing.T) {
	const token = "abcdefghijklmnopqrstuvwxyz012345"

	for _, tc := range []struct {
		carrier    string
		wantCookie bool
		wantPath   bool
	}{
		{"", true, true},        // the default: both, so neither is lost
		{"both", true, true},    //
		{"cookie", true, false}, // the elimination test
		{"path", false, true},   // what this client is known to answer to
	} {
		t.Run("carrier="+tc.carrier, func(t *testing.T) {
			svc := New(Config{
				Advertise:      "192.168.1.100",
				AuthPort:       21030,
				SessionCarrier: tc.carrier,
				IdentifyUplay: func(context.Context, string) (string, bool) {
					return token, true
				},
			}, nil)

			rec := httptest.NewRecorder()
			svc.Handler().ServeHTTP(rec, httptest.NewRequest(http.MethodGet,
				"/OnlineConfigService.svc/GetOnlineConfig?onlineConfigID=x&target=client&psnTicket=y", nil))

			gotCookie := false
			for _, c := range rec.Result().Cookies() {
				if c.Name == SessionCookie && c.Value == token {
					gotCookie = true
				}
			}
			if gotCookie != tc.wantCookie {
				t.Errorf("cookie set = %v, want %v", gotCookie, tc.wantCookie)
			}

			gotPath := strings.Contains(rec.Body.String(), SessionPrefix+token)
			if gotPath != tc.wantPath {
				t.Errorf("path segment present = %v, want %v", gotPath, tc.wantPath)
			}
		})
	}
}
