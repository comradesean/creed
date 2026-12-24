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
| What does the overlay do with the token of `0x78` 11? | Any text is accepted | Send a distinct text and look for it in the overlay's HTTP requests |
| What do `Gathering`'s policy argument, flags and state do? | Its two makers write 0, or bit 0 of the flags (`0x13d7774`, `0x13e6e8c`) | Set each to 1 in the reply of `0x21` 1. Does the news still load? |

## Values and meanings: matches and statistics

| Question | Tried | Live test and what to look for |
|---|---|---|
| Which value of `SpStatistic` does `type_value` select on `0x65`? On `0x6C` 1 means `int32`, yet the one body has a float under 1 and an integer under 0 | One captured body. 27 of 72 properties have 1, always the same ones by property | Play a mission that changes many figures and save. One entry with a nonzero integer under 1 disproves "1 is float" |
| What does each `property_id` (1 to 72) of `0x65` count? | None is mapped | Note the figures of the single-player statistics screen, play, save, and match the changes with the two bodies |
| What does `write_policy` mean on `0x65`, and does 0 mean "add" on `0x6C`? | 2 on every entry of `0x65`. On `0x6C` it is a literal of the caller, and nothing reads it on receipt | Finish two matches with known experience. If the second figure is the gain and not the total, 0 adds |
| Does `board_id` of `0x65` take other values than 1? | Only 1 seen | Look at the bodies of a save in each game mode, Virtual Training included |
| Do the `0x73` replies follow the flat encoding? | DDL and three writers (3, 4, 5) agree on the requests. The reply reader `0x705f0` was not read field by field. No read was ever seen | Open the leaderboard of a Virtual Training mission. Look for 4 then 5, and answer with two rows. A crash means the layout |
| Is `timeInMilliseconds` of `0x73` 1 a time for every `mission_type`? | The DDL names it. No table of missions was found | Finish one mission twice with a noted time and one that is scored by points. Compare with the bodies |
| What fills `friend_ids` of `0x73` 1? | Empty in all 23 bodies | Submit a score with a PSN friend who has the game. Look for a principal in the list |
| Do the reports of `0x76` (1.05 only) mean what their names say? | Names are another project's. The report builder is the caller of the new writer in MP 1.05 and was not read | Play one match on 1.05, note score and kills on the last screen and compare. Then quit one early: `game_mode` should become 4 |
| What are values 2, 7, 8, 13 of `game_mode` there, and what is `platform`? | `platform` is always 0 | One match per mode, and compare |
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
| Do starting statistics that are all zero make the game load the lobby again and again? | docs/services.md says they appear to, from the Go server. New players start with 1000 XP | Set `game.starting_xp` to 0, restart and open multiplayer. Look for the same calls coming round again |
| Does the game accept our `LookupSceNpIds` (`0x53` 1) reply that holds an identity? | No captured reply holds one. The layout is from the program | Live test 1: the menu and wherever the own name is shown. A hang or a wrong name after the call means the layout |
| Are 10 attempts, about 3 s, enough before a packet is given up? | The slowest acknowledgement of a fragment in the captures took 2.5 s ([measurements](2026-12-24-transport-measurements.md)) | Live test 1: count `given up` in the closing lines of `events.log` |
| What does the game do when `GetAccount` says an account is linked and no overlay is served? | All captured replies said so, with the overlay's files there (Go server). The Python server has none until step 5 | Live test 1: look for `404` lines from `acb.web` and calls without a handler, and note whether the menu is reached and what the screen shows |

## The new server in a match

[live-test-2.md](live-test-2.md) has the steps.

| Question | Tried | Live test and what to look for |
|---|---|---|
| What does the game do at the end of a match when `SendPlayerStats` (`0x6C` 2) is refused? | The Python server has no handler for it until step 4. docs/services.md says that the game then treats the end of the match as a failure, without a capture of it. In the captured match both consoles sent it | Live test 2, step 3: the line `sent SendPlayerStats, which has no handler`, and what both screens show after it |
| Is one introduction (`0x03` 2) for each request enough? | The Go server sent the host two in the captured match, one for each address of the host. The Python server sends one | Live test 2, step 3: after `is introduced to player`, the host's `AddParticipants` |
| Does the other player take over when the host leaves the lobby? | All 4 captured `MigrateSession` came before the old host left ([measurements](2026-12-24-session-measurements.md)). That the game goes on with our reply is not shown | Live test 2, step 4: `taken over by player`, and whether the other console stays |
| Does a player take over from a host that vanished, and how soon? | Never captured. The server keeps such a session without a host until one of its players calls `MigrateSession` or `RegisterUrls`, or the last one leaves | Live test 2, step 5: `taken over by player` or `ended` within two minutes |
| Do two lone hosts merge on this server? | Seen once, with the Go server (docs/play-now-lifecycle.md, section 8) | Live test 2, step 6: with the same mode, one session ends after 20 to 30 s and its player is in the other |
| Does the RPCS3 patch for two players work? | Checked against the program; our notes record no run of it (docs/client-patches.md, 1.9) | Live test 2, step 3: the lobby counter says `(2/2)` and the match starts |

## Not work

These cannot be settled from the game, so do not try again: the four zeroed numbers of the leaderboard
requests (the client writes 0 on every path), the padding inside a PSN identity, and field 7 of the
PSN ticket ("un").
