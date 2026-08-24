# The four modes this build cannot express fully

`assassinate`, `catsmice`, `pacman` and `teamvip`, as they stood in the 1.0 asset tree just before
being removed from it — their `gamemode_` and `gamemodeparams_` documents, and the
`gamemodemanagermulti` that still listed all nine modes.

These are **not** the pristine 1.05 documents. Those are in [`../gamesettings/`](../gamesettings).
These are the same four after the brick elements this executable cannot instantiate had already been
stripped out, which is why they are worth keeping separately: they are the closest thing that exists
to a 1.0-native version of these modes, and whoever repairs them starts here rather than from 1.05.

## Why they were removed

They referenced fifteen `GBrick_*` types absent from the 1.0 executable — four in `assassinate`,
two in `catsmice`, three in `pacman`, eight in `teamvip`. The client drops an unknown brick silently
(`0x5231f4`) and the mode still loads, so these were playable in the sense of appearing in the menu.
Whether they were playable in any other sense was never tested, and a mode that appears and then
misbehaves is worse than one that does not appear.

The goal for the 1.0 tree is that nothing in it is dead or degraded, so they came out.

## Removing a mode takes two edits, not one

This is the part that will bite anyone doing it by hand. A mode named in `gamemodemanagermulti`
**must** have its `gamemode_` block, or the loader's counter never reaches zero and the *entire*
settings load fails — the client drops back to the menu with no indication why. Deleting the block
alone breaks everything.

So removing a mode means:

1. Delete `gamemode_<name>.xml` and `gamemodeparams_<name>.xml`.
2. Delete its `<Reference propertyName="ReferenceList">` entry from `gamemodemanagermulti.xml` and
   correct `m_ReferenceList Array_Size`.
3. Delete the `<UnlockableUnlockCondition>` whose `<Handle propertyName="UnlockableRef" objID="...">`
   matches that mode's `objID`, and correct `m_UnlockConditionList Array_Size`.

The object identifiers removed here were:

| Mode | objID |
|---|---|
| `catsmice` | 3958150727 |
| `pacman` | 3958150751 |
| `teamvip` | 3958151817 |
| `assassinate` | 3958151825 |

`objID` namespaces do not cross blocks, so nothing outside `gamemodemanagermulti` referenced them.

## Restoring one

Copy its two documents into the 1.0 build tree,
`runtime/assets/gamesettings/gamesettings_C50049_D50041_S6155/`, re-add both entries to
`gamemodemanagermulti.xml` with the identifier above, and bump both `Array_Size` values. Nothing in
Go needs editing: the server and `cmd/tools/cxbgen` both build from whatever documents the directory
holds, and `cxbgen`'s `clean` strategy decides what a build can express by reading the bricks each
mode names against that build's brick list.

The four modes that remain are `wanted_2`, `vip`, `teamwanted` and `advwanted` — every one of them
clean against this executable's brick set. `advteamwanted` was clean too, and came out later for a
different reason: it is update-era content the retail 1.0 service never offered. See
[`../README.md`](../README.md).
