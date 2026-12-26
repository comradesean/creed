# Uplay

Everything established about the Uplay rewards path, including what turned out to be wrong.

**Which server this describes.** The calls of protocol `0x78`, the catalog and the storage are those of the
Python server: `src/acb/services/rewards.py`, `src/acb/formats/catalog.py` and `src/acb/storage/units.py`. That
was shown with simulated players only; what is said to be live or observed was seen with the Go server. Of the
REST API it answers the menu, the history, the help, `GetSecureURL`, the purchase of a reward and the edits of the
profile, in `src/acb/web/overlay_api.py`. The menu was compared with that of the Go server, and the real overlay
opened with it (version 1.0 in RPCS3, 2026-12-25). Purchases and edits were shown with simulated requests only, and
[live test 4](../research/notes/live-test-4.md) is the guide to try them with the real one. The
overlay's files come from the folder `content` of `server.data`, by `src/acb/web/content.py`; it changes none of them and fetches
nothing. All else about the REST API and the content still describes the Go server, as does everything called
`ACB_...` or `internal/...`.

## State of play

| Piece | Status |
|---|---|
| `UplayWin.GetRewards` (RMC `0x78` m5) | implemented, served from the database |
| `UplayWin` method 7 | solved, and it is the **link app's** call, not the overlay's: only its length is read, and that picks the welcome page's new-account text |
| The overlay package | bootstrap restored, hover fixed, splash recovered — see [uplay-package.md](uplay-package.md) |
| `UplayWin` method 11 | solved: it returns one string, which the overlay sends as the header `Token` with its web requests, see [below](#authentication-on-the-rest-surface). Any well-formed string is accepted |
| Every other arm of `0x78` | reply shapes read; see the table under [The RMC side](#the-rmc-side) |
| Overlay login | already succeeds. Read live: login status 2, gate byte 1 -- the console is signed in |
| Overlay identity over RMC | fixed; `GetAccount` returns a real principal and GUID |
| Package delivery (`Main.pkg`, `Main.pkz.cpf`) | served from a local mirror; the overlay loads and runs |
| Profile services REST | implemented **against the disc-era API**, which the shipped package does not use |
| The login page's buttons | dead only because **we** report the account as already linked; one bool changes it |
| Entitlements | **working.** Privileges unlock DLC in game, Drachen Armor observed |
| Reward grants | **working in game.** granting all six via what is now `tools/grant.py` served `count=6` and the unlocks appeared |

Two things follow from the first and fifth rows together, and the second corrects what was written
here before. The console is signed in and never launches the link app -- but the reason is a byte
**this server chooses**. `GetAccount`'s final bool lands at `RendezVousOnlineServices+0x88`, "a Ubisoft
account is linked", and we have always sent true. It was recorded here that "no reply we could send
would have changed it"; that is wrong. Sending false routes the boot sequencer to the step that
launches the link app, which registers the sign-in commands and shows the real login UI -- and it does
so on a *success* path, so the session stays up. `ACB_UBI_ACCOUNT_LINKED=false` is that byte.

The remaining gap in the overlay is the one in row four -- there are **two generations** of Uplay
client, and this server implements the older one. That is separate from rewards, which reach the game
over RMC and do not need the overlay at all.

## Two surfaces

| Surface | Transport | Who calls it | What it is for |
|---------|-----------|--------------|----------------|
| `UplayWin.GetRewards` | RMC `0x78`, secure port | the game, at every boot | learning what the player owns |
| `UplayWin` method 7 | RMC `0x78` | the link app, once | telling a new registration from a returning sign-in |
| Profile services REST | HTTP, port 80 | `UPlayBrowser.ppu.self` | browsing, earning and buying |

Neither needs a host or port of its own. The REST calls arrive on the same listener as the online
config bootstrap, because the URLs we advertise for them carry no port.

A purchase is never handed back to the game in band. The overlay buys over HTTP and the game re-reads
ownership over RMC the next time it starts, so both must read the same tables. That is why, in the Go
server, `UplayWin.Lookup`, `UplayWin.ActionLookup` and the REST handlers all go through `internal/store`.
Method 9 and the REST `Actions/` templates answer from the same catalog and the same completion
table, so the overlay sees one story whichever way it asks.

In the Go server the RMC row and the REST row are also two separate processes: `UplayWin` runs in
`cmd/acbserver`, Profile services REST runs in `cmd/uplayserver`. They coordinate through nothing but
the shared database file — no in-memory state crosses between them — which is why `internal/store` opens
sqlite in WAL mode rather than the default rollback journal; two processes reading and writing the same
file at once is the ordinary case, not an edge case.

## How the overlay is launched

The game spawns `UPlayBrowser.ppu.self` and returns control by re-spawning itself. Both command
lines are literals in `EBOOT.elf`:

```
-actionscompleted="   -gameid=%s   -rvkey=%s   -mediapath=%s
-app="%s /launchedfromotherexec /userindex:%u"
```

That is the **complete** launch line. Confidence **high** — these are the only such format strings in
the binary. Two consequences:

- No `-usrtoken=`. The game never hands the overlay a login token, so the overlay establishes its own
  identity over Rendez-Vous.
- No `-StartupPackage` / `-StartupFeuPage`. See below.

### The overlay's settings block

At file offset `0x476e10`–`0x4770cc` in `UPlayBrowser.ppu.elf`, laid out as
*command-line switch → setting name → default*:

| Switch | Setting | Default |
|---|---|---|
| `usridx` | `UserIndex` | |
| — | `AppName` | `#GameNameNotSupplied` |
| `usrtoken` | `LoginToken` | |
| `drmKey` | `DRMKey` | `#DRMKeyNotSupplied` |
| — | `StartupPackage` | `Main` |
| — | `StartupFeuPage` | `Main/Main.feu` |
| `mediapath` | `LocalMediaPath` | `#LocalMediaPathNotSupplied`, then `resource/` |
| `nosplash` | `SkipSplashPage` | |
| `bypass` | `ByPassLSPServer` | |
| `rvkey` | `RVKey_ps3` | `9umA5teT` |
| `rvserviceid` | `RVServiceId` | `UP0001-BLUS30178_00` |

**`StartupPackage` and `StartupFeuPage` have no lowercase switch**, unlike every other setting. That
is the evidence for their not being settable from the launch line, which would otherwise be the
cheapest way to point the overlay at a disc-local page. Confidence **medium-high**: it is an argument
from the shape of the string table, and the code that reads them has not been traced — references go
through PPC64 TOC-relative addressing, which two passes of `lis`/`addi` and pointer-table scanning
did not find.

The standalone defaults `RVKey_ps3 = 9umA5teT` and `RVServiceId = UP0001-BLUS30178_00` are unused
when the game launches the overlay, because the game passes `-rvkey=HgBfd54p` — our access key.
`gconnect.ubi.com` appears as an LSP host with a `ByPassLSPServer` switch; nothing was observed using
that path.

## The two client generations

This is the central finding, and it was reached late.

### Disc-era client — `UPlayBrowserMedia.ubf`

Namespace `com.ubisoft.uplay.*`. Contains a complete REST client:

```
service.UPlayServiceBase        g_uriTemplateList, createUriFromTemplate, callGet, callPost
service.delegate.RewardsDelegate   doGetRewardsParse, sendBuyReward, sendGetRewards…
service.delegate.UsersDelegate     doUserParse, sendGetUser, sendUpdateUser…
service.delegate.ActionsDelegate   doGetAchievementsParse, sendSetAchievementCompleted…
service.delegate.GamesDelegate, UserHistoryDelegate
model.RewardObject, ActionObject, UserObject, RewardPlatformsObject…
business.RewardsManager, ActionsManager, LastCallHistoryManager
```

Markers: `FN_GetRewards`, `g_uriTemplateList`, `createUriFromTemplate`, `{userId}`.

**This is the API this server implements**, and the source of the 35 URI templates recorded below.

### Package-era client — `Main.pkz.cpf`

Namespace `uplay.*`. A full rewrite on an MVC framework, 266 classes:

| Group | Count | Examples |
|---|---|---|
| `ui` | 91 | `Carousel`, `RewardDetailPage`, `ActionDetailPage`, `AvatarPanel`, **`ContentUnavailablePage`** |
| `controller` | 43 | `BuyRewardCommand`, `DownloadRewardCommand`, `OpenRewardDetailCommand`, `OpenActionsListCommand` |
| `model` | 32 | `ActionCollection`, `GameCollection`, `IconCollection` |
| `framework` | 29 | `Injector`, `CommandMap`, `EventMap`, `Mediator` |
| `events` | 14 | `BootstrapEvent`, `ServiceEvent`, `NavigationEvent` |
| `service` | 9 | `BootstrapService`, `BuyRewardService`, `HistoryService`, `GetSecureUrlService` |
| `net` | 7 | `HTTPPipe`, `URLRouter`, `URLMap`, `Route`, `FileLoader` |
| `prompts`, `utils`, `device`, `vo`, `fire`, `browser` | 21 | `FatalError`, `Config`, `GamePad`, `SendToBrowser` |

**None of the disc-era markers are present.** The old templating API was replaced wholesale.

The endpoints are not string literals: routing goes through `URLMap` / `Route` / `URLRouter`, so they
are assembled at runtime from Uplay vars and/or config. Recovering them is the open problem.

### Why this matters

The overlay loads the **package-era** client. The REST surface in `internal/uplay` answers the
**disc-era** API. That is why a fully booted overlay makes zero calls to it: it is not that our
answers are wrong, it is that it never asks those questions.

## Package delivery

`StartupPackage` is `Main`, so the overlay requests `<uplay_PackageBaseUrl>Main.pkg`:

1. **`Main.pkg`** — 6,730 bytes, an XML manifest. Names one `<BigFile>` and lists 122 entries with
   sizes. Not a container itself.
   sha1 `067b0a3098706a266f78c054b379c9368b24c2bf`
2. **`Main.pkz.cpf`** — 2,092,945 bytes, a raw zlib stream (`78 9c`).
   sha1 `8414b692172d214638f382cae2429a60e60eef51`
3. Inflates to 2,783,601 bytes beginning `[ GEAR BigFile ]` — the same container as the disc's
   `.ubf`. Holds `Main/Main.feu` (710,244 B), `Main/config.xml` (3,307 B), `Main/UIDev.txt`, five
   `Arial` font atlases and ~110 bitmaps.

It is the console build: `../PS3/X.png` and `../Xbox/A.png` glyph references sit side by side.

`internal/uplay` serves this from `runtime/assets/uplay/content/`, fetching anything absent from upstream
once and caching it. The mirror is the point; the CDN is convenience for the first run.

### `Main/config.xml`

Its `<config>` block is the list of values the browser injects at runtime — which is why the client
resolves service URLs against a variable rather than a literal:

```
titleID  platform  gameLanguage  loginToken  webServiceBaseUrl
valGameCode  dynContentBaseUrl  systemUserName  userPassword
```

Its `<carousel>` defines the front page. The middle panel is the one this server answers:

| Item | URL | Value shown |
|---|---|---|
| `Menu_Actions` | `/{CURRENT_GAME}/actions` | `{accomplished_actions}` |
| `Menu_Rewards` | `/{CURRENT_GAME}/rewards` | `{bought_rewards}` |
| `Menu_Units` | `/units` | `{account_balance}` |

Other panels — `/help`, `/shop`, `/share`, `/profile`, `/account` — are Uplay-wide and unimplemented.
Image sources are `Games/{GAME}/caroussel/*.jpg`, `{GAME}` substituted with the game code and
resolved against the dynamic content base.

### Observed boot sequence

Recovered from the package's command map, and matching the server log exactly:

```
STARTUP
  → RetrieveConfigCommand
  → PreparePromptsCommand → ConfigureSplashPage
  → CONFIGURATION_COMPLETED
  → RetrieveUplayVarsCommand              → UPLAY_VARS_RETRIEVED
  → RetrieveRemoteLocalizationFileCommand   GET /u/Uplay/UPlay10/Localized/en-us.xml   ✓
  → RetrieveIconListCommand                 GET /u/Uplay/Games/Common/iconList.xml     ✓
  → (stops here)
```

Both fetches are in the log, so the overlay read its config, obtained its Uplay vars from the native
host, and got through localisation and icons. Confidence **high** on the chain, **medium** on "stops
immediately after the icon list" — that is inference from the log's last line.

The overlay carries `"We are not running in the browser. Uplay vars will be taken from the config
file."`, so the vars normally come from the native host over the `SendToBrowser` bridge.

### What runs after the icon list

`BootstrapEvent` declares eight constants: `BROWSER_LOCALIZATION_RETRIEVED`, `CONFIGURATION_COMPLETED`,
`UPLAY_VARS_RETRIEVED`, `REMOTE_LOCALIZATION_RETRIEVED`, `ICON_LIST_RETRIEVED`,
**`GLOBAL_SERVICE_RETRIEVED`**, `HELP_SERVICE_RETRIEVED`, `VIEWS_CONFIGURED`.

`ICON_LIST_RETRIEVED` is followed by `CallGlobalServiceCommand`, which is where the overlay stops.
It injects `UplayVarObject`, `UserObject`, `RewardCollection`, `ActionCollection`, `GameCollection`,
`UserHistoryCollection` and `IconCollection`, instantiates `BootstrapService`, listens for
`ServiceEvent.COMPLETE` and `ON_TIMEOUT`, and calls it.

So the package-era client populates **everything in one request**, rather than the disc-era client's
call-per-resource. `BootstrapService.call` builds, from the constant pool in order:

```
uplayVars.webServiceBaseUrl
"XML/UplayUserId/"          <- one literal; the pool is NUL-separated, so the token is inside it
uplayVars.platform
"/"
uplayVars.valGameCode
uplayVars.culture
→ __set__URL, METHOD_GET
```

The embedded `UplayUserId` token is substituted rather than sent literally -- the package carries a
`replaceVarsInString` helper. Confidence **high** on the components and the method, **medium** on the
assembled shape, which needs SWF bytecode disassembly to settle rather than constant-pool order.

### Where the Uplay vars come from

The overlay fetches the online configuration **itself**: `UPlayBrowser.ppu.elf` carries a complete
Quazal OnlineConfig client (`JobPopulateConfig.cpp`, `JobPopulateConfigPS3.cpp`, `JsonParser.cpp`,
`onlineconfigservice.ubi.com`, `&target=client&psnTicket=`). The server log confirms it: an
`online config requested` line immediately precedes the overlay's own RMC burst.

The Flash layer names a variable `UPlayVar_<Key>` and asks the host for it through
`SendToBrowser.getVariable`; the host resolves it against the configuration it fetched, composing the
config key from a stored `uplay_` prefix and the bare name.

**All of this is in `UPlayBrowser.ppu.elf`, as UTF-16.** Everything in this binary is
`Gear::GearBasicString<wchar_t>`, so none of it shows up in an ASCII string dump. The host carries 21
`UPlayVar_` names:

```
UPlayVar_WebServiceBaseUrl   UPlayVar_DynContentBaseUrl   UPlayVar_DynContentSecureBaseUrl
UPlayVar_GameCode  UPlayVar_GameId  UPlayVar_GameLanguage  UPlayVar_PlatformLanguage
UPlayVar_LoginToken  UPlayVar_TitleId  UPlayVar_Platform  UPlayVar_UserIndex
UPlayVar_UbiUserName  UPlayVar_UbiPassword  UPlayVar_SystemUserName  UPlayVar_DRMKey
UPlayVar_Version  UPlayVar_AllocatedMemory  UPlayVar_BrowserLoadingPage
UPlayVar_LaunchingApplicationName  UPlayVar_GetAll  UPlayVar_StrXML
```

along with `uplay_`, `WebServiceBaseUrl`, `PackageBaseUrl`, `DynContentBaseUrl` and
`DynContentSecureBaseUrl` -- the prefix and the bare keys it composes with. It also implements the
whole `SendToBrowser` command vocabulary the Flash side sends, `UPlayServiceCallGET` and
`UPlayServiceCallPOST` among them.

So the bridge is **not** the problem, the `uplay_`-prefix mechanism is confirmed rather than
inferred, and both client generations send an identical set of bridge commands. Why the service call
is never issued remains open.

> **Method note.** This section previously said the opposite, on the strength of `strings` returning
> nothing for every one of those names. On this binary an ASCII search is meaningless. Search for
> UTF-16 before concluding that a name is absent.

## Retail URLs

| Key | Retail value |
|---|---|
| `uplay_PackageBaseUrl` | `http://static8.cdn.ubi.com/u/Uplay/Packages/1.0.1/` |
| `uplay_DynContentBaseUrl` | `http://static8.cdn.ubi.com/u/Uplay/` |
| `uplay_DynContentSecureBaseUrl` | `http://static8.cdn.ubi.com/` |
| `uplay_WebServiceBaseUrl` | `http://wsuplay.ubi.com/UplayServices/UplayFacade/ProfileServicesFacadeRESTXML.svc/REST/` |
| `uplay_DownloadServiceUrl` | `http://wsuplay.ubi.com/UplayServices/UplayFacade/DownloadServicesRESTXML.svc/REST/XML/?url=` |

**Only the hosts were ever this server's own choice** — the paths under `/u/Uplay/` and
`/UplayServices/` are the retail ones, so a mirror taken from the original host drops in unrewritten.
Confidence **high** on the content values (fetched); **medium-high** on the web service values,
transcribed in preservation projects rather than captured, but agreeing across independent sources.

ACB's own configuration named `Packages/1.0.3-RC-Shop/` rather than `1.0.1/`; the two `Main.pkg`
files are byte-identical. It carried no `uplay_LinkappBaseUrl`.

### Host liveness, measured

| Host | State |
|---|---|
| `static8.cdn.ubi.com` | **alive**, still serving packages and per-game artwork |
| `wsuplay.ubi.com` | resolves, 403 at root, **404 on every service path** |
| `wspuplay-ext.ubi.com` | resolves, 404 on all UplayServices paths |
| `onlineconfigservice.ubi.com` | resolves, **TCP connect times out** |
| `gconnect.ubi.com` | same address as above |

So the content is ours to mirror and the web service is ours to reimplement, which is the split this
server implements.

Live artwork for this title, all mirrored: `Games/ACB/caroussel/{Help,Win,Uplay,Shop,Share}Panel.jpg`,
`Games/ACB/gameImg/{boxArt_mobile,logo}.jpg`, `Games/ACB/rewards/reward1.jpg`–`reward7.jpg`,
`Games/Common/iconList.xml`, `UPlay10/Localized/en-us.xml`.

Every `Packages/linkapp/*` path returns 404 — the CDN copy of the account-linking package is gone.
The disc has its own `UplayLinkApp`.

## GEAR BigFile format

Solved, and implemented in `src/acb/formats/big_file.py`, with `python -m acb overlay list`, `extract` and
`verify` as the commands, and before that in `internal/gearbig` with `cmd/tools/gearbig` as the tool. Both
`UPlayBrowserMedia.ubf` and the inflated `Main.pkz` use it.

```
0x00  char[16]        "[ GEAR BigFile ]"
0x10  u32             version, 111 in both archives
0x14  u32             magic, 0xAA080004
0x18  u32             entry count
0x1C  u32             identifier, differs per archive
0x20  count × u64 LE  file offsets
      count × u32 LE  file sizes
      count × u32 LE  CRC-32 of each name, by which the index is sorted
      count × u8      0 in both archives
      file data
```

Little endian throughout, despite the PS3 being big endian.

Two things cost time here and are worth stating plainly:

- **The count is at `0x18`, not `0x10`.** The field at `0x10` reads 111 in *both* archives, which is
  a coincidence of version number against the disc archive's entry count, and reading it as the count
  produced an index that almost worked -- 110 of 111 entries validating -- which is far more
  misleading than one that fails outright.
- **The bytes between the sizes and the data are the name table, not padding.** Behind it the data
  follows without gaps in both archives, up to the last byte of the file. An earlier version of this
  page said that the disc archive has slack after one entry. It has none (measured on 2026-12-25).

Entries are named by a file list stored as one of the entries: CRLF separated, holding exactly
`count` names including its own. It is at no fixed index -- entry 9 in the disc archive, entry 5 in
the downloaded one -- and at no fixed position within itself, since one archive lists its own name
first and the other last. No field points at it, but the hash of its own name, `FileList.txt`, finds
it in the index like any other entry. The Go tool looks for it by content instead.

**The list is in data layout order, not index order.** The two differ in both archives. Checking each
declared extension against the file's magic confirms the layout-order reading with no mismatches on
the disc archive.

Verified round trip, byte for byte, on both:

```
Main.pkz.cpf            2783601 bytes  sha1 2b85d300…  IDENTICAL  121/121 named
UPlayBrowserMedia.ubf  10623460 bytes  sha1 69c6329c…  IDENTICAL  112/112 named
```

### The zlib wrapper

`Main.pkz.cpf` was produced by **stock zlib at level 6**, its default. Compressing the archive with C
zlib at that level reproduces the file byte for byte:

```
level 6  →  2,092,945 bytes, sha1 8414b692172d214638f382cae2429a60e60eef51   EXACT MATCH
```

Other levels do not, so the setting is pinned rather than guessed: level 5 gives 2,095,645 and level
7 gives 2,092,047.

Go's `compress/flate` is a different implementation and matches C zlib at **no** level — its level 6
gives 2,105,735 and even level 9 gives 2,104,704, larger than zlib's level 6. So the wrapper cannot
currently be regenerated in pure Go, only reproduced by handing back the original stream.

`gearbig` therefore keeps the bytes it was given and returns them when nothing changed, which makes
an untouched round trip exact for the file as well as the archive:

```
file  2092945 bytes, sha1 8414b692…  round trip IDENTICAL
```

`gearbig.Deflate` is a variable so a byte-faithful encoder can replace it without touching anything
else. Until one exists, an archive whose contents changed is re-encoded to a valid but different
stream — which the client does not care about, since it only inflates.

The disc archive's top-level directories are `Splash`, `StartLoadingPage`, `connecting`,
`UplayLinkApp`, `PS3`, `UplayFonts`, `Movies`, `shaders`, `resource`, `theme`. **There is no `Main`** —
the store UI was never on the disc. `resource/uPlayBrowserLng_*.xml` is the full string table in 17
languages, UTF-16, and it includes the store's own labels (`LABEL_PROFILE_UNIT_BALANCE`,
`LABEL_REWARD_CONFIRM_REDEEM`, `LABEL_REWARD_NOT_ENOUGH_UNITS`, `LABEL_CAROUSEL`…).

## Preserved: the disc-era REST API

Kept in full because a manual recreation of this client is a live option. Everything here is
**recovered verbatim** from the ActionScript constant pool in `UPlayBrowserMedia.ubf` — the function
names sit in one pool and the templates in a parallel pool, in the same order, which is what pairs
them.

All paths are relative to `uplay_WebServiceBaseUrl` + `XML/`.

### Identity and profile

| Function | Template | Method |
|---|---|---|
| `GetUser` | `{userId}/` | GET |
| `GetUserProfile` | `{userId}/Profile` | GET |
| `GetUserProfileFields` | `ProfileFields` | GET |
| `EditUserProfile` | `{userId}/Profile/` | POST |
| `UpdateUser` | `{userId}/UserInfos` | POST |

### Virtual currency

| Function | Template |
|---|---|
| `GetVirtualCurrencyAccounts` | `{userId}/Accounts/` |
| `GetVirtualCurrencyUserBalance` | `{userId}/Accounts/Balance/` |
| `GetVirtualCurrencyAccountBalance` | `{userId}/Accounts/Balance/{accountType}/` |
| `GetVirtualCurrencyAccountId` | `{userId}/Accounts/Id/{accountType}/` |

The account type is `UplayPoint`.

### Platforms and games

| Function | Template |
|---|---|
| `GetPlatforms1` / `GetPlatforms2` | `{userId}/Platforms/{cultureName}/` / `Platforms/{cultureName}/` |
| `GetGames1` / `GetGames2` | `{userId}/Games/{cultureName}/?pCode={platformCode}` / `Games/{cultureName}/?…` |

### Actions

### What the four actions actually are

Supplied by the operator from the retail list, 2026-08-26, replacing four invented names:

| code | award | name | condition |
|---|---:|---|---|
| 1 | 10U | Technical Difficulties | Attempt to access DNA Sequence 9 for the first time |
| 2 | 20U | Perfectionist | Earn 3 Gold Medals from the Animus Virtual Training Program |
| 3 | 30U | Déjà Vu | Replay a memory |
| 4 | 40U | A Knife to the Heart | Secure the Apple of Eden |

**The codes are the client's, not ours.** `UplayWin` method 8 reports one action as it is earned and
method 9 reports the whole completed set at every login, and both name the action with an ASCII
string. A captured method 9 body reads `01000000 0200 "1\0" 0600 "en-US\0"` -- a count of one, the
code `"1"`, and the culture. So the server does not choose which code means what; it only supplies
the name and the award beside it.

**Which real action each code is remains unconfirmed.** The order above is the retail list's own,
by award value, and the assumption that it matches codes 1-4 is exactly that -- an assumption. The
operator reports that the account credited for code `1` cannot plausibly have earned Technical
Difficulties, which is the one piece of evidence against it. It is not conclusive: that action fires
on *attempting* Sequence 9, which selecting a locked sequence in the DNA menu would do without
anything memorable happening.

**The experiment that settles it** is one action nobody can earn by accident and everybody can earn
on demand: *Déjà Vu*, replay a memory. Replay one in single player and read the code out of the
method 8 body the client sends. If it says `"3"` the order above is right; anything else maps one
code exactly and calls the whole ordering into question. The award values are a second, independent
check, since they are the client's own display values and ours now match the retail list.

Called achievements on the wire, actions in the interface.

| Function | Template | Method |
|---|---|---|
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
|---|---|---|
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

| Function | Template |
|---|---|
| `GetUserHistory` | `{userId}/History/{cultureName}/?…` |
| `WelcomeUser` | `{userId}/WelcomeUser/{cultureName}/?pCode=&gCode=` |
| `GetSecureUrl` | `GetSecureURL/?url={url}` |

### Responses

WCF DataContract XML. Complex types carry
`http://schemas.datacontract.org/2004/07/Ubisoft.OBD.ProfileServicesFacade.DataContracts`; bare
scalars carry `http://schemas.microsoft.com/2003/10/Serialization/` with the element named for the
type (`int`, `decimal`, `string`). POST parameters are wrapped in `http://tempuri.org/`.

**What the client reads**, from `RewardsDelegate.doGetRewardsParse`, iterating `Reward` elements:

| Element | Becomes |
|---|---|
| *(identity)* | `id` — element name unresolved |
| `Description` | `summary` |
| `GameCode` | `gameId` |
| `RewardTypeName` | `rewardTypeName` |
| *(price)* | `tokenCost` — element name unresolved |
| `Platforms` → `RewardPlatformDataContract` → `PlatformCode`, `Purchased` | `platform` |
| `ImagesLocalized` → `ImageLocalized` → `background` | `imageUrl` |
| `DownloadSpecifications` → `RewardDownloadSpecification` → `Localisation` | `purchaseUrl` |

From `ActionsDelegate.doGetAchievementsParse`, iterating `Achievement` elements: `Description`,
`GameCode`, `SpecificKey`, `Platforms` → `AchievementPlatform` → `PlatformCode`, `Completed`, and
`ImagesLocalized` → `ImageLocalized` in three kinds (`background`, `thumbnail`, `thumbnailWebsite`).

From `UsersDelegate.doUserParse`: `BirthDate`, `CountryCode`, `FirstName`, `LastName`, `Gender`,
`IsUplayUser`, `UserName`, `OptInUbisoft`, `OptInThirdParty`, `Profile` → `Avatar`, `Timezone`.

`IsUplayUser` must be true, or the client routes to an enrolment flow with nowhere to go.

**Two element names did not survive extraction.** A reward's identity and its price are read through
string constants the bytecode shares with an earlier use. The server currently sends both plausible
spellings of each — `Code` and `Id`, `Value` and `TokenCost` — which is the one deliberately
over-broad part of the implementation. Confidence **low** on the names, **high** that one of each
pair is right, since the RMC contract for the same data uses `Code` and `Value` in those positions.

`ImagesLocalized` and `DownloadSpecifications` are sent empty. The artwork exists and is mirrored,
but the structure inside `ImagesLocalized` is unknown — the client matches a lowercased
`"background"`, so entries carry a kind alongside a URL — and which reward maps to which thumbnail is
not established either.

### Why the routes are hand-matched

`ServeMux` patterns cannot express this template set: the user identifier leads most templates and a
literal leads the rest, so `{userId}/Accounts/` and `Platforms/{cultureName}/` overlap without either
being more specific, and registering both panics. `internal/uplay` takes the whole prefix on one
route and matches the path itself.

## The RMC side

### `UplayWin`, protocol `0x78`

**Method 5, `GetRewards`** returns redeemable items:

```
u32 count
    per reward: string code, string name, string description, u32 value,
                string rewardTypeName, string gameCode,
                u32 platformCount, per platform: string code, bool purchased
```

The game reads **three fields and no others**: the platform code (compared against `"PS3"`), the
`purchased` bool beside it, and the reward's own code. `name`, `description`, `value`,
`rewardTypeName` and `gameCode` are never touched. Accumulated codes are matched against
`ACBREWARD02`–`ACBREWARD06`, each setting one single-player unlock flag; which content each flag
corresponds to is **not** identified. See `field-semantics.md` for addresses.

`mp_scimitar_fin.elf` never registers `0x78` — this is answered to `EBOOT.elf`, not the lobby.

**Method 7** returns a list of actions. Its caller, the link app, reads [only whether the list is
empty](#three-more-that-each-cost-a-run). It takes one string. The request stub at `0x13fb84` writes the
method id and then a single `0x30498c` string write and nothing else, and the facade's matching REST
template is `Actions/{cultureName}/`, so the string is a culture name and the question is "every action,
in this language" rather than a per-game one.

The reply is a list of the `GetRewards` structure minus `rewardTypeName`, with a third string on each
platform entry:

```
u32 count
    per action: string code, string name, string description, u32 value,
                string gameCode,
                u32 platformCount, per platform: string code, bool completed, string ?
```

**The layout is read; the field names are inferred.** The arm at `0x13f610` reaches `0x3fa2e4`, which
allocates one 12-byte output slot — a list object — and fills it through `0x3f898c`. `0x3f898c` reads
a `u32` count at `0x3f8b3c` and loops that many times over the element reader `0x170710`, whose reads
are the layout above; the inner entry is `0x170940`. Element size is 36 bytes, corroborated by the
destructor at `0x3f8a38` freeing strings at `+4/+8/+12/+20` and never `+16`, and by method 8's slot
stride of 72 for two of them.

The names come from the structure matching `GetRewards`' element reader `0x1709ac` field for field,
and from the browser facade's own `Achievement` type carrying the same names in the same order over
REST. **Nothing in the binary names this class** — the vtables at `0x4A8844`/`0x4A8854`/`0x4A8864`
carry two entries each with no RTTI — so the names are the best available inference and not a read.
The third string on the platform entry corresponds to nothing we serve over REST; it is sent empty,
because an empty string decodes as well as any other and the overlay may be reading a date or a key
there.

The server answers it with the whole action catalog once after the player made an account, and with an
empty list otherwise.

**Method 11** is called at startup before anything else on this protocol, with an empty request body,
so it takes no arguments. Its name is still unrecovered — `UplayWin` has no DDL tree in any binary and
the PC reference server never implements it — but its **return type is settled: exactly one string**.

The reply decoder is `UplayWinProtocol` vtable slot 23, `0x13f390`. It reads a `u32` of
`methodID | 0x8000` and dispatches on `0x8001`–`0x800E`; method 11's arm is `0x13f660`, which makes a
single call to the string reader `0x3046c0` with a loop bound of 1. Nothing precedes it and nothing
follows it. `0x3046c0` reads a `u16` byte count then that many bytes, and validates **nothing** beyond
having the bytes: no length floor, no character test, no parse. So any well-formed string is accepted,
including the empty one (`010000`, a count of 1 and the NUL it counts) and a zero-length one (`0000`).
The value is stored on the RendezVous services object at `+4`; what it means there is not established. The
server sends an empty one.

**A wrong theory died here, and it is worth recording why.** Five reply shapes were each judged
"rejected" because the overlay fell silent afterwards, and the silence was blamed on a wedged state
word that supposedly refused every later operation. Two of those shapes are ones the decoder
demonstrably accepts. The silence was never evidence: the login page makes no network call of its own
(see below), so nothing was due to arrive. **"The client went quiet" says nothing about whether a
reply was liked**, and reasoning of that shape should not be trusted anywhere in this document.

**Every arm of the decoder**, read from `0x13f390`'s jump table. This is the whole protocol, so a
future method needs no fresh disassembly. "Action" below means the structure under method 7 and
"Reward" the one under method 5.

| M | arm | reply |
|---|---|---|
| 1 | `0x13f4b8` → `0x3f8e8c` → `0x3f898c` | list of Action |
| 2 | `0x13f4cc` → `0x3f9148` → `0x3f898c` | list of Action |
| 3 | `0x13f4e0` | one u32 |
| 4 | `0x13f564` | one u32 |
| 5 | `0x13f5e8` → `0x3f9d44` → `0x1709ac` | list of Reward — **implemented** |
| 6 | `0x13f5fc` → `0x3fa014` → `0x1709ac` | list of Reward, identical to 5 |
| 7 | `0x13f610` → `0x3fa2e4` → `0x3f898c` | list of Action — **implemented** |
| 8 | `0x13f624` → `0x3fa5a0` → `0x170710` | one Action, **not** a list — **implemented** |
| 9 | `0x13f638` → `0x3fa7f8` → `0x3f898c` | list of Action — **implemented** |
| 10 | `0x13f64c` → `0x3faab4` → `0x3f898c` | list of Action |
| 11 | `0x13f660` → `0x3046c0` | one string, the token for the web requests — **implemented** |
| 12 | `0x13f6f4` → `0x304420` | one string, copied into a **fixed 28-byte** destination |
| 13 | `0x13f790` | one u32 |
| 14 | `0x13f814` → `0x3fb8fc` → `0x170c2c` | a list of a larger nested structure |

Anything else falls to `0x13f828`, which builds `0x80010002` — the same error an unimplemented method
already produces, so the client's own default and ours agree.

Two things follow. Method 9 decodes through `0x3f898c`, the same reader as method 7, so both get the
same list of actions. And **method 12's 28-byte destination is a hard limit** — whether it is a
`char[28]` or a class with inline storage was not determined, so a longer string should not be sent to
find out.

Methods 1–6, 8, 10 and 12–14 have **no request stub in `UPlayBrowser.ppu.elf`**, so the overlay never
sends them. That is not the same as unused: method 5 is called live by `EBOOT.elf`, which has its own
stubs.

### The login path, decoded end to end

The overlay's UI is Flash and its login button issues **no network request at all**. It calls the
native bridge — `Send("UplayUbiSignin", email, password)` — and shows a spinner that nothing in Flash
ever times out. Only three host-raised events clear it: `UplayLinkAppGoToPage` (success, page id `"1"`
to `"4"` as a *string*), `UplayLoadCreationPage` (register), and `UPlayMessageBox` (failure).

Host side, all read from `UPlayBrowser.ppu.elf`:

| Step | Address | What it does |
|---|---|---|
| `UplayUbiSignin` handler | `0x14932c` | reads byte `RVOS+0x8A` via vtable slot 11 (`0x3f7798`) |
| — if that byte is **0** | `0x149554` | **returns code 2 having sent nothing on the wire** |
| — otherwise | slot 19 → `0x2fdea8` → `0x2fdb04` | protocol `0x1D`, method **4**, two strings |

So the spinner with zero traffic is not a rejected reply or a broken request. It is the client
declining to make the call at all.

**Sign-in's reply carries no return values.** Protocol `0x1D`'s decoder `0x2ff9b4` is a jump table
indexed by `methodID - 1`; method 4's entry lands on the function epilogue without reading anything.
An empty body is the whole reply, and it is what makes the CallContext succeed.

**What sets `RVOS+0x8A`.** It was once recorded here that nothing does — that the only writes are the
constructor and teardown, both zeroing it, making login impossible by construction. **That was wrong.**
The store is indirect: RVOS vtable slot 3 (`0x136434`) arms `RVOS+0x90 = &RVOS[0x8A]`, and `0x13b624`,
reached from `RVOS::Update` when a CallContext's state at `+0x0C` becomes 2, writes `1` through that
pointer. A search for a direct `stb …,138(rN)` finds only the two zeroing writes and misses it.

Slot 3 is reachable, and its path carries **no PlayStation Network or ticket check**:

```
0x111304  if (0x169058(action) == 0) -> 0x16db68(action, arg)
0x16db68  switch ([action+0x24]) ; case 4 -> 0x16b8f4
0x16b8f4  if ([action+0x28] != 1) { [action+0x28] = 1; RVOS->vtable[slot 3] }
```

`0x136434` itself checks nothing about Sony state; it lazily builds `[RVOS+0x48]` (a
`Quazal::SonyNPClient`) and calls `0x2dec98`, which starts a 464-byte multi-step login **job**
(`SonyNPClient.cpp:309`, vtable `0x4E3008`, Start `0x2c4e44`). Any NP dependency lives inside that job,
not in the gate. The job's ordered call sequence is **not yet decoded**, and neither is where an action
of type 4 is created — those are the two things between here and a working login.

### The overlay's boot sequencer

The object at `[singleton+8]` (allocated `0x110e78`, constructed `0x1687d0`) is a linear step machine,
not the command dispatcher it was first read as. `+0x24` is the current step, `+0x28` its status
(0 not started, 1 running, 2 succeeded, 3 failed), `+0x2C` the step to stop at, `+0x30` a skip-list.
`0x111304` runs one step per frame from the main loop; `0x169058` is `IsFinished()`, i.e. step 10.

Boot order, from the transition table at `0x169108`–`0x169274`:

```
0 → 1 → 2 → 3 → 9 → 4 → 5 → 6 → 7 → 10        8 is the error branch
```

| step | handler | what it is |
|---|---|---|
| 3 | `0x16c794` | Rendez-Vous connect, using RVKey and RVServiceId |
| 9 | `0x16bcb0` | LSP web request, query `UPLAY_START version=Uplay&…&Advset=FreeTime` at `0x489BD4` |
| **4** | `0x16b8f4` | **login** — arms the job, then polls `RVOS+0x84` for 2 (success) or 3 (error) |
| 5 | `0x16b574` | same shape as 4, on a different slot |
| 6 | `0x16b010` | loads `Splash/Splash.feu` |
| 7 | `0x16a924` | loads `StartLoadingPage/StartLoadingPage.feu` |

**A failed step sets `currentStep = 10` and aborts the machine**, so anything after it never runs.

Some steps can be skipped, but **not by us**. `usrtoken` puts steps 4 and 5 in the skip-list, so a
login token means signin never runs; `nosplash` skips step 6; `bypass` was suspected of gating step 9.
All of them come from **the command line and nowhere else**. The second name each getter carries —
`LoginToken`, `SkipSplashPage`, `ByPassLSPServer` — looks like a file-backed fallback and is not one:
that getter (`0x104264`) ignores its key argument entirely and is a string constructor returning the
default. Argv reaches the config singleton at `0x508F44` from process entry and nothing else writes it.
**Putting these keys in `Main/config.xml` would do nothing.** The full switch list is `gameid, titleid,
gamecode, lng, usridx, app, usrtoken, drmKey, mediapath, nosplash, bypass, rvkey, rvserviceid,
actionscompleted`.

Step 9 was suspected of being the blocker and **is not**. It makes no network call of any kind — every
branch in its body is a config getter or a string helper, no socket and no `sceNp*` — so it cannot be a
Sony lookup failing. It only *composes* the `UPLAY_START` query and stores it for a later consumer. Its
status is written 1 on entry and 2 at the end, with **no store of 3 anywhere**, so it is synchronous,
cannot fail, and always advances to step 4.

**Measured live, and this refutes the diagnosis above.** Reading a running console — singleton pointer
at `0x4F905C`, sequencer `[APP+8]`, RVOS `[APP+0x18]` — gives `RVOS+0x84` = **2** and `RVOS+0x8A` = **1**.
The SonyNP login job **completed successfully and the gate byte is set**. Everything written here about
a clear gate blocking signin is wrong; the mechanism and addresses are sound, the diagnosis was not.

The symptom is unchanged — both buttons spin and send nothing — so the fault lies *after* the gate. The
nearest untested candidate is the validation in the signin wrapper `0x2fdea8`, which runs both
credential strings through `0x30c148(str, 0)` and returns without sending if either is rejected. That
would produce this silence with no gate involved. Unconfirmed.

The register button has never been traced: it calls `UplayGoToCreationPage` → `0x148dec` and waits for
the host to raise `UplayLoadCreationPage` carrying two `|`-joined country lists, which never arrives, so
the creation form is never reached.

`Splash.feu` and `StartLoadingPage.feu` have still never been requested in any session, so steps 6 and 7
have not run — which sits awkwardly beside a login that reports success, and is not yet explained.

### What the login job asks for

Step 4 starts `JobSonyNPLogin` (`SonyNPClient.cpp:309`, vtable `0x4E2FA8`). Jobs here have no `Start`
slot; they run a named step machine, each step a `{OPD*, 0, const char* name}` triple, so the steps
self-label. The job issues **exactly two RMC calls**:

| # | protocol | method | issued by |
|---|---|---|---|
| 1 | 10 Authentication | 1 `Login`, or 2 `LoginEx` when `[job+0xE4] != 0` | `JobTicketManagerLogin::InitiateLogin` `0x2CCC18` |
| 2 | 11 SecureConnection | 1 `Register`, or 4 `RegisterEx` | `JobBackEndServicesLogin::RegisterURLs` `0x2D0FCC` |

`Login`'s reply is decoded at `0x44AD84` as **five values, all required**: `retval` u32,
`pidPrincipal` u32, `pbufResponse` Buffer, `RVConnectionData`, `strReturnMsg` String. `Register`'s is
decoded at `0x2EDDF0` as **three**: `retval` u32, `pidConnectionID` u32, `urlPublic` StationURL. Any
missing value fails the call with `0x80010002` and the CallContext never reaches state 2.

**This server already answers both with exactly those fields**, so the two calls are not the problem.
There is also a deadline at `JobSonyNPLogin+0x180`: miss it and the job aborts with `0x8001000B`
having sent nothing, which is worth remembering when a run looks like silence.

`RequestTicket` (protocol 10 method 3) is **not** on the login path; its only caller is
`JobManageAccount::CallChangePasswordByGuest`.

### The server cannot start the login itself

Quazal is bidirectional, so the obvious idea is to have the server call the client and start the job.
It does not work, and this is settled rather than assumed. Only **three** decoders in the whole binary
accept inbound requests (`0x2c5430`, `0x2e8a4c`, `0x2e8c98`), all match method id 1 only, and all stay
inside the transport library — none calls into the Uplay or RVOS range at all. UplayWin's decoder
`0x13f390` is response-only: a request without the `0x8000` bit fails every comparison and falls into
an error path that logs a string and returns.

The discriminator is that `0x8000` bit on the method id, tested inside each protocol's decoder rather
than in the dispatcher. So the only lever the server has on this machinery is **replies that drive an
outstanding CallContext to state 2** — never a call into the client.

### Protocol ids

Read from the `SetProtocolID` (`0x2e5330`, `stb r4,24(r3)`) call sites:

| id | set at | owner |
|---|---|---|
| 10 `0x0A` | `0x2e4748` | base `Client`, member `+0x10` |
| 11 `0x0B` | `0x2e45ec` | base `Client` |
| 14 `0x0E` | `0x2dc274` | `SonyNPClient`, member `+0x78` |
| 21 `0x15` | `0x302a7c` | — |
| 25 `0x19` | `0x2e3628` | — |
| 29 `0x1D` | `0x2fc72c` | `UbiAccountManagementClient`, member `+0x10` |
| 36 `0x24` | `0x2f4a5c` | — |
| 50 `0x32` | `0x302a8c` | — |
| 120 `0x78` | `0x13bc30` | `UplayWin` |

Request stubs found, by the `0x2e870c(stream, N)` method-id write: `0x78` has methods 7, 9, 11; `0x1D`
has 1, 3, 4, 5, 6, 7, 8, 9 — of which this server implements three.

The SonyNP-family decoder is `0x2ca920`, jump table `0x2ca98c`, index `methodID - 1`, 27 methods.
Reply shapes: **2, 15, 16, 17, 21, 23, 24 return nothing**; **4, 5, 20 return one bool**; **26, 27
return one u32**; **1, 3, 11, 12, 13** return a shape beginning with a `u32`. Reader primitives:
`0x3046c0` string, `0x31dc90` bool, `0x31d96c(s, p, size, count)` raw bytes.

Note the Quazal wire is little-endian despite the big-endian CPU, so `ResultSuccess` `0x00010001` goes
out as `01000100`.

### Identity

The overlay presents its Kerberos ticket on **virtual port 14**, the same port the telemetry
pseudo-user uses. CONNECT previously skipped identifying the connection on that port; the guard was
both wrong and redundant, because a telemetry CONNECT carries no payload and returns earlier. With it
removed, `GetAccount` returns a real principal instead of an all-zeros GUID.

The account identifier handed out is `%08x-0000-4000-8000-%012x` of the principal, so the principal
is recoverable from the first field.

### Authentication on the REST surface

**The token of `GetUserToken`, in the HTTP header `Token`.** Read in `UPlayBrowser.ppu.elf` 1.0:

| Address | What happens |
|---|---|
| `0x1366c8` | sends `GetUserToken` (`0x78` method 11). The reply is kept at `RVOS+4` |
| `0x16a924` | step 7 of the start hands it to the download module, `0xdf2f0` |
| `0x196200` | sends it as the header `Token`. It is the only place that calls `cellHttpSendRequest`. Only the online configuration has a client of its own, which sends no `Token` |

Seen on the wire with version 1.0 in RPCS3 on 2026-12-25:

- The two downloads of the package, `Main.pkg` and `Main.pkz.cpf`, come 0.1 to 0.3 seconds after `GetUserToken`,
  **without** the header.
- All later requests have it: the texts, the list of icons, the menu, the help, the pictures and the avatar's icon.
- A player without a Ubisoft account does not get that far. With `exists` false in the reply to `GetAccount` the
  overlay stops at its login screen and asks for no token.

The Python server gives each game connection a random token, which names its player until the connection ends. The
Go server answered with an empty string and never looked at the header. That is why this section said for long
that there is no authentication. The `{userId}` path segment proves nothing.

The package-era page always writes the literal `UplayUserId` in `{userId}`. The disc-era client reads it from a
variable of that name, supplied by the native host. The Python server also accepts the account GUID, if it is that
of the token's own player.

**A token works from any address.** It is not bound to that of the game connection, because UDP and HTTP may leave a
player's network by different ones, and then the overlay would open without its player. HTTP is not encrypted, so
whoever can read the traffic can use the token as that player until the game connection ends.

### How many connections at once

The Python server only. It answers at most 256 HTTP connections at once, and 32 of one IP address, for the online
configuration and the overlay together. One overlay was seen to send up to 9 requests in a second, each answered in
milliseconds. How many it opens at once is not known. 32 leaves 4 for each of 8 consoles behind one router.

- A connection has its place from its start to its end, whether it sends a request or not. One that says nothing is
  ended after 10 seconds. A download may take 5 minutes.
- One more is closed at once, without an answer, and the log has `web.too_many` with its address. If the limit there is
  32, only this address is refused, and all others go on. If it is 256, nobody gets the online configuration or the
  overlay until a place is free. The game's own UDP ports have limits of their own and are not touched.
- No flood of other requests hides `web.too_many`. In 10 seconds it comes at most 5 times for each address with the
  limit 32, and 5 times with the limit 256. `web.events_left_out` then tells the number of the rest.
- An overlay that is refused lacks a file or its menu. What the page then shows was not tried.
- All who are sent the same file share one copy in memory. The files that were asked for last stay there, up to 8 MB. A
  file that is replaced in the folder `content` is read anew at the next request.

## Storage

Progress belongs to the Ubisoft account, not the console: `owned_rewards`, `done_actions` and
`ledger` are keyed on the account the player is signed in to, and the game's reads by principal
are resolved through `account_links`. The balance is not stored anywhere — it is `SUM(delta)` over the
ledger, so the wallet and its history cannot disagree. The model is laid out in `docs/accounts.md`.

### Buying a reward

`POST XML/UplayUserId/Rewards/{platform}`. From the page's code, the body is

```xml
<BuyRewardRESTXML xmlns="http://tempuri.org/">
  <accountType>UplayPoint</accountType>
  <rewardCode>ACBREWARD02</rewardCode>
</BuyRewardRESTXML>
```

and the page takes the text of the reply's root as the new balance. As the Go server did, the Python server answers with
a `<decimal>`. **No purchase from the real overlay has reached the Python server yet.**

- The price is that of the catalog. Nothing in the request changes it.
- The charge, the reward and the new balance are one transaction in one call on the event loop. If any of it fails,
  nothing is bought. A request that got 503 because the server was busy is never carried out later.
- A reward is bought once for each account. To buy it again succeeds and costs nothing, under whatever platform name the
  account has it: a repeated request must not charge twice.
- The game is not told. It asks with `GetRewards` at its next start.

A refusal has a status other than 200 and a fault with the number 26. From the page's code, it shows nothing for a
refusal without a body, and most other numbers end the overlay. The text after the colon chooses the message. For the
three names used here the page has none of their own, so it should show its general one, `Msg_empty_invalid`
([mainfeu-map.md](mainfeu-map.md), 3.1):

| Status | `FaultDesc` | Why |
|---|---|---|
| 400 | `Uplay: InvalidParameter` | the body is not XML in UTF-8 or UTF-16, has a document type, or names no reward |
| 402 | `Uplay: InvalidParameter` | too few units |
| 403 | `Uplay: UbiAccountNotFound` | no valid token, or a player without a Ubisoft account, also with `sign_in_screen = false` |
| 404 | `Uplay: InvalidParameter` | a reward that is not in the catalog, or another platform than `PS3` |
| 503 | `Uplay: LspError` | the server was too busy, or the database failed |

The log has `overlay.reward_bought`, `overlay.refused` with the reason, or `overlay.storage_failed`.

### Editing the profile

`POST XML/UplayUserId/Profile` with `UserProfileData` (`Field`, `Value`), and `POST XML/UplayUserId/UserInfos` with
`KeyValuePair` (`Key`, `Value`). [mainfeu-map.md](mainfeu-map.md), 3.2, has the documents. Success is `<int>1</int>`,
as the Go server answered: from the page's code, any text but `0` is success. **No edit from the real overlay has
reached the Python server yet.**

| Call | Field, in any case | Stored in `accounts` | Limit |
|---|---|---|---|
| `Profile` | `Quote` | `quote` | 25 characters |
| `Profile` | `Avatar` | `avatar` | 1 to 4 digits, or `-1` |
| `UserInfos` | `FirstName`, `LastName` | `first_name`, `last_name` | 64 characters |
| `UserInfos` | `DateOfBirth` or `BirthDate` | `date_of_birth` | day-month-year, such as `03-02-1990` |
| `UserInfos` | `Gender` | `gender` | one letter; the page sends `M` or `F` |
| `UserInfos` | `OptInUbisoft`, `OptInThirdParty` | `opt_in`, `third_party_opt_in` | `true` or `false` |
| `UserInfos` | `Email` | `email` | as in the sign-up form |
| `UserInfos` | `Password` | `password`, as a hash | as in the sign-up form |

From the bytecode of the page (`Main.feu` in Ubisoft's package):

- **The quote and the two names come through `escape`**, and in the quote `<` and `>` are `&lt;` and `&gt;` before that. A
  space is `%20`. When the page reads the menu it sends all three through `unescape`. So they are stored as they come,
  as in the Go server, and go out the same way, also in `GetAccount`. The limits count what the player typed: the Go server
  counted the escaped text, so a quote with a few spaces was too long for it.
- The e-mail address comes only if it was changed, and the password only if one was typed. **The old password never
  comes.**
- The page puts the document together from texts and escapes neither of those two. A new password with `&` or `<` in it
  makes a document that cannot be read, or another password. The first is refused.

What the Python server does with a form:

- It stores all of it or nothing, in one transaction in one call on the event loop.
- A field that it does not know, or a date or a tick that it cannot read, is left out. The rest is stored, and the log
  has `overlay.fields_left_out`.
- **A new password or e-mail address needs `credential_edits = true`** under `[uplay]`, and an account that is not
  locked. Otherwise the whole form is refused. The address that the account already has counts as no change.
- A new password signs nobody out, as `accounts set-password` without `--sign-out`.
- The hash is made on the thread of the request, so the server goes on meanwhile. After it everything is checked again:
  the token, the account, which must be the same, and whether it is locked. At most two hashes are made at once, and one
  for each account. Any more are refused at once.

| Status | `FaultDesc` | Why |
|---|---|---|
| 400 | `Uplay: UseOfRestrictedWord` | the quote is too long |
| 400 | `Uplay: InvalidParameter` | another value beyond its limit, a line end in a value, a malformed e-mail address, or a body that cannot be read |
| 400 | `Uplay: PasswordWrongFormat` | no digit in the password, nothing else, or more than 16 characters |
| 400 | `Uplay: PasswordWithinUsername` | the username is in the password |
| 400 | `Uplay: EmailNotAvailable` | another account has the address |
| 400 | `Uplay: NoPrivilege` | a new password or address without `credential_edits`, or for a locked account |
| 403 | `Uplay: UbiAccountNotFound` | no valid token, no Ubisoft account, or another one since the form was sent |
| 503 | `Uplay: LspError` | the server was too busy, too many passwords at once, not enough memory for the hash, or the database failed |

The page has messages of its own for `UseOfRestrictedWord`, `PasswordWrongFormat`, `PasswordWithinUsername` and
`EmailNotAvailable`. For the others it should show its general one.

### Older tables, and the catalog

In the Go server's database, the principal-keyed `uplay_wallet`, `uplay_rewards` and `uplay_actions`
tables are pre-account legacy. `MigrateProgressToAccount` drains them onto the linked account at startup
— the wallet becomes one ledger entry saying where it came from — and the old rows stay behind as
evidence.

The catalog (`runtime/assets/uplay/catalog.json`) is content, not player data. The server reads it at
the start: a damaged file stops it, and `python -m acb check` tells where the mistake is. Without the
file the server starts with a warning; then no action earns units, and a reward has only its code. The
five codes are compiled into the game and cannot be renamed. The names, descriptions and prices are
**transcribed from video of the retail store**, so they are recovered rather than inferred — and every
price matched the number already there from the PC reference server's seed data, arrived at
independently, which is what confirms the order the codes go in and so the reward-to-artwork mapping
resting on it. The actions are still invented: no list of ACB Uplay actions was recovered from any
binary.

### Reward text has no localised form, and cannot have one

Names and descriptions are sent as literal, already-translated text. That is not a shortcut taken for
want of a better idea — **the client offers no other mechanism**, and a retail server wanting French
rewards would have had to return French in the same elements.

`_buildRewardCollection` assigns `name = Name.getValue()` and `description = Description.getValue()`
straight through; `XMLSA.getValue` returns the node's text and nothing else. Read at the opcode level
the assignment carries no call at all — `RewardDetailPage._setupField` is pure `GetMember`/`SetMember`
where a lookup would need a `GetMember`+`CallMethod` pair, which the same function visibly does have
where it reads a nested element.

The client does localise plenty by key, through one flat dictionary filled from the disc's
`uPlayBrowserLng_<lang>.xml` (`enum`/`value`) and our `UPlay10/Localized/<gameLanguage>.xml`
(`<t name text/>`). A missing key logs and returns the key itself; there is no path where a miss
falls back to text the service supplied.

**The rule the client follows: it looks up by key any text whose catalogue is the same file for every
language, and takes verbatim any text that arrived from a URL carrying the culture.** Compiled-in
labels, `Games/Common/iconList.xml` and the package's own `config.xml` are all culture-invariant, so
they are keys — even the avatars, where `name="Ezio"` is a key fragment resolved as
`Icon_name_Ezio`. The bootstrap catalogue, the history and the help text all come from
culture-parameterised URLs, so they are verbatim.

The decisive evidence is what Ubisoft did with the mechanism they had. Our mirrored `en-us.xml` holds
564 entries **including** `Icon_name_Ezio` and eight more avatars, and **zero** reward or action
names. Searching all 17 disc language files — which are UTF-16, and carry an identical 75-key set in
every language — for the codes and for "Florentine", "Hellequin", "Altair", "Da Vinci" returns
nothing in any encoding.

Two false friends to leave alone. `ImagesLocalized` never switches on culture: the client reads only
its `Code` (`background`, `packshot`), so the name records that *the server* chose by culture, not
that the client will. And `DownloadSpecifications/…/Localisation` is British-spelled *location* — it
becomes a purchase URL.

Culture reaches the client in three places, all of them URL construction, and branches nothing. Note
also that the string table is selected by `gameLanguage` while the catalogue is selected by
`culture`, so the two halves of the interface are chosen by different variables.

## The bootstrap call, and the rest of what the server must answer

Restoring the package's bootstrap only moves the stall. The chain then reaches
`CallGlobalServiceCommand` and stops there unless the server answers it, so the package edits in
[uplay-package.md](uplay-package.md) and the handlers below are two halves of one thing: **neither
produces a working overlay alone.**

### `XML/UplayUserId/{platform}/{gameCode}/{cultureName}/`

The Python server takes a platform and a game only as 1 to 16 plain letters, digits, `_` or `-`, in this and in every other
call. The rest is answered with 404, as the menu repeats both in every entry.

The call the whole interface waits on. `CallGlobalServiceCommand` subscribes **only** `COMPLETE` and
`ON_TIMEOUT`, never `FAILED` — so a non-200 reaches no listener at all and the chain stops with
nothing logged on either side. A 200 with an empty body does the same. Both are silent, which is why
`handleBootstrap` answers with a complete document even for a player it cannot identify rather than
with a status code.

`UplayUserId` is a **literal**, not an unsubstituted token: the ActionScript builds every URL as
`webServiceBaseUrl + "XML/UplayUserId/" + …` and nothing rewrites it, so the retail service resolved
identity from the session. **So does this one, now.** In the Python server that is
[the header `Token`](#authentication-on-the-rest-surface), and a menu without a player has the balance 0 and a
user with the `Id` 0. A player without an account has their principal there. In both the `CountryCode` is `US`, as for
an account that has none, and the other texts of the user are empty. In the Go server the session token is folded into the web
service base URL the overlay is configured with and comes back on every request; `internal/uplay`'s
`principalFrom` resolves it, and an explicit `{userId}` is only ever checked against it. See
[`accounts.md`](accounts.md).

This paragraph used to describe something else: resolving identity from `store.SignedInPrincipal`,
whoever last proved a password, falling back to the most recent login when nobody had. That worked
for one player and was **removed**, along with two other rules that inferred the player from
server-side state, because a guess that loses hands one player another player's balance, purchases
and profile. Both of those store methods have since been deleted; nothing called them. A warning here
once claimed substitution had failed; it never had, and `discfeu-map.md` had recorded the literal
correctly all along.

The reply, with every name read out of the overlay's own parser:

```
AccountBalance                                     int, at the root, not inside User
UplayGames/Game     Code Name ImagesLocalized/ImageLocalized{Code Url}
Games/Game          Code                            the games this player owns
Actions/Achievement Code Name Description GameCode Value
                    ImagesLocalized/ImageLocalized{Code Url}
                    Platforms/AchievementPlatform{PlatformCode Completed SpecificKey}
Rewards/Reward      Code Name Description GameCode Value RewardTypeName
                    ImagesLocalized/ImageLocalized{Code Url}
                    Platforms/RewardPlatformDataContract{PlatformCode Purchased}
History/UserHistory Code Date Description GameCode GameName Name Type Value
User                Id FirstName LastName Email BirthDate Gender CountryCode
                    IsUplayUser OptInUbisoft OptInThirdParty UserName
                    Profile/UserProfileData{Field Value}
                    ExternalAccounts/ExternalAccount{ExternalAccountType}
```

The root element's name is never read. Every leaf is element text — the five `_build*` methods never
touch `.attributes`.

**Four ways to send a document that parses and still shows nothing.** None produces an error, a log
line or an alert, which is why they are tests in `internal/uplay/bootstrap_test.go` rather than
comments:

- **The game code must be the one the request asked for.** The catalog's own `gameCode`
  (`AC_BH_PS3_LT_MULTI_A`) is a different identifier for the same title. `UplayGames/Game/Code`,
  `Games/Game/Code` and every action's and reward's `GameCode` have to match what the overlay asked
  about, or `currentGame.id` is undefined and every list comes back empty.
- **An empty element reads as `undefined`, not `""`.** The collections take identity from `Code`, and
  `addItem` de-duplicates on it, so one item without a code collapses an entire list to a single
  entry.
- **Only the first platform child is read**, and its `PlatformCode` is never compared against
  anything. Send the one you mean; sending several is a way to be misread.
- **`AccountBalance` goes through `Number()`.** Absent, it is `NaN`, which renders as "NaN" and
  compares false against every price, so nothing can be bought.

Flags are compared against the literal `"true"` and nothing else counts — not `"True"`, not `"1"`.
Go writes bools exactly that way. `IsUplayUser` must be true or the overlay offers an enrolment flow
with nowhere to go, and on PS3 the displayed player name comes from the console and only when an
`ExternalAccount` of type `psn` is present.

### Three more that each cost a run

**`getHelpSections` leads with a verb, not a player.** `XML/getHelpSections/{gameCode}/{platform}/{culture}/`
has the same three-segment shape as the bootstrap call, so matching by shape alone answered the help
request with a bootstrap document describing a game called PS3. It is a literal first segment now,
and the shape match requires a real identifier in front of it. It answers with an empty
`<ArrayOfSectionClient/>` — a 200 with a body, because `RetrieveHelpRootCommand` dispatches only from
its success path and would otherwise stop the chain one link short of the carousel.

**Artwork paths are relative.** The overlay prepends `dynContentBaseUrl` to whatever image URL it is
given, so an absolute one comes back as a request for the content base with a whole URL glued on the
end. The carousel in the package's `config.xml` had been proving this all along — its `imageSrc`
paths are relative and they load.

**`UplayWin` method 7** is not part of that story, though it was recorded here as though it were. It
is asked once, by the **link app**, and only the number of elements in the reply is read: the
completion callback at `0x13EF94` in `UPlayBrowser.ppu.elf` stores `count != 0` into the link app
controller at `+0x6C` and frees the list without reading an element. That byte picks the welcome
page's text — non-empty gives "Congratulations, you now have your very own Ubisoft account!" with
"you've just earned 10 Uplay Units", empty gives the returning player's "Thanks for playing with us!".

The client issues the identical call from its registration tail and its sign-in tail, so it cannot say
which happened; the server has to remember. `NewAccounts` in `src/acb/services/account.py` marks a
player who made an account and method 7 consumes the mark, answering with the catalog for a console that
just registered and with an empty list for everyone else.

Measured, because the attribution above was wrong: across eleven captured sessions method 7 appears
only in the two where the link app ran and never in the nine without, while method 9 — which answers
with the same list — appears in every one. The overlay's actions come from method 9 and the REST
surface, so emptying method 7 costs it nothing.

### The unit history, and why a row must carry a code

Each row of the units page drills into a detail view, and the address it drills into is built as
`"/units/" + Code`. The detail page then finds the row again by scanning for that string.

**So an entry with no `Code` is unreachable, and it fails in a way that looks like something else.**
An empty `<Code></Code>` does not parse as `""`: `XMLSA.getValue` returns nothing at all when the
element has no text node, so the value is `undefined`, the address becomes `/units/undefined`, the
lookup misses, and the detail page reads its four fields off a failed lookup. That was the
"undefined, undefined, undefined" a granted row showed — **one missing code, not three missing
fields**. The name, description and game name were being sent correctly all along.

Actions and rewards bring a catalogue code with them. A grant has nothing to borrow, so it takes one
derived from its ledger row's identifier: non-empty, stable, and unique, because two grants sharing a
code would both open the first.

`Type` does less than it looks. It selects which catalogue the detail page looks artwork up in —
`Achievement` the actions, `Reward` the rewards — and gates no row, no text and no navigation. The two
filters that do split on it have no caller anywhere in the overlay.

It has a trap worth knowing: a code missing from a collection does not come back empty, it comes back
as the **last entry** in that collection. So `Type="Achievement"` with a code that is not an action
draws some unrelated action's picture. A grant is therefore typed neither — any third value takes the
default branch Ubisoft wrote, which loads no artwork and renders the text correctly.

`GameCode` on a history row is parsed and never read, but a grant sends **`UPLAY`** anyway: that is
the client's own sentinel for something belonging to Uplay rather than to a game, skipped by name in
five places when building the game list, the supported-game list, the profile's game slider, the
bubble page and the carousel's action counters. `PlatformCode` and `PlatformName` are parsed and read
by nothing, so they are not sent.

**The `History` endpoint must answer with the ledger.** It used to answer empty on the grounds that
nothing recorded a history, which stopped being true when the ledger arrived: `BuyRewardCommand`
clears the client's history collection and repopulates it from that response, so after any purchase
the page went blank for the rest of the session.

## Dead ends and corrections

Recorded because each cost time and because two of them were asserted confidently before being
disproved.

**"The package is gone."** It is not. `static8.cdn.ubi.com` still serves it. The initial conclusion
came from searching only the disc and the local filesystem.

**"The paths are this server's invention."** Wrong. `/u/Uplay/Packages/1.0.1/` and
`/UplayServices/UplayFacade/ProfileServicesFacadeRESTXML.svc/REST/` are the retail paths; only the
hosts were ours. A docs change was made on the mistaken basis and then reverted.

**"Wayback has nothing."** Wrong, and asserted twice as a confirmed negative. The CDX query was
missing `matchType=prefix`; without it the API returns an empty result rather than an error. With it,
two captures appear: `Packages/1.5-Share-rc/Main.pkg` and `Packages/1.6-Share-rc/Main.pkg`, both from
28 Jan 2024, both manifests only — the payloads were never captured. **Lesson: always run a control
query against a URL known to be archived before trusting an empty CDX result.**

**"The CDN package is a stripped tombstone."** Wrong, and the most misleading of the four. The
reasoning was that `Main.feu` lacked `{userId}`, `FN_GetRewards`, `createUriFromTemplate` and
`g_uriTemplateList` while containing `old_gen_redirect.png`. In fact those identifiers belong to the
*disc-era* API, and the package contains a complete newer rewrite that replaced it —
266 classes including a full service layer and 91 UI pages. `old_gen_redirect.png` is one asset among
~110 and pairs with a `ContentUnavailablePage` class: a state the application can enter, not the
whole application. **Lesson: absence of an expected identifier is evidence of a different design at
least as often as it is evidence of removal.**

**The sunset theory generally. — REINSTATED. This entry was itself the error.**

It read: "`1.5-Share-rc` is byte-identical to its January 2024 capture, so it was never replaced
either. The `Last-Modified: 2024-04-18` on the 1.0.1 files is unexplained but is not evidence of
content replacement." Both sentences are now disproved, and the date is explained: **2024-04-18 is
the day the package was replaced.**

The package we mirror and serve is a **sunset build**. Three reads settle it:

1. `Main/Bitmaps/old_gen_redirect.png`, extracted from our own `Main.pkz.cpf`, is a Ubisoft **Club**
   screen — the post-2015 branding, a `club.ubisoft.com` wordmark and a QR code. None of that
   existed when this game shipped in 2010. It is pixel-for-pixel what the overlay renders on
   console.
2. `UplayContext.startup()` creates **13** event-to-command mappings. Its own symmetric teardown,
   `ReturnToGameCommand._unmapEvents`, destroys **24**. Whoever cut the bootstrap edited `startup()`
   and never touched the teardown.
3. The constant pools show the cut directly. Block 23 (`startup()`, pool at `0x131EB`, 158 entries)
   contains `mapEvent` and `BootstrapEvent` but **none** of `ICON_LIST_RETRIEVED`,
   `CallGlobalServiceCommand`, `GLOBAL_SERVICE_RETRIEVED`, `RetrieveHelpRootCommand`,
   `HELP_SERVICE_RETRIEVED`, `ConfigureViewsCommand`, `VIEWS_CONFIGURED`,
   `ConfigureCarouselCommand`, `UpdateEvent`, `TrackingEvent` or `TrackingCommand`. Block 241
   (`_unmapEvents`, pool at `0x98A12`, 132 entries) contains **all eleven**. The identifiers were
   deleted from one pool and left in the other.

So the overlay is not broken and we are not missing a response. It was **switched off on purpose**,
and it stops exactly where the redirect graphic is meant to be the last thing a player sees.

**Lesson, and it cuts against the entry above it.** The tombstone reading was rejected because the
package contains a complete 266-class application, and "a whole application is present" was taken to
mean "nothing was removed". Both are true at once: they shipped the entire app and severed its
bootstrap. **Presence of the machinery is not evidence that the machinery is wired up** — check the
edges, not the nodes.

The surviving teardown lists every mapping that was removed, so the original wiring is recoverable
verbatim rather than by guesswork. See `mainfeu-map.md` §6.1.

**Charset mismatch as the cause of the on-screen question marks.** `UPlay10/Localized/en-us.xml`
declares `encoding="utf-16"` while its bytes are 8-bit, and the disc's own localisation files are
genuinely UTF-16 — so the theory was plausible. It was wrong: the question marks are a literal
background graphic, `old_gen_redirect.png`, since confirmed by extracting it from the package and
comparing it against a photograph of the screen. It is the sunset redirect; see above.

**Disassembling for method 11's signature.** Scanning for `li rD, 0x78` across `EBOOT.elf` returns 388
sites, nearly all noise, because 0x78 is a common small constant. Locating the protocol registration
(`0x45481c`) was easy; recovering method IDs from it was not. The empty-reply experiment answered the
question in one run instead.

**Locating the overlay's setting reads.** Neither `lis`/`addi` pairs nor 32/64-bit pointer scans find
references to the settings strings, because the PPU uses TOC-relative addressing. A TOC-aware pass is
needed.

**Reading `UPlayBrowser.ppu.elf` with `strings`.** The single most expensive mistake in this whole
investigation. The binary stores its identifiers as UTF-16, because everything in it is
`Gear::GearBasicString<wchar_t>`. An ASCII search therefore returns nothing for names that are
plainly there, and that nothing was twice mistaken for evidence: first to mark the `uplay_` prefix
mechanism "unverified", then to diagnose a dead variable bridge and build a package patch to route
around it. Both were wrong, and the second cost a working theory, an implementation and a live test
run.

Search for both encodings. `strings -e l` will do it, or compare
`data.count(name.encode())` against `data.count(name.encode('utf-16-le'))`.

## Open questions

1. **Answered: `UPlayServiceCallGET` is issued.** The real overlay asked the Go server for its menu, and on
   2026-12-25 the Python server.
2. **Answered: the host takes `UPlayVar_WebServiceBaseUrl` from what we serve.** The menu request goes to that
   address.
3. **Answered: `CallGlobalServiceCommand` runs.** The menu is what it asks for, after the texts and the list of
   icons.
4. **Which `.feu` holds the disc-era client?** Presumed `UplayLinkApp.feu`, unconfirmed pending a
   BigFile reader.
5. **The two unresolved reward element names**, settleable by one capture of a live request.
6. **Whether `StartupFeuPage` can be redirected** without patching.

## Routes not yet taken

**The primary route: serve what the package-era client wants.** Nothing about its user interface is
missing -- the downloaded package is a complete application, and all 107 of its bitmaps, its fonts
and its 710 KB of compiled ActionScript are mirrored locally. This is the route that was taken, and both servers
answer the endpoints it calls.

**The fallback: recreate the disc-era client by hand.** The disc holds a complete REST client whose
API is recorded in full above, and this server already implements the server side of it. Building a
`Main` package around `UplayLinkApp.feu` would pair a client we understand with a service we control.

Three things make this a fallback rather than a plan:

- It needs a GEAR BigFile reader *and* writer.
- It rests on the unverified assumption that the 1.0.1 native host will drive that page as a start
  page.
- **It would not produce a store.** `UplayLinkApp` is an account-linking form: 24 bitmaps of input
  fields, dropdowns and panels. Only 13 of the store's 107 bitmaps exist on the disc, and all 13 are
  generic widgets. There is no carousel, reward tile or detail panel artwork to build a store from.

The earlier version of this section ranked these the other way round. That was a consequence of
believing the downloaded package was a stripped redirect stub, which it is not.

## Facebook

Not this. Facebook is RMC `0x79` (`ACBProxyGameProfile`), documented in
[`facebook.md`](facebook.md). The console never contacts Facebook. Both servers answer the protocol; the
handler of the Python server is `src/acb/services/project_legacy.py`.

### Why the login page's buttons do nothing

Confirmed live: a breakpoint on the `UplayUbiSignin` handler `0x14932c` never fires, nor do `0x2fdea8`,
`0x2fdb04` or the registration loop. The host never sees the command.

The cause is that **the link app has its own slot and we bypassed it.** Its six bridge commands --
`UplayGoToCreationPage`, `UplayValAccCreationInfo`, `UplayCreateUbiAccount`, `UplayUbiSignin`,
`UPlayLoadBrowser`, `ExitLinkApp` -- are registered by `0x145800`, reachable only through
`0x111918` from **boot sequencer step 8** (`0x169a88`), which is the step that launches the link app and
loads `UplayLinkApp/UplayLinkApp.feu` from its own configured path. Substituting that file into the
`Main.feu` slot renders the page without ever running step 8, so `Send("UplayUbiSignin", …)` looks up a
name that was never registered and is dropped in silence.

The main command set (`UPlayLoadMovie`, `UPlayPreloadPackage`, `UPlayServiceCallGET`/`POST`,
`UPlayDownloadFile`, `UPlayMessageBox`, `UPlayVar_*`) is registered unconditionally at startup from
`0xE3284`, and shares **no names** with the link-app set. That disjointness is the whole explanation.

How a console reaches step 8 at all:

```
step 4:  RVOS+0x8A nonzero -> 5,  zero -> 8      8 = link app
step 5:  RVOS+0x8B nonzero -> 6,  zero -> 8      6,7 -> 10 = browser
```

So the link app is what a console gets when it is **not** logged in. Ours is: `RVOS+0x8A` reads 1 and
`RVOS+0x84` reads 2. The console is on the browser road, and the login page we put on screen is one the
host had no intention of servicing. `RVOS+0x8B`, which decides step 5, has never been read.

`usrtoken` also forces this route -- `0x1693b8` puts steps 4 and 5 in the skip-list and sets
`[seq+0x4C] = 1` -- but it comes from argv, so it is not ours to set.

**`UPlayMessageBox` is usable now.** Its name is in the always-registered main set, raised by `0xE8B9C`
from `0x16E618`, which is slot 5 of vtable `0x4A93E0`, taking (title, message, captionButton,
quitBrowser). Nothing above has to be fixed first. Every experiment so far has produced a silent
spinner; this is the channel that turns silence into a readable failure.

### The entitlement channel already works

`Privileges.GetPrivileges` answers with whatever a principal has actually been granted -- see
[services.md](services.md#privileges-0x23) for the ten identifiers and the setting that grants them with
a new account; `python -m acb grant privilege` gives them to one player
([guide](players-and-accounts.md)), and `tools/grant.py` is for the database of the Go server only -- and the game honours them:
privilege 1004 unlocks Ezio's Helmschmied Drachen Armor, observed in game after granting the whole
catalogue for the test. The ids are the client's own `PlayerProgressionManager::KeyIDs` at `0x2234b08`.
Note 1008 is `Uplay`.

This is the same shape the Uplay rewards take: the server asserts, the game unlocks. Those arrive by a
different call, `UplayWin.GetRewards`, as codes `ACBREWARD02`-`ACBREWARD06`. It has answered `count=0`
in every session ever logged, because nothing has granted a reward via `tools/grant.py`.



## The account strip, and the avatar

The strip in the top right — avatar, player name, "Playing …", quote and unit balance — never draws,
and no server change can make it. **The MovieClip it lives in is not on the stage.**

`Main.feu` exports a sprite named `avatarPanelView` (character 593) and never places it. The root
timeline carries exactly seven `PlaceObject2` tags:

```
depth  1,  3,  5   three unnamed video containers   (chars 633, 630, 627)
depth  7           bgView                           (char 637)
depth  9           carouselContainer                (char 278)
depth 11           pagePanel                        (char 624)
depth 19           Splash                           (char 278)
```

Depths 13, 15 and 17 are vacant, and a scan of every placement in the file finds none of character
593. `UplayContext.mapInjections` still maps `_contextView.avatarPanelView` to the injection point
`avatarPanelContainer`, and `Injector.mapValue` stores a mapping whatever its value is, so
`AvatarPanel.container` is `undefined`. `init`, `appear`, `__set__icon`, `__set__userName`,
`__set__quote` and `__set__tokens` then all write through `undefined` — no error, no log, no render.
That silence is why this looked like a data problem for so long.

`bottomNavigationView` and `uPlayLogo` are missing the same way: mapped by name, never placed, and not
even exported. So the bottom button-prompt bar and the Uplay logo should be absent too — a prediction
worth checking on the console, because it is the cheapest test of whether the three were removed
together.

### What the strip would read, once it exists

| piece | where the client gets it | ours |
|---|---|---|
| units | `AccountBalance` at the **root** of the bootstrap, not inside `User` | already correct |
| quote | `Profile/UserProfileData[Field="quote"]/Value`, unescaped | read from `ubi_accounts.quote` |
| avatar | `Profile[avatar]/Value` → an **id** looked up in `Games/Common/iconList.xml` | read from `ubi_accounts.avatar`, seeded `9` at account creation |
| name | on PS3, `uplayVars.systemUserName`, and only when an `<ExternalAccount>` of type `psn` is present | already sent |
| game | `<UplayGames><Game><Code>` | already sent |

**The avatar value is an identifier, not a URL.** The overlay builds an icon collection from
`iconList.xml` and takes the image address from there. The bootstrap previously sent a constant `1`,
which is Major Joe Sheridan from R.U.S.E. — a real icon, correctly resolved, from the wrong game. `9`
is the Brotherhood Ezio and `0` the one from AC2. The art is not in our mirror but is still live on
Ubisoft's content host, so it mirrors itself on first request as long as `ACB_UPLAY_UPSTREAM` is set.

The quote was worse than wrong: the edit page stored it correctly and the bootstrap then overwrote it
with `""` on every boot, so setting a quote appeared to do nothing.

### Three PS3 gates, in the bytecode

Even on a stage that has the panel, this build suppresses most of the avatar on PS3. Each is a test of
`platform == "PS3"` that skips the work:

- `AvatarPanelMediator._onCarouselReady` — skips `__set__icon` entirely, so **the picture is never
  requested on PS3**.
- `AvatarPanel.appear` — skips the image fade-in, leaving the plate transparent and 156 px out of
  place; `showQuote()` is *not* skipped.
- `ProfileDetailPage._setupAvatar` and `ChangeQuotePage._setupAvatar` — return before loading.

So the retail PS3 strip is background, name, "Playing …" and units, with the quote arriving after the
first navigation and no avatar picture at all. Expecting one there is expecting something this build
does not do on this platform.

### Choosing an avatar: the page exists and is hidden from PS3 on purpose

This is not the Shop and Share case, where the pages were never built. Both routes are mapped —
`/profile/changeIcon` and `/profile/changeIcon/:icon` — and both view symbols, `ImagesList` and
`IconDetailPage`, are exported and complete. `IconDetailPage` posts
`<Field>Avatar</Field><Value>{id}</Value>`, which is exactly what our profile route already stores.

The only link to it is one entry in the package's `config.xml`:

```xml
<item platforms="pc,xbox360">
   <id>SubMenu_ChangeIcon</id>
   <url>/profile/changeIcon</url>
</item>
```

`OpenProfileCommand` filters each item on that attribute, and the test is: no attribute → include;
attribute containing the platform → include; attribute present and not matching → skip.
`UPlayVar_Platform` is `PS3`, `"PC,XBOX360".indexOf("PS3")` is `-1`, and the row is never added.
`platforms` is read in exactly one place in the whole file, and `SubMenu_ChangeIcon` is the only item
that carries it — the attribute exists to hide this one row on PS3. The locale table nonetheless ships
`SubMenu_ChangeIcon` = "Change Icon" and an unused `SubMenu_ChooseIcon` = "Choose Icon".

## The theme is the one reward that installs

`ACBREWARD01`, the Assassin's Creed Brotherhood theme, is not an in-game unlock. It is a `.p3t` the
console installs, and it travels a pathway none of the other six touch. Two fields switch it on:

- **`RewardTypeName` must read `Downloadable`.** This is a boolean wearing a label's clothes. The
  overlay tests it at four sites in `RewardDetailPage`, always case-insensitively against that one
  literal, and it groups nothing. With it, a purchased reward gets a Download button and installs the
  moment the purchase succeeds; without it the page falls into back-only mode — which is exactly the
  missing button.
- **`DownloadSpecifications/RewardDownloadSpecification/Localisation` must carry
  `ondisk://media/theme/acbtheme.p3t`.** The element was previously absent from the bootstrap reward
  altogether, so `purchaseUrl` was `undefined`.

**Nothing is fetched.** `DownloadRewardCommand` strips the `ondisk://` prefix and calls the native
bridge as `UplayInstallTheme`, which reads the file off the disc and hands it to
`cellGameThemeInstallFromBuffer`. No route of ours is involved, and the path is relative to
`/dev_bdvd/PS3_GAME/USRDIR/` — the file is there, 7,445,280 bytes, magic `P3TF`.

The prefix must be lower case. The page folds case before deciding whether to draw the button, but the
command that acts on the press does a raw `indexOf`, so `OnDisk://` would draw a button and then route
the press to the PlayStation Store.

**Echoing the type to the game is safe.** The same catalogue field feeds `UplayWin.GetRewards`, but
`EBOOT.elf` contains no reward type name at all — not `Downloadable`, `Theme`, `Single Player` or
`Bonus Location` — and compares reward *codes*, of which it carries `ACBREWARD02` to `06`. The lone
`Downloadable` in that binary is a substring of the Scaleform key `IsDownloadableContentEnabled`, and
it has no code reference as a string in its own right.

### The ceiling, stated plainly

RPCS3 implements `cellGameThemeInstallFromBuffer`: it checks the `P3TF` magic and writes the file to
`/dev_hdd0/theme/<TITLEID>_<sha256>.p3t`. So the button appears, the purchase auto-installs, and the
real success message is shown. **But RPCS3 has no XMB and nothing consumes `/dev_hdd0/theme`, so the
theme is never rendered.** What this buys is a correct and complete pathway with an inert file at the
end of it. That is worth having and worth being honest about.

### What must not be marked Downloadable

`ACBREWARD07`, the Da Vinci Disappearance, is the other non-unlock, and in retail it was almost
certainly `Downloadable` with a PlayStation Store SKU rather than an `ondisk://` path. **Do not mark
it.** On a successful purchase the page calls the download handler unconditionally for any
`Downloadable` reward, and a location that is not `ondisk://` routes into `getPS3SKUInfo` →
`sceNpCommerce2`, which cannot answer here — and the overlay arms no timeout anywhere in this build.
Left as it is, it stays in back-only mode, which is inert and safe. A test asserts that the type and
the location always agree, and that any location is an `ondisk://` one.

## The "Coming Soon" caption

The Shop and Share carousel panels displayed **"Visit us at Uplay.com"** where they should have said
**"Coming Soon"**. Nothing was broken: that is genuinely what Ubisoft's own locale table says.

The chain, read from the decompiled `Main.feu`:

1. `ConfigureCarouselCommand._init` sets `commingSoonText` (sic) on **every** carousel item, before it
   tests activation, from `locale.getValue("Carousel_comingsoon")`.
2. `CarouselItem._refresh`, for an item with `<activated>0</activated>`, attaches a
   `CarouselMenuCaption` row carrying that string and shows the grey overlay.
3. `CarouselMenuItem.__set__label` writes it to the text field verbatim — there is no second lookup.
4. `Locale.getValue` returns the key itself on a miss and logs it. The panel showed real prose, so the
   lookup **hit**. This was never a fallback.

`Carousel_comingsoon` resolves from `/UPlay10/Localized/<locale>.xml`, which is ours — the disc's own
table (`uPlayBrowserLng_en-US.xml`, handed over by the native host as `UPlayVar_StrXML`) carries no
`Carousel_*` key at all, and the remote file is loaded second and overwrites regardless. In the retail
file the entry reads:

```xml
<t id="42"   name="Carousel_comingsoon"  text="Visit us at Uplay.com" />
<t id="6238" name="Carousel_comingsoon2" text="Coming Soon" />
```

**The string we want is already there, one line below, and nothing ever asks for it.** `comingsoon2`
appears nowhere in `Main.feu` in any encoding. Ubisoft wrote it and never wired it up.

So the fix is a caption rewrite. In the Python server `python -m acb overlay build` does it once, in the copy
that it makes (`src/acb/overlay/build.py`). In the Go server it is in `Content.transform`, alongside the package and manifest rewrites and
for the same reason: `runtime/assets/uplay/content/` is a cache of somebody else's data, re-fetched when
absent, so an edit made in place is both invisible and impermanent. The pattern is anchored on the
closing quote of the name so that `Carousel_comingsoon2` beside it is left alone — which is what the
test asserts, since a pattern that matched both would look correct against the retail file, where the
two values happen to agree.

Shop and Share differ in `config.xml` — Shop has two sub-items, Share has none — but not in anything
that reaches the screen: `CarouselItem.addMenuItem` returns immediately when the item is deactivated,
so both take the identical caption branch.

## How a Uplay action completion reaches the server

**The game reports it, on `UplayWin` method 9**, and this was previously written up here as a read.
That was wrong, and the correction matters because it is the whole mechanism.

**The action codes are the literal strings `"1"`, `"2"`, `"3"` and `"4"`.** `EBOOT.elf` builds the
command line it launches the Uplay overlay with out of a run of adjacent string constants at
`0x1c6ab20`:

```
"1"  "2"  "3"  "4"  "-actionscompleted=\""  ","  "\""  " -lng=%s"
" -gameid=%s"  "d2f9d73de80e4e10971ff979e9d25649"  " -gamecode=%s"  "ACB"
```

Four codes, a separator and a pair of quotes to join them with, and a language. Method 9 carries
exactly that pair — a list of those codes and a culture name — and the one body ever captured is
`["1"], "en-US"`. Four codes is also exactly how many Uplay actions this title has.

**Why the earlier reading was wrong.** The grounds for calling it a read were that the call fires on
every boot, in the same place in the sequence, on a save where nothing new had been completed, always
with the same code. None of that distinguishes a read from a **catch-up sync**: actions can be
completed offline, so a client has to re-announce its whole completed set at every login, and
re-announcing an unchanged set looks precisely like this. The remaining objection — that `"1"`
matched no action code in the catalogue — was worse, because the codes in that catalogue were this
project's own invention rather than anything Ubisoft shipped.

The server records what the report carries. The same codes arrive every login, so each action is paid once.
The log has an `account.action_completed` for each that was new.

`runtime/assets/uplay/catalog.json` has been corrected to carry the real codes. **Which number is
which action is not established** — the four are numbered in the order they already sat in, which is
a guess — and the names, descriptions and awards in that file remain invented.

### Observed at last: `SetActionCompleted`, method 8

**2026-08-25.** A player completed a first-time Uplay action in single player and the call finally
arrived:

```
call=UplayWin.method8  body=020031000600656e2d555300
                              ^ "1"      ^ "en-US"
```

An action code and a culture, one code and not a list. That is the real-time report -- the game
saying "this was just earned" at the moment it happens -- as distinct from method 9, which
re-announces the whole completed set at every login. Both exist, and both are now answered.

Until this call was seen, this server returned an RMC error for it. **That did not crash anything**,
and an earlier note here guessed it might. The log settles it: the game carried on and made a normal
`SinglePlayerStats.WritePlayerStats` call on the same connection two minutes later. The 70 logins in
that session are not reconnections either -- 68 of them are `principal=105 player=Tracking`, the
telemetry pseudo-user re-logging on an exact sixty-second cadence, by design. Only two are the player.

**It does not tell us which action `"1"` is.** A first reading here claimed it confirmed
`catalog.json`'s positional guess, on the grounds that the player was completing the first sequence.
They were not -- they were still partway through it. So `"1"` is something earned *during* sequence
one, which is the one thing it cannot be if the catalogue's first entry ("complete the first
sequence") is right. The mapping from code to action is still unknown, and is now known to be wrong
for that entry.

The reply is a single `UplayAction`, the same element the list methods repeat without the list
header, answered with the named action marked completed. An unknown code is still answered rather
than refused: the catalogue's action *names* are this project's invention and only the codes are
recovered, so a code we do not carry is likelier to be a gap here than a fault in the client.

### What is still unobserved

The overlay's `SetAchievementCompleted` over REST, still at zero calls. Now that the game reports
completions over RMC, that path may simply be the PC one and never fire here.

## The overlay's identity, decoded — 2026-08-25

**The overlay never sends one, it was never stubbed, and the credential it holds is discarded.** This
had been the standing question behind two consoles serving each other's profiles, and it is now read
out of the AS2 bytecode rather than argued from absence.

**`UplayUserId` is a compile-time constant.** Three writes exist in the whole SWF and all three write
that same literal: `StartupServiceCallManager`'s class initialiser
(`userId = "UplayUserId"`, straight-line and unconditional), `testing.Main.onStartupServiceCall`
setting `BootstrapService.userID`, and the `BootstrapService` constructor storing that argument.
`BootstrapService.send` concatenates `baseURL + userID + "/" + platformCode + "/" + gameCode + "/" +
culture`. **No fourth write exists** -- nothing derives it from a response, a host variable or a
build flag.

**There is no disabled or bypassed authentication path.** No `stub`, `offline`, `bypass`, `dummy` or
build-flag conditional anywhere near it; the write is unconditional straight-line code. The `bypass`
and `Dummy*` strings in `UPlayBrowser.ppu.elf` are a title-server lookup flag and stock Quazal
placeholder credentials -- the Rendez-Vous account name and password are placeholders *by design*
because the real credential is the PSN ticket.

So the sunset build did not remove this. **The retail backend resolved the caller from the session
its own Rendez-Vous login established** -- `JobBackEndServicesLogin::Authenticate`, `TicketManager`,
`KerberosAuthentication` -- and the Flash was written against that assumption.

**The overlay does hold an identity, and drops it.** `UplayVarDelegate` pulls host variables into
`UPlayVarObject`, among them `UPlayVar_LoginToken` and `UPlayVar_UbiPassword`. Each is **written
once and read never**. The host really does supply the token: `UPlayBrowser.ppu.elf`'s launch
parameter table maps `usrtoken` to `LoginToken`. There is no `UPlayVar_UserId` at all. Separately,
`UsersDelegate.doUserParse` calls `UserObject.__set__userId` -- the server's real user id **is**
parsed out of the `FN_GetUser` reply and stored -- and nothing ever copies it back into
`StartupServiceCallManager.userId`.

**`{userId}` is nonetheless a real template token.** `g_uriTemplateList` keys templates by `FN_*`
name and `createUriFromTemplate` / `replaceTemplateWithValue` fill `{userId}` exactly as they fill
`{platformCode}`, `{cultureName}`, `{gameCode}`, `{sortExpression}`, `{maximumRows}`,
`{startRowIndex}` and `{accountType}`. It is a variable whose only assignment is a literal. That is
why this server still accepts a real identifier in that position rather than rejecting the path.

### What follows for this server

Patching the Flash to send an identity would be **adding** a mechanism, not restoring one, so the
package stays untouched. The channel to use instead is the one the client already honours:
`UPlayVar_WebServiceBaseUrl` is a host variable the Flash *does* read and prefix onto every request,
this server issues it from `internal/onlineconfig`, and the overlay demonstrably carries extra path
segments through it -- the project's own `uplay-probe` marker is injected there and comes back on
every request. Every online config fetch carries a PSN ticket, so the identity is in hand at exactly
the moment the base URL is minted.
