# Complete map of the four disc-era Uplay Flash pages

Sources: `UplayLinkApp.as`, `Splash.as`, `StartLoadingPage.as`, `connecting.as` in
`/tmp/claude-1000/-mnt-f-ClaudeHole-acb-server/774326f2-d34f-4031-9083-9bbac53a7c91/scratchpad/`.

**Evidence marking.** Every claim is tagged **[READ]** (with file:line) or **[INFER]**.
Line numbers are valid for both the original `*.as` files and the re-rendered `*_b.as` files —
they are line-for-line identical (verified by `diff` on numbered lines: 0 differing lines for the
three boot pages, 32 differing lines for `UplayLinkApp` and all of those are the *same* lines,
where `// GoToLabel (0x8C) stack=[]` became `gotoAndPlay_label("<name>")`).

**Method note (important).** The supplied decompiler `as2.py` **silently discards the operand of
`GoToLabel` (0x8C)**, rendering every frame jump as `// GoToLabel (0x8C) stack=[]`. Since
`UplayLinkApp.feu` is a *multi-frame timeline* whose entire page structure is expressed as
`gotoAndPlay(<label>)`, the page graph is invisible in the supplied `.as`. I patched a copy
(`as2b.py`, adding renderers for 0x8C `GoToLabel`, 0x8B `SetTarget`, 0x81 `GotoFrame`,
0x9F `GotoFrame2`, 0x07 `Stop`, 0x06 `Play`) and re-rendered all four files to `*_b.as`.
**All frame-label claims below come from that re-render** and can be reproduced with
`python3 as2b.py disc/media/UplayLinkApp/UplayLinkApp.feu`.

---

## 0. Shape of the four files

**[READ]** All four `.feu` files embed the *entire* disc-era ActionScript 2 library
(`com.ubisoft.uplay.*`, `com.ubisoft.fire.*`, `com.ubisoft.utils.*`, plus a handful of
newer-generation `uplay.*` UI classes). The library is identical between them; only the
timeline frame scripts differ.

| file | total action blocks | timeline (non-library) blocks | class definitions |
|---|---|---|---|
| `UplayLinkApp` | 282 | 0, 1, 276, 277, 278, 279, 280, 281 | 256 |
| `Splash` | 259 | 0, 1 | 239 |
| `StartLoadingPage` | 259 | 0, 1 | 239 |
| `connecting` | 259 | 0, 1 | 239 |

**[READ]** The 17 classes `UplayLinkApp` has that the boot pages do not:
`_global.ScrollText`, `_global.uplay.ui.components.IControllable`, `com.ubisoft.utils.NavBarMgr`,
`mx.transitions.{BroadcasterMX,OnEnterFrameBeacon,Tween}`, `mx.transitions.easing.Regular`,
`uplay.device.Controller`, `uplay.events.{ControllerEvent,MouseEvent,UIEvent}`,
`uplay.ui.components.{Button,ComboBox,List,ListItem,UIComponent}`,
`uplay.ui.managers.FocusManager`. (derived by comparing the `X = <anonfn@` assignment sets)

**[READ]** Block 0 is byte-identical across all four files (`UplayLinkApp.as:3-20`,
`Splash.as:3-20`, etc.). It is the frame script of the shared error-popup symbol: it hides
`alertIcon`, reads `UPlayVar_Platform`, and on PC builds `select_mc`/`back_mc` as
`uplay.utils.LinkAppButtomButton`, else hides them.

---

## 1. `UplayLinkApp.feu`, completely

### 1.1 Page graph

**[READ]** Five timeline frames, addressed by label. Labels recovered from `GoToLabel` operands
and confirmed present as literal strings in the container
(`strings -a UplayLinkApp.feu | grep -x intro/create/create_pc/policy/welcome`).

| label | block | `currtPage` | purpose |
|---|---|---|---|
| `intro` | 276 (`UplayLinkApp.as:24466-24756`) | `"intro"` | login form + "Register now" |
| *(unlabelled tween frame)* | 277 (`:24757-24762`) | — | two `mx.transitions.Tween` on `bubble1Mask` |
| `create` | 278 (`:24763-25224`) | `"create"` | **console** account-creation form (no DOB/country) |
| `create_pc` | 279 (`:25225-26201`) | `"create"` | **PC** account-creation form (adds DOB + country combos) |
| `policy` | 280 (`:26202-26445`) | `"policy"` | Terms-of-Use scroll page |
| `welcome` | 281 (`:26446-26526`) | `"welcome"` | confirmation page |

**[READ]** `getCurrPageID()` (`:212-224`) maps `intro→"0"`, `create→"1"`, `policy→"2"`,
`welcome→"3"`, otherwise `"undefined"`. This id is the `PAGE=` field of every tracking tag.

**[READ] Complete list of every `gotoAndPlay(<label>)` in the file** — there are exactly 11,
in only three functions:

| line | caller | target | trigger |
|---|---|---|---|
| 210 | `goBack()` | `intro` | `currtPage=="create"`, B (BUTTON2) / Backspace / `back_mc` |
| 217 | `goBack()` | `create_pc` | `currtPage=="policy"` and platform==PC and `creationPageDebug` |
| 219 | `goBack()` | `create` | `currtPage=="policy"` otherwise |
| 682 | `LinkAppGoToPageObj.onEvent` | `intro` | host event arg1=`"1"` |
| 688 | `LinkAppGoToPageObj.onEvent` | `create_pc` | host event arg1=`"2"`, PC |
| 690 | `LinkAppGoToPageObj.onEvent` | `create` | host event arg1=`"2"`, non-PC |
| 696 | `LinkAppGoToPageObj.onEvent` | `policy` | host event arg1=`"3"` |
| 700 | `LinkAppGoToPageObj.onEvent` | `welcome` | host event arg1=`"4"` |
| 713 | `LinkAppLoadCreationPageObj.onEvent` | `create_pc` | host event, PC |
| 728 | `LinkAppLoadCreationPageObj.onEvent` | `create` | host event, non-PC |
| 26306 | `declineBtnReleased()` | `intro` | Decline on the ToU page |

**[READ]** `goBack()` (`:202-221`) returns immediately (does nothing) when `currtPage` is
`"intro"` or `"welcome"`. **[INFER, from the exhaustive list above]** Therefore, once the page
is on `intro`, **there is no path in Flash to `create`, `create_pc`, `policy` or `welcome`
except through the two host-raised events `UplayLinkAppGoToPage` and `UplayLoadCreationPage`.**
This is the single most load-bearing fact in the file.

### 1.2 The `intro` (login) page — block 276, `UplayLinkApp.as:24466-24756`

Movie clips: `email_mc`, `passWord_mc` (both text-field symbols with `label`, `textInput`,
`redX` children and frames `focused`/`unfocused`), `loginBtn`, `registerBtn` (frames `on`/`out`
with a `label`), `main.mainTitle`, `regText`, `loginTitle`, `regTitle`, `buttonControls`,
`navbar_mc`, `exit_mc`, `back_mc`.

**[READ] Labels set on load (`:24713-24724`)**, all via `com.ubisoft.utils.Locale.instance.getValue`:
`main.mainTitle=IGA_Register`, `email_mc.label=IGA_Username`, `passWord_mc.label=IGA_Password`,
`loginBtn.label=IGA_Submit`, `registerBtn.label=IGA_Register_now`, `regText=IGA_Message`,
`loginTitle=IGA_ACCOUNT`, `regTitle=IGA_NO_ACCOUNT`, plus `buttonControls.{backButton=IGA_backbutton,
selectButton=Select, uplayButton=IGA_Confirmation_Gotouplaybutton, exitButton=Exit}`.

**[READ] Handlers (`:24725-24730, 24752-24753`)**
```
loginBtn.onRelease     = loginBtnRelease        loginBtn.onRollOver     = loginBtnRollOver
registerBtn.onRelease  = registerBtnRelease     registerBtn.onRollOver  = registerBtnRollOver
email_mc.onRelease     = emailBtnRelease        passWord_mc.onRelease   = passwordBtnRelease
exit_mc.hit_area.onRelease = requestExitLinkApp back_mc.hit_area.onRelease = goBack
```

**[READ] `loadIntroPage()` (`:24685-24712`)** — runs at frame entry (`:24756`). Sets
`Curr_mc = registerBtn` (initial focus is **Register now**, not Submit), wires
`ArrowLeft/ArrowRight = ArrowLeftRightIntro`, `buttonSelect = buttonSelectIntro`,
`handelUp/Down/Tab = handelUpIntro/handelDownIntro/handelTabIntro`, `goToBrowser = null`,
`currtPage = "intro"`, `currNavBar = navBarIntro`, clears both red X marks, and `stop()`s.
On PC it hides `navbar_mc` and builds `exit_mc`/`back_mc` as `LinkAppButtomButton`s; on console
it shows `navbar_mc` and hides `exit_mc`/`back_mc`.

**[READ] `navBarIntro()` (`:24678-24684`)** — console: `NavBarMgr.instance.Init(navbar_mc, "Exit", "Select", "")`.

**[READ] Focus ring (`handelDownIntro` `:24614`, `handelUpIntro` `:24657`, `handelTabIntro` `:24636`)**
Down: `email_mc → passWord_mc → loginBtn → email_mc`. Up: reverse.
Tab adds `loginBtn → registerBtn → email_mc`.
Left/Right (`ArrowLeftRightIntro` `:24591`) toggles `loginBtn ↔ registerBtn` only.

**[READ] `loginBtnRelease()` (`:24519-24531`)**
```
SoundController.playEventSound(SELECT_EVENT)
sendSelectButtonTag("Submit")                        -> Send("UPlayTrackingSend", ...)
if (TextStrEmail == "" || TextStrpassword == "") {
    setTextfieldValid(email_mc,    TextStrEmail    == "")   // shows red X
    setTextfieldValid(passWord_mc, TextStrpassword == "")
    init("", missingParameterErrorCode, "OK", false)        // local error popup
} else {
    SendToBrowser.uplayUbiSignin(TextStrEmail, TextStrpassword)  -> Send("UplayUbiSignin", e, p)
    showUbiPopupLoading()                                        // modal spinner
}
```
**There is no other validation on the login page** — no email-format, no length, no character
test. `isEmailValid`/`isPasswordValid`/`isUserNameValid` are used only by the creation pages.

**[READ] `registerBtnRelease()` (`:24491-24496`)**
```
playEventSound(SELECT_EVENT); sendSelectButtonTag("RegisterNow")
SendToBrowser.uplayGoToCreationPage()   -> Send("UplayGoToCreationPage", "")
showUbiPopupLoading()
```

**[READ] Text entry, console path (`buttonSelectIntro` `:24575-24590`)** — when `Curr_mc` is
`email_mc` or `passWord_mc` and platform **is not** PC:
`SendToBrowser.keyboardDisplay(strUserName|strPassword, currentValue, "KEYBOARD_DEFAULT"|"KEYBOARD_PASSWORD")`
→ `Send("UPlayKeyboardDisplay", title, defaultText, 0, mode)` (`:900`).
The reply arrives on `ExtendedEvents.UPlayKeyboardReceive` (see 1.7).

**[READ] Text entry, PC path** — same sites, PC branch: `updateTextInput(value, true, "255"|"25")`
(`:334-366`), which sets `Curr_InputText`, renders a `|` caret, and calls
`SendToBrowser.startWinEditBox("0", value, maxLen, String(value.length))`
→ `Send("UPlayStartWinEditBox", id, str, maxLength, cursorPos)` (`:908`).
Field caps: email/username `"255"`, password `"25"` on the intro page.

**[READ] Password masking** — `getStarsString(str)` (`:145-158`) returns one `*` per character;
every password display goes through it.

### 1.3 The `create` page, console — block 278, `UplayLinkApp.as:24763-25224`

Movie clips: `regUserName_mc`, `regEmail_mc`, `regPassword_mc`, `regConfPassword_mc`,
`checkB1_mc`, `checkB2_mc`, `register_btn`, `usernameInfos_mc`, `passwordInfos_mc`,
`useremailInfos_mc`, `info`, `labelOptin1`, `labelOptin2`.

**[READ] Labels (`:25186-25193`)** `IGA_Email`, `IGA_Username`, `IGA_Password`,
`IGA_Confirmpassword`, `IGA_Submit`, `IGA_Creation_Introline`, `IGA_Creation_Optin2`,
`IGA_Creation_Optin1`; plus `closebutlabel=IGA_Closebutton`,
`passwordDontMatchErrorCode=PasswordDontMatch`.

**[READ] Field length arguments**: username `"15"`, email `"25"`, password `"16"`,
confirm `"16"` (`:24775-24786`).

**[READ] Focus ring (`handelDownReg` `:25024`, `handelUpReg` `:25091`)**
`regUserName_mc → regEmail_mc → regPassword_mc → regConfPassword_mc → checkB1_mc → checkB2_mc
→ register_btn → regUserName_mc`. Left/Right (`ArrowLeftReg`/`ArrowRightReg` `:24892/24906`)
move between a text field and its adjacent `usernameInfos_mc`/`passwordInfos_mc` "?" button.

**[READ] `createBtnSelected()` (`:24932-24977`) — the full validation ladder**
```
sendSelectButtonTag(GetOptionID())
invalidPassword  = !isPasswordValid(regStrPassword)
invalidUserEmail = !isEmailValid(regStrEmail)
invalidUserName  = !isUserNameValid(regStrUserName)

1. if (regStrPassword=="" || regStrEmail=="" || regStrUserName=="" || regStrConfPassword=="")
       updateMissingParameterX();      // red X on every empty field
       init("", missingParameterErrorCode, "OK", false)
2. else if (invalidUserName || invalidUserEmail || invalidPassword)
       updateTextfieldValidation();
       init("", invalidParameterErrorCode, "OK", false)
3. else if (regStrPassword != regStrConfPassword)
       invalidPassword = true; updateTextfieldValidation();
       init("", passwordDontMatchErrorCode, "OK", false)
4. else
       clear all invalid flags; updateTextfieldValidation(); showUbiPopupLoading()
       ubiProInfos        = regCheckBox1Checked ? "ubiProInfos"        : ""
       thirdPartyProInfos = regCheckBox2Checked ? "thirdPartyProInfos" : ""
       SendToBrowser.uplayUbiAccountValidateInfos(user, email, password, ubiProInfos, thirdPartyProInfos)
          -> Send("UplayValAccCreationInfo", user, email, password, opt1, opt2)   // 5 of 9 slots
```

**[READ] `GetOptionID()` (`:222-234`)**: `checkbox1 && checkbox2 → "3"`, `checkbox1 only → "1"`,
`checkbox2 only → "2"`, neither → `"0"`. Sent as the tracking `VALUE=`.

**[READ] Validation predicates** (all defined once, in frame 1):

* `isPasswordValid(pw)` (`:27-64`, raw ops verified at `0x003E39-0x003F6A`)
  – `pw.length < 1` → `false`.
  – Scans every character against `["0".."9"]`; `hasDigit` set when any char is a digit,
    `allDigits` cleared when any char is not.
  – Returns `(!allDigits) && hasDigit` — i.e. **the password must contain at least one digit and
    at least one non-digit.** No minimum length beyond 1 and no maximum here (the field caps at 16).
  – Leaves a `trace("isNum :"+…)` per character.
* `isUserNameValid(name)` (`:66-72`, raw ops `0x003F8E-0x003FC9`) — `false` if `length < 3` or
  `length > 15`; else `true`.
* `isEmailValid(email)` (`:73-89`, raw ops `0x003FE7-0x00409E`)
  – `length < 5` → `false`.
  – `at = email.lastIndexOf("@")`; if `at < 1` **or** `at == eLength-1` → trace + `false`.
  – `dot = email.lastIndexOf(".")`; if `dot < 4` **or** `dot == eLength-1` → trace + `false`.
  – else `true`.
  – **[READ] `eLength` is never assigned anywhere in the file** (`grep -n eLength` gives only
    these two reads; the string appears once in the container). It is `undefined`, so
    `eLength-1` is `NaN` and both `== NaN` comparisons are always false. **The "must not be the
    last character" halves of both rules are dead.** Effective rule: length ≥ 5,
    last `@` at index ≥ 1, last `.` at index ≥ 4.

**[READ] Known defect on this frame.** `regTextInputRollOut()` (`:24764-24788`) and
`regUpdateInputTextStr()` (`:24800-24838`) call `updateTextInput` with **two** arguments
(`updateTextInput(regStrUserName, "15")`) while the function is declared with three
(`textInput, bSelecte, textLng`, `:334`). Verified in raw bytecode: `Push 'regStrUserName',
'15', GetVariable regStrUserName, Push int 2, CallFunction` at `0x0B163A-0x0B164E`. So
`bSelecte` receives the string `"15"` (truthy) and `textLng` is `undefined`. The equivalent
functions on the `create_pc` frame (block 279, `:25279`, `:25317`) pass three arguments
correctly. **[INFER]** On PS3 this path is only reachable by mouse rollout, so it is unreachable
in practice; on PC the `create_pc` frame is used instead, so the bug never fires there either.

### 1.4 The `create_pc` page — block 279, `UplayLinkApp.as:25225-26201`

Everything from `create`, plus four `uplay.ui.components.ComboBox` instances and a
`uplay.ui.managers.FocusManager`.

**[READ] Combo construction (`:26105-26127`)**
```
comboBoxCountry = new ComboBox(comboCountry_mc);  dropdownHeight 211
comboDOBday     = new ComboBox(DOBday_mc);        dropdownHeight 211
comboDOBmon     = new ComboBox(DOBmon_mc);        dropdownHeight 211
comboDOByear    = new ComboBox(DOByear_mc);       dropdownHeight 211
each: addEventListener(UIEvent.CHANGE, onComboBoxChange) and (UIEvent.CANCEL, onComboBoxCancel)
focusManager = new FocusManager(this)
focusManager.addEventListener(UIEvent.REQUEST_FOCUS, Proxy.create(this, onRequsetFocus))
focusManager.registerControllable(comboBoxCountry, 2)
focusManager.registerControllable(comboDOBmon,     3)
focusManager.registerControllable(comboDOBday,     4)
focusManager.registerControllable(comboDOByear,    5)
```

**[READ] Country list handling — exactly how `UplayLoadCreationPage`'s `|`-joined lists are used**

1. Split (`LinkAppLoadCreationPageObj.onEvent`, `:709-713`), **PC branch only**:
   ```
   arrCountryNames = arg1.split("|")     // display names
   arrCountryCodes = arg2.split("|")     // ISO-ish codes
   trace("arrCountryNames[52] =" + arrCountryNames[52])
   gotoAndPlay("create_pc")
   ```
   No length check, no trimming, no case handling, and **no check that the two arrays are the
   same length**. `arrCountryNames`/`arrCountryCodes` are frame-1 globals (`:568-569`).
2. Build the combo source (`:26130-26136`):
   ```
   source = []
   for (i = 0; i < arrCountryCodes.length; i++)
       source.push({label: arrCountryNames[i], data: arrCountryCodes[i]})
   comboBoxCountry.source = source
   ```
   The loop is driven by **`arrCountryCodes.length`** — a short name list yields `undefined`
   labels rather than an error.
3. Default selection (`:26137-26150`):
   ```
   if (currCountry == -1) {                                   // first visit
       countryID = SendToBrowser.getPlatformLocale()          // Get("UPlaySynchFunctionCall","getPlatformLocale",…)
       for (i…) if (arrCountryCodes[i] == countryID) currCountry = i     // exact, case-sensitive
       if (currCountry == -1) comboBoxCountry.prompt = Locale("IGA_Country")
       else { comboBoxCountry.currentSelectedIndex = currCountry
              comboBoxCountry.prompt = arrCountryNames[currCountry] }
   } else { currentSelectedIndex = currCountry; prompt = arrCountryNames[currCountry] }
   ```
   **The match is `==` against the raw platform locale string**, so the server-supplied codes
   must match whatever `getPlatformLocale` returns byte-for-byte (`Main.feu` compares the same
   value to the literal `"JP"`, `Main.feu.as:2386` — **[INFER]** two-letter uppercase region).
4. On submit (`:26071-26078`): `countryCode = comboBoxCountry.selectedItem.data`;
   `fromEUCheckB = IsUserFromEU(countryCode)`; then a second linear scan of `arrCountryCodes`
   re-derives `currCountry` so the selection survives a round trip through the ToU page.

**[READ] `IsUserFromEU(code)` (`:25612-25623`)** lower-cases the code and tests membership of
`EUCountry` (`:26018`):
`at be bg dk ee fi fr de gr hu ie it lv lt lu nl pl pt ro sk si es se gb mt cy cz`.
Its only consumer is the ToU page's mandatory-consent checkbox.

**[READ] Date-of-birth combos (`:26151-26180`)**
```
sourceDays  : i=0..30   {label:String(i+1), data:String(i+1)}     -> always 1..31
sourceMons  : i=0..11   {label:String(i+1), data:String(i+1)}     -> always 1..12
sourceYears : i = Number(SendToBrowser.getCurrYear()); while (i > 1904) push {label:String(i),data:String(i)}; i--
```
So the year list is `currentYear .. 1905` descending, and `getCurrYear` is a **synchronous host
call** (`Get("UPlaySynchFunctionCall", "getCurrYear", "_global.TempVariable")`, `:974-978`).
Prompts when nothing is selected: `Textbox_dd`, `Textbox_mm`, `Textbox_yyyy`.
Re-selection uses `currentSelectedIndex = currDay-1 / currMon-1 / (currYearLocal - currYear)`.

**[READ] `isUserDOBdayInvalid()` (`:25455-25479`)**
```
no day selected                       -> invalid
day < 29                              -> valid
month is 1,3,5,7,8,10,12 (is31DayMon) -> valid
day == 31                             -> invalid
month != 2                            -> valid
day == 30                             -> invalid          (i.e. Feb 30 rejected)
year selected                         -> return !isLeapYear(year)   (Feb 29 valid only in leap years)
otherwise                             -> valid
```
`isLeapYear(y)` (`:25481-25490`): `y%4==0 && (y%100!=0 || y%400==0)`.

**[READ] `createBtnSelected()` on `create_pc` (`:25625-25674`)**
```
invalidDOBday    = isUserDOBdayInvalid()
invalidDOBmon    = !comboDOBmon.selectedItem
invalidDOBdyear  = !comboDOByear.selectedItem
invalidCountry   = !comboBoxCountry.selectedItem
currDay/currMon/currYear cached from the combos when present

1. any of {password, email, username, confirm} == "" OR any of the four combos unselected
       -> updateMissingParameterPCX(); init("", missingParameterErrorCode, "OK", false)
2. invalidUserName || invalidUserEmail || invalidPassword || invalidDOBday
       -> updateValidationX();       init("", invalidParameterErrorCode, "OK", false)
3. password != confirm
       -> invalidPassword = true; updateValidationX(); init("", passwordDontMatchErrorCode, "OK", false)
4. else showUbiPopupLoading() and
   Send("UplayValAccCreationInfo",
        regStrUserName, regStrEmail, regStrPassword,
        ubiProInfos|"" , thirdPartyProInfos|"",
        comboBoxCountry.selectedItem.data,
        comboDOBmon.selectedItem.data,      // "1".."12"
        comboDOBday.selectedItem.data,      // "1".."31"
        comboDOByear.selectedItem.data)     // "1905".."currentYear"
```
`updateMissingParameterPCX()` (`:25956`) and `updateValidationX()` (`:25966`) drive `redX` on
the four text fields plus `mon_redX`, `day_redX`, `year_redX`, `country_redX`.

**Note [READ]:** `createBtnSelected` clears `invalidDOByear` and `invalidDOBCountry`
(`:25659-25660`) but `updateValidationX` reads `invalidDOBdyear` and `invalidCountry`
(`:25971-25973`). Two of the four "clear the marks" writes go to variables nothing reads —
a second live typo in this frame.

### 1.5 The `policy` (Terms-of-Use) page — block 280, `UplayLinkApp.as:26202-26445`

**[READ] Content source.** The ToU text is *not* fetched. It arrives as the trailing arguments
of the `UplayLinkAppGoToPage` event (`:693-697`):
```
ubiTOU = arguments.slice(1)          // everything after the page id "3"
if (ubiTOU.length == 1) ubiTOU.push("")   // ScrollText needs >= 2 chunks
gotoAndPlay("policy")
```
and is rendered by `scrollText = new ScrollText(policyMC, ubiStatement, ubiTOU)` (`:26404`),
where `ubiStatement = Locale("IGA_TOU_TITLE")`.

**[READ] `_global.ScrollText` (`UplayLinkApp.as:24327-24466`)** — `SCROLL_INCREMENT = 150`,
`NORMALIZE_ARROWS_TIME = 250` ms, `MAXIMUM_CHARACTERS = 2000`, `LINE_BUFFER = 200`. It lays
each chunk of `ubiTOU` into its own `txt.htmlText` box inside `policyMC.container` and shows/hides
boxes as the container scrolls. **[INFER]** the host is expected to split the ToU into
≤2000-character chunks, one per argument.

**[READ] Widgets and labels (`:26379-26398`)**
`acceptBtn.label = IGA_TOU_Acceptbutton`, `declineBtn.label = IGA_TOU_Declinebutton`,
`checkB3_mc.label = IGA_TOU_ProcessingStorage`. `Mouse.addListener` with an
`onMouseWheel` that scrolls `scrollText` when `bscrollText`.

**[READ] Entry (`:26403-26424`)**
```
currtPage = "policy"
if (fromEUCheckB) { Curr_mc = checkB3_mc; regCheckBox3Checked = false; UbpateCheckBoxState(checkB3_mc,true,false) }
else              { Curr_mc = acceptBtn;  SelectSimple(acceptBtn) }
checkB3_mc._visible = fromEUCheckB          // the consent box exists only for EU users
handelDown/Up/Tab = handelDownPolicy/handelUpPolicy/handelTabPolicy
buttonSelect = buttonSelectPolicy;  ArrowLeft = ArrowRight = ArrowLeftRightPolicy
navBarPolicy() -> Init(navbar_mc,"Exit","Select","Back"); stop()
```

**[READ] `acceptBtnReleased()` (`:26289-26301`), raw ops verified at `0x0BAD3A-0x0BAE33`**
```
playEventSound(SELECT_EVENT); sendSelectButtonTag("Accept")
if (fromEUCheckB && !regCheckBox3Checked)
        init("", missingParameterErrorCode, "OK", false)     // EU consent is mandatory
else {
        showUbiPopupLoading()
        SendToBrowser.uplayCreateUbiAccount(regStrUserName, regStrEmail, regStrPassword)
             -> Send("UplayCreateUbiAccount", user, email, password)
}
```
Note the account is created from **three** fields only; the opt-ins, country and DOB were already
handed to the host by `UplayValAccCreationInfo` on the previous page.

**[READ] `declineBtnReleased()` (`:26302-26306`)** — `sendSelectButtonTag("Decline")` then
`gotoAndPlay("intro")`. This is a purely local transition; no `Send`.

### 1.6 The `welcome` page — block 281, `UplayLinkApp.as:26446-26526`

**[READ]**
```
welcomeTitle.text = Locale("IGA_Confirmation_1stline")
welcome.html = true
welcome.htmlText = (UbiUserFirstWelcom == "1") ? Locale("IGA_Confirmation_textbody")
                                               : Locale("IGA_Reconfirmation_textbody")
uplayBtn.label = Locale("IGA_Confirmation_Gotouplaybutton");  exitBtn.label = Locale("Exit")
currtPage = "welcome"; Curr_mc = uplayBtn; handelUp/Down/Tab = handelUpDownWelcome
ArrowLeft = ArrowRight = null; buttonSelect = buttonSelectWelcome
navBarWelcome() -> Init(navbar_mc,"Exit","Select","")   // no Back
stop()
```
`UbiUserFirstWelcom` is set from **arg2** of `UplayLinkAppGoToPage` when arg1 == `"4"`
(`:698-700`); it defaults to `"1"` (`:606`).

**[READ] `goToBrowserWelcome()` (`:26453-26460`)**
```
tag = new LinkAppTagObject(getCurrPageID(), "UPlayButton")
SendToBrowser.sendLinkAppTagObject(tag)      -> Send("UPlayTrackingSend", …)
showUbiPopupLoading()
SendToBrowser.uPlayLoadBrowser()             -> Send("UPlayLoadBrowser", "")
```
`exitBtn` → `requestExitLinkApp()`.

### 1.7 Every `ExtendedEvents` listener registered by this page

**[READ]** Registered directly in the frame-1 script (`UplayLinkApp.as:676-704`):

| event | listener object | arguments and what is done with each |
|---|---|---|
| `UPlayKeyboardReceive` | `KeyboardReceived` (`:676`) | `(arg1, arg2)`. `arg1` must be `"OK"` (any other value is ignored / on the intro page it silently does nothing). `arg2` is the text. The `.onEvent` body is **re-assigned by each frame**: intro `:24732-24741` writes into `TextStrEmail`/`TextStrpassword` by `Curr_mc`; `create` `:25199-25213`; `create_pc` `:26019-26033` — each routes to `regStrUserName`/`regStrEmail`/`regStrPassword`/`regStrConfPassword` by `Curr_mc` and redraws the field (passwords through `getStarsString`). |
| `UplayLinkAppGoToPage` | `LinkAppGoToPageObj` (`:678`) | `onEvent(arg1, arg2)` with `preload_args` so `arguments` is also available. First: `removeUbiPopupLoading()` — **this is what clears the spinner**. `arg1=="1"` → `intro`. `arg1=="2"` → `create_pc` (PC + `creationPageDebug`) else `create`. `arg1=="3"` → `ubiTOU = arguments.slice(1)`; if only one chunk, append `""`; → `policy`. `arg1=="4"` → `UbiUserFirstWelcom = arg2`; → `welcome`. Any other value: spinner cleared, no navigation. **All ids are compared as strings.** |
| `UplayLoadCreationPage` | `LinkAppLoadCreationPageObj` (`:704`) | `onEvent(arg1, arg2, arg3, arg4)`. First `removeUbiPopupLoading()`. **PC + `creationPageDebug`:** `arrCountryNames = arg1.split("|")`, `arrCountryCodes = arg2.split("|")`, → `create_pc`; arg3/arg4 unused. **Console:** the *prefill* is guarded by `if (!initCreationPage)` (navigation is not, see §2.3) — `regStrUserName = arg1`, `regStrEmail = arg2` (prefill), `arg3 == "fromUS"` → tick **both** opt-in boxes, else write `boxStatusReg1/boxStatusReg2 = false` (**[READ]** two more variables nothing else reads — the intended `regCheckBox1Checked/2` are left untouched), `arg4 == "fromEU"` → `fromEUCheckB = true` else `false`; → `create`; then `initCreationPage = true`. |
| `UPlayMessageBox` | anonymous, in `setupErrorListener()` (`:519-526`) | `onEvent(title, message, captionButton, quitBrowser)`. `quitBrowser` is coerced: `String(q).toLowerCase() == "true"`. Calls `init(title, message, captionButton, bool)`. |
| `UPlayWinEditBoxOnChange` | `listenerBrowserKeyboard` (`:441-451`), **PC only** | `onEvent(id, newStr, cursorPos)` → if `textInputSelected`, `updatecurrInputText(newStr, Number(cursorPos))`, which rewrites the field with a `|` caret at `cursorPos` (masking with `*` when `isPassword`). Registered by `addBrowserKeyboardListener()` (`:674`), torn down by `removeBrowserKeyboardListener()` which also `Send`s `UPlayStopWinEditBox`. |

**[READ]** Six further `ExtendedEvents` names are referenced only from library classes that the
link-app frames never instantiate: `UPlayDownloadFileCompleted`, `UPlayDownloadFileProgressError`
(image/file loaders, `BrowserBridge`), `UPlayServiceResponse` (`BrowserBridge`, `BootstrapService`),
`UPlayMarketplaceResult`, `UPlayMarketplaceSKUInfoResult` (rewards pages),
`UPlayStringsValidated` (`VirtualKeyboardManager`), `UplayThemeInstallerEvent` (theme installer).

### 1.8 Every `Send` this page can issue

**[READ]** `com.ubisoft.uplay.browser.SendToBrowser` (`UplayLinkApp.as:803-1039`) is the single
bridge wrapper. Its full method table, with the exact `Send` name and argument order:

| method | `Send(...)` |
|---|---|
| `serviceCallGET` | `("UPlayServiceCallGET", url, requestID)` `:820` |
| `serviceCallPOST` | `("UPlayServiceCallPOST", url, xmlRequest, requestID)` `:824` |
| `installTheme` | `("UplayInstallTheme", themeUrl, themeFileSize)` `:828` |
| `serviceCancelRequest` | `("UPlayServiceCancel", requestID)` `:832` |
| `downloadFile` | `("UPlayDownloadFile", fileUrl)` `:836` |
| `cancelFileDownload` | `("UPlayCancelDownloadFile", fileUrl)` `:840` |
| `playSound` | `("UPlayPlaySound", soundFile)` `:844` |
| `stopSound` | `("UPlayStopSound", soundFile)` `:848` |
| `openURLInBrowser` | `("UPlayMarketplaceInBrowser", url)` `:852` |
| `sendMarketPlaceCheckOut` | `("UPlayMarketplaceCheckout", productId)` `:856` |
| `getPS3SKUInfo` | `("UPlayMarketplaceSKUInfo", productIds)` `:860` |
| `playVideo`/`stopVideo`/`pauseVideo` | `("UPlayPlayVideo", name, loop)` / `("UPlayStopVideo", n)` / `("UPlayPauseVideo", n)` `:864-876` |
| `loadExternalVideo`/`unloadExternalVideo` | `("UPlayLoadExternVideo", tex, url, size)` / `("UPlayUnloadExternVideo", tex)` `:878-882` |
| `videoGetSummary`/`videoGotoFrame`/`videoSetVolume` | `("UPlayVideoGetSummary", n)` / `("UPlayVideoGotoFrame", n, frame)` / `("UPlayVideoSetVolume", n, vol)` `:884-895` |
| `keyboardDisplay` | `("UPlayKeyboardDisplay", titleWindow, defaultText, 0, keyboardMode)` — mode defaults to `"KEYBOARD_DEFAULT"` when `""` `:896-902` |
| `validateStrings` | `("UPlayValidateStrings", a[0]…a[9])` `:903-906` |
| `startWinEditBox` | `("UPlayStartWinEditBox", id, str, maxLength, cursorPos)` `:907-910` |
| `stopWinEditBox` | `("UPlayStopWinEditBox", "")` `:911-914` |
| `quitBrowser` | `("UPlayReturnToGame", "")` `:915-918` |
| `cancelLoadingPackage` | `("CancelPackageLoading", "")` `:919-922` |
| `loadMovie2` / `loadMovie2withprogress` | `("UPlayLoadMovie", movieRelativeUrl, packageRelativeUrl)` `:923-935` |
| `preloadPackage` | `("UPlayPreloadPackage", packageName)` `:936-939` |
| `messageBoxReturn` | `("UPlayMessageBoxReturn", buttonId)` `:990-993` |
| `uiMessageBoxPause` / `uiMessageBoxResume` | `("UPlayUIMessageBoxPause", "")` / `("UPlayUIMessageBoxResume", "")` `:994-1001` |
| `sendTrackingTag` | `("UPlayTrackingSend", tag, value)` `:1002-1006` |
| **`uplayGoToCreationPage`** | `("UplayGoToCreationPage", "")` `:1007-1010` |
| **`uplayUbiSignin`** | `("UplayUbiSignin", email, password)` `:1011-1014` |
| **`uplayCreateUbiAccount`** | `("UplayCreateUbiAccount", userName, email, password)` `:1015-1018` |
| **`uplayUbiAccountValidateInfos`** | `("UplayValAccCreationInfo", userName, email, password, ubiProInfos, thirdPartyProInfos, countryID, DOBmon, DOBday, DOByear)` `:1019-1022` |
| **`uPlayLoadBrowser`** | `("UPlayLoadBrowser", "")` `:1023-1026` |
| `sendBrowsingTrackingTagObject` / `sendLinkAppTagObject` | `("UPlayTrackingSend", tag.TAG, tag.value + "&TIME_SPENT=" + secondsSinceLastSend)` `:1027-1038` |

**Synchronous `Get` reads** (`:940-980`, `UPLAY_SYNCH_FUNCTION_CALL = "UPlaySynchFunctionCall"` `:1036`):
`getVariable(key)` → `Get(key, "_global.TempVariable")`; `getAllVariables` → `Get("UPlayVar_GetAll", …)`;
`setVariable(key,value)` → `Set(key, TempVariable)`;
`convertLocalTime2UTC` / `convertUtcTime2Local` / `getPlatformLocale` / `getCurrYear`
→ `Get("UPlaySynchFunctionCall", <fnName>, [arg,] "_global.TempVariable")`.

**[READ] `UPlayVar_*` keys read by this file** (`grep -oE '"UPlayVar_[A-Za-z0-9_]*"'`):
`UPlayVar_Platform` (×7), `UPlayVar_StrXML` (×2), `UPlayVar_TitleId`, `UPlayVar_GameLanguage`,
`UPlayVar_LoginToken`, `UPlayVar_WebServiceBaseUrl`, `UPlayVar_GameCode`,
`UPlayVar_DynContentBaseUrl`, `UPlayVar_SystemUserName`, `UPlayVar_UbiPassword`,
`UPlayVar_BrowserLoadingPage`, `UPlayVar_GetAll`.
All values arrive **XML-wrapped**: `doGetVarsParse` (`:4-10`) parses the returned string as XML
and takes `firstChild.nodeValue`.

**[READ] Which `Send`s the link-app pages actually reach.** Walking the frame scripts:
`UplayUbiSignin`, `UplayGoToCreationPage`, `UplayValAccCreationInfo`, `UplayCreateUbiAccount`,
`UPlayLoadBrowser`, `UPlayKeyboardDisplay`, `UPlayStartWinEditBox`, `UPlayStopWinEditBox`,
`UPlayPlaySound`, `UPlayStopSound`, `UPlayTrackingSend`, `UPlayMessageBoxReturn`,
`UPlayReturnToGame`.
Everything else in the table above is library code that no link-app frame invokes.

**[READ] There is no `ExitLinkApp` in this file.** `grep -c ExitLinkApp` matches only the local
function name `requestExitLinkApp` and `sendLinkAppTagObject`; `strings -a UplayLinkApp.feu`
shows no such Send name. **The link app's exit path is `UPlayReturnToGame`** (via
`ReturnToGameMsgMC.quitBrowser`, `:21513-21515`), which is in the always-registered main set.

### 1.9 Tracking

**[READ] `LinkAppTagObject` (`UplayLinkApp.as:1094-1112`)**
```
TAG   = "LINKAPP_VIEW"
value = "&PAGE=" + page + "&ACTION=" + action + "&VALUE=" + value + "&ADVSTAT=" + advstat
```
`sendLinkAppTagObject` (`:1030-1038`) emits
`Send("UPlayTrackingSend", "LINKAPP_VIEW", value + "TIME_SPENT=" + round((now - _lastSentTime)/1000))`
— note the browser variant appends `"&TIME_SPENT="` but the link-app variant appends
`"TIME_SPENT="` **without the leading `&`** (`:1029` vs `:1036`). Read, not inferred.

**[READ] Every tag the link app can send**
`sendSelectButtonTag(v)` (`:235-239`) → `(currentPageId, "SelectButton", v)` with `v` ∈
`"Submit"`, `"RegisterNow"`, `GetOptionID()` (`"0".."3"`), `"Accept"`, `"Decline"`,
`"UPlayButton"`, `"FailurePopUp"`.
`requestExitLinkApp()` (`:240-250`) → `(currentPageId, "ExitButton")`.
`PopMessageUI._returnToGame` (`:2683`) additionally emits
`Send("UPlayTrackingSend", "UPLAY_CANCEL", "language=" + gameLanguage + "&context=startup")`
when `isCanceledLoading`.

### 1.10 Popups, errors and the modal spinner

**[READ] `showUbiPopupLoading()` (`:251-256`)**
```
PopLoadingIcon_mc = loading_holder_mc.attachMovie("loadingPopIcon", "PopLoadingIcon_mc", getNextHighestDepth())
PopLoadingIcon_mc.connectingTxt.text = UbiWaiting     // Locale("IGA_Loadingpage")
LinkAppLoadingNavBar()                                // nav bar reduced to "Exit"
showPopupLoading = true
```
**[READ] `removeUbiPopupLoading()` (`:257-261`)** removes the clip, restores `currNavBar()`,
clears the flag. **It is called from exactly three sites**: `LinkAppGoToPageObj.onEvent` (`:680`),
`LinkAppLoadCreationPageObj.onEvent` (`:706`), and `init()` (`:496`).

**[READ] The spinner is modal.** `onGamePadEvent` (`:284-330`): when `showPopupLoading`, only
`BUTTON4` (`= 8`, `:1546`) is handled — it plays the select sound, clears the flag and calls
`requestExitLinkApp()`. Every other button returns without effect. `onStickChangedEvent`
(`:396-427`) and `keyboardListener.onKeyDown` (`:611-668`, which handles `Esc`=27 the same way)
have the same guard. **There is no timer** anywhere in the page that clears the spinner.

**[READ] `init(title, msg, captionButton, quitBrowser)` (`:494-517`)** — the single popup entry point
```
if (title == "") title = Locale("Error")
removeUbiPopupLoading(); showPopupError = true; LinkAppErrorNavBar()
if (showPopupInfos) hidePopupInfosPC()
_paramGivenByBrowser = {titleParam, msgParam, captionButtonParam}
buttons = captionButton.split("|")
if (buttons.length == 1) {
    if (quitBrowser) type = {OK_BROWSER_EXIT,   "error_icon",     HIGH_PRIORITY}
    else             { if (currtPage=="intro") submitFailer = true
                       type = {OK_BROWSER,      "important_icon", HIGH_PRIORITY} }
} else               type = {QUITCANCEL_BROWSER,"important_icon", LOW_PRIORITY}
ErrorManager.getInstance().popNewMessage(title, msg, type.popMessageType, null, type.icon, type.priority)
ErrorManager.getInstance().popMessage.mcPop().finishLoading = popMessageOnLoad
```
`popMessageOnLoad` (`:484-493`) splits `captionButtonParam` on `|` again and writes
`label_2` (single button) or `label_1`+`label_2` (two buttons), then `controlSelectBtn` loads
`../PS3/X.png` / `../Xbox/A.png` / `../Win/pc_A.png` by platform (`:470-483`).

**[READ] `PopMessageType` values (`:2478-2486`)**: `Quit`, `Ok`, `QuitCancel`, `TryAgainCancel`,
`YesNoCancel`, `Ok_BROWSER`, `QUITCANCEL_BROWSER`, `OK_BROWSER_EXIT`.
**[READ] Button behaviour (`PopMessageUI`, `:2578-2699`)**
* `okAction_browser` → OK sends `Send("UPlayMessageBoxReturn","0")` then hides.
* `okAction_browserExit` → OK runs `_returnToGame`.
* `quitCancelAction_browser` → Yes runs `_returnToGame`; Cancel sends `messageBoxReturn("0")`.
* `_returnToGame` (`:2673-2698`) sends `messageBoxReturn("0")` for `OK_BROWSER`/`QUITCANCEL_BROWSER`,
  optionally the `UPLAY_CANCEL` tracking tag, then attaches `ReturnToGameMsgMC`, which after
  **300 ms** calls `SendToBrowser.quitBrowser()` → `Send("UPlayReturnToGame","")` (`:21504-21515`).

**[READ] `requestExitLinkApp()` (`:240-250`)** — tracking `ExitButton`, then
`init(Locale("Exit"), Locale("PopUpExit"), Locale("MessageBox_OK")+"|"+Locale("MessageBox_Cancel"), true)`.
Because the caption splits to two, this is a `QUITCANCEL_BROWSER` popup (the `quitBrowser=true`
argument is ignored on that branch).

**[READ] `_hidePopupComplete()` (`:527-537`, raw ops `0x0063F5-0x0064B6`)** — if more popups are
queued, show the next; otherwise: if `submitFailer`, emit `sendSelectButtonTag("FailurePopUp")`
and clear it; `_level0.popupHide()` (clears `showPopupError`, restores `currNavBar`);
`ControllableManager.getInstance().pause()`. The trailing `pause()` is **inside the else branch**
(the earlier `Jump +117` skips to the function end) — the naive reading of the decompiled text
suggests it is unconditional; it is not.

**[READ] Info popups (`usernameInfosSelect` `:91-108`, `passwordInfosSelect` `:109-126`)** —
attach the `infoPopUp` symbol showing `Locale("IGA_Creation_UsernameFormat")` /
`Locale("PasswordWrongFormat")` with a close button labelled `Locale("IGA_Closebutton")`.
While `showPopupInfos`, `onGamePadEvent` maps BUTTON1 → close, BUTTON2 → close + `goBack()`,
BUTTON4 → close + `requestExitLinkApp()`.

### 1.11 Input plumbing

**[READ] `UplayLinkApp.as:705-742`** (end of frame 1):
```
ControllableManager.addDevice(KEYBOARD), (XBOX_360_CONTROLLER), (VIRTUAL_CONTROLLER)
GamePadListener.instance.addEventListener("onGamePadEvent",     Delegate(this, onGamePadEvent))
AnalogStickListener.instance.addEventListener("onStickChangedEvent", Delegate(this, onStickChangedEvent))
Key.addListener(keyboardListener)          // :670
addBrowserKeyboardListener()               // :674, PC-only body
ErrorManager.getInstance()._hidePopupComplete = Delegate(this, _hidePopupComplete)
setupErrorListener()
```
**[READ] Button mapping (`onGamePadEvent` `:284-330`, constants `:1543-1568`)** — only
`PAD_BUTTON_PRESSED_EVENT (=1)` is handled:
`BUTTON1 (=1)` → `buttonSelect()`; `BUTTON2 (=2)` → `goBack()`; `BUTTON4 (=8)` → exit;
`PAD_UP (=64)` → `handelUp()`; `PAD_DOWN (=16)` → `handelDown()`;
`PAD_LEFT (=32)` → `ArrowLeft()`; `PAD_RIGHT (=128)` → `ArrowRight()`.
On PC, all navigation is suppressed while `textInputSelected`.
Keyboard equivalents (`:611-668`): `Enter`(13)=select, `Backspace`(8)=back, `Esc`(27)=exit,
`Tab`(9)=`handelTab`, arrows 37/38/39/40. Every arrow/tab also issues `Send("UPlayStopWinEditBox","")`.

**[READ] Sound.** `SoundController.SOUND_HASH` (`:6866`-region) maps
`select/back/moveLeft/moveRight → "Select"`, `moveUp/moveDown → "OverRoll"`; playback goes out as
`Send("UPlayPlaySound", "Select"|"OverRoll")`. Each frame calls `allowEvent(...)` for the events
it uses (e.g. `intro` allows SELECT, MOVE_UP/DOWN/LEFT/RIGHT and BACK, `:24707-24712`).

### 1.12 Localisation contract

**[READ] `com.ubisoft.utils.Locale` (`UplayLinkApp.as:744-800`)** — the constructor parses
`getVariable("UPlayVar_StrXML")` as XML and flattens it:
```
for each child of root:            // group
    for each grandchild:           // entry
        _nodes[ entry.attributes.enum ] = entry.attributes.value
getValue(key) { return _nodes[key] || key }     // falls back to the key itself
```
So `UPlayVar_StrXML` must be `<root><group ...><item enum="KEY" value="TEXT"/>…</group>…</root>`.
`ErrorManager`'s constructor (`:1914-1941`) parses the **same** XML but keeps the grouping:
`browserMessages[group.attributes.name][item.attributes.enum] = item.attributes.value`.

**[READ] Complete key set the link app asks for** (43 keys):
`AppTitle`, `Button_Kinect_TroubleShoot`, `Error`, `Exit`, `IGA_ACCOUNT`, `IGA_Closebutton`,
`IGA_Confirmation_1stline`, `IGA_Confirmation_Gotouplaybutton`, `IGA_Confirmation_textbody`,
`IGA_Confirmpassword`, `IGA_Country`, `IGA_Creation_Introline`, `IGA_Creation_Optin1`,
`IGA_Creation_Optin2`, `IGA_Creation_UsernameFormat`, `IGA_DOB`, `IGA_Email`, `IGA_Loadingpage`,
`IGA_Message`, `IGA_NO_ACCOUNT`, `IGA_Password`, `IGA_Reconfirmation_textbody`, `IGA_Register`,
`IGA_Register_now`, `IGA_Submit`, `IGA_TOU_Acceptbutton`, `IGA_TOU_Declinebutton`,
`IGA_TOU_ProcessingStorage`, `IGA_TOU_TITLE`, `IGA_UsernamEmail`, `IGA_Username`,
`IGA_backbutton`, `InvalidParameter`, `MessageBox_Cancel`, `MessageBox_OK`, `MissingParameter`,
`PasswordDontMatch`, `PasswordWrongFormat`, `PopUpExit`, `Select`, `Textbox_dd`, `Textbox_mm`,
`Textbox_yyyy`.
Missing keys degrade gracefully (the key is displayed).

---

## 2. Can this page work as a substituted start page?

### 2.1 What works with **nothing** from the host

**[READ]** The whole `intro` frame renders and is fully navigable with no host command
registration at all: labels come from `UPlayVar_StrXML` (a `Get`, not a `Send`), layout and focus
are local, `goBack()` is local, `declineBtnReleased()` is local.
**[READ]** Sound (`UPlayPlaySound`) and tracking (`UPlayTrackingSend`) are in the main set,
so audio feedback and telemetry survive.

### 2.2 What the page needs that **only** the link-app command set provides

Only two things — and neither is a `Send`:

1. **`ExtendedEvents.UplayLinkAppGoToPage`** — the only mechanism that can move the page to
   `create`, `create_pc`, `policy` or `welcome`. **[READ]** `UplayLinkApp.as:678-701`.
2. **`ExtendedEvents.UplayLoadCreationPage`** — the alternative route to the creation frames, and
   the only supplier of `arrCountryNames`/`arrCountryCodes` and the console prefills.
   **[READ]** `:704-729`.

The four link-app `Send`s (`UplayUbiSignin`, `UplayGoToCreationPage`, `UplayCreateUbiAccount`,
`UplayValAccCreationInfo`) are *outbound only*. When they are unregistered they are dropped and
the page is left on the modal spinner. **They are not what the page needs to make progress —
they are what the page needs the host to answer.** The answer always comes back as one of the
two events above, or as `UPlayMessageBox`.

### 2.3 What can be driven entirely through the always-registered main set

**This is the answer to the highest-value question, and it is favourable.**

**[READ]** `ExtendedEvents.UPlayMessageBox` is listened to by *all four* disc pages **and by
`Main.feu`** (`Main.feu.as`, same event name). It is therefore part of the host surface that is
live in browser mode. Raising it:
* calls `init(...)` → `removeUbiPopupLoading()` — **it un-sticks the spinner**;
* displays an arbitrary title/message/button-caption from the server;
* wires the OK button to `Send("UPlayMessageBoxReturn","0")` (main set) or, with
  `quitBrowser` truthy and a single caption, to `UPlayReturnToGame` (main set).

**[READ]** `UPlayKeyboardDisplay` (main set) + `ExtendedEvents.UPlayKeyboardReceive` is the entire
console text-entry loop for every field on every frame. **Text entry works today.**

**[READ]** `UPlayLoadBrowser` — the *welcome* page's "Go to Uplay" button — is in the main set.
**If the page could be put on the `welcome` frame, its primary button would work as designed.**

**[READ]** `UPlayReturnToGame` — the exit path from every frame — is in the main set.

So, per flow:

| flow | works on main set alone? | the exact guard, and what satisfies it |
|---|---|---|
| show login form, navigate it, type into both fields | **yes** | nothing needed beyond `UPlayVar_StrXML` and `UPlayKeyboardDisplay`/`UPlayKeyboardReceive` |
| local validation + error popups | **yes** | `init()` is local; the popup itself only needs `UPlayMessageBoxReturn` |
| host-driven error/message display | **yes** | `ExtendedEvents.UPlayMessageBox`, already live for `Main.feu` |
| exit to game | **yes** | `UPlayReturnToGame` via `ReturnToGameMsgMC` |
| press Submit | sends `UplayUbiSignin`, dropped; spinner sticks | guard = `removeUbiPopupLoading()`. Satisfied by **any** `UPlayMessageBox` event. Satisfied *and advanced* by `UplayLinkAppGoToPage("1"…"4")`. |
| press Register now | sends `UplayGoToCreationPage`, dropped; spinner sticks | same guard; advanced by `UplayLoadCreationPage(...)` |
| reach the account-creation form | **no** | guard = a `gotoAndPlay("create"/"create_pc")`, of which the only callers are the two link-app events and `goBack()` from `policy`. Satisfied by raising `UplayLinkAppGoToPage` with arg1 `"2"`, or `UplayLoadCreationPage` with the two prefill strings. |
| reach the Terms-of-Use page | **no** | guard = `UplayLinkAppGoToPage("3", …chunks)`. There is no local route. |
| reach the welcome page **and press "Go to Uplay"** | the *button* is main-set; **reaching the page is not** | guard = `UplayLinkAppGoToPage("4", firstTimeFlag)`. Satisfied by that one event; after it, `UPlayLoadBrowser` fires normally. |

**[INFER]** The cheapest complete win is therefore *not* to register the four link-app `Send`
handlers — it is to make the host raise **`UplayLinkAppGoToPage`** (and, for the register flow,
`UplayLoadCreationPage`) while the substituted page is up. Both are host→page broadcasts; nothing
in the page requires that the corresponding `Send` handlers exist. A host able to raise
`UPlayMessageBox` in browser mode is raising an ExtendedEvent of exactly the same kind.

**[INFER, worth testing]** `ExtendedEvents` is a Flash-side global object on which the page calls
`.addListener(obj)`. If the Fire runtime exposes it as an ordinary AS2 broadcaster, then a page
can invoke its own registered listener directly — e.g. `_level0.LinkAppGoToPageObj.onEvent("4","1")`
is a plain method call on a page-owned object (`UplayLinkApp.as:677, 701`) and needs no host
cooperation whatsoever. That is an edit to the `.feu`, not a host change, and it would put the
page on `welcome` with a working `UPlayLoadBrowser` button. I have not verified that
`ExtendedEvents` is writable from AS2; the *listener object* certainly is.

**[READ] One caveat on the console creation flow**, raw ops verified at `0x0071B8-0x0072F8`.
On the console branch, `if (!initCreationPage)` (`:711`) guards **only** the prefill block
(`regStrUserName`, `regStrEmail`, the `fromUS` opt-in ticks and the `fromEU` flag). The
`If` at `0x007277` branches *to* the `GoToLabel create` at `0x0072E6`, so
**`gotoAndPlay("create")` and `initCreationPage = true` run on every raise** — a second
`UplayLoadCreationPage` still navigates, it just no longer prefills. `UplayLinkAppGoToPage("2")`
has no guard at all.

---

## 3. Does this page make HTTP/service calls of its own?

**No — but it carries the whole client that could.**

**[READ]** `UplayLinkApp.feu` embeds the complete disc-era REST stack:
`com.ubisoft.uplay.service.{UPlayServiceBase, UPlayService, BootstrapService,
CallCollectionManager, StartupServiceCallManager, StartupUserCallManager}` and the delegates
`{ActionsDelegate, GamesDelegate, IconsDelegate, LocalDelegate, RewardsDelegate, UplayVarDelegate,
UserHistoryDelegate, UsersDelegate, UtilsDelegate, DelegateBaseClass}`.

**[READ]** But **no link-app frame script instantiates any of them.** The only service call sites
in the file are inside:
* `com.ubisoft.uplay.testing.Main.onStartupServiceCall()` (`:3412-3429`) — the *browser's* root
  MovieClip class, which no link-app frame constructs;
* `com.ubisoft.uplay.browser.BrowserBridge` (`:20993-21100`) — constructed only from
  `testing.Main._iconsManager_complete` (`:3408`);
* the delegates, reached only from `UPlayService.onUPlayServiceBaseResponse` (`:13225-13245`).

**[INFER]** The disc-era login page therefore performs zero HTTP. This is consistent with
`docs/uplay.md:544` ("the login page makes no network call of its own") and independently
confirms it at the ActionScript level.

**[READ] For completeness, here is the client the page *could* exercise** — this is what your
server must satisfy if the browser (`testing.Main`) is ever reached from this file:

**Transport.** Two host bridge calls only:
`Send("UPlayServiceCallGET", url, requestID)` and
`Send("UPlayServiceCallPOST", url, xmlBody, requestID)` (`:820, :824`).
Responses come back on `ExtendedEvents.UPlayServiceResponse(response, requestId, status)`
(`BrowserBridge.setBrowserListener` `:20988`).

**URL composition (`UPlayServiceBase`, `:13299-13360`)**
```
callGet(baseUrl, functionName, parameters, requestID):
    template = g_uriTemplateList[functionName];  if empty -> false
    uri      = createUriFromTemplate(template, parameters)
    LastCallHistoryManager.addCallHistory(LastCallHistory.GET, requestID, baseUrl+uri)
    Send("UPlayServiceCallGET", baseUrl + uri, requestID)

callPost(baseUrl, functionName, parametersUri, parametersPost, arNameSpace, requestID):
    body = (functionName == "EditUserProfile") ? generateXmlEditProfile(post, "ArrayOfUserProfileData", ns)
         : (functionName == "UpdateUser")      ? generateXmlEditProfile(post, "ArrayOfKeyValuePair",   ns)
         :                                       generateXml(post, functionName + "RESTXML", ns)
    uri  = createUriFromTemplate(g_uriTemplateList[functionName], parametersUri)
    Send("UPlayServiceCallPOST", baseUrl + uri, body, requestID)
```
`replaceTemplateWithValue` (`:13376-13410`) substitutes `{token}` spans; when a value is
`undefined`/`null` it calls `eraseOptionalParam` and then trims a trailing `&` or `?`.

**[READ] `g_uriTemplateList` in full (`UplayLinkApp.as:13680`)** — 35 templates, appended to
`baseURL`:
```
GetUser                          {userId}/
GetVirtualCurrencyAccountId      {userId}/Accounts/Id/{accountType}/
GetVirtualCurrencyUserBalance    {userId}/Accounts/Balance/
GetVirtualCurrencyAccountBalance {userId}/Accounts/Balance/{accountType}/
GetVirtualCurrencyAccounts       {userId}/Accounts/
GetPlatforms1                    {userId}/Platforms/{cultureName}/
GetPlatforms2                    Platforms/{cultureName}/
GetGames1                        {userId}/Games/{cultureName}/?pCode={platformCode}
GetGames2                        Games/{cultureName}/?pCode={platformCode}
SetAchievementCompleted          {userId}/Actions/{platformCode}/{cultureName}
GetAchievements                  {userId}/Actions/{cultureName}/?pCode=…&gCode=…&sort=…&max=…&start=…
GetAchievementsCompleted         {userId}/Actions/Completed/{cultureName}/?…
GetAchievementsForAllGames       {userId}/Actions/All/{cultureName}/?…
GetAllAchievements               Actions/{cultureName}/?…
GetAchievementsCount             {userId}/Actions/Count/?pCode=…&gCode=…
GetAchievementsCompletedCount    {userId}/Actions/Completed/Count/?…
GetAchievementsForAllGamesCount  {userId}/Actions/All/Count/?…
GetAllAchievementsCount          Actions/Count/?…
BuyReward                        {userId}/Rewards/{platformCode}
GetRewardsPurchased              {userId}/Rewards/Purchased/{cultureName}/?…
GetRewardsPurchasedCount         {userId}/Rewards/Purchased/Count/?…
GetRewardsForAllGames            {userId}/Rewards/All/{cultureName}/?…
GetRewardsForAllGamesCount       {userId}/Rewards/All/Count/?…
GetAllRewards                    Rewards/{cultureName}/?…
GetAllRewardsCount               Rewards/Count/?…
GetRewards                       {userId}/Rewards/{cultureName}/?…
GetRewardsCount                  {userId}/Rewards/Count/?…
UpdateUser                       {userId}/UserInfos
GetUserProfileFields             ProfileFields
GetUserProfile                   {userId}/Profile/
EditUserProfile                  {userId}/Profile
GetUserHistory                   {userId}/History/{cultureName}/?…
WelcomeUser                      {userId}/WelcomeUser/{cultureName}/?pCode=…&gCode=…
GetSecureUrl                     GetSecureURL/?url={url}
```

**[READ] The bootstrap call and its response parser (`BootstrapService`, `:21206-21294`)**
```
send():
    requires baseURL, userID, platformCode, gameCode, culture   (else five traces and no call)
    path = userID + "/" + platformCode + "/" + gameCode + "/" + culture + "/"
    ExtendedEvents.UPlayServiceResponse.addListener(_serviceHandler)
    Send("UPlayServiceCallGET", baseURL + path, "globalUser")
```
Caller (`testing.Main.onStartupServiceCall`, `:3412-3429`) sets
`baseURL = UPlayVar_WebServiceBaseUrl + "XML/"`, `userID = "UplayUserId"` (a **literal**, not the
real id), `platformCode = UPlayVar_Platform`, `gameCode = UPlayVar_GameCode`,
`culture = gameLanguage.substr(0, indexOf("-")+1) + getPlatformLocale()`.
So the one bootstrap URL is `<WebServiceBaseUrl>XML/UplayUserId/<platform>/<gameCode>/<culture>/`.

**[READ] `_onServiceResponse(response, requestID, status)` — element by element**
```
if requestID != "globalUser"  -> ignored
if status    != "200"         -> ErrorManager.sendError(Number(status), response, requestID)
else parse response as XML and read, by case-insensitive child-node name of root.firstChild
    (_getNodeByName, :21283-21291):

  <uplayGames>       -> GamesDelegate.result(FN_GetGames2, node)
  <games>            -> GamesDelegate.result(FN_GetGames1, node)
  <actions>          -> ActionsDelegate(FN_GetAchievementsForAllGames).result(FN_…ForAllGames, node)
  <rewards>          -> RewardsDelegate.result(FN_GetAllRewards, node)
  <history>          -> UserHistoryDelegate.result(FN_GetUserHistory, node)
  <user>             -> UsersDelegate.result(FN_GetUser, node)
  <accountBalance>   -> UsersDelegate.result(FN_GetVirtualCurrencyAccountBalance, node)
then dispatch Event("BootstrapService_Complete")
```
A missing node yields `null` and the delegate is called with `null` — no error is raised.

**[READ] Per-call response handling (`UPlayService.onUPlayServiceBaseResponse`, `:13225-13245`)**
```
if callCollectionManager.length <= 1 -> PopLoadingServerIconPanel.hide()
caller = callCollectionManager.getCallerByRequestID(requestID)
xml = parse(response)
if (xml.status == "0") caller.result(requestID, xml)
else                   ErrorManager.sendError(Number(xml.status), response, requestID)
```
i.e. per-request success is signalled by the **XML parse status being `"0"`**, not by HTTP status.

**[READ] `UplayVarDelegate.sendGetVars()` (`:20921-20936`)** is *not* an HTTP call despite the
name. It reads eleven `UPlayVar_*` bridge variables and populates `UPlayVarObject`:
`titleId, platform, gameLanguage, culture (= gameLanguage prefix + getPlatformLocale()),
loginToken, webServiceBaseUrl, valGameCode, dynContentBaseUrl, systemUserName, userPassword`.

**[READ] Server-side error vocabulary the client understands** (`ErrorManager.sendError`
`:2017`-region): on HTTP-ish code `400` it parses the SOAP-ish fault, and for
`faultNum == 26` it switches on `faultDesc.split(":")[1]` against exactly:
`" EmailWrongFormat"`, `" LastNameWrongFormat"`, `" FirstNameWrongFormat"`,
`" EmailNotAvailable"`, `" PasswordWithinUsername"`, `" UserUnderAge"`,
`" PasswordWrongFormat"`, `" UseOfRestrictedWord"` (mapping to message ids 2001-2008, default
2000); for `faultNum == 12` it recognises `" DateFieldOverflowFault"` (id 2009).
**Note the leading space** in every literal — the split is on `":"` with no trim.
**[INFER]** These are the account-creation faults the disc-era account service was expected to
return; a server emulating account creation should use exactly these strings.

---

## 4. The three boot pages

All three are the same shell: the full library, one frame, the shared error-popup machinery, and
a `ControllableManager` device registration. None of them has more than one timeline frame and
none contains a `gotoAndPlay`.

### 4.1 `Splash` — `Splash.as:1-140`

**Displays.** An age-rating/disclaimer screen. **[READ] `Splash.as:31-53`**
```
_xml_loaded():
    text = String(_xml.childNodes[0].childNodes[3].childNodes[0].attributes.value)
    parts = text.split("¤")                       // U+00A4 currency sign as the separator
    ratingMsg.text = parts joined with "\n" + part + "\n" + "\n"
    AddControlInLoadingScreen.getInstance().init(_xml)
    xmlLoaded = true
    _root.ubiLogo._visible = true
```
So the disclaimer body is **group index 3, entry index 0** of `UPlayVar_StrXML`, with `¤`
marking paragraph breaks.

**Waits on.** Nothing. **[READ]** `disclaimerLocalization()` (`:55-60`) parses
`UPlayVar_StrXML` synchronously and calls `_xml_loaded()` immediately; there is no callback,
no timer and no completion signal to the host.

**Dispatches.** **[READ]** Nothing outbound except sounds/errors. Its only `Send`-capable path is
the error popup.

**Bridge calls.** **[READ]** `getVariable("UPlayVar_Platform")` (`:13`, `:132`),
`getVariable("UPlayVar_GameLanguage")` (`:133`), `getVariable("UPlayVar_StrXML")` (`:58`).
Writes `UPlayVarObject.platform` and `.gameLanguage`.

**Listeners.** **[READ]** exactly one: `ExtendedEvents.UPlayMessageBox` → `init(...)`
(`setupErrorListener`, `:113-127`). `init` here uses `com.ubisoft.utils.PopMessage.HIGH_PRIORITY`
and hides `homeButton`.

**Devices.** **[READ]** `ControllableManager.addDevice(KEYBOARD | XBOX_360_CONTROLLER |
VIRTUAL_CONTROLLER)` (`:128-130`). **No `GamePadListener` handler** — Splash has no interactive
controls at all.

### 4.2 `StartLoadingPage` — `StartLoadingPage.as:1-198`

**Displays.** A loading screen with a circular progress preloader and an Exit button.

**Waits on.** **[READ] `ExtendedEvents.UPlayPackageDownloadProgress`** (`:193-197`) — the only
page of the four that listens to it:
```
onEvent(target, progress):
    frame = Math.ceil(Number(progress) / 20)
    if (frame < 1 || isNaN(frame)) frame = 1
    self.preloader.circleContainer.gotoAndStop(frame)
```
So `progress` is a 0-100 percentage mapped onto a 5-frame ring (1..5).

**Dispatches.** **[READ]** `new UplayVarDelegate().sendGetVars()` (`:172`) — populates
`UPlayVarObject` from eleven `UPlayVar_*` reads (no network). Exit path:
`requestExitLinkApp()` (`:24-32`) → `init(Locale("Exit"), popUpExitMessage,
Locale("MessageBox_OK")+"|"+Locale("MessageBox_Cancel"), true)`.

**Localised strings by index.** **[READ]** `_xml_loaded()` (`:69-84`) uses
`_xml.childNodes[0].childNodes[0].childNodes[3].attributes.value` for the Exit caption, and
`controlSelectBtn` (`:150-166`) uses `childNodes[0].childNodes[0].childNodes[4]` for the Select
caption. `AddControlInLoadingScreen.getInstance().init(_xml)` **and `.addControllers()`** are
called (Splash calls only `init`).

**Bridge calls.** **[READ]** `UPlayVar_StrXML`, `UPlayVar_Platform` (`:176-181`) plus the eleven
from `sendGetVars`. Button icons load `../PS3/triangle.png` / `../Xbox/Y.png` / `../Win/pc_Y.png`
for Exit (`controlExitBtn`, `:85-98`) and `../PS3/X.png` / `../Xbox/A.png` / `../Win/pc_A.png`
for Select.

**Listeners.** **[READ]** `UPlayMessageBox` (`:104-116`), `UPlayPackageDownloadProgress` (`:196`),
plus a `GamePadListener.onGamePadEvent` (`:138-145`) that maps `BUTTON4` → `requestExitLinkApp()`
and is suppressed while `showPopupError`.

**[READ] Notable guard:** `init()` returns immediately if `!xmlLoaded` (`:107`) — an error raised
before the localisation XML is parsed is silently dropped.

### 4.3 `connecting` — `connecting.as:1-196`

**Displays.** A single centred message (`txtMessage`) plus an optional Exit affordance
(`exit_mc` on PC, `homeButton` elsewhere).

**Waits on.** **[READ] `ExtendedEvents.UPlayInitConnectingPage`** (`:180-190`) — the only page
of the four that listens to it, and the page's entire reason to exist:
```
onEvent(message, buttonOnStr, returnToGame):
    buttonOn = (buttonOnStr == "true")            // string comparison, not boolean
    self.UpdatePage(message, buttonOn)            // sets txtMessage.text, shows/hides the exit button
    if (returnToGame == "true") setTimeout(quitUplayBrowser, 300)   // -> Send("UPlayReturnToGame","")
```
So the host drives the text, the button visibility and an auto-quit through one event with three
**string** arguments.

**Dispatches.** **[READ]** `quitUplayBrowser()` → `SendToBrowser.quitBrowser()` →
`Send("UPlayReturnToGame","")` (`:31-33`). Exit confirmation via `init(...)` as above.

**Bridge calls.** **[READ]** `UPlayVar_Platform` (`:176`), `UPlayVar_StrXML` (via `Locale` and
`ErrorManager`). `Locale("PopUpExit")`, `Locale("Exit")`, `Locale("MessageBox_OK"/"Cancel")`.

**Listeners.** **[READ]** `UPlayInitConnectingPage`, `UPlayMessageBox`, and a
`GamePadListener.onGamePadEvent` (`:65-79`) where `BUTTON4` raises the exit-confirm popup — but
only when `buttonOn` is true and no popup/exit is already in progress.

**Sound.** **[READ]** `SoundController.location = UILocation.FIRST_LEVEL` (`:170`) — the same
setting the link app uses (`UplayLinkApp.as:603`).

### 4.4 Serving one page in place of another

**[READ, structural]** The pages communicate with the host *only* through `Send`, `Get`/`Set` and
`ExtendedEvents`. Nothing in any of the four reads its own filename, path, or slot; nothing
identifies which sequencer step loaded it. A `.feu` served in another slot simply runs its own
frame script.

**[INFER]** Consequences of each substitution:

* **Any page in place of `Splash` (step 6).** The page's own script runs. `Splash` sends nothing
  and signals nothing, so **[INFER]** step 6 must complete on its own (load-and-advance);
  therefore step 7 will load `StartLoadingPage` over whatever was shown. A link app served here
  would flash on screen and be replaced.
* **`Splash` in place of `StartLoadingPage` (step 7).** `Splash` never listens for
  `UPlayPackageDownloadProgress`, so the host's progress events go nowhere; `Splash` reads
  localisation from group index **3** while `StartLoadingPage` reads group **0**, so the visible
  text would be the disclaimer rather than the loading caption, and `AddControlInLoadingScreen.
  addControllers()` would not run (no on-screen button prompts).
* **`connecting` in place of either boot page.** It would show an empty `txtMessage` and no exit
  button until the host raises `UPlayInitConnectingPage`, which those steps do not raise.
* **`StartLoadingPage`/`connecting` in place of `UplayLinkApp` (step 8).** No login UI at all;
  `UplayLinkAppGoToPage`/`UplayLoadCreationPage` would have no listener and be discarded.
* **`UplayLinkApp` in place of `Main.feu`** (the project's current substitution). Confirmed by
  the code: the page renders fully, `UPlayVar_StrXML` supplies the labels, but the two events
  that drive every page transition are never raised, so the page is permanently pinned to
  `intro` and every button that is not `Exit` ends on the modal spinner. **[READ]** the spinner
  has no timeout anywhere in the file.

---

## 5. Cross-page comparison, including `Main.feu`

(`Main.feu` is being mapped by a sibling agent; what follows is only the overlap.)

### 5.1 Shared classes

**[READ]** The three boot pages and `UplayLinkApp` share **239 identical class definitions** —
the entire `com.ubisoft.*` disc library. `UplayLinkApp` adds 17 (list in §0).

**[READ]** `UplayLinkApp` and `Main.feu` share only **29** class names, and every one of them is
from the *newer* `uplay.*` framework that had begun leaking into the disc build:
`uplay.framework.{base.EventMap, base.MediatorBase, data.Bindable, events.ChangeEvent,
events.Event, events.EventBroadcaster, ioc.InjectionPoint, ioc.Reflector, log.Log, mvcs.Mediator}`,
`uplay.events.{CarouselEvent, ControllerEvent, MouseEvent, UIEvent}`,
`uplay.ui.components.{Button, List, ListItem, UIComponent}`, `uplay.ui.managers.FocusManager`,
`uplay.device.Controller`, `uplay.utils.Proxy`, `mx.events.EventDispatcher`, `mx.utils.Delegate`,
and six `_global.uplay.framework.*` interfaces.
**Nothing in the `com.ubisoft.uplay.*` disc tree appears in `Main.feu`, and nothing in
`Main.feu`'s `uplay.controller.*` / `uplay.ui.pages.*` / `uplay.service.*` tree appears in the
disc files.** They are two independent codebases that share a UI-widget layer.

### 5.2 Shared bridge vocabulary

**[READ]** `Main.feu` has the same wrapper class under a different name:
`uplay.browser.SendToBrowser` (`Main.feu.as:3080`) vs the disc's
`com.ubisoft.uplay.browser.SendToBrowser` (`UplayLinkApp.as:817`).
The `Send` name sets are **identical** — 36 names, including all four link-app commands
(`UplayUbiSignin`, `UplayGoToCreationPage`, `UplayCreateUbiAccount`, `UplayValAccCreationInfo`)
and `UPlayLoadBrowser`. `UPlaySynchFunctionCall` with `convertLocalTime2UTC`,
`convertUtcTime2Local`, `getPlatformLocale`, `getCurrYear` is present in both, verbatim
(`Main.feu.as:3221-3239`).

**[READ] The only `UPlayVar_*` difference:** `Main.feu` additionally reads `UPlayVar_Version`
(`Main.feu.as:14`) and uses it, together with a `UAT` test on `UPlayVar_WebServiceBaseUrl`, to
show a `BROWSER V. …` build stamp. The disc files never read it.

### 5.3 Shared event names

| event | disc pages | `Main.feu` |
|---|---|---|
| `UPlayMessageBox` | all four | yes |
| `UPlayKeyboardReceive` | all four | yes |
| `UPlayWinEditBoxOnChange` | all four | yes |
| `UPlayServiceResponse` | all four (library) | yes |
| `UPlayDownloadFileCompleted` / `…ProgressError` | all four (library) | yes |
| `UPlayMarketplaceResult` / `UPlayMarketplaceSKUInfoResult` | all four (library) | yes |
| `UplayThemeInstallerEvent` | all four (library) | yes |
| `UPlayStringsValidated` | all four (library) | **no** |
| **`UplayLinkAppGoToPage`** | **`UplayLinkApp` only** | **no** |
| **`UplayLoadCreationPage`** | **`UplayLinkApp` only** | **no** |
| **`UPlayPackageDownloadProgress`** | **`StartLoadingPage` only** | **no** |
| **`UPlayInitConnectingPage`** | **`connecting` only** | **no** |
| `UPlayMemoryLow` | **no** | yes |
| `UPlayVideoBufferingProgress` / `…GetSummaryResults` / `…PlaybackStatus` | no | yes |

### 5.4 Where the two generations differ in what they expect from a server

**[READ]**

1. **REST client.** The disc generation carries `UPlayServiceBase.g_uriTemplateList` +
   `createUriFromTemplate` (35 named templates, §3). `Main.feu` contains **no**
   `g_uriTemplateList` and no `createUriFromTemplate` (`grep -c` = 0); it routes through
   `uplay.net.HTTPPipe` / `uplay.net.URLRouter` / `uplay.net.URLMap` with a `uplay.service.Service`
   base and its own `uplay.service.BootstrapService extends uplay.service.Service`
   (`Main.feu.as:21309-21310`). **Same class name, entirely different implementation.** A server
   that satisfies one does not automatically satisfy the other.
2. **Bootstrap URL.** Disc: one GET to
   `<WebServiceBaseUrl>XML/UplayUserId/<platform>/<gameCode>/<culture>/`, answered with a single
   XML document containing `<uplayGames> <games> <actions> <rewards> <history> <user>
   <accountBalance>` (§3). `Main.feu`'s bootstrap is a `uplay.service.Service` subclass with
   `REQUEST_ID` — its URL shape is the sibling agent's territory.
3. **Per-call success signal.** Disc: HTTP status is checked only for `!= "200"`; per-request
   success is the XML document's `status` attribute being the string `"0"`
   (`UplayLinkApp.as:13239`).
4. **Localisation.** Both generations read `UPlayVar_StrXML`, but the disc pages index it three
   different ways in the same file: flat by `enum` (`Locale.getValue`), grouped by
   `name`→`enum` (`ErrorManager.browserMessages`), and **by positional index**
   (`Splash` uses `childNodes[0].childNodes[3].childNodes[0]`, `StartLoadingPage` uses
   `childNodes[0].childNodes[0].childNodes[3]` and `[4]`, `BrowserBridge.popMessageOnLoad` uses
   `childNodes[0].childNodes[1].childNodes[0]` and `[19]` and
   `childNodes[0].childNodes[0].childNodes[1]`). **A server generating this XML must preserve
   both the `enum` attributes and the exact group/entry ordering.**
5. **Account creation.** Only the disc generation has the creation form, the `|`-joined country
   lists, the `EUCountry` consent rule, and the `faultNum 26 / " EmailNotAvailable"`-style fault
   vocabulary. `Main.feu` has `uplay.ui.pages.EmailPasswordPage` and
   `uplay.controller.navigation.OpenEmailPasswordCommand` instead — editing an existing account,
   not creating one.

---

## Appendix — the five things most likely to be misread from the raw `.as`

1. `// GoToLabel (0x8C) stack=[]` hides the entire page graph. Use the patched renderer.
2. `if (!!X) goto` is an *inverted* branch produced by `Not; If`; the fall-through is the
   `X == true` case only about half the time. Every conditional quoted above that carries a
   behavioural claim was re-checked against raw opcodes (`isPasswordValid`, `isUserNameValid`,
   `isEmailValid`, `acceptBtnReleased`, `_hidePopupComplete`, `regTextInputRollOut`).
3. Short-circuit `&&`/`||` renders as a bare expression statement line
   (e.g. `invalidUserName;`) between two `if`s — those lines are not dead code, they are the
   `Pop` of a duplicated condition.
4. Argument counts are trustworthy (they come from the `CallFunction` arity operand), which is
   how the 2-vs-3-argument `updateTextInput` defect was found and confirmed.
5. `Get(...)` is a *synchronous* host read, not a `Send`. `getPlatformLocale` and `getCurrYear`
   return values inline through `_global.TempVariable`; if the host does not answer them the
   country default and the year list are silently empty, with no error path.
