"""Cross-game habit tracking over the recorded timeline (stdlib only).

Every habit is one yes/no check per recorded game. A game that lacks the needed
data gives None and is left out, never counted as clean. A habit is reported as
recurring only after MIN_GAMES judged games, so one bad game is not a habit.
The checks describe what happened; they do not claim why.
"""

import json
import sqlite3

if __package__:
    from . import review, swing, timeline
else:
    import review
    import swing
    import timeline

MAX_GAMES = 20
MIN_GAMES = 3
MAX_WATCH = 2
MIN_RATE = 0.5
MIN_SECONDS = 600
LATE_START = 300
EARLY_END = 600
LANE_END = 840
GOLD_HELD = 1300
OBJECTIVE_WINDOW = 60
MAX_DEATHS = 5
CS_DROP = 1.5
LANE_ROLES = ('TOP', 'MIDDLE', 'BOTTOM')
MODES = ('', 'CLASSIC')
SAMPLE_LABEL = timeline.SAMPLE_LABEL
# Patterns: starting values, not calibrated ones.
AFTER_KILL = 30
DEATH_CHAIN = 150
DANGER_SPAN = 120
DANGER_GAMES = 5
MIN_CASES = 6
MIN_HITS = 3
PATTERN_ROWS = 6


def _num(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value


def _json(raw):
    try:
        value = json.loads(raw or '{}')
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _at(samples, t):
    """Latest CS sample at or before t, if it is recent enough to stand for t."""
    found = None
    for sample in samples:
        if sample['t'] <= t:
            found = sample
    return found if found and t - found['t'] <= 120 else None


def cs_rates(samples):
    """(CS/min before 14:00, CS/min after 14:00, role), or None."""
    at_lane_end = _at(samples, LANE_END)
    if not at_lane_end or at_lane_end['t'] < LANE_END - 120:
        return None
    last = samples[-1]
    minutes = (last['t'] - at_lane_end['t']) / 60.0
    if minutes < 5:
        return None
    return (at_lane_end['cs'] / (at_lane_end['t'] / 60.0),
            (last['cs'] - at_lane_end['cs']) / minutes, last['role'])


def _early_deaths(game):
    return sum(1 for d in game['deaths'] if d['t'] < EARLY_END) >= 2


def _gold_on_death(game):
    if not game['deaths']:
        return False
    known = [d['gold'] for d in game['deaths'] if d['gold'] is not None]
    return any(g >= GOLD_HELD for g in known) if known else None


def _objective_deaths(game):
    if not game['deaths']:
        return False
    known = [d for d in game['deaths'] if d['tracked']]
    if not known:
        return None
    return any(d['objectiveIn'] is not None and d['objectiveIn'] <= OBJECTIVE_WINDOW for d in known)


def _cs_drop(game):
    rates = cs_rates(game['samples'])
    if not rates or rates[2] not in LANE_ROLES:
        return None
    return rates[0] - rates[1] >= CS_DROP


def _many_deaths(game):
    return len(game['deaths']) > MAX_DEATHS


# Order is the tie-break: the habits that are easiest to act on come first.
HABITS = (
    ('gold_on_death', 'Dying with unspent gold', _gold_on_death,
     'you died holding %s gold or more' % format(GOLD_HELD, ','),
     'Recall before you carry %s gold into a fight.' % format(GOLD_HELD, ',')),
    ('objective_deaths', 'Dying just before objectives', _objective_deaths,
     'you died in the last minute before an objective spawned',
     'Stay alive in the last minute before each objective.'),
    ('early_deaths', 'Early deaths', _early_deaths,
     'you died twice or more before 10:00',
     'Die at most once before 10:00.'),
    ('cs_dropoff', 'CS drops after laning', _cs_drop,
     'your CS per minute fell by %s or more after 14:00' % CS_DROP,
     'Collect a side wave between fights after 14:00.'),
    ('many_deaths', 'High death count', _many_deaths,
     'you died more than %d times' % MAX_DEATHS,
     'Finish with %d deaths or fewer.' % MAX_DEATHS),
)
BY_KEY = {row[0]: row for row in HABITS}
STARTER = 'early_deaths'


def _load_game(con, row):
    game = {'id': row['id'], 'champ': row['champ'], 'endedAt': row['ended_at'],
            'deaths': [], 'samples': [], 'seconds': 0.0, 'first': None,
            'kills': [], 'taken': [], 'sides': False}
    for event in con.execute(
            'SELECT t_game, kind, label, json FROM events WHERE game_id=? ORDER BY id', (row['id'],)):
        t = _num(event['t_game'])
        if t is None or t < 0:
            continue
        game['seconds'] = max(game['seconds'], t)
        game['first'] = t if game['first'] is None else min(game['first'], t)
        data = _json(event['json'])
        if event['kind'] == 'death':
            game['deaths'].append({'t': t, 'gold': _num(data.get('gold')),
                                   'objectiveIn': _num(data.get('objectiveIn')),
                                   'tracked': 'objectiveIn' in data})
        elif 'side' in data and 'actor' in data:  # older recordings have no sides or names
            game['sides'] = True
            if 'victim' in data:
                game['kills'].append({'t': t, 'side': data['side'], 'actor': str(data['actor'] or '')})
            elif data['side'] == 'mine':
                game['taken'].append(t)
        elif event['kind'] == 'heartbeat' and event['label'] == SAMPLE_LABEL:
            cs = _num(data.get('cs'))
            if cs is not None:
                game['samples'].append({'t': t, 'cs': cs, 'role': str(data.get('role') or '').upper()})
    for name in ('samples', 'deaths', 'kills'):
        game[name].sort(key=lambda item: item['t'])
    return game


def load_games(con, limit=MAX_GAMES):
    """Recent ended Summoner's Rift games that were watched from start to end."""
    rows = con.execute(
        'SELECT * FROM games WHERE ended_at IS NOT NULL AND (map IS NULL OR map=11)'
        " AND UPPER(COALESCE(mode,'')) IN (%s) ORDER BY ended_at DESC, id DESC LIMIT ?"
        % ','.join('?' * len(MODES)), MODES + (limit * 2,)).fetchall()
    games = []
    skipped = 0
    for row in rows:
        game = _load_game(con, row)
        if game['seconds'] < MIN_SECONDS:
            continue
        if game['first'] > LATE_START:  # the app joined mid-game and missed the early part
            skipped += 1
            continue
        # A session closes up to five minutes after the game, so compare with the game clock.
        coverage = review.game_coverage(con, row['id'], game['seconds'], timeline)
        if not coverage or not coverage.get('adequate'):
            skipped += 1
            continue
        games.append(game)
        if len(games) >= limit:
            break
    return games, skipped


def evaluate(games):
    out = []
    for order, (key, title, check, what, goal) in enumerate(HABITS):
        verdicts = [(game, check(game)) for game in games]
        judged = [(game, hit) for game, hit in verdicts if hit is not None]
        hits = sum(1 for _game, hit in judged if hit)
        clean = 0
        for _game, hit in judged:
            if hit:
                break
            clean += 1
        rate = hits / len(judged) if judged else 0.0
        out.append({
            'key': key, 'title': title, 'goal': goal,
            'games': len(judged), 'hits': hits, 'cleanStreak': clean,
            'recurring': len(judged) >= MIN_GAMES and rate >= MIN_RATE and clean < MIN_GAMES,
            'enough': len(judged) >= MIN_GAMES,
            'evidence': 'In %d of your last %d recorded games %s.' % (hits, len(judged), what)
                        if judged else 'No recorded game has the data for this yet.',
            'recent': [{'champ': game['champ'], 'hit': hit} for game, hit in judged[:10]],
            '_rank': (-rate, order),
        })
    return out


def _after_kill(game):
    """Deaths shortly after a kill the player got: [(t, hit)], or None when unknown."""
    if not game['sides'] or not game['champ']:
        return None
    me = game['champ'].casefold()
    mine = [k['t'] for k in game['kills'] if k['actor'].casefold() == me]
    return [(d['t'], any(0 <= d['t'] - t <= AFTER_KILL for t in mine)) for d in game['deaths']]


def _death_chain(game):
    times = [d['t'] for d in game['deaths']]
    return [(t, i > 0 and t - times[i - 1] <= DEATH_CHAIN) for i, t in enumerate(times)]


def _no_payoff(game):
    """Fights won by two or more kills, and whether nothing was taken afterwards."""
    if not game['sides']:
        return None
    fights = []
    for kill in game['kills']:
        if fights and kill['t'] - fights[-1][-1]['t'] <= swing.FIGHT_GAP:
            fights[-1].append(kill)
        else:
            fights.append([kill])
    out = []
    for fight in fights:
        sides = [k['side'] for k in fight]
        if sides.count('mine') - sides.count('enemy') < 2:
            continue
        start, end = fight[0]['t'], fight[-1]['t'] + swing.CONVERT_SEC
        out.append((start, not any(start <= t <= end for t in game['taken'])))
    return out


# key, title, check, evidence, what to do, least share of cases that makes it worth saying
PATTERNS = (
    ('after_kill', 'You get the kill, then you die', _after_kill,
     '%%d of your last %%d deaths came within %d seconds of a kill you got.' % AFTER_KILL,
     'After a kill, walk out first. Then look for the next play.', 0.3),
    ('death_chain', 'One death quickly becomes two', _death_chain,
     '%%d of your last %%d deaths came within %s of the death before.' % swing.clock(DEATH_CHAIN),
     'After a death, take one safe camp or wave before the next fight.', 0.3),
    ('no_payoff', 'Your team wins the fight and takes nothing', _no_payoff,
     '%%d of your last %%d won fights gave no tower or monster within %d seconds.' % swing.CONVERT_SEC,
     'Ping the tower or monster while the last enemy is falling.', 0.5),
)


def _danger_window(games):
    """The two minutes in which the player died in the most games."""
    if len(games) < DANGER_GAMES:
        return None
    best = None
    for start in sorted({int(d['t'] // 60) * 60 for g in games for d in g['deaths']}):
        end = start + DANGER_SPAN
        reached = [g for g in games if g['seconds'] >= end]
        hits = sum(1 for g in reached if any(start <= d['t'] < end for d in g['deaths']))
        if len(reached) >= DANGER_GAMES and (not best or hits / len(reached) > best[0]):
            best = (hits / len(reached), start, hits, len(reached))
    if not best or best[0] < 0.6:
        return None
    share, start, hits, count = best
    span = (swing.clock(start), swing.clock(start + DANGER_SPAN))
    rows = [(g, [(d['t'], start <= d['t'] < start + DANGER_SPAN) for d in g['deaths']]) for g in games]
    return {'key': 'danger_window', 'title': '%s to %s is where you die' % span,
            'evidence': 'You died in those two minutes in %d of %d games.' % (hits, count),
            'next': 'Before %s, check who is missing before you walk anywhere.' % span[0],
            'hits': hits, 'cases': count, '_rows': rows, '_score': share / 0.6}


def find_pattern(games):
    """(the one pattern worth showing or None, why there is none).

    A pattern counts moments over several games, where a habit asks one yes/no
    question per game. Patterns seen in the newest game come first, so the page
    speaks about what was just played.
    """
    if len(games) < MIN_GAMES:
        return None, 'games'
    found = []
    for key, title, check, evidence, todo, least in PATTERNS:
        rows = [(game, cases) for game, cases in ((g, check(g)) for g in games) if cases is not None]
        cases = sum(len(c) for _g, c in rows)
        hits = sum(1 for _g, c in rows for _t, hit in c if hit)
        in_games = sum(1 for _g, c in rows if any(hit for _t, hit in c))
        if len(rows) < MIN_GAMES or cases < MIN_CASES or hits < MIN_HITS or in_games < 2 or hits / cases < least:
            continue
        found.append({'key': key, 'title': title, 'evidence': evidence % (hits, cases), 'next': todo,
                      'hits': hits, 'cases': cases, '_rows': rows, '_score': hits / cases / least})
    window = _danger_window(games)
    if window:
        found.append(window)
    if not found:
        return None, 'none'

    def last_hits(item):
        game, cases = item['_rows'][0]
        return sum(1 for _t, hit in cases if hit) if game is games[0] else None

    best = max(found, key=lambda item: (bool(last_hits(item)), item['_score']))
    best['lastGame'] = last_hits(best)
    best['games'] = [{'champ': game['champ'], 'seconds': int(game['seconds']),
                      'marks': [{'t': int(t), 'clock': swing.clock(t), 'hit': hit} for t, hit in cases]}
                     for game, cases in best['_rows'][:PATTERN_ROWS]]
    return {k: v for k, v in best.items() if not k.startswith('_')}, ''


def build_habits():
    """Report for the Review page. Newest game first in every 'recent' list."""
    try:
        con = timeline._read_connect()
    except (sqlite3.Error, OSError) as ex:
        return {'ok': False, 'status': 'db_error', 'error': str(ex), 'habits': [],
                'focus': None, 'watch': [], 'pattern': None, 'patternMissing': 'error', 'games': 0, 'skipped': 0, 'minGames': MIN_GAMES}
    try:
        games, skipped = load_games(con)
    finally:
        con.close()
    habits = evaluate(games)
    recurring = sorted((h for h in habits if h['recurring']), key=lambda h: h['_rank'])
    # Smaller things to keep in mind: further habits first, then anything that did
    # happen in enough judged games. Never the goal itself, and never more than two.
    occasional = sorted((h for h in habits if h['enough'] and h['hits'] and not h['recurring']),
                        key=lambda h: h['_rank'])
    watch = [h['key'] for h in recurring[1:] + occasional][:MAX_WATCH]
    for habit in habits:
        habit.pop('_rank')
    pattern, missing = find_pattern(games)
    return {'ok': True, 'status': 'ok', 'games': len(games), 'skipped': skipped,
            'minGames': MIN_GAMES, 'habits': habits,
            'focus': recurring[0]['key'] if recurring else None, 'watch': watch,
            'pattern': pattern, 'patternMissing': missing}


def choose_focus(report, learning):
    """Auto needs a proven habit. On also offers a starter goal. Off gives none."""
    if learning == 'off':
        return None
    key = report.get('focus')
    for habit in report.get('habits') or []:
        if key and habit['key'] == key:
            return {'key': key, 'title': habit['title'], 'goal': habit['goal'],
                    'evidence': habit['evidence'], 'source': 'history'}
    if learning == 'on':
        row = BY_KEY[STARTER]
        return {'key': STARTER, 'title': row[1], 'goal': row[4], 'source': 'starter',
                'evidence': 'Starter goal: no repeated habit has been measured yet.'}
    return None


def current_game(session_id):
    """Recorded deaths and CS samples of the open game."""
    con = timeline._read_connect()
    try:
        row = con.execute('SELECT * FROM games WHERE ended_at IS NULL AND session_id=?'
                          ' ORDER BY id DESC LIMIT 1', (session_id,)).fetchone()
        return _load_game(con, row) if row else None
    finally:
        con.close()


def progress(key, game, now, gold=None, dead=False, deaths=None):
    """(state, text) for the goal in the current game.

    States: good, watch (act now), missed.
    """
    recorded = game['deaths'] if game else []
    if key == 'early_deaths':
        early = sum(1 for d in recorded if d['t'] < EARLY_END)
        if early >= 2:
            return 'missed', '%d deaths before 10:00' % early
        if now >= EARLY_END:
            return 'good', 'Done: %d before 10:00' % early
        return ('watch' if early else 'good'), '%d so far' % early
    if key == 'gold_on_death':
        held = sum(1 for d in recorded if d['gold'] is not None and d['gold'] >= GOLD_HELD)
        if gold is not None and gold >= GOLD_HELD and not dead:
            return 'watch', 'You hold %s gold' % format(int(gold), ',')
        return ('missed', 'Happened %dx this game' % held) if held else ('good', 'On track')
    if key == 'objective_deaths':
        hits = sum(1 for d in recorded
                   if d['objectiveIn'] is not None and d['objectiveIn'] <= OBJECTIVE_WINDOW)
        return ('missed', 'Happened %dx this game' % hits) if hits else ('good', 'On track')
    if key == 'cs_dropoff':
        rates = cs_rates(game['samples']) if game else None
        if not rates:
            return 'good', 'Measured from 19:00'
        text = '%.1f CS/min now, %.1f before 14:00' % (rates[1], rates[0])
        return ('watch' if rates[0] - rates[1] >= CS_DROP else 'good'), text
    count = len(recorded) if deaths is None else int(deaths)
    if count > MAX_DEATHS:
        return 'missed', '%d deaths' % count
    return ('watch' if count == MAX_DEATHS else 'good'), '%d of %d deaths' % (count, MAX_DEATHS)
