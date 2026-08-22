# `.feu` decompiler

`as2.py` turns a Ubisoft "Fire" `.feu` container into readable ActionScript.

**`.feu` is an uncompressed SWF.** An earlier version of this file said it was not one, on the
grounds that no `FWS`/`CWS`/`ZWS` signature appears in it. The signature is `UEF` -- Ubisoft
replaced those three bytes and changed nothing else. Everything from byte 3 on is stock SWF:

```
0x00  'U','E','F'   signature        0x08  RECT   stage size, bit-packed
0x03  u8            SWF version 8    0x11  u16    frame rate, 8.8 fixed
0x04  u32 LE        FileLength, and it is the exact file size
0x13  u16           frame count      0x15  linear tag stream, u16 (code<<6)|len,
                                           len 0x3F escaping to a u32
```

Two tag codes are Ubisoft's own, and neither holds an offset: **254** is an external bitmap
(`u16 id, u16 width, u16 height, cstring filename`) and **253** an external font
(`u16 id, cstring filename`). There is **no offset table and no checksum anywhere in the
format**, so a tag can be grown by fixing only the lengths that span it.

The AVM1 (AS2) action streams are stored verbatim, each beginning with a `ConstantPool` (0x88)
action. `as2.py` scans for those streams and disassembles them, simulating the stack so the
output reads as expressions rather than opcodes.

    python3 tools/feu/as2.py path/to/Main.feu > Main.feu.as

Extract the `.feu` first with `cmd/tools/gearbig`, which handles the zlib-wrapped GEAR BigFile the
overlay's packages come in.

## What to distrust in the output

Control flow is **not** reconstructed. The output is linear with `goto +N // -> ADDR`
annotations, so a conditional reads as a jump and it is easy to take a branch the wrong way
round. Two claims in this project turned out to read the opposite of the naive text. Check
anything behavioural against the raw opcodes before believing it.

One opcode is Fire-specific: **`0x2D`**, a `CallFunction` where the pushed count is `nargs+1`
and the callee name sits *below* the count. It was worked out from five call sites whose
parameter lists are declared in the same function header, and it is the only non-standard
opcode in the files seen so far.

`getTime` (0x34) is zero-operand and the stack model mishandles it, so functions that
timestamp their output render imperfectly.

## History

The first version silently dropped the operand of `GoToLabel` (0x8C), rendering every frame
jump as an empty comment. `UplayLinkApp.feu` expresses its entire page structure as
`gotoAndPlay(<label>)`, so its page graph was invisible and hours went into searching a
decompilation that could not answer the question. 0x8C, 0x8B, 0x81, 0x9F, 0x07 and 0x06 are
handled now. When a file's structure seems absent rather than merely unclear, suspect the
disassembler before the file.

## `restore_bootstrap.py`

Puts back the 13 `mapEvent` calls the 2024 sunset build deleted from
`UplayContext.startup()`, which is what leaves the overlay stranded on the Ubisoft Club
redirect screen instead of drawing its carousel.

    python3 tools/feu/restore_bootstrap.py Main.feu Main.restored.feu

It refuses to run unless every landmark in the 710244-byte sunset build is where it was read,
so it cannot quietly corrupt a different build. Growing an action stream means widening four
fields that span the splice -- the `DefineFunction2` codesize, an `If` guard 4811 bytes
upstream, the enclosing `DoInitAction` length, and the SWF `FileLength` -- and the script
prints all four as it goes. The `ConstantPool` is deliberately untouched: names it already
carries are referenced by index and the rest are pushed as inline literals.

Rebuild the package the console downloads with `cmd/tools/gearbig`, which recomputes the BigFile's
absolute-offset index, and correct the `<File Size=…>Main\Main.feu` figure in `Main.pkg` --
the server rewrites `<BigFile Size=…>` for itself but not that one.

## Building the package we serve

The full account of every edit, with the hashes to check a rebuild against, is
[docs/uplay-package.md](../../docs/uplay-package.md). The short version:

`runtime/assets/uplay/content/Packages/1.0.1/` is the sunset package with our edits applied. It is gitignored
(Ubisoft's asset, and re-downloadable), so the pristine copy is kept beside it in
`runtime/assets/uplay/package-original/` and the build is reproducible from that:

```sh
go run ./cmd/tools/gearbig extract runtime/assets/uplay/package-original/Main.pkz.cpf build
python3 tools/feu/restore_bootstrap.py build/Main/Main.feu build/Main/Main.feu.new
mv build/Main/Main.feu.new build/Main/Main.feu
cp runtime/assets/uplay/splash/uplay-splash.png build/Main/Bitmaps/old_gen_redirect.png
go run ./cmd/tools/gearbig pack build runtime/assets/uplay/content/Packages/1.0.1/Main.pkz.cpf
```

Then correct `Main.pkg`: it declares a size for `Main\Main.feu` and for the splash, and a `BigFile`
size for the archive. The server rewrites `<BigFile Size=…>` as it serves, but not the per-file ones.

**The splash.** The sunset build replaced the package's splash bitmap with `old_gen_redirect.png`, the
Ubisoft Club screen with the QR code. The entry keeps that name -- the SWF names it in a tag and the
name is not worth moving -- but the picture in it is the real Uplay splash, taken from the disc:

```sh
python3 -c "from PIL import Image; Image.open('media/StartLoadingPage/Bitmaps/splashImg.png') \
  .convert('RGBA').crop((384,152,1664,872)).save('runtime/assets/uplay/splash/uplay-splash.png')"
```

`splashImg.png` is a 2048x1024 power-of-two texture with the artwork sitting inside it at native
size: the non-black region is **exactly 1280x720 at (384,152)**, so the crop needs no scaling and the
result is 8-bit RGBA, which is what the replaced bitmap was and what `tag254 charID=351` declares.

The first attempt used the last frame of `media/Movies/bink_uplaysplash.bik`, decoded with ffmpeg.
It was the wrong picture for the job even though it was genuine: the disc's own splash page plays
that video before this one is shown, so ending the animation and then re-displaying its final frame
read as a stutter. `splashImg.png` is the finished lockup with the wordmark, which is what the
animation resolves into rather than a still of it. The video is still the right source if an animated
splash is ever attempted -- see `TODO/splash-video/`.

**`highlight_font.py` is gone, and deliberately.** It repointed the hovered row's font from
`ArialUplayMedium`, which nothing registers, to `Arial`, which everything does. It made no difference
on the console, so the missing font was never why a hovered row draws no text. It is in the history
at `61da84a` if the reasoning is ever wanted; it is not in the tree because it is a fix for something
that turned out not to be the problem.
