package gateway

import (
	"context"
	"encoding/hex"
	"net"
	"testing"
	"time"

	"github.com/comradesean/acb-server/internal/prudp"
)

// panickingHandler always panics, standing in for whatever bug or hostile
// input would otherwise take an endpoint down over one datagram.
type panickingHandler struct{}

func (panickingHandler) HandlePacket(context.Context, Responder, net.Addr, *prudp.Packet) error {
	panic("simulated handler panic")
}

// A panic anywhere in handling one datagram must not take the read loop down
// with it: the server has other peers to serve, and a peer's own malformed or
// adversarial input is exactly the kind of thing that could trigger one.
func TestPanicHandlingADatagramDoesNotStopTheServer(t *testing.T) {
	log, buf := jsonLog()
	codec := prudp.NewCodec("HgBfd54p", []byte("CD&ML"))

	srv := &Server{Name: "test", Codec: codec, Handler: panickingHandler{}, Log: log}

	ctx, cancel := context.WithCancel(t.Context())
	defer cancel()

	done := make(chan error, 1)
	go func() { done <- srv.ListenAndServe(ctx, "127.0.0.1:0") }()

	addr := waitForListener(t, srv)

	client, err := net.DialUDP("udp", nil, addr)
	if err != nil {
		t.Fatal(err)
	}
	defer client.Close()

	synBytes, err := hex.DecodeString(realSyn)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := client.Write(synBytes); err != nil {
		t.Fatal(err)
	}

	// The read loop has to still be alive to answer this second datagram --
	// if the panic had escaped handleDatagram and crashed the goroutine, or
	// the process, nothing would ever be listening to receive it.
	deadline := time.Now().Add(2 * time.Second)
	for {
		if _, err := client.Write(synBytes); err != nil {
			t.Fatal(err)
		}
		recs := records(t, buf)
		if find(recs, "panic handling datagram") != nil {
			break
		}
		if time.Now().After(deadline) {
			t.Fatal("the panic was never logged; the read loop may have died silently")
		}
		time.Sleep(10 * time.Millisecond)
	}

	select {
	case err := <-done:
		t.Fatalf("ListenAndServe returned early (the panic escaped it): %v", err)
	default:
		// Still running, which is the point.
	}
}
