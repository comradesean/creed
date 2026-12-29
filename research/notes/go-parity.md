# The Go server and the Python server, feature by feature (2026-12-26)

> Paths under `internal` and `cmd` are those of the Go server, which was removed. They are
> in the tag `go-final`.

What the Go server did, and what became of it in `src/acb`. Written before the Go code was removed, so that
nothing is lost unseen. Compared at commit c3a4180, by reading both. The Go servers were not run for it.

## In plain words

"Shown" below means with the real game. With the Python server the real game has only been to the multiplayer
menu ([live test 1](live-test-1.md)), and the real Uplay overlay has opened. All the rest was shown with
recorded calls or simulated players.

**What works better**

- One program instead of two, with one settings file that is checked at the start.
- With `ticket_trust = "enforce"` nobody gets in without a valid, fresh PSN ticket for this game. The Go server had
  the same word, but let in unchecked tickets of a real PlayStation, and players it did not know yet without a usable
  one. The new server can check those of a PlayStation once their key is found. Only simulated players have shown this.
- A player who is not signed in can no longer change anything, and nobody can change a match they are not in.
- Lost packets do less harm. A short reply that is lost is sent again, which the Go server did for long replies only. A
  request that arrives twice is carried out once, so a match result cannot count twice. Parts of a long request may
  arrive in any order.
- When a host disappears, the others have five minutes to take the match over. The Go server ended the match,
  unless a handover had already begun.
- Match search lists the fullest matches first. The Go server listed them in random order.
- Challenge boards that count points begin with the highest score. The Go server began with the lowest.
- Passwords, sign-ins, connections and requests have limits, so one player or a stranger cannot stop the server.
- News can be added while the server runs, also if there was no news file at the start.
- The new password and the rest of a profile form are stored together or not at all. In the Go server the password
  could be changed although the rest of the form was refused. The token of the overlay is no longer part of the address.
- There are commands to see who is on, to search the log, and to set a password.

**What works differently**

- **The address of the PC has to be set**, as `server.address` in `acb.toml`. The Go server found it by itself. Without
  it the new server listens on this PC only, and no console or other PC can connect.
- A new player starts with 1000 experience, not 0. `starting_xp = 0` in `acb.toml` brings the old value back.
- The settings of `.env` are not read. What was changed there has to be written into `acb.toml` by hand.
- Players' accounts arrive by `import-go` without their passwords. Each needs a new one.
- `import-go` also takes over which PSN account a player belongs to. The Go server recorded the account of every
  ticket that it did not refuse, whatever name was in it, so it may be somebody else's. That player can then not get
  in with `ticket_trust = "enforce"` until the owner runs `accounts release`. If two players have the same account,
  [the import stops](../../docs/players-and-accounts.md#if-the-import-stops). A number from an unchecked ticket, also
  one of a real PlayStation, is imported as one of RPCN.
- The game must be version 1.0 to get its settings file.
- The overlay's files come from `python -m acb overlay build`. The Go server fetched what was missing from Ubisoft and
  changed one text while it served it. The new server does neither.
- Each start deletes old event logs: the newest 30 runs keep theirs (`logging.keep_runs`), and so does every run with a
  traffic recording. The Go server deleted none.
- If the statistics cannot be read, the game gets an error and not zeros.
- Names that nobody could read, and too many new names from one address, are refused.
- If the server starts again, an Uplay overlay that was open has to be opened anew. In Go its token lasted 12 hours.

**What is gone**

- The web calls of the overlay on the disc. The overlay that is used now never makes them.
- Test helps: invented sessions, statistics that number themselves, "never refuse a password", "always show the
  sign-in screen", a free choice of the overlay's token, a server without a database.
- Research tools for the game's files, which nothing in the server needs. They stay under the tag `go-final`.

**What is missing**

- The settings file for the PC version of the game. *Corrected 2026-12-27: that for 1.05 was missing too when this was
  written, and is served now.*
- A check of the settings files at the start. The Go server refused a value that the game cannot read.
- Five calls that the 1.0 game never makes: two about friends, two about messages, one about accounts. The Go
  server only pretended to answer them.

**What nobody has tried**: the Python server on Linux or in Docker.

## How to read the tables

| Word | Meaning |
|---|---|
| **the same** | The same reply and effect for all that the game was seen to ask, apart from the general differences below |
| **different** | Both have it, and the row says how they differ |
| **dropped** | Left out on purpose, and the row says why |
| **missing** | Only the Go server has it |

The last column says what shows it:

| Word | Meaning |
|---|---|
| captured | `tests/services/test_against_go.py`: the reply equals one the Go server gave the real game, but for fields it names |
| replayed | `tests/services/test_sessions_against_go.py`: five recorded matches, made again call by call |
| Go values | `tests/services/test_go_values.py`: what the tests of the Go server expect. No recording exists |
| simulated | Only our own tests or simulated players show it |
| not shown | Nothing shows it but reading both programs |
| pretends | The reply is empty or invented in both. "The same" then means the same reply, not that the feature works |

Test files without a folder are in `tests/services/`.

### General differences

These hold for every call and are not repeated in the rows.

- **Who asks.** The Go server let a connection that had not signed in act as player 0. The Python server refuses it
  or stores nothing. With `ticket_trust = "enforce"` nearly every call is refused until the ticket was checked.
- **Limits.** The Python server refuses lists, texts and requests far larger than the game's own (requests above 16 KiB,
  before 1 MiB), and limits the connections and the time that one address may use.
- **Broken requests and failures.** Each Python handler has a fixed reply for a request it cannot read and for a
  failing database. It is mostly that of the Go server. For a failing database the rows name the exceptions, but for
  these, which are now refused: 0x53.1, where Go left the names out; 0x53.2 if the request names others, as Go used no
  database for it; 0x72.3, where Go answered as usual; and with `enforce` 0x0B.4, where Go let the player in. A text
  without its closing zero was read by Go. Python takes such a request as one it cannot read, in every call with a text.
  No recording has one. For other requests that cannot be read the exceptions are:
  - 0x1F.2, 0x1F.8, 0x1F.9, 0x1F.10 and 0x6F.1, and 0x0A.2, 0x0B.4 and 0x78.8 if only the part after the name, the
    addresses or the code is broken: Go answered as usual, now the call is refused with "access denied".
  - 0x1D.5 to 0x1D.8, 0x23.1, 0x78.5, 0x78.7 and 0x78.9: Go answered with what it could read, now the reply is a fixed
    one: a text or a code that says so, or an empty list.
- **Transport.** The parts of a long reply are the same in both: 2 ms apart, and sent again every 300 ms, up to ten
  times, until the game confirms them. The rest differs. See [the measurements](2026-12-24-transport-measurements.md).
  - A reply that fits one packet: Go sent it once. Now it is sent again like the others.
  - A part of a reply that is still not confirmed after ten attempts: Go only dropped it. Now the connection is closed.
  - A new long reply: Go gave up what was still waiting to be confirmed. Now both are sent to the end.
  - A request that arrives again: Go carried it out again, so a repeated 0x6C.2 added its experience twice. Now it is
    carried out once, and its reply is sent again if that is needed.
  - Parts of a long request in the wrong order: Go gave the request up. Now the server waits for the missing ones.
- **Tickets of our own server.** The Go server kept its key in the database, so a ticket outlived a restart. The Python
  server keeps it in memory.

## 1. Calls of the game

72 calls in 22 protocols. The Python server answers none that the Go server does not.

| Call | Kind | How, and why | Shown by |
|---|---|---|---|
| 0x03.1 NATTraversal RequestProbeInitiation | **the same** | Introduces two players to each other by a push. A target named twice is told once | replayed; `test_nat_traversal.py` |
| 0x0A.1 Login | **different** | The same reply. Names that are empty, too long or cannot be shown are refused, and so are too many new names (20 an hour from one address). If the database fails, the Go server invented a number for the player; now only known players get in | captured; `test_menu.py` |
| 0x0A.2 LoginEx | **different** | As Login | simulated: `test_menu.py` |
| 0x0A.3 RequestTicket | **different** | The same reply. The ticket ends with the server, see above | captured; `test_menu.py` |
| 0x0B.1 Secure Register | **different** | The same rule for the public address. The connection number is random each time, where Go kept one for each address | simulated: `test_menu.py` |
| 0x0B.4 Secure RegisterEx | **different** | As Register. With `log` and `enforce` the PSN ticket is checked by title, age and signature. Go checked the signature only, and with `enforce` it still let in a ticket of a real PlayStation unchecked, and a player who was not bound yet without a usable ticket. Go recorded the PSN account of every ticket that it did not refuse, whatever name was in it, so the last one counted; only `enforce` kept the first. Now only a valid ticket binds, the first one stays, and `off` binds nobody. `import-go` takes over what Go recorded. If two players then have the same account, [the import stops](../../docs/players-and-accounts.md#if-the-import-stops). A number from an unchecked ticket, also one of a real PlayStation, is imported as one of RPCN. If the account was somebody else's, `off` does not look at it, `log` lets the player in with the warning `player.psn_account_differs`, and `enforce` refuses the player until `accounts release` ends the binding. An address that names another player is corrected to the caller | captured; `test_secure.py`, `test_own_urls.py` |
| 0x14.12 Friends GetDetailedList | **missing** | Go pretends: an empty list. No 1.0 program can send it ([call audit](2026-12-24-call-audit.md)) | not shown |
| 0x14.13 Friends GetRelationships | **missing** | As 0x14.12 | not shown |
| 0x17.3 Messaging GetMessagesHeaders | **missing** | Go pretends: an empty list. The 1.0 programs do not have this protocol at all | not shown |
| 0x17.5 Messaging RetrieveMessages | **missing** | As 0x17.3 | not shown |
| 0x18.4 PersistentStore GetItem | **different** | The same archive for version 1.0. Go also served every other tree in `gamesettings`, so version 1.05, and the PC archive. *2026-12-27: 1.05 is served too now* | captured, before the archive was pruned; live test 1 |
| 0x1D.1 CreateAccount | **different** | The same form, checks and codes. More is refused: names that cannot be shown or hold `@`, passwords over 16 characters, more than ten attempts a minute from one address, codes of a country or language that are too long or cannot be shown. The same name in another spelling counts as taken. Passwords are kept with scrypt, not argon2id. The account, its units and its extras are stored together or not at all, where Go stored one after another | Go values; `test_account.py` |
| 0x1D.2 UpdateAccount | **missing** | Go pretends: it sends the account back and changes nothing. No 1.0 program and not the overlay can send it | not shown |
| 0x1D.3 GetAccount | **different** | The same reply with and without an account. The choice "always show the sign-in screen" is gone. If the database fails, Go said that there is no account; now it says that there is one | captured; Go values; `test_account.py` |
| 0x1D.4 LinkAccount | **different** | The same error for a wrong name or password. New: at most ten attempts a minute from one address, and locked accounts, which imported ones are until they get a password | simulated: `test_account.py` |
| 0x1D.5 GetTOS | **the same** | The text of `privacy.txt`, three times. A text that does not fit one reply is found at the start | simulated: `test_account.py` |
| 0x1D.6 ValidateUsername | **different** | The same code for a taken name. Another spelling of it, such as wide letters, counts as taken too | simulated: `test_account.py` |
| 0x1D.7 ValidatePassword | **different** | Only says whether the password holds the name. Now also in another spelling, such as wide letters; Go only took capital and small letters as equal | simulated: `test_account.py` |
| 0x1D.8 ValidateEmail | **different** | As ValidateUsername | simulated: `test_account.py` |
| 0x1D.9 GetCountryList | **the same** | Pretends: an empty list | simulated: `test_account.py` |
| 0x1F.2 News GetChannelsByTypes | **the same** | Pretends: no channel | captured |
| 0x1F.8 GetNewsHeaders | **different** | The same items. A news file that comes later is found without a restart. With an empty list, or no item that can be shown, Go did not start; now the server starts without news. If that happens while it runs, an empty list takes the news away in both, but with only unusable items the old news stay, where Go took them away. An item with a date to come appears on that date; in Go only after a restart or another change of the file | captured; `test_news.py` |
| 0x1F.9 GetNewsMessages | **different** | As 0x1F.8. An item asked for twice is sent once. Both cut the list to what fits one packet. An item that is too long even alone was left out by Go, which went on with the next; now the list ends before it | captured; `test_news.py` |
| 0x1F.10 GetNumberOfNews | **different** | As 0x1F.8 | captured; `test_news.py` |
| 0x21.1 UbiNews GetNewsChannel | **the same** | One fixed channel | captured |
| 0x23.1 GetPrivileges | **different** | The same numbers. The text beside each is another; nothing is known to show it | captured; Go values; `test_rewards.py` |
| 0x27.2 SetLocaleCode | **the same** | Pretends: an empty reply, and the language is not used | captured |
| 0x2A.1 GameSession CreateSession | **different** | The same reply. The host must have registered, a player hosts one session only, and a session has at most 64 properties | replayed; `test_game_session.py` |
| 0x2A.2 UpdateSession | **different** | Only for players of the session, others get error 0x8012000A. In Go anybody could | replayed, but its effect only by `test_game_session.py` |
| 0x2A.4 MigrateSession | **different** | The same reply. A stranger changes nothing, where in Go it put the session in the state of waiting for a host | replayed, but its effect only by `test_game_session.py` |
| 0x2A.5 LeaveSession | **different** | If the host leaves and others remain, the session waits up to 300 seconds for a new host. Go ended it, unless a handover had begun | replayed; `test_game_session.py`, `tests/game/test_sessions.py` |
| 0x2A.6 GetSession | **different** | The same reply and errors. A session of another version of the game, or without a host, is not told of | simulated: `test_game_session.py` |
| 0x2A.7 SearchSessions | **different** | The same rule for what matches. Now the fullest first and at most 100, and no session of another version, without a host, or that the caller is in. Go sent all in random order, without the caller's own. The level is ignored in both | replayed; `tests/game/test_matchmaking.py`, `tests/game/test_cross_mode.py` |
| 0x2A.8 AddParticipants | **different** | Only for players of the session. Who is not online is not added | replayed; `test_game_session.py` |
| 0x2A.9 RemoveParticipants | **different** | Only for players of the session. If the host is removed, the session waits for a new one | replayed, but its effect only by `test_game_session.py` |
| 0x2A.12 SendInvitation | **different** | Only players who are online get it, 20 wait for each, and a text has at most 1024 characters. The game's own Invite button does not use this call | simulated: `test_game_session.py`, `tests/game/test_invitations.py` |
| 0x2A.14 GetInvitationsReceived | **different** | The same order and pages. What waits ends when the player goes offline or the server stops | simulated: as above |
| 0x2A.17 AcceptInvitation | **the same** | Removes the invitation. The game has to join by itself | simulated: as above |
| 0x2A.21 RegisterUrls | **different** | The same choice of session. An address that names another player is corrected to the caller, and more than 64 are refused | replayed; `test_own_urls.py` |
| 0x2A.23 AbandonSession | **different** | As LeaveSession | replayed; `test_game_session.py` |
| 0x53.1 SonyNP LookupSceNpIds | **the same** | All stored players are found | simulated: `test_menu.py`. The captured replies are empty, as Go knew no names then, so they do not show it |
| 0x53.2 LookupPrincipalIds | **different** | Now finds all stored players. In Go the search was never connected, so it found only the caller | simulated: `test_statistics.py` |
| 0x65.1 SinglePlayerStats WritePlayerStats | **different** | The same empty reply, always a success, always stored for the caller. A player has at most 5,000 values, and a value that is no number becomes 0 | simulated with a captured request: `test_statistics.py` |
| 0x6C.2 SendPlayerStats | **different** | The same sum for version 1.0: experience is added, the rest replaced. What 1.05 counts for a week is added too, and templar grades are not taken from a client. *2026-12-27: the server makes them itself now, [each week](../../docs/templar-grades.md), which the Go server never did.* A total stops at 4,294,967,295, where Go began again at 0, and a player has at most 5,000 values. A value of another type is ignored, where Go stored 0 over the total, and negative experience is not added | captured; Go values; `test_statistics.py` |
| 0x6C.3 ReadPlayerStats | **different** | The same reply. If the database fails, an error, where Go sent zeros. The game adds to what it reads, so zeros could cost a player its progress. An unknown name gets the number 0, where Go made a player of it and sent the new number | captured; `test_menu.py`, `test_statistics.py` |
| 0x6C.4 ReadLeaderboardByRange | **the same** | Rows, ranks, ratios and total | Go values; `test_leaderboards.py` |
| 0x6C.5 ReadLeaderboardForPlayer | **different** | The same for one row, and for the ME button on pages of up to 11 rows. On longer pages Go began ten ranks above the player and could miss the start of the page; now the page is whole | Go values; `test_leaderboards.py` |
| 0x6C.6 ReadLeaderboardByNames | **the same** | The rows of friends, ranked among themselves | Go values; `test_leaderboards.py` |
| 0x6F.1 GetTagConfiguration | **the same** | Pretends: says that telemetry is wanted, and uses none | captured |
| 0x71.5 GetFileListOnGameStorage | **different** | As 0x18.4: only the archive of version 1.0 has a size. *2026-12-27: that of 1.05 too now* | captured, before the archive was pruned; `test_menu.py` |
| 0x72.3 RetrieveGameSessionFromContact | **different** | The same reply. Asking for an unknown name no longer makes a player of it. Only sessions of the same version that have a host and are complete, the one that the player hosts first. A name asked for twice is answered once | captured; replayed; `test_contacts.py` |
| 0x73.1 Leaderboard SubmitStats | **different** | The same empty reply. Of each challenge a player's last 100 scores are kept, and always the best, for at most 1,000 challenges. Go kept all | Go values; `test_challenges.py` |
| 0x73.2 GetFriendScores | **different** | From challenge 100 up the highest score is first. Go put the lowest first, which is wrong ([challenge replies](2026-12-25-challenge-replies.md)). If the database fails: an error, where Go sent an empty board. The 1.0 game cannot send it | Go values; `test_challenges.py` |
| 0x73.3 GetPlayerRanks | **different** | As 0x73.2, but the game can send it | Go values; `test_challenges.py` |
| 0x73.4 GetRanksCount | **different** | The same number of players. If the database fails, an error, where Go sent 0 | Go values; `test_challenges.py` |
| 0x73.5 GetRanks | **different** | As 0x73.3 | Go values; `test_challenges.py` |
| 0x73.6 GetRanksNearPlayer | **different** | As 0x73.2 | Go values; `test_challenges.py` |
| 0x76.1 Virgin SendInformation | **different** | The same empty reply. Two reports of one match are told apart from two matches by when it began, and 100 are kept for each player. The report of a player who quits no longer overwrites the mode and the number of players. Only version 1.05 sends it | simulated with logged requests: `test_challenges.py` |
| 0x78.5 UplayWin GetRewards | **different** | The same rewards. One that was bought for two platforms is listed once, as PS3 | captured, an empty list; Go values |
| 0x78.7 GetActions | **the same** | The catalog once after a new account, otherwise nothing | simulated: `test_rewards.py` |
| 0x78.8 SetActionCompleted | **the same** | Pays for a known action once. An unknown one is called completed and pays nothing | simulated: `test_rewards.py` |
| 0x78.9 SetActionsCompleted | **the same** | Pays for each known action once, as 0x78.8. The reply is the whole catalog, with what the account has done | simulated: `test_rewards.py` |
| 0x78.11 GetUserToken | **different** | Go sent the text of a setting, empty unless changed. Now a token that identifies the player in the overlay and ends with the connection | simulated: `test_rewards.py`; the real overlay took it on 2026-12-25 |
| 0x79.1 RegisterSaveGame | **the same** | The number from the settings | simulated: `test_project_legacy.py` |
| 0x79.2 GetACPLAssassins | **the same** | The recruits from the settings, for every player | simulated: `test_project_legacy.py` |
| 0x79.3 GetACPLCash | **the same** | From the settings | simulated: `test_project_legacy.py` |
| 0x79.4 GetACPLCollections | **the same** | From the settings | simulated: `test_project_legacy.py` |
| 0x79.5 GetACPLContracts | **the same** | From the settings | simulated: `test_project_legacy.py` |
| 0x79.6 GetACPLLandmarks | **the same** | From the settings | simulated: `test_project_legacy.py` |
| 0x79.7 UpdateAssassins | **the same** | Pretends: logged, not stored | simulated: `test_project_legacy.py` |
| 0x79.8 UpdateContracts | **the same** | Pretends: logged, not stored | simulated: `test_project_legacy.py` |
| 0x79.9 UpdateSaveGame | **the same** | Pretends: logged, not stored | simulated: `test_project_legacy.py` |

## 2. Web addresses

What `uplayserver` answers: 5 kinds of address, and 25 calls of the profile service. `REST` stands for
`/UplayServices/UplayFacade/ProfileServicesFacadeRESTXML.svc/REST/XML`. The Python server answers a call of it that is
**dropped** here with 404 and a body that the overlay reads as an error. The exception is a GET with four parts after
`REST`, the first of them the player: it has the form of the menu, and gets the menu with status 200. That holds for
`Actions/Completed/Count`, `Rewards/Purchased/Count`, `Actions/All/Count`, `Rewards/All/Count`,
`Actions/All/{language}` and `Rewards/All/{language}`, and for `Accounts/Balance`, `Accounts/Id`, `Actions/Completed`
and `Rewards/Purchased` if one more part follows, such as a language. Why "never asked" holds for the overlay we
serve: [uplay.md](../../docs/uplay.md) and the list of its services in [mainfeu-map.md](../../docs/mainfeu-map.md).

| Address | Kind | How, and why | Shown by |
|---|---|---|---|
| `/OnlineConfigService.svc/GetOnlineConfig` | **different** | The same ten names in the same order. Go put a token for the overlay into one of the addresses, made from the PSN ticket in the request. Now the ticket is ignored, and only GET is answered | `tests/web/test_online_config.py`; live test 1 |
| `/u/Uplay/...` | **different** | Files from `data/content` only. Go fetched missing ones from Ubisoft, unless `ACB_UPLAY_UPSTREAM` was set to nothing, kept them, and changed one text on the way out. `overlay build` makes that change now. A missing language now gets the English texts | `tests/web/test_content.py`; the real overlay loaded from it |
| `/uplay-probe/...` | **dropped** | On by default. Marked that the overlay had read our address. That question is settled | not shown |
| `/s/<token>/...` | **dropped** | Told who asks. The header `Token` does it now | `tests/web/test_overlay_api.py` |
| any other path | **the same** | 404 | `tests/web/test_online_config.py` |
| `REST/{user}/{platform}/{game}/{culture}`, the menu | **different** | The same document for the same rows. Without an account the name is empty; Go sent the online ID, or "Player" if it did not know who asked. The history in it has at most 500 entries. A reward counts as owned whatever platform it was bought for | `tests/web/test_overlay_api.py`, against a menu of the Go server; the real overlay showed it on 2026-12-25; its text is clean with [two settings of RPCS3](../../TODO/rpcs3-garbled-text/README.md) |
| `GET REST/{user}/History/...` | **different** | The same entries. A request without a valid token of the player gets an error, where Go sent an empty list. A player without an account gets an empty list in both. The start and the number of entries that the overlay asks for are now kept to, at most 500 | simulated: `tests/web/test_overlay_api.py` |
| `REST/GetSecureURL` | **the same** | Sends the address back | simulated: `tests/web/test_overlay_api.py` |
| `REST/getHelpSections/...` | **the same** | Pretends: no help | simulated: `tests/web/test_overlay_api.py` |
| `POST REST/{user}/Rewards/{platform}`, a purchase | **different** | The same price and charge, once. Only XML and only PS3, where Go took other forms too. A refusal has a body that says why | simulated; Go did it with the real overlay |
| `POST REST/{user}/Profile` | **different** | The quote and the avatar. Both store the form in one step and leave out fields they do not know. Now only these two fields are taken here, and the avatar is checked. Go also took those of `UserInfos` here but for the password, even an e-mail address with credential edits off, and a time zone, which is left out now. The limit of 25 characters for the quote counts what the player typed; Go counted the escaped text, where a space is three | simulated; Go did it with the real overlay |
| `POST REST/{user}/UserInfos` | **different** | Names, birthday, gender, the two ticks, e-mail and password. Both leave out fields they do not know and dates or ticks they cannot read, and store the rest. Go stored a new password first and by itself, so it stayed changed if the e-mail was then refused; now all is stored in one step. Go also stored a time zone, which is left out now. Names, gender and e-mail are checked, and a password must not hold the name. E-mail and password of a locked account cannot be changed. Go checked an old password if one was sent; now it is ignored, as the overlay sends none | simulated |
| `GET REST/{user}` | **dropped** | Never asked by the overlay we serve, only by the older one on the disc | not shown |
| `GET REST/{user}/Profile`, `.../UserInfos` | **dropped** | As above | not shown |
| `GET REST/{user}/ProfileFields` | **dropped** | As above. Go only pretended | not shown |
| `REST/{user}/Accounts` | **dropped** | As above | not shown |
| `REST/{user}/Accounts/Balance` | **dropped** | As above. The menu has the units | not shown |
| `REST/{user}/Accounts/Id` | **dropped** | As above | not shown |
| `REST/{user}/Platforms` | **dropped** | As above | not shown |
| `REST/{user}/Games` | **dropped** | As above | not shown |
| `REST/{user}/WelcomeUser` | **dropped** | As above. Go only pretended | not shown |
| `POST REST/{user}/Actions/{platform}` | **dropped** | As above. The game reports actions by call 0x78.8 | not shown |
| `REST/{user}/Actions` | **dropped** | As above. The menu has the actions | not shown |
| `REST/{user}/Actions/Completed` | **dropped** | As above | not shown |
| `REST/{user}/Actions/Count` | **dropped** | As above | not shown |
| `REST/{user}/Actions/Completed/Count` | **dropped** | As above. Gets the menu now, not 404 | not shown |
| `REST/{user}/Rewards` | **dropped** | As above. The menu has the rewards | not shown |
| `REST/{user}/Rewards/Purchased` | **dropped** | As above | not shown |
| `REST/{user}/Rewards/Count` | **dropped** | As above | not shown |
| `REST/{user}/Rewards/Purchased/Count` | **dropped** | As above. Gets the menu now, not 404 | not shown |

## 3. Settings

48 variables and 17 flags of the two programs. In Go a flag won over a variable, and that over `.env`. The Python server
reads only `acb.toml` (`--config` names another), and [acb.example.toml](../../acb.example.toml) explains each setting.
Every setting has a new name, so **the same** means here: the same effect and the same default.
Shown by `tests/test_config.py`, and by the tests of what the setting changes.

| Go | Python | Kind | How, and why |
|---|---|---|---|
| `ACB_ADVERTISE` | `server.address` | **different** | Go found out the address of the PC by itself. Now the default is 127.0.0.1, so for a console it must be set |
| `ACB_AUTH_PORT` | `server.login_port` | **the same** | 21030 |
| `ACB_RDV_PORT` | `server.secure_port` | **the same** | 21031 |
| `ACB_HTTP` | `server.http_port`, `server.listen` | **different** | Port 80 as before. The address to listen on is one setting for all ports, and is this PC only as long as `address` is 127.0.0.1 |
| `ACB_GAME_AUTH_PORT` | none | **dropped** | Told the one program the port of the other. There is one program now |
| `ACB_SETTINGS` | `server.assets` | **different** | One folder for all files that come with the server, with fixed names in it. Go could also be given one finished archive, or none |
| `ACB_PRIVACY` | `server.assets` | **different** | `privacy.txt` in it |
| `ACB_NEWS_PATH` | `server.assets` | **different** | `news.json` in it |
| `ACB_UPLAY_CATALOG` | `server.assets` | **different** | `uplay/catalog.json` in it. Without the file Go did not start; now there is a warning. An empty value, for no catalog, is gone |
| `ACB_TICKET_KEY` | `server.assets`, `server.data` | **different** | `ticket_public.pem` in the first. Keys of Sony lie in `psn_keys` in the second |
| `ACB_DB` | `server.data` | **different** | A folder, with `acb.sqlite` in it. An empty value ran Go without a database; that choice is gone |
| `ACB_LOG_DIR` | `server.runs` | **different** | A folder for each run. An empty value meant no log file; that choice is gone. The event logs of all but the newest 30 runs are deleted at a start (`logging.keep_runs`), except of runs with a traffic recording. Go deleted none |
| `ACB_LOG_FORMAT` | none | **dropped** | The file is always JSON lines. `python -m acb logs` shows them as text |
| `ACB_RC4_KEY` | none | **dropped** | The key is part of the game and never differs |
| `ACB_REAP_AFTER` | none | **dropped** | Always 60 seconds of silence, the default of Go, where it could also be turned off |
| `ACB_TICKET_TRUST` | `server.ticket_trust` | **different** | The same three words. **`log` by default, before `off`.** More is checked, see 0x0B.4 |
| `ACB_STARTING_XP` | `game.starting_xp` | **different** | **1000 by default, before 0** |
| `ACB_CROSS_MODE_MATCHMAKING` | `game.cross_mode_matchmaking` | **the same** | Off |
| `ACB_PEER_PORT_REMAP` | `rpcs3.peer_port_remap` | **different** | On or off, off by default. Other ports than 3658 and 3659 can no longer be given, as nobody needed them |
| `ACB_FAKE_SESSIONS` | none | **dropped** | Invented sessions for a test of the search. `python -m acb simulate --players 2` makes real ones |
| `ACB_UBI_SIGNUP_BONUS` | `game.sign_up_units` | **the same** | 10 |
| `ACB_UBI_ACCOUNT_LINKED` | `accounts.sign_in_screen` | **different** | `auto` is `true`, the default in both, and `true` is `false`. "Always show the screen" is gone: it was for tests |
| `ACB_UBI_SIGNIN_REJECT` | none | **dropped** | Let any password in. It was for tests |
| `ACB_GRANT_ONLINE_PASS` | `game.granted_privileges` | **the same** | A number in a list. Given with a new Ubisoft account, none by default |
| `ACB_GRANT_TRAJANS_MARKET` | `game.granted_privileges` | **the same** | As above |
| `ACB_GRANT_AQUEDUCTS` | `game.granted_privileges` | **the same** | As above |
| `ACB_GRANT_HELMSCHMIED_ARMOR` | `game.granted_privileges` | **the same** | As above |
| `ACB_GRANT_HARLEQUIN` | `game.granted_privileges` | **the same** | As above |
| `ACB_GRANT_OFFICER` | `game.granted_privileges` | **the same** | As above |
| `ACB_FACEBOOK_SGID` | `project_legacy.save_id` | **the same** | 1. The value 0, which stops everything, is refused in both |
| `ACB_FACEBOOK_CASH` | `project_legacy.cash` | **the same** | 0 |
| `ACB_FACEBOOK_COLLECTIONS` | `project_legacy.collections` | **the same** | 0 |
| `ACB_FACEBOOK_LANDMARKS` | `project_legacy.landmarks` | **different** | 0, and the same effect. Bits beyond the 13 landmarks are refused now |
| `ACB_FACEBOOK_CONTRACTS` | `project_legacy.contracts` | **different** | 0, and the same effect. Bits beyond the 25 contracts are refused now |
| `ACB_FACEBOOK_ASSASSINS` | `project_legacy.assassins` | **different** | None. Written as a table, at most 118, where Go took any number |
| `ACB_UPLAY_ALLOW_CREDENTIAL_EDITS` | `uplay.credential_edits` | **different** | Off. Even so Go took a new password if the right old one came along; now it is refused. The overlay sends no old password |
| `ACB_UPLAY_CONTENT` | `server.data` | **different** | `content` in it, made by `overlay build` |
| `ACB_UPLAY_UPSTREAM` | none | **dropped** | By default Go fetched from Ubisoft's host what was missing, and only an empty value stopped that. Now nothing is fetched. All files the overlay needs are in the folder, but for two pictures that nobody has |
| `ACB_UPLAY_PATCH_VARS` | none | **dropped** | Off by default. If asked for, Go wrote addresses and settings into the package while it was served. The overlay that is used now does not need it |
| `ACB_UPLAY_PAGE` | none | **dropped** | Served another page for a test |
| `ACB_UPLAY_PAGE_ASSETS` | none | **dropped** | As above |
| `ACB_UPLAY_PROBE` | none | **dropped** | On by default. See `/uplay-probe/` in list 2 |
| `ACB_UPLAY_REQUIRE_SESSION` | none | **dropped** | Asked whether the player is in the game when the token is used. By default Go only logged the answer, so a token was good for 12 hours, also after the player had left. Now the token ends with the player's connection |
| `ACB_UPLAY_METHOD11` | none | **dropped** | The reply of 0x78.11 is the token now |
| `ACB_NEWS_TEXT` | none | **dropped** | Had no effect any more in Go but a warning that points to `news.json` |
| `ACB_TICKET_SIGNATURES` | none | **dropped** | Replaced by `ACB_TICKET_TRUST` already in Go, which did not start with it |
| `ACB_TICKET_IDENTITY` | none | **dropped** | As above |
| `ACB_CONNECT_PRINCIPAL` | none | **dropped** | As above |
| `acbserver -advertise` | `server.address` | **different** | As `ACB_ADVERTISE` |
| `acbserver -auth-port` | `server.login_port` | **the same** | 21030 |
| `acbserver -rdv-port` | `server.secure_port` | **the same** | 21031 |
| `acbserver -capture` | `server.traffic_log` | **different** | On or off. One file in the folder of the run, before one for each port in a folder of your choice |
| `acbserver -env` | `--config` | **different** | Another kind of file |
| `acbserver -log-source` | none | **dropped** | An event has a name, by which its place in the code is found |
| `acbserver -fragment-delay` | `server.fragment_pace_ms` | **different** | Whole milliseconds from 1 to 20, 2 by default as in Go, which took any time |
| `acbserver -v` | `logging.console`, `logging.file` | **different** | A level for each area |
| `acbserver -probe-stats` | none | **dropped** | Numbered the statistics to find out which is which. That is known now |
| `acbserver -trace` | none | **dropped** | Every packet in the log. `traffic_log` and `python -m acb decode` show them |
| `uplayserver -advertise` | `server.address` | **different** | As `ACB_ADVERTISE` |
| `uplayserver -game-auth-port` | none | **dropped** | As `ACB_GAME_AUTH_PORT` |
| `uplayserver -http` | `server.http_port`, `server.listen` | **different** | As `ACB_HTTP` |
| `uplayserver -env` | `--config` | **different** | Another kind of file |
| `uplayserver -log-source` | none | **dropped** | As above |
| `uplayserver -v` | `logging.console`, `logging.file` | **different** | As above |
| `uplayserver -trace` | none | **dropped** | Each request is in the log anyway, as `web.request`, up to a limit |

`ACB_CXB_REFERENCE` is read by a Go test only. New in the Python server: `server.titles`, `logging.keep_runs` and
`logging.run_megabytes`.

## 4. Tools

All of them stay under the tag `go-final`. "No successor" means that a question about the game's files needs the old tool.

| Tool | Kind | Successor, or why there is none |
|---|---|---|
| `cmd/tools/capscan` | **different** | `python -m acb decode` lists the calls of a recording. The questions it had about keys and checksums are answered |
| `cmd/tools/cxbgen` | **dropped** | Made a row of settings archives to find out what the game takes. That is known |
| `cmd/tools/ddlparse` | **dropped** | No successor. Its results are in `docs/ddl` |
| `cmd/tools/forge` | **dropped** | No successor. Reads the game's `.forge` archives; the server never does |
| `cmd/tools/gearbig` | **different** | `python -m acb overlay list`, `extract` and `verify`. Packing, replacing files and writing the manifest is done by `overlay build` only, or in code with `acb.formats.big_file` |
| `cmd/tools/pinggap` | **dropped** | Measured how often the game says that it is there. The results are in [the measurements](2026-12-24-transport-measurements.md) |
| `cmd/tools/replayactions` | **dropped** | Paid for actions that an old log held and the server of that time had not answered. The game reports all of them again at each start, by 0x78.9 |
| `cmd/tools/uplayclient` | **different** | `python -m acb simulate --overlay`. It reads replies as the real overlay does, but only from a server of its own: it cannot judge a running server or a saved reply. The old tool stays the better one for that |
| `cmd/tools/uplayprobe` | **different** | `python -m acb simulate --overlay` tests only a server of its own, and `simulate --server` only the game's side of a running one. The overlay of a running server can no longer be probed |
| `cmd/tools/internal/cxbpeek` | **different** | Shows what is in a settings archive. `acb.formats` reads one in code, but there is no command |
| `cmd/tools/internal/prudpclient` | **different** | `src/acb/sim/client.py`, for the simulated players |
| `tools/cxb_toolkit.py` | **different** | `acb.formats` packs and unpacks in code, but there is no command. Needs no Go code |
| `tools/grant.py` | **different** | `python -m acb grant` and `accounts list`. A player may be given by name. An exact number of units, "all at once" and a note of your own are gone. The old tool works on the old database only |
| `tools/make_fixtures.py` | **the same** | Belongs to the Python tests, and stays |
| `tools/ppuhash.py` | **dropped** | No successor. Worked out the name under which RPCS3 looks for a patch. Removed on 2026-12-27, as it followed source of RPCS3, which is under the GPL-2.0. [client-patches.md](../../docs/client-patches.md) says how the name is made |
| `tools/feu/restore_bootstrap.py` | **the same** | Edit in `src/acb/overlay/page_edits.py`. `tests/overlay/test_page_edits.py` compares the page after all six edits with a recorded hash of what the six scripts made together. It does not run the scripts |
| `tools/feu/highlight_format.py` | **the same** | As above |
| `tools/feu/add_stage_placements.py` | **the same** | As above |
| `tools/feu/show_ps3_avatar.py` | **the same** | As above |
| `tools/feu/add_uplay_logo.py` | **the same** | As above |
| `tools/feu/add_bottom_bar.py` | **the same** | As above |
| `tools/feu/as2.py` | **dropped** | No successor. Shows the code of the overlay's pages as text. Needs no Go code, and [uplay-package.md](../../docs/uplay-package.md) uses it, so it should stay |

New commands: `check`, `simulate`, `logs`, `status`, `psn-key`, `accounts set-password` and `release`, `import-go`, `docs`.

## 5. Files

`import-go` reads the old database only. "Players" says whether a file holds data of players, which is private.

| File | Players | Kind | For the move to the new server |
|---|---|---|---|
| `runtime/data/acbserver.sqlite`, with `-wal` and `-shm` | yes | **different** | Now `data/acb.sqlite`. **`import-go` takes over** players, statistics, privileges, Ubisoft accounts without their passwords, units, rewards, actions, scores and match reports. It leaves out who is online, the tokens of the overlay, the server's keys and the consoles (`tests/test_import_go.py`). Keep the old file |
| `runtime/logs/acbserver-<time>.log` | yes | **different** | Now `runs/<run>/events.jsonl`. Not taken over, not needed. Research reads old ones. Go kept all; the new server deletes the event logs of all but the newest 30 runs, except of runs with a traffic recording |
| `runtime/logs/uplayserver-<time>.log` | yes | **different** | As above |
| `<time>-auth.acbcap`, `<time>-rdv.acbcap` | yes, with tickets | **different** | Now `runs/<run>/traffic.acbcap`, in the same format, with `traffic_log = true`. Docker made them at every start, in `ref/captures`. Not needed by the server. The tests replay them, so keep them |
| `.env` | maybe | **different** | Now `acb.toml`. Not taken over: see list 3 for each name |
| `runtime/assets/gamesettings/gamesettings_C50049_D50041_S6155/` | no | **the same** | Needed. Used where it is |
| `runtime/assets/gamesettings/gamesettings_C60257_D50041_S6155/` | no | **missing** | Settings of version 1.05. *2026-12-27: served now, so it stays* |
| `runtime/assets/gamesettings/gamesettings_c1380_d873_s6285.cxb` | no | **missing** | Settings of the PC version. Not served. *2026-12-27: stays as data, see [TODO/1.05](../../TODO/1.05/README.md)* |
| `docs/client-schema.txt` | no | **missing** | Go checked the settings trees against it at the start and refused what the game cannot read. The Python server has no such check |
| `docs/client-gamebricks.txt`, or `gamebricks.txt` in a tree | no | **missing** | As above, for the parts of a game mode |
| `runtime/assets/privacy.txt` | no | **the same** | Used where it is |
| `runtime/assets/news.json` | no | **the same** | Used where it is. Read again at every call |
| `runtime/assets/ticket_public.pem` | no | **the same** | The public key of RPCN. Used where it is |
| `runtime/assets/uplay/catalog.json` | no | **the same** | Used where it is |
| `runtime/assets/uplay/content/` | no | **different** | Go served it, and wrote what it fetched into it. Now `overlay build` copies from it to `data/content`. Not in git, so keep it |
| `runtime/assets/uplay/splash/uplay-splash.png` | no | **different** | Input of `overlay build`, before of the scripts. In git, and stays |
| `runtime/assets/uplay/package-original/`, `logo/`, `ps3buttons/` | no | **different** | As above, but not in git, so keep them |
| the file of `ACB_UPLAY_PAGE`, such as those in `runtime/assets/uplay/pages/`, and the folder of `ACB_UPLAY_PAGE_ASSETS` | no | **dropped** | For tests of other pages. Not needed |
| `Dockerfile` | no | **different** | Built the Go programs. A new one is [still to come](../../TODO/linux-and-docker/README.md): the test on Linux was put off by the owner on 2026-12-25 |
| `docker-compose.yml` | no | **different** | Two containers with published ports. One container on the network of the host is planned, for Linux only. Not tried yet |
| `.dockerignore` | no | **different** | Comes with the new `Dockerfile` |
| `Makefile` | no | **dropped** | Started and built the Go programs. `python -m acb serve` needs no build |
| `go.mod`, `go.sum` | no | **dropped** | Go only. `pyproject.toml` lists what Python needs |
| `bin/acbserver`, `bin/uplayserver` | no | **dropped** | Built programs, not in git. Not needed |

New files of the Python server: `data/psn_keys/`, for keys of Sony, and `runs/<run>/status.json`, for `python -m acb status`.
All in `data` and `runs` but the overlay's files is private.
