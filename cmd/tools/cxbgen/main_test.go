package main

import "testing"

// The tool used to carry a list naming the modes one build could express. It
// now derives that from the documents and the build's brick list, so what is
// worth testing is the derivation: a mode is degraded when it names a brick the
// build has no factory for, and dropping it must take its params block with it.

func TestDegradedModesFindsModesNamingAbsentBricks(t *testing.T) {
	bricks := map[string]bool{"GBrick_Timer": true, "GBrick_Respawn": true}
	docs := map[string][]byte{
		"gamemode_wanted_2": []byte(`<GameMode EngineName="wanted_2">` +
			`<GBrick_Timer Duration="240"/><GBrick_Respawn/></GameMode>`),
		"gamemode_teamvip": []byte(`<GameMode EngineName="teamvip">` +
			`<GBrick_Timer/><GBrick_SpawnVIPs/><GBrick_ScoreVIP/></GameMode>`),
		// A params block names no bricks, so it can never be the thing that
		// marks a mode degraded -- only its gamemode_ block can.
		"gamemodeparams_teamvip": []byte(`<GameModeParams/>`),
		// Nor can a reflection block, whatever it happens to contain.
		"abilitymanagermulti": []byte(`<root><GBrick_NotAThing/></root>`),
	}

	got := degradedModes(docs, bricks)
	if !got["teamvip"] {
		t.Error("teamvip names GBrick_SpawnVIPs, which this build lacks, and was not reported")
	}
	if got["wanted_2"] {
		t.Error("wanted_2 names only bricks this build has, but was reported as degraded")
	}
	if len(got) != 1 {
		t.Errorf("reported %v, want teamvip alone", got)
	}
}

// A nil brick set means the caller has no list to judge against. Reporting
// nothing degraded is the only honest answer; guessing would drop modes on no
// evidence.
func TestDegradedModesWithoutBricksReportsNothing(t *testing.T) {
	docs := map[string][]byte{
		"gamemode_teamvip": []byte(`<GameMode><GBrick_SpawnVIPs/></GameMode>`),
	}
	if got := degradedModes(docs, nil); len(got) != 0 {
		t.Errorf("reported %v with no brick list, want nothing", got)
	}
}

// Dropping a mode has to drop both its documents. Leaving gamemodeparams_
// behind would put a block in the archive for a mode that is not there.
func TestKeepBlockDropsBothDocumentsOfADroppedMode(t *testing.T) {
	dropped := map[string]bool{"teamvip": true}
	for _, tc := range []struct {
		block string
		keep  bool
	}{
		{"gamemode_teamvip", false},
		{"gamemodeparams_teamvip", false},
		{"gamemode_vip", true},
		{"gamemodeparams_vip", true},
		// Not a mode block at all, so the drop set does not apply. The prefix
		// overlap with "gamemode" is the trap here.
		{"gamemodemanagermulti", true},
		{"abilitymanagermulti", true},
	} {
		if got := keepBlock(tc.block, dropped); got != tc.keep {
			t.Errorf("keepBlock(%q) = %v, want %v", tc.block, got, tc.keep)
		}
	}
}
