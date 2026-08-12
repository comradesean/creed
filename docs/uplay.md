# Uplay

Uplay is two surfaces, on two transports, sharing one set of facts.

| Surface | Transport | Who calls it | What it is for |
|---------|-----------|--------------|----------------|
| `UplayWin.GetRewards` | RMC `0x78`, secure port | the game, at every boot | learning what the player owns |
| Profile services REST | HTTP, port 80 | `UPlayBrowser.ppu.self` | browsing, earning and buying |

Neither needs a host or a port of its own. The REST calls arrive on the same listener as the online
config bootstrap, because the URLs we advertise for them carry no port.

A purchase is never handed back to the game in band. The overlay buys over HTTP and the game
re-reads ownership over RMC the next time it starts, so both must read the same tables. That is why
`UplayWin.Lookup` and the REST handlers both go through `internal/store`.

## How the overlay finds us

The game spawns the browser with `-rvkey=HgBfd54p`, `-gameid=`, `-gamecode=`, `-actionscompleted=`
and `-mediapath=`, and the browser returns control by re-spawning the game with
`/launchedfromotherexec`.

The browser reads its endpoints from the same online config response the game does, building each
setting name by concatenating the `uplay_` prefix with the bare key. It takes
`uplay_WebServiceBaseUrl`, appends `XML/`, and resolves its URI templates against the result:

```
/UplayServices/UplayFacade/ProfileServicesFacadeRESTXML.svc/REST/XML/
```

### What of that URL is actually recovered

Very little, and it is worth being exact, because a path this server invented cannot afterwards be
cited as evidence about the retail service.

| Part | Status |
|---|---|
| the URI templates, e.g. `{userId}/Rewards/{cultureName}/?pCode=…` | **recovered** — verbatim from the media file |
| the `XML/` suffix, and the `RESTXML` token | **recovered** as tokens in the media |
| `ProfileServicesFacade` | **recovered**, but only inside the DataContract namespace `…/2004/07/Ubisoft.OBD.ProfileServicesFacade.DataContracts` — never as a path segment |
| `Main.pkg` | **recovered** — the client appended it to whatever package base it was given |
| `/u/Uplay/Packages/1.0.1/`, `/u/Uplay/` | **the retail paths** — in no binary, but confirmed by fetching them from the live CDN |
| `/UplayServices/UplayFacade/ProfileServicesFacadeRESTXML.svc/REST/` | **the retail path**, recorded in preservation projects for this title; the host is dead so it cannot be fetched back |
| the hosts | **ours.** Retail was `static8.cdn.ubi.com` for content and `wsuplay.ubi.com` for the web service |

The retail values for this title were:

```
uplay_PackageBaseUrl          http://static8.cdn.ubi.com/u/Uplay/Packages/1.0.1/
uplay_DynContentBaseUrl       http://static8.cdn.ubi.com/u/Uplay/
uplay_DynContentSecureBaseUrl http://static8.cdn.ubi.com/
uplay_WebServiceBaseUrl       http://wsuplay.ubi.com/UplayServices/UplayFacade/ProfileServicesFacadeRESTXML.svc/REST/
uplay_DownloadServiceUrl      http://wsuplay.ubi.com/UplayServices/UplayFacade/DownloadServicesRESTXML.svc/REST/XML/?url=
```

The content host answers today; `wsuplay.ubi.com` resolves but 404s every service path, and
`onlineconfigservice.ubi.com` resolves without accepting a connection at all. So the web service is
ours to reimplement and the content is ours to mirror, which is the split this server implements.

ACB's own configuration named `Packages/1.0.3-RC-Shop/` rather than `1.0.1/`; the two `Main.pkg`
files are byte-identical, so it makes no difference. It carried no `uplay_LinkappBaseUrl` at all --
this server sends one, which is harmless, and every `linkapp` path on the CDN is now 404 regardless.
Confidence **high** on the content values, which were fetched; **medium-high** on the web service
values, which are transcribed in preservation projects rather than captured, though they agree
across independent sources and match the paths this repo already used.

The shape is at least corroborated externally: documented Uplay endpoints take the form
`https://wspuplay-ext.ubi.com/UplayServices/WinServices/GameClientServices.svc/REST/JSON/…`, which
is the same skeleton with `JSON` where this one has `XML`, and confirms that the format belongs
after `/REST/` rather than in the `.svc` name. Confidence **medium** that the retail path resembled
what is served here, **low** on any particular segment of it.

`1.0.1` matches the overlay's own build strings
(`uplay-browser/release/1.0.1-release-candidate`), which is presumably why the package was versioned
that way.

None of this costs anything at runtime: the client uses whatever the config gives it, and the only
requirement is that the config and the mounted routes agree.

## The overlay's user interface

The store front end is **not on the disc**. `UPlayBrowserMedia.ubf` carries only a bootstrap shell --
`Splash`, `StartLoadingPage`, `connecting` and `UplayLinkApp` -- along with everything shared: the
shaders, the `UplayFonts` atlases, the PS3 button glyphs, `WaveBank.bnk`, the splash Bink, and
`resource/uPlayBrowserLng_*.xml`, the complete string table in 17 languages. The overlay's compiled
default `StartupPackage` is `Main` and `StartupFeuPage` is `Main/Main.feu`, neither of which is
present.

It downloads them. The chain is:

1. `GET <uplay_PackageBaseUrl>Main.pkg` -- an XML manifest, ~6.7 KB. It names one `<BigFile>` and
   lists its 122 entries with sizes.
2. `GET <uplay_PackageBaseUrl>Main.pkz.cpf` -- 2,092,945 bytes, a raw zlib stream (`78 9c`).
3. Inflate to 2,783,601 bytes, which begins `[ GEAR BigFile ]`: the same container as the disc's
   `.ubf`. Inside are `Main/Main.feu` (710,244 bytes), `Main/config.xml`, `Main/UIDev.txt`, five
   font atlases and about 110 bitmaps -- the carousel, the reward detail and confirmation panels,
   video player chrome, combo boxes.

It is the console build: it carries `../PS3/X.png` and `../Xbox/A.png` glyph references side by side.

`internal/uplay` serves this from a local mirror under `assets/uplay/content/`, fetching anything
absent from the upstream host once and caching it. The mirror is what matters -- the CDN is a
convenience for the first run, not a dependency to design around.

Per-game artwork lives under `Games/<CODE>/` on the same host and is reached through
`uplay_DynContentBaseUrl`, so it flows through the same mirror. For this title the game code is
`ACB`, and all of it is still live: five `caroussel/` panels (`Help`, `Win`, `Uplay`, `Shop`,
`Share`), `gameImg/boxArt_mobile.jpg`, and `rewards/reward1.jpg` through `reward7.jpg`.

### What `Main/config.xml` says

The package carries its own configuration, and it corroborates the shape of everything above. Its
`<config>` block is a list of empty elements the browser fills in at runtime:

```
titleID  platform  gameLanguage  loginToken  webServiceBaseUrl
valGameCode  dynContentBaseUrl  systemUserName  userPassword
```

So `webServiceBaseUrl` and `dynContentBaseUrl` are handed to the Flash layer directly, which is why
the ActionScript resolves its URI templates against a variable rather than a literal.

Its `<carousel>` defines the front page, and the middle panel is the one this server answers:

| Item | URL | Value shown |
|---|---|---|
| `Menu_Actions` | `/{CURRENT_GAME}/actions` | `{accomplished_actions}` |
| `Menu_Rewards` | `/{CURRENT_GAME}/rewards` | `{bought_rewards}` |
| `Menu_Units` | `/units` | `{account_balance}` |

Those three are exactly the counts served by the actions, rewards and balance calls. The other
panels -- `/help`, `/shop`, `/share`, `/profile`, `/account` -- are Uplay-wide rather than
title-specific, and nothing here implements them yet.

Image sources are written `Games/{GAME}/caroussel/HelpPanel.jpg`, confirming that `{GAME}` is
substituted with the game code and the result resolved against the dynamic content base.

Not everything survived: every `Packages/linkapp/*` path returns 404, so the CDN copy of the
account-linking package is gone. The disc has its own `UplayLinkApp`, which is why that matters
less than it might.

`UPlayBrowser.ppu.elf` also carries its own standalone defaults — `RVKey_ps3 = 9umA5teT`,
`RVServiceId = UP0001-BLUS30178_00`, and `gconnect.ubi.com` as an LSP host with a `ByPassLSPServer`
switch. None of them is used when the browser is launched from the game, which passes our access key
instead. Confidence **high** on the parameters, **medium** on the standalone path being unreachable
here — nothing was observed taking it, but nothing rules it out either.

## Authentication

There is none on this surface. The requests carry no ticket, token or signature; the identity is the
`{userId}` segment. The only `Authorization` strings anywhere in `UPlayBrowser.ppu.elf` belong to
libcurl's HTTP client, not to any Uplay call.

This is an argument from absence, so it is **inferred**, confidence **medium-high**. It is also
consistent with the design: the overlay runs on the same console as a game that has already
authenticated over Rendez-Vous, so there is no second credential for it to present.

What arrives in `{userId}` has **not** been confirmed against live traffic. The server accepts the
account GUID that `UbiAccountManagement.GetAccount` hands out — `%08x-0000-4000-8000-%012x` of the
principal ID, so the principal is recoverable from the first field — and a bare decimal principal as
well. Anything else is refused and logged, because guessing at an unrecognised identity would serve
one player's rewards to another.

## URI templates

35 templates, recovered from `UPlayBrowserMedia.ubf`. That file is a `[ GEAR BigFile ]` holding the
overlay's ActionScript; the templates sit in one constant pool with the function names
(`FN_GetRewards`, `FN_BuyReward`, …) in a parallel pool, which is what pairs them.

All are relative to the prefix above. Every `?` parameter list is optional as far as this server is
concerned — the handlers read what they need and ignore the rest.

### Identity and profile

| Function | Template | Method |
|----------|----------|--------|
| `GetUser` | `{userId}/` | GET |
| `GetUserProfile` | `{userId}/Profile` | GET |
| `GetUserProfileFields` | `ProfileFields` | GET |
| `EditUserProfile` | `{userId}/Profile/` | POST |
| `UpdateUser` | `{userId}/UserInfos` | POST |

### Virtual currency

| Function | Template | Method |
|----------|----------|--------|
| `GetVirtualCurrencyAccounts` | `{userId}/Accounts/` | GET |
| `GetVirtualCurrencyUserBalance` | `{userId}/Accounts/Balance/` | GET |
| `GetVirtualCurrencyAccountBalance` | `{userId}/Accounts/Balance/{accountType}/` | GET |
| `GetVirtualCurrencyAccountId` | `{userId}/Accounts/Id/{accountType}/` | GET |

### Platforms and games

| Function | Template | Method |
|----------|----------|--------|
| `GetPlatforms1` | `{userId}/Platforms/{cultureName}/` | GET |
| `GetPlatforms2` | `Platforms/{cultureName}/` | GET |
| `GetGames1` | `{userId}/Games/{cultureName}/?pCode={platformCode}` | GET |
| `GetGames2` | `Games/{cultureName}/?pCode={platformCode}` | GET |

### Actions

The overlay calls them achievements on the wire and actions in its interface.

| Function | Template | Method |
|----------|----------|--------|
| `SetAchievementCompleted` | `{userId}/Actions/{platformCode}/{cultureName}` | POST |
| `GetAchievements` | `{userId}/Actions/{cultureName}/?pCode=&gCode=&sort=&max=&start=` | GET |
| `GetAchievementsCompleted` | `{userId}/Actions/Completed/{cultureName}/?…` | GET |
| `GetAllAchievements` | `{userId}/Actions/All/{cultureName}/?…` | GET |
| `GetAchievementsForAllGames` | `Actions/{cultureName}/?…` | GET |
| `GetAchievementsCount` | `{userId}/Actions/Count/?pCode=&gCode=` | GET |
| `GetAchievementsCompletedCount` | `{userId}/Actions/Completed/Count/?…` | GET |
| `GetAllAchievementsCount` | `{userId}/Actions/All/Count/?…` | GET |
| `GetAchievementsForAllGamesCount` | `Actions/Count/?…` | GET |

### Rewards

| Function | Template | Method |
|----------|----------|--------|
| `BuyReward` | `{userId}/Rewards/{platformCode}` | POST |
| `GetRewards` | `{userId}/Rewards/{cultureName}/?pCode=&gCode=&sort=&max=&start=` | GET |
| `GetRewardsPurchased` | `{userId}/Rewards/Purchased/{cultureName}/?…` | GET |
| `GetAllRewards` | `{userId}/Rewards/All/{cultureName}/?…` | GET |
| `GetRewardsForAllGames` | `Rewards/{cultureName}/?…` | GET |
| `GetRewardsCount` | `{userId}/Rewards/Count/?pCode=&gCode=` | GET |
| `GetRewardsPurchasedCount` | `{userId}/Rewards/Purchased/Count/?…` | GET |
| `GetAllRewardsCount` | `{userId}/Rewards/All/Count/?…` | GET |
| `GetRewardsForAllGamesCount` | `Rewards/Count/?…` | GET |

### Everything else

| Function | Template | Method |
|----------|----------|--------|
| `GetUserHistory` | `{userId}/History/{cultureName}/?…` | GET |
| `WelcomeUser` | `{userId}/WelcomeUser/{cultureName}/?pCode=&gCode=` | GET |
| `GetSecureUrl` | `GetSecureURL/?url={url}` | GET |

### Why these are not `ServeMux` patterns

Most templates begin with the user identifier and some begin with a literal instead. `ServeMux`
sees `{userId}/Accounts/` and `Platforms/{cultureName}/` as overlapping with neither more specific,
and panics at registration. `internal/uplay` therefore takes the whole prefix on one route and
matches the path by hand.

## Responses

WCF DataContract XML. Complex types carry

```
http://schemas.datacontract.org/2004/07/Ubisoft.OBD.ProfileServicesFacade.DataContracts
```

and bare scalars — the counts and the balance — carry
`http://schemas.microsoft.com/2003/10/Serialization/` with the element named for the type (`int`,
`decimal`, `string`). POST parameters are wrapped in `http://tempuri.org/`.

### What the client reads

From `RewardsDelegate.doGetRewardsParse`, iterating `Reward` elements:

| Element | Becomes | Notes |
|---------|---------|-------|
| *(identity)* | `id` | element name unresolved; see below |
| `Description` | `summary` | |
| `GameCode` | `gameId` | |
| `RewardTypeName` | `rewardTypeName` | groups the store's tabs |
| *(price)* | `tokenCost` | element name unresolved |
| `Platforms` → `RewardPlatformDataContract` → `PlatformCode`, `Purchased` | `platform` | |
| `ImagesLocalized` → `ImageLocalized` → `background` | `imageUrl` | |
| `DownloadSpecifications` → `RewardDownloadSpecification` → `Localisation` | `purchaseUrl` | |

From `ActionsDelegate.doGetAchievementsParse`, iterating `Achievement` elements: `Description`,
`GameCode`, `SpecificKey`, `Platforms` → `AchievementPlatform` → `PlatformCode`, `Completed`, and
`ImagesLocalized` → `ImageLocalized` in three flavours (`background`, `thumbnail`,
`thumbnailWebsite`, plus a `detailUrl`).

From `UsersDelegate.doUserParse`: `BirthDate`, `CountryCode`, `FirstName`, `LastName`, `Gender`,
`IsUplayUser`, `UserName`, `OptInUbisoft`, `OptInThirdParty`, and `Profile` → `Avatar`, `Timezone`.

`IsUplayUser` has to be true. It is what separates a player with a Uplay account from one who has
only played offline, and the latter is sent to an enrolment flow that has nowhere to go here.

### Two unresolved element names

A reward's identity and its price are read through string constants that the ActionScript's
bytecode shares with an earlier use, so unlike every other name above they did not survive
extraction. The server currently sends both plausible spellings of each — `Code` and `Id`, `Value`
and `TokenCost` — which costs a few bytes and means the first live run works either way.

**This is the one place the implementation is deliberately over-broad.** A capture of the overlay
will say which is read; the other should then be deleted. Confidence **low** on the names,
**high** that one of each pair is right, since the RMC contract for the same data uses `Code` and
`Value` in those positions.

### What we do not send

`ImagesLocalized` and `DownloadSpecifications` go out empty. There is no art server here and nothing
to download — the game unlocks its own content from the reward code — so a fabricated URL would only
become a request we then have to refuse. The tile renders without art.

## What a reward unlocks

The game takes **three** fields off `UplayWin.GetRewards` and no others: the platform code, the
purchased flag beside it, and the reward's own code. See `field-semantics.md` for the addresses.

The accumulated codes are matched against `ACBREWARD02` through `ACBREWARD06`, each setting one
single-player unlock flag. Those five strings are compiled in and are not ours to rename. Which
named content each flag corresponds to was **not** identified — confidence **medium** on the
mechanism, **low** on any mapping to content names.

`assets/uplay/catalog.json` maps them to names, descriptions and prices. Those come from the PC
reference server's seed data and are **inferred**, not recovered. Prices especially: the retail
service priced rewards server side and nothing in the client carries a price, so they are a decision
rather than a finding.

The actions in that file are our own invention. No list of ACB Uplay actions was recovered from any
binary. They exist so that units can be earned rather than only granted.

## Storage

Three tables in the player database, all keyed on the principal:

- `uplay_wallet` — the unit balance.
- `uplay_rewards` — ownership, per platform, because the reward contract is per platform.
- `uplay_actions` — which actions have been completed, which is what stops one paying out twice.

`PurchaseUplayReward` debits and grants in one transaction, so a failed insert cannot spend units,
and buying something already owned succeeds without charging again — the overlay re-sends a purchase
it did not see acknowledged.

Everything written here hangs off an account row, so a purchase for a principal that has never
logged in is refused with a logged warning rather than failing on a foreign key. It should not
happen; if it does, the identifier in the path is not the one we think it is.

## Facebook

Not this. Facebook is RMC `0x79` (`ACBProxyGameProfile`) and is documented in `findings-log.md`. The
console never contacts Facebook, and no handler exists yet.
