# RPCS3 client patches

Patches RPCS3 applies **in memory at boot**. Nothing here modifies the disc
image or the installed title update; unticking a patch and restarting reverts
it exactly.

| File | What it does |
|---|---|
| [`BLUS30537_minplayers.yml`](BLUS30537_minplayers.yml) | **Testing only.** Lowers the multiplayer lobby's minimum player count from six to two, so two consoles can start a ranked match. |

Derivation, addresses and evidence: [`../docs/client-patches.md`](../docs/client-patches.md).

## Installing

1. Copy the file into RPCS3's `patches/` folder, beside the community
   `patch.yml`. Any `.yml` name in that folder is read:

   ```
   cp patches/BLUS30537_minplayers.yml "<rpcs3 folder>/patches/BLUS30537_minplayers.yml"
   ```

   (Alternative: RPCS3 → **Manage → Game Patches → Import**, which appends into
   `imported_patch.yml`.)

2. In RPCS3, right-click **AC Brotherhood → Manage Game Patches**, tick
   *ACB - lobby minimum players = 2 (TESTING ONLY)*, **Save**.

3. Restart the game. Patches are applied when a module is loaded, so this one
   takes effect when the multiplayer executable is spawned, not at the title
   screen.

**Install it on both machines.** Either console can end up hosting, and the
lobby counter is drawn locally on each.

## Confirming it applied

`RPCS3.log` gets a line naming the patch when the module it belongs to is
loaded:

```
PAT: Applied patch (hash='PPU-…', description='ACB - lobby minimum players = 2 (TESTING ONLY)', …)
```

The visible sign in the game is the lobby counter: **"WAITING FOR ABSTERGO
AGENTS (2/2)"** instead of `(2/6)`.

The file carries an entry for **both** builds — the 01.00 disc executable and
the 01.05 title-update one — and both are really in use: the second RPCS3
install has no title update, so it boots the disc executable, while the first
has 01.05. RPCS3 applies whichever hash matches and ignores the other, so the
same file is correct on both machines.

If the log line never appears, that is the thing to check first: it means the
booted module hashed to neither, i.e. a third build is installed.
