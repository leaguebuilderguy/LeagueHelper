"""Short notes for the first seconds of a game.

Notes come from three places: the player writes them, the champion sheets and the
matchup notes fill them in, and the player's own recorded games suggest them. Only
what fits this game is picked, grouped so that a glance tells them apart.
"""
import json
import os
import re
import uuid

FILE_NAME = 'game_notes.json'
SCOPES = ('general', 'role', 'champion', 'enemy', 'ally')
ROLES = ('TOP', 'JUNGLE', 'MIDDLE', 'BOTTOM', 'UTILITY')
TEXT_MAX, KEY_MAX, NOTES_MAX, HIDDEN_MAX = 160, 40, 300, 300
PER_GROUP = {'against': 3, 'champion': 2, 'team': 2, 'you': 2}
GROUPS = (('against', 'Against them'), ('champion', 'Your champion'), ('team', 'With your team'), ('you', 'For you'))
PLAYBOOK_LINE = re.compile(r'^-\s*\[([^\]]+)\]\s*(.+)$')

# What an ally brings, in words that tell you what to do with it. Our own rules of
# thumb, used only when neither a note nor a sheet says something about your team.
ALLY_TOOLS = (
    (('Malphite', 'Amumu', 'Orianna', 'Rumble', 'Kennen', 'Miss Fortune', 'Neeko', 'Jarvan IV', 'Galio', 'Sejuani', 'Wukong'),
     'their ultimate starts the fight. Hold your burst until it lands.'),
    (('Blitzcrank', 'Thresh', 'Nautilus', 'Pyke', 'Morgana', 'Leona', 'Rell', 'Ashe'),
     'one catch is a kill. Stand close enough to follow it.'),
    (('Lulu', 'Janna', 'Milio', 'Soraka', 'Renata Glasc', 'Yuumi', 'Karma'),
     'they keep one player alive. If you are ahead, fight beside them.'),
    (('Shen', 'Twisted Fate', 'Pantheon', 'Nocturne', 'Ryze', 'Taliyah'),
     'they can join a far fight from 6. Start it when they are ready.'),
)


def _plain(text):
    return re.sub(r'\s+', ' ', re.sub(r'[\x00-\x1f\x7f]', ' ', str(text or ''))).strip()


def _name(value):
    return re.sub(r'[^a-z0-9]', '', str(value or '').lower())


def sheet_text(text):
    """A sheet line such as '**HOLD** the wave - it invites them' as a plain sentence."""
    text = re.sub(r'\*\*([^*]+)\*\*', lambda m: m[1].capitalize(), _plain(text))
    text = re.sub(r'\s+[\u2014\u2013]\s+', ': ', text, count=1)
    return text[:1].upper() + text[1:]


def read(data_dir):
    store = {'notes': [], 'hidden': []}
    try:
        with open(os.path.join(str(data_dir), FILE_NAME), 'r', encoding='utf-8-sig') as handle:
            saved = json.load(handle)
    except (OSError, ValueError):
        return store
    if isinstance(saved, dict):
        for row in saved.get('notes') if isinstance(saved.get('notes'), list) else []:
            try:
                store['notes'].append({**_checked(row), 'id': str(row['id'])[:40]})
            except (KeyError, TypeError, ValueError):
                continue
        store['hidden'] = [str(h)[:TEXT_MAX] for h in saved.get('hidden') or []][:HIDDEN_MAX]
    return store


def _checked(row):
    if not isinstance(row, dict):
        raise ValueError('a note must be an object')
    scope, key, text = row.get('scope'), _plain(row.get('key')), _plain(row.get('text'))
    if scope not in SCOPES:
        raise ValueError('unknown kind of note')
    if not text or len(text) > TEXT_MAX:
        raise ValueError('a note needs 1 to %d characters' % TEXT_MAX)
    if scope == 'role':
        key = key.upper()
        if key not in ROLES:
            raise ValueError('choose a role')
    elif scope == 'general':
        key = ''
    elif not key or len(key) > KEY_MAX:
        raise ValueError('choose a champion')
    return {'scope': scope, 'key': key, 'text': text}


def change(store, payload):
    """The store after one change: add, remove, hide or show. ValueError when invalid."""
    if not isinstance(payload, dict) or len(payload) != 1:
        raise ValueError('send exactly one change')
    action, value = next(iter(payload.items()))
    notes, hidden = list(store['notes']), list(store['hidden'])
    if action == 'add':
        note = _checked(value)
        if len(notes) >= NOTES_MAX:
            raise ValueError('too many notes')
        if not any(all(n[k] == note[k] for k in note) for n in notes):
            notes.append({**note, 'id': uuid.uuid4().hex[:12]})
    elif action == 'remove':
        notes = [n for n in notes if n['id'] != value]
    elif action == 'hide':
        text = _plain(value)[:TEXT_MAX]
        if not text:
            raise ValueError('nothing to hide')
        hidden = ([h for h in hidden if h != text] + [text])[-HIDDEN_MAX:]
    elif action == 'show':
        hidden = [h for h in hidden if h != value]
    else:
        raise ValueError('unknown change')
    return {'notes': notes, 'hidden': hidden}


def playbook(path):
    """[(names, text)] from the matchup notes the AI also reads."""
    try:
        with open(path, 'r', encoding='utf-8') as handle:
            found = [PLAYBOOK_LINE.match(line.strip()) for line in handle]
    except OSError:
        return []
    return [([n.strip() for n in m[1].split(',')], m[2]) for m in found if m]


def opening(game, store, pack=None, tips=(), goal=None):
    """The notes for this game: [{key, title, notes: [{who, text, source}]}]."""
    me = next((p for p in game.get('myTeam') or [] if p.get('me')), None)
    if not me:
        return []
    allies = [p for p in game['myTeam'] if not p.get('me')]
    role = str(me.get('pos') or '').upper()
    # Your direct opponent first, then the jungler, who decides the early game.
    enemies = sorted(game.get('enemyTeam') or [], key=lambda p: (
        0 if str(p.get('pos') or '').upper() == role else 1 if str(p.get('pos') or '').upper() == 'JUNGLE' else 2))
    groups, seen = {key: [] for key, _ in GROUPS}, set(store['hidden'])

    def add(group, who, text, source):
        text = _plain(text)
        if text and text not in seen and len(groups[group]) < PER_GROUP[group]:
            seen.add(text)
            groups[group].append({'who': who, 'text': text, 'source': source})

    def own(scope, key):
        return [n['text'] for n in store['notes'] if n['scope'] == scope and _name(n['key']) == _name(key)]

    for text in own('general', ''):
        add('you', '', text, 'own')
    for text in own('role', role):
        add('you', '', text, 'own')
    if goal:
        add('you', '', goal, 'games')
    for text in own('champion', me.get('champ')):
        add('champion', '', text, 'own')
    for player in allies:
        for text in own('ally', player.get('champ')):
            add('team', player.get('champ'), text, 'own')
    for player in enemies:
        for text in own('enemy', player.get('champ')):
            add('against', player.get('champ'), text, 'own')

    counters = [c for c in (pack or {}).get('counters') or [] if isinstance(c, dict)]
    for player in enemies:
        for entry in counters:
            if _name(player.get('champ')) in [_name(n) for n in re.split(r',|/| and ', str(entry.get('name') or ''))]:
                add('against', player.get('champ'), sheet_text(entry.get('note')), 'sheet')
    used = {n['who'] for n in groups['against']}
    for player in enemies:
        for names, text in tips:
            if player.get('champ') in names and player.get('champ') not in used:
                used.add(player.get('champ'))
                add('against', player.get('champ'), text, 'sheet')
    for entry in (pack or {}).get('heuristics') or []:
        if isinstance(entry, dict):
            add('champion', '', sheet_text(entry.get('note')), 'sheet')
    for player in allies:
        for names, text in ALLY_TOOLS:
            if player.get('champ') in names:
                add('team', player.get('champ'), text[:1].upper() + text[1:], 'rule')
    return [{'key': key, 'title': title, 'notes': groups[key]} for key, title in GROUPS if groups[key]]


def suggestions(store, report):
    """Notes worth ticking, from habits measured in recorded games."""
    have = {n['text'] for n in store['notes']} | set(store['hidden'])
    found = []
    for habit in (report or {}).get('habits') or []:
        text = _plain(habit.get('goal'))
        if habit.get('recurring') and text and text not in have:
            found.append({'text': text, 'why': _plain(habit.get('evidence'))})
    pattern = (report or {}).get('pattern') or {}
    text = _plain(pattern.get('next'))
    if text and len(text) <= TEXT_MAX and text not in have:
        found.append({'text': text, 'why': _plain(pattern.get('evidence') or pattern.get('title'))})
    return found
