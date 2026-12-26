# Reward text in languages other than English

The catalog in `runtime/assets/uplay/catalog.json` holds one name and one description per reward, in English,
and the server sends them (`menu` in `src/acb/web/documents.py`) to every console regardless of what language it asked for. A French
player gets a French interface wrapped around an English store.

This is a gap on **our** side, not a limit of the client, and that distinction is the reason this note
exists rather than a shrug in a comment.

## Why it is ours

The overlay has no key-based path for reward text. It assigns `Name` and `Description` straight from
the bootstrap document to a text field — read at the opcode level, the assignment carries no call at
all. There is no `LocalizedName`, no per-culture container, nothing to look a translation up with.
See `docs/uplay.md`, "Reward text has no localised form, and cannot have one".

So the retail service must have held the translations itself and returned different text for a
different culture. It had the culture: the bootstrap URL is
`XML/UplayUserId/{platform}/{gameCode}/{cultureName}/`, and the server gets that segment with every
request. **The mechanism is entirely on the server, which means it is entirely ours to build.**

## What is actually blocking it

Not the code. The code is a few hours: make the catalog's `name` and `description` either a string or
a map keyed by culture, fall back to the English one on a miss, and pick with the culture from
the address of the request.

**The blocker is that we do not have the translations**, and the obvious places do not have them
either:

- The 17 `uPlayBrowserLng_*.xml` files on the disc carry an identical 75-key set in every language
  and mention no reward in any of them.
- Our mirrored `UPlay10/Localized/en-us.xml` has 564 entries, including a key for every one of the
  nine avatar names, and not one reward name. Ubisoft had a per-language table in hand and did not
  put rewards in it, which is exactly what you would expect if the store's text lived in the store's
  own database.

Inventing translations would be worse than serving English: it would look recovered and would not be.
The English text we do serve is transcribed from video of the real store, and anything sitting beside
it should be held to the same standard.

## Where the translations might still be

In rough order of cost:

1. **Video of the retail store in another language.** This is how the English text was recovered, and
   it is the only method so far that produced anything provably right.
2. ~~**The CDN.**~~ **Tried, and answered.** All sixteen siblings of `en-us.xml` are still served from
   `http://static8.cdn.ubi.com/u/Uplay/UPlay10/Localized/` — `da-dk`, `de-de`, `en-au`, `en-ca`,
   `en-gb`, `es-es`, `fr-ca`, `fr-fr`, `it-it`, `nl-nl`, `no-no`, `pl-pl`, `pt-br`, `pt-pt`, `ru-ru`,
   `se-se`. **None of them contains a reward name.**

   So the whole localisation surface survived, and it confirms the finding rather than softening it:
   Ubisoft's per-language tables are complete, still online, and still have nothing to say about
   rewards. Mirroring them would localise the chrome for sixteen more languages and leave every
   reward name English. That is worth doing on its own -- it is a download -- but it is not this.
3. A surviving Uplay database dump or a PC reference server with a populated reward table. Not known
   to exist.

## Two things to get right when it is built

**Culture and language are different variables here.** The string table is fetched as
`UPlay10/Localized/{gameLanguage}.xml` while the catalogue is requested with `{cultureName}` — the
client builds culture as the game language's prefix plus the console's country. So the two halves of
the interface are selected by two different values, and a catalog keyed on the wrong one will look
correct in `en-US` and diverge everywhere else.

**We only mirror `en-us.xml`.** Until other language tables are in the mirror, a non-English console
gets English chrome anyway, so localised reward text alone would not produce a localised store. Both
halves have to land for either to be worth having.
