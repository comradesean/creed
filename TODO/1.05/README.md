# The settings of 1.05

**Open:** the Python server serves version 1.05, with the first of the two archives below, but the real game with
version 1.05 has not been tried with it: [live test 5](../../research/notes/live-test-5.md) is the guide. The Go server
served both, and the real game has used the first. A client that asks for the second is refused, and the log says so as
`settings.archive_missing`. A match of 1.05, an invitation and its match report need two consoles, and have no guide yet.

- `runtime/assets/gamesettings/gamesettings_C60257_D50041_S6155/` is the tree of the **PS3 01.05**: the 28 documents of
  the **PC v1.05** archive, decoded, less two. Its name is the one that client announced on first contact (2026-08-24):
  `C` moved to the update's code changelist, `D` and `S` stayed at the 1.0 values, confirming the update shipped no new
  data changelist and no schema bump.
- `runtime/assets/gamesettings/gamesettings_c1380_d873_s6285.cxb` is the undecoded original, byte for byte. Its name is
  the PC 1.05 client's own. No such client has been observed to ask for it.

Two documents were dropped on the way: `gamemode_free.xml` and
`gamemodeparams_free.xml`, because the Go server's validator proved what the old copy of this README only
suspected — `free` is absent from **1.05's own** `gamemodemanagermulti` mode list too, so those
blocks are never requested by any known build. Git history holds them.

What remains here is `degraded-modes/`: the four new-mode documents (`assassinate`, `catsmice`,
`pacman`, `teamvip`) pre-stripped of the fifteen bricks the **1.0** client lacks, for the day
someone decides to offer those modes to a 1.0 client. They are not needed for a 01.05 client — the
PS3 01.05 executable has all fifteen bricks (`docs/findings-log.md`, 2026-08-24 entry), so the
full-fat tree suits it undegraded.

## How a version gets its archive

The client asks for its archive by exact name, and the name encodes its own build:

```
PS3 BLUS30537 v1.0    gamesettings_C50049_D50041_S6155.cxb   → built from gamesettings_C50049_D50041_S6155/
PC v1.05              gamesettings_c1380_d873_s6285.cxb      → not served; the .cxb file is here
PS3 01.05             gamesettings_C60257_D50041_S6155.cxb   → built from gamesettings_C60257_D50041_S6155/
```

For a new version the server needs a `GameBuild` of its own in `src/acb/builds`, in the list of `all.py`. Its
`settings_archive` names the archive, and the server builds that at its start from the folder of the same name. The case
of the name does not matter. **There is no cross-version fallback.** An unknown name is refused, and the log quotes it.
That is how a new client build announces its archive name on first contact, and how the PS3 01.05 name above
was learned. If a fallback is ever wanted, it should be an explicitly designated folder of its own, not a guess at the
nearest version. Players of two versions already get to see nothing of each other's sessions
(`GameSession.may_be_told_to` in `src/acb/game/sessions.py`).

The C60257 tree has a `gamebricks.txt` with the 83 bricks of the update's executable, and `docs/client-gamebricks.txt`
has those of 1.0. The Go server checked each tree against its list at the start. The Python server has no such check.

## A caution on what "the 1.0 tree" contains

`gamesettings_C50049_D50041_S6155/` is edited against the 1.0 client, but its provenance is this
same PC 1.05 archive (the server originally served that archive relabelled as the PS3 one). It
therefore carries update-era content the retail 1.0-era service never offered — the observed case
was `advteamwanted` (Advanced Alliance), a mode the Animus Project updates introduced, which our 1.0
client demonstrably plays despite it never having been on offer in 1.0.

That one has been pruned for fidelity: the 1.0 tree now lists four modes, `wanted_2`, `vip`,
`teamwanted` and `advwanted`. Its two documents are not archived separately because they were
byte-identical to the copies in `gamesettings_C60257_D50041_S6155/`, which is where a restore would
come from. Restoring it means the same three edits any mode takes — see
[`degraded-modes/README.md`](degraded-modes/README.md) — with `objID` 3958150743 and a DLC unlock
condition of `Code=1`.
Whether any other update-era content is still in this tree has not been surveyed.

## Provenance

Decoded from `gamesettings_c1380_d873_s6285.cxb`, the PC v1.05 archive, of which a copy is also in
`ref/acb-rdv/ACB RDV/bin/x86/Release/`. [`docs/game-data.md`](../../docs/game-data.md) tells how to look inside it. The
archive round-trips byte for byte.
