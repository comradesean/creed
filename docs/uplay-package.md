# Rebuilding `Main.pkz.cpf`

Everything done to the Uplay overlay package we serve, in enough detail to reproduce it byte for byte
from the untouched original.

**Scope.** This is the package only -- the `.feu` bytecode and the files inside the archive. The
server also has to answer the calls the restored bootstrap then makes, and neither half produces a
working overlay alone; that side is in [uplay.md](uplay.md) under "The bootstrap call, and the rest
of what the server must answer".

The package the console downloads is not the one Ubisoft shipped in 2010. It is the **2024 sunset
build**, which still contains the whole 266-class application but has had its bootstrap severed and
its splash replaced with a redirect to a website. Three edits put it back. None of them is a rewrite:
two are byte-length-preserving bytecode patches and one is a picture.

## Identities

Inputs, all of which must match before starting:

| file | bytes | sha1 |
|---|---:|---|
| `assets/uplay/package-original/Main.pkz.cpf` | 2,092,945 | `8414b692172d214638f382cae2429a60e60eef51` |
| `assets/uplay/package-original/Main.pkg` | 6,730 | `067b0a3098706a266f78c054b379c9368b24c2bf` |
| `assets/uplay/splash/uplay-splash.png` | 120,827 | `3833d9559cc6f51a9328985f2cfb0399d5a999f5` |
| `Main/Main.feu` inside the original | 710,244 | `0224955c6d1487e2885174a5b06cdeb88d79a3ff` |

Outputs:

| file | bytes | sha1 |
|---|---:|---|
| `Main/Main.feu` after patching | 712,189 | `75b5725f62ea8fd1787ef826f0588839368bdaa5` |
| `Packages/1.0.1/Main.pkz.cpf` | 2,053,078 | `89b48395322aa2589f39fa861cd3575fdb34828b` |
| `Packages/1.0.1/Main.pkg` | 6,730 | `3fe567448cd7b50d3bb6bfbde2ff77844502b2c7` |

**On "byte for byte".** Two independent runs of the recipe below produced identical output, and it
matches what is served. But the `.cpf` is a zlib wrapper around the archive, and reproducing a
deflate stream exactly needs the same compressor — this was built with **go1.26.5**. A different Go
version may well produce a different wrapper around identical content, which is why the number that
actually identifies the result is the **archive inside** it:

```
original  wrapper 2,092,945   archive 2,783,601   sha1 2b85d30030ea5240401945d026ba70590502634f
built     wrapper 2,053,078   archive 2,741,045   sha1 c5514a4547120eee0e730444cf06f8b6985421be
```

If the archive hash matches and the wrapper does not, the build is correct and the compressor differs.
`gearbig verify` compares the archive inside the wrapper for exactly this reason.

## The recipe

```sh
export PATH=$PATH:~/.local/go/bin
B=$(mktemp -d)

go run ./cmd/gearbig extract assets/uplay/package-original/Main.pkz.cpf "$B"

python3 tools/feu/restore_bootstrap.py "$B/Main/Main.feu" "$B/tmp.feu"
python3 tools/feu/highlight_format.py  "$B/tmp.feu"      "$B/Main/Main.feu"
rm "$B/tmp.feu"

cp assets/uplay/splash/uplay-splash.png "$B/Main/Bitmaps/old_gen_redirect.png"

go run ./cmd/gearbig pack "$B" assets/uplay/content/Packages/1.0.1/Main.pkz.cpf
```

Then the manifest — three numbers, and the server rewrites only one of them for itself:

| element | original | becomes |
|---|---:|---:|
| `<File Size=…>Main\Main.feu</File>` | 710244 | **712189** |
| `<File Size=…>Main\Bitmaps/old_gen_redirect.png</File>` | 165328 | **120827** |
| `<BigFile Size=…>` | 2092945 | **2053078** |

`patchManifest` rewrites `<BigFile Size=…>` as the package is served, because patching `config.xml`
in flight changes the compressed length. It does **not** touch the per-file sizes, so those two must
be correct at rest.

Order matters in one place only: `restore_bootstrap.py` asserts the input is the untouched
710,244-byte file, so it runs first. `highlight_format.py` changes no lengths and could run either
side of it, but running it second keeps the assertion meaningful.

## Edit 1 — the bootstrap, `restore_bootstrap.py`

**The problem.** `UplayContext.startup()` registers 13 event-to-command mappings. Its own symmetric
teardown, `ReturnToGameCommand._unmapEvents`, destroys **24**. Whoever cut the bootstrap edited the
setup and never touched the teardown, so the teardown is an intact copy of the original wiring. The
constant pools show the cut directly: block 23 (`startup()`, pool at `0x131EB`, 158 entries) contains
`mapEvent` and `BootstrapEvent` but **none** of the eleven identifiers the missing mappings need,
while block 241 (`_unmapEvents`, pool at `0x98A12`) contains all eleven.

The consequence: `RetrieveIconListCommand` dispatches `ICON_LIST_RETRIEVED`, nothing is listening, and
the chain stops four commands short of `ConfigureCarouselCommand` — which is the only code in the
file that ever calls `splashPage.hide()`. The overlay sits on the splash forever with no error
anywhere.

**The fix.** Re-emit the 13 mappings the teardown names, spliced into `startup()` immediately before
its `dispatchEvent(ContextEvent.STARTUP)`:

```
BootstrapEvent.ICON_LIST_RETRIEVED      -> bootstrap.CallGlobalServiceCommand
BootstrapEvent.GLOBAL_SERVICE_RETRIEVED -> bootstrap.RetrieveHelpRootCommand
BootstrapEvent.HELP_SERVICE_RETRIEVED   -> bootstrap.ConfigureViewsCommand
BootstrapEvent.VIEWS_CONFIGURED         -> bootstrap.ConfigureCarouselCommand
UpdateEvent.CHANGE_QUOTE / CHANGE_AVATAR           -> navigation.EditUserProfileCommand
UpdateEvent.CHANGE_EMAIL_PASS / CHANGE_USER_INFO / CHANGE_OPTIN -> navigation.EditUserInfoCommand
UpdateEvent.UPDATE_PS3_REWARD_STATUS    -> navigation.UpdatePS3RewardCommand
UpdateEvent.BUY_REWARD                  -> navigation.BuyRewardCommand
UpdateEvent.DOWNLOAD_REWARD             -> navigation.DownloadRewardCommand
TrackingEvent.TRACKING_ACTION           -> application.TrackingCommand
```

**Mechanics.** 1,945 bytes inserted at `0x14D65`, between the last surviving `mapEvent`'s `Pop` and
the `Push "uplay"` that begins the dispatch. Each statement is stack-neutral, so they concatenate.
The ConstantPool is deliberately **not** grown: the nine names block 23 already has are referenced by
index and the twenty-five it lacks are pushed as inline literals. That costs 213 bytes more than
growing the pool would, and buys a single edit site instead of two length fields that must agree.

Growing the stream means four fields widen, and the script prints all four:

| field | at | 710,244-byte file |
|---|---|---|
| `DefineFunction2` codesize for `startup` | `0x0147E1` | 1483 → 3428 |
| `If` operand — the class-already-registered guard, 4,811 bytes upstream | `0x013B39` | 4811 → 6756 |
| enclosing `DoInitAction` tag length | `0x0131E5` | 7199 → 9144 |
| SWF `FileLength` | `0x000004` | 710244 → 712189 |

Missing either of the first two bricks the block: a stale guard delta lands mid-instruction, and a
stale codesize truncates `startup` before its dispatch.

**The one thing that is inferred**, not read: each mapping's final one-shot boolean. `unmapEvent`
takes three arguments where `mapEvent` takes four, so the teardown cannot give them back. They are
derived from the pattern of the 13 that survive — fires-once gets `true`, must-survive-repetition
gets `false` — giving `true` for the four bootstrap links and `false` for the nine recurring ones. A
wrong one is not fatal: the mapping still installs, it just expires when it should not. **A feature
that works exactly once is the symptom.**

## Edit 2 — hovered rows draw no text, `highlight_format.py`

**The problem.** On the rewards, actions and profile pages, hovering a row made its name and its unit
count vanish; the background and the "u" icon still drew, and rolling off restored the text.

`ListItem` builds three text formats. Two are `_label.getNewTextFormat()`, which carries the field's
own size and font binding. The third was a bare `new TextFormat()` given a colour and a font name —
`"ArialUplayMedium"`, which **nothing in any shipped file registers**. The package's `Arial.ffd` calls
itself `Arial`, the disc's bold one calls itself `Arial Medium`, the font embedded in the SWF is
`Arial` (`DefineFontName`, id 16), and `UPlayBrowser.ppu.elf` does not mention the name in either
encoding.

The icon survived because it is a graphic and no format is applied to it. The count vanished with the
name because `UplayListItem` handed its units field that same broken format instead of the
`_unitHighlightTextFormat` it builds two lines earlier and then never uses — a bug in the original
code.

**Why the Win sub-list was never affected**, which is what made this findable: it is a different
class. `CarouselMenuItem` never formats anything. It has four authored text fields —
`label`/`labelOver`, `dataOut`/`dataOver` — and only flips their visibility, so its white hover text
is baked into the FLA.

**Which of two faults it was, settled on the console.** Either the missing size was fatal, or naming
any font was fatal because the font is an external tag-253 asset with no glyph table in the SWF. The
first attempt took `ListItem`'s format from the field and dropped its font: the **name** then drew
while the **count** beside it — also field-derived, but still naming a font — stayed blank. So the
name is the fatal part. Every `.font` assignment is therefore dropped, not just the first one found.

**Mechanics**, all length-preserving:

- 55 bytes at the three `_highlightTextFormat` statements in `ListItem`, rewritten as
  `_label.getNewTextFormat()` (the adjacent `_selectedTextFormat` statement copied with one constant
  index changed, so every name it needs is already in the pool), the unchanged colour assignment, and
  a `Jump` over the eight bytes of slack.
- 1 byte in `UplayListItem`: the pushed constant index `c32 _highlightTextFormat` becomes
  `c17 _unitHighlightTextFormat`.
- 3 × 16 bytes: every remaining `<format>.font = <name>` statement replaced by a `Jump` over its own
  remaining bytes. These are the reward/action row's count, the units-history rows, and the buttons on
  a reward's detail page.

The script finds all of these **by shape and by reading the constant pool**, never by offset, and
prints what it dropped. The file size is asserted unchanged, so no jump, codesize, tag or file length
moves — the whole-file decompilation of the first two edits differed by exactly three lines.

The string `ArialUplayMedium` remains in four pools, now unread. Removing it would shorten them for
no gain.

**Consequence to accept:** hovered rows draw in the row's own font rather than the designers' heavier
weight. That weight does not exist in any file the overlay ships.

## Edit 3 — the splash

The sunset build replaced the package's splash bitmap with `old_gen_redirect.png`: a Ubisoft **Club**
screen with a QR code and `club.ubisoft.com`, none of which existed when this game shipped. It is
1280×720, and it is what the console rendered.

The replacement is the real Uplay splash, taken from the disc's own media archive
(`UPlayBrowserMedia.ubf`, sha1 `69c6329c54a63c82de13744abdac7614e8e3466c`), entry
`media/StartLoadingPage/Bitmaps/splashImg.png` (sha1 `d724c4c2e63136bedf240a869d2c18a887c77968`):

```sh
python3 -c "from PIL import Image; Image.open('media/StartLoadingPage/Bitmaps/splashImg.png') \
  .convert('RGBA').crop((384,152,1664,872)).save('assets/uplay/splash/uplay-splash.png')"
```

That file is a 2048×1024 power-of-two texture with the artwork inside it at native size: the
non-black region is **exactly 1280×720 at (384,152)**. So the crop needs no scaling, and the result is
8-bit RGBA — which is what the bitmap it replaces was, and what `tag254 charID=351` declares. **The
entry keeps the name `old_gen_redirect.png`**, because the SWF names it in a tag and renaming it would
change lengths for no benefit.

## What was tried and is deliberately not here

Three things were built, tested on the console, and reverted. They are recorded because each cost
real time and each looked right.

**Shipping the disc's bold font.** `Arial_Medium.ffd` and `Arial_Medium_1.png` were added to the
package so `ArialUplayMedium` would resolve. It did not help — the name would still not have matched,
since that file calls itself `Arial Medium` — and it cost every atlas page after the first, so glyphs
went missing across the whole interface. Removing it brought them back, which is how it was
identified. It also drove the `gearbig pack` fix below.

**Repointing the font name to `Arial`.** Four ConstantPool strings shortened from `ArialUplayMedium`,
with pool, tag and file lengths corrected. Correct as a patch, and a no-op on the console — which is
what proved the name was not the problem and pointed at the font assignment itself. The script is in
the history at `61da84a`.

**The splash as a video frame.** The last frame of `media/Movies/bink_uplaysplash.bik`, decoded with
ffmpeg — genuine, 1280×720, right format. Wrong picture for the job: the disc's own splash page plays
that video *before* this one is shown, so ending the animation and then re-displaying its final frame
read as a stutter. `splashImg.png` is the finished lockup the animation resolves into.

## Two things about the tooling

**`gearbig pack` ignores files the index does not list**, unless the fix at `ba71b77` is present. It
rebuilds from `gearbig-index.json`, so a file dropped into an extracted directory is silently skipped.
Forcing entries in by editing the index by hand produces an archive that still reads back with every
entry present and **every entry anonymous**, because the list of names is itself an entry and nobody
rewrote it. `Archive.Add` does rewrite it; `pack` now uses it. The test asserts names rather than
counts, because the count was right in the broken case.

**`named N of N` is not a substitute for a hash, and not a stand-in for one either.** Both are here
because they fail differently.

The order is recorded: `extract` writes `gearbig-index.json` with each entry's name, offset and size,
and `pack` reads it back, which is what makes an untouched round trip byte-exact. Note the format
carries **two** orders and they differ in this file -- the index lists entries in one order while the
data sits in another, `FileList.txt` and `Main/Main.feu` leading the layout while the index starts
somewhere in the middle of the bitmaps. `gearbig`'s own test fixture is built with the two
deliberately disagreeing so neither can be mistaken for the other.

So a hash is the check for a finished build, and the ones above are the ones to use. `named N of N`
is the check for a build in progress, because it is self-verifying and needs nothing to compare
against. It catches one failure a size or a count never will: the names live in a `FileList.txt`
entry that is itself part of the archive, so it can disagree with the entries around it. When that
happened here the archive read back with every entry present, every size right and the count right --
and every entry anonymous. It would have failed on the console while looking perfect on disk.

## Everything that differs, and nothing else

Two entries out of 121, which is the whole of it:

```sh
gearbig extract assets/uplay/package-original/Main.pkz.cpf a
gearbig extract assets/uplay/content/Packages/1.0.1/Main.pkz.cpf b
diff -rq --exclude=gearbig-index.json a b
```

```
Files a/Main/Bitmaps/old_gen_redirect.png and b/…    differ     <- edit 3
Files a/Main/Main.feu                and b/…         differ     <- edits 1 and 2
```

Nothing is added, nothing is removed, and every other entry is byte-identical. That diff is the
cheapest way to check a rebuild has not picked up anything it should not -- it catches a stray file
in the build directory, which `pack` will happily include now that it no longer ignores them.

## Checking a rebuild

```sh
go run ./cmd/gearbig verify assets/uplay/content/Packages/1.0.1/Main.pkz.cpf   # named 121 of 121
python3 tools/feu/as2.py <extracted>/Main/Main.feu | grep -c 'commandMap().mapEvent('   # 26
python3 tools/feu/as2.py <extracted>/Main/Main.feu | grep -c '\.font = '                # 0
```

26 rather than 13 says the bootstrap is restored; 0 font assignments says the hover fix is complete.
Both are cheap and both fail loudly.

## Backups

The package is **not in git**, deliberately: it is Ubisoft's and `.gitignore` says so. What git carries
is the checksums, which is enough to detect drift but not to recover from it. Before editing the
package, copy it somewhere outside the tree and verify:

```
B=/mnt/f/ClaudeHole/uplay-package-backup/<date>-<what-changed>
mkdir -p "$B/package-original" "$B/served-Packages-1.0.1"
cp -p assets/uplay/package-original/Main.pkz.cpf  "$B/package-original/"
cp -p assets/uplay/package-original/Main.pkg      "$B/package-original/"
cp -p assets/uplay/content/Packages/1.0.1/Main.pkz.cpf "$B/served-Packages-1.0.1/"
cp -p assets/uplay/content/Packages/1.0.1/Main.pkg     "$B/served-Packages-1.0.1/"
(cd "$B" && sha1sum package-original/* served-Packages-1.0.1/* > SHA1SUMS)
```

Back up **both**. The pristine copy is the input every rebuild runs against, and the served copy is the
last known-good output — the one actually running. They are not interchangeable: only the second tells
you what the console was booting when it last worked.

Known-good values, which are also recorded in `.gitignore` beside the rules that ignore these paths:

| file | bytes | sha1 |
|---|---|---|
| `package-original/Main.pkz.cpf` | 2,092,945 | `8414b692172d214638f382cae2429a60e60eef51` |
| `package-original/Main.pkg` | 6,730 | `067b0a3098706a266f78c054b379c9368b24c2bf` |
| `served/Main.pkz.cpf` | 2,053,078 | `89b48395322aa2589f39fa861cd3575fdb34828b` |
| `served/Main.pkg` | 6,730 | `3fe567448cd7b50d3bb6bfbde2ff77844502b2c7` |

The pristine package is also re-downloadable from Ubisoft's content host while that lasts, which is the
stated reason it is ignored rather than committed. It is not a reason to skip the backup: the whole
point of the mirror is that the CDN will eventually stop.
