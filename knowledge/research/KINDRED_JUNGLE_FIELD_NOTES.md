# Kindred jungle - research dossier

**Reviewed:** 2027-01-01, patch 26.24 guide and route data
**Runtime pack:** `knowledge/packs/kindred_jungle.json`, compiled from `knowledge/matchups/curated_role_exploits.json`
**Status:** Researched from secondary sources. Nothing here was checked in the client, so every pack entry stays unverified.

## Executive read

Kindred's plan is set by the marks. The mark count decides which enemy camp can be marked next, and the fourth mark gives the first large range increase. The useful coaching question is therefore "is this mark worth taking now", not "a camp is marked".

## Mark cycle

- First Wolf mark at 2:53. A mark lasts 180 seconds. The next comes 45 seconds after the target dies or the mark expires. Both teams see it. [wiki, mark page]
- Pool by marks held: 0 Scuttle; 1-3 Scuttle, Raptors, Gromp; 4-7 Krugs, Blue, Wolves, Red; 8+ Rift Herald, Dragon, Elder, Baron. [wiki, mark page; Skill Capped agrees]
- Wolf cannot mark a camp that is already dead, and the icon is removed 15 seconds after the target dies, even if Kindred did not see it. An icon that vanishes early means the enemy team just cleared that camp. [wiki; Skill Capped]
- Lamb's champion mark takes 8 seconds to apply. A champion taken this way cannot be marked again for 4 minutes. [wiki]

## Attack range as evidence

Base range is 500, and marks add 75 to 250. [wiki] The steps are +75 at 4 marks, then +25 for every 3 more, up to 25 marks. [Dignitas 2020; the wiki page read does not state the steps]

The Live Client API reports the player's own attack range, so AutoCoach now adds it to the STATS line for every champion. The pack uses it one way only: 575 or more suggests 4+ marks. A lower number proves nothing, because it is not confirmed in a real game that the API includes the mark bonus. Items may also add range.

## Ultimate

Lasts 4 seconds with a 535 radius. Champions, minions and monsters inside cannot drop below 10% health, and enemies are protected and healed too. [wiki] Casting it on a Dragon or Baron that is about to be smited therefore blocks the kill. This last step is our conclusion from the rule.

## Clear and early game

MetaBot, patch 26.24, 48,856 ranked games:

- Most common route: Red, Krugs, Raptors, Wolves, Blue, Gromp (23.2% of clears in its route table).
- Typical full clear 3:03; Master+ 2:58 (5,289 games).
- Master+ is in a fight before 4:00 in 72% of games. Descriptive, not a cause of wins.

A 2:58 clear ends just after the first mark appears at 2:53.

Dignitas (DIG Sheiden, 2025-09-29): the early marks matter most, invade when lanes can help and the 1v1 is winnable, and avoid spamming ganks without allied crowd control.

## Matchups

Skill Capped, patch 26.24, 45,031 games. Low win rates for Kindred: Cho'Gath 47.3%, Sion 48.2%, Kha'Zix 49.5%, Wukong 49.7%, Shaco 49.8%. A MobaFire guide (January 2025, author rank not stated) also lists Kha'Zix, Wukong and Shaco as the hardest. The pack names those three. The differences are small, so they support caution, not "never fight".

## Sources that disagree

- First item: Skill Capped prefers Trinity Force, then The Collector. The MobaFire guide starts with Kraken Slayer. Items are left out of the pack; `build_intent.txt` remains the place for the build.
- Average full clear: 3:03 (MetaBot) against 3:12 (Skill Capped).

## Recent changes (wiki patch history)

- 26.20: Wolf's Frenzy monster damage 150% to 165%; Mounting Dread can no longer target small monsters.
- 26.16: base magic resistance 30 to 33.
- 26.01: Mounting Dread monster damage cap 300 to 200.

## Left out of the prompt

The pack has 1,800 characters and entries past the limit are cut. Clear statistics, patch changes, items and Lamb's champion mark stay here so that every pack entry reaches the AI.

## In-client checklist

- [ ] STATS Range reads 575 after the fourth mark.
- [ ] Mark pools at 0, 1-3, 4-7 and 8+.
- [ ] A marked camp cleared by the enemy removes the icon about 15 seconds later.
- [ ] The ultimate stops a Smite kill on Dragon.

## Sources

- https://wiki.leagueoflegends.com/en-us/Template:Data_Kindred/I
- https://wiki.leagueoflegends.com/en-us/Kindred
- https://wiki.leagueoflegends.com/en-us/Kindred/Patch_history
- https://www.skill-capped.com/lol/guides/builds/kindred/jungle
- https://metabot.gg/en/league/champion/Kindred/jungle-path?role=JUNGLE
- https://dignitas.gg/articles/play-kindred-like-the-best-with-dig-sheiden
- https://dignitas.gg/articles/blogs/League-of-Legends/14678/chasing-prey-the-ultimate-kindred-champion-guide
- https://www.mobafire.com/league-of-legends/build/daiben-kindred-645450
