# The files of the Uplay overlay

The Uplay overlay downloads its pages, texts and pictures from our server. The server needs a folder with
those files, and one command makes it from Ubisoft's original files.

## Making the folder

**1. Put Ubisoft's files where the command looks for them.** That is `runtime/assets/uplay/`, or `uplay` in
the folder that `server.assets` names. They are Ubisoft's, so git does not have them, except for the picture
in `splash/`, which is in it.

| in `runtime/assets/uplay/` | what it is | where it is from |
|---|---|---|
| `package-original/Main.pkz.cpf`, `Main.pkg` | the overlay's pages, as Ubisoft last changed them in 2024 | `Packages/1.0.1/` on Ubisoft's content host |
| `splash/uplay-splash.png` | the picture at the start | the game's disc, cut out as [edit 3](#edit-3--the-splash) says |
| `logo/uplay_logo.png` | the Uplay logo | the disc: `media/UplayLinkApp/Uplay_uplay_logo_MapDesc.png` |
| `ps3buttons/X.png`, `circle.png`, `triangle.png` | the pictures of the buttons | the disc: `media/PS3/` |
| `content/` | the texts, `UPlay10/Localized/en-us.xml`, the list of icons, `Games/Common/iconList.xml`, and the pictures and films in `Games/` | the same folders on the content host |

The files of the disc are packed in `USRDIR/UPlayBrowserMedia.ubf`. This unpacks it into a new folder:

```
.venv\Scripts\python -m acb overlay extract UPlayBrowserMedia.ubf FOLDER
```

**2. Run the command**, from the folder of the repository. It takes about ten seconds:

```
.venv\Scripts\python -m acb overlay build
```

**3. The result** is the folder `content` in `data`, or in the folder that `server.data` names. It has the
changed package and copies of everything in `runtime/assets/uplay/content/`. In the texts, the caption of
the panels Shop and Share is "Coming Soon" and no longer "Visit us at Uplay.com". Ubisoft's files are never
changed. `python -m acb check` says if the overlay still lacks a file it needs.

- **If a file is missing or is not the original**, the command names it and writes nothing.
- **It may be run again**, also while the server runs. A file that is there already and equal is left alone.
  One that differs, such as a picture of your own, is kept and named. `--replace` writes over those too.
- **The package and its list of files belong together.** They are `Main.pkz.cpf` and `Main.pkg` in
  `content/Packages/1.0.1/`. If one of them is there and differs, neither is written, and both are named.
  `--replace` makes both ours again.
- **A link in `content` that leads out of it** stops the command before it writes anything.
- **`--source FOLDER`** takes Ubisoft's files from another folder than `runtime/assets/uplay/`.
- **Two small pictures of players are missing**, because no copy of them is known:
  `Games/SC5/profile/SamFisher_s.png` and `Games/SKT/profile/Shaun_s.png`. If you find them, put them into
  `runtime/assets/uplay/content/` and run the command again.

The command makes the same package, byte for byte, as the older tools described below, and a test compares
the hashes. That package has been used on a console with the Go server. The rest of this page is about how
the package was changed, and why.

# How the package is changed

Everything done to the Uplay overlay package we serve, in enough detail to reproduce it byte for byte
from the untouched original.

**Scope.** This is the package only -- the `.feu` bytecode and the files inside the archive. The
server also has to answer the calls the restored bootstrap then makes, and neither half produces a
working overlay alone; that side is in [uplay.md](uplay.md) under "The bootstrap call, and the rest
of what the server must answer".

The package the console downloads is not the one Ubisoft shipped in 2010. It is the **2024 sunset
build**, which still contains the whole 266-class application but has had its bootstrap severed, its
splash replaced with a redirect to a website, and several display objects deleted outright. Eight
edits put it back, and none is a rewrite: most are byte-length-preserving bytecode patches, two add
artwork the build was stripped of, and one is an XML attribute.

The edits of the page are in `src/acb/overlay/page_edits.py`, and the others in `build.py` beside it. The
command always makes all eight. The names in this table are those of the older scripts in `tools/feu/`,
which do the same one by one and stay until the Go server goes.

| # | edit | what it fixes | required? |
|---|---|---|---|
| 1 | `restore_bootstrap.py` | the overlay never leaves the redirect screen | **yes** |
| 2 | `highlight_format.py` | hovered carousel rows draw no text | **yes** |
| 3 | the splash bitmap | the redirect artwork | **yes** |
| 4 | `add_stage_placements.py` | the account strip is not on the stage | **yes** |
| 5 | `config.xml` attribute | Change Icon is hidden from PS3 | optional |
| 6 | `show_ps3_avatar.py` | the avatar is computed and discarded | optional |
| 7 | `add_uplay_logo.py` | the Uplay logo has no character to place | optional |
| 8 | `add_bottom_bar.py` | the button-prompt bar is not on the stage | optional |

Edits 7 and 8 are optional but, unlike 5 and 6, restore things the retail overlay had.

Edits 5 and 6 override a decision Ubisoft made deliberately — the console shipped without a Uplay
avatar. Leaving them out is a supported configuration, not a broken one.

## Where the built package lives

The Python server has it in `data/content/Packages/1.0.1/`, where the command puts it. What follows is about
the Go server, which serves `runtime/assets/uplay/content/`.

**The built packages are not on `master`.** `runtime/assets/uplay/content/` is gitignored there, because the
package is Ubisoft's and is re-downloadable from their content host. What `master` carries is this
document and the tools in `tools/feu/` — everything needed to *rebuild* the package, and nothing of
Ubisoft's.

The built artefacts are force-added on a branch of their own:

```
git checkout uplay-package
```

**The branch is orphaned.** It shares no history with `master` — it is six commits, each holding
nothing but `Main.pkz.cpf` and `Main.pkg`, so checking it out gets you the package and none of the
source tree. One commit per stage, with its checksums in the commit message:

| commit | contains | strip `y` | `Main.pkz.cpf` sha1 |
|---|---|---:|---|
| `f1ef6f9` | edits 1–3: bootstrap, highlight, splash | — | `89b48395322aa2589f39fa861cd3575fdb34828b` |
| `afdbd03` | + edit 4: the account strip | 70 | `bbdbffd2e3a268eb5f6a4c2d16a4e45ad86fe158` |
| `6f87f9b` | + edits 5–6: the avatar, optional | 70 | `2ed6fdb9d0e71ff940fc3f6f3d7eab61b7cc4be0` |
| `0913014` | + edit 7: the Uplay logo | 70 | `bb495a65b649ce65af0b692e7e5cbd083717f146` |
| `9591630` | + edit 8: the button-prompt bar | 70 | `a18798d83a590c0cfe1d8a63564eda3d42bac8db` |
| `143c70b` | the same, restruck at `y = 56` | **56** | `64af7d6ced19e70001e86c4f960987f5c6d1eb75` |

**Only the tip is current.** The five commits below it were built before the strip's y was measured
(edit 4), so they carry `y = 70` and their checksums do not match the per-edit tables further down
this document, which were recomputed at 56. They are kept as history, not as installable stages: to
install an intermediate stage as it would be built today, follow that edit's own "just this edit"
recipe rather than checking out its commit. `143c70b` is the only commit that agrees with the rest of
this document.

**Build on `master`, never on the branch.** The branch has no tools on it at all now, which is the
point: there is nothing there to build with, and nothing to go stale. An earlier version of this
branch carried a copy of the whole source tree, and building while it was checked out silently used a
`gearbig` that predated the name-table fix and produced a corrupt archive.

To install any stage without building anything:

```sh
git checkout uplay-package -- runtime/assets/uplay/content/Packages/1.0.1/
git restore --staged runtime/assets/uplay/content/          # <- do not skip this
```

Any commit on the branch works in place of the branch name, so `git checkout 53c8d7c -- …` installs
the account strip without the avatar.

**Two traps, both found by trying it rather than reasoning about it.**

`git checkout <ref> -- <path>` **stages** what it writes. On `master` the files then sit in the index
as new additions, ignore rule or not, and the next `git add .` or `git commit -a` commits Ubisoft's
package to `master`. The `git restore --staged` above undoes that and leaves the files on disk, which
is the state you want: present, and invisible to git.

**Switching branches deletes them.** They are tracked on `uplay-package` and ignored on `master`, so
`git checkout master` removes them from the working tree entirely. That is not a git accident to work
around — but it is a live hazard, because the Go server treats a missing file as a cache miss and
**re-downloads the unmodified 2024 package from Ubisoft's content host**, silently replacing every
edit with the sunset build. If the overlay suddenly looks like it did before any of this work, that is
what happened. Re-run the checkout above.

## Identities

Inputs, all of which must match before starting:

| file | bytes | sha1 |
|---|---:|---|
| `runtime/assets/uplay/package-original/Main.pkz.cpf` | 2,092,945 | `8414b692172d214638f382cae2429a60e60eef51` |
| `runtime/assets/uplay/package-original/Main.pkg` | 6,730 | `067b0a3098706a266f78c054b379c9368b24c2bf` |
| `runtime/assets/uplay/splash/uplay-splash.png` | 120,827 | `3833d9559cc6f51a9328985f2cfb0399d5a999f5` |
| `runtime/assets/uplay/logo/uplay_logo.png` | 10,096 | `c092e8665582d2aa41023370db67878ed62a67d9` |
| `runtime/assets/uplay/ps3buttons/X.png` | 344 | `b2b792fe8c84e5c11fddc3828c1e1f2c10a6376d` |
| `runtime/assets/uplay/ps3buttons/circle.png` | 543 | `c2d81e0871ad220f4a4c2144eff1f37090ce12c9` |
| `runtime/assets/uplay/ps3buttons/triangle.png` | 352 | `9bdd8380f1879298357ea7d795496bf03f4648ff` |
| `Main/Main.feu` inside the original | 710,244 | `0224955c6d1487e2885174a5b06cdeb88d79a3ff` |

Outputs:

| file | bytes | sha1 |
|---|---:|---|
| `Main/Main.feu` after patching | 712,462 | `0abd8df84f7714d98da5e14e160aef4b90159aae` |
| `Main/config.xml` after patching | 3,311 | `49414e8979f2c2587d6439bcb93e2166b8c533ee` |
| `Packages/1.0.1/Main.pkz.cpf` | 2,064,140 | `64af7d6ced19e70001e86c4f960987f5c6d1eb75` |
| `Packages/1.0.1/Main.pkg` | 6,918 | `86ca1c3b02fbb81dba9efe7179f78e1e0a6984e3` |

The archive inside that wrapper, which is the identity that survives a compiler change, is
**2,752,799** bytes, sha1 `87692375e25583e2a0f2cdf9c94ebddc43ede9ba`.

The three-edit build these numbers replaced was `Main.feu` 712,189
(`75b5725f62ea8fd1787ef826f0588839368bdaa5`) in a 2,053,078-byte archive
(`89b48395322aa2589f39fa861cd3575fdb34828b`).

**On "byte for byte".** Two independent runs of the recipe below produced identical output, and it
matches what is served. But the `.cpf` is a zlib wrapper around the archive, and reproducing a
deflate stream exactly needs the same compressor — this was built with **go1.26.5**. The Python command has
a compressor of its own that gives the same bytes (`src/acb/formats/deflate.py`). A different Go
version may well produce a different wrapper around identical content, which is why the number that
actually identifies the result is the **archive inside** it:

```
original          wrapper 2,092,945   archive 2,783,601   sha1 2b85d30030ea5240401945d026ba70590502634f
three-edit build  wrapper 2,053,078   archive 2,741,045   sha1 c5514a4547120eee0e730444cf06f8b6985421be
```

(That pair is from the edits 1–3 build, kept because the numbers were measured; run
`gearbig verify` on any later build for its own.)

If the archive hash matches and the wrapper does not, the build is correct and the compressor differs.
`gearbig verify` compares the archive inside the wrapper for exactly this reason.

## The recipe

`python -m acb overlay build` does all of this. These are the same steps with the older tools.

```sh
export PATH=$PATH:~/.local/go/bin
B=$(mktemp -d)

go run ./cmd/tools/gearbig extract runtime/assets/uplay/package-original/Main.pkz.cpf "$B"

python3 tools/feu/restore_bootstrap.py    "$B/Main/Main.feu" "$B/t1.feu"
python3 tools/feu/highlight_format.py     "$B/t1.feu"        "$B/t2.feu"
python3 tools/feu/add_stage_placements.py "$B/t2.feu"        "$B/t3.feu" --avatar-only
python3 tools/feu/show_ps3_avatar.py      "$B/t3.feu"        "$B/t4.feu"          # optional
python3 tools/feu/add_uplay_logo.py       "$B/t4.feu"        "$B/t5.feu" \
        --png runtime/assets/uplay/logo/uplay_logo.png
python3 tools/feu/add_bottom_bar.py       "$B/t5.feu"        "$B/Main/Main.feu"
rm "$B"/t?.feu

cp runtime/assets/uplay/splash/uplay-splash.png "$B/Main/Bitmaps/old_gen_redirect.png"

cp runtime/assets/uplay/logo/uplay_logo.png "$B/Main/Bitmaps/uplay_logo.png"

mkdir -p "$B/PS3"
cp runtime/assets/uplay/ps3buttons/*.png "$B/PS3/"

sed -i 's/platforms="pc,xbox360"/platforms="pc,xbox360,ps3"/' "$B/Main/config.xml"   # optional

go run ./cmd/tools/gearbig pack "$B" runtime/assets/uplay/content/Packages/1.0.1/Main.pkz.cpf

# the manifest, from the archive rather than by hand
cp runtime/assets/uplay/package-original/Main.pkg runtime/assets/uplay/content/Packages/1.0.1/Main.pkg
go run ./cmd/tools/gearbig manifest runtime/assets/uplay/content/Packages/1.0.1/Main.pkz.cpf
```

`gearbig manifest` rewrites the `.pkg` beside an archive so it describes it: every `<File Size=…>` in
layout order, and `<BigFile Size=…>`. Names already present keep the spelling the original generator
used — the file writes an entry inside `Main/` as `Main\Bitmaps/foo.png` and one beside it as
`Main\..\UplayFonts\Arial.ffd`, and matching by resolved path rather than by text avoids churning
the document. Only an entry the manifest has never seen gets a name derived.

For reference, the numbers it produces, and the one the server rewrites for itself:

| element | original | becomes |
|---|---:|---:|
| `<File Size=…>Main\Main.feu</File>` | 710244 | **712462** |
| `<File Size=…>Main\Bitmaps/old_gen_redirect.png</File>` | 165328 | **120827** |
| `<BigFile Size=…>` | 2092945 | **2064140** |

The two lines marked *optional* above are the avatar, which PS3 shipped without on purpose. Leaving
both out is a supported configuration and gives the authentic console experience; see edits 5 and 6.
The built packages for each stage are committed on the **`uplay-package`** branch, one commit per
edit, so a working build is recoverable without running any of this.

`patchManifest` rewrites `<BigFile Size=…>` as the package is served, because patching `config.xml`
in flight changes the compressed length. It does **not** touch the per-file sizes, so those must be
correct at rest — which is what `gearbig manifest` is for, and what `gearbig verify` now checks.

**Nothing in the archive can vouch for the manifest**, and nothing in the manifest points back, so the
two drift silently. That has cost two builds: `Main/config.xml` left declared at 3307 after the avatar
edit made it 3311, and a set of added files that packed at the front of the data region and shifted
every original entry out from under the manifest's ordering. Both are invisible in the archive, and
both are now caught.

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
  .convert('RGBA').crop((384,152,1664,872)).save('runtime/assets/uplay/splash/uplay-splash.png')"
```

That file is a 2048×1024 power-of-two texture with the artwork inside it at native size: the
non-black region is **exactly 1280×720 at (384,152)**. So the crop needs no scaling, and the result is
8-bit RGBA — which is what the bitmap it replaces was, and what `tag254 charID=351` declares. **The
entry keeps the name `old_gen_redirect.png`**, because the SWF names it in a tag and renaming it would
change lengths for no benefit.


## Edit 4 — the account strip is not on the stage, `add_stage_placements.py`

**This edit is the status bar, and it stands on its own.** It is not part of the avatar work and does
not depend on it. See edits 5 and 6, which are optional and which PS3 deliberately did without.

**Symptom.** The strip in the top right — player name, "Playing …", quote, unit balance and avatar —
does not draw at all. Nothing is logged, no request is made, and no server response changes it.

**Cause.** `Main.feu` exports a sprite named `avatarPanelView` (character 593) and **never places it**.
The name is Ubisoft's and it is misleading: the sprite is the whole strip, holding the background
plate, the username and current-game text, the quote, the progress element, the unit counter and the
avatar's `imageContainer` — the picture is one child among several. The root timeline carries seven
`PlaceObject2` tags, at depths 1, 3, 5, 7, 9, 11 and 19. `mapInjections` still maps
`_contextView.avatarPanelView` into the injection point `avatarPanelContainer`, and `Injector.mapValue`
stores a mapping whatever its value is, so `AvatarPanel.container` is `undefined` and every write it
makes — `init`, `appear`, `__set__userName`, `__set__quote`, `__set__tokens` — is silently discarded.

So the component, its art, its export entry and the code driving it were all left intact. The one
thing removed was the instruction to put it on screen.

**Edit.** One `PlaceObject2` tag appended after the last root placement, putting character 593 on the
root at depth 8. The instance name must be exactly `avatarPanelView`, because that is what
`mapInjections` reads. Tag order need not follow depth order — the display list sorts by depth —
and the SWF `FileLength` at `0x04` is the only field spanning the insertion.

```
depth 8   char 593   avatarPanelView      <- between bgView (7) and carouselContainer (9)
```

**Two numbers here are ours rather than recovered, and neither came out of the file.**

*Depth 8* came from the console. The vacant root depths are 13, 15 and 17, sitting between `pagePanel`
(11) and `Splash` (19), which looks like the obvious home for a deleted placement — and is wrong for
this one. At 13 the strip draws *over* the carousel; it belongs behind it.

*`y = 56`* cannot be read out of the file. `_x` is always overwritten at runtime by
`alignCenter`/`alignRight` (anchorCenter 640, anchorRight 1193 on a 1280×720 stage), but `_y` was
authored into the deleted tag, and no intact build of this package exists anywhere — the disc's own
media archive has no `Main` directory, and the content host serves only this one version.

It is, however, **measurable**, and that is where the value comes from. Normalising a console
screenshot to the retail overlay's 1280×720 and comparing the account strip against the carousel:

| | plate bottom | carousel card top | gap |
|---|---:|---:|---:|
| retail | 150.0 | 167.0 | **17.0** |
| ours at `y = 70` | 174.6 | 177.7 | **3.1** |

so 56 = 70 − 14. The first value, 70, was reasoned from the panel's own child offsets and put the
strip hard against the carousel. What is matched is the **gap**, not the absolute position: our
carousel sits about 11 px lower than the reference frame's, so matching the plate's absolute y instead
would have moved it 25 px and overshot. Pass `--y` to move it.

**What this edit gives you, and what it does not.** The strip appears with the name, the current game,
the quote and the unit balance. **No avatar picture** — PS3 suppresses that in the bytecode, which is
edit 6. That is not a half-finished result: it is what the console did in retail.

**The two placeholder placements.** `--avatar-only` places only character 593. Without it the tool also
places `bottomNavigationView` and `uPlayLogo` at depths 15 and 17 using character 278, the empty 8-byte
sprite the file reuses as a generic container. Neither draws anything: their art is not merely
unplaced but absent, exported under no character at all. `BottomNavigationManager` wants a container
with four named children (`exit`, `back`, `select`, `search`) and `UplayIcon` attaches no art of its
own, so an empty container gives them nothing. **Use `--avatar-only`.** The logo is solved differently,
in edit 7.

### Just this edit, from the pristine package

```sh
export PATH=$PATH:~/.local/go/bin
B=$(mktemp -d)
go run ./cmd/tools/gearbig extract runtime/assets/uplay/package-original/Main.pkz.cpf "$B"

python3 tools/feu/restore_bootstrap.py    "$B/Main/Main.feu" "$B/t1.feu"
python3 tools/feu/highlight_format.py     "$B/t1.feu"        "$B/t2.feu"
python3 tools/feu/add_stage_placements.py "$B/t2.feu"        "$B/Main/Main.feu" --avatar-only
rm "$B/t1.feu" "$B/t2.feu"

cp runtime/assets/uplay/splash/uplay-splash.png "$B/Main/Bitmaps/old_gen_redirect.png"

go run ./cmd/tools/gearbig pack "$B" runtime/assets/uplay/content/Packages/1.0.1/Main.pkz.cpf
rm -rf "$B"
```

Then two numbers in `Main.pkg`: `<File Size=…>Main\Main.feu</File>` becomes **712216**, and
`<BigFile Size=…>` becomes **2053098**. (`old_gen_redirect.png` is already **120827** from edit 3.)
`gearbig manifest` writes both from the archive rather than by hand.

| file | bytes | sha1 |
|---|---:|---|
| `Main/Main.feu` | 712,216 | `44ff80a9f30f5966b4136160924b46499bdb5cd1` |
| `Packages/1.0.1/Main.pkz.cpf` | 2,053,098 | `5bd212b20ba991916f3644a34cf9dd25fe640cbc` |
| `Packages/1.0.1/Main.pkg` | 6,730 | `679ccf5d95a5494be110b2f85c66b4ac63de6d7c` |

## Edits 5 and 6 — the avatar, which PS3 deliberately did without

**These two are optional and should be treated as such.** Everything before them repairs damage: the
2024 sunset repackaging deleted things the code still expects. These two do something different — they
**override a platform decision Ubisoft made on purpose**. The console shipped without a Uplay avatar,
and it did so in two independent places, which is not what an accident looks like:

- three `if (platform != "PS3")` guards in the bytecode throw away an avatar the overlay has already
  resolved correctly, and
- the Change Icon menu entry carries `platforms="pc,xbox360"`, the only use of that attribute in the
  entire file.

Video of the retail console overlay agrees: PS3 players had no avatar. Skipping both edits leaves the
account strip showing the name, the current game, the quote and the unit balance — the authentic PS3
strip, not a broken one. Take them if you want the feature; leave them for fidelity.

### Edit 5 — Change Icon is hidden from PS3, in `config.xml`

**Symptom.** No way to choose an avatar. Unlike Shop and Share, the pages here are **complete**: the
routes `/profile/changeIcon` and `/profile/changeIcon/:icon` are mapped, and the views `ImagesList`
and `IconDetailPage` are exported and fully built. `IconDetailPage` posts
`<Field>Avatar</Field><Value>{id}</Value>`, which our profile route already stores.

**Cause.** One attribute on one item, and the only place `platforms` appears in the file:

```xml
<item platforms="pc,xbox360">
   <id>SubMenu_ChangeIcon</id>
   <url>/profile/changeIcon</url>
```

`OpenProfileCommand` builds the `/profile` list from this block and tests each item: no attribute →
include; attribute containing the platform → include; attribute present and not matching → skip.
`UPlayVar_Platform` is `PS3`, so the row is never added.

**Edit.** `platforms="pc,xbox360"` → `platforms="pc,xbox360,ps3"`.

Adding the platform is preferable to breaking the attribute name — a nine-character rename such as
`platform5` would also work, by making the lookup `undefined` so the no-attribute branch includes it
unconditionally, but it hides the intent. **Edit it with `sed`, or read and write the file in binary.**
`config.xml` has CRLF line endings and Python's text mode silently rewrites all 135 of them.

### Edit 6 — the avatar is computed and then thrown away, `show_ps3_avatar.py`

**Symptom.** With the strip on the stage, the name, game, quote and units draw but **no picture ever
appears** — and choosing a new icon changes nothing.

**Cause.** The overlay resolves the avatar perfectly well on PS3: the identifier comes from the
bootstrap, `IconCollection` resolves it against `Games/Common/iconList.xml`, and the art is still on
Ubisoft's content host. Five guards then discard the result:

| site | what the guard skips |
|---|---|
| `AvatarPanelMediator._onCarouselReady` | `__set__icon` **and** `__set__progress` |
| `AvatarPanelMediator._onAvatarUpdate` | `__set__icon`, so a changed icon never refreshes |
| `AvatarPanel.appear` | the `imageContainer` fade-in, **and** `showQuote()` |
| `ProfileDetailPage._setupAvatar` | the large avatar on the profile page |
| `ChangeQuotePage._setupAvatar` | the same, beside the quote editor |

The first is why there is no picture. The third matters even once the first is fixed: `appear` sets
`imageContainer._y = 100; _alpha = 0` unconditionally beforehand, so a loaded image would sit invisible
and 156 px out of position. It also explains a smaller oddity — on PS3 the quote does not fade in with
the rest of the strip but waits for the first page navigation, because `showQuote()` sits beyond that
same branch.

**Edit.** Each guard compiles to `Equals2; Not; Not; If <rel16>`, branching when the platform *is* PS3
to jump over the work. The branch offset is set to zero, so `If` pops its value and falls through.
**Two bytes per site, no change in length** — the `.feu` stays 712,216 bytes, so no `FileLength` or
manifest fix-up. Sites are found by byte signature, not offset, because edit 4 inserts earlier in the
file; the tool asserts the match count and refuses otherwise.

**The last two were found by signature, not by address.** Both are `Equals2; Not; Not; If +153` and
they are the only two guards of that shape and offset in the file, in different classes with different
constant-pool indices (62 and 83). They are what puts the large avatar on the profile and change-quote
pages; the strip works without them, which is why they were added only once the rest was confirmed.

### Just these two edits, on top of edit 4

```sh
export PATH=$PATH:~/.local/go/bin
B=$(mktemp -d)
go run ./cmd/tools/gearbig extract runtime/assets/uplay/package-original/Main.pkz.cpf "$B"

python3 tools/feu/restore_bootstrap.py    "$B/Main/Main.feu" "$B/t1.feu"
python3 tools/feu/highlight_format.py     "$B/t1.feu"        "$B/t2.feu"
python3 tools/feu/add_stage_placements.py "$B/t2.feu"        "$B/t3.feu" --avatar-only
python3 tools/feu/show_ps3_avatar.py      "$B/t3.feu"        "$B/Main/Main.feu"
rm "$B/t1.feu" "$B/t2.feu" "$B/t3.feu"

cp runtime/assets/uplay/splash/uplay-splash.png "$B/Main/Bitmaps/old_gen_redirect.png"
sed -i 's/platforms="pc,xbox360"/platforms="pc,xbox360,ps3"/' "$B/Main/config.xml"

go run ./cmd/tools/gearbig pack "$B" runtime/assets/uplay/content/Packages/1.0.1/Main.pkz.cpf
rm -rf "$B"
```

`Main.feu` is unchanged at **712216** — `show_ps3_avatar.py` only zeroes branch offsets, so it moves no
lengths — and the archive happens to compress to the same **2053098** as edit 4 alone. Both files
differ in content; only the sha1 tells them apart, which is the reason to check it.

| file | bytes | sha1 |
|---|---:|---|
| `Main/Main.feu` | 712,216 | `d19bf24d337e925fd8b1b7cd6cd630f630110659` |
| `Main/config.xml` | 3,311 | `49414e8979f2c2587d6439bcb93e2166b8c533ee` |
| `Packages/1.0.1/Main.pkz.cpf` | 2,053,098 | `6b82d16e15ca2e4799080774d48e4035a702944a` |
| `Packages/1.0.1/Main.pkg` | 6,730 | `a51f734f5afb5f26ccec3b6d97b131758013ce64` |

**The server side is separate and stays either way.** `internal/uplay` reads the player's avatar and
quote from their `ubi_accounts` row. The icon is **9**, the Brotherhood Ezio — seeded when the account
is created rather than substituted when the page is served, so it is a value the player's own edit
replaces. Without these edits the avatar value is simply never drawn, and the quote — which the strip
does show — still benefits.

## Edit 7 — the Uplay logo, `add_uplay_logo.py`

**Optional**, and unlike edits 5 and 6 this one restores something Ubisoft shipped rather than
overriding a decision: the retail overlay had a Uplay logo in the top left, and the sunset build does
not.

**Symptom.** No logo on the carousel screen.

**Cause.** The same removal as the account strip, one step worse. `mapInjections` maps
`_contextView.uPlayLogo` into the injection point `uplayIconContainer` and `UplayIcon` consumes it,
but the sprite is neither on the stage **nor exported under any character** — the art went with the
placement, so edit 4 cannot help: there is nothing to place. `UplayIcon` attaches no art of its own;
it takes the container and wires `onRelease` to navigate home, so whatever is placed **is** the logo.

**Edit.** Four tags appended after the last root placement, plus one file added to the archive:

```
tag 254  char 904   256x128  Bitmaps/uplay_logo.png
tag   2  char 905   DefineShape: a 256x128 rectangle with a bitmap fill on 904
tag  39  char 906   one frame, holding a PlaceObject2 of char 905 at depth 1
tag  26  char 906   depth 10, (72, 17), named uPlayLogo
```

The art is Ubisoft's own, off the disc: `UPlayBrowserMedia.ubf` entry
`media/UplayLinkApp/Uplay_uplay_logo_MapDesc.png`, 256×128, copied byte for byte.

### Three things that fail silently, and cost three build-and-test cycles

**An external image is not a display object.** The first attempt placed char 904 directly and drew
nothing at all. Every one of the file's own image characters is consumed by a `DefineShape` carrying
a **type `0x43`** fill — clipped, non-smoothed — that names the image and scales it by 20, twips per
pixel. `old_gen_redirect.png` is char 351 and its shape is char 352; that pair is what this copies.

**The rectangle has to be wound the exporter's way.** `fill1` is the fill on one side of the path, so
tracing the outline the other way puts the bitmap **outside** its own boundary — a correct,
well-formed, completely invisible shape. Char 352 begins at the far corner and goes left, up, right,
down; an anticlockwise-from-the-origin rectangle of the same size renders nothing.

**Adding the file used to corrupt the archive**, which is what made the first two points so hard to
isolate: for a while the evidence said new files never load, and this document said so. That was our
packer leaving the name table stale — see the note under "Adding a file" below. With `gearbig` fixed,
the logo is an ordinary new entry and nothing has to be sacrificed to carry it.

The tool keeps `--carrier NAME` for shipping the art under an existing image's filename instead. It is
only needed with a `gearbig` that cannot rebuild the name table, and it costs whatever image it
displaces.

### The position is measured, not chosen

From an unscaled 1280×720 capture of the retail overlay: its logo ink occupies **x 105..324,
y 40..117** — 220×78 — and its top sits **12 px above the account strip's top**, which is the
cross-check that does not depend on the logo asset at all.

Our asset is the same mark **without the "beta" wordmark**: 190×81 of ink, inset (33, 23) inside its
own 256×128 rectangle. Subtracting the inset from the retail corner gives the placement, `105-33` and
`40-23`. Depth 10 puts it above `carouselContainer` (9) and below `pagePanel` (11).

The heights differ by 3 px, about 4%, because this is the disc's **link-app** logo rather than the
overlay's own asset. Scaling by 78/81 would close it, at the cost of resampling a 256×128 bitmap;
left unscaled deliberately.

### Just this edit, on top of edits 1–6

```sh
export PATH=$PATH:~/.local/go/bin
B=$(mktemp -d)
go run ./cmd/tools/gearbig extract runtime/assets/uplay/package-original/Main.pkz.cpf "$B"

python3 tools/feu/restore_bootstrap.py    "$B/Main/Main.feu" "$B/t1.feu"
python3 tools/feu/highlight_format.py     "$B/t1.feu"        "$B/t2.feu"
python3 tools/feu/add_stage_placements.py "$B/t2.feu"        "$B/t3.feu" --avatar-only
python3 tools/feu/show_ps3_avatar.py      "$B/t3.feu"        "$B/t4.feu"
python3 tools/feu/add_uplay_logo.py       "$B/t4.feu"        "$B/Main/Main.feu" \
        --png runtime/assets/uplay/logo/uplay_logo.png
rm "$B"/t?.feu

cp runtime/assets/uplay/splash/uplay-splash.png "$B/Main/Bitmaps/old_gen_redirect.png"
cp runtime/assets/uplay/logo/uplay_logo.png     "$B/Main/Bitmaps/uplay_logo.png"
sed -i 's/platforms="pc,xbox360"/platforms="pc,xbox360,ps3"/' "$B/Main/config.xml"

go run ./cmd/tools/gearbig pack "$B" runtime/assets/uplay/content/Packages/1.0.1/Main.pkz.cpf
rm -rf "$B"
```

`Main.pkg` gains a `<File Size="10096">Main\Bitmaps/uplay_logo.png</File>` line beside the other
bitmaps, and `Main.feu` becomes **712343**, `<BigFile Size=…>` **2063024**.

| file | bytes | sha1 |
|---|---:|---|
| `Main/Main.feu` | 712,343 | `56fc07583835f15de042cd0263521b216c605354` |
| `Packages/1.0.1/Main.pkz.cpf` | 2,063,024 | `c83ce220a1c7f6833f113bf989cc4a73641b61f2` |
| `Packages/1.0.1/Main.pkg` | 6,783 | `3da5861024ea6e2c91fb70b35e79d72ecab9eb7e` |

### Adding a file to the archive

Safe now, and worth knowing why it was not. The region after the BigFile index is the archive's **name
table** — `count` CRC-32s of the entry names, ascending, then `count` bytes — and the index is sorted
by that hash so a lookup is a binary search. `gearbig` used to copy it through as opaque padding,
which is correct for every edit that does not change the entry count and silently destructive for one
that does: the reader takes `count` hashes out of a shorter array and every name past the insertion
resolves to the **wrong entry**, with no error, because the wrong entry is a real file.

The visible symptom was glyphs disappearing across the whole interface: `UplayFonts/Arial_2.png`
resolved to a grey rectangle, so every glyph on that atlas page drew as a solid block. `gearbig` now
rebuilds the table, and `gearbig verify` fails if a hash does not match its name or the order breaks.
**Run `gearbig verify` after any build that adds or removes an entry** — the round-trip and
`named N of N` checks both pass on a corrupted archive.

## Edit 8 — the button-prompt bar, `add_bottom_bar.py`

**Optional**, and like edit 7 it restores something Ubisoft shipped.

**Symptom.** No Exit / Back / Search / Select prompts along the bottom of any screen.

**Cause.** The same removal again: `mapInjections` maps `_contextView.bottomNavigationView` into
`bottomNavigationContainer` and `BottomNavigationManager` consumes it, but the sprite is neither on
the stage nor exported under any character.

**Unlike the logo, no art has to be authored** — everything the bar is made of survived:

- `BottomNavigationBtn` is character **18**, still exported, and already contains what the button
  class writes into: `bck_holder` at (0, 0) for the icon and `label` at (33, 2) for the text.
- The Search glyph is `iconLeftButtonPS3Xbox`, character **596**, attached at runtime from inside the
  SWF.
- Exit, Back and Select load `../PS3/triangle.png`, `circle.png` and `X.png` through
  `FlashImageLoader`. Those resolve relative to the SWF, so they belong at `PS3/` beside `Main/`.
  They are **not** in the downloaded package — consistent with the whole bar having been stripped
  together — and come off the disc, `UPlayBrowserMedia.ubf` entries `media/PS3/*.png`.

**Edit.** One `DefineSprite` (character 907) holding four instances of character 18 named `exit`,
`back`, `search` and `select`, placed at depth 12 — above `pagePanel`, so the prompts stay visible
over a page, which is what the captures show.

### Only one of the four positions is ours

`BottomNavigationManager.updatePosition` lays out three of them itself:

```
SELECT.x = SELECT_POSX - (SELECT.width - BTN_WIDTH)     # 450 and 89 in this build
BACK.x   = EXIT.width + EXIT.x + 30
SEARCH.x = BACK.x + BACK.width + 30
```

So **only `exit` needs a coordinate.** With Exit at 124 — measured from the retail capture — Back and
Search chain onto the retail 227 and 343 by themselves. This was got wrong twice by searching only the
manager's constructor, where no positioning appears; the layout lives in a separate method.

Select is the exception, pinned to `SELECT_POSX`, which this build sets to **450** and the retail
overlay set near **1095**: the bar was re-laid out somewhere between the two builds. The constant is a
4-byte integer inside a `Push`, so `--select-posx` rewrites it in place with no change in length:

```
96 09 00 04 01 08 44 07 [c2 01 00 00] 4f      SELECT_POSX = 450
```

It defaults to **1085** rather than 1095 because the manager subtracts the button's width overshoot,
and the rendered x trails the constant by about ten. That margin came off a scaled screenshot, so treat
it as tunable.

### A control worth knowing about

The Search glyph lives inside the SWF while the other three are external files. If Search draws and
the others do not, the `PS3/` path is wrong rather than the container — the failure separates itself.

### Just this edit, on top of edits 1–7

```sh
python3 tools/feu/add_bottom_bar.py "$B/t5.feu" "$B/Main/Main.feu"

mkdir -p "$B/PS3"
cp runtime/assets/uplay/ps3buttons/*.png "$B/PS3/"
```

`Main.pkg` gains three `<File>` lines for the PS3 glyphs, at the **end** of the list: added entries are
appended to the data region, and the manifest is in layout order.

| file | bytes | sha1 |
|---|---:|---|
| `Main/Main.feu` | 712,462 | `0abd8df84f7714d98da5e14e160aef4b90159aae` |
| `Packages/1.0.1/Main.pkz.cpf` | 2,064,140 | `64af7d6ced19e70001e86c4f960987f5c6d1eb75` |
| `Packages/1.0.1/Main.pkg` | 6,918 | `86ca1c3b02fbb81dba9efe7179f78e1e0a6984e3` |

This is the full build, so these are the same numbers as [Identities](#identities).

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

Three entries changed and four added, out of 125, which is the whole of it:

```sh
go run ./cmd/tools/gearbig extract runtime/assets/uplay/package-original/Main.pkz.cpf a
go run ./cmd/tools/gearbig extract runtime/assets/uplay/content/Packages/1.0.1/Main.pkz.cpf b
diff -rq --exclude=gearbig-index.json a b
```

```
Files a/FileList.txt                 and b/…         differ     <- the four added names
Files a/Main/Bitmaps/old_gen_redirect.png and b/…    differ     <- edit 3
Files a/Main/Main.feu                and b/…         differ     <- edits 1, 2, 4, 6, 7 and 8
Files a/Main/config.xml              and b/…         differ     <- edit 5
Only in b/Main/Bitmaps: uplay_logo.png                          <- edit 7
Only in b: PS3                                                  <- edit 8, three glyphs
```

`FileList.txt` differs because it is itself an entry, holding one name per entry in layout order, so
adding a file rewrites it. Nothing is removed, and every other entry is byte-identical. That diff is
the cheapest way to check a rebuild has not picked up anything it should not -- it catches a stray
file in the build directory, which `pack` will happily include now that it no longer ignores them.

## Checking a rebuild

```sh
go run ./cmd/tools/gearbig verify runtime/assets/uplay/content/Packages/1.0.1/Main.pkz.cpf   # named 125 of 125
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
cp -p runtime/assets/uplay/package-original/Main.pkz.cpf  "$B/package-original/"
cp -p runtime/assets/uplay/package-original/Main.pkg      "$B/package-original/"
cp -p runtime/assets/uplay/content/Packages/1.0.1/Main.pkz.cpf "$B/served-Packages-1.0.1/"
cp -p runtime/assets/uplay/content/Packages/1.0.1/Main.pkg     "$B/served-Packages-1.0.1/"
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
