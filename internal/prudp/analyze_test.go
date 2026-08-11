package prudp

import (
	"bytes"
	"encoding/binary"
	"testing"
)

// The analyser has to recover the checksum base from traffic without being
// told it. Build a datagram with a known base and confirm it comes back.
func TestAnalyzeRecoversChecksumBase(t *testing.T) {
	const wantBase = 0x94

	enc := &Codec{ByteOrder: binary.LittleEndian, ChecksumBase: wantBase, RC4Key: []byte("CD&ML")}
	raw, err := enc.Encode(&Packet{
		Source:              VPort{Type: StreamOldRVSec, Port: 15},
		Dest:                VPort{Type: StreamOldRVSec, Port: 1},
		Type:                TypeSyn,
		Flags:               FlagNeedAck,
		ConnectionSignature: 0xCAFEBABE,
	})
	if err != nil {
		t.Fatalf("Encode: %v", err)
	}

	var found bool
	for _, cand := range AnalyzeDatagram(raw) {
		if cand.Order != binary.LittleEndian {
			continue
		}
		found = true
		if !cand.Plausible() {
			t.Errorf("little endian should be plausible: %s", cand)
		}
		if !cand.SolvedBase {
			t.Fatal("base was not solved from a secure-stream packet")
		}
		if cand.ChecksumBase != wantBase {
			t.Errorf("recovered base %#02x, want %#02x", cand.ChecksumBase, wantBase)
		}
		if cand.Packets != 1 {
			t.Errorf("Packets = %d, want 1", cand.Packets)
		}
	}
	if !found {
		t.Fatal("little endian candidate missing")
	}
}

// Byte order is decided by whether the decoded packet lengths account for the
// datagram exactly. Several packets make the test decisive, because a wrong
// byte order misreads the explicit sizes and drifts off the boundaries.
func TestAnalyzeDistinguishesByteOrder(t *testing.T) {
	for _, want := range []binary.ByteOrder{binary.LittleEndian, binary.BigEndian} {
		enc := &Codec{ByteOrder: want, ChecksumBase: 0x94, RC4Key: []byte("CD&ML")}

		var datagram []byte
		for i := 0; i < 4; i++ {
			raw, err := enc.Encode(&Packet{
				Source:     VPort{Type: StreamOldRVSec, Port: 15},
				Dest:       VPort{Type: StreamOldRVSec, Port: 1},
				Type:       TypeData,
				Flags:      FlagHasSize,
				SequenceID: uint16(i),
				Payload:    bytes.Repeat([]byte{byte(i)}, 40+i*7),
			})
			if err != nil {
				t.Fatalf("Encode: %v", err)
			}
			datagram = append(datagram, raw...)
		}

		var plausible []Candidate
		for _, cand := range AnalyzeDatagram(datagram) {
			if cand.Plausible() {
				plausible = append(plausible, cand)
			}
		}
		if len(plausible) != 1 {
			t.Fatalf("%v: expected exactly one plausible interpretation, got %d: %v", want, len(plausible), plausible)
		}
		if plausible[0].Order != want {
			t.Errorf("identified the wrong byte order for %v", want)
		}
		if plausible[0].ChecksumBase != 0x94 {
			t.Errorf("base = %#02x, want 0x94", plausible[0].ChecksumBase)
		}
	}
}

func TestSolveChecksumBaseSinglePacket(t *testing.T) {
	enc := &Codec{ByteOrder: binary.LittleEndian, ChecksumBase: 0x5A}
	raw, err := enc.Encode(&Packet{
		Source: VPort{Type: StreamOldRVSec, Port: 15},
		Dest:   VPort{Type: StreamOldRVSec, Port: 1},
		Type:   TypeSyn,
	})
	if err != nil {
		t.Fatalf("Encode: %v", err)
	}

	solver := &Codec{ByteOrder: binary.LittleEndian}
	got, ok := solver.SolveChecksumBase(raw)
	if !ok {
		t.Fatal("SolveChecksumBase reported no answer")
	}
	if got != 0x5A {
		t.Errorf("base = %#02x, want 0x5A", got)
	}
}

// Streams other than the secure one always use a base of zero, so they cannot
// tell us anything and must not be mistaken for evidence.
func TestSolveChecksumBaseIgnoresOtherStreams(t *testing.T) {
	enc := &Codec{ByteOrder: binary.LittleEndian, ChecksumBase: 0x94}
	raw, err := enc.Encode(&Packet{
		Source: VPort{Type: StreamDO, Port: 1},
		Dest:   VPort{Type: StreamDO, Port: 1},
		Type:   TypeSyn,
	})
	if err != nil {
		t.Fatalf("Encode: %v", err)
	}

	if _, ok := (&Codec{ByteOrder: binary.LittleEndian}).SolveChecksumBase(raw); ok {
		t.Error("a non-secure stream should yield no base")
	}
}

// The key search is only useful if a correct key is recognisable and an
// incorrect one is rejected.
func TestTryRC4KeysIdentifiesTheRightKey(t *testing.T) {
	want := []byte("CD&ML")

	enc := &Codec{ByteOrder: binary.LittleEndian, ChecksumBase: 0x94, RC4Key: want}
	payload := bytes.Repeat([]byte("an RMC message body. "), 12)
	p := &Packet{
		Source:     VPort{Type: StreamOldRVSec, Port: 15},
		Dest:       VPort{Type: StreamOldRVSec, Port: 1},
		Type:       TypeData,
		Flags:      FlagHasSize,
		Payload:    payload,
		Compressed: true,
	}
	sealed, err := enc.Seal(p)
	if err != nil {
		t.Fatalf("Seal: %v", err)
	}

	got := TryRC4Keys(sealed, [][]byte{
		[]byte("wrongkey"),
		want,
		[]byte("alsowrong"),
	})

	var matched bool
	for _, k := range got {
		if bytes.Equal(k.Key, want) {
			matched = true
			if !k.Compressed {
				t.Error("expected the recovered payload to be zlib compressed")
			}
			if !bytes.Equal(k.Payload, payload) {
				t.Error("recovered payload does not match the original")
			}
		}
	}
	if !matched {
		t.Fatalf("the correct key was not identified; candidates: %v", got)
	}
}
