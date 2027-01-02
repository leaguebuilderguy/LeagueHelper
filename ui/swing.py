"""The play that swung the game: one AI review for each finished game.

The timeline decides which moments count. This module groups kills, objectives
and towers into moments, measures the item gold change around each one, and finds
won fights that led to nothing. The AI may only choose between those moments and
explain them, so it cannot invent a time or a play. Without an AI answer the
largest measured moment is shown with no explanation.
"""
import json
import re
import threading
import time

try:
    from . import ai, gemini, packs, timeline
except ImportError:  # running as a script from ui/
    import ai
    import gemini
    import packs
    import timeline

REVIEW_TYPE = 'swing_review'
MIN_GAME_SEC = 600
FIGHT_GAP = 30       # kills closer than this belong to the same fight
CONVERT_SEC = 75     # time to turn a won fight into a tower or a monster
MAX_MOMENTS = 5
MAX_MISSED = 3
# Rough gold values. They only decide which moments reach the AI, and in what order.
WEIGHTS = {'kill': 300, 'DragonKill': 500, 'HeraldKill': 400, 'HordeKill': 150,
           'BaronKill': 1500, 'TurretKilled': 500, 'InhibKilled': 900}
NAMES = {'DragonKill': 'Dragon', 'HeraldKill': 'Rift Herald', 'HordeKill': 'Void Grub',
         'BaronKill': 'Baron', 'TurretKilled': 'tower', 'InhibKilled': 'inhibitor'}

_running = set()
_running_lock = threading.Lock()


def _num(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value


def _obj(raw):
    try:
        value = json.loads(raw or '{}')
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def clock(seconds):
    seconds = max(0, int(seconds or 0))
    return '%d:%02d' % (seconds // 60, seconds % 60)


def load_game(game_id=None):
    """Timeline rows for one finished game, or None."""
    con = timeline._read_connect()
    try:
        if game_id is None:
            row = con.execute('SELECT * FROM games WHERE ended_at IS NOT NULL'
                              ' ORDER BY ended_at DESC, id DESC LIMIT 1').fetchone()
        else:
            row = con.execute('SELECT * FROM games WHERE id=? AND ended_at IS NOT NULL',
                              (game_id,)).fetchone()
        if not row:
            return None
        game = {'id': row['id'], 'session': row['session_id'], 'champ': row['champ'], 'mode': row['mode'],
                'events': [], 'samples': [], 'deaths': [], 'result': '', 'plan': '', 'role': '', 'length': 0}
        for event in con.execute('SELECT t_game, kind, label, json FROM events WHERE game_id=? ORDER BY id',
                                 (row['id'],)):
            data, t = _obj(event['json']), _num(event['t_game'])
            if t is None:
                continue
            game['length'] = max(game['length'], t)
            if event['kind'] == 'game_end':
                game['result'] = data.get('result') if data.get('result') in ('win', 'lose') else ''
            elif event['kind'] == 'death':
                game['deaths'].append({'t': t, 'gold': _num(data.get('gold'))})
            elif event['label'] == 'progress_sample':
                game['role'] = data.get('role') or game['role']
                if _num(data.get('itemGoldDiff')) is not None:
                    game['samples'].append((t, data['itemGoldDiff']))
            elif data.get('side') in ('mine', 'enemy'):
                name = data.get('eventName') or ('kill' if data.get('victim') else '')
                if name in WEIGHTS:
                    game['events'].append({'t': t, 'name': name, 'side': data['side'],
                                           'actor': data.get('actor') or '', 'target': data.get('target') or ''})
        plan = con.execute("SELECT text, meta_json FROM advice WHERE game_id=? AND kind='note' ORDER BY id", (row['id'],))
        for note in plan:
            if _obj(note['meta_json']).get('type') == 'game_plan':
                game['plan'] = note['text']
        game['events'].sort(key=lambda e: e['t'])
        return game
    finally:
        con.close()


def _gold_change(samples, start, end):
    """Item gold swing around a moment. None when the samples are not close enough."""
    before = [s for s in samples if start - 90 <= s[0] <= start]
    after = [s for s in samples if end <= s[0] <= end + 150]
    if not before or not after:
        return None
    # Players shop after the fight, so use the last sample in the window.
    return after[-1][1] - before[-1][1]


def _count(number, name):
    return '%d %s%s' % (number, name, '' if number == 1 else 's')


def _describe(events):
    parts = []
    for side, title in (('mine', 'your team'), ('enemy', 'enemy team')):
        mine = [e for e in events if e['side'] == side]
        if not mine:
            continue
        bits = []
        kills = [e for e in mine if e['name'] == 'kill']
        if kills:
            victims = ', '.join(e['target'] for e in kills if e['target'])
            bits.append(_count(len(kills), 'kill') + (' (%s)' % victims if victims else ''))
        for name in ('DragonKill', 'HordeKill', 'HeraldKill', 'BaronKill', 'TurretKilled', 'InhibKilled'):
            number = sum(1 for e in mine if e['name'] == name)
            if number:
                bits.append(_count(number, NAMES[name]))
        parts.append('%s: %s' % (title, ', '.join(bits)))
    return '; '.join(parts)


def find_moments(game):
    """(largest swings, won fights that led to nothing), both measured from events."""
    groups = []
    for event in game['events']:
        gap = FIGHT_GAP if event['name'] == 'kill' else CONVERT_SEC
        if groups and event['t'] - groups[-1][-1]['t'] <= gap:
            groups[-1].append(event)
        else:
            groups.append([event])
    moments, missed = [], []
    for group in groups:
        net = sum(WEIGHTS[e['name']] * (1 if e['side'] == 'mine' else -1) for e in group)
        start, end = group[0]['t'], group[-1]['t']
        gold = _gold_change(game['samples'], start, end)
        died = [d for d in game['deaths'] if start - 5 <= d['t'] <= end + 5]
        moments.append({'t': start, 'clock': clock(start), 'net': net, 'gold': gold,
                        'side': 'mine' if net > 0 else 'enemy', 'what': _describe(group), 'youDied': bool(died)})
        mine = [e for e in group if e['name'] == 'kill' and e['side'] == 'mine']
        lost = [e for e in group if e['name'] == 'kill' and e['side'] == 'enemy']
        gained = any(e['name'] != 'kill' and e['side'] == 'mine' for e in group)
        if len(mine) - len(lost) >= 2 and not gained:
            missed.append({'t': start, 'clock': clock(start), 'what': _describe(group), 'size': len(mine) - len(lost),
                           'note': 'No tower or monster was taken within %d seconds.' % CONVERT_SEC})
    moments = [m for m in moments if m['net']]
    moments.sort(key=lambda m: -(abs(m['net']) + abs(m['gold'] or 0) / 2))
    missed.sort(key=lambda m: (-m['size'], -m['t']))
    moments, missed = moments[:MAX_MOMENTS], missed[:MAX_MISSED]
    for index, moment in enumerate(moments):
        moment['id'] = 'S%d' % (index + 1)
    for index, moment in enumerate(missed):
        moment['id'] = 'M%d' % (index + 1)
    return moments, missed


def build_prompt(game, moments, missed):
    def line(m):
        text = '%s at %s - %s' % (m['id'], m['clock'], m['what'])
        if m.get('gold') is not None:
            text += '; team item gold changed by %+d around it' % m['gold']
        if m.get('youDied'):
            text += '; the player died in it'
        return text + ('. ' + m['note'] if m.get('note') else '')

    pack = ''
    try:
        chosen = packs.select_pack(game['champ'], game['role'] or None, require_role=bool(game['role']))
        pack = packs.pack_prompt(chosen) if chosen else ''
    except Exception:
        pack = ''
    gold = ', '.join('%s %+d' % (clock(t), diff) for t, diff in game['samples'][::3]) or 'not recorded'
    deaths = ', '.join(clock(d['t']) + (' holding %dg' % d['gold'] if d['gold'] is not None else '')
                       for d in game['deaths']) or 'none'
    return (
        'You review one finished ranked League of Legends game for a skilled solo-queue player who wants to '
        'carry and climb toward Masters. Find the one play that swung the game and the best chance they missed. '
        'Be specific to the champions. Skip generic advice such as "ward more" or "play safer".\n\n'
        'Use only the record below. You may explain with general game knowledge, but you do not know positions, '
        'waves, vision, cooldowns or what players intended. Say "likely" for anything the record does not show. '
        'Choose moments only by their id.\n\n'
        'PLAYER: %s %s\nRESULT: %s\nLENGTH: %s\nPLAYER DEATHS: %s\nTEAM ITEM GOLD LEAD OVER TIME: %s\n\n'
        'SWING MOMENTS:\n%s\n\nWON FIGHTS WITH NO REWARD:\n%s\n\nPLAN MADE AT THE START (a prediction):\n%s\n%s\n\n'
        'Answer with one JSON object and nothing else:\n'
        '{"swing":{"id":"S1","why":"why this decided the game, at most 35 words"},'
        '"missed":{"id":"M1","why":"what to take instead, at most 30 words"},'
        '"next":"one concrete thing to do in the next game when this situation returns, at most 25 words"}\n'
        'Use null for missed when no listed moment was a real chance.'
    ) % (game['champ'] or 'unknown', game['role'] or 'unknown role',
         {'win': 'win', 'lose': 'loss'}.get(game['result'], 'unknown'), clock(game['length']), deaths, gold,
         '\n'.join(line(m) for m in moments), '\n'.join(line(m) for m in missed) or 'none recorded',
         game['plan'] or 'none recorded', pack)


def parse_answer(text, moments, missed):
    """Validated AI answer, or None. An id that was not offered is rejected."""
    match = re.search(r'\{.*\}', text or '', re.S)
    answer = _obj(match.group(0)) if match else {}

    def pick(value, options):
        value = value if isinstance(value, dict) else {}
        why = value.get('why')
        found = next((m for m in options if m['id'] == value.get('id')), None)
        return dict(found, why=why.strip()[:400]) if found and isinstance(why, str) and why.strip() else None

    swing = pick(answer.get('swing'), moments)
    if not swing:
        return None
    following = answer.get('next')
    return {'swing': swing, 'missed': pick(answer.get('missed'), missed + moments),
            'next': following.strip()[:300] if isinstance(following, str) else ''}


def saved_review(game_id):
    con = timeline._read_connect()
    try:
        rows = con.execute("SELECT meta_json FROM advice WHERE game_id=? AND kind='note' ORDER BY id DESC",
                           (game_id,)).fetchall()
    finally:
        con.close()
    for row in rows:
        meta = _obj(row['meta_json'])
        if meta.get('type') == REVIEW_TYPE and isinstance(meta.get('review'), dict):
            return meta['review']
    return None


def get_review(game_id=None):
    """State for the Review page. It never makes an AI request."""
    game = load_game(game_id)
    if not game:
        return {'ok': True, 'status': 'no_game', 'review': None}
    result = {'ok': True, 'gameId': game['id'], 'champ': game['champ'], 'result': game['result'],
              'canAsk': False, 'review': None}
    with _running_lock:
        if game['id'] in _running:
            return dict(result, status='working')
    review = saved_review(game['id'])
    if review:
        return dict(result, status='ready', review=review)
    moments, missed = find_moments(game)
    if not moments:
        return dict(result, status='not_enough_data')
    return dict(result, status='basic', canAsk=bool(ai.active()),
                review={'swing': moments[0], 'missed': missed[0] if missed else None, 'next': ''})


def run_review(game_id, automatic=False):
    """Ask the AI once and save the answer with the game."""
    game = load_game(game_id)
    if not game:
        return {'ok': False, 'error': 'game_not_found', 'message': 'That finished game could not be found.'}
    if automatic and (game['length'] < MIN_GAME_SEC or str(game['mode'] or '').upper() not in ('', 'CLASSIC')):
        return {'ok': False, 'error': 'skipped', 'message': 'This game is too short or not ranked Summoner\'s Rift.'}
    if saved_review(game['id']):
        return get_review(game['id'])
    moments, missed = find_moments(game)
    if not moments:
        return {'ok': False, 'error': 'not_enough_data', 'message': 'Too little of this game was recorded.'}
    if not ai.active():
        return {'ok': False, 'error': 'no_key', 'message': 'Connect an AI in Setup to get this review.'}
    with _running_lock:
        if game['id'] in _running:
            return {'ok': True, 'gameId': game['id'], 'status': 'working', 'canAsk': False, 'review': None}
        _running.add(game['id'])
    request_id = 'swing-%d-%d' % (game['id'], int(time.time() * 1000))
    try:
        timeline.record_inference(request_id, status='started', session_id=game['session'])
        review = parse_answer(ai.generate(build_prompt(game, moments, missed), timeout=90), moments, missed)
        if not review:
            raise RuntimeError('The AI answer did not match the recorded game.')
        text = 'THE PLAY THAT SWUNG IT (%s): %s' % (review['swing']['clock'], review['swing']['why'])
        if review['missed']:
            text += '\nBEST CHANCE MISSED (%s): %s' % (review['missed']['clock'], review['missed']['why'])
        if review['next']:
            text += '\nNEXT GAME: ' + review['next']
        timeline.record_advice('note', text, t_game=game['length'], session_id=game['session'],
                               meta={'type': REVIEW_TYPE, 'review': review, 'model': ai.model_name()},
                               game_id=game['id'])
        timeline.record_inference(request_id, status='ok', session_id=game['session'])
    except Exception as ex:
        timeline.record_inference(request_id, status='failed', session_id=game['session'], reason=str(ex)[:200])
        return {'ok': False, 'error': 'review_failed', 'message': str(ex)[:300]}
    finally:
        with _running_lock:
            _running.discard(game['id'])
    return get_review(game['id'])


def review_in_background(game_id):
    def work():
        try:
            run_review(game_id, automatic=True)
        except Exception:
            pass
    thread = threading.Thread(target=work, name='swing-review', daemon=True)
    thread.start()
    return thread
