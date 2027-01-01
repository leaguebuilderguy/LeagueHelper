"""Cross-game habit tracking over the recorded timeline (stdlib only).

Every habit is one yes/no check per recorded game. A game that lacks the needed
data gives None and is left out, never counted as clean. A habit is reported as
recurring only after MIN_GAMES judged games, so one bad game is not a habit.
The checks describe what happened; they do not claim why.
"""

import json
import sqlite3

if __package__:
    from . import review, timeline
else:
    import review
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
            'deaths': [], 'samples': [], 'seconds': 0.0, 'first': None}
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
        elif event['kind'] == 'heartbeat' and event['label'] == SAMPLE_LABEL:
            cs = _num(data.get('cs'))
            if cs is not None:
                game['samples'].append({'t': t, 'cs': cs, 'role': str(data.get('role') or '').upper()})
    game['samples'].sort(key=lambda item: item['t'])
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


def build_habits():
    """Report for the Review page. Newest game first in every 'recent' list."""
    try:
        con = timeline._read_connect()
    except (sqlite3.Error, OSError) as ex:
        return {'ok': False, 'status': 'db_error', 'error': str(ex), 'habits': [],
                'focus': None, 'watch': [], 'games': 0, 'skipped': 0, 'minGames': MIN_GAMES}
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
    return {'ok': True, 'status': 'ok', 'games': len(games), 'skipped': skipped,
            'minGames': MIN_GAMES, 'habits': habits,
            'focus': recurring[0]['key'] if recurring else None, 'watch': watch}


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
