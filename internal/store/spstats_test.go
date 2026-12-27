package store

import (
	"context"
	"testing"
)

// A report replaces the previous one rather than accumulating: the client
// sends all of its properties every time, as its own current totals.
func TestSinglePlayerStatsAreReplacedNotAccumulated(t *testing.T) {
	s := open(t)
	ctx := context.Background()

	a, err := s.AccountFor(ctx, "playerseven", 1)
	if err != nil {
		t.Fatal(err)
	}

	first := []SPStatistic{{Property: 1, ValueInt: 10, TypeValue: 1, WritePolicy: 2}}
	if err := s.RecordSinglePlayerStats(ctx, a.Principal, 1, first, 10); err != nil {
		t.Fatal(err)
	}
	second := []SPStatistic{{Property: 1, ValueInt: 25, TypeValue: 1, WritePolicy: 2}}
	if err := s.RecordSinglePlayerStats(ctx, a.Principal, 1, second, 20); err != nil {
		t.Fatal(err)
	}

	got, err := s.SinglePlayerStats(ctx, a.Principal, 1)
	if err != nil {
		t.Fatal(err)
	}
	if len(got) != 1 {
		t.Fatalf("%d rows, want 1 -- the second report should replace the first", len(got))
	}
	if got[1].ValueInt != 25 {
		t.Errorf("value = %d, want 25 (the later report), not 10 or 35", got[1].ValueInt)
	}
}

// Every value field survives the round trip, including the float, which is the
// reason the row carries three of them.
func TestSinglePlayerStatsKeepEveryValueField(t *testing.T) {
	s := open(t)
	ctx := context.Background()

	a, err := s.AccountFor(ctx, "playerseven", 1)
	if err != nil {
		t.Fatal(err)
	}
	in := []SPStatistic{
		{Property: 3, ValueInt: 0, ValueFloat: 0.1113, TypeValue: 1, WritePolicy: 2},
		{Property: 30, ValueInt: 2, TypeValue: 0, WritePolicy: 2},
	}
	if err := s.RecordSinglePlayerStats(ctx, a.Principal, 1, in, 10); err != nil {
		t.Fatal(err)
	}

	got, err := s.SinglePlayerStats(ctx, a.Principal, 1)
	if err != nil {
		t.Fatal(err)
	}
	if f := got[3].ValueFloat; f < 0.1112 || f > 0.1114 {
		t.Errorf("float came back as %v, want about 0.1113", f)
	}
	if got[30].ValueInt != 2 || got[30].TypeValue != 0 {
		t.Errorf("property 30 = %+v, want valueInt 2 and typeValue 0", got[30])
	}
}

// Boards are separate: a property on one must not appear on another.
func TestSinglePlayerStatsAreSeparatePerBoard(t *testing.T) {
	s := open(t)
	ctx := context.Background()

	a, err := s.AccountFor(ctx, "playerseven", 1)
	if err != nil {
		t.Fatal(err)
	}
	if err := s.RecordSinglePlayerStats(ctx, a.Principal, 1,
		[]SPStatistic{{Property: 1, ValueInt: 7}}, 10); err != nil {
		t.Fatal(err)
	}

	other, err := s.SinglePlayerStats(ctx, a.Principal, 2)
	if err != nil {
		t.Fatal(err)
	}
	if len(other) != 0 {
		t.Errorf("board 2 has %d rows, want none", len(other))
	}
}
