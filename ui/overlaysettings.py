"""What the overlay shows. Saved in user storage, changed in Setup, read by the overlay."""
import json
import os

FILE_NAME = 'overlay_settings.json'
DEFAULTS = {
    # main panel
    'panel': True, 'opponent': True, 'farm': True, 'lanes': True, 'damage': True, 'jungler': True, 'goal': True,
    'farmTarget': 8,
    # the resource group: one unit with three sections
    'resources': True, 'gold': True, 'mana': True, 'xp': True,
    # timers
    'dragon': True, 'baron': True, 'inhibitors': True,
    # notes at the start
    'notes': True, 'notesSeconds': 25,
    'size': 'small',
}
CHOICES = {'farmTarget': (6, 7, 8, 9, 10), 'notesSeconds': (15, 25, 40, 60), 'size': ('small', 'medium', 'large')}


def _valid(key, value):
    if key in CHOICES:
        return not isinstance(value, bool) and value in CHOICES[key]
    return isinstance(value, bool)


def read(data_dir):
    settings = dict(DEFAULTS)
    try:
        with open(os.path.join(str(data_dir), FILE_NAME), 'r', encoding='utf-8-sig') as handle:
            saved = json.load(handle)
    except (OSError, ValueError):
        return settings
    if isinstance(saved, dict):
        settings.update({k: saved[k] for k in DEFAULTS if k in saved and _valid(k, saved[k])})
    return settings


def merge(current, changes):
    if not isinstance(changes, dict):
        raise ValueError('settings must be an object')
    for key, value in changes.items():
        if key not in DEFAULTS:
            raise ValueError('unknown setting: %s' % str(key)[:40])
        if not _valid(key, value):
            raise ValueError('%s has an invalid value' % key)
    return {**current, **changes}
