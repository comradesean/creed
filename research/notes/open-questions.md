# Open questions

What static reading has not settled. A row leaves this list when it is answered: put the answer in
the class and a dated note. The rows of docs/proto-open-questions.md that were still open were moved
here, so continue in this file.

Every test runs against our own server with one of our own consoles or an emulator, and a capture
on. "1.0" and "1.05" are versions of the game. "The audit" is
[2026-12-24-call-audit.md](2026-12-24-call-audit.md).

**Calls without a known layout:** none in the two game programs, where every call that can be sent has
a class. The overlay may have some: see the first row.

## Calls: does the game make them, and with what

| Question | Tried | Live test and what to look for |
|---|---|---|
| Which calls can the overlay (UPlayBrowser.ppu.elf) send on `0x0E`, `0x15`, `0x19`, `0x24` and `0x32`? It registers all five | docs/uplay.md lists its registrations but only the stubs of `0x1D` and `0x78`. A job named `CallChangePasswordByGuest` points to `0x19` 24. The decrypted program is not on this PC | Decrypt it again and list the callers of its method writer `0x2e870c`. Or open every Uplay screen from the main menu, the forgotten password included, and look for these protocols in the capture |
| When does the game send `0x24` Tracking 1 to 4, and what do the tags hold? | The writers exist in both programs; no capture or log has a call | Answer `0x6F` 1 `GetTagConfiguration` with true, play one mission, and look for `0x24`. Then the same with false |
| When does the game send `0x70` MetaSession, and what do its values mean? | Layouts and task names were read; no value was traced | [Live test 2](live-test-2.md) is the first look. Then make a group of two, play two matches in a row and leave. Look for `0x70` 5 or 6 when the group forms and 7 between matches. Compare the ten numbers of 5 with the session key and principals |
| When does the game send `0x18` 2 `InsertItem`? | The task `0x13cba64` was read, not what starts it | Look for it in every capture. Compare `name` and `contents` with the files of `0x71` |
| Does EBOOT use `0x19` at all, or only Uplay accounts (`0x1D`)? | Six writers exist | Start single player with a new PSN user that has no Uplay account yet, sign in, and look for `0x19` |
| What starts `0x23` 2 and 3, and what may a code look like? | EBOOT only; the writers and the reply were read | Redeem a made-up code in the single-player menu, if there is an entry for it. Look for `unique_key` and compare it with what was typed |
| When are `0x0B` 2 and `0x03` 3 sent? | Writers only | [Live test 2](live-test-2.md) is the first look, with two consoles on one network. Then a match of three or more where one is behind a second router |

## Values and meanings: accounts, news and Uplay

| Question | Tried | Live test and what to look for |
|---|---|---|
| Does the client show a channel in the reply to `0x1F` 2 `GetChannelsByTypes`? | Settled from the program: the elements are `NewsChannel`. Only empty lists were ever captured | Answer with the channel of `0x21` 1. The capture should show `0x1F` 10 or 8 for its id, or the menu a maintenance notice. A crash means a text in it was empty |
| What are the three members of `ExternalAccount`? | Both game programs read `u32`, text, text (the audit). The overlay's reader was not read | Answer `0x1D` 3 with one element of 1, "a", "b", from the game first and from the overlay second. Look for a hang, then for the texts on the account screen |
| What do the news header's `parent_id`, `sender_principal`, `life_time` and `flags` do? | No reader found; a sweep for other readers of offsets +20, +28 and +32 was never made | Publish four items that each have one of them set to 1, and compare the title menu. Then one with `life_time` 1 and a date of yesterday: is it gone? |
| Does the client match on `recipient_id`? | The removed `rmc_bodies.ksy` said so without an address | Publish two items, one with a wrong `recipient_id`. Is it shown? |
| What does `html_version` of `GetTOS` select? | Always 0. No string leads to the code | It is the client's value, so look for one that is not 0: open the privacy page from the console and from the overlay |
| Where are the first and third text of the `GetTOS` reply used? | No reader found | Send "AAA", the page and "CCC". Look for either text on any registration screen |
| Should `sort_expression` or `culture_name` change the `0x78` 5 `GetRewards` reply? | "Code" in all 58 calls; the culture is of the form xx-XX. Static search is exhausted | Set the console to another language and look at `culture_name`. Send the rewards in reverse order: does the screen sort them? |
| What is the unknown text of a reward's or action's platform? | Decoder only (docs/uplay.md) | Send "AAA" there with one reward and look for it on the Uplay screen |
| What do `Gathering`'s policy argument, flags and state do? | Its two makers write 0, or bit 0 of the flags (`0x13d7774`, `0x13e6e8c`) | Set each to 1 in the reply of `0x21` 1. Does the news still load? |

## Values and meanings: matches and statistics

| Question | Tried | Live test and what to look for |
|---|---|---|
| Which value of `SpStatistic` does `type_value` select on `0x65`? On `0x6C` 1 means `int32`, yet the one body has a float under 1 and an integer under 0 | One captured body. 27 of 72 properties have 1, always the same ones by property | Play a mission that changes many figures and save. One entry with a nonzero integer under 1 disproves "1 is float" |
| What does each `property_id` (1 to 72) of `0x65` count? | None is mapped | Note the figures of the single-player statistics screen, play, save, and match the changes with the two bodies |
| What does `write_policy` mean on `0x65`, and does 0 mean "add" on `0x6C`? | 2 on every entry of `0x65`. On `0x6C` it is a literal of the caller, and nothing reads it on receipt | [Live test 3](live-test-3.md), part 4: two matches with known experience. If the second figure is the gain and not the total, 0 adds |
| Does `board_id` of `0x65` take other values than 1? | Only 1 seen | Look at the bodies of a save in each game mode, Virtual Training included |
| Do the boards of `0x73` look right in the game? | Decoders, direction and page were read ([note](2026-12-25-challenge-replies.md)). No read was ever seen, and that the screen is Virtual Training is inferred | [Live test 3](live-test-3.md), part 7. With Virtual Training unlocked, highlight a mission: look for 4, 3, 5 with range (0, 1), and 3. Open its leaderboard: 5 with a page. Do it with two stored players, for a board below 100 and one from 100, and compare order and ranks |
| Which mission belongs to which `mission_type` of `0x73`? | Authored in the game's data, not in the program | Finish one mission at a time and note its name and the number in the body |
| Are 30000 ticks of the clock behind a time of `0x73` one second? | The factor is proven (`0x12e2d40`). The code that fills the clock was not found | [Live test 3](live-test-3.md), part 7: finish a mission that the save has never finished, or beat its best time, as the game sends the saved best. Compare the noted time with the log: 1/100 s is expected |
| Which `offset` and `size` does the Flash film ask for on `0x73` 5, and how does it write time and points? | 0 and 50 are the defaults. The film's data was not opened | Scroll a leaderboard of more than 50 players, note the ranges in the log and how a known score is written |
| What does the player see when a board of `0x73` fails, or when no reply comes? | A dialog with text 0x45f3f follows an error; the text was not found. The timeout was not read | Answer 4 with an error and open a leaderboard. Then do not answer at all |
| When does the story unlock Virtual Training? | `MissionActionUnlockVRMissions` unlocks it; its place in the story was not found | Note in which sequence the menu appears |
| Do the reports of `0x76` (1.05 only) mean what their names say? | Names are another project's. The report builder in MP 1.05 (`0x271030`) was read on 2026-12-26: score and kills are those of the local player, `game_mode` is the number of the mode, and 4 is Wanted, also sent by who quits | Play one public match on 1.05 with two consoles, note score and kills on the last screen and compare. Then quit one early: `game_mode` should become 4 |
| Does the real 1.05 draw the pyramid and the grade boards from what the server makes? | Page, reader and boards were read ([templar-grades.md](../../docs/templar-grades.md)). Simulated players only | [Live test 5](live-test-5.md), parts 4 to 6 |
| Do only ranked matches of 1.05 count for the grades? | Players say so. The writer `0x2733bc` was read, but not what decides whether it is called | Two consoles: a public match and then a ranked one, and look for statistic 4 in the calls |
| Why does joining a friend's private match fail at times? | It failed on 2026-08-23 with "UNREACHABLE" and worked on 2026-08-24 (docs/services.md). What differed is not known | Live test 2, step 7: try Join Friends and the Invite button, and note which of them leads to `0x2A` 6 |
| Is session attribute `0x65` the map? | Two values were seen in one map's queue (docs/findings-log.md) | Host a private match on each map and list the attribute of `0x2A` 1 |
| What writes attribute 7 (private)? | Every `CreateSession` sends it; the write site was not found | None needed for the server. In the program: the callers of `0x15bd208` with 7 |
| Does anything change the search radius of 1 in 1.0? | The constructor `0x16b0334` sets it | Search at a level in band 2 or higher and look at `0x69` and `0x6a` in the third request: own band less and plus 1 |
| What does a peer do with a probe URL without `stream`? | 1,106 captured, all answered; the answer is empty | Two consoles behind different routers. Send the URL of `0x03` 2 once with the `stream` that the peer registered and once without, and see whether the match connects |
| May a leaderboard name query (`0x6C` 6) ask for several players, and is the rank then of the whole board? | One query seen | Open the friends leaderboard with two friends who have scores |
| What does the contact's unknown flag do? | Copied, never tested (`0x1b0eb14`). No effect can be expected | None |

## Our server's own choices

| Question | Tried | Live test and what to look for |
|---|---|---|
| Does the game accept a notification (`0x0E` 1), and what does each type do? | Decoder and listeners found. ref/acb-rdv says the type is a kind times 1000, and that 1002 is MetaSession's | Send one with type 1002 and param1 of 1 to a console in a lobby. The empty success comes back if it was decoded. Then watch for a new call |
| Can the game send a text of length 0, which our `String` refuses? | The writer (`0x149463c`) writes a bare 0 for a text object without a buffer. Not in any capture | Count the decode errors of the new server. One that names an empty text settles it, and `String` must then accept 0 |
| Should removing a player from an unknown session fail, as adding one does? | The Go server and the Python server both succeed for one and refuse the other, with `0x80120003`. The five captures on which the two are compared hold no such call | End a match while the host's session is gone. Does the client retry or go back to the menu? |
| What does the client do with the reply when a session is full? | `0x2A` 6 was called twice, with no body kept. The Python server refuses it as the Go server does: `0x80120007` for a session with private slots only, else `0x80120006` | Fill a session of two, join from a friend's profile and look at the error shown |

## The new server on the way to the menu

[live-test-1.md](live-test-1.md) has the steps.

| Question | Tried | Live test and what to look for |
|---|---|---|
| Do starting statistics that are all zero make the game load the lobby again and again? | docs/services.md says they appear to, from the Go server. New players start with 1000 XP | Set `game.starting_xp` to 0, restart and open multiplayer with a player who is new to the server, as the setting counts only for those. Look for the same calls coming round again |
| Does the game read the identity in our `LookupSceNpIds` (`0x53` 1) reply rightly? | It was answered in [live test 1](live-test-1.md) and the game went on to the menu. Whether the name was shown rightly everywhere was not noted | Live test 2: your own name and that of the other player, wherever they are shown |
| Are 10 attempts, about 3 s, enough before a packet is given up? | The slowest acknowledgement of a fragment in the captures took 2.5 s ([measurements](2026-12-24-transport-measurements.md)). Nothing was given up in [live test 1](live-test-1.md), with RPCS3 on the PC of the server | Live test 2, with a second PC: count `given up` in the closing lines, which `.venv\Scripts\python.exe -m acb logs --event connection.closed` lists |

## Tickets of real consoles

| Question | Tried | Live test and what to look for |
|---|---|---|
| Does Sony sign this game's tickets with ECDSA on secp192r1 over SHA-1, and with which key? | Other projects found that for other games ([Sony's signature](../../docs/authentication.md#sonys-signature)). We have no ticket of Sony's, and found no published key for this game. `.venv\Scripts\python.exe -m acb psn-key` was tried with invented tickets only | A real PS3 signed in to Sony's PSN, `traffic_log = true`, and two starts of the game up to the multiplayer menu. Then `psn-key` with the recording ([the steps](../../docs/authentication.md#finding-the-key-for-this-game)). "The key is now in" settles it, and the issuer should be four bytes in hex. "Not signed as expected" means that no one key signed them all: try two new recordings alone first, and if it is said again, Sony uses another curve, digest or range of bytes. If both starts bring "1 different ticket", the console kept its ticket: sign out of PSN and in again |

## The new server in a match

[live-test-2.md](live-test-2.md) has the steps.

| Question | Tried | Live test and what to look for |
|---|---|---|
| Is one introduction (`0x03` 2) for each request enough? | The Go server sent the host two in the captured match, one for each address of the host. The Python server sends one | Live test 2, step 3: after `is introduced to`, `joined by` with the other player's number |
| Does the other player take over when the host leaves the lobby? | All 4 captured `MigrateSession` came before the old host left ([measurements](2026-12-24-session-measurements.md)). That the game goes on with our reply is not shown | Live test 2, step 4: `taken over from`, and whether the other console stays |
| Does a player take over from a host that vanished, and how soon? | Never captured. The server keeps such a session without a host until one of its players calls `MigrateSession` or `RegisterUrls`, for 5 minutes at most, or the last one leaves. It ends sooner if the old host leaves a second session behind | Live test 2, step 5: `taken over from` or `ended` within two minutes |
| Do two lone hosts merge on this server? | Seen once, with the Go server (docs/play-now-lifecycle.md, section 8) | Live test 2, step 6: with the same mode, one session ends after 20 to 30 s and its player is in the other |
| Does the RPCS3 patch for two players work? | Checked against the program; our notes record no run of it (docs/client-patches.md, 1.9) | Live test 2, step 3: the lobby counter says `(2/2)` and the match starts |

## What players keep

Simulated players have shown all of this. [live-test-3.md](live-test-3.md) has the steps for the game.

| Question | Tried | Live test and what to look for |
|---|---|---|
| Does the game's own screen to sign in open without the Uplay overlay, and can an account be made there? | It worked with the Go server, which also serves the overlay (docs/accounts.md). Here only simulated calls | Live test 3, part 2: `made the Ubisoft account`, then the welcome page. Live test 4, part 6, tries it beside the overlay |
| Does the game show the kept experience after a restart, and after the import from the Go server? | Simulated: the same reply before and after | Live test 3, parts 1 and 3 |
| Do the leaderboards open with our replies, ME and FRIENDS included? | The Go server's did. Ours have the same rows, ranks and totals ([comparison](2026-12-24-step-4-replies.md)) | Live test 3, part 3: no board waits for ever |
| Does the game send a result again as a new call after a reconnect? It would be added twice | Never seen | Live test 3, part 4: no `earned` line without a match |
| Does a real game play on in strict mode? | All recorded tickets pass ([strict mode](../../docs/authentication.md#strict-mode)) | Live test 3, part 5 |
| What does the menu show if there is no news? | Never seen on a console | Live test 3, part 3 |

## The Uplay overlay

The real overlay opened with this server on 2026-12-25 and showed its menu. [live-test-4.md](live-test-4.md) has the
steps for the rest.

| Question | Tried | Live test and what to look for |
|---|---|---|
| Does the overlay buy with our replies, and does the game have the reward afterwards? | Simulated | Live test 4, part 2: `bought the reward`, then the outfit in the game |
| What does it show when a purchase or an edit is refused? | The page's code only: a guess is its general message | Live test 4, parts 2 and 3 |
| Are the edits sent as the page's code says, a name with an accent too? | Simulated | Live test 4, part 3: `changed the profile`, and the same after a restart |
| What does an open overlay do when the server restarts? | Simulated: a menu without a player, and refusals until it is opened again | Live test 4, part 4 |
| Can a player sign in, or make an account, at the overlay's login screen? | It stops there; nobody typed anything | Live test 4, part 6: `signed in to the Ubisoft account` |
| Which code does the game send for which action? | The catalog says `3` is "Déjà Vu", replay a memory. Never compared | Live test 4, part 5: `completed Uplay action` |

## Not work

These cannot be settled from the game, so do not try again: the four zeroed numbers of the leaderboard
requests (the client writes 0 on every path), the padding inside a PSN identity, and field 7 of the
PSN ticket ("un").
