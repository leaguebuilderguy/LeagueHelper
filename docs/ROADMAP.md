# Roadmap

What is coming and in what order. Status, the update log and the test checklist stay in [NOTES_TEMPLATE.md](NOTES_TEMPLATE.md). Detailed work lives in GitHub Issues.

More of the app is built than proven, so real games with marked calls come before tuning.

## Now

| Work | Ticket |
| --- | --- |
| Save every call and mark it after a game (built alongside the baseline games) | [#44](https://github.com/leaguebuilderguy/LeagueHelper/issues/44) |
| Baseline of ranked games: measure only, no tuning | [#45](https://github.com/leaguebuilderguy/LeagueHelper/issues/45) |
| Design the replay check (a regression comparison, not proof of winning) | [#46](https://github.com/leaguebuilderguy/LeagueHelper/issues/46) |
| Fix the cut-off Neeko jungle sheet | [#47](https://github.com/leaguebuilderguy/LeagueHelper/issues/47) |
| Design strategic calls (live changes wait for the baseline) | [#48](https://github.com/leaguebuilderguy/LeagueHelper/issues/48) |
| Champion knowledge from the owner's research, following the queue | no ticket yet |

## Next, after the baseline

- Strategic calls: build what #48 designs.
- Call quality: which call wins, timing, false alarms, thresholds.
- Coaching stays steady and visibly says so when the AI fails.
- Enemy jungler prediction, including the question of a Riot key. Research first.

## Later

- Items that fit this game.
- Training loop: review, focus, practise, measure, adapt. Design first.

## Parked until the owner says so

- 1v1 cheat sheet and damage numbers.
- Draft intelligence for solo, duo and team: report first, then build.
- Rank and session tracking.
- Other ideas: champion library, duo synergy, draft simulator, patch warnings, game preparation.

## Before friends get the app

- Remove the test-only enemy ultimate timer. The two approved screen readings (chat for spell timers, the player's own experience bar) stay.
- Decide on debug mode.
- Review privacy, licences and Riot's current policy, including direct calls such as FIGHT or WAIT.
- Finish the Windows checklist, and test a clean install and an update with existing data.

Items that would need more screen reading are listed only when labelled **testing only**. Reading game memory and automating play are excluded.
