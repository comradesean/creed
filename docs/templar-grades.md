# The templar grades

The weekly ranking of version 1.05: a pyramid of ten grades, from Grand Master to Disciple. The game only shows it. The
server has to make it, and this tells by which rules. What comes from where is kept apart:

- [What the game does](#what-the-game-does), read in its program and its menus.
- [What players reported](#what-players-reported) at the time, with links.
- [Our own rules](#our-own-rules), where neither says anything.
- [What is not known](#what-is-not-known).

**The real 1.05 has shown grades made by this server**, on 2026-12-27 with one player: all four grades and their scores in
the pyramid, and the four boards, WORLDWIDE and ME. [Live test 5](../research/notes/live-test-5.md#results) has the
results, and what was not looked at. The grades were made from invented results of a week, as real matches need two
consoles.

Addresses are runtime addresses of the multiplayer program of 01.05, `mp_scimitar_fin.elf` with the MD5 `45da115c…`.
The menus were read from an installation of the European edition, BLES00909. That the American one has the same is assumed.

## In short

1. In each week a player's **three best matches** count, for each of three groups of modes by itself.
2. When the week is over, every score **loses a quarter and gains the week's three best**.
3. All players with a score are put in order, and get a **grade** by their place.
4. Until the next week is over nothing changes. The pyramid page shows the present score and a forecast.

Only 1.05 sends what this needs. Who plays only 1.0 is in no pyramid, and 1.0 shows none.

| Group | Modes | Statistic of the week | Statistic of the grade |
|---|---|---|---|
| Free for all | Wanted, Advanced Wanted, `assassinate` | 2 | 3 |
| Co-op | Alliance, Advanced Alliance | 12 | 13 |
| Team | Manhunt, `pacman` (Chest Capture), `teamvip` | 22 | 23 |
| All modes | the three together | 32 | 33 |

The modes of a group are those with the same `TemplarGrade` in the settings documents of 1.05.

## What the game does

### The score

The page of the pyramid calculates the score after the next update (`0x435e10`), for each group:

```
average    = trunc(score * 0.25 + 0.5)
next score = score - average + best match + second best + third best
```

The game calls the first figure "AVERAGE SCORE FOR THE LAST 4 WEEKS". With the same result every week the score
settles at four times that result, so a quarter of it is about the average. For all modes the next score is the sum of the
three next scores. So a quarter is rounded in each group, and not once in the sum.

**A score never falls below 1 again.** This follows from the rounding: a quarter of 1 is 0.25, which gives 0, so a score
of 1 loses nothing. 2 becomes 1. So who has once had a score stays in the pyramid for good, also without playing,
and ends at the bottom with 1. Our server has no rule against that.

### The week

- **The three best matches** of each group are in statistic 4, parts 2 to 4, 5 to 7 and 8 to 10. A match that is better
  than the lowest of the three takes its place (`0x2751d8`). Part 1 is the number of the week.
- **The number of the week** is made by `0x10e6e98` from the time of the PlayStation Network, in UTC. It is meant to be
  the ISO week. In some years it is not, the next time in 2030, and [`game_week.py`](../src/acb/game/game_week.py)
  does the same. If the stored number is another one, the game begins the week from 0 (`0x24b758`).
- **On Monday from 00:00 to 01:00** the game says that the grades are being updated, and sends no figures of the week
  (`0x24b6a8`, `0x2733bc`).
- What a match sends is in [services.md](services.md#hermesplayerstats-0x6c).

### The grades

The game never calculates a grade: none of its code that we found does. It asks for eight parts of each grade's statistic
(reader `0x25ce6c`) and shows them:

| Part | Meaning |
|---|---|
| 1 | place in the whole pyramid, 1 is the first |
| 2 | grade, 0 for none |
| 3 | place in the own grade |
| 4 | players in the own grade |
| 5 | players in the pyramid |
| 6 | current score |
| 7 | sessions played last week, a column of the grade boards |
| 8 | **no reader was found** |

The ten grades, from the texts of the game:

| 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 |
|---|---|---|---|---|---|---|---|---|---|
| Grand Master | Master | Seneschal | Advisor | Commander | Preceptor | Knight | Warrior | Cleric | Disciple |

- 0 is "No grade yet". An entry of the page is locked only if there is no grade and the next score is 0.
- In ranked matches the list of players shows the picture of the grade in place of the level.
- Send only 0 to 10: the small pictures of the page for all modes are not checked against more.
- The grade is not calculated before the week is over. During the week only the forecast moves.
- A grade counts for the four boards too: [The boards of the templar grades](leaderboards.md#the-boards-of-the-templar-grades).

## What players reported

**How many players each grade has is not in the game**, neither in the texts and menus nor in the settings that were
searched. The server uses the shares that two wikis of the time give, in percent of all players of a pyramid:

| Grade | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 |
|---|---|---|---|---|---|---|---|---|---|---|
| Share | 2 | 5 | 6 | 7 | 8 | 10 | 12 | 14 | 16 | 20 |
| With all better ones | 2 | 7 | 13 | 20 | 28 | 38 | 50 | 64 | 80 | 100 |

| Source | What it says |
|---|---|
| [Assassin's Creed Wiki](https://assassinscreedwiki.accesstheanimus.com/index.php?title=Templar_Scoring_System&oldid=506185), first version of 2011-02-04 | These shares, the same for each group and for all modes. Its account of the score is vague and names one best match in place of three |
| [A Japanese strategy wiki](https://w.atwiki.jp/acbh/pages/29.html) | The same shares, and the formula as it is in the program. The page could not be opened: only what a search engine shows of it was read |
| [Animus Network](https://animusnetwork.com/help/game-features), a server project of today | The same formula, Monday 00:00 UTC, but 4 and 9 percent for grades 2 and 5. It names no source. It lets players with a score of 0 leave the pyramid |
| [Ubisoft Japan](https://ubisoft.co.jp/acb/topics/topics_download_pop.html), gone since, from a search engine | The ranked matches of the last four weeks count, once a week, and the grade goes by the top percentage reached. No figures |
| [GAME Watch](https://game.watch.impress.co.jp/docs/news/421072.html), 2011-01-18 | The names of the grades, and an update each Sunday |
| [A press release](https://www.comicbookbin.com/gamenews391.html) that many sites printed | Ten slices, updated weekly from "the previous four weeks" |

- Whether the two wikis copied from each other is not known. No official text with shares was found.
- Sunday and Monday agree if the update was on Monday at 00:00 UTC, which is Sunday evening in America. That is inferred.

## Our own rules

Nothing was found for these, so they are ours. They are in
[`templar_grades.py`](../src/acb/game/templar_grades.py) and [`templar_weeks.py`](../src/acb/storage/templar_weeks.py):

- **In the pyramid is who has a score above 0** after the update.
- **The same score gives the same place** and the same grade. Places after a tie are left out, as in a race.
- **The grade goes by the share of players who are ahead.** So the best one is always Grand Master, also alone. With few
  players some grades stay empty: with fewer than five nobody is a Disciple, as that needs 80 percent ahead.
- **Part 8** is how many sessions of last week made the score better. This is a guess.
- **On the grade boards are only players with a grade.** Players of the same place are ordered there one below the other,
  the older player first, with a rank of their own.
- **The owner sets when the grades are made**, with `templar_update` in `acb.toml`. The default is Monday at 00:00 UTC.
- **A result counts for the week it belongs to** as long as the grades of that week are not made. With the default, one that
  arrives after midnight is too late. With a later time, such as `monday 00:30`, it still counts, and the players see
  their new grades later. The game sends no figures of the week in that hour, so this only matters for a result that was
  long on its way.
- **Missed weeks are made up for.** If the server was off, it does each week by itself at its next start, in order.
  So scores shrink as they would have.
- **Within a week a score never goes down**, also if an older result comes later.
- **Grades that a game sends are not believed.** No version sends any by itself.

**The clock of the server's PC must be right.** If it is ahead of the next update, even for a moment, the server makes the
grades too early, and for each week that it seems to be ahead it takes a quarter off every score. Results of those weeks
then count as late. Only a [backup](running.md#back-up) undoes that. Once the clock is right again, the log says so as
`grades.clock_was_ahead`.

## What is not known

- The shares that Ubisoft used, and how they were rounded.
- Whether only ranked matches count. Players say so, and that part of the program was not read. The server counts what
  the game sends.
- What a tie gave, and whether a pyramid needed a number of players.
- Whether somebody who stopped playing left the pyramid. By the game's formula the score stays at 1.
- What part 8 is for.
- Whether the grade had an effect on who was put together in ranked matches. The first wiki says so.
- How the original answered the grade boards for players without a grade.
- What the real game draws on a grade board that is empty, and under FRIENDS. The rest it drew, see above.
