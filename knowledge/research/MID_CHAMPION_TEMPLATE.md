# Mid champion template

One short sheet per champion. It holds only what changes a decision, because the coach reads at most 1,800 characters. The general mid rules (waves, roams, resets) are in `knowledge/mid/ADVANCED_MID_LANE.md`; do not repeat them here.

## The sheet

| Slot | Question it answers | Limit | Pack field |
|---|---|---|---|
| Win plan | How does this champion win the game? | 1 line | Heuristics, `Win plan` |
| Lane call | What is the safe way to the first spike? | 1 | Decision_Rules |
| Swing play | Which play turns the game, and when is it on? | 1-2 | Decision_Rules |
| Do nothing | When is the tempting play wrong? | 1, may be part of a call | Decision_Rules |
| Key facts | Which ability facts change those calls? | 2 | Mechanics |
| Matchups | Which three groups of enemies change the lane? | 3, 12 words each | entries |
| Items | Which enemy threat changes the build? | 1 line | Heuristics, `Items` |
| Unknown | What can the app not see? | 1 line, same for all | Abstentions |

Every call needs a condition. Prefer conditions the app can see: level, items, gold, CS, health, attack range, kills, respawn and objective timers. Anything else ("their Flash is down", "the wave is pushed") is written as something the player saw.

## Workflow

1. **Pick.** The product owner names the champion and role.
2. **Find the specialist.** One or two one-tricks or high-elo mains with a written guide, sheet or reviewed games. Record the claimed rank as a claim, the date and the patch.
3. **Read for decisions.** Keep what the specialist repeats: what they wait for, what they refuse, where they go next. Skip what every mid laner knows.
4. **Check the facts.** Compare each ability fact with the League wiki and its patch history. If a guide and the wiki disagree, do not use the guide's number.
5. **Cut to the sheet.** Fill the slots above. If a line would fit any mid laner, delete it.
6. **Build and measure.** Add the record to `curated_role_exploits.json`, run `tools/build_matchup_packs.py`, restore unrelated packs, and confirm nothing is cut off.
7. **Owner review.** The product owner marks each line right, wrong or obvious.
8. **Play and correct.** After real games, fix the lines that were wrong, late or useless. Recheck after each patch that touches the champion.

Win-rate sites (Lolalytics, U.GG, OP.GG, MetaBot and similar) never decide a line.

## Evidence used on 2027-01-01

Ranks are the authors' own claims. Ability facts: League wiki page of each champion, read the same day, up to patch 26.24.

| Champion | Main source | Second source | Weak spot |
|---|---|---|---|
| Orianna | Trisend3, Challenger claim, updated 2026-12-11 | "Only Orianna" guide, 2026-01-25, no rank stated | Win plan and item line lean on the second guide |
| Azir | Shok, multi-season rank 1 claim, 26.24 | Divine Azir, 25.18 | None major |
| Akali | DoxaMid, former pro and Challenger claim, 26.10 | Daito, Challenger claim, 14.15 | Oldest sources; item line needs a recheck |
| Katarina | acee1/Kazuki guide, Challenger tag, 26.23 | PrincipeQ, 26.15, no rank stated | Main guide contradicts itself on experience |
| Kayle | DesperateNasus, multi-season Challenger claim, 2026-08-02 | Skill Capped mid page, 26.24; UJard sheet, marked out of date by its author | Specialist plays Kayle top below Masters |

## Still to check in real games

- Azir: does the pre-Dragon reset call arrive early enough to act on?
- Kayle: does the "leave mid" call appear at level 11 with Nashor's Tooth?
- Katarina: does the coach hold back from Dragon fights she should join late?
- Akali: are Gunblade and Rocketbelt still the right first items on the live patch?
- Orianna: does the coach name an allied diver who is actually alive?
