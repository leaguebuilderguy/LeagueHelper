import http.server
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from unittest import mock

from ui import server, spelltimer
from ui.spelltimer import ChatReader, Timers, cooldown, read_ping


def enemy(champ, *spells, **extra):
    return {'key': champ.replace(' ', ''), 'champ': champ, 'role': 'MIDDLE', 'level': 9, 'boots': 0,
            'cosmicPossible': True,
            'spells': [{'id': s, 'name': spelltimer.SPELL_NAMES[s]} for s in spells], **extra}


ENEMIES = [enemy('Pantheon', 'SummonerFlash', 'SummonerDot'), enemy('Lee Sin', 'SummonerFlash'),
           enemy('Kayle', 'SummonerFlash', 'SummonerTeleport', role='TOP'),
           enemy('Milio', 'SummonerFlash', 'SummonerExhaust')]


def best(line):
    ping = read_ping(line, ENEMIES)
    return ping and (ping['sure'], [(e['key'], s) for e, s in ping['options']])


class ManualHasteTests(unittest.TestCase):
    def test_added_haste_shortens_a_running_timer_and_has_limits(self):
        timers, enemy, key = Timers(), ENEMIES[0], ('Pantheon', 'SummonerFlash')
        timers.start(enemy, 'SummonerFlash', 100)
        self.assertEqual(timers.left(key, 100), 300)
        timers.add_haste(enemy, 10, 100)
        self.assertEqual(timers.left(key, 100), 273)
        timers.add_haste(enemy, 500, 100)
        self.assertEqual(timers.extra['Pantheon'], spelltimer.EXTRA_HASTE_MAX)
        timers.add_haste(enemy, -500, 100)
        self.assertEqual((timers.extra['Pantheon'], timers.left(key, 100)), (0, 300))


class CooldownTests(unittest.TestCase):
    def test_haste_from_boots_and_rune_is_added_once(self):
        self.assertEqual(cooldown('SummonerFlash', 300), 300)
        self.assertEqual(cooldown('SummonerFlash', 300, boots=10), 273)
        self.assertEqual(cooldown('SummonerFlash', 300, cosmic=True), 254)
        self.assertEqual(cooldown('SummonerFlash', 300, boots=10, cosmic=True), 234)

    def test_teleport_changes_at_ten_minutes(self):
        self.assertEqual(cooldown('SummonerTeleport', 599, 9), 300)
        self.assertEqual(cooldown('SummonerTeleport', 600, 1), 330)
        self.assertEqual(cooldown('SummonerTeleport', 1500, 20), 240)
        self.assertEqual(cooldown('SummonerTeleport', 1500, 18, 'TOP'), 210)

    def test_smite_and_unknown_spells_are_not_timed(self):
        self.assertIsNone(cooldown('SummonerSmite', 300))
        self.assertIsNone(spelltimer.spell_id('GeneratedTip_SummonerSpell_SummonerMana_DisplayName'))

    def test_raw_names(self):
        for raw, expected in (('SummonerFlash', 'SummonerFlash'), ('SummonerDot', 'SummonerDot'),
                              ('S12_SummonerTeleportUpgrade', 'SummonerTeleport'), ('SummonerHaste', 'SummonerHaste')):
            self.assertEqual(spelltimer.spell_id('GeneratedTip_SummonerSpell_%s_DisplayName' % raw), expected)

    def test_haste_comes_from_the_current_item_text(self):
        catalog = {'data': {'3158': {'description': 'Gain <attention>12</attention> Summoner Spell Haste.'},
                            '1001': {'description': '25 Move Speed'}}}
        self.assertEqual(spelltimer.item_haste(catalog), {3158: 12})
        self.assertEqual(spelltimer.item_haste(None), spelltimer.BOOTS_HASTE)

    def test_cosmic_needs_the_inspiration_tree(self):
        self.assertTrue(spelltimer.may_have_cosmic([8000, 8300]))
        self.assertFalse(spelltimer.may_have_cosmic([8000, 8100]))
        self.assertTrue(spelltimer.may_have_cosmic([]))


class TimerTests(unittest.TestCase):
    def test_second_click_does_not_restart(self):
        timers, flash = Timers(), ('Pantheon', 'SummonerFlash')
        self.assertTrue(timers.start(ENEMIES[0], 'SummonerFlash', 100))
        self.assertFalse(timers.start(ENEMIES[0], 'SummonerFlash', 150))
        self.assertEqual(timers.left(flash, 150), 250)
        timers.reset(flash)
        self.assertEqual(timers.left(flash, 150), 0)

    def test_a_late_click_can_be_corrected_but_not_past_ready(self):
        timers, flash = Timers(), ('Pantheon', 'SummonerFlash')
        timers.earlier(flash, 5, 100)
        self.assertEqual(timers.ends, {})
        timers.start(ENEMIES[0], 'SummonerFlash', 100)
        timers.earlier(flash, 10, 103)
        timers.earlier(flash, 5, 104)
        self.assertEqual(timers.ends[flash], 385)
        timers.earlier(flash, 10, 380)
        self.assertEqual(timers.ends[flash], 380)

    def test_ticking_the_rune_corrects_a_running_timer_and_unticking_restores_it(self):
        timers, flash = Timers(), ('Pantheon', 'SummonerFlash')
        timers.start(ENEMIES[0], 'SummonerFlash', 100)
        timers.toggle_cosmic(ENEMIES[0], 110)
        self.assertAlmostEqual(timers.ends[flash], 100 + 254, delta=1)
        timers.toggle_cosmic(ENEMIES[0], 120)
        self.assertAlmostEqual(timers.ends[flash], 400, delta=1)


class PingTests(unittest.TestCase):
    def test_clear_pings_start_without_asking(self):
        for line in ('14:00 LYON Isles (Milio): Pantheon Flash', '[14:00] Bob (Lux): Pantheon used Flash',
                     'Bob (Lux): Pantheon F1ash', 'Bob: pantheon flash'):
            self.assertEqual(best(line), (True, [('Pantheon', 'SummonerFlash')]), line)
        self.assertEqual(best('Bob (Lux): Lee Sin Flash'), (True, [('LeeSin', 'SummonerFlash')]))
        self.assertEqual(best('Bob (Lux): Kayle Unleashed Teleport'), (True, [('Kayle', 'SummonerTeleport')]))

    def test_unclear_pings_offer_two_choices(self):
        sure, options = best('14:00 Bob (Lux): Panthoan Flosh')
        self.assertFalse(sure)
        self.assertEqual(options[0], ('Pantheon', 'SummonerFlash'))
        self.assertEqual(len(options), 2)

    def test_ultimates_are_ignored(self):
        for line in ('14:00 Neeko (Neeko): Kayle used R - Divine Judgment', 'Bob (Lux): Kayle R', 'Bob (Lux): Kayle ult 45s'):
            self.assertIsNone(best(line), line)

    def test_other_chat_is_ignored(self):
        for line in ('Bob (Lux): gg', 'Pantheon Flash', 'Bob (Lux): Pantheon Flash ready', 'Bob (Lux): pantheon no flash',
                     'Bob (Lux): i will flash on pantheon next fight', 'Bob (Lux): Pantheon', 'Bob (Lux): Kayle missing',
                     'Bob (Lux): nice flash lol', 'Bob (Lux): Flash - 45s', 'Bob (Lux): Milio Ignite'):
            self.assertIsNone(best(line), line)

    def test_time_in_the_ping(self):
        self.assertEqual(read_ping('14:00 Bob (Lux): Pantheon Flash 2:30', ENEMIES)['remaining'], 150)
        self.assertEqual(read_ping('14:00 Bob (Lux): Pantheon Flash 45s', ENEMIES)['remaining'], 45)


class UltimateTests(unittest.TestCase):
    """A test-only option: nothing here works unless the player switched it on."""
    KAYLE = ([160.0, 120.0, 80.0], 'KayleR')

    def rows(self):
        return spelltimer.with_ultimates(ENEMIES, {'Kayle': self.KAYLE, 'Pantheon': ([180.0, 165.0, 150.0], 'PantheonR'), 'Milio': None})

    def best(self, line):
        ping = read_ping(line, self.rows())
        return ping and (ping['sure'], [(e['key'], s) for e, s in ping['options']], ping['remaining'])

    def test_off_by_default(self):
        self.assertFalse(spelltimer.DEFAULTS['ultimates'])

    def test_used_r_starts_and_other_wording_needs_a_time(self):
        kayle = [('Kayle', 'Ultimate')]
        self.assertEqual(self.best('14:19 Bob (Lux): Kayle used R - Divine Judgment'), (True, kayle, None))
        self.assertEqual(self.best('Bob (Lux): Kayle ult 45s'), (True, kayle, 45))
        sure, options, _ = self.best('Bob (Lux): Kayle R')
        self.assertEqual((sure, options[0], len(options)), (False, kayle[0], 2))
        self.assertFalse(self.best('Bob (Lux): Kaylo used R')[0])

    def test_other_ultimate_talk_is_ignored(self):
        for line in ('Bob (Lux): Milio used R', 'Bob (Lux): use ult', 'Bob (Lux): i think Kayle used R', 'Bob (Lux): Kayle ult ready',
                     'Bob (Lux): ult?', 'Bob (Lux): my ult 20s'):
            self.assertIsNone(self.best(line), line)
        self.assertEqual(self.best('Bob (Lux): Kayle Flash')[:2], (True, [('Kayle', 'SummonerFlash')]))

    def test_length_follows_level_and_haste(self):
        cooldowns = self.KAYLE[0]
        self.assertEqual([spelltimer.ultimate_cooldown(cooldowns, level) for level in (5, 6, 11, 16, None)], [None, 160, 120, 80, None])
        self.assertEqual(spelltimer.ultimate_cooldown(cooldowns, 6, 60), 100)
        self.assertEqual(spelltimer.ultimate_rank(1, 4), 1)
        timers, kayle = Timers(), next(e for e in self.rows() if e['key'] == 'Kayle')
        self.assertTrue(timers.start(kayle, 'Ultimate', 100))
        timers.toggle_cosmic(kayle, 110)
        self.assertEqual(timers.ends[('Kayle', 'Ultimate')], 260)
        timers.drop_ultimates()
        self.assertEqual(timers.ends, {})

    def test_riot_data(self):
        spell = {'cooldown': [160, 120, 80], 'image': {'full': 'KayleR.png'}}
        self.assertEqual(spelltimer.parse_ultimate({'spells': [{}, {}, {}, spell]}), self.KAYLE)
        self.assertIsNone(spelltimer.parse_ultimate({'spells': [{}, {}, {}, {**spell, 'cooldown': [3, 3, 3]}]}))
        self.assertIsNone(spelltimer.parse_ultimate({'spells': []}))
        catalog = {'data': {'1': {'description': '<stats><attention>25</attention> Ability Haste</stats> Gain 20 Ultimate Ability Haste.'},
                            '2': {'description': '<stats></stats> Gain 30 Ability Haste after a takedown.'}}}
        self.assertEqual(spelltimer.ultimate_item_haste(catalog), {1: 45})


class ReaderTests(unittest.TestCase):
    def setUp(self):
        self.now = 1000.0
        self.reader = ChatReader(lambda: self.now)

    def test_a_ping_counts_once_and_from_its_own_time(self):
        line = '14:00 Bob (Lux): Pantheon Flash'
        pings = self.reader.read([line], ENEMIES, 843)
        self.assertEqual([p['usedAt'] for p in pings], [840])
        self.now += 2
        self.assertEqual(self.reader.read([line], ENEMIES, 845), [])

    def test_scrolled_back_chat_is_ignored(self):
        self.assertEqual(self.reader.read(['10:00 Bob (Lux): Pantheon Flash'], ENEMIES, 843), [])

    def test_lines_without_a_time_are_ignored_when_reading_starts(self):
        line = 'Bob (Lux): Pantheon Flash'
        self.assertEqual(self.reader.read([line], ENEMIES, 843), [])
        self.assertEqual(len(self.reader.read([line, 'Bob (Lux): Kayle Flash'], ENEMIES, 845)), 1)


class SettingsTests(unittest.TestCase):
    def test_off_by_default_and_damaged_values_fall_back(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertFalse(spelltimer.read_settings(folder)['enabled'])
            with open(os.path.join(folder, spelltimer.SETTINGS_FILE), 'w') as handle:
                json.dump({'enabled': True, 'size': 'huge', 'chatArea': [0, 0, 5, 5], 'x': True}, handle)
            settings = spelltimer.read_settings(folder)
        self.assertEqual((settings['enabled'], settings['size'], settings['chatArea'], settings['x']),
                         (True, 'medium', None, None))


class ApiTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patch = mock.patch.object(server, 'DATA_DIR', folder.name)
        patch.start()
        self.addCleanup(patch.stop)
        server._SPELL_TIMER.update(previewUntil=0.0, status=None, statusAt=0.0)
        self.httpd = http.server.ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def call(self, body=None, headers=None, path='spell-timer'):
        url = 'http://127.0.0.1:%d/api/%s' % (self.httpd.server_port, path)
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(url, data=data, headers={'Content-Type': 'application/json', **(headers or {})})
        try:
            with urllib.request.urlopen(request) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            with error:
                return error.code, json.load(error)

    def test_round_trip_preview_and_status(self):
        self.assertFalse(self.call()[1]['settings']['enabled'])
        self.assertTrue(self.call({'enabled': True, 'chatArea': [0, 0, 400, 200]})[1]['settings']['enabled'])
        self.assertTrue(self.call({'preview': True})[1]['preview'])
        state = self.call({'status': {'chat': 'ok', 'lastPing': 'Pantheon Flash', 'extra': 'x'}})[1]
        self.assertTrue(state['running'])
        self.assertEqual(state['status'], {'chat': 'ok', 'message': '', 'lastPing': 'Pantheon Flash'})
        self.assertEqual(state['settings']['chatArea'], [0, 0, 400, 200])

    def test_bad_input_changes_nothing(self):
        for body in ({'enabled': 'yes'}, {'ultimates': 'yes'}, {'gold': True}, {'chatArea': [0, 0, 1, 1]}, {'size': ['small']}):
            self.assertEqual(self.call(body)[0], 400, body)
        self.assertEqual(self.call()[1]['settings'], spelltimer.DEFAULTS)

    def test_overlay_settings_notes_and_experience(self):
        self.assertTrue(self.call(path='overlay-settings')[1]['settings']['panel'])
        self.assertFalse(self.call({'panel': False}, path='overlay-settings')[1]['settings']['panel'])
        self.assertEqual(self.call({'panel': 'no'}, path='overlay-settings')[0], 400)
        self.assertFalse(self.call(path='overlay-settings')[1]['settings']['panel'])
        with mock.patch.object(server, 'build_state', return_value={'status': 'no_game'}):
            code, body = self.call({'add': {'scope': 'enemy', 'key': 'Zed', 'text': 'Keep the shield for level 6.'}}, path='notes')
            self.assertEqual((code, len(body['notes']), body['opening']), (200, 1, []))
            self.assertEqual(self.call({'add': {'scope': 'enemy', 'key': '', 'text': 'x'}}, path='notes')[0], 400)
            self.assertEqual(self.call({'remove': body['notes'][0]['id']}, path='notes')[1]['notes'], [])
        self.assertEqual(self.call({'share': 0.5}, path='experience')[0], 200)
        self.assertEqual(self.call({'share': 'much'}, path='experience')[0], 400)
        server.EXPERIENCE.put(0.0)

    def test_a_web_page_needs_the_token(self):
        self.assertEqual(self.call({'enabled': True}, {'Origin': 'http://127.0.0.1:%d' % server.PORT})[0], 403)

    def test_game_rows_carry_what_the_timers_need(self):
        player = {'championName': 'Pantheon', 'position': 'TOP', 'team': 'CHAOS', 'level': 7,
                  'items': [{'itemID': 3158, 'count': 1}],
                  'runes': {'primaryRuneTree': {'id': 8000}, 'secondaryRuneTree': {'id': 8300}},
                  'summonerSpells': {
                      'summonerSpellOne': {'displayName': 'Flash', 'rawDisplayName': 'GeneratedTip_SummonerSpell_SummonerFlash_DisplayName'},
                      'summonerSpellTwo': {'displayName': 'Smite', 'rawDisplayName': 'GeneratedTip_SummonerSpell_SummonerSmite_DisplayName'}}}
        with mock.patch.object(server, 'SPELL_HASTE', {3158: 10}):
            row = server.player_obj(player, False, {})
        rows = spelltimer.enemies_from_game({'enemyTeam': [row]})
        self.assertEqual([s['id'] for s in rows[0]['spells']], ['SummonerFlash'])
        self.assertEqual((rows[0]['boots'], rows[0]['cosmicPossible']), (10, True))


if __name__ == '__main__':
    unittest.main()
