# Video in the overlay: the animated splash, and the reward previews

Two things share one mechanism. One is cosmetic and expensive; the other is cheap and might already
work. They are written together because whoever picks up either will want what was learned about the
other.

## What the splash is now

`runtime/assets/uplay/splash/uplay-splash.png` — cut out of the disc's own loading page, `splashImg.png`, and
swapped into the package in place of the Ubisoft Club redirect screen
([edit 3](../../docs/uplay-package.md#edit-3--the-splash)). It is the picture the animation resolves into, so a
player sees the right one; it simply does not move. (The last frame of the video was tried first, and was the wrong
picture.)

The video itself is `media/Movies/bink_uplaysplash.bik` inside `UPlayBrowserMedia.ubf` on the disc:
2,715,456 bytes, 4.17 seconds, 1280x720, `binkvideo` + `binkaudio_dct`. ffmpeg decodes it.

## Why the animated version was not done

Not because it is impossible. Because it is a different **class** of edit from everything else here.

The splash is a movieclip placed on `Main.feu`'s own stage at authoring time: `ConfigureSplashPage`
passes `contextView.Splash`, and `SplashPage.show()`/`hide()` only toggle `_mcLoadingPage._visible`.
The picture inside it is reached through a tag-254 external-bitmap entry, which is exactly why
replacing the file worked with no bytecode change at all.

Video does not work that way. The host renders Bink into a **named texture** bound to a movieclip
**linkage**, and the SWF asks for it by name:

```
_CONTAINER_LINKAGE = [{linkage: "VideoImageContainer_0", texture: "bink_extern_610_410_0"}, …]
SendToBrowser.loadExternalVideo("bink_extern_610_410")
```

Those linkages exist only on the video-player pages. Putting one on the splash means **defining and
placing a new sprite** inside the `Splash` clip and splicing a `loadExternalVideo`/`playVideo` call
into `SplashPage.init`. Every patch this project has landed so far appends AVM1 to a function that
already exists, edits a ConstantPool string, or replaces a file's bytes. Authoring display-list
content is a step beyond that, and the thing it would risk breaking -- a splash that currently draws
and, more importantly, *hides* -- is the one screen standing between the player and the carousel.

The payoff is four seconds of animation on a screen that flashes past. That is the trade, and it is
why this is a note rather than a commit.

**If it is ever attempted**, the order that keeps it debuggable is: get the video playing somewhere
that already has a container (a reward detail page) before touching the splash, so that a failure is
attributable to the placement rather than to the video path.

## The cheap half: reward preview videos

**This may need no patching at all.** Videos are fetched **over HTTP from the content base**, not read
from the disc. The console has already asked us for them, and the requests are in the logs:

```
Games/ACB/rewards/reward1.bik … reward6.bik
```

So the page requests them and the host plays them. **The mirror on the owner's PC has them** (it is not in git):
`runtime/assets/uplay/content/Games/ACB/rewards/` holds `reward1.bik` through `reward7.bik`, each
opening with the genuine `BIKi` magic, sitting beside the artwork the page already gets. They were
never on the disc -- the disc's only Bink is the splash. The candidate source was the CDN base that
still serves the localisation tables:

```
http://static8.cdn.ubi.com/u/Uplay/Games/ACB/rewards/reward1.bik
```

What is not recorded here is a console session confirming the overlay actually plays them; the files
being servable is necessary, not proof. Until a reward detail page is seen playing its video, treat
this half as staged rather than done.

Note the console asked for `reward1.bik` through `reward6.bik` while we were serving artwork named
`reward1.jpg`..`reward7.jpg`, so the video names track the image names. If the mapping between reward
codes and those numbered files ever turns out to be wrong, it is wrong for both.
