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
| `Main/Main.feu` after patching | 712,339 | `b3a535314bcaa0a9bbfaf81bf8b9c183d94a10b8` |
| `Main/config.xml` after patching | 3,311 | `49414e8979f2c2587d6439bcb93e2166b8c533ee` |
| `Packages/1.0.1/Main.pkz.cpf` | 2,062,441 | `ac3b1b79ba70600e4b0149bfff9e686eab5290a0` |
| `Packages/1.0.1/Main.pkg` | 6,779 | `162600bfd7fb32d93859bdb017477c55c7d5817a` |

The three-edit build these numbers replaced was `Main.feu` 712,189
(`75b5725f62ea8fd1787ef826f0588839368bdaa5`) in a 2,053,078-byte archive
(`89b48395322aa2589f39fa861cd3575fdb34828b`).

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

python3 tools/feu/restore_bootstrap.py    "$B/Main/Main.feu" "$B/tmp.feu"
python3 tools/feu/highlight_format.py     "$B/tmp.feu"       "$B/tmp2.feu"
python3 tools/feu/add_stage_placements.py "$B/tmp2.feu"      "$B/tmp3.feu" --avatar-only
python3 tools/feu/show_ps3_avatar.py      "$B/tmp3.feu"      "$B/tmp4.feu"
python3 tools/feu/add_uplay_logo.py       "$B/tmp4.feu"      "$B/Main/Main.feu" \
        --png assets/uplay/logo/uplay_logo.png
rm "$B/tmp.feu" "$B/tmp2.feu" "$B/tmp3.feu" "$B/tmp4.feu"

cp assets/uplay/splash/uplay-splash.png "$B/Main/Bitmaps/old_gen_redirect.png"
cp assets/uplay/logo/uplay_logo.png     "$B/Main/Bitmaps/uplay_logo.png"

sed -i 's/platforms="pc,xbox360"/platforms="pc,xbox360,ps3"/' "$B/Main/config.xml"

go run ./cmd/gearbig pack "$B" assets/uplay/content/Packages/1.0.1/Main.pkz.cpf
```

Then the manifest — three numbers, and the server rewrites only one of them for itself:

| element | original | becomes |
|---|---:|---:|
| `<File Size=…>Main\Main.feu</File>` | 710244 | **712269** |
| `<File Size=…>Main\Bitmaps/old_gen_redirect.png</File>` | 165328 | **120827** |
| `<BigFile Size=…>` | 2092945 | **2062441** |

`patchManifest` rewrites `<BigFile Size=…>` as the package is served, because patching `config.xml`
in flight changes the compressed length. It does **not** touch the per-file sizes, so those two must
be correct at rest.

Order matters in one place only: `restore_bootstrap.py` asserts the input is the untouched
710,244-byte file, so it runs first. `highlight_format.py` changes no lengths and could run anywhere.
`add_stage_placements.py` does not assert a size — it asserts the *shape* of the root timeline, all
seven placements by depth, character and name — so it runs safely at any point after the extract, and
last is simply tidiest.

`config.xml` is edited with `sed` rather than a tool because it is one attribute in plain XML inside
the extracted tree, and `gearbig pack` recomputes the index, so nothing depends on its length.

**Use `sed`, or read and write the file in binary.** `config.xml` has CRLF line endings. Editing it
through Python's text mode silently rewrote all 135 of them to LF — a 131-byte change nobody asked
for, in a file that is Ubisoft's, invisible in a diff of the rendered XML and fatal to reproducing the
build. It was caught only because the recipe was re-run from scratch and the two archives disagreed.
That is what the reproduction check in this document is *for*; run it after any package edit.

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


## Edit 4 — the account strip is not on the stage, `add_stage_placements.py`

**Symptom.** The strip in the top right — avatar, player name, "Playing …", quote, unit balance —
does not draw. Nothing is logged, no request is made, and no server response changes it.

**Cause.** `Main.feu` exports a sprite named `avatarPanelView` (character 593, a real 329-byte sprite
with seven authored children) and **never places it**. The root timeline has seven `PlaceObject2`
tags, at depths 1, 3, 5, 7, 9, 11 and 19; depths 13, 15 and 17 are vacant. `mapInjections` still maps
`_contextView.avatarPanelView` into the injection point `avatarPanelContainer`, and `Injector.mapValue`
stores a mapping whatever its value is, so `AvatarPanel.container` is `undefined` and every write it
makes is silently discarded. `bottomNavigationView` and `uPlayLogo` are missing the same way.

**Edit.** `PlaceObject2` tags appended after the last root placement, at `0xC563`. Tag order does not
have to follow depth order — the display list sorts by depth — so they go at the end regardless. The
SWF `FileLength` at `0x04` is the only field that spans the insertion.

```
depth  8  char 593  avatarPanelView          <- between bgView (7) and carouselContainer (9)
depth 15  char 278  bottomNavigationView     <- --avatar-only omits these two
depth 17  char 278  uPlayLogo
```

**Depth 8 is read off the console, not guessed.** The vacant root depths are 13, 15 and 17, sitting
between `pagePanel` (11) and `Splash` (19), which looks like the obvious home for three deleted
placements. It is wrong for this one: at 13 the account strip draws *over* the carousel, and it
belongs behind it. That also undermines the depths chosen for the other two, which are guesses kept
only because there is nothing better to guess.

**Only the first restores authored art.** `bottomNavigationView` and `uPlayLogo` are not exported
under any character, so there is nothing of theirs to place; they are given character 278, the empty
8-byte one-frame sprite the file already reuses as a generic container for `carouselContainer` and
`Splash`. That is enough for a manager that attaches its own children and not enough for one that
expects authored art. `--avatar-only` leaves them out if they misbehave.

**The y coordinate is a guess and is meant to be tuned.** `_x` is always overwritten at runtime by
`alignCenter`/`alignRight` (anchorCenter 640, anchorRight 1193 on a 1280×720 stage), but `_y` is
authored and never assigned by code, and no intact build exists to read it from — the disc's own media
archive has no `Main` directory. The default 70 is reasoned from the panel's own children: the avatar
at −86 (tweened to −56), username and unit count at −3, the background plate at +30, "Playing …" at
+34, the quote at +66. Pass `--y` to move it.

## Edit 5 — Change Icon is hidden from PS3, in `config.xml`

**Symptom.** No way to choose an avatar. Unlike Shop and Share, the pages here are **complete**: the
routes `/profile/changeIcon` and `/profile/changeIcon/:icon` are mapped, and the views `ImagesList`
and `IconDetailPage` are exported and fully built.

**Cause.** One attribute on one item, and it is the only place `platforms` appears in the entire file:

```xml
<item platforms="pc,xbox360">
   <id>SubMenu_ChangeIcon</id>
   <url>/profile/changeIcon</url>
```

`OpenProfileCommand` builds the `/profile` list from this block and tests each item: no attribute →
include; attribute containing the platform → include; attribute present and not matching → skip.
`UPlayVar_Platform` is `PS3`, so the row is never added. The attribute exists to hide this one row.

**Edit.** `platforms="pc,xbox360"` → `platforms="pc,xbox360,ps3"`.

Adding the platform is preferable to breaking the attribute name — a nine-character rename such as
`platform5` would also work, by making the lookup `undefined` so the no-attribute branch includes it
unconditionally, and would preserve length for the in-flight `patchPackage`. But it hides the intent,
and since the package is repacked anyway the length does not need preserving.

**This does not by itself make a chosen avatar visible.** Three PS3 gates in the bytecode still
suppress the display — `AvatarPanelMediator._onCarouselReady` skips `__set__icon` entirely, and both
`ProfileDetailPage._setupAvatar` and `ChangeQuotePage._setupAvatar` return early. Selection will
store correctly and show on the icon pages; the strip will not show a picture until those are patched
too. They are deliberately not patched here.


## Edit 6 — the avatar is drawn on every platform but this one, `show_ps3_avatar.py`

**Symptom.** With the account strip on the stage (edit 4), the name, game, quote and unit count draw
but **no avatar picture ever appears** — and choosing a new icon does not change anything.

**Cause.** Three `if (platform != "PS3")` guards throw away a result the overlay has already computed
correctly. The identifier comes from the bootstrap, `IconCollection` resolves it against
`Games/Common/iconList.xml`, and the art is still on Ubisoft's content host:

| site | what the guard skips |
|---|---|
| `AvatarPanelMediator._onCarouselReady` | `__set__icon` **and** `__set__progress` |
| `AvatarPanelMediator._onAvatarUpdate` | `__set__icon`, so a changed icon never refreshes |
| `AvatarPanel.appear` | the `imageContainer` fade-in, **and** `showQuote()` |

The first is why there is no picture. The third matters even if the first is fixed: `appear` sets
`imageContainer._y = 100; _alpha = 0` unconditionally beforehand, so a loaded image would sit
invisible and 156 px out of position. It also explains a smaller oddity — on PS3 the quote does not
fade in with the rest of the strip but waits for the first page navigation, because `showQuote()` sits
on the far side of that same branch.

**Edit.** Each guard compiles to `Equals2; Not; Not; If <rel16>`, branching when the platform *is* PS3
to jump over the work. The branch offset is set to zero, so `If` pops its value and falls through to
the next instruction and the guarded calls always run. **Two bytes per site, no change in length**, so
no tag, `FileLength` or manifest fix-up — the `.feu` stays 712,269 bytes.

The sites are located by exact byte signature rather than by offset, because `add_stage_placements.py`
inserts earlier in the file and would move them. The tool asserts the match count (two for the
mediator, one for `appear`) and refuses to run otherwise.

**Why it was suppressed is not established.** The Xbox build showed a console persona where PS3 and PC
show a Uplay icon, so this may be a decision that outlived its cause. What is certain is that the data
is present and only the drawing was disabled.


## Edit 7 — the Uplay logo, `add_uplay_logo.py`

**Symptom.** No Uplay logo in the corner of the carousel.

**Cause.** Same removal as the account strip, one step worse. `mapInjections` maps
`_contextView.uPlayLogo` into `uplayIconContainer` and `UplayIcon` consumes it, but the sprite is not
on the stage *and* is not exported under any character. The art went with the placement, so edit 4
cannot help: there is nothing to place. `UplayIcon` attaches no art of its own — it takes the container
and wires `onRelease` to navigate home — so whatever is placed **is** the logo.

**What makes this cheap.** This build does not embed its bitmaps. It names them, through Scaleform's
external-image tag **254**:

```
u16 characterId, u16 width, u16 height, NUL-terminated filename
```

with 107 loose PNGs beside the `.feu` in the archive under `Main/Bitmaps/`. So no shape authoring and
no image embedding is needed — one tag naming a file, a one-frame sprite to hold it, and a placement.

**Edit.** Four tags appended after the last root placement, plus one file:

```
tag 254  char 904   256x128  Bitmaps/uplay_logo.png
tag   2  char 905   DefineShape: a 256x128 rectangle with a bitmap fill on 904
tag  39  char 906   one frame, holding a PlaceObject2 of char 905 at depth 1
tag  26  char 906   depth 10, (40, 24), named uPlayLogo
```

**A file added to the archive did not load; an existing filename did.** Our art was shipped twice in
one build -- once as a new `Bitmaps/uplay_logo.png`, once overwriting the existing
`Bitmaps/videoplayer_smallBgBar.png`. Only the second drew, so the logo now travels under the carrier's
name and **no entry is added to the archive at all**: the package still holds 121 entries, and the only
changes are replaced bytes and an in-place rewrite of the carrier's declared dimensions.

**The reason is not yet isolated, and the honest statement is narrower than it looks.** That test
changed two things at once: the filename was new *and* the file landed at a different place in the
archive -- `gearbig` packs unindexed files at the front of the data region, at offset 2101, where every
original image sits between 15 KB and 2.3 MB in. So what is proven is "a new file packed at the front
did not load", not "new files never load". Distinguishing them means adding a new file with its name
inserted into `order` in `gearbig-index.json` beside an image that works, so it is laid out next to its
neighbours. Until that is run, prefer a carrier.

**Two more things had to be learned the hard way here, and both fail silently.**

*An external image is not a display object.* The first attempt placed char 904 directly and drew
nothing.

*The rectangle has to be wound the exporter's way.* `fill1` is the fill on one side of the path, so a
rectangle traced in the opposite direction puts the bitmap on the **outside** of its own outline — a
correct, well-formed, completely invisible shape. Char 352 begins at the far corner and goes left, up,
right, down; an anticlockwise-from-the-origin version of the same rectangle renders nothing. This cost
three build-and-test cycles and was only settled by placing char 352 itself beside the new shape as a
control: the control drew, the new shape did not, which proved the placement, the depth and the image
path were all fine and put the fault where it actually was. Every one of the file's own image
characters is consumed by a `DefineShape` carrying a **type 0x43** fill — clipped, non-smoothed — that
names the image and scales it by 20, twips per pixel, so the bitmap covers the rectangle one to one.
`old_gen_redirect.png` is char 351 and its shape is char 352; that pair is what this one copies.

Definitions must precede the placement that uses them, and tags within a frame are processed in order,
so all three go in together. Character ids 904 and 905 are free — 903 is the highest the file defines,
and the tool refuses to run if that is no longer true. Depth 10 puts the logo above
`carouselContainer` (9) and below `pagePanel` (11), so it sits over the carousel it belongs to and a
page drawn on top covers it.

`Main/Bitmaps/uplay_logo.png` is added to the archive and needs its own `<File Size=…>` line in
`Main.pkg`, which is why the manifest grows from 6,730 to 6,779 bytes.

**The art is Ubisoft's own, off the disc, not invented.** `UPlayBrowserMedia.ubf` entry
`media/UplayLinkApp/Uplay_uplay_logo_MapDesc.png`, 256×128, copied byte for byte. The blue "Uplay
beta" wordmark from the loading screen is a different asset: `StartLoadingPage/Bitmaps/` holds it as
separate 20×20 and 64×64 layers that are composed and animated in code, which would have to be
reinvented rather than copied.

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
