"""Optional timers for enemy summoner spells: settings, cooldowns and chat pings.

Everything here is plain logic without a window, so the server, the timer window
(tools/spell_timer.py) and the tests share it. Enemy ultimates are a test-only
option with its own switch: Riot forbids timing them, by hand too. See ADR-029.
"""
import difflib
import json
import os
import re
import time

SETTINGS_FILE = 'spell_timer.json'
DISPLAYS = ('left', 'back')
SIZES = ('small', 'medium', 'large')
DEFAULTS = {
    'enabled': False,
    'chat': True,         # does nothing until a chat area has been chosen
    'ultimates': False,   # test only: Riot prohibits timing enemy ultimates
    'ask': True,          # ask when a ping was not fully recognised
    'display': 'left',    # time left, or the game time at which the spell is back
    'size': 'medium',
    'locked': False,
    'x': None, 'y': None,
    'chatArea': None,     # [left, top, right, bottom] in screen pixels
}
COORDINATE_MAX = 65536
LATE_SECONDS = (5, 10)    # the two corrections offered for a late click
CHAT_MIN_WIDTH, CHAT_MIN_HEIGHT = 120, 50

# Seconds on Summoner's Rift, checked 2027-01-01 against wiki.leagueoflegends.com.
# The window replaces them with Riot's own values for the current patch.
BASE_COOLDOWNS = {
    'SummonerFlash': 300, 'SummonerTeleport': 300, 'SummonerHeal': 240, 'SummonerHaste': 240,
    'SummonerBoost': 240, 'SummonerExhaust': 240, 'SummonerBarrier': 180, 'SummonerDot': 180,
}
SPELL_NAMES = {
    'SummonerFlash': 'Flash', 'SummonerTeleport': 'Teleport', 'SummonerHeal': 'Heal',
    'SummonerHaste': 'Ghost', 'SummonerBoost': 'Cleanse', 'SummonerExhaust': 'Exhaust',
    'SummonerBarrier': 'Barrier', 'SummonerDot': 'Ignite', 'SummonerSmite': 'Smite',
}
ULTIMATE = 'Ultimate'     # the spell id used for every champion's R
ULTIMATE_MIN_COOLDOWN = 10   # form swaps and charges have no usable value
# Teleport becomes Unleashed Teleport at 10:00 and then depends on level. Top
# laners get 30 s less for their finished role quest, which cannot be seen, so
# the earlier time is used for them: better ready too soon than too late.
UNLEASHED_AT = 600
UNLEASHED_LEVEL_1, UNLEASHED_LEVEL_18, TOP_QUEST_REDUCTION = 330, 240, 30

COSMIC_INSIGHT_HASTE = 18
EXTRA_HASTE_STEP, EXTRA_HASTE_MAX = 5, 50   # added by hand on an enemy's portrait
INSPIRATION_TREE = 8300
# Used only until the item list has been downloaded.
BOOTS_HASTE = {3158: 10, 3171: 10}
ITEM_HASTE_RE = re.compile(r'(\d{1,3})\s+Summoner Spell Haste', re.IGNORECASE)
STATS_RE = re.compile(r'<stats>(.*?)</stats>', re.DOTALL | re.IGNORECASE)
ABILITY_HASTE_RE = re.compile(r'(\d{1,3})\s+Ability Haste', re.IGNORECASE)
ULTIMATE_HASTE_RE = re.compile(r'(\d{1,3})\s+Ultimate (?:Ability )?Haste', re.IGNORECASE)
ROLE_ORDER = {'TOP': 0, 'JUNGLE': 1, 'MIDDLE': 2, 'BOTTOM': 3, 'UTILITY': 4}


# ── settings ────────────────────────────────────────────────────────────────

def _whole(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _valid(key, value):
    if key in ('enabled', 'chat', 'ultimates', 'ask', 'locked'):
        return isinstance(value, bool)
    if key == 'display':
        return value in DISPLAYS
    if key == 'size':
        return value in SIZES
    if key in ('x', 'y'):
        return value is None or (_whole(value) and abs(value) <= COORDINATE_MAX)
    return value is None or (
        isinstance(value, list) and len(value) == 4
        and all(_whole(v) and abs(v) <= COORDINATE_MAX for v in value)
        and value[2] - value[0] >= CHAT_MIN_WIDTH and value[3] - value[1] >= CHAT_MIN_HEIGHT)


def read_settings(data_dir):
    """Saved settings. Anything missing or damaged falls back to its default."""
    settings = dict(DEFAULTS)
    try:
        with open(os.path.join(str(data_dir), SETTINGS_FILE), 'r', encoding='utf-8-sig') as handle:
            saved = json.load(handle)
    except (OSError, ValueError):
        return settings
    if isinstance(saved, dict):
        settings.update({k: saved[k] for k in DEFAULTS if k in saved and _valid(k, saved[k])})
    return settings


def merge_settings(current, changes):
    """Current settings with the changes applied, or ValueError."""
    if not isinstance(changes, dict):
        raise ValueError('settings must be an object')
    for key, value in changes.items():
        if key not in DEFAULTS:
            raise ValueError('unknown setting: %s' % str(key)[:40])
        if not _valid(key, value):
            raise ValueError('%s has an invalid value' % key)
    return {**current, **changes}


# ── cooldowns ───────────────────────────────────────────────────────────────

def spell_id(raw):
    """Data Dragon id from the Live Client's raw spell name, or None."""
    text = str(raw or '').lower()
    for spell in SPELL_NAMES:
        if spell[len('Summoner'):].lower() in text:
            return spell
    return None


def item_haste(catalog):
    """{item id: summoner spell haste} read from the current patch's item texts."""
    found = {}
    for key, item in ((catalog or {}).get('data') or {}).items():
        match = ITEM_HASTE_RE.search(re.sub(r'<[^>]+>', ' ', str(item.get('description') or ''))) \
            if isinstance(item, dict) else None
        if match and str(key).isdigit():
            found[int(key)] = int(match[1])
    return found or dict(BOOTS_HASTE)


def spell_name(spell):
    return ULTIMATE if spell == ULTIMATE else SPELL_NAMES[spell]


def ultimate_item_haste(catalog):
    """{item id: haste on ultimates} read from the current patch's item texts.

    Ability haste counts only from the stats list, because haste in the running
    text usually has a condition that cannot be seen.
    """
    found = {}
    for key, item in ((catalog or {}).get('data') or {}).items():
        text = str(item.get('description') or '') if isinstance(item, dict) else ''
        stats = STATS_RE.search(text)
        plain = [re.sub(r'<[^>]+>', ' ', part) for part in (stats[1] if stats else '', text)]
        matches = (ABILITY_HASTE_RE.search(plain[0]), ULTIMATE_HASTE_RE.search(plain[1]))
        haste = sum(int(match[1]) for match in matches if match)
        if haste and str(key).isdigit():
            found[int(key)] = haste
    return found


def parse_ultimate(champion):
    """(cooldown per rank, icon name) from Riot's champion file, or None when it cannot be timed."""
    try:
        spell = champion['spells'][3]
        cooldowns = [float(value) for value in spell['cooldown']]
        icon = str(spell['image']['full']).rsplit('.', 1)[0]
    except (KeyError, IndexError, TypeError, ValueError):
        return None
    return (cooldowns, icon) if cooldowns and min(cooldowns) >= ULTIMATE_MIN_COOLDOWN else None


def ultimate_rank(level, ranks=3):
    """The rank a player normally has at this level. 0 means not learned yet."""
    rank = sum((level or 1) >= needed for needed in (6, 11, 16))
    return rank + 1 if ranks == 4 else min(rank, ranks)


def ultimate_cooldown(cooldowns, level, haste=0):
    rank = ultimate_rank(level, len(cooldowns or []))
    return int(round(cooldowns[rank - 1] * 100 / (100 + max(0, haste)))) if cooldowns and rank else None


def with_ultimates(enemies, ultimates):
    """The enemy rows plus their ultimate. ultimates: {champion key: (cooldowns, icon name)}."""
    return [{**enemy, 'ultimate': ultimates[enemy['key']],
             'spells': enemy['spells'] + [{'id': ULTIMATE, 'name': ULTIMATE}]}
            if ultimates.get(enemy['key']) else enemy for enemy in enemies]


def may_have_cosmic(tree_ids):
    """Cosmic Insight needs the Inspiration tree. Unknown trees count as possible."""
    known = [t for t in tree_ids or [] if t]
    return len(known) < 2 or INSPIRATION_TREE in known


def cooldown(spell, game_time, level=None, role='', boots=0, cosmic=False, bases=None):
    """Seconds until the spell is back when it is used at game_time."""
    base = (bases or {}).get(spell) or BASE_COOLDOWNS.get(spell)
    if not base:
        return None
    if spell == 'SummonerTeleport' and game_time is not None and game_time >= UNLEASHED_AT:
        step = (min(18, max(1, level or 1)) - 1) / 17
        base = UNLEASHED_LEVEL_1 - step * (UNLEASHED_LEVEL_1 - UNLEASHED_LEVEL_18)
        if str(role).upper() == 'TOP':
            base -= TOP_QUEST_REDUCTION
    haste = max(0, boots) + (COSMIC_INSIGHT_HASTE if cosmic else 0)
    return int(round(base * 100 / (100 + haste)))


def enemies_from_game(game):
    """The enemy rows of GET /api/game, top lane first."""
    rows = []
    for player in (game or {}).get('enemyTeam') or []:
        names = player.get('spells') or []
        spells = []
        for index, spell in enumerate(player.get('spellIds') or []):
            if spell in BASE_COOLDOWNS:
                spells.append({'id': spell, 'name': names[index] if index < len(names) else SPELL_NAMES[spell]})
        if player.get('champ') and spells:
            rows.append({'key': player.get('key') or player['champ'], 'champ': player['champ'],
                         'role': player.get('pos') or '', 'level': player.get('level'),
                         'boots': player.get('spellHaste') or 0,
                         'ultimateHaste': player.get('ultimateHaste') or 0,
                         'cosmicPossible': may_have_cosmic(player.get('treeIds')), 'spells': spells})
    return sorted(rows, key=lambda row: ROLE_ORDER.get(str(row['role']).upper(), 9))


def clock(seconds):
    seconds = max(0, int(seconds))
    return '%d:%02d' % (seconds // 60, seconds % 60)


class Timers:
    """Running timers in game time, so a pause or reconnect does not move them."""

    def __init__(self):
        self.ends = {}       # (champion key, spell id) -> game time it is back
        self.cosmic = set()  # champion keys ticked by the player
        self.extra = {}      # champion key -> haste added by hand
        self.bases = {}

    def clear(self):
        self.ends.clear()
        self.cosmic.clear()
        self.extra.clear()

    def start(self, enemy, spell, now, used_at=None, remaining=None):
        """Start one timer. Returns False when it is running or cannot be timed."""
        key = (enemy['key'], spell)
        if self.left(key, now) > 0:
            return False
        used_at = now if used_at is None else used_at
        if spell == ULTIMATE:
            seconds = remaining or ultimate_cooldown(enemy['ultimate'][0], enemy.get('level'), enemy.get('ultimateHaste') or 0)
        else:
            seconds = remaining or cooldown(spell, used_at, enemy.get('level'), enemy.get('role'),
                                            self.haste(enemy), enemy['key'] in self.cosmic, self.bases)
        if not seconds or used_at + seconds <= now:
            return False
        self.ends[key] = used_at + seconds
        return True

    def earlier(self, key, seconds, now):
        """The spell was used this much before the click."""
        if self.left(key, now) > 0:
            self.ends[key] = max(now, self.ends[key] - seconds)

    def drop_ultimates(self):
        self.ends = {key: end for key, end in self.ends.items() if key[1] != ULTIMATE}

    def reset(self, key):
        self.ends.pop(key, None)

    def left(self, key, now):
        return max(0.0, self.ends.get(key, 0.0) - now)

    def haste(self, enemy):
        """Summoner spell haste from boots plus what the player added."""
        return (enemy.get('boots') or 0) + self.extra.get(enemy['key'], 0)

    def _correct(self, enemy, now, change):
        """Make a change to haste and correct timers that are already running."""
        def full(spell):
            return cooldown(spell, now, enemy.get('level'), enemy.get('role'), self.haste(enemy),
                            enemy['key'] in self.cosmic, self.bases)

        # Haste from items and the rune is for summoner spells only, not for ultimates.
        running = {s['id']: full(s['id']) for s in enemy['spells']
                   if s['id'] != ULTIMATE and self.left((enemy['key'], s['id']), now) > 0}
        change()
        for spell, before in running.items():
            if before:
                self.ends[(enemy['key'], spell)] += full(spell) - before

    def toggle_cosmic(self, enemy, now):
        """Tick or untick Cosmic Insight."""
        self._correct(enemy, now, lambda: self.cosmic.symmetric_difference_update({enemy['key']}))

    def add_haste(self, enemy, step, now):
        """Add haste by hand in steps, from 0 to EXTRA_HASTE_MAX."""
        value = min(EXTRA_HASTE_MAX, max(0, self.extra.get(enemy['key'], 0) + step))
        self._correct(enemy, now, lambda: self.extra.update({enemy['key']: value}))


# ── chat pings ──────────────────────────────────────────────────────────────

STAMP_RE = re.compile(r'^\s*[\[(]?\s*(\d{1,3})\s*[:.;]\s*([0-5]\d)(?!\d)\s*[\])]?\s*')
SENDER_RE = re.compile(r'^.{1,60}?\)\s*[:;.]?\s+(?P<body>.+)$')
PLAIN_SENDER_RE = re.compile(r'^[^:]{1,60}:\s+(?P<body>.+)$')
REMAINING_RE = re.compile(r'(?:\b(?P<m>\d{1,2}):(?P<s>[0-5]\d)\b|\b(?P<sec>\d{1,3})\s*s(?:ec)?\b)', re.IGNORECASE)
ULTIMATE_RE = re.compile(r"(?<![\w'])(?:R|ult|ulti|ultimate)(?![\w'])")
# "Pantheon Flash ready" is the opposite of a use, and a question is not a ping.
NOT_A_USE_RE = re.compile(r"\b(?:ready|up|available|soon|no|not|has|have|had|doesnt|doesn't|alive|missing)\b|\?",
                          re.IGNORECASE)
FILLER = ('used', 'unleashed')
LOOKALIKES = str.maketrans('05i1|', 'oslll')   # letters that text recognition mixes up
CERTAIN, LIKELY, WEAK = 0.9, 0.7, 0.5
STAMP_MAX_AGE = 15.0   # older lines are scrolled-back chat
FORGET_AFTER = 90.0


def _letters(text):
    return re.sub(r'[\W_]', '', text.lower().translate(LOOKALIKES))


def _similar(a, b):
    a, b = _letters(a), _letters(b)
    return difflib.SequenceMatcher(None, a, b).ratio() if a and b else 0.0


def _champion_match(words, champ):
    """(score, words used) for the best run of words that looks like the name."""
    size = len(champ.split())
    return max(((_similar(''.join(words[:n]), champ), n) for n in {size, 1, 2} if n < len(words)),
               default=(0.0, 0))


def _read_ultimate(body, word, remaining):
    """"Kayle used R - Divine Judgment": (sure, champion words) or None.

    Other wording is only certain with a time, as in "Kayle ult 45s".
    """
    words = re.findall(r"[\w'.&|]+", body[:word.start()])
    used = bool(words) and words[-1].lower() == 'used'
    return used or remaining is not None, ''.join(w for w in words if w.lower() not in FILLER)


def read_ping(line, enemies):
    """Understand one chat line.

    Returns None, or a dict with stamp (game seconds or None), remaining, text,
    sure, and options: one (enemy, spell id) when sure, else the best two.
    """
    stamp = STAMP_RE.match(line)
    text = line[stamp.end():] if stamp else line
    match = SENDER_RE.match(text) or PLAIN_SENDER_RE.match(text)
    if not match:
        return None
    body = match['body'].strip()
    ultimates = [(enemy, ULTIMATE) for enemy in enemies if enemy.get('ultimate')]
    if NOT_A_USE_RE.search(body) or ULTIMATE_RE.search(body) and not ultimates:
        return None
    seconds = REMAINING_RE.search(body)
    remaining = None
    if seconds:
        remaining = int(seconds['sec']) if seconds['sec'] else int(seconds['m']) * 60 + int(seconds['s'])
        body = (body[:seconds.start()] + body[seconds.end():]).strip()
    result = {'stamp': int(stamp[1]) * 60 + int(stamp[2]) if stamp else None,
              'remaining': remaining if remaining and remaining <= 420 else None, 'text': body}
    word = ULTIMATE_RE.search(body)
    if word:
        sure, champ = _read_ultimate(body, word, result['remaining'])
        ranked = sorted(ultimates, key=lambda option: -_similar(champ, option[0]['champ']))
        score = _similar(champ, ranked[0][0]['champ'])
        if score < LIKELY:
            return None
        sure = sure and score >= CERTAIN
        return {**result, 'sure': sure, 'options': ranked[:1 if sure else 2]}
    words = [w for w in re.findall(r"[\w'.&|]+", body) if _letters(w) and w.lower() not in FILLER]
    if not 2 <= len(words) <= 4:
        return None

    scored = []
    for enemy in enemies:
        champ_score, used = _champion_match(words, enemy['champ'])
        rest = words[used:]
        for spell in enemy['spells']:
            if spell['id'] == ULTIMATE:
                continue
            names = {SPELL_NAMES[spell['id']], str(spell['name']).split()[-1]}
            spell_score = max((_similar(word, name) for word in rest for name in names), default=0.0)
            scored.append((champ_score + spell_score, champ_score, spell_score, len(rest), enemy, spell['id']))
    if not scored:
        return None
    scored.sort(key=lambda row: -row[0])
    total, champ_score, spell_score, rest, enemy, spell = scored[0]
    if max(champ_score, spell_score) < LIKELY or min(champ_score, spell_score) < WEAK:
        return None
    sure = champ_score >= CERTAIN and spell_score >= CERTAIN and rest == 1
    if not sure and rest > 1 and min(champ_score, spell_score) < LIKELY:
        return None   # an ordinary sentence that happens to hold a similar word
    return {**result, 'sure': sure,
            'options': [(row[4], row[5]) for row in scored[:1 if sure else 2]]}


class ChatReader:
    """Turns repeated readings of the chat box into single, new pings."""

    def __init__(self, now=time.monotonic):
        self._now = now
        self.restart()

    def restart(self):
        """New match or new chat area: what is on screen already is old."""
        self._seen = {}
        self._first = True

    def read(self, lines, enemies, game_time):
        now = self._now()
        self._seen = {key: last for key, last in self._seen.items() if now - last <= FORGET_AFTER}
        pings = []
        for line in lines:
            ping = read_ping(line, enemies)
            if ping is None:
                continue
            enemy, spell = ping['options'][0]
            key = (enemy['key'], spell, ping['stamp'])
            known = key in self._seen
            self._seen[key] = now
            if known:
                continue
            ping['usedAt'] = game_time
            if ping['stamp'] is not None:
                age = game_time - ping['stamp']
                if not -2 <= age <= STAMP_MAX_AGE:
                    continue
                if ping['remaining'] is None:
                    ping['usedAt'] = min(game_time, ping['stamp'])
            elif self._first:
                continue
            pings.append(ping)
        self._first = False
        return pings
