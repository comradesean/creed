# Complete map of the package-era `Main.feu`

Source: `/tmp/claude-1000/-mnt-f-ClaudeHole-acb-server/774326f2-d34f-4031-9083-9bbac53a7c91/scratchpad/Main.feu.as`
(23,453 lines; 267 AVM1 constant-pool blocks; 244 named classes).
Class→line index written to `class_index.txt` in the same directory.

Every claim below is tagged **[READ]** (read from the decompiled code / raw bytecode, with line
numbers) or **[INFER]** (reasoned, not directly read). Where a claim was checked against the raw
bytecode rather than the decompiler's rendering, it is tagged **[READ-BYTECODE]**.

---

## 0. Provenance of the artefact

- **[READ]** `main/Main/Main.feu` (710,244 bytes, md5 `e19130e8a5a6af1dbd13739623eb5965`) is byte-identical
  to `final/out/Main/Main.feu` and `rt/out/Main/Main.feu`.
- **[READ]** That exact byte sequence is embedded inside `uplay/Main.pkz` (= `Main.pkz`, 2,783,601 bytes)
  at offset **5816** (verified by substring search). So the page inside the served package *is* the page
  decompiled here.
- **[READ]** `main/Main/config.xml` carries `<versionName>Help 0.2</versionName>` and empty
  `<version/>`, `<titleID/>`, `<platform/>`, `<webServiceBaseUrl/>`, `<loginToken/>` — i.e. all the
  standalone-mode values are blank; only in-browser mode is usable.
- **[READ]** No other `.feu` on disk (`UplayLinkApp`, `Splash`, `StartLoadingPage`, `connecting`)
  contains a single `mapEvent(` call, or the string `ICON_LIST_RETRIEVED`. **`Main.feu` is the only
  file that contains the MVCS application.**
- **[READ]** `uplay/1.5_Main.dat` / `Main15.dat` (2,854,398 bytes) and the `.cpf` files yield **0**
  AVM1 constant pools to the scanner — they are still compressed/packed and were *not* examined.
  **[INFER]** They may contain a different (later) `Main.feu`. See §6, action item A.

---

## 1. The complete bootstrap trace

### 1.0 Frame-0 preamble (lines 3–22) **[READ]**

Before any class runs, the root timeline does:

```
url     = doGetVarsParse(SendToBrowser.getVariable("UPlayVar_WebServiceBaseUrl","_root.strUPlayVar_TMP"))
version = doGetVarsParse(SendToBrowser.getVariable("UPlayVar_Version","_root.strUPlayVar_TMP"))
if (url.split("://")[1].toUpperCase().indexOf("UAT") == 0) {
    browser_mc.swapDepths(1046002); browser_mc.browser_txt.text = "BROWSER V. " + version;
    ui_mc.swapDepths(1046003);
} else { browser_mc._visible = false; ui_mc._visible = false; }
var context = new uplay.UplayContext(this);
```

**[READ]** The on-screen version overlays only appear if the host part of `UPlayVar_WebServiceBaseUrl`
*begins* with `UAT` (case-insensitive). This is a free diagnostic: serving
`http://uat<something>/...` as the web-service base URL makes the overlay print the browser version
on screen. **[INFER]** Useful smoke test that the SWF really is running and really is reading our vars.

### 1.1 `UplayContext` construction & `mapInjections()` (lines 1346–1413) **[READ]**

- `imageLoaderType = 2` is set in the constructor (line 1348) — this global selects
  `VideoImageLoader` (Bink moving thumbnails) everywhere images are loaded.
- Log level is set to `DEBUG` with a single `LogTracePublisher` (lines 1358–1359) →
  everything goes to `trace()`. **[INFER]** on PS3 that surfaces on the TTY / RSX log; the owner
  should be able to read every `LOG.*` string quoted in this document from the console log.
- Registers singletons: `Config`, `Controller`, `SoundController`, `CarouselObject`,
  `ActionCollection`, `GameCollection`, `IconCollection`, `Locale`, `RewardCollection`,
  `UserHistoryCollection`, `UserObject`, `UplayVarObject`, `help.Help` (1362–1375).
- Hides `pagePanel` (1386). **Nothing hides the carousel container.**
- Line 1376 sets `_visible = false` on `avatarPanelView` and hides **nothing**, because no instance of
  that name exists on the stage — see the account-strip note below. It writes a property onto
  `undefined` and is silently discarded, as is the `mapValue` on 1377 that follows it.

> **The account strip cannot draw in this build.** `avatarPanelView` is exported (character 593) and
> **never placed**: the root timeline has seven `PlaceObject2` tags — `bgView`, `carouselContainer`,
> `pagePanel`, `Splash` and three unnamed video containers — at depths 1, 3, 5, 7, 9, 11 and 19, with
> depths 13, 15 and 17 vacant. No placement of character 593 exists anywhere in the file, and nothing
> `attachMovie`s it. `AvatarPanel`'s injected container is therefore `undefined`, and `init`, `appear`,
> `__set__icon`, `__set__userName`, `__set__quote` and `__set__tokens` all write through it without
> error. `bottomNavigationView` and `uPlayLogo` are missing the same way — mapped by name in
> `mapInjections`, never placed, never exported at all.
- Builds `URLMap`, `PageManager`, `Alert`, `PageTitleLabel`; registers 20 URL patterns (1394–1412).

### 1.2 `UplayContext.startup()` (lines 1415–1433) **[READ]**

```
LOG.info("[startup]")
_contextView.Splash.attachMovie("FirstLoadingPanel","_mcLoadingPage",1)
_messageBox = new UplayMessageBox(...)
commandMap.mapEvent(ContextEvent.STARTUP,              RetrieveBrowserLocalizationCommand, ..., true)
commandMap.mapEvent(BROWSER_LOCALIZATION_RETRIEVED,    RetrieveConfigCommand,              ..., true)
commandMap.mapEvent(BROWSER_LOCALIZATION_RETRIEVED,    PreparePromptsCommand,              ..., true)
commandMap.mapEvent(CONFIGURATION_COMPLETED,           ConfigureSplashPage,                ..., true)
commandMap.mapEvent(CONFIGURATION_COMPLETED,           RetrieveUplayVarsCommand,           ..., true)
commandMap.mapEvent(UPLAY_VARS_RETRIEVED,              RetrieveRemoteLocalizationFileCommand,..., true)
commandMap.mapEvent(REMOTE_LOCALIZATION_RETRIEVED,     RetrieveIconListCommand,            ..., true)
commandMap.mapEvent(NavigationEvent.EXIT,              UserQuitCommand,                    ..., false)
commandMap.mapEvent(NavigationEvent.BACK,              GoToPreviousPageCommand,            ..., false)
commandMap.mapEvent(NavigationEvent.SHORTCUT,          OpenShortcutCommand,                ..., false)
commandMap.mapEvent(NavigationEvent.PAGE_READY,        ShowPageLabelCommand,               ..., false)
commandMap.mapEvent(MessageBoxEvent.BROWSER_NOTIFICATION, ShowBrowserNotificationCommand,  ..., false)
commandMap.mapEvent(NavigationEvent.BROWSER_EXIT,      ReturnToGameCommand,                ..., true)
dispatchEvent(new ContextEvent(ContextEvent.STARTUP))
```

**That is the entire mapping table. Thirteen mappings. The chain ends at
`REMOTE_LOCALIZATION_RETRIEVED → RetrieveIconListCommand`.** See §6.1 — this is the finding.

### 1.3 Step-by-step, with every non-dispatching exit

#### Step 1 — `RetrieveBrowserLocalizationCommand` (20293–20312) **[READ]**
- Injects `Locale`.
- `new XML(); ignoreWhite=true; parseXML(SendToBrowser.getVariable("UPlayVar_StrXML"))`
  — note: **no** `"_root.strUPlayVar_TMP"` second argument here, unlike every other `getVariable`.
- `locale.addValue(xml, false)` → in *local* mode `Locale` reads `attributes.enum → attributes.value`
  (per `Locale` at 8686–8739).
- `LOG.info("Browser localization file retrieved.")`, then dispatches
  `BROWSER_LOCALIZATION_RETRIEVED`.
- **Non-dispatching exits: none.** It dispatches unconditionally, even if the XML was empty or
  unparseable. **[INFER]** A garbage `UPlayVar_StrXML` therefore produces a silently empty
  boot-time string table, whose only symptom is `Locale.getValue` returning the key back and logging
  `"Localization : no matches found for key <key>"`.

#### Step 2a — `RetrieveConfigCommand` (20351–20381) **[READ]**
- `_configData = new XML(); ignoreWhite = true; onLoad = _onConfigDataLoaded; load("config.xml")`
  — a **plain Flash `XML.load` of a relative path**, not the native bridge, not `ExternalFile`.
- `_onConfigDataLoaded(success)`:
  - **`if (!success) goto 948DA` — jumps clean over the parse, the log and the dispatch.
    NO log line, NO alert, NO `CONFIGURATION_COMPLETED`. SILENT DEATH #1.**
  - On success: `config.parse(_configData)`; `LOG.info("Fire v. " + System.capabilities.version)`;
    **`config.inBrowser = 1` — hardcoded, unconditionally overwriting whatever `config.xml` said**
    (line 20372); writes `"UI V. [<version>] <versionName>"` into `version.ui_txt.text`;
    dispatches `CONFIGURATION_COMPLETED`.
- **[INFER]** Because `inBrowser` is forced to 1 here, every later `if (!config.inBrowser)` branch in
  the bootstrap is dead code. The three `LOG.fatal("no method currently exists to load remote
  localization file in the Flash player !")` paths can never be reached.

#### Step 2b — `PreparePromptsCommand` (20404–20407) **[READ]**
- Sets `alert.width = 1280; alert.height = 720`. Dispatches nothing (terminal by design).

#### Step 3a — `ConfigureSplashPage` (20431–20436) **[READ]**
- Instantiates `SplashPage`, `init(contextView.Splash, controller)`, maps it as a singleton.
  Dispatches nothing (terminal by design). **The splash is only ever hidden by
  `ConfigureCarouselCommand._onCarouselLoaded` (22473–22476).**

#### Step 3b — `RetrieveUplayVarsCommand` (20460–20505) **[READ]**
- `LOG.info("Retrieving uplay vars...")`.
- `if (!config.inBrowser)` → the config-file branch (dead, see above). The browser branch issues
  **13 `Get` bridge reads** (see §4), each wrapped in `_parseReturnedValue` which XML-parses the
  returned string and returns `firstChild.nodeValue`:

  | UplayVarObject field | browser variable |
  |---|---|
  | `titleId` | `UPlayVar_TitleId` |
  | `platform` | `UPlayVar_Platform` |
  | `gameLanguage` | `UPlayVar_GameLanguage` |
  | `culture` | *derived*: `gameLanguage.substr(0, indexOf("-")+1) + SendToBrowser.getPlatformLocale()` |
  | `loginToken` | `UPlayVar_LoginToken` |
  | `webServiceBaseUrl` | `UPlayVar_WebServiceBaseUrl` |
  | `valGameCode` | `UPlayVar_GameCode` (`.toUpperCase()`) |
  | `dynContentBaseUrl` | `DynContentBaseUrl` |
  | `systemUserName` | `UPlayVar_SystemUserName` |
  | `userPassword` | `UPlayVar_UbiPassword` |
  | `secureDynContentBaseURL` | `UPlayVar_DynContentSecureBaseUrl` |
  | `version` | `UPlayVar_Version` |
  | `downloadServiceUrl` | `DownloadServiceUrl` |

- **Non-dispatching exits: none.** Both branches converge on the dispatch at 20495.
- **[READ]** `culture` is `<lang->` + `getPlatformLocale()`. For `gameLanguage = "en-US"`,
  `indexOf("-") = 2`, so `substr(0,3) = "en-"`, giving `"en-" + <platform locale>`, e.g. `"en-US"`.
  **[INFER]** If `getPlatformLocale()` returns `""` (bridge miss) the culture becomes `"en-"` and
  every service URL below it is malformed.
- **[READ]** `UplayVarObject` (8297–8317) also carries prototype constants never fed from the bridge:
  `valMaximumRows = 500`, `valStartRowIndex = 0`, `valAccountType = "UplayPoint"`,
  `valSortExpression = undefined`.

#### Step 4 — `RetrieveRemoteLocalizationFileCommand` (20528–20562) **[READ]**
- `LOG.info("Retrieving remote localization file...")`.
- `_askAndLoadXML()` builds `"/UPlay10/Localized/" + uplayVars.gameLanguage.toLowerCase() + ".xml"`
  and fetches it with `new uplay.net.ExternalFile(url, true)` → i.e. **through the native downloader**
  (`HTTPPipe` → `SendToBrowser.downloadFile`), not through Flash.
- LOADED → `locale.addValue(fileReference, true)` (remote mode: `attributes.name → attributes.text`)
  → dispatches `REMOTE_LOCALIZATION_RETRIEVED`.
- **FAILED → `LOG.fatal("Could not retrieve remote localization file")` +
  `alert.show(Alert.BROWSER_LOCALIZED_FATAL_ERROR)` → NO dispatch.** Not silent — a modal,
  non-cancellable "Error / StartupError / Exit" popup appears (see §5).
- **[READ, via `ExternalFile` 4851–4971]** `_onXMLLoaded(success, cachedURL)` **ignores its `success`
  argument entirely** and dispatches `LOADED` regardless. A 200 response containing garbage still
  advances the chain with an empty locale table.

#### Step 5 — `RetrieveIconListCommand` (20585–20644) **[READ]**
- URL is the hardcoded literal `"/Games/Common/iconList.xml"`, fetched via `ExternalFile`.
- LOADED → `_data = new XMLSA(fileReference)`; `buildIconCollection()` reads, for each `<icon>`:
  `attributes.id` (→ Number), `attributes.name` (→ locale key `"Icon_name_" + name`),
  `attributes.imageUrl`, `attributes.smallUrl`, `attributes.iPhoneUrl`, `attributes.game`;
  then dispatches `ICON_LIST_RETRIEVED`.
- **FAILED → `LOG.warn("IconList Loading Failed !")` only, NO dispatch, NO alert. SILENT DEATH #2.**
- Note it also nulls `iconCollection`, `config` and `locale` on its own instance in the shared
  cleanup tail (20619–20621) — harmless, the command is one-shot.

#### Step 6 — `ICON_LIST_RETRIEVED` → **nothing at all.** **SILENT DEATH #3 — the real one.**
See §6.1.

### 1.4 The never-reached remainder of the chain (still fully present in the file)

#### `CallGlobalServiceCommand` (20937–21292) **[READ]**
- `execute()` builds a `BootstrapService`, subscribes **only** `ServiceEvent.COMPLETE` and
  `ServiceEvent.ON_TIMEOUT` (20949–20950), and calls it.
- `_onStartupUserCallComplete(ev)` (20954–20972):
  - `COMPLETE` **and** `data != null && data != undefined && data != ""` → `_parseData(data)` +
    dispatch `GLOBAL_SERVICE_RETRIEVED`.
  - `COMPLETE` with null/undefined/empty body → falls to the cleanup tail. **No log. SILENT.**
  - `ON_TIMEOUT` → jumps straight to the cleanup tail. **No log. SILENT.**
  - `ServiceEvent.FAILED` is **never subscribed**, so a non-200 / empty response (which `Service`
    turns into `FAILED`, see §3) reaches **no listener at all**. **SILENT HANG.**
- `_parseData` → `new XMLSA(xml)` then `_buildActionCollection`, `_buildUserHistoryCollection`,
  `_buildRewardCollection`, `_buildGameCollection`, `_buildUserObject`, `_retrieveAction`,
  `_retrieveReward`. Exact response elements read: see §3.1.

#### `RetrieveHelpRootCommand` (21348–21498) **[READ]**
- Scans `config.carouselXML` for an `<item>` whose `<id>` upper-cases to `"HELP"`; if its
  `<activated>` is `"0"`, logs `"Help is deactivated in config.xml. Skipping help service call."`
  and dispatches `HELP_SERVICE_RETRIEVED` — **but the loop then continues and the code still falls
  through to the service call at 21362.** The help service is therefore called unconditionally.
  (Shipped `config.xml` has `<activated>1</activated>` for Help anyway.)
- Subscribes COMPLETE / FAILED / ON_TIMEOUT and calls `HelpService` with `sectionDepthLevel = 2`.
- `_onSuccess` → parses `SectionClient` nodes (skipping `MenuTypeId == "2"` at the top level),
  sets `help.available = true`, dispatches `HELP_SERVICE_RETRIEVED`.
- **`_onError` → `LOG.error("RetrieveHelpRootCommand::error")`, `help.available = false`,
  `LOG.error("\t" + event.data)`, `_clearService()` — NO dispatch. Chain dies.**
- **`_onTimeout` → `LOG.error("RetrieveHelpRootCommand::timeout")` only — NO dispatch, and it does
  not even call `_clearService()`. Chain dies.**
- **[INFER]** This is the *second* wall. Even after `ICON_LIST_RETRIEVED` is wired up, a missing or
  non-200 `getHelpSections` response stops the boot dead here, with only those two log lines.

#### `ConfigureViewsCommand` (21521–21540) **[READ]**
- `LOG.info("configuring views...")`; instantiates `Carousel` (+`CarouselMediator`),
  `AvatarPanel` (+`AvatarPanelMediator`), `BottomNavigationManager` (+`BottomNavigationMediator`),
  `UplayIcon`; dispatches `VIEWS_CONFIGURED`. **No non-dispatching exit.**

#### `ConfigureCarouselCommand` (22307–22488) **[READ]**
- Attaches `"SectionDescription"` at (630,580); reads `config.carouselXML`.
- `_injectHelpData` rewrites the Help item's `<activated>` to `"1"`/`"0"` from `help.available`, and
  when available injects `<item><id>Menu_HintsAndTips</id>…<url>/{CURRENT_GAME}/hints_and_tips</url>`
  and (only when `imageLoaderType != 2`) `Menu_Walkthrough → /{CURRENT_GAME}/walkthrough`.
  **[READ]** `imageLoaderType` is 2 (line 1348), so **Walkthrough is never added on this build**.
- Builds a `CarouselItem` per `<item>`, `{GAME}` → `valGameCode`, `{CURRENT_GAME}` → `valGameCode`;
  binds `{accomplished_actions}`, `{bought_rewards}`, `{account_balance}` to the bindable counters;
  logs `LOG.debug("empty data^")` for items with no `<data>`.
- `carousel.load()`; on `CarouselEvent.LOADED` → **`splashPage.hide(); splashPage.destroy()`** —
  the only place the splash is ever removed. On `READY` → gives the carousel focus.
- **[INFER]** If any carousel background image fails to download, whether `CarouselEvent.LOADED`
  still fires depends on `Carousel._watchItemsLoaded` (3445–3857); if it does not, the splash stays up
  forever with no log. Not verified in detail.

### 1.5 Summary table — every non-dispatching exit in the chain

| # | Command | Condition | Log emitted | Alert |
|---|---|---|---|---|
| 1 | `RetrieveConfigCommand._onConfigDataLoaded` | `success == false` (config.xml load failed) | **none** | none |
| 2 | `RetrieveRemoteLocalizationFileCommand._onBrowserRequestLoaded` | `ExternalFileEvent.FAILED` | `LOG.fatal("Could not retrieve remote localization file")` | **BROWSER_LOCALIZED_FATAL_ERROR** |
| 3 | `RetrieveIconListCommand._onBrowserRequestLoaded` | `ExternalFileEvent.FAILED` | `LOG.warn("IconList Loading Failed !")` | none |
| 4 | *(no command)* | `ICON_LIST_RETRIEVED` dispatched, **no mapping exists** | **none** | none |
| 5 | `CallGlobalServiceCommand._onStartupUserCallComplete` | `COMPLETE` with `data` null/undefined/`""` | **none** | none |
| 6 | `CallGlobalServiceCommand._onStartupUserCallComplete` | `ON_TIMEOUT` | **none** | none |
| 7 | `CallGlobalServiceCommand` | `ServiceEvent.FAILED` (status ≠ "200" or empty body) — **not subscribed** | `Service.LOG.info` is *not* reached; `Service.parseError` may raise FATAL_ERROR (§3.2) | conditional |
| 8 | `RetrieveHelpRootCommand._onError` | `ServiceEvent.FAILED` | `"RetrieveHelpRootCommand::error"` + `"\t" + data` | none |
| 9 | `RetrieveHelpRootCommand._onTimeout` | `ServiceEvent.ON_TIMEOUT` | `"RetrieveHelpRootCommand::timeout"` | none |
| 10 | `ConfigureCarouselCommand` | carousel never fires `LOADED` | none | none (splash stays) **[INFER]** |

---

## 2. Login, accounts and sessions

### 2.1 `SendToBrowser.uplayUbiSignin` — **confirmed dead in this file**

- **[READ]** Defined at lines 3264–3267:
  `function (textStrEmail, textStrpassword) { Send("UplayUbiSignin", email, password); }`
- **[READ]** Exhaustive grep of every `SendToBrowser.<method>` call site in the file (all 51 raw
  `Send`/`Get`/`Set` opcodes plus every `uplay.browser.SendToBrowser.` reference outside the class
  body at 3070–3302) shows **zero** callers. Also zero occurrences of the bare identifier
  `uplayUbiSignin` outside its own definition.
- **Verdict: CONFIRMED.** `uplayUbiSignin` is defined and never invoked from `Main.feu`.

### 2.2 The other account-creation bridge calls — also dead **[READ]**

Defined, never called from this file:

| Method | Line | Bridge message |
|---|---|---|
| `uplayGoToCreationPage` | 3260–3263 | `UplayGoToCreationPage` |
| `uplayUbiSignin` | 3264–3267 | `UplayUbiSignin` |
| `uplayCreateUbiAccount` | 3268–3271 | `UplayCreateUbiAccount` |
| `uplayUbiAccountValidateInfos` | 3272–3275 | `UplayValAccCreationInfo` |
| `uPlayLoadBrowser` | 3276–3279 | `UPlayLoadBrowser` |

**[INFER]** These are the account-creation / sign-in flow of the *outer* Uplay link application
(`UplayLinkApp.feu`), shipped in the shared `SendToBrowser` class but only exercised from that other
page. `Main.feu` is the post-login browser page.

### 2.3 Where "the user is already authenticated" is encoded

There is no login gate in this file. The assumption is encoded in three places:

1. **[READ]** `RetrieveUplayVarsCommand` line 20469 reads `UPlayVar_LoginToken` into
   `uplayVarObject.loginToken`, and line 20474 reads `UPlayVar_UbiPassword` into
   `uplayVarObject.userPassword`. **Grep over the whole file shows both fields are *written and never
   read*** (only lines 20469/20486 and 20474/20492, both assignments). The page captures the session
   token and then never uses it. Same for `titleId` (20463/20480, never read).
2. **[READ]** Every service URL identifies the user by the literal path segment `UplayUserId`
   (`XML/UplayUserId/{platform}/{gameCode}/{culture}/`, `XML/UplayUserId/Profile`,
   `XML/UplayUserId/UserInfos`, `XML/UplayUserId/Rewards/{platform}`,
   `XML/UplayUserId/History/{culture}?…`). **No user id, e-mail, token or password is ever placed in a
   URL or a request body.** The identity therefore has to be resolved *by the server, from the
   transport* — i.e. from whatever the native browser attaches (cookie/header/connection), not from
   anything the SWF sends.
3. **[READ]** `uplay.model.UserObject` (10811–11033) has **no** password / session / ticket /
   auth-token / "authenticated" member. Its `tokens` field is the Uplay **points** balance
   (cf. `UplayVarObject.valAccountType = "UplayPoint"`), not a security token. The whole object is
   populated *from the server's* `XML/UplayUserId/...` response by
   `CallGlobalServiceCommand._buildUserObject` (21149–21240) — including `IsUplayUser`.

**So: the page assumes an authenticated session exists at the transport layer, and takes the server's
word for who the user is.** The only field that looks like an authorisation decision,
`User.IsUplayUser` (21165–21167), is read straight off our own response.

### 2.4 The other session mechanism in the file — dead code **[READ]**

`uplay.utils.XMLSA` (3966–4222) is a vendored copy of "XMLSA 1.4" that contains a full session
implementation: `_makeURL(host)` appends `"?sid=" + _global.sessionID + "&nocache=" + n`, and its
`onLoad` handler reads a `session` attribute off the response root, calling `_global.onSessionStart` /
`_global.onSessionEnd` when it is a new id / `"timeout"` / `"end"`.

**[READ]** Grep confirms `sendAndLoad`, `.send(`, `_makeURL`, `sessionID` and `onSessionStart` appear
**only inside lines 3966–4222**. `Main.feu` uses `XMLSA` purely as a read-only XML wrapper
(`new XMLSA(xmlObject)`); its networking half is never invoked. **The `?sid=` mechanism is dead here.**

### 2.5 Live account/profile code (reachable only after `VIEWS_CONFIGURED`) **[READ]**

Routes registered at 1402–1410: `/account`, `/profile`, `/account/emailpassword`,
`/account/personalInfo`, `/account/notifications`, `/profile/changeIcon`,
`/profile/changeIcon/:icon`, `/profile/viewProfile`, `/profile/changeQuote`.

| Class | Lines | Status |
|---|---|---|
| `OpenAccountCommand` | 17122–17186 | live (URL-mapped) |
| `OpenProfileCommand` | 17464–17531 | live |
| `OpenEmailPasswordCommand` | 17532–17563 | live |
| `OpenPersonalInfoCommand` | 18276–18307 | live |
| `OpenNotificationCommand` | 18702–18733 | live |
| `OpenIconsListCommand` / `OpenIconsDetailCommand` | 18939–19017 | live |
| `OpenProfileDetailCommand` | 19119–19149 | live |
| `OpenChangeQuoteCommand` | 19500–19530 | live |
| `EditUserProfileCommand` | 22493–22573 | **unreachable — `UpdateEvent.CHANGE_QUOTE`/`CHANGE_AVATAR` are never mapped** (only unmapped, 20908–20909) |
| `EditUserInfoCommand` | 22640–22762 | **unreachable — `CHANGE_EMAIL_PASS`/`CHANGE_USER_INFO`/`CHANGE_OPTIN` never mapped** (20910–20912) |
| `UpdatePS3RewardCommand` | 22900–22964 | **unreachable — `UPDATE_PS3_REWARD_STATUS` never mapped** (20913) |
| `BuyRewardCommand` | 23020–23159 | **unreachable — `BUY_REWARD` never mapped** (20914) |
| `DownloadRewardCommand` | 23190–23372 | **unreachable — `DOWNLOAD_REWARD` never mapped** (20915) |
| `TrackingCommand` | 23413–23453 | **unreachable — `TrackingEvent.TRACKING_ACTION` never mapped** (20920) |

**[READ]** So the account *pages* can be opened, but **every mutation command behind them is
unmapped in this build** — pressing Submit on the e-mail/password page, changing the quote, buying or
downloading a reward, and all analytics, would dispatch an `UpdateEvent`/`TrackingEvent` that nothing
listens to. This is the same defect class as the `ICON_LIST_RETRIEVED` gap: `startup()` maps 13 events,
`ReturnToGameCommand._unmapEvents()` (20897–20920) unmaps **25**. Twelve mappings exist only in the
teardown.

### 2.6 Deliberate stubs found **[READ]**

- `uplay.service.Service.addEventListenerForSingleDispatch` (14381–14383) — **empty body**.
- `uplay.browser.UplayMessageBox.addEventListenerForSingleDispatch` (20192–20194) — **empty body**.
- `uplay.service.Service.onTimeout` (14539–14553) — fully implemented (retry, `ON_TIMEOUT`,
  `FAILED`, `alert.show(FATAL_ERROR)` when `timeoutFatal`) but **never referenced**: grep finds no
  caller, and **`this._timeout` is never assigned anywhere in the file** (only read, at 14527, by
  `clearTimeout`). There is no `setTimeout`/`setInterval` in `Service.connectToBrowser`
  (verified at the bytecode level, 0x68C39–0x68E67). **No service timer is ever armed; `ON_TIMEOUT`
  can never fire; `timeoutEnabled`/`timeoutDelay`/`timeoutRetry`/`timeoutFatal` are inert.**
  A service call that receives no `UPlayServiceResponse` hangs forever, silently.
- `uplay.ui.managers.PageManager.init()` (1772–1774) — **empty body**, yet called at 1388.
- Empty `highlight(b)` bodies in `Carousel`, `Page`, `VBox`, `LoadingAnimation`, `Panel`, `List`,
  `RewardDetailConfirmation`, `VideoTimeline`, `VideoController`.
- `Carousel.hasFocus()` returns `!(uplay.device.Controller == null)` — tests the *class*, not the
  instance. **[INFER]** a bug; always true.
- `ValidationError._onResolved` and `VideoBufferTimedOutError._onResolved` — switch with all-empty
  branches (dismiss only).
- `BrowserNotification._onResolved` calls `SendToBrowser.messageBoxReturn("0")` **regardless of which
  button the user pressed** — the host is always told "button 0".
- `UnitsDetailPage._getUnitURL` returns `""` for any type other than achievement/reward.
- `UplayInputField.__get__fieldTitle` returns a literal `""` in one branch (18082).
- `FlashImageLoader` detects completion by polling `_width > 0` and **never dispatches FAIL**.
- `uplay.utils.EmailValidator` and `uplay.net.FileType` both contain leftover `trace()` debug output.
- `uplay.ui.components.StaticBubble` keeps a live on-stage `debug` TextField and traces `"view:"+view`.

---

## 3. Services and controllers (detailed)

### 3.0 `uplay.service.Service` — the base (14368–14654) **[READ]**

- Statics: `METHOD_POST = "post"`, `METHOD_GET = "get"`. Prototype defaults:
  `_timeoutEnabled = false`, `_timeoutDelay = 10000`, `_timeoutRetry = 3`, `_timeoutFatal = false`.
- `connectToBrowser()` (14495–14520):
  1. **Mangles the request id**: `_requestID = _requestID + Math.round(Math.random()*10000000) +
     <random letter from A-Za-z>`. So the wire-level request id is e.g. `BootstrapService4821773q`.
  2. `ExtendedEvents.UPlayServiceResponse.addListener(_listener)`; `_listener.onEvent = onServiceResponse`.
  3. `_method = (requestXML == "" || requestXML == undefined) ? METHOD_GET : METHOD_POST` —
     the method is derived from the body, the explicit `__set__method` call is overwritten.
  4. `SendToBrowser.serviceCallGET(_url, _requestID)` or
     `SendToBrowser.serviceCallPOST(_url, _requestXML, _requestID)`.
  5. **No timer is started** (see §2.6).
- `onServiceResponse(response, requestID, status)` (14521–14537) — **[READ-BYTECODE]**, disassembled
  at 0x68E97–0x68FE5 to resolve the branch polarity:
  ```
  xml = new XML(); xml.ignoreWhite = true; xml.parseXML(response);
  if (requestID != this._requestID) return;            // silently ignores foreign responses
  clearTimeout(this._timeout);                          // no-op, _timeout is always undefined
  if (status != "200" || response == "") {              // PushDuplicate/If = logical OR
      dispatchEvent(ServiceEvent.FAILED, xml);
      parseError(xml);
  } else {
      LOG.info("call to service " + _requestID + " sucess | status " + status);
      dispatchEvent(ServiceEvent.COMPLETE, xml);
      ExtendedEvents.UPlayServiceResponse.removeListener(_listener);
  }
  ```
  **Hard server requirements**: `status` must arrive as the *string* `"200"` and the body must be
  non-empty. `status` is whatever the native side puts in the third argument of the
  `UPlayServiceResponse` extended event.
  Note the listener is only removed on success — on failure it stays registered.
- `cancel()` (14404–14409) — `SendToBrowser.serviceCancelRequest(_requestID)` +
  `ExtendedEvents.UPlayServiceResponse.removeListener`.

### 3.1 `parseError(p_xml)` — the fault table (14554–14646) **[READ]**

Reads `<FaultNum>` and `<FaultDesc>` (`FaultDesc.getValue().split(":")[1]`, then `.slice(1)`), from
the response body via `XMLSA`.

- **`FaultNum` ∈ {-2…-10, 0, 3, 4, 5, 6, 10, 18, 19, 21, 22, 23, 400–407, 410–415, 501, 502, 505}**
  → `LOG.fatal("service failed :" + desc)` + `alert.show(Alert.FATAL_ERROR)`.
- **`FaultNum == "12"`** → `alert.show(VALIDATION_ERROR, {message:"Err_agerestriction"})`.
- **`FaultNum == "26"`** → `LOG.error("service validation error :" + desc)` then a second switch on
  the *description* text:
  | `FaultDesc` tail | locale key shown |
  |---|---|
  | `LastNameWrongFormat` | `Err_lastname` |
  | `FirstNameWrongFormat` | `Err_firstname` |
  | `EmailNotAvailable` | `Msg_emailadress_alreadyinuse` |
  | `PasswordWithinUsername` | `Error_passwordusername` |
  | `UserUnderAge` | `Err_agerestriction` |
  | `PasswordWrongFormat` | `Err_passwordcaracters` |
  | `UseOfRestrictedWord` | `Err_vulgarwords` |
  | *anything else* | `Msg_empty_invalid` |
- **`FaultNum` ∈ {408, 409, 500, 503, 504}** → `LOG.fatal("service failed :"+desc)` + `FATAL_ERROR`.
- **`FaultNum == "default"`** → `alert.show(FATAL_ERROR)`.
- **anything else (including an empty/absent body)** → falls to the end of the function:
  **no log, no alert.** **[INFER]** An empty error body is therefore completely silent.

### 3.2 Every service

| Service | Lines | Method | URL | Body |
|---|---|---|---|---|
| `BootstrapService` | 21304–21324 | GET | `{webServiceBaseUrl}XML/UplayUserId/{platform}/{valGameCode}/{culture}/` | `""` |
| `HelpService` | 14691–14720 | GET | `{webServiceBaseUrl}XML/getHelpSections/{valGameCode}/{platform}/{culture}/?sectionDepthLevel={n}[&sectionId={id}]` | `""` |
| `EditUserProfileService` | 22583–22636 | POST | `{webServiceBaseUrl}XML/UplayUserId/Profile` | see below |
| `EditUserInfoService` | 22771–22896 | POST | `{webServiceBaseUrl}XML/UplayUserId/UserInfos` | see below |
| `BuyRewardService` | 22973–23016 | POST | `{webServiceBaseUrl}XML/UplayUserId/Rewards/{platform}` | see below |
| `HistoryService` | 23168–23187 | GET | `{webServiceBaseUrl}XML/UplayUserId/History/{culture}/?pCode={platform}&max={valMaximumRows}&start={valStartRowIndex}` | `""` |
| `GetSecureUrlService` | 23380–23409 | GET | `{webServiceBaseUrl}XML/GetSecureURL/?url={url}` | `""` |

`timeoutEnabled` is set `true` on all of them and `timeoutFatal` additionally on `BootstrapService`
— all inert (§2.6). Note **`HelpService.call()` has a dangling `if (r1.gameID) goto` at 14705 whose
body is empty**, so the `gameID` override branch does nothing and the URL always uses `valGameCode`.
**[INFER]** likely a decompiler artefact or a genuine dead branch; the `_helpService.gameID` assigned
by `OpenHelpMenuCommand` at 14041 appears to have no effect.

**Request bodies:**

- `EditUserProfileService.buildRequest()` (22619–22631):
  ```xml
  <ArrayOfUserProfileData xmlns="http://schemas.datacontract.org/2004/07/Ubisoft.OBD.ProfileServicesFacade.DataContracts" xmlns:i="http://tempuri.org">
    <UserProfileData><Field>Quote</Field><Value>…</Value></UserProfileData>
    <UserProfileData><Field>Avatar</Field><Value>…</Value></UserProfileData>
  </ArrayOfUserProfileData>
  ```
  (each element present only if the corresponding setter was called; defaults `""`)

  **[READ]** The quote goes through `escape`, after its `<` and `>` became `&lt;` and `&gt;`.
- `EditUserInfoService.buildRequest()` (22861–22885):
  ```xml
  <ArrayOfKeyValuePair xmlns="http://schemas.datacontract.org/2004/07/Ubisoft.OBD.ProfileServicesFacade.DataContracts" xmlns:i="http://tempuri.org">
    <KeyValuePair><Key>Password|Email|FirstName|LastName|DateOfBirth|Gender|OptInUbisoft|OptInThirdParty</Key><Value>…</Value></KeyValuePair>
    …
  </ArrayOfKeyValuePair>
  ```
  **[READ]** `FirstName` and `LastName` go through `escape`. `Email` and `Password` go in raw, so a `&`
  or `<` in them breaks or changes the document. `DateOfBirth` is day-month-year, such as `03-02-1990`.
- `BuyRewardService.buildRequest()` (23000–23012):
  ```xml
  <BuyRewardRESTXML xmlns="http://tempuri.org/">
    <accountType>{uplayVars.valAccountType}</accountType>
    <rewardCode>{id}</rewardCode>
  </BuyRewardRESTXML>
  ```
  **[READ]** `valAccountType` defaults to `"UplayPoint"` on the `UplayVarObject` prototype (8314) and
  is never overwritten, so it is always `UplayPoint`.

### 3.3 Response elements each parser reads

**`BootstrapService` → `CallGlobalServiceCommand._parseData` (20974–21292)** — the single most
important contract. Read via `XMLSA`, so element names are matched case-sensitively as written:

```
UplayGames/Game[]                       -> GameObject
  .Code                (upper-cased)    -> id
  .Name                                 -> name
  .AgeRatingSystem, .AgeRatingValue, .AgeRatingValueUrl        -> AgeRating
  .AgeRatingDescriptors/AgeRatingDescriptor[].Name, .ImageUrl  -> descriptors
  .ImagesLocalized/ImageLocalized[].Code == "background"       -> imageUrl
  .ImagesLocalized/ImageLocalized[].Code == "packshot"         -> thumbUrl
Games/Game[].Code                       -> marks that GameObject .buyByUser = true
Actions/Achievement[]                   -> ActionObject
  .Code, .Name, .Description, .GameCode, .Value (tokenCost)
  .ImagesLocalized/ImageLocalized[].Code == "background"       -> detailUrl AND imageUrl
  .Platforms/AchievementPlatform[0].PlatformCode, .Completed ("true"), .SpecificKey
History/UserHistory[]                   -> UserHistoryObject
  .Code, .Date, .Description, .GameCode, .GameName, .Name,
  .PlatformCode, .PlatformName, .Type, .Value
Rewards/Reward[]                        -> RewardObject
  .Code, .Description, .GameCode, .Name, .Value, .RewardTypeName
  .DownloadSpecifications/RewardDownloadSpecification/Localisation  -> purchaseUrl
  .ImagesLocalized/ImageLocalized[].Code (lowercased) == "background" -> imageUrl
  .Platforms/RewardPlatformDataContract.PlatformCode, .Purchased ("true")
AccountBalance                          -> userObject.tokens (Number)
User
  .Id, .FirstName (unescape), .LastName (unescape), .Email
  .BirthDate       (split("T")[0])
  .Gender, .CountryCode (also used as a locale key for locationFullName)
  .IsUplayUser ("true"), .OptInUbisoft ("true"), .OptInThirdParty ("true")
  .UserName        (used only when platform == "pc")
  .Profile/UserProfileData[].Field (lowercased) in {avatar, quote, timezone} + .Value (quote: unescape)
  .ExternalAccounts/ExternalAccount[].ExternalAccountType (lowercased) in {xboxlive, psn}
```

**[READ]** Post-processing worth knowing:
- `_buildUserObject` looks up `gameCollection.getGameById(uplayVars.valGameCode)` and builds a
  `CurrentGameObject`. **If our response contains no `<Game>` whose `<Code>` upper-cases to the
  game code the overlay reported (`AC2` for Brotherhood — check what `UPlayVar_GameCode` actually
  says), `currentGame.id`/`.name` become `undefined`** and the avatar panel shows blanks.
- `_retrieveAction` / `_retrieveReward` count only items whose game has `buyByUser == true` and whose
  `id != "UPLAY"`. So the carousel counters stay at 0 unless `<Games><Game><Code>` lists the game.
- `avatar` is resolved through `iconCollection.getIcon(value)` — **this is why `iconList.xml` must be
  fetched before this call**, and why the two are ordered as they are.
- For `platform == "ps3"` the user name/gamer tag comes from `uplayVars.systemUserName` (the PSN
  name from the bridge), **not** from `<UserName>` (21218–21230).

**`HelpService` → `RetrieveHelpRootCommand` / `OpenHelpMenuCommand`** (21405–21486, 14184–14311):
```
SectionClient[]  (top level: those with MenuTypeId == "2" are skipped by RetrieveHelpRootCommand)
  .TypeId        "1" = menu node -> HelpMenuItem, "2"(else) = leaf -> HelpItemTemplate
  .DotId         dotted id, e.g. "3.1.2"
  .MenuTypeId    "1" = Walkthrough, "2" = Hints_and_tips
  .Order, .GameCode
  .ContentList/SectionContentClient[] filtered by .TypeId:
      "1" -> LocalizedInfo.Text        -> description
      "2" -> "/help" + LocalizedInfo.Url  -> image(s)
      "3" -> {url: dynContentBaseUrl + "/help" + LocalizedInfo.Url,
              duration: LocalizedInfo.Duration, size: LocalizedInfo.Size}  -> video
      "4" -> LocalizedInfo.Text        -> title
  .ChildrenList/SectionClient[]  (recursed)
```
Derived URL: `"/" + GameCode + "/" + sectionName.toLowerCase() + "/" + dotId.split(".").slice(1).join("/")`,
each registered into the `URLMap` against `OpenHelpMenuCommand`.
**[READ]** `OpenHelpMenuCommand._parseSectionClient` (14248–14260) hard-gates on the game code:
`if (imageLoaderType == 2 && gameID && gameID != "AC2" && gameID != "POPTM" && gameID != "SC5") return;`
— help content for any other game code is silently discarded on this build.
Also `GameCollection._SUPPORTED_GAMES = ["AC2","POPTM","SC5"]` (10345–10437).

**`EditUserProfileService` / `EditUserInfoService` / `BuyRewardService` responses** — parsed as
`new XMLSA(xml)` and then compared with **`xmlsa.getValue() == "0"`** (22555, 22714): a bare
scalar root whose text is `"0"` means *failure/no-op*; anything else means success.
`BuyRewardCommand.parseData` (23079–23089) instead does
`userObject.tokens = Math.abs(xmlsa.getValue())` — the root text is the new balance.
`HistoryService` response: `UserHistory[]` with the same ten fields as above (23129–23155).
`GetSecureUrlService` response: `XML(data).childNodes[0].firstChild.nodeValue` — a single element
whose text is the signed URL (23340).

### 3.4 The controller layer

**Bootstrap controllers** — covered in §1. **Application controllers:**

- `UserQuitCommand` (20649–20674) — mapped to `NavigationEvent.EXIT`; raises the `UserExit` prompt.
- `ShowBrowserNotificationCommand` (20801–20827) — mapped to `MessageBoxEvent.BROWSER_NOTIFICATION`;
  raises the `BrowserNotification` prompt with the host-supplied title/message/buttons.
- `ReturnToGameCommand` (20837–20923) — mapped to `NavigationEvent.BROWSER_EXIT`.
  `LOG.info("Uplay is shutting down...")`; `pageManager.displayReturnToGame(locale.getValue("Msg_returntogame"))`;
  recursively removes every MovieClip except `returnToGame`; destroys all collections;
  `_unmapEvents()` (the 25-entry teardown table); `urlMap.unmapAllURLs()`; `injector.unmapAll()`;
  `setTimeout(this,"_exit",2000)` → `SendToBrowser.quitBrowser()` → `Send("UPlayReturnToGame","")`.
- `TrackingCommand` (23429–23453) — `SendToBrowser.sendBrowsingTrackingTagObject(tag)`.
  **Unmapped/unreachable** (see §2.5).

**Navigation controllers** — all reached through `URLMap._patternMatched`, which one-shot-maps
`NavigationEvent.PAGE_REQUEST` to the command registered for the matched pattern and dispatches.
`URLMap.call(url)` is guarded by `pageManager.inTransition == false`; navigation requests issued
during a transition are **silently dropped**. Unmatched URLs log
`"Could not find a match for url (<url>)"` from `URLRouter`.

The 20 static/parameterised routes are listed at lines 1394–1412 (§1.1); help routes are added
dynamically at 21455/21485 and 14279/14309; slideshow/video routes at 14113/14127.

---

## 4. The native bridge

### 4.1 Outbound — `Send` (all in `SendToBrowser`, 3083–3299, plus 3 raw sites)

| Method | Line | `Send(...)` | Called from `Main.feu`? |
|---|---|---|---|
| `serviceCallGET(url, reqId)` | 3083 | `UPlayServiceCallGET, url, reqId` | **yes** — `Service.connectToBrowser` 14514 |
| `serviceCallPOST(url, xml, reqId)` | 3087 | `UPlayServiceCallPOST, url, xml, reqId` | **yes** — 14516 |
| `serviceCancelRequest(reqId)` | 3095 | `UPlayServiceCancel, reqId` | **yes** — `Service.cancel` 14405 |
| `downloadFile(url)` | 3099 | `UPlayDownloadFile, url` | **yes** — `HTTPPipe.push` 4818, `VideoImageLoader` 12156 |
| `cancelFileDownload(url)` | 3103 | `UPlayCancelDownloadFile, url` | **yes** — `HTTPPipe.empty` 4808 |
| `playSound(id)` / `stopSound(id)` | 3107/3111 | `UPlayPlaySound` / `UPlayStopSound` | **yes** — `SoundController` 3940/3947 |
| `openURLInBrowser(url)` | 3115 | `UPlayMarketplaceInBrowser, url` | **yes** — `DownloadRewardCommand` 23343 |
| `sendMarketPlaceCheckOut(pid)` | 3119 | `UPlayMarketplaceCheckout, pid` | **yes** — 23301, 23317 |
| `getPS3SKUInfo(pids)` | 3123 | `UPlayMarketplaceSKUInfo, pids` | **yes** — 22939, 23306 |
| `playVideo(name,loop)` | 3127 | `UPlayPlayVideo` | **yes** — 12175, 15926 |
| `pauseVideo(name)` | 3135 | `UPlayPauseVideo` | **yes** — 15931 |
| `loadExternalVideo(tex,url,size)` | 3139 | `UPlayLoadExternVideo` | **yes** — 12172, 12174, 15866 |
| `unloadExternalVideo(tex)` | 3143 | `UPlayUnloadExternVideo` | **yes** — 12204, 15592, 15919 |
| `videoGetSummary(name)` | 3147 | `UPlayVideoGetSummary` | **yes** — 16008 |
| `videoGotoFrame(name,frame)` | 3151 | `UPlayVideoGotoFrame` | **yes** — 15939, 16028 |
| `messageBoxReturn(id)` | 3243 | `UPlayMessageBoxReturn, id` | **yes** — `BrowserNotification` 9780 (always `"0"`) |
| `quitBrowser()` | 3178 | `UPlayReturnToGame, ""` | **yes** — `ReturnToGameCommand._exit` 20869 |
| `installTheme(url,size)` | 3091 | `UplayInstallTheme` | **yes** — `DownloadRewardCommand` 23224 (size always `"0"`) |
| `sendBrowsingTrackingTagObject(tag)` | 3280 | `UPlayTrackingSend, TAG, value+"&TIME_SPENT="+dt` | **yes** — `TrackingCommand` 23449 (but that command is unmapped) |
| `stopVideo(name)` | 3131 | `UPlayStopVideo` | **no** |
| `videoSetVolume(name,vol)` | 3155 | `UPlayVideoSetVolume` | **no** |
| `keyboardDisplay(title,text,mode)` | 3159 | `UPlayKeyboardDisplay, title, text, 0, mode` | **no** (raw `Send` used instead, 18147) |
| `validateStrings(arr)` | 3166 | `UPlayValidateStrings, a0..a9` | **no** |
| `startWinEditBox(id,str,max,cur)` | 3170 | `UPlayStartWinEditBox` | **no** (raw `Send` used instead, 18109/18124) |
| `stopWinEditBox()` | 3174 | `UPlayStopWinEditBox, ""` | **no** (raw `Send`, 18108/18123) |
| `cancelLoadingPackage()` | 3182 | `CancelPackageLoading, ""` | **no** |
| `loadMovie2(mv,pkg)` | 3186 | `UPlayLoadMovie` | **no** |
| `loadMovie2withprogress(...)` | 3190 | `UPlayLoadMovie` + `MovieClipLoader` of `UPlayVar_BrowserLoadingPage` | **no** |
| `preloadPackage(name)` | 3199 | `UPlayPreloadPackage` | **no** |
| `uiMessageBoxPause()` / `Resume()` | 3247/3251 | `UPlayUIMessageBoxPause` / `Resume` | **no** |
| `sendTrackingTag(tag,value)` | 3255 | `UPlayTrackingSend` | **no** |
| `uplayGoToCreationPage()` | 3260 | `UplayGoToCreationPage, ""` | **no** |
| **`uplayUbiSignin(email,pass)`** | **3264** | **`UplayUbiSignin, email, pass`** | **no — see §2.1** |
| `uplayCreateUbiAccount(u,e,p)` | 3268 | `UplayCreateUbiAccount` | **no** |
| `uplayUbiAccountValidateInfos(...)` | 3272 | `UplayValAccCreationInfo` (9 args) | **no** |
| `uPlayLoadBrowser()` | 3276 | `UPlayLoadBrowser, ""` | **no** |
| `sendLinkAppTagObject(tag)` | 3290 | `UPlayTrackingSend` | **no** |

**Raw `Send` outside `SendToBrowser`** — `uplay.ui.components.UplayInputField` (**[READ]** 18108,
18109, 18123, 18124, 18147):
```
Send("UPlayStopWinEditBox", "")
Send("UPlayStartWinEditBox", String(_id), text, maxCharacters, cursorPosition)   // PC
Send("UPlayKeyboardDisplay", fieldTitle, text, 0, mode)                          // PS3/XBOX360
```
with `mode` ∈ `{"KEYBOARD_DEFAULT","KEYBOARD_PASSWORD","KEYBOARD_LATIN"}`.

**This corrects/extends `bridge_out.txt`**: that file listed the 36 message names appearing as string
constants, but did not distinguish live from dead. Of the 36, **19 are actually reachable from
`Main.feu`** (plus `UPlayStartWinEditBox`/`UPlayStopWinEditBox`/`UPlayKeyboardDisplay` via raw
opcodes = 22 reachable message names); `UplayUbiSignin`, `UplayCreateUbiAccount`,
`UplayValAccCreationInfo`, `UplayGoToCreationPage`, `UPlayLoadBrowser`, `UPlayPreloadPackage`,
`CancelPackageLoading`, `UPlayLoadMovie`, `UPlayValidateStrings`, `UPlayStopVideo`,
`UPlayVideoSetVolume`, `UPlayUIMessageBoxPause`, `UPlayUIMessageBoxResume` are **never sent by this
page**.

### 4.2 `Get` — synchronous variable reads **[READ]**

Two forms:
```
getVariable(key)          : _global.TempVariable=""; Get(key, "_global.TempVariable"); return _global.TempVariable
<SynchFunctionCall form>  : Get("UPlaySynchFunctionCall", <fname>, [arg], "_global.TempVariable")
getAllVariables(target)   : Get("UPlayVar_GetAll", target); return eval(target)     // never called
```
- `UPLAY_SYNCH_FUNCTION_CALL = "UPlaySynchFunctionCall"` (3300). Functions invoked:
  `getPlatformLocale` (3233, **called** at 2386, 9444, 20468, 20485), `convertLocalTime2UTC` (3221,
  **never called**), `convertUtcTime2Local` (3227, **never called**), `getCurrYear` (3239,
  **never called**).
- Variables read (all with the second argument `"_root.strUPlayVar_TMP"` except `UPlayVar_StrXML`):
  `UPlayVar_WebServiceBaseUrl` (13, 20470), `UPlayVar_Version` (14, 12212, 20215, 20476),
  `UPlayVar_Platform` (2384, 8637, 12216, 20464), `UPlayVar_StrXML` (20306),
  `UPlayVar_TitleId` (20463), `UPlayVar_GameLanguage` (20465), `UPlayVar_LoginToken` (20469),
  `UPlayVar_GameCode` (20471), `DynContentBaseUrl` (12217, 20472),
  `UPlayVar_SystemUserName` (20473), `UPlayVar_UbiPassword` (20474),
  `UPlayVar_DynContentSecureBaseUrl` (20475), `DownloadServiceUrl` (12215, 20477),
  `UPlayVar_BrowserLoadingPage` (3196, in the dead `loadMovie2withprogress`).

### 4.3 `Set` — **never used** **[READ]**
`SendToBrowser.setVariable(key, value)` (3214–3218) issues `Set(key, _global.TempVariable)`. It has
**no callers**. The page never writes a browser variable.

### 4.4 `ExtendedEvents.*` subscriptions **[READ]**

| Event source | Subscriber (lines) | What the listener does |
|---|---|---|
| `UPlayServiceResponse` | `Service.connectToBrowser` 14503; removed 14406/14536 | `onServiceResponse(response, requestID, status)` — the entire web-service return path (§3.0) |
| `UPlayDownloadFileCompleted` | `HTTPPipe` ctor 4792; `VideoImageLoader` 12144 | `_onLoadSuccess(cachedFileURL)` — if `cachedFileURL.indexOf(_targetURL) != -1`, frees the pipe and dispatches `HTTPPipeEvent.LOADED` with `cachedFileURL` |
| `UPlayDownloadFileProgressError` | `HTTPPipe` ctor 4795; `VideoImageLoader` 12145 | `_onLoadError(cachedFileURL)` — same substring test, dispatches `HTTPPipeEvent.FAILED` |
| `UPlayVideoPlaybackStatus` | `VideoImageLoader` 12170; `VideoPlayer` 15947 | `_playbackStatus` — tracks `"Playing"`/`"Stopped"` |
| `UPlayVideoBufferingProgress` | `VideoPlayer` 15945 | `_videoBufferingProgress` — drives the buffer bar and the buffering-timeout alert |
| `UPlayVideoGetSummaryResults` | `VideoPlayer` 15946 | `_videoEventListener` — total frames/duration |
| `UPlayWinEditBoxOnChange` | `UplayInputField` 18168 | `_keyListener` — PC on-screen edit-box text updates |
| `UPlayKeyboardReceive` | `UplayInputField` 18130 | `_gamePadEventHandler` — console keyboard result; accepted only when status is `"OK"` |
| `UPlayMessageBox` | `UplayMessageBox._init` 20214 | `_handleBrowserMessage(title, message, captionButton, quitBrowser)` — `LOG.error("UPlayMessageBox -> title: … message: … quitBrowser: …")`, splits `captionButton` on `"\|"`, dispatches `MessageBoxEvent.BROWSER_NOTIFICATION` → `ShowBrowserNotificationCommand` → modal popup |
| `UPlayMemoryLow` | `UplayMessageBox._init` 20222 (only when browser version ≥ 1.0.1 and platform ≠ PC) | `_onMemoryError` — `LOG.error("UPlayMessageBox -> UPlayMemoryLow")` + `alert.show(FATAL_ERROR)` |
| `UPlayMarketplaceSKUInfoResult` | `UpdatePS3RewardCommand` 22938; `DownloadRewardCommand` 23305 | `(result, id, name, shortDesc, longDesc, price, skuId, purchasable)` — sets `ps3Available` from `result.toLowerCase()=="true"` |
| `UPlayMarketplaceResult` | `DownloadRewardCommand` 23300/23316 | `_onMarquetPlaceResult(result)` — `0`=SUCCESS, `1`=CANCELED, `2`=FAILURE |
| `UplayThemeInstallerEvent` | `DownloadRewardCommand` 23221 | `_onContentDownloadEventHandler(result)` — `INSTALLING`/`CANCELED`/`SUCCESS`/`FAILURE` |
| `FirePadButtonPressed/Released/ValueChanged`, `FirePadStickChanged`, `FirePadOrientationChanged`, `FirePadPositionChanged`, `FirePadAccelerationChanged`, `FirePadDistanceChanged`, `FirePadWeightChanged` | `uplay.fire.GamePad.set extendedEvents` (2403–2753), fed from `Controller` ctor at 2161 | pad state model for 7 pads; drives `ControllerEvent` |

**[READ]** `HTTPPipe`'s correlation is `downloadedFileURL.indexOf(_targetURL) != -1` — a substring
test on the *returned local cache path*, not an equality test on the request URL. **[INFER]** If the
native side returns a cache path that does not literally contain the requested path string, both the
success and failure callbacks are discarded and the pipe never frees — a permanent silent stall of the
4-slot download queue (`FileLoader.MAX_PIPES = 4`).

---

## 5. Error, failure and fallback UI

### 5.1 The placeholder artwork

- **[READ]** `uplay.ui.components.ExternalImageContainer._onImageLoadingFailed` (4646–4653):
  `container.attachMovie("brokenImage", "brokenImage", 1, noImageCoordinates)` then dispatches
  `Event.FAIL`. This is the *only* place placeholder art is attached.
- **[READ]** The package ships `Main/Bitmaps/placeholder_large.png`; I opened it — **it is a small
  rounded-square outline containing a red X**, not a question mark. `Main.feu`'s string table also
  contains `brokenImage`, `_brokenImagePosition`, `missingX`, `missingY`, `noImageCoordinates`.
  **[INFER]** `placeholder_large.png` is the bitmap behind the `brokenImage` symbol.
- **[INFER]** The "question-mark artwork" the owner reports is therefore **not** `brokenImage`.
  The most likely candidates, in order:
  1. authoring-time placeholder graphics baked into `Main.feu`'s own stage under `carouselContainer`
     — nothing in `mapInjections` hides that container (contrast `pagePanel` and `avatarPanelView`,
     hidden at 1386/1376), so whatever art the designer left there is visible until
     `ConfigureCarouselCommand` overwrites it — which never happens on this build;
  2. the `"FirstLoadingPanel"` clip attached at line 1417 and never removed, because
     `SplashPage.hide()/destroy()` is only reachable from `ConfigureCarouselCommand._onCarouselLoaded`
     (22473–22476);
  3. art belonging to one of the other four `.feu` pages, still on screen underneath.
  This should be confirmed by looking at the symbols on `Main.feu`'s root timeline; I did not decode
  the shape/sprite tags.

### 5.2 The `ContentUnavailablePage` **[READ]**

- Class at 14723–14815. Injected only with `Locale`. Setters `title` → `_view.title.text`,
  `description` → `_view.description.text`, `imageUrl` → an image loader chosen by the global
  `imageLoaderType` (0=Flash, 1=Fire, 2=Video — it is 2 here) then `.load(value)`.
  `addBlade(label)` builds a `Blade` with hardcoded `textColor = 11316396` (0xACACAC).
  `_onLeft` → `"/searchgame?caller=" + caller + "&gameID=" + gameID`, else `NavigationEvent.BACK`.
  The class contains **no user-facing string literals of its own**.
- **Only instantiation site: `OpenHelpMenuCommand._displayPageFor`, lines 14067–14078**, taken when
  `_getMenuItems(url).length == 0`:
  ```
  view        = pageManager.attachMovieClip("HelpUnavailablePage")
  title       = gameCollection.getGameById(event.parameters[0]).name
  description = locale.getValue("Help_ContentUnavailable")
  imageUrl    = gameCollection.getGameById(event.parameters[0]).imageUrl
  addBlade(locale.getValue("Blade_SearchGames"))
  ```
- **Route to it:** the user opens `/{gameID}/Hints_and_tips` or `/{gameID}/Walkthrough` (or any
  help sub-URL) and the `Help` model has no children for the normalised section id. That requires the
  carousel to exist — i.e. it is **unreachable on the current build**.
- **[READ]** The same locale key `"Help_ContentUnavailable"` is reused at 15785 as the message for
  `Alert.VIDEO_BUFFER_TIMEDOUT_ERROR`.

### 5.3 Modal error prompts **[READ]** (details from `uplay.prompts.*`, 8740–9908)

| Prompt | Raised by | Strings | Dismissable |
|---|---|---|---|
| `BrowserLocalizedFatalError` (9692–9725) | `RetrieveRemoteLocalizationFileCommand` FAILED (20556) | title `Error`, text `StartupError`, button `Exit`, footer `Select` — **browser-var keys only**, because the remote locale file has not loaded | **no**; button → `NavigationEvent.BROWSER_EXIT` |
| `FatalError` (9584–9635) | `Service.parseError` (14609/14641/14643), `Service.onTimeout` (14551, dead), `UplayMessageBox._onMemoryError` (20244) | `Title_Error` / `Msg_Internal` / `Button_Exit` / `Button_Select` | **no**; button → `BROWSER_EXIT` |
| `ValidationError` (9636–9691) | `Service.parseError` FaultNum 12/26 (14611–14637); `ChangeQuotePage` (`Quote_exceeded`) | `Title_Oops` + `locale.getValue(params.message)` + `Button_Ok` | yes; handler empty |
| `BrowserNotification` (9726–9789) | `ShowBrowserNotificationCommand` ← `ExtendedEvents.UPlayMessageBox` | `Error` + **`params.message` verbatim, un-localised** + host-supplied button labels | `!quit`; always answers the host `"0"` |
| `VideoBufferTimedOutError` (9790–9844) | `VideoPage._showTimeoutAlert` (15785) | `Title_Oops` + `Help_ContentUnavailable` + `Button_Back` | yes; handler empty |
| `UserExit` (9517–9583) | `UserQuitCommand` ← `NavigationEvent.EXIT` | `Title_Exitpopup`→`Exit`, `Msg_Exit`→`PopUpExit`, `Button_Exit`→`MessageBox_OK`, `Button_Cancel`→`MessageBox_Cancel` (paired keys with fallback) | yes; default = Cancel |

**[READ]** The fallback idiom is `locale.getValue("X").indexOf("X") == -1 ? … : locale.getValue("Y")`,
which works because `Locale.getValue` returns the key itself on a miss and logs
`"Localization : no matches found for key <key>"`.

### 5.4 Non-modal / silent failure surfaces **[READ]**

- `ImageListBubblePage._imageLoadingFail` → `LOG.warn("[imageListBubblePage - Fail at loading image]")`.
- `VideoImageLoader._onLoadError` → logs `"BINK MISS FOR <url>"` and silently degrades to a still.
- `BottomNavigationButton._failedDownload` → logs `"_failedDownload:<type>"`, leaves the glyph blank.
- `AgeRatingIcon` → `"<system> : this age rating system is not supported"`, renders nothing.
- `CarouselItem` with `<activated>0</activated>` → attaches `"CarouselMenuCaption"` with the
  `commingSoonText` (`locale.getValue("Carousel_comingsoon")`) and a grey overlay.
- `CarouselMenu._selectCurrentIndex/_unselectCurrentIndex` → `LOG.warn("The requested index does not exist")`.
- `CarouselObject.getCaption` → `LOG.info("[CarouselObject] - Undefined caption")`.
- `IconCollection.getIcon` → **neither**, despite appearances. It initialises `r3 = new IconObject()`
  before the search, so the `r3 == null` test can never hold: the `LOG.info("getIcon : no matches
  found for id …")` beside it is dead code, and a miss returns an *empty* `IconObject` whose `name`,
  `imageUrl` and `smallUrl` are all `undefined`. So a bad avatar id is silent and yields a blank
  picture rather than a logged miss. (`GameCollection.getGameById` does return `undefined` and does
  log — the two are not symmetrical.)
- `URLRouter.call` → `"Could not find a match for url (<url>)"`.

---

## 6. What the page needs that it is not getting — ranked

### 6.1 **Cause #1 (near-certain): `ICON_LIST_RETRIEVED` is not mapped to any command in this build.**

**Evidence — [READ-BYTECODE], the strongest available:**

- **[READ]** `Main.feu.as` contains exactly **14** `mapEvent(` call sites: the 13 in
  `UplayContext.startup()` (1419–1431) and one in `URLMap.mapURL` (1503). There is **no**
  `mapEvent(BootstrapEvent.ICON_LIST_RETRIEVED, …)` anywhere.
- **[READ]** `ICON_LIST_RETRIEVED` appears at exactly four lines: its definition (20335), its
  dispatch by `RetrieveIconListCommand` (20611), and its **`unmapEvent`** in
  `ReturnToGameCommand._unmapEvents` (20904). Same picture for `GLOBAL_SERVICE_RETRIEVED` (20905),
  `HELP_SERVICE_RETRIEVED` (20906) and `VIEWS_CONFIGURED` (20907).
- **[READ]** No other object listens for `ICON_LIST_RETRIEVED` either — the only `mapListener` calls
  for a `BootstrapEvent` are for `VIEWS_CONFIGURED`, in `AvatarPanelMediator` (22093) and
  `BottomNavigationMediator` (22181).
- **[READ-BYTECODE]** I dumped the full 158-entry **constant pool of block 23**, the AVM1 block that
  contains the entire `UplayContext` class. An AVM1 block can only name identifiers present in its own
  pool. The pool contains `mapEvent`, `BootstrapEvent`, `RetrieveIconListCommand`,
  `REMOTE_LOCALIZATION_RETRIEVED`, `ReturnToGameCommand`, `BROWSER_EXIT` … and **does not contain**
  `ICON_LIST_RETRIEVED`, `CallGlobalServiceCommand`, `GLOBAL_SERVICE_RETRIEVED`,
  `RetrieveHelpRootCommand`, `HELP_SERVICE_RETRIEVED`, `ConfigureViewsCommand`, `VIEWS_CONFIGURED`,
  `ConfigureCarouselCommand`, `UpdateEvent`, `TrackingEvent` or `TrackingCommand`.
  **`UplayContext.startup()` is physically incapable of mapping those events.** This is not a
  decompiler artefact.
- **[READ]** The same absence holds for the file inside the served package: `main/Main/Main.feu` is
  byte-identical to the copy embedded in `uplay/Main.pkz` at offset 5816, and a pool scan of
  `Main.pkz` finds no block containing both `mapEvent` and `CallGlobalServiceCommand`.
- **Corroboration [READ + observed]:** the terminus predicted by the code — vars, then localization,
  then the icon list, then nothing, with no log line and no alert — matches the live server logs
  exactly.

**The removal was deliberate, and the teardown preserves what was removed.** `_unmapEvents` destroys
24 mappings while `startup()` creates 13; the 13 the teardown knows about and the setup no longer
makes are recoverable verbatim, with their event class and one-shot flag:

```
BootstrapEvent.ICON_LIST_RETRIEVED      -> bootstrap.CallGlobalServiceCommand    <- unblocks the chain
BootstrapEvent.GLOBAL_SERVICE_RETRIEVED -> bootstrap.RetrieveHelpRootCommand
BootstrapEvent.HELP_SERVICE_RETRIEVED   -> bootstrap.ConfigureViewsCommand
BootstrapEvent.VIEWS_CONFIGURED         -> bootstrap.ConfigureCarouselCommand    <- the only splashPage.hide()
UpdateEvent.CHANGE_QUOTE                -> navigation.EditUserProfileCommand
UpdateEvent.CHANGE_AVATAR               -> navigation.EditUserProfileCommand
UpdateEvent.CHANGE_EMAIL_PASS           -> navigation.EditUserInfoCommand
UpdateEvent.CHANGE_USER_INFO            -> navigation.EditUserInfoCommand
UpdateEvent.CHANGE_OPTIN                -> navigation.EditUserInfoCommand
UpdateEvent.UPDATE_PS3_REWARD_STATUS    -> navigation.UpdatePS3RewardCommand
UpdateEvent.BUY_REWARD                  -> navigation.BuyRewardCommand           <- purchases
UpdateEvent.DOWNLOAD_REWARD             -> navigation.DownloadRewardCommand
TrackingEvent.TRACKING_ACTION           -> application.TrackingCommand
```

This is why B below is tractable: the wiring does not have to be reinvented, only re-emitted.

**What the server can do about it: nothing.** No response we serve can create a command mapping in the
SWF's `CommandMap`. Naming the guard as required: `CommandMap.routeEventToCommand` only fires for
`(eventType, eventClass)` pairs previously registered by `mapEvent`; the only registrations that exist
are the 13 at lines 1419–1431. To satisfy it, one of the following must happen:

- **A. Find a build whose `startup()` maps the full 25. — DEAD. Do not spend time here.**

  This option originally read: "`uplay/1.5_Main.dat` / `Main15.dat` (2,854,398 bytes) and the `.cpf`
  archives yielded 0 constant pools to the scanner — they are still packed. Unpack them and re-run
  the pool scan." **Those two filenames do not exist**, here or anywhere else on this machine, and
  no record of where they came from survives. Anything built on them is void. Whoever reads this
  next: a filename with no path and no provenance is not a lead.

  The option is dead on its own merits regardless. The only builds attested anywhere are the 1.0.1
  package we serve and the `1.5-Share-rc` / `1.6-Share-rc` Wayback captures of 28 Jan 2024, which are
  **manifests only — the payloads were never archived**. And the missing mappings are not a quirk of
  one build: they were deliberately removed in the 2024 sunset repackaging (see `uplay.md`, "The
  sunset theory generally"), so a later build is *more* likely to be gutted, not less. There is no
  known intact build to find.
- **B. Patch the `Main.feu` we serve.** We control the package. This means: append the ~10 missing
  identifiers to block 23's ConstantPool (action `0x88`, length-prefixed, so its `u16` length and
  every downstream offset in the `.feu` container must be fixed up), and splice in the corresponding
  `Push`/`GetVariable`/`GetMember`/`CallMethod` sequences for the five bootstrap mappings before the
  final `dispatchEvent(STARTUP)`. `as2.py`/`as2lib.py` already parse and locate every pool and action
  boundary, so the addressing work is done. Non-trivial but bounded.
- **C. Inject the mappings from another `.feu`.** All five pages share `_global`, and
  `_global.uplay.controller.bootstrap.CallGlobalServiceCommand` is defined by `Main.feu` itself.
  **[INFER]** A small crafted `.feu` loaded after `Main.feu` (via `UPlayLoadMovie`) that calls
  `commandMap.mapEvent(...)` on the live context would work without touching `Main.feu`'s bytecode —
  but it needs a reference to the context's `CommandMap`, which `UplayContext` exposes only through
  `__get__commandMap()` on a local `var context` (line 12). Not verified as reachable.

### 6.2 **Cause #2 (would bite immediately after #1 is fixed): `RetrieveHelpRootCommand` has no
failure dispatch.** **[READ]**

Once `CallGlobalServiceCommand` runs and succeeds, `RetrieveHelpRootCommand` fires. Its `_onError`
(21488–21493) and `_onTimeout` (21495–21497) **do not dispatch `HELP_SERVICE_RETRIEVED`**, so a failed
help call stops the boot dead with only `"RetrieveHelpRootCommand::error"` /
`"RetrieveHelpRootCommand::timeout"` in the log.

**What the server must do:** implement
`GET {base}XML/getHelpSections/{gameCode}/{platform}/{culture}/?sectionDepthLevel=2&sectionId=0`
and return **HTTP 200 with a non-empty body** — even an empty `<ArrayOfSectionClient/>` is enough,
because `_onSuccess` iterates `SectionClient[]` (length 0 is fine), sets `help.available = true` and
dispatches. There is no way to make the command skip the call: the `activated == "0"` shortcut at
21354–21358 dispatches but then falls through and calls the service anyway.

### 6.3 **Cause #3: `BootstrapService` must return HTTP status exactly `"200"` with a non-empty body.**
**[READ-BYTECODE]**

`Service.onServiceResponse` treats `status != "200" || response == ""` as `FAILED`.
`CallGlobalServiceCommand` **does not subscribe to `FAILED`**, so that outcome is a silent hang
(and `parseError` on an empty body reaches the switch default and shows nothing at all).

**What the server must do:**
- Serve `GET {base}XML/UplayUserId/{platform}/{valGameCode}/{culture}/` — where `platform` and
  `valGameCode` are exactly the values we hand back in `UPlayVar_Platform` and `UPlayVar_GameCode`,
  and `culture` is `<lang->` + whatever the native `getPlatformLocale` returns.
- Ensure the native side reports the status string `"200"` in the third argument of the
  `UPlayServiceResponse` extended event, and a non-empty body.
- The body must contain at minimum `<User><Id>…` and `<AccountBalance>`; to get non-blank
  counters it must also contain `<UplayGames><Game><Code>AC2…` **and** `<Games><Game><Code>AC2`
  (the second list is what sets `buyByUser`, which every counter filters on).
- Note the request id on the wire is `"BootstrapService" + <7-digit random> + <random letter>`;
  the response's `requestID` must match it **exactly** or `onServiceResponse` discards the response
  in silence (14526).

### 6.4 **Cause #4: no service timer is ever armed.** **[READ]**

`Service._timeout` is never assigned and `Service.onTimeout` is never called (§2.6). Every
`ON_TIMEOUT` handler in the file is dead. A request that the native side never answers hangs forever
with no log and no popup.

**What the server can do:** always answer — including a deliberate error answer. There is no timeout
to fall back on. **[INFER]** For any service we have not implemented, returning a 200 with a minimal
valid body is strictly better than not answering.

### 6.5 Lower-ranked candidates, with the evidence against them

- **`iconList.xml` failing.** Ruled out **[READ]** — the failure path logs
  `"IconList Loading Failed !"`, and the live logs show the icon list being served successfully. Also
  the icon list is what the chain reaches *last*, so it clearly succeeded.
- **A silent exit inside `RetrieveIconListCommand`.** Ruled out — `_onBrowserRequestLoaded` dispatches
  unconditionally on `LOADED`, and `ExternalFile` fires `LOADED` even on a malformed XML (it ignores
  its `success` flag).
- **`config.xml` failing.** Ruled out — that would kill the chain at step 2, before Uplay vars, and
  the logs show vars and localization being retrieved.
- **Missing `webServiceBaseUrl`.** **[INFER]** Not the current blocker (nothing has tried to use it
  yet), but it is the next thing to verify: if `UPlayVar_WebServiceBaseUrl` is empty or does not end
  in `/`, every service URL above is malformed. It should end with a trailing slash — every service
  concatenates `"XML/..."` directly onto it.
- **`culture` being wrong.** **[INFER]** Also not the current blocker but a live risk: it is
  `gameLanguage.substr(0, indexOf("-")+1) + getPlatformLocale()`. If the native `getPlatformLocale`
  returns something unexpected the culture path segment is wrong and the service 404s → status ≠ 200
  → silent hang (§6.3). Worth logging on the server what culture actually arrives.
- **`HTTPPipe` correlation failure.** **[INFER]** Not currently biting (both XML fetches succeeded),
  but if the native downloader ever returns a cache path not containing the requested path, all four
  pipes stall permanently and silently.

### 6.6 The practical checklist

1. Unpack `uplay/1.5_Main.dat` / `Main15.dat` / the `.cpf` archives and scan for a `Main.feu` whose
   `UplayContext` block references `CallGlobalServiceCommand`. If found — serve it. (§6.1-A)
2. If not found, patch the served `Main.feu` to add the five missing bootstrap mappings. (§6.1-B)
3. Before or in parallel: stand up `XML/UplayUserId/{platform}/{game}/{culture}/` and
   `XML/getHelpSections/...`, both returning **200 + non-empty body**, so the chain does not simply
   move its silent stall two steps later. (§6.2, §6.3)
4. Confirm the native `UPlayServiceResponse` carries the literal status string `"200"` and echoes the
   randomised request id verbatim. (§6.3)
5. Free diagnostic: set `UPlayVar_WebServiceBaseUrl` to a host beginning with `UAT` to make the
   overlay print `"BROWSER V. <version>"` on screen and confirm our vars are reaching the SWF.
   (§1.0)
6. Read the TTY: log level is `DEBUG` with a `trace()` publisher, so every string quoted in this
   document is observable, formatted as `[LEVEL]\t[<Class>] -> <message>`.

---

## 7. Class inventory by subsystem

267 constant-pool blocks; 244 named classes (12 blocks are third-party/unnamed — the `gs.TweenLite`
tween engine occupies blocks at lines 5141–6152, 6713–6746 and 12265–12332, plus the frame-0
preamble at 3–25). Line ranges are in `class_index.txt`.

### browser (2)
- `uplay.browser.SendToBrowser` (3070–3304) — the whole native bridge: 36 `Send` wrappers, 3 `Get`
  wrappers, 1 `Set` wrapper, 4 `UPlaySynchFunctionCall` helpers. Fully enumerated in §4.
- `uplay.browser.UplayMessageBox` (20172–20259) — subscribes `ExtendedEvents.UPlayMessageBox` and
  (on browser ≥ 1.0.1, non-PC) `UPlayMemoryLow`; turns host message-box requests into
  `MessageBoxEvent.BROWSER_NOTIFICATION`; `_onMemoryError` raises `FATAL_ERROR`.

### controller.bootstrap (10) — §1
`RetrieveBrowserLocalizationCommand`, `RetrieveConfigCommand`, `PreparePromptsCommand`,
`ConfigureSplashPage`, `RetrieveUplayVarsCommand`, `RetrieveRemoteLocalizationFileCommand`,
`RetrieveIconListCommand`, `CallGlobalServiceCommand`, `RetrieveHelpRootCommand`,
`ConfigureViewsCommand`, `ConfigureCarouselCommand`.

### controller.application (3)
- `UserQuitCommand` (20649–20674) — raises the `UserExit` confirm prompt.
- `ShowBrowserNotificationCommand` (20801–20827) — raises `BrowserNotification` with host strings.
- `TrackingCommand` (23413–23453) — `SendToBrowser.sendBrowsingTrackingTagObject`. **Unmapped.**

### controller.navigation (24) — §3.4
`ShowCarouselCommand`, `SearchByGameCommand`, `OpenActionsListCommand`, `OpenRewardsListCommand`,
`OpenActionDetailCommand`, `OpenRewardDetailCommand`, `OpenHelpMenuCommand`, `OpenSlideShowPageCommand`,
`OpenVideoPageCommand`, `OpenAccountCommand`, `OpenProfileCommand`, `OpenEmailPasswordCommand`,
`OpenPersonalInfoCommand`, `OpenNotificationCommand`, `OpenIconsListCommand`, `OpenIconsDetailCommand`,
`OpenProfileDetailCommand`, `OpenChangeQuoteCommand`, `OpenUnitsCommand`, `OpenUnitsDetailCommand`,
`OpenShortcutCommand`, `GoToPreviousPageCommand`, `ShowPageLabelCommand`, `ReturnToGameCommand`,
plus the five unmapped mutators (`EditUserProfileCommand`, `EditUserInfoCommand`,
`UpdatePS3RewardCommand`, `BuyRewardCommand`, `DownloadRewardCommand`) — §2.5.

### service (8) — §3.2
`IService`, `Service`, `BootstrapService`, `HelpService`, `EditUserProfileService`,
`EditUserInfoService`, `BuyRewardService`, `HistoryService`, `GetSecureUrlService`.

### net (6) — §4, and see the detailed write-ups in §1.3/§4.4
`URLMap`, `URLRouter`, `Route` (the client-side router, patterns `/a/:b?k=v`, last-registered-wins);
`FileLoader` (4-slot queue over `HTTPPipe`), `HTTPPipe` (one native download slot),
`ExternalFile` (public handle; XML → Flash `XML.load` of the returned cache path, other types →
`MovieClipLoader`), `FileType` (`jpg png gif swf feu xml`).

### model (33) + model.help (4)
Collections `Collection`/`ActionCollection`/`GameCollection`/`RewardCollection`/`IconCollection`/
`UserHistoryCollection` and their VOs; `UserObject` (§2.3), `UplayVarObject` (§1.3),
`Locale` (key→value, returns the key on a miss), `CarouselObject`, `CurrentGameObject`,
`AgeRating`(+`Descriptor`), `PlatformType`, `SoundMap`, `TrackingActionType`, `HistoryBufferObject`,
`BrowsingTagObject`/`LinkAppTagObject` (analytics tag builders), `help.Help`/`HelpItem`/
`HelpMenuItem`/`HelpItemTemplate`.

### events (15) — full constant list in §7.1 below
`BootstrapEvent`, `CarouselEvent`, `ControllerEvent`, `ExternalFileEvent`, `HTTPPipeEvent`,
`MessageBoxEvent`, `MouseEvent`, `NavigationEvent`, `PopupEvent`, `ServiceEvent`, `TrackingEvent`,
`UIEvent`, `UpdateEvent`, `VideoEvent`.

### framework (26) + mx (2)
Robotlegs-style MVCS: `ContextBase`/`Context`/`UplayContext`, `CommandMap`, `MediatorMap`,
`EventMap`, `Command`, `Mediator`/`MediatorBase`, `MappingConfig`; IoC `Injector`/`InjectionPoint`/
`Reflector`; `Log`/`ILogPublisher`/`LogTracePublisher`; `Event`/`EventBroadcaster`/`ChangeEvent`/
`ContextEvent`; data `Dictionary`/`DictionaryItem`/`DictionaryIterator`/`Bindable`; the
`I*` marker interfaces; `mx.events.EventDispatcher` and `mx.utils.Delegate`.

### prompts (8) — §5.3
`Prompt`, `Alert` (factory + `PopupManager` owner), `UserExit`, `FatalError`,
`BrowserLocalizedFatalError`, `ValidationError`, `BrowserNotification`, `VideoBufferTimedOutError`.

### utils (7)
`Proxy` (universal binder), `Config` (dynamic property bag from `<config>`; keeps `<carousel>` raw),
`XMLSA` (vendored "XMLSA 1.4"; its networking/session half is dead here — §2.4),
`Utils.fixTextSize`, `BrowserVersion.isLowerThan` (`VERSION_100`/`VERSION_101`),
`EmailValidator` (ASCII whitelist, 2–4-letter TLD), `Memento`.

### device (2) + fire (3)
`Controller` (unifies key/mouse/pad into `ControllerEvent`, with repeat timers),
`SoundController` (`SendToBrowser.playSound/stopSound`, 50 ms de-bounce);
`GamePad` (7 pads, buttons/stick/orientation/accelerometer/balance-board),
`GamePadListener`, `AnalogStickListener` (0.7 deadzone, 120 ms repeat).

### vo (2)
`Memento` (LIFO state), `PopupMessage` (popup data object; `HIGH_PRIORITY = 0`, `LOW_PRIORITY = 1`).

### ui (94) — components (57), pages (23 incl. 11 transitions), managers (5), mediators (3)
Full one-line inventory of every `uplay.ui.*` class is reproduced from the sub-analysis; the entries
material to this investigation are `PageManager` (empty `init()`),
`ExternalImageContainer` (`brokenImage`), `ContentUnavailablePage` (§5.2), `SplashPage`
(hidden only by `ConfigureCarouselCommand`), `Carousel`/`CarouselItem` ("coming soon" plate),
`UplayInputField` (raw `Send` keyboard bridge), `AvatarPanel`/`AvatarPanelMediator` (user display),
and the account pages `EmailPasswordPage`, `PersonalInfoPage`, `NotificationPage`, `ChangeQuotePage`,
`ProfileDetailPage`, `IconDetailPage` (§2.5).

### 7.1 Event constants **[READ]**

```
BootstrapEvent.BROWSER_LOCALIZATION_RETRIEVED = "BootstrapEvent_browserLocalizationRetrieved"
BootstrapEvent.CONFIGURATION_COMPLETED        = "BootstrapEvent_configurationComplete"
BootstrapEvent.UPLAY_VARS_RETRIEVED           = "BootstrapEvent_uplayVarsRetrieved"
BootstrapEvent.REMOTE_LOCALIZATION_RETRIEVED  = "BootstrapEvent_remoteLocalizationRetrieved"
BootstrapEvent.ICON_LIST_RETRIEVED            = "BootstrapEvent_iconListRetrieved"     <-- dead end
BootstrapEvent.GLOBAL_SERVICE_RETRIEVED       = "BootstrapEvent_globalServiceRetrieved"
BootstrapEvent.HELP_SERVICE_RETRIEVED         = "BootstrapEvent_helpServiceRetrieved"
BootstrapEvent.VIEWS_CONFIGURED               = "BootstrapEvent_viewsConfigured"
ServiceEvent.COMPLETE = "ServiceEvent_complete"  .FAILED = "ServiceEvent_failed"  .ON_TIMEOUT = "ServiceEvent_timeout"
ExternalFileEvent.LOADED = "ExternalFileEvent_loaded"   .FAILED = "ExternalFileEvent_failed"
HTTPPipeEvent.LOADED = "HTTPPipeEvent_loaded"           .FAILED = "HTTPPipeEvent_failed"
ContextEvent.STARTUP = "ContextEvent_startup"  (+ STARTUP_COMPLETE / SHUTDOWN / SHUTDOWN_COMPLETE)
NavigationEvent: PAGE_REQUEST/PAGE_READY/LEAVING_CAROUSEL/RETURNING_TO_CAROUSEL/BACK/EXIT/
                 BROWSER_EXIT="Browser_exit"/TRACKING_ACTION/SHORTCUT="Navigation_shortcut"
UpdateEvent:     CHANGE_QUOTE/UPDATE_QUOTE/CHANGE_AVATAR/UPDATE_AVATAR/CHANGE_EMAIL_PASS/
                 UPDATE_EMAIL_PASS/CHANGE_USER_INFO/UPDATE_USER_INFO/CHANGE_OPTIN/UPDATE_OPTIN/
                 BUY_REWARD/UPDATE_REWARD/DOWNLOAD_REWARD/UPDATE_PS3_REWARD_STATUS
MessageBoxEvent.BROWSER_NOTIFICATION = "browser_notification"
```
(The complete list, including `CarouselEvent`, `ControllerEvent`, `MouseEvent`, `PopupEvent`,
`TrackingEvent`, `UIEvent`, `VideoEvent` and the framework events, is in the sub-analysis and matches
the definitions at the line ranges in `class_index.txt`.)
