package services

import (
	"bytes"
	"testing"

	"github.com/comradesean/acb-server/internal/qtypes"
	"github.com/comradesean/acb-server/internal/rmc"
)

func newsReply(t *testing.T, n *News, method uint32, body []byte) []byte {
	t.Helper()
	router := rmc.NewRouter()
	router.Register(n.Service())
	out, err := router.Dispatch(&rmc.Context{Account: &rmc.Account{PID: 1000}}, &rmc.Message{
		Protocol:  rmc.ProtoNews,
		MethodID:  method,
		IsRequest: true,
		CallID:    30,
		Body:      body,
	})
	if err != nil {
		t.Fatalf("Dispatch: %v", err)
	}
	return out
}

// headersRequest is what the client sends: a recipient, then a result range.
func headersRequest(recipient, recipientType, offset, size uint32) []byte {
	return qtypes.NewWriter().U32(recipient).U32(recipientType).U32(offset).U32(size).Bytes()
}

// The text reaches the client as a news header's title. It is the only string
// on either news protocol that can carry it: the channel is a container, and a
// header's other string is its link.
func TestNewsTextIsPublishedAsAHeader(t *testing.T) {
	n := NewNews()
	out := newsReply(t, n, MethodGetNewsHeaders, headersRequest(NewsChannelID, NewsRecipientGathering, 0, 20))

	r := qtypes.NewReader(out)
	if count, _ := r.ListLen(); count != 1 {
		t.Fatalf("header count = %d, want 1", count)
	}
	if !bytes.Contains(out, []byte(DefaultNewsText)) {
		t.Errorf("the reply does not carry %q", DefaultNewsText)
	}
}

// The client asks about the channel by the identifier UbiNews published, so
// answering any other recipient with our news would be answering a question
// that was not asked.
func TestNewsIsOnlyPublishedToItsOwnChannel(t *testing.T) {
	n := NewNews()
	for _, req := range [][]byte{
		headersRequest(NewsChannelID+1, NewsRecipientGathering, 0, 20),
		headersRequest(NewsChannelID, NewsRecipientGathering+1, 0, 20),
	} {
		if out := newsReply(t, n, MethodGetNewsHeaders, req); !bytes.Equal(out, []byte{0, 0, 0, 0}) {
			t.Errorf("recipient %x got %x, want an empty list", req, out)
		}
	}
}

// No news means no headers, never a header with an empty title.
//
// Three zero-length strings on UbiAccountManagement method 5 crashed the
// console, so the rule this asserts is not a tidiness preference: a count of
// zero is safe because nothing walks it, and an empty string is not.
func TestNoNewsPublishesNoHeaderRatherThanAnEmptyOne(t *testing.T) {
	n := NewNews()
	n.Text = ""

	out := newsReply(t, n, MethodGetNewsHeaders, headersRequest(NewsChannelID, NewsRecipientGathering, 0, 20))
	if !bytes.Equal(out, []byte{0, 0, 0, 0}) {
		t.Fatalf("headers = %x, want an empty list", out)
	}
	if count := newsReply(t, n, MethodGetNumberOfNews, qtypes.NewWriter().U32(NewsChannelID).U32(NewsRecipientGathering).Bytes()); !bytes.Equal(count, []byte{0, 0, 0, 0}) {
		t.Errorf("count = %x, want zero", count)
	}
}

// A header is the shape the client's decoder reads, and none of its strings is
// empty.
//
// This walks the reply exactly as `EBOOT.elf` does -- five u32s, one DateTime,
// two u32s, three strings, per the readers at 0x7483C4 and 0x75DF44 -- so the
// leftover-bytes check at the end is the real assertion. It is what would have
// caught the previous layout, which carried a string in the middle and three
// DateTimes, and so was misread from its fifth field onwards.
func TestAHeaderIsTheShapeTheClientDecodes(t *testing.T) {
	n := NewNews()
	out := newsReply(t, n, MethodGetNewsHeaders, headersRequest(NewsChannelID, NewsRecipientGathering, 0, 20))

	r := qtypes.NewReader(out)
	r.ListLen()
	for range 5 {
		r.U32()
	}
	r.U64()
	for range 2 {
		r.U32()
	}

	// The first string is the one the title menu draws and the third is the
	// link it opens; the middle one is decoded and never read.
	text, err := r.String()
	if err != nil {
		t.Fatalf("reading the text: %v", err)
	}
	publisher, err := r.String()
	if err != nil {
		t.Fatalf("reading the publisher name: %v", err)
	}
	link, err := r.String()
	if err != nil {
		t.Fatalf("reading the link: %v", err)
	}
	if text != DefaultNewsText {
		t.Errorf("the first string is %q, want the news text -- that slot is the visible one", text)
	}
	for name, s := range map[string]string{"text": text, "publisher name": publisher, "link": link} {
		if s == "" {
			t.Errorf("the %s is empty, which is the shape that crashed the console on 0x1D", name)
		}
	}
	if r.Remaining() != 0 {
		t.Errorf("%d bytes left over, so the header is not the shape the client decodes", r.Remaining())
	}
}

// The count and the headers have to agree: the client asks for the count in one
// pass and the headers in another.
func TestNewsCountMatchesTheHeadersPublished(t *testing.T) {
	n := NewNews()
	count := newsReply(t, n, MethodGetNumberOfNews, qtypes.NewWriter().U32(NewsChannelID).U32(NewsRecipientGathering).Bytes())
	headers := newsReply(t, n, MethodGetNewsHeaders, headersRequest(NewsChannelID, NewsRecipientGathering, 0, 20))

	want, _ := qtypes.NewReader(count).U32()
	got, _ := qtypes.NewReader(headers).ListLen()
	if uint32(got) != want {
		t.Errorf("GetNumberOfNews says %d, GetNewsHeaders sends %d", want, got)
	}
}
