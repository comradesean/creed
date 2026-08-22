package main

import (
	"encoding/base64"
	"encoding/json"
	"net/url"
	"strings"
)

// configPath is the only route the online config service answers.
const configPath = "/OnlineConfigService.svc/GetOnlineConfig"

// entry is one configuration setting. The client models every setting as a
// name with a list of values, so a name with no values is as much a fault as a
// missing name.
type entry struct {
	Name   string   `json:"Name"`
	Values []string `json:"Values"`
}

// required are the keys the overlay reads. Missing any one of them leaves it
// resolving a service URL against an empty string, which is how a request for
// XML/... ends up arriving on the content path.
var required = []string{
	"uplay_WebServiceBaseUrl",
	"uplay_PackageBaseUrl",
	"uplay_DynContentBaseUrl",
	"SandboxUrlPS3",
}

// stepOnlineConfig performs the bootstrap the overlay does before anything
// else, and records the base URLs the rest of the run resolves against.
func stepOnlineConfig(rep *Report, f *fetcher, st *state) {
	s := rep.Begin("1. online config")

	ticket := st.opts.psnTicket
	if ticket == "" {
		// The server does not read the ticket -- it cannot verify Sony's
		// signature and does not need to, since identity is established over
		// RMC -- but the client always sends one, so send something.
		ticket = base64.StdEncoding.EncodeToString([]byte("uplayprobe placeholder psn ticket"))
	}

	q := url.Values{}
	q.Set("onlineConfigID", st.opts.configID)
	q.Set("target", "client")
	q.Set("psnTicket", ticket)
	u := "http://" + st.opts.server + configPath + "?" + q.Encode()

	resp, err := f.Get(s, u)
	if err != nil {
		s.Fail("the request failed: %v", err)
		st.fillDefaults()
		return
	}
	rep.Dump("online config", resp.Body)

	if !s.Check(resp.Status == 200, "status is 200") {
		st.fillDefaults()
		return
	}
	resp.CheckLength(s)
	s.Check(strings.Contains(resp.ContentType(), "json"), "content type is JSON, not %q", resp.ContentType())

	// The client parses this with a hand-rolled scanner looking for "Name":"
	// and ","Values":[ rather than with a JSON parser, so an array is the only
	// shape it can read.
	var entries []entry
	if err := json.Unmarshal(resp.Body, &entries); err != nil {
		s.Fail("the body is not a JSON array of settings: %v", err)
		st.fillDefaults()
		return
	}
	s.Check(len(entries) > 0, "the array carries %d settings", len(entries))

	values := map[string]string{}
	for _, e := range entries {
		if len(e.Values) == 0 {
			s.Fail("%s has no values", e.Name)
			continue
		}
		values[e.Name] = e.Values[0]
	}

	for _, name := range required {
		v, ok := values[name]
		if !s.Check(ok && v != "", "%s is present and non-empty", name) {
			continue
		}
		s.Note("%s = %s", name, v)
	}

	// The overlay appends XML/ to the web service base and resolves its
	// templates against the result, so a base that does not end in a slash
	// silently produces a different path.
	if v := values["uplay_WebServiceBaseUrl"]; v != "" {
		s.Check(strings.HasSuffix(v, "/"), "uplay_WebServiceBaseUrl ends in a slash")
	}
	if v := values["uplay_PackageBaseUrl"]; v != "" {
		s.Check(strings.HasSuffix(v, "/"), "uplay_PackageBaseUrl ends in a slash")
	}

	// Overrides win, so a single step can be pointed somewhere else while the
	// config step still runs and still checks.
	if st.webBase == "" {
		st.webBase = values["uplay_WebServiceBaseUrl"]
	}
	if st.pkgBase == "" {
		st.pkgBase = values["uplay_PackageBaseUrl"]
	}
	if st.dynBase == "" {
		st.dynBase = values["uplay_DynContentBaseUrl"]
	}
	if st.sandbox == "" {
		st.sandbox = values["SandboxUrlPS3"]
	}
	st.fillDefaults()
}
