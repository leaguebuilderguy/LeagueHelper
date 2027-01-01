# Where champion knowledge comes from

Checked 2027-01-01. Read this before step 2 of the loop in CHAMPION_TEMPLATE.md.

Rule for every source: read it, write the idea in our own words, link the page. Do not copy text, do not
scrape, do not bundle someone's data. A licence is needed only for copying data; where none is stated,
assume it may not be copied.

## Use first

| Source | What it gives | Limits |
|---|---|---|
| onetricks.gg/guides and /champions/guides/<Champion> | Player-written guides next to the author's rank as the site shows it, with dates. Found here: Olaf (Master), Zyra (Master), AD Shaco (Master), Qiyana (Challenger), Rengar (Grandmaster), two Kindred (Challenger, Grandmaster), Kayn, Graves, Shyvana. | Some guides are builds only. The rest of the site is win-rate data: do not use it. Its terms page could not be read by our tools. |
| mobafire.com, the list for that champion AND role | The most complete written guides. Found here: Shok's Taliyah (several Rank 1 finishes claimed), Vambient's jungle guide (Challenger claim). | Ranks are self-described. Ignore the "CounterStats" block. |
| wiki.leagueoflegends.com | Ability facts and recent changes. | Facts only, no play advice. Check the page's licence before copying a table. |
| skill-capped.com build pages | Item reasons and clear tricks, current patch. | Ignore its win-rate lists. |

## Ideas only

| Source | Why not more |
|---|---|
| campnotes.lol | Good jungle guides by a Master player (240 LP). Nine champions; Shyvana is the only one in our pool. |
| jungler.gg | Current clear routes, no named author, basic tips. |
| matchupcoach.gg | Names no author. Its method page says its win rates come from Lolalytics, Emerald and above, patch 26.15, with none for jungle. Written matchup phases: ideas only. |
| QueryLoL (MIT code on GitHub) | Code read 2027-01-01 (commit a21395a). Its level plan uses fixed 1-5 scores per champion for early, mid and late, with no source: do not use them, nor its OP.GG data. Usable: the "one action per level" idea, and calculating health, armor and damage per level from Riot base stats. |
| mobatrainer.com | Matchup notes credited to unnamed Challenger one-tricks. |
| lolmatchups.gg | Promises Master+ tips, but the sheets we opened were empty. |
| Google Docs index of one-trick matchup sheets | Mostly 2021. Lane interactions may hold, items do not. |

## Not readable by our tools

- Champion-main subreddits (r/TaliyahMains, r/Kindredmains and others): wanted by the owner, blocked for our page
  reader. Use pasted threads or an outside deep-research run, then the gates in RESEARCH_METHOD.md.

## Do not use

- Lolalytics, OP.GG, U.GG, CounterStats and other win-rate sites, for any coaching line.
- Open datasets found so far. Hugging Face `avinot/LoL-Corpus-v5` has matchup text with no stated source or
  licence, and it reads as machine-written. We found no open, licensed dataset of expert tricks.
- agatasmurf.com and similar pages that sell accounts.

## Lessons

- An old guide can be wrong, not just thin. The December 2023 Olaf guide said invade and gank early; both
  current jungle guides say full clear, because his ganks are weak.
- Check onetricks.gg before calling a role "no specialist found".
- Opponents' guides and the same champion in another role are useful for facts and fights, not for clears.
