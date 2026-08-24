# PC 1.05 settings — now in service; the degraded variants remain here

The 28-document settings tree that used to sit here — the **PC v1.05** archive decoded and
untouched — moved into service on 2026-08-24 as
`runtime/assets/gamesettings/gamesettings_c1380_d873_s6285/`, when the server learned to build one
archive per client build and answer each request by the exact name it asks
(`internal/services/persistentstore.go`; the layout is described in `.env.example` under
`ACB_SETTINGS`). Two of its documents were dropped on the way in: `gamemode_free.xml` and
`gamemodeparams_free.xml`, because the validator proved what the old copy of this README only
suspected — `free` is absent from **1.05's own** `gamemodemanagermulti` mode list too, so those
blocks are never requested by any known build. Git history holds them.

What remains here is `degraded-modes/`: the four new-mode documents (`assassinate`, `catsmice`,
`pacman`, `teamvip`) pre-stripped of the fifteen bricks the **1.0** client lacks, for the day
someone decides to offer those modes to a 1.0 client. They are not needed for a 01.05 client — the
PS3 01.05 executable has all fifteen bricks (`docs/findings-log.md`, 2026-08-24 entry), so the
full-fat tree serves it undegraded.

## How the two builds are answered now

The client asks for its archive by exact name, and the name encodes its own build:

```
PS3 BLUS30537 v1.0    gamesettings_C50049_D50041_S6155.cxb   → built from gamesettings_C50049_D50041_S6155/
PC v1.05              gamesettings_c1380_d873_s6285.cxb      → built from gamesettings_c1380_d873_s6285/
PS3 01.05 (expected)  gamesettings_C60257_D…_S….cxb          → not yet catalogued
```

Matching is case-insensitive. A `.cxb` file dropped beside the source folders answers requests for
its own name when no folder was built for it, read at request time as-is — so a finished archive
can be served under a new name without a restart or a decode. A request naming no catalogued build
— the PS3 01.05 client's first contact — is served the build with the highest S number (today the s6285 tree, which is the right
content for it) and logged with a warning carrying the requested name. Once that name is known,
renaming the source directory to it (or adding a directory under it) makes the answer exact; that
is the remaining step of version selection, plus the matchmaking-side filter that keeps the two
populations from seeing each other's sessions.

Each build directory may carry a `gamebricks.txt` naming the bricks its client's executable has;
the s6285 tree carries the 83-brick 01.05 set extracted from the update executable, and a directory
without one is validated against the 1.0 list in `docs/client-gamebricks.txt`.

## A caution on what "the 1.0 tree" contains

`gamesettings_C50049_D50041_S6155/` is edited against the 1.0 client, but its provenance is this
same PC 1.05 archive (the server originally served that archive relabelled as the PS3 one). It
therefore carries update-era content the retail 1.0-era service never offered — the observed case
is `advteamwanted` (Advanced Alliance), a mode the Animus Project updates introduced, which our 1.0
tree lists and our 1.0 client demonstrably plays. Whether to prune such modes from the 1.0 tree for
fidelity, or keep them as a bonus, is an open editorial decision, not a correctness bug.

## Provenance

Decoded from `gamesettings_c1380_d873_s6285.cxb`, the PC v1.05 archive. A byte-identical copy
exists at `ref/gamesettings_c1380_d873_s6285.cxb` (and another under
`ref/acb-rdv/ACB RDV/bin/x86/Release/`), and `ACB_CXB_REFERENCE` (see
`internal/settings/reference_test.go`) can point at it — with an absolute path; the tests run from
the package directory — to re-verify format, codec and schema against the real file.
