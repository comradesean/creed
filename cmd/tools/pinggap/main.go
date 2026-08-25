// Command pinggap measures the client's keepalive behaviour from capture
// files: the interval between inbound PINGs per peer, and every long silence
// between any two inbound datagrams from the same peer, with what ended it.
//
// It exists because the reap threshold (internal/gateway/reap.go) had to be a
// measurement rather than a guess. The binary's own settings table says the
// ping interval is 1000 ms (0x146ba30); the wire says ~10.03 s at the median
// across every capture in ref/captures, and the longest silence any surviving
// connection showed was 20.02 s. Every longer gap was ended by a SYN or a
// DISCONNECT -- a restart or a goodbye, not a live connection -- which is what
// makes silence past that a safe signal that the client is gone.
//
// A gap's ending packet is the thing to read: the client reuses its address
// across restarts, so a gap ended by a SYN spans a client restart and says
// nothing about how quiet a live connection can be.
//
//	go run ./cmd/tools/pinggap ref/captures/*-rdv.acbcap
package main

import (
	"encoding/binary"
	"fmt"
	"os"
	"sort"
	"time"

	"github.com/comradesean/acb-server/internal/gateway"
	"github.com/comradesean/acb-server/internal/prudp"
)

// gapWorthShowing is the silence past which a gap is listed individually.
// Below it the percentile summary already tells the story.
const gapWorthShowing = 15 * time.Second

func main() {
	// The rdv endpoint's parameters; every capture in ref/captures decodes
	// with them (capscan verifies that independently).
	codec := &prudp.Codec{ByteOrder: binary.LittleEndian, ChecksumBase: 0x94}

	for _, path := range os.Args[1:] {
		records, err := gateway.ReadCapture(path)
		if err != nil {
			fmt.Printf("%s: %v\n", path, err)
			continue
		}

		lastPing := map[string]time.Time{}
		lastAny := map[string]time.Time{}
		var pingGaps []time.Duration

		for _, rec := range records {
			if rec.Direction != gateway.Inbound {
				continue
			}

			if prev, ok := lastAny[rec.Peer]; ok {
				if d := rec.Time.Sub(prev); d > gapWorthShowing {
					// What ended the gap is what classifies it: a SYN means
					// the client restarted, so the gap says nothing about how
					// quiet a live connection can be.
					ended := "undecodable"
					if pk, _ := codec.DecodeAll(rec.Data); len(pk) > 0 {
						ended = pk[0].Type.String()
					}
					fmt.Printf("  gap %v peer=%s from %s to %s endedBy=%s\n",
						d.Round(time.Millisecond), rec.Peer,
						prev.Format("15:04:05.000"), rec.Time.Format("15:04:05.000"), ended)
				}
			}
			lastAny[rec.Peer] = rec.Time

			packets, _ := codec.DecodeAll(rec.Data)
			for _, p := range packets {
				if p.Type == prudp.TypePing && !p.Flags.Has(prudp.FlagAck) {
					if prev, ok := lastPing[rec.Peer]; ok {
						pingGaps = append(pingGaps, rec.Time.Sub(prev))
					}
					lastPing[rec.Peer] = rec.Time
				}
			}
		}

		if len(pingGaps) == 0 {
			fmt.Printf("%s: no inbound PINGs\n", path)
			continue
		}
		sort.Slice(pingGaps, func(i, j int) bool { return pingGaps[i] < pingGaps[j] })
		q := func(f float64) time.Duration {
			return pingGaps[int(f*float64(len(pingGaps)-1))].Round(time.Millisecond)
		}
		fmt.Printf("%s: pings=%d min=%v p50=%v p90=%v max=%v\n",
			path, len(pingGaps), q(0), q(0.5), q(0.9), q(1))
	}
}
