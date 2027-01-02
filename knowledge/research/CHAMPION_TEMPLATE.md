# Champion template (mid and jungle)

One short sheet per champion and role. It holds only what changes a decision, because the coach reads at most 3,000 characters. General rules (waves, roams, resets, pathing) are in `knowledge/mid/` and `knowledge/jungle/`; do not repeat them here.

This is the champion version of [RESEARCH_METHOD.md](RESEARCH_METHOD.md), which also covers the 1v1 cheat sheet and drafting. Sources to use, and sources to avoid: [SOURCES.md](SOURCES.md).

## The sheet

| Slot | Mid | Jungle | Limit | Pack field |
|---|---|---|---|---|
| Win plan | How does this champion win the game? | Same | 1 line | Heuristics, `Win plan` |
| First call | Safe way to the first spike | First gank, or farm until when | 1 | Decision_Rules |
| Swing play | The play that turns the game, and when it is on | Same; also invade or objective entry | 1-2 | Decision_Rules |
| Do nothing | When is the tempting play wrong? | Same | 1 | Decision_Rules |
| Clear | - | Only if the champion clears differently | 0-1 line | Heuristics, `Clear` |
| Key facts | Ability facts that change those calls | Same | 2 | Mechanics |
| Matchups | Three groups of enemies that change the plan | Same | 3, 12 words each | entries |
| Items | Which enemy threat changes the build? | Same | 1 line | Heuristics, `Items` |
| Unknown | What the app cannot see | Same, plus camps and plants | 1 line | Abstentions |

Every call needs a condition. Prefer conditions the app can see: level, items, gold, CS, attack range, kills, respawn and objective timers. Anything else ("their Flash is down", "the wave is pushed") is written as something the player saw.

## The loop

1. **Pick.** Run `python tools/champion_queue.py`. It ranks the owner's pool (`knowledge/matchups/champion_pool.json`) and gives the reason and the next step. After a patch, add `--changed "Ekko,Darius"`.
2. **Find the specialist.** List the written guides for that champion and role. Take the best one-trick or high-elo main first: a stated rank, the right role, updated this season, and reasons instead of only item lists. Take a second source that is independent. Ranks are claims.
3. **Read for decisions.** What do they wait for, what do they refuse, where do they go next? Opponents' guides count too: an Ekko main explains best when Sylas beats him.
4. **Check the facts** against the League wiki. If a guide and the wiki disagree, drop the number. If two guides disagree, say so in the gap.
5. **Cut to the sheet.** If a line would fit any champion in that role, delete it.
6. **Build and measure.** Add the record to `curated_role_exploits.json`, run `tools/build_matchup_packs.py`, restore unrelated packs, then run the queue again: "cut off" and "thin" must be gone.
7. **Rate the evidence** in the record: `"evidence": {"level": "strong|medium|weak", "gap": "one sentence"}`.
8. **Owner review.** The owner marks each line right, wrong or obvious. Then set `"ownerReviewed": "YYYY-MM-DD"`.
9. **Play and correct.** Fix lines that were wrong, late or useless in real games.

Evidence levels:

- **strong**: a Challenger-level claim in this role, this season, plus a second source that agrees.
- **medium**: one good specialist, or an older or incomplete guide.
- **weak**: no specialist for this role, or the guide is more than a season old.

Win-rate sites (Lolalytics, U.GG, OP.GG, MetaBot and similar) never decide a line. This includes "counter" numbers embedded in guide pages and "hardest matchup" lists without a reason. Pages that state no author, and sites that sell accounts, are not specialists.

## How the queue decides

Each problem has points; the total is multiplied by the owner's priority (1 = favourite, x1.5; 2 = x1; 3 = x0.5). The order of the problems matters, the exact points do not: missing, cut off, thin, changed by a patch, weak evidence, stale (60 days), evidence not rated, medium evidence, not reviewed by the owner.

## Still to check in real games

- Rengar: does the coach say "stack first" before a fight, and does the plant idea help? That idea is ours, no guide states it.
- Shaco: can a first-time player follow the clone dive line in time?
- AP Ezreal: does the coach treat the player as AP from the first items?
- Azir: does the pre-Dragon reset call arrive early enough to act on?
- Kayle: does the "leave mid" call appear at level 11 with Nashor's Tooth?
- Volibear and Renekton mid: both are adapted from top guides. Which lines are wrong in mid?
