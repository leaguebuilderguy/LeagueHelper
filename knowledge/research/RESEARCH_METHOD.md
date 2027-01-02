# Research method: one loop for three knowledge projects

Version 1, 2027-01-01. Used for (1) champion knowledge, (2) the 1v1 lane and jungle cheat sheet and
(3) drafting (parked by the owner). Steps for champion sheets are detailed in
[CHAMPION_TEMPLATE.md](CHAMPION_TEMPLATE.md), sources in [SOURCES.md](SOURCES.md).

Audience: hard carries who can reach Grandmaster with effort.

## Two layers

- **Base**: correct basics. The AI needs them so that it does not give wrong advice. Not shown as a tip.
- **Edge**: what an above-average player does not know. Only Edge lines may be shown as a tip.

## The loop

1. **Ask one question** a player has in a game: "When can Rengar beat Lee Sin before level 6?"
2. **Search wide.** One-trick guides, champion-main subreddits, opponents' guides, sheets, videos, open tools.
   Save the query, date and links.
3. **Split into single claims.** One claim, one condition, one link.
4. **Run the four gates** below. A claim that fails one does not become Edge.
5. **Attack it.** A second AI that has not seen our reasoning tries to prove it wrong: patch, exceptions,
   what the enemy does in return. Two AIs agreeing is not proof.
6. **Calculate or test** what can be: damage and health per level from game data, a practice-tool check.
7. **Write one line**: when, do what, why. Give it a label.
8. **Judge and play.** The owner marks it right, wrong or obvious. Games decide the rest. Fix the method when
   the same kind of mistake comes back.

## The four gates

| Gate | Passes when | Fails when |
|---|---|---|
| New | A plain AI, asked for 20 tips without sources, does not list it, and no basic guide does | Anyone above average knows it |
| True | It explains why it works, and an independent source, a calculation or a test agrees | "Trust me", or sources copied from each other |
| Current | The abilities and items in it are unchanged, or it was rechecked this patch | It needs a removed item or old numbers |
| Usable | It changes what you do, and the app or player can see the condition | It needs a hidden position or an enemy cooldown nobody saw |

New but not proven: keep it as **Test this**, never as a tip.

## Trusting a post or a one-trick

Score 0 to 2 each: specific (numbers, conditions), reason given, author shown to be strong, others confirm or
correct it, still current. Read closely from 6 of 10. The score decides what to read, not what is true. Upvotes do
not count. A low-vote comment that corrects a guide can be the best find.

## Labels

Fact (game data or wiki), Calculated, Seen in games, Expert says, Our idea, Test this. Win-rate sites are never
evidence. This includes written advice that is built on their numbers.

## What differs per project

| | Champion knowledge | 1v1 cheat sheet | Drafting (parked) |
|---|---|---|---|
| Unit | champion + role | A vs B + role, per level | five picks against five |
| Look first | one-tricks, main subreddits | both champions' one-tricks, videos | coaches, pro drafts, papers |
| Calculate | power at levels and items | damage and health, levels 1-3, 6, first item | damage mix, engage, range |
| Attack with | an opponent's main | the same matchup from the other side | separate methods that must explain a disagreement |
| Ends up in | champion packs | champion packs, extra matchup entries | its own module |

## Short and long runs

- **Daily check**: one question, at most five pages. Logs new claims; reports only a real find.
- **Champion session**: 20 to 40 pages for one champion and role, then the gates.
- **Long run**: hours or days, for many matchups or drafting. Our page reader allows about 100 pages an hour, so
  100 pages for each of 30 champion-roles is at least 30 hours of reading. Split it into batches that save their
  claims, so a stop loses nothing. Start one only after the method worked on Rengar, and when the owner says so.

## Known limits

- Our tools cannot open Reddit. Posts reach us as pasted text, or through an outside deep-research run.
- Videos cannot be watched, so spacing, timing and pathing cannot be read from the picture. Titles and links can be found by search. To use a video, a person gives the time and one line on what happened, or a transcript. One video counts as "Seen in games" and still needs a second source.
