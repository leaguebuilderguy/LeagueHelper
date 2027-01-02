# Roadmap

What is coming and in what order. Status, the update log and the test checklist stay in [NOTES_TEMPLATE.md](NOTES_TEMPLATE.md). This file sets direction; the GitHub issues hold the work. To tick work off on a phone, use the [roadmap checklist](https://github.com/leaguebuilderguy/LeagueHelper/issues/67).

More of the app is built than proven, so real games with marked calls come before tuning.

**Who** says what a ticket needs: **Claude** can do it alone, **Approval** means research or design that the owner approves, **Owner** means playing, testing or deciding, **Waits** means another ticket comes first.

## Now

| Work | Ticket | Who | Depends on |
| --- | --- | --- | --- |
| Save every call and mark it after a game (built, not released) | [#44](https://github.com/leaguebuilderguy/LeagueHelper/issues/44) | Release it, then the owner checks one game | a release |
| Baseline of ranked games: measure only, no tuning | [#45](https://github.com/leaguebuilderguy/LeagueHelper/issues/45) | Owner: play | nothing; mark by hand until #44 is released |
| Design the replay check (a regression comparison, not proof of winning) | [#46](https://github.com/leaguebuilderguy/LeagueHelper/issues/46) | Approval | better with marks |
| Fix the cut-off Neeko jungle sheet | [#47](https://github.com/leaguebuilderguy/LeagueHelper/issues/47) | Claude | nothing |
| Design strategic calls (live changes wait for the baseline) | [#48](https://github.com/leaguebuilderguy/LeagueHelper/issues/48) | Approval | nothing |
| Champion sheets from the owner's research, following the queue | [#53](https://github.com/leaguebuilderguy/LeagueHelper/issues/53) | Owner brings research, Claude builds | research |

## Next, after the baseline

| Work | Ticket | Who | Depends on |
| --- | --- | --- | --- |
| Build the strategic calls | [#54](https://github.com/leaguebuilderguy/LeagueHelper/issues/54) | Waits | #48, #45 |
| Choose the one call that matters most | [#55](https://github.com/leaguebuilderguy/LeagueHelper/issues/55) | Waits, then Approval | #45, #46 |
| Fewer false and low-value calls | [#56](https://github.com/leaguebuilderguy/LeagueHelper/issues/56) | Waits, then Approval | #45, #46 |
| Calls that arrive in time | [#57](https://github.com/leaguebuilderguy/LeagueHelper/issues/57) | Waits, then Approval | #45, #46 |
| Alert limits tuned from marked games | [#58](https://github.com/leaguebuilderguy/LeagueHelper/issues/58) | Waits, then Approval | #45, #46 |
| Coaching stays steady and says so when the AI fails | [#59](https://github.com/leaguebuilderguy/LeagueHelper/issues/59) | Claude | nothing |
| Research enemy jungler prediction and the Riot key question | [#60](https://github.com/leaguebuilderguy/LeagueHelper/issues/60) | Approval | building waits for #45 |

## Later

| Work | Ticket | Who | Depends on |
| --- | --- | --- | --- |
| Items that fit this game: design | [#61](https://github.com/leaguebuilderguy/LeagueHelper/issues/61) | Approval | building waits for #45 |
| Training loop: design | [#62](https://github.com/leaguebuilderguy/LeagueHelper/issues/62) | Approval | #44, #45 |

## Parked until the owner says so

No tickets until the owner asks.

- 1v1 cheat sheet and damage numbers.
- Draft intelligence for solo, duo and team: report first, then build.
- Rank and session tracking.
- Other ideas: champion library, duo synergy, draft simulator, patch warnings, game preparation.

## Before friends get the app

| Work | Ticket | Who | Depends on |
| --- | --- | --- | --- |
| Remove the test-only enemy ultimate timer. The two approved screen readings (chat for spell timers, the player's own experience bar) stay. | [#63](https://github.com/leaguebuilderguy/LeagueHelper/issues/63) | Claude, on the owner's go | nothing |
| Decide on debug mode | [#64](https://github.com/leaguebuilderguy/LeagueHelper/issues/64) | Owner | nothing |
| Review privacy, licences and Riot's current policy, including direct calls such as FIGHT or WAIT | [#65](https://github.com/leaguebuilderguy/LeagueHelper/issues/65) | Claude, owner decides | nothing |
| Clean install, update with existing data, rest of the Windows checklist | [#66](https://github.com/leaguebuilderguy/LeagueHelper/issues/66) | Owner | #45, #63 |

Items that would need more screen reading are listed only when labelled **testing only**. Reading game memory and automating play are excluded.
