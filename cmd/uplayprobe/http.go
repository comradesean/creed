package main

import (
	"fmt"
	"io"
	"net/http"
	"net/url"
	"strconv"
	"strings"
	"time"
)

// response is one HTTP exchange, kept whole so a step can check the headers as
// well as the body. The overlay's own HTTP layer is libcurl, which reads the
// declared length, so a Content-Length that disagrees with the body is a real
// fault rather than a cosmetic one.
type response struct {
	Status  int
	Header  http.Header
	Body    []byte
	Elapsed time.Duration
}

func (r *response) ContentType() string { return r.Header.Get("Content-Type") }

// fetcher issues requests and reports them into the run's log.
type fetcher struct {
	client *http.Client
	rep    *Report
}

func newFetcher(o *options, rep *Report) *fetcher {
	return &fetcher{
		client: &http.Client{
			Timeout: o.timeout,
			// The overlay follows nothing: it fetches literal URLs from a
			// service that answers them directly. A redirect would be a
			// finding, so surface it rather than chasing it.
			CheckRedirect: func(*http.Request, []*http.Request) error {
				return http.ErrUseLastResponse
			},
		},
		rep: rep,
	}
}

// Get performs a GET and reports it against a step.
func (f *fetcher) Get(s *Step, rawurl string) (*response, error) {
	return f.do(s, http.MethodGet, rawurl, "", nil)
}

// PostForm performs a POST carrying form-encoded parameters, which is one of
// the two shapes the server accepts for the overlay's writes.
func (f *fetcher) PostForm(s *Step, rawurl string, values url.Values) (*response, error) {
	return f.do(s, http.MethodPost, rawurl, "application/x-www-form-urlencoded", []byte(values.Encode()))
}

func (f *fetcher) do(s *Step, method, rawurl, contentType string, body []byte) (*response, error) {
	s.Sent("%s %s", method, rawurl)
	if body != nil {
		s.Note("body: %s", string(body))
	}

	var reader io.Reader
	if body != nil {
		reader = strings.NewReader(string(body))
	}
	req, err := http.NewRequest(method, rawurl, reader)
	if err != nil {
		return nil, err
	}
	if contentType != "" {
		req.Header.Set("Content-Type", contentType)
	}

	start := time.Now()
	resp, err := f.client.Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()

	data, err := io.ReadAll(resp.Body)
	if err != nil {
		return nil, fmt.Errorf("reading the body: %w", err)
	}

	r := &response{Status: resp.StatusCode, Header: resp.Header, Body: data, Elapsed: time.Since(start)}
	s.Got("%d %s, %d bytes, %s, %s", r.Status, http.StatusText(r.Status), len(r.Body), r.ContentType(), r.Elapsed.Round(time.Millisecond))
	return r, nil
}

// CheckLength verifies the declared length against the body. It is a check
// rather than a note because the manifest and the payload have disagreed here
// before, and that is exactly the class of fault this tool exists to catch.
func (r *response) CheckLength(s *Step) {
	declared := r.Header.Get("Content-Length")
	if declared == "" {
		s.Note("no Content-Length header")
		return
	}
	n, err := strconv.Atoi(declared)
	if err != nil {
		s.Fail("Content-Length %q is not a number", declared)
		return
	}
	s.Check(n == len(r.Body), "Content-Length %d matches the %d bytes received", n, len(r.Body))
}

// join builds a URL from a base that is expected to end in a slash.
func join(base, rel string) string {
	if base == "" {
		return rel
	}
	if !strings.HasSuffix(base, "/") {
		base += "/"
	}
	return base + strings.TrimPrefix(rel, "/")
}
