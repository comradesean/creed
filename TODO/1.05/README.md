# PC 1.05 settings — now in service; the degraded variants remain here

The 28-document settings tree that used to sit here — the **PC v1.05** archive decoded and
untouched — moved into service on 2026-08-24, when the server learned to build one archive per
client build and answer each request by the exact name it asks
(`internal/services/persistentstore.go`; the layout is described in `.env.example` under
`ACB_SETTINGS`). It now lives as
`runtime/assets/gamesettings/gamesettings_C60257_D50041_S6155/` — the **PS3 01.05** tree, under
the exact name that client announced on first contact (2026-08-24): `C` moved to the update's
code changelist, `D` and `S` stayed at the 1.0 values, confirming the update shipped no new data
changelist and no schema bump. The undecoded original also
serves: `runtime/assets/gamesettings/gamesettings_c1380_d873_s6285.cxb` is a byte-for-byte copy of
`ref/gamesettings_c1380_d873_s6285.cxb`, answering exactly that name — the PC 1.05 client's own —
as-is, untouched by any build step, until something is observed to request it.

Two documents were dropped on the way: `gamemode_free.xml` and
`gamemodeparams_free.xml`, because the validator proved what the old copy of this README only
suspected — `free` is absent from **1.05's own** `gamemodemanagermulti` mode list too, so those
blocks are never requested by any known build. Git history holds them.

What remains here is `degraded-modes/`: the four new-mode documents (`assassinate`, `catsmice`,
`pacman`, `teamvip`) pre-stripped of the fifteen bricks the **1.0** client lacks, for the day
someone decides to offer those modes to a 1.0 client. They are not needed for a 01.05 client — the
PS3 01.05 executable has all fifteen bricks (`docs/findings-log.md`, 2026-08-24 entry), so the
full-fat tree serves it undegraded.

## How builds are answered now

The client asks for its archive by exact name, and the name encodes its own build:

```
PS3 BLUS30537 v1.0    gamesettings_C50049_D50041_S6155.cxb   → built from gamesettings_C50049_D50041_S6155/
PC v1.05              gamesettings_c1380_d873_s6285.cxb      → the .cxb file, served as-is
PS3 01.05             gamesettings_C60257_D50041_S6155.cxb   → built from gamesettings_C60257_D50041_S6155/
```

Matching is case-insensitive; a source folder beats a `.cxb` file of the same name; a `.cxb` file
is read at request time as-is, so a finished archive can serve under a new name without a restart
or a decode. **There is no cross-version fallback.** A request naming neither a folder nor a file
fails the call, and the error in the log quotes the requested name verbatim — that error is how
a new client build announces its archive name on first contact, and how the PS3 01.05 name above
was learned. The settings side of version selection is now complete; the matchmaking-side filter
that keeps the two populations from seeing each other's sessions is still to come. If a cross-version fallback is ever wanted again, it should be an explicitly
designated folder of its own, not a guess at the nearest version.

Each build directory may carry a `gamebricks.txt` naming the bricks its client's executable has;
the C60257 tree carries the 83-brick 01.05 set extracted from the update executable, and a
directory without one is validated against the 1.0 list in `docs/client-gamebricks.txt`.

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
[`degraded-modes/README.md`](degraded-modes/README.md) — with `objID` 3958150743, a DLC unlock
condition of `Code=1`, and re-adding the name to `cleanModes` and `blockNames` in `cmd/tools/cxbgen`.
Whether any other update-era content is still in this tree has not been surveyed.

## Provenance

Decoded from `gamesettings_c1380_d873_s6285.cxb`, the PC v1.05 archive. A byte-identical copy
exists at `ref/gamesettings_c1380_d873_s6285.cxb` (and another under
`ref/acb-rdv/ACB RDV/bin/x86/Release/`), and `ACB_CXB_REFERENCE` (see
`internal/settings/reference_test.go`) can point at it — with an absolute path; the tests run from
the package directory — to re-verify format, codec and schema against the real file.
