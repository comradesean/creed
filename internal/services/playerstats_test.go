package services

import (
	"testing"

	"github.com/comradesean/acb-server/internal/qtypes"
)

// submit builds a submission the way the client does: one variant per part with
// only the integer and the tag meaningful, then a trailing byte.
//
// The long and double fields are filled with recognisable rubbish on purpose.
// The client sends uninitialised stack memory there, so a decoder that read
// them would be storing noise, and this is what proves we do not.
func submit(stats []struct {
	stat  uint32
	part  uint8
	value uint32
	extra uint8
}) []byte {
	byStat := map[uint32][]int{}
	var order []uint32
	for i, s := range stats {
		if _, seen := byStat[s.stat]; !seen {
			order = append(order, s.stat)
		}
		byStat[s.stat] = append(byStat[s.stat], i)
	}

	w := qtypes.NewWriter()
	w.ListLen(len(order))
	for _, id := range order {
		w.U32(id)
		w.ListLen(len(byStat[id]))
		for _, i := range byStat[id] {
			s := stats[i]
			w.U8(s.part)
			w.U32(s.value)
			w.U64(0xDEADBEEFCAFEBABE) // stack residue
			w.Double(1.2345e300)      // stack residue
			w.String("")
			w.U8(variantInt32)
			w.U8(s.extra)
		}
	}
	return w.Bytes()
}

type sub = struct {
	stat  uint32
	part  uint8
	value uint32
	extra uint8
}

func TestReadSubmittedStats(t *testing.T) {
	body := submit([]sub{
		{StatExperience, 1, 650000, 0},
		{11, PartTimePlayed, 3600, 2},
		{11, PartSessionsPlayed, 42, 2},
		{11, PartAllTimeKills, 26, 2},
		{11, PartAllTimeDeaths, 28, 2},
	})

	got, err := readSubmittedStats(qtypes.NewReader(body))
	if err != nil {
		t.Fatalf("readSubmittedStats: %v", err)
	}
	if len(got) != 5 {
		t.Fatalf("got %d measurements, want 5: %v", len(got), got)
	}

	want := map[[2]uint32]uint32{
		{StatExperience, 1}:      650000,
		{11, PartTimePlayed}:     3600,
		{11, PartSessionsPlayed}: 42,
		{11, PartAllTimeKills}:   26,
		{11, PartAllTimeDeaths}:  28,
	}
	for _, s := range got {
		key := [2]uint32{s.Stat, uint32(s.Part)}
		if w, ok := want[key]; !ok {
			t.Errorf("unexpected measurement %v", s)
		} else if s.Value != w {
			t.Errorf("statistic %d part %d = %d, want %d", s.Stat, s.Part, s.Value, w)
		}
	}

	if n := sessionsPlayed(got); n != 42 {
		t.Errorf("sessionsPlayed = %d, want 42", n)
	}
}

// The client's AddStat appends rather than replaces, and nothing was found that
// clears its vector between matches, so one submission can carry the same part
// twice. The later element is the later call and must win.
func TestDuplicatePartsLastOneWins(t *testing.T) {
	body := submit([]sub{
		{11, PartAllTimeKills, 26, 2},
		{11, PartAllTimeKills, 31, 2},
	})

	got, err := readSubmittedStats(qtypes.NewReader(body))
	if err != nil {
		t.Fatal(err)
	}
	if len(got) != 1 {
		t.Fatalf("got %d measurements, want the duplicate collapsed: %v", len(got), got)
	}
	if got[0].Value != 31 {
		t.Errorf("value is %d, want the later 31", got[0].Value)
	}
}

// Part 1 is experience on statistic 1 and elapsed time on the ranked boards, so
// a decoder that keyed on the part alone would merge two unrelated figures.
func TestPartOneIsKeyedByStatistic(t *testing.T) {
	body := submit([]sub{
		{StatExperience, 1, 650000, 0},
		{11, 1, 3600, 2},
	})

	got, err := readSubmittedStats(qtypes.NewReader(body))
	if err != nil {
		t.Fatal(err)
	}
	if len(got) != 2 {
		t.Fatalf("got %d measurements, want experience and time kept apart: %v", len(got), got)
	}
}

// A truncated submission must be reported rather than half-decoded into a
// database.
func TestTruncatedSubmissionIsRejected(t *testing.T) {
	body := submit([]sub{{11, PartAllTimeKills, 26, 2}})
	for _, n := range []int{1, 5, 12, len(body) - 1} {
		if _, err := readSubmittedStats(qtypes.NewReader(body[:n])); err == nil {
			t.Errorf("a submission truncated to %d bytes was accepted", n)
		}
	}
}

// A count the client could not have sent is refused before anything is
// allocated from it.
func TestImplausibleCountsAreRejected(t *testing.T) {
	w := qtypes.NewWriter()
	w.ListLen(1 << 20)
	if _, err := readSubmittedStats(qtypes.NewReader(w.Bytes())); err == nil {
		t.Error("an implausible statistic count was accepted")
	}
}
