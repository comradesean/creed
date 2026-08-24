# PC 1.05 settings — held for version selection

The 28 documents in `gamesettings/` are the settings archive from the **PC v1.05** build, decoded and
untouched. They are kept here because `runtime/assets/gamesettings/` is about to be edited against the PS3
`BLUS30537` v1.0 client, and this is the only copy of the 1.05 data anyone has.

Nothing here is served. Nothing here is built. It is a reference set, waiting for the day the server
supports more than one build.

## Why a server would ever need both

The client asks for its archive by exact name, and the name encodes its own network replication
schema version:

```
PS3 BLUS30537 v1.0   gamesettings_C50049_D50041_S6155.cxb
PC v1.05             gamesettings_c1380_d873_s6285.cxb
```

`internal/services/persistentstore.go` already matches on the exact name and falls back to the first
`*.cxb` in the directory when it misses. Serving both builds properly means holding one archive per
name and never falling back — the fallback is a convenience for development and would hand a PC
client a PS3 archive.

## What actually differs between the two builds

Less than you would expect, and the difference is not in the schema.

**The reflection schema is identical.** Every class, every member, same order. So the eighteen
reflection blocks — the eight managers and the ten `gamemodeparams_*` — are portable between builds
as they stand. That is established in `docs/game-data.md`.

**The game-mode content is not.** Fifteen of the seventy-seven `GBrick_*` types the 1.05 modes
reference are absent from the 1.0 executable:

```
GBrick_BlendedScore          GBrick_ChooseAttackTeam    GBrick_ChooseVipSkins
GBrick_ContractInitiator     GBrick_PickupFeedback      GBrick_PlayerDetector
GBrick_RequestRespawnWhileHumiliated                    GBrick_ScoreVIP
GBrick_SetAttackingTeamLoop  GBrick_SimpleRadar         GBrick_SpawnVIPs
GBrick_ThreatMeter           GBrick_VIPReactionPackChanger
GBrick_VipAssassinFeedback   GBrick_VipWayFeedback
```

They affect four modes: `assassinate`, `catsmice`, `pacman`, `teamvip`. Six are clean:
`advteamwanted`, `advwanted`, `free`, `teamwanted`, `vip`, `wanted_2`.

This is **not fatal**, which was only established recently. An unknown `GBrick_*` element is dropped
silently by the factory lookup at `0x5231f4` and the mode still loads with fewer bricks. So the 1.05
modes are serviceable on 1.0; they simply lose those behaviours. Whether the resulting modes are
*playable* is untested.

The 1.0 build also has twenty bricks the 1.05 content never uses, which is what a refactor between
builds looks like — and which is the interesting direction: a 1.0-native mode could use them.

**`free` is dead on 1.0.** `gamemodemanagermulti` names nine modes and `free` is not among them, so
`gamemode_free.xml` and `gamemodeparams_free.xml` are never requested. They are retained here because
they may well be live on 1.05, where the mode list could differ.

## What version selection would need

1. One archive per build name in the store, and the fallback in `persistentstore.go` removed or made
   opt-in.
2. A per-build source directory, so `runtime/assets/gamesettings/` becomes a 1.0 tree and this becomes the
   1.05 tree, both buildable by the same tool.
3. A per-build brick list. `docs/client-gamebricks.txt` is the 1.0 executable's set. The PS3 01.05
   executable's set has now been checked (`docs/findings-log.md`, 2026-08-24 entry): all fifteen
   bricks these modes need are present there, so on a 01.05 client these modes run **undegraded**.
   Sixteen 1.0-only bricks were dropped in the same refactor, so degradation runs the other way too:
   a 1.0-native mode leaning on those would lose behaviours on 01.05.
4. A decision on the four affected modes **when served to a 1.0 client**: ship them degraded, repair
   them against 1.0 bricks, or drop them from `gamemodemanagermulti` — bearing in mind that dropping
   a mode from that list is the supported way, since a mode listed there **must** have its block or
   the whole settings load fails. For a 01.05 client no decision is needed; the modes are whole.

## Provenance

Decoded from `gamesettings_c1380_d873_s6285.cxb`, the PC v1.05 archive. That specific file no longer
sits anywhere in this repo -- it briefly lived under a since-removed `store/` directory, both under
its own name and renamed to the PS3 name (`gamesettings_C50049_D50041_S6155.cxb`) to confirm the two
were **byte-identical**, i.e. the server was once serving the PC archive relabelled as the PS3 one. A
byte-identical copy still exists at `ref/acb-rdv/ACB RDV/bin/x86/Release/gamesettings_c1380_d873_s6285.cxb`,
and `ACB_CXB_REFERENCE` (see `internal/settings/reference_test.go`) can point at it to re-verify.
