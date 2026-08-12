package main

import (
	"bytes"
	"strings"
	"testing"
)

// bootstrapDoc is a document shaped the way the movie's builders read it.
const bootstrapDoc = `<UplayBootstrap>
  <UplayGames>
    <Game><Code>ACB</Code><Name>Brotherhood</Name></Game>
  </UplayGames>
  <Games><Game><Code>ACB</Code></Game></Games>
  <Actions><Achievement><Code>A1</Code><Value>20</Value></Achievement></Actions>
  <Rewards><Reward><Code>R1</Code><Value>30</Value></Reward></Rewards>
  <History/>
  <User><Id>1</Id><Email>a@b.c</Email><BirthDate>1980-01-01T00:00:00</BirthDate></User>
  <AccountBalance>100</AccountBalance>
</UplayBootstrap>`

func judge(t *testing.T, doc string, gameCode string) string {
	t.Helper()
	var buf bytes.Buffer
	rep := &Report{out: &buf}
	judgeBootstrap(rep, []byte(doc), &options{gameCode: gameCode, platform: "PS3"})
	if rep.failed {
		return "REJECTED\n" + buf.String()
	}
	return "ACCEPTED\n" + buf.String()
}

// A document carrying everything the builders read is accepted.
//
// If this breaks, the tool rejects good server output and stops being usable as
// a regression test.
func TestAWellFormedBootstrapIsAccepted(t *testing.T) {
	if got := judge(t, bootstrapDoc, "ACB"); !strings.HasPrefix(got, "ACCEPTED") {
		t.Fatalf("a well-formed bootstrap was rejected:\n%s", got)
	}
}

// The running game must appear in UplayGames, because _buildUserObject
// dereferences the lookup without checking it.
//
// If this breaks, the tool passes a document that makes the real overlay throw
// before it draws anything.
func TestABootstrapMissingTheRunningGameIsRejected(t *testing.T) {
	doc := strings.Replace(bootstrapDoc, "<Code>ACB</Code><Name>", "<Code>AC2</Code><Name>", 1)
	if got := judge(t, doc, "ACB"); !strings.HasPrefix(got, "REJECTED") {
		t.Fatalf("a bootstrap with no ACB game was accepted:\n%s", got)
	}
}

// AccountBalance is read from the root, not from inside User.
//
// If this breaks, the tool passes a document that leaves the player showing no
// tokens and every reward unaffordable.
func TestAccountBalanceNestedInsideUserIsRejected(t *testing.T) {
	doc := strings.Replace(bootstrapDoc, "<AccountBalance>100</AccountBalance>", "", 1)
	doc = strings.Replace(doc, "</User>", "<AccountBalance>100</AccountBalance></User>", 1)
	if got := judge(t, doc, "ACB"); !strings.HasPrefix(got, "REJECTED") {
		t.Fatalf("a nested AccountBalance was accepted:\n%s", got)
	}
}

// A reward named with Id and TokenCost rather than Code and Value is rejected.
//
// If this breaks, the store lists rewards with no identifier and no price, and
// the tool says nothing.
func TestARewardWithoutCodeAndValueIsRejected(t *testing.T) {
	doc := strings.Replace(bootstrapDoc,
		"<Reward><Code>R1</Code><Value>30</Value></Reward>",
		"<Reward><Id>R1</Id><TokenCost>30</TokenCost></Reward>", 1)
	if got := judge(t, doc, "ACB"); !strings.HasPrefix(got, "REJECTED") {
		t.Fatalf("a reward named Id/TokenCost was accepted:\n%s", got)
	}
}
