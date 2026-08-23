// Command capscan analyses a captured PRUDP session.
//
// It answers the questions that cannot be settled from the game binaries:
// which byte order the header fields use, what the checksum base is, and which
// RC4 key protects secure-stream payloads.
package main

import (
	"encoding/binary"
	"flag"
	"fmt"
	"os"
	"sort"
	"strings"

	"github.com/comradesean/acb-server/internal/gateway"
	"github.com/comradesean/acb-server/internal/prudp"
	"github.com/comradesean/acb-server/internal/rmc"
)

func main() {
	var (
		base    = flag.Uint("base", 0x94, "checksum base to verify against")
		order   = flag.String("order", "le", "byte order to decode with: le or be")
		keys    = flag.String("keys", "", "extra comma-separated RC4 keys to try")
		verbose = flag.Bool("v", false, "dump every packet")
	)
	flag.Parse()

	if flag.NArg() != 1 {
		fmt.Fprintln(os.Stderr, "usage: capscan [flags] <capture.acbcap>")
		os.Exit(2)
	}

	records, err := gateway.ReadCapture(flag.Arg(0))
	if err != nil {
		fmt.Fprintln(os.Stderr, "error:", err)
		os.Exit(1)
	}
	fmt.Printf("%d datagram(s)\n\n", len(records))

	byteOrder := binary.ByteOrder(binary.LittleEndian)
	if *order == "be" {
		byteOrder = binary.BigEndian
	}

	candidateKeys := append([][]byte(nil), prudp.CandidateKeys...)
	if *keys != "" {
		// A trailing comma would otherwise add an empty RC4 key candidate,
		// which is noise in the per-packet key report, so drop the empty
		// element strings.Split keeps for it.
		parts := strings.Split(*keys, ",")
		if parts[len(parts)-1] == "" {
			parts = parts[:len(parts)-1]
		}
		for _, k := range parts {
			candidateKeys = append(candidateKeys, []byte(k))
		}
	}

	analyseByteOrder(records)
	solveBase(records)
	dumpPackets(records, byteOrder, byte(*base), candidateKeys, *verbose)
}

// analyseByteOrder tallies which byte orders can explain each datagram.
// Datagrams carrying several packets, or an explicit payload size, are the ones
// that actually discriminate; small SYNs parse either way.
func analyseByteOrder(records []gateway.Record) {
	fmt.Println("== byte order ==")

	var le, be, both, neither int
	for _, rec := range records {
		var okLE, okBE bool
		for _, cand := range prudp.AnalyzeDatagram(rec.Data) {
			if !cand.Plausible() {
				continue
			}
			if cand.Order == binary.LittleEndian {
				okLE = true
			} else {
				okBE = true
			}
		}
		switch {
		case okLE && okBE:
			both++
		case okLE:
			le++
		case okBE:
			be++
		default:
			neither++
		}
	}

	fmt.Printf("  little endian only : %d\n", le)
	fmt.Printf("  big endian only    : %d\n", be)
	fmt.Printf("  either             : %d\n", both)
	fmt.Printf("  neither            : %d\n", neither)

	switch {
	case le > 0 && be == 0:
		fmt.Println("  -> LITTLE ENDIAN")
	case be > 0 && le == 0:
		fmt.Println("  -> BIG ENDIAN")
	case le == 0 && be == 0:
		fmt.Println("  -> undetermined: no datagram discriminates")
	default:
		fmt.Println("  -> CONTRADICTORY: some datagrams fit only one order, some only the other")
	}
	fmt.Println()
}

// solveBase recovers the checksum base from every secure-stream packet. The
// base appears additively in the checksum, so each packet yields it outright;
// agreement across packets is what makes the answer trustworthy.
func solveBase(records []gateway.Record) {
	fmt.Println("== checksum base ==")

	for _, order := range []binary.ByteOrder{binary.LittleEndian, binary.BigEndian} {
		name := "little endian"
		if order == binary.BigEndian {
			name = "big endian"
		}

		counts := map[byte]int{}
		c := &prudp.Codec{ByteOrder: order}

		for _, rec := range records {
			offset := 0
			for offset < len(rec.Data) {
				p, err := c.Decode(rec.Data[offset:])
				if err != nil {
					break
				}
				if b, ok := c.SolveChecksumBase(rec.Data[offset : offset+p.Size]); ok {
					counts[b]++
				}
				offset += p.Size
			}
		}

		if len(counts) == 0 {
			fmt.Printf("  %-14s no secure-stream packets\n", name+":")
			continue
		}

		type entry struct {
			base  byte
			count int
		}
		var entries []entry
		for b, n := range counts {
			entries = append(entries, entry{b, n})
		}
		sort.Slice(entries, func(i, j int) bool { return entries[i].count > entries[j].count })

		fmt.Printf("  %s:\n", name)
		for _, e := range entries {
			marker := ""
			if len(entries) == 1 {
				marker = "  <- unanimous"
			}
			fmt.Printf("    %#02x  x%d%s\n", e.base, e.count, marker)
		}
	}
	fmt.Println()
}

func dumpPackets(records []gateway.Record, order binary.ByteOrder, base byte, keys [][]byte, verbose bool) {
	fmt.Println("== packets ==")

	c := &prudp.Codec{ByteOrder: order, ChecksumBase: base}

	var (
		total     int
		bad       int
		withData  int
		keyWins   = map[string]int{}
		typeCount = map[string]int{}
	)

	for i, rec := range records {
		offset := 0
		for offset < len(rec.Data) {
			p, err := c.Decode(rec.Data[offset:])
			if err != nil {
				fmt.Printf("  [%d] %s decode failed at +%d: %v\n    %x\n", i, rec.Direction, offset, err, rec.Data[offset:])
				break
			}
			total++
			typeCount[p.Type.String()]++

			checksumOK := c.VerifyChecksum(p, rec.Data[offset:]) == nil
			if !checksumOK {
				bad++
			}

			if verbose || !checksumOK {
				mark := "ok"
				if !checksumOK {
					mark = "BAD CHECKSUM"
				}
				fmt.Printf("  [%d] %-3s %-10s %-22s %s->%s sess=%#02x seq=%d payload=%d %s\n",
					i, rec.Direction, p.Type, p.Flags, p.Source, p.Dest,
					p.SessionID, p.SequenceID, len(p.RawPayload), mark)
			}

			// Any encrypted payload is a chance to identify the key.
			if len(p.RawPayload) > 0 && p.Type != prudp.TypeSyn && p.Source.Type == prudp.StreamOldRVSec {
				withData++
				for _, k := range prudp.TryRC4Keys(p.RawPayload, keys) {
					keyWins[string(k.Key)]++
					if verbose {
						fmt.Printf("        %s\n", k)
						describeRMC(order, k.Payload)
					}
				}
			}

			offset += p.Size
		}
	}

	fmt.Printf("\n  %d packet(s), %d bad checksum(s)\n", total, bad)
	for t, n := range typeCount {
		fmt.Printf("    %-12s %d\n", t, n)
	}

	fmt.Println()
	fmt.Println("== rc4 key ==")
	if withData == 0 {
		fmt.Println("  no encrypted payloads captured; the client never got far enough")
		return
	}
	fmt.Printf("  %d encrypted payload(s)\n", withData)
	if len(keyWins) == 0 {
		fmt.Println("  -> NO CANDIDATE KEY WORKED. Pass more with -keys, or the key is unknown.")
		return
	}
	for k, n := range keyWins {
		verdict := "partial"
		if n == withData {
			verdict = "ALL payloads"
		}
		fmt.Printf("    %-12q %d/%d  %s\n", k, n, withData, verdict)
	}
}

// describeRMC decodes a recovered payload as an RMC message, which is what
// DATA packets on the secure stream carry.
func describeRMC(order binary.ByteOrder, payload []byte) {
	msg, err := rmc.NewCodec(order).Decode(payload)
	if err != nil {
		fmt.Printf("        rmc: not decodable: %v\n          %x\n", err, payload)
		return
	}
	fmt.Printf("        rmc: %s\n", msg)
	if len(msg.Body) > 0 {
		fmt.Printf("          body %d bytes: %x\n", len(msg.Body), msg.Body)
		if s, ok := leadingString(order, msg.Body); ok {
			fmt.Printf("          leading string: %q\n", s)
		}
	}
}

// leadingString reads a Quazal string from the front of a buffer: a 16-bit
// length that includes the terminating NUL, then the bytes.
func leadingString(order binary.ByteOrder, body []byte) (string, bool) {
	if len(body) < 2 {
		return "", false
	}
	n := int(order.Uint16(body[:2]))
	if n < 1 || 2+n > len(body) {
		return "", false
	}
	return string(body[2 : 2+n-1]), true
}
