"""Numbers for the in-game panel: inhibitors, lanes, damage types, mana and experience.

Plain logic on scoreboard values, without a window. The idea of weighting damage by
Riot's own champion classes and items, the mana check and the experience table come
from Farmy (MIT, Copyright (c) 2026 Jamy Haas, see THIRD_PARTY_NOTICES.md).
"""
import json
import os
import queue
import re
import threading
import time
import urllib.request

ROLES = (('TOP', 'Top'), ('JUNGLE', 'Jungle'), ('MIDDLE', 'Mid'), ('BOTTOM', 'Bot'), ('UTILITY', 'Support'))
INHIBITOR_SECONDS = 300
# Two name formats exist: Barracks_T1_L1 (left, centre, right) and Inhib_TOrder_L2_P1_9 (2, 1, 0).
LANES = {'L': 'top', 'C': 'mid', 'R': 'bot', 'L2': 'top', 'L1': 'mid', 'L0': 'bot'}

# Share of a champion's damage that ignores armour and magic resistance. Rough
# estimates of our own for kits built around it; everyone else counts as none.
TRUE_SHARE = {'Vayne': .25, 'Fiora': .2, 'Camille': .2, 'MasterYi': .2, 'Olaf': .15, 'Chogath': .2,
              'Darius': .15, 'Velkoz': .2, 'Garen': .15, 'Gwen': .15, 'Belveth': .15, 'KSante': .1}

# Experience for a minion taken alone, and for the step to the next level.
MELEE_XP, CASTER_XP = 60.45, 29.76


def _number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


# -- inhibitors --------------------------------------------------------------

def inhibitors(events, my_team, now):
    """Inhibitors that are down: [{side, lane, back}], the first to return first."""
    down = {}
    for event in events or []:
        if not isinstance(event, dict):
            continue
        at = _number(event.get('EventTime'))
        name = str(event.get('InhibKilled') or event.get('InhibRespawned') or '')
        if at is None or not name or (now is not None and at > now + 1):
            continue
        if event.get('EventName') == 'InhibRespawned':
            down.pop(name, None)
        elif event.get('EventName') == 'InhibKilled':
            team = 'ORDER' if re.search(r'TOrder|_T1_', name) else 'CHAOS' if re.search(r'TChaos|_T2_', name) else None
            part = re.search(r'_T[12]_([LCR])\d*$', name) or re.search(r'_(L[012])(?:_|$)', name)
            lane = LANES[part.group(1)] if part else ''
            down[name] = {'side': None if not team or not my_team else 'mine' if team == my_team else 'enemy',
                          'lane': lane, 'back': round(at + INHIBITOR_SECONDS, 1)}
    return sorted((row for row in down.values() if now is None or row['back'] > now), key=lambda row: row['back'])


# -- lanes and farm ----------------------------------------------------------

def lanes(my_team, enemy_team):
    """Each role compared with its opponent. A role without exactly one pair is left out."""
    def only(team, role):
        found = [p for p in team if str(p.get('pos') or '').upper() == role]
        return found[0] if len(found) == 1 else None

    rows = []
    for role, label in ROLES:
        ours, theirs = only(my_team, role), only(enemy_team, role)
        if not ours or not theirs:
            continue

        def gap(key):
            a, b = _number(ours.get(key)), _number(theirs.get(key))
            return a - b if a is not None and b is not None else None
        rows.append({'role': role, 'label': label, 'me': bool(ours.get('me')), 'mine': ours.get('champ'),
                     'enemy': theirs.get('champ'), 'itemGoldDiff': gap('value'), 'levelDiff': gap('level'),
                     'kills': [_number(ours.get('k')), _number(theirs.get('k'))]})
    return rows


def farm(me, now):
    """Creep score and the average per minute. None for supports and before 2:00."""
    cs = _number((me or {}).get('cs'))
    if cs is None or now is None or str(me.get('pos') or '').upper() == 'UTILITY':
        return None
    return {'cs': cs, 'perMin': round(cs / (now / 60), 1) if now >= 120 else None}


# -- enemy damage ------------------------------------------------------------

def magic_share(champ, details, info, items, item_stats):
    """Share of magic damage from 0 to 1, or None when nothing is known."""
    kind = (details or {}).get('damage')
    if kind in ('magic', 'physical', 'mixed'):
        base = {'magic': 1.0, 'physical': 0.0, 'mixed': 0.5}[kind]
    else:
        ratings = (info or {}).get('info') or {}
        attack, magic = _number(ratings.get('attack')) or 0, _number(ratings.get('magic')) or 0
        tags = (info or {}).get('tags') or []
        if attack + magic:
            base = 0.0 if attack >= magic + 3 else 1.0 if magic >= attack + 3 else 0.5
        elif tags:
            base = 1.0 if tags[0] in ('Mage', 'Support') else 0.0 if tags[0] in ('Marksman', 'Assassin', 'Fighter') else 0.5
        else:
            base = None
    # A 3,000 gold item holds about 100 ability power or 60 attack damage.
    power = sum(item_stats.get(i.get('id'), (0, 0))[0] * (i.get('q') or 1) for i in items or [])
    damage = sum(item_stats.get(i.get('id'), (0, 0))[1] * (i.get('q') or 1) for i in items or []) * 1.7
    if power + damage < 80:
        return base
    return power / (power + damage) if base is None else (base + power / (power + damage)) / 2


def enemy_damage(enemies, details, infos, item_stats):
    """Estimated physical, magic and true damage of the enemy team, in percent.

    Every enemy counts by how much damage their class deals, their item gold and
    the kills they took part in, so a fed carry decides the picture.
    """
    values = [_number(p.get('value')) or 0 for p in enemies]
    average = sum(values) / len(values) if values else 0
    kills = sum(_number(p.get('k')) or 0 for p in enemies)
    parts, rows = [0.0, 0.0, 0.0], []
    for player, value in zip(enemies, values):
        key = player.get('key') or ''
        known = details.get(key)
        share = magic_share(key, known, infos.get(key), player.get('items'), item_stats)
        if share is None:
            continue
        weight = (known or {}).get('weight') or (1 if str(player.get('pos') or '').upper() == 'UTILITY' else 2)
        weight *= 0.5 + 0.5 * (value / average if average else 1)
        weight *= 1 + ((_number(player.get('k')) or 0) + 0.5 * (_number(player.get('a')) or 0)) / (kills + 5)
        true = TRUE_SHARE.get(key, 0.0)
        parts[0] += weight * (1 - true) * (1 - share)
        parts[1] += weight * (1 - true) * share
        parts[2] += weight * true
        rows.append((weight, player, share))
    total = sum(parts)
    if not total or len(rows) < len(enemies):
        return None
    physical, magic = round(100 * parts[0] / total), round(100 * parts[1] / total)
    rows.sort(key=lambda row: row[0], reverse=True)
    first = rows[0]
    carry = None
    if first[0] / sum(row[0] for row in rows) >= 0.27:
        carry = {'champ': first[1].get('champ'),
                 'kind': 'magic' if first[2] >= 0.65 else 'physical' if first[2] <= 0.35 else 'mixed'}
    return {'physical': physical, 'magic': magic, 'true': max(0, 100 - physical - magic), 'carry': carry}


# -- mana --------------------------------------------------------------------

def mana(active, details):
    """Current mana and what one round of learned abilities costs. None without mana."""
    stats = (active or {}).get('championStats')
    if not isinstance(stats, dict) or str(stats.get('resourceType') or '').upper() != 'MANA':
        return None
    value, most = _number(stats.get('resourceValue')), _number(stats.get('resourceMax'))
    if value is None or not most:
        return None
    combo, abilities = None, active.get('abilities')
    costs = (details or {}).get('costs')
    if costs and isinstance(abilities, dict):
        combo = 0
        for letter, ranks in zip('QWER', costs):
            rank = _number((abilities.get(letter) or {}).get('abilityLevel')) or 0
            if rank and ranks:
                combo += ranks[min(int(rank), len(ranks)) - 1]
    return {'value': round(value), 'max': round(most), 'combo': round(combo) if combo else None,
            'low': bool(combo and value < combo)}


# -- experience --------------------------------------------------------------

def experience(level, share):
    """Progress to the next level from the share of the bar that is filled."""
    level, share = _number(level), _number(share)
    if level is None or share is None or not 1 <= level < 18 or not 0 <= share <= 1:
        return None
    missing = (180 + 100 * level) * (1 - share)
    return {'level': int(level), 'percent': round(100 * share),
            'melee': int(-(-missing // MELEE_XP)), 'caster': int(-(-missing // CASTER_XP))}


class ExperienceReading:
    """The newest reading of the experience bar, kept in memory only."""
    MAX_AGE = 12.0

    def __init__(self, now=time.monotonic):
        self._now, self._share, self._at = now, None, None

    def put(self, share):
        share = _number(share)
        if share is None or not 0 <= share <= 1:
            raise ValueError('share must be a number from 0 to 1')
        self._share, self._at = float(share), self._now()

    def get(self):
        return self._share if self._at is not None and self._now() - self._at <= self.MAX_AGE else None


# -- champion facts ----------------------------------------------------------

DAMAGE_URL = ('https://raw.communitydragon.org/latest/plugins/rcp-be-lol-game-data/'
              'global/default/v1/champions/%d.json')
COST_URL = 'https://ddragon.leagueoflegends.com/cdn/%s/data/en_US/champion/%s.json'
RETRY_SECONDS = 300
FILE_NAME = 'champion_details.json'


def parse_damage(payload):
    kind = {'kMagic': 'magic', 'kPhysical': 'physical', 'kMixed': 'mixed'}.get(
        str((payload.get('tacticalInfo') or {}).get('damageType') or ''))
    weight = _number((payload.get('playstyleInfo') or {}).get('damage'))
    return {'damage': kind, 'weight': weight if weight and 0 < weight <= 3 else None}


def parse_costs(payload, key):
    """Mana cost per rank for Q, W, E and R. A cost per second or per hit counts as none."""
    costs = []
    for spell in payload['data'][key]['spells'][:4]:
        name = str(spell.get('costType') or '').lower()
        plain = 'per ' not in name and ('abilityresourcename' in name or 'mana' in name)
        costs.append([float(c) for c in spell.get('cost') or []] if plain else [])
    return costs


class ChampionDetails:
    """Riot's damage class and mana costs, fetched once per patch in the background.

    Until an answer arrives, or without internet, callers fall back to the champion
    list. Only public champion ids are requested.
    """

    def __init__(self, folder, fetch=None, now=time.monotonic):
        self._path = os.path.join(folder, FILE_NAME)
        self._fetch, self._now = fetch or self._download, now
        self._lock, self._queue = threading.Lock(), queue.Queue()
        self._version, self._known, self._asked = None, {}, {}
        self._thread = None
        self.enabled = False      # main() switches it on, so tests stay offline

    @staticmethod
    def _download(url):
        with urllib.request.urlopen(url, timeout=12) as response:
            return json.loads(response.read(4_000_000).decode('utf-8'))

    def _use(self, version):
        if version == self._version:
            return
        self._version, self._known, self._asked = version, {}, {}
        try:
            with open(self._path, 'r', encoding='utf-8') as handle:
                saved = json.load(handle)
            if saved.get('version') == version and isinstance(saved.get('champions'), dict):
                self._known = {k: v for k, v in saved['champions'].items() if isinstance(v, dict)}
        except (OSError, ValueError, AttributeError):
            pass

    def want(self, version, key, number):
        """Ask for one champion. Returns what is known now."""
        if not version or not re.match(r'^[A-Za-z0-9]{1,40}$', key or ''):
            return None
        with self._lock:
            self._use(version)
            found = self._known.get(key)
            due = key not in self._asked or self._now() - self._asked[key] > RETRY_SECONDS
            if found is None and self.enabled and number and due:
                self._asked[key] = self._now()
                self._queue.put((version, key, int(number)))
                if self._thread is None:
                    self._thread = threading.Thread(target=self._work, name='ChampionDetails', daemon=True)
                    self._thread.start()
            return found

    def _work(self):
        while True:
            self.load(*self._queue.get())

    def load(self, version, key, number):
        try:
            row = {**parse_damage(self._fetch(DAMAGE_URL % number)),
                   'costs': parse_costs(self._fetch(COST_URL % (version, key)), key)}
        except Exception:
            return False      # asked again later; the estimate without it still works
        with self._lock:
            if version != self._version:
                return False
            self._known[key] = row
            try:
                temporary = self._path + '.tmp'
                with open(temporary, 'w', encoding='utf-8') as handle:
                    json.dump({'version': version, 'champions': self._known}, handle)
                os.replace(temporary, self._path)
            except OSError:
                pass
        return True
