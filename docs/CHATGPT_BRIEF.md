# Briefing for ChatGPT

Read this first in every new chat about LeagueHelper. It points to the details and does not repeat them. If your memory disagrees with the repository, the repository wins. Start your answer by naming the files you actually opened.

## What LeagueHelper is

A Windows coaching app for League of Legends, built for ranked Summoner's Rift and a strong solo queue carry. It should help the player make better decisions, not just show information. One good call beats ten average ones, and saying when to do nothing counts.

## Who does what

| Who | Job |
| --- | --- |
| The owner (Maged) | Decides direction, priorities, merges and releases. Tests in real games. |
| Gemini | Bulk research. |
| ChatGPT (you) | Designs the logic and algorithms, and challenges plans. |
| Claude | Checks claims against the code, builds and tests. |

Agreement between AIs is not proof. The owner is not a developer, so write in plain English and keep it short.

## Rules that do not change

- Reuse first: look for existing tools, data and guides before designing something new, and respect their licences and terms.
- Keep facts, calculations, predictions and unknowns apart. Link important claims. Say when information is missing.
- Ranked Summoner's Rift only. No ARAM or Swiftplay work.
- No reading game memory and no automating play.
- No screen reading beyond the exceptions in [DECISIONS.md](DECISIONS.md) (ADR-029 and ADR-032). An idea that would need more may be listed only when labelled **testing only**.
- Win-rate sites are data, never the authority. Tips a good player already knows are worthless.
- Write reports and designs only. Do not merge, release, create issues or start parked work.

## Parked

- Draft helper (champion select).
- The 1v1 matchup cheat sheet, until the owner has discussed it.

## Roadmap

A reworked roadmap is **proposed and not yet approved**. The owner can paste it to you. Do not treat it as decided. The main idea: more is built than proven, so real ranked games with each call marked come first.

## Where the details are

| For | Read |
| --- | --- |
| Engineering rules | [AGENTS.md](../AGENTS.md) |
| Permanent decisions | [DECISIONS.md](DECISIONS.md) |
| How the app works | [ARCHITECTURE.md](ARCHITECTURE.md) |
| Interfaces and data formats | [CONTRACTS.md](CONTRACTS.md) |
| Status, update log and test checklist | [NOTES_TEMPLATE.md](NOTES_TEMPLATE.md) |
| Champion knowledge | [CHAMPION_TEMPLATE.md](../knowledge/research/CHAMPION_TEMPLATE.md) and [SOURCES.md](../knowledge/research/SOURCES.md) |

Open pull requests may be newer than these files.
