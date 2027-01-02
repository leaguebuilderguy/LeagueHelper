import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import combat  # noqa: E402
import gamenotes  # noqa: E402
import overlaysettings  # noqa: E402


def player(champ, pos, **extra):
    return {'champ': champ, 'key': champ.replace(' ', ''), 'pos': pos, 'value': 3000, 'k': 1, 'a': 1, 'level': 9, 'items': [], **extra}


class InhibitorTests(unittest.TestCase):
    def test_side_lane_and_return_for_both_name_formats(self):
        events = [{'EventName': 'InhibKilled', 'EventTime': 1500.0, 'InhibKilled': 'Inhib_TChaos_L1_P1_1'},
                  {'EventName': 'InhibKilled', 'EventTime': 1400.0, 'InhibKilled': 'Barracks_T1_R1'}]
        rows = combat.inhibitors(events, 'ORDER', 1600.0)
        self.assertEqual([(r['side'], r['lane'], r['back']) for r in rows],
                         [('mine', 'bot', 1700.0), ('enemy', 'mid', 1800.0)])
        self.assertEqual(len(combat.inhibitors(events, 'ORDER', 1701.0)), 1)

    def test_respawn_event_and_second_kill(self):
        name = 'Barracks_T2_L1'
        events = [{'EventName': 'InhibKilled', 'EventTime': 1000.0, 'InhibKilled': name},
                  {'EventName': 'InhibRespawned', 'EventTime': 1200.0, 'InhibRespawned': name}]
        self.assertEqual(combat.inhibitors(events, 'ORDER', 1210.0), [])
        events.append({'EventName': 'InhibKilled', 'EventTime': 1250.0, 'InhibKilled': name})
        self.assertEqual(combat.inhibitors(events, 'ORDER', 1260.0)[0]['back'], 1550.0)

    def test_lanes_of_old_names(self):
        for name, lane in (('Barracks_T1_L1', 'top'), ('Barracks_T1_C1', 'mid'), ('Barracks_T1_R1', 'bot'),
                           ('Inhib_TOrder_L2_P1_9', 'top'), ('Inhib_TOrder_L0_P1_9', 'bot'), ('Strange', '')):
            rows = combat.inhibitors([{'EventName': 'InhibKilled', 'EventTime': 1.0, 'InhibKilled': name}], 'ORDER', 2.0)
            self.assertEqual(rows[0]['lane'], lane, name)


class LaneAndFarmTests(unittest.TestCase):
    def test_lanes_need_exactly_one_pair(self):
        mine = [player('Ahri', 'MIDDLE', me=True, value=4000), player('Vi', 'JUNGLE'), player('Jax', 'TOP', value=None)]
        enemy = [player('Zed', 'MIDDLE'), player('Lee Sin', 'JUNGLE'), player('Diana', 'JUNGLE'), player('Garen', 'TOP')]
        rows = combat.lanes(mine, enemy)
        self.assertEqual([(r['label'], r['itemGoldDiff'], r['me']) for r in rows], [('Top', None, False), ('Mid', 1000, True)])

    def test_farm(self):
        self.assertEqual(combat.farm({'cs': 80, 'pos': 'MIDDLE'}, 600), {'cs': 80, 'perMin': 8.0})
        self.assertIsNone(combat.farm({'cs': 4, 'pos': 'MIDDLE'}, 60)['perMin'])
        self.assertIsNone(combat.farm({'cs': 30, 'pos': 'UTILITY'}, 900))
        self.assertIsNone(combat.farm(None, 900))


class DamageTests(unittest.TestCase):
    infos = {'Ahri': {'info': {'attack': 3, 'magic': 8}, 'tags': ['Mage']}, 'Zed': {'info': {'attack': 9, 'magic': 1}, 'tags': ['Assassin']},
             'Vayne': {'info': {'attack': 10, 'magic': 1}, 'tags': ['Marksman']}}

    def test_percentages_and_the_fed_carry(self):
        even = combat.enemy_damage([player('Ahri', 'MIDDLE'), player('Zed', 'TOP')], {}, self.infos, {})
        self.assertEqual((even['physical'], even['magic'], even['true']), (50, 50, 0))
        fed = combat.enemy_damage([player('Ahri', 'MIDDLE'), player('Zed', 'TOP', value=9000, k=12)], {}, self.infos, {})
        self.assertGreater(fed['physical'], 70)
        self.assertEqual(fed['carry'], {'champ': 'Zed', 'kind': 'physical'})

    def test_true_damage_items_and_unknown_champions(self):
        vayne = combat.enemy_damage([player('Vayne', 'BOTTOM')], {}, self.infos, {})
        self.assertEqual((vayne['true'], vayne['magic']), (25, 0))
        ap = player('Zed', 'TOP', items=[{'id': 1, 'q': 1}])
        self.assertEqual(combat.enemy_damage([ap], {}, self.infos, {1: (100, 0)})['magic'], 50)
        self.assertIsNone(combat.enemy_damage([player('New One', 'TOP')], {}, self.infos, {}))

    def test_riots_class_wins_over_the_ratings(self):
        known = {'Zed': {'damage': 'magic', 'weight': 3}}
        self.assertEqual(combat.enemy_damage([player('Zed', 'TOP')], known, self.infos, {})['magic'], 100)


class ManaAndExperienceTests(unittest.TestCase):
    def test_mana_counts_learned_abilities_only(self):
        active = {'championStats': {'resourceType': 'MANA', 'resourceValue': 100.4, 'resourceMax': 400},
                  'abilities': {'Q': {'abilityLevel': 2}, 'W': {'abilityLevel': 1}, 'E': {'abilityLevel': 0}, 'R': {'abilityLevel': 0}}}
        row = combat.mana(active, {'costs': [[50, 60], [45], [70], [100]]})
        self.assertEqual((row['combo'], row['low'], row['value']), (105, True, 100))
        self.assertEqual(combat.mana(active, None)['combo'], None)
        active['championStats']['resourceType'] = 'ENERGY'
        self.assertIsNone(combat.mana(active, None))
        self.assertIsNone(combat.mana({}, None))

    def test_experience(self):
        self.assertEqual(combat.experience(1, 0.5), {'level': 1, 'percent': 50, 'melee': 3, 'caster': 5})
        self.assertIsNone(combat.experience(18, 0.5))
        self.assertIsNone(combat.experience(5, None))

    def test_a_reading_expires_and_is_checked(self):
        now = [0.0]
        reading = combat.ExperienceReading(lambda: now[0])
        self.assertIsNone(reading.get())
        reading.put(0.4)
        self.assertEqual(reading.get(), 0.4)
        now[0] = 13
        self.assertIsNone(reading.get())
        for bad in (2, -1, None, '0.5', True):
            with self.assertRaises(ValueError):
                reading.put(bad)


class DetailTests(unittest.TestCase):
    def test_loaded_once_per_patch_and_kept(self):
        calls = []

        def fetch(url):
            calls.append(url)
            if 'communitydragon' in url:
                return {'tacticalInfo': {'damageType': 'kMagic'}, 'playstyleInfo': {'damage': 3}}
            return {'data': {'Ahri': {'spells': [{'cost': [55, 65], 'costType': ' {{ abilityresourcename }}'},
                                                 {'cost': [30], 'costType': 'Mana per second'}, {'cost': [60], 'costType': ' Mana'}, {'cost': [100], 'costType': ' Mana'}]}}}
        with tempfile.TemporaryDirectory() as folder:
            details = combat.ChampionDetails(folder, fetch)
            self.assertIsNone(details.want('16.1.1', 'Ahri', 103))
            self.assertEqual(calls, [], 'nothing is fetched until the app switches it on')
            self.assertTrue(details.load('16.1.1', 'Ahri', 103))
            self.assertEqual(details.want('16.1.1', 'Ahri', 103), {'damage': 'magic', 'weight': 3, 'costs': [[55.0, 65.0], [], [60.0], [100.0]]})
            self.assertEqual(combat.ChampionDetails(folder, fetch).want('16.1.1', 'Ahri', 103)['damage'], 'magic')
            self.assertIsNone(details.want('16.2.1', 'Ahri', 103), 'a new patch starts fresh')
            self.assertIsNone(details.want('16.2.1', '../x', 1))

    def test_a_failed_download_is_harmless(self):
        def fail(url):
            raise OSError('offline')
        with tempfile.TemporaryDirectory() as folder:
            details = combat.ChampionDetails(folder, fail)
            details.want('1', 'Ahri', 103)
            self.assertFalse(details.load('1', 'Ahri', 103))


class SettingsTests(unittest.TestCase):
    def test_defaults_damage_and_changes(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(overlaysettings.read(folder), overlaysettings.DEFAULTS)
            with open(os.path.join(folder, overlaysettings.FILE_NAME), 'w') as handle:
                handle.write('{"xp": false, "size": "giant", "farmTarget": true, "other": 1}')
            settings = overlaysettings.read(folder)
            self.assertEqual((settings['xp'], settings['size'], settings['farmTarget'], 'other' in settings), (False, 'small', 8, False))
        self.assertEqual(overlaysettings.merge(settings, {'farmTarget': 9})['farmTarget'], 9)
        for bad in ({'farmTarget': 99}, {'xp': 1}, {'nope': True}, []):
            with self.assertRaises(ValueError):
                overlaysettings.merge(settings, bad)


class NoteTests(unittest.TestCase):
    game = {'myTeam': [player('Orianna', 'MIDDLE', me=True), player('Malphite', 'TOP')],
            'enemyTeam': [player('Nami', 'UTILITY'), player('Lee Sin', 'JUNGLE'), player('Fizz', 'MIDDLE')]}
    pack = {'counters': [{'name': 'Irelia, Yasuo, Fizz', 'note': '**HOLD** the wave near your tower \u2014 shoving invites them.'}],
            'heuristics': [{'name': 'Win plan', 'note': 'reach 2 items.'}]}
    tips = [(['Lee Sin'], 'Strong early.'), (['Fizz'], 'Needs a target alone.')]

    def store(self, *notes):
        store = {'notes': [], 'hidden': []}
        for scope, key, text in notes:
            store = gamenotes.change(store, {'add': {'scope': scope, 'key': key, 'text': text}})
        return store

    def test_sheets_fill_in_with_the_opponent_first(self):
        groups = {g['key']: g['notes'] for g in gamenotes.opening(self.game, self.store(), self.pack, self.tips)}
        self.assertEqual([n['text'] for n in groups['against']], ['Hold the wave near your tower: shoving invites them.', 'Strong early.'])
        self.assertEqual(groups['champion'][0]['text'], 'Reach 2 items.')
        self.assertEqual(groups['team'][0]['who'], 'Malphite')

    def test_own_notes_come_first_and_only_when_they_fit(self):
        store = self.store(('enemy', 'fizz', 'Save Q.'), ('enemy', 'Zed', 'No.'), ('role', 'middle', 'Ward.'), ('role', 'TOP', 'No.'),
                           ('general', '', 'Breathe.'), ('ally', 'Malphite', 'Wait for R.'))
        groups = {g['key']: [n['text'] for n in g['notes']] for g in gamenotes.opening(self.game, store, self.pack, self.tips, 'Goal.')}
        self.assertEqual(groups['against'][0], 'Save Q.')
        self.assertEqual(groups['you'], ['Breathe.', 'Ward.'])
        self.assertEqual(groups['team'][0], 'Wait for R.')
        self.assertNotIn('No.', sum(groups.values(), []))

    def test_changes_are_checked_and_survive_a_restart(self):
        store = self.store(('champion', 'Ahri', 'One'), ('champion', 'Ahri', 'One'))
        self.assertEqual(len(store['notes']), 1)
        with tempfile.TemporaryDirectory() as folder:
            import json
            with open(os.path.join(folder, gamenotes.FILE_NAME), 'w') as handle:
                json.dump({**store, 'notes': store['notes'] + [{'id': 'x', 'scope': 'bad'}]}, handle)
            self.assertEqual(gamenotes.read(folder), store)
        self.assertEqual(gamenotes.change(store, {'remove': store['notes'][0]['id']})['notes'], [])
        for bad in ({}, {'add': {'scope': 'champion', 'key': '', 'text': 'x'}}, {'add': {'scope': 'role', 'key': 'x', 'text': 'x'}},
                    {'add': {'scope': 'general', 'text': 'x' * 161}}, {'nope': 1}):
            with self.assertRaises(ValueError):
                gamenotes.change(store, bad)

    def test_suggestions_come_from_measured_habits_once(self):
        report = {'habits': [{'goal': 'Recall earlier.', 'recurring': True, 'evidence': '3 of 4 games'}, {'goal': 'Other', 'recurring': False}]}
        self.assertEqual(gamenotes.suggestions(self.store(), report), [{'text': 'Recall earlier.', 'why': '3 of 4 games'}])
        self.assertEqual(gamenotes.suggestions(self.store(('general', '', 'Recall earlier.')), report), [])

    def test_the_real_playbook_can_be_read(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        tips = gamenotes.playbook(os.path.join(root, 'knowledge', 'tactical', 'TACTICAL_PLAYBOOK.md'))
        self.assertTrue(any('Lee Sin' in names for names, _ in tips))


if __name__ == '__main__':
    unittest.main()
