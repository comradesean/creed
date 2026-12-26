# Garbled text in the Uplay overlay under RPCS3

**Open:** report this to RPCS3. Put off on 2026-12-25, nothing has been sent.

## Workaround

In the game's custom configuration in RPCS3, turn on both, then start the game anew:

- GPU tab: **Write Color Buffers**
- Debug tab: **Force CPU Blit Emulation**

One of them alone is not enough. RPCS3 warns that the second can cost much speed. When RPCS3 is mended, turn both off again.

## What was shown

Tests on 2026-12-25 with the real game, version 1.0 (BLUS30537):

| RPCS3 0.0.44-20783, OpenGL, GeForce RTX 5090 | Text in the overlay |
|---|---|
| Both settings off, also with Strict Rendering Mode | Most letters are noise. The right ones, `p`, `y`, `d` and the digits, are all on the font sheet `Arial_4.png` |
| Both on | Clean |
| Only one of them on | Not enough |

So the fault is in how RPCS3 copies images on the graphics card. The overlay's package is not the cause: its font sheets are the same as Ubisoft's.

## What is only suspected

- The text was clean with builds of August 2026, 0.0.42-19734 to 0.0.42-19838, as far as we remember. This was not tested again: RPCN refuses builds from before 2026-10-20, when its protocol went from 32 to 34.
- The fault may have come with <https://github.com/RPCS3/rpcs3/pull/19013>, "rsx: Rework blit engine texture cache operations", merged on 2026-08-28. That change broke the graphics of other games.

## For the report

RPCS3 will want its log file. Take out online names and addresses first.
