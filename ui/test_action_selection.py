"""Tests for the shared action selector's dismiss/next filters."""

import unittest

try:
    from ui import server
except ImportError:  # unittest discover -s ui
    import server


class ActionSelectionDismissTests(unittest.TestCase):
    def setUp(self):
        self.candidates = [
            {'kind': 'objective', 'text': 'Objective option', 'observedAt': 100.0,
             'sessionId': 's1', 'source': 'timeline'},
            {'kind': 'alert', 'text': 'Tactical option', 'observedAt': 100.5,
             'sessionId': 's1', 'source': 'alert'},
            {'kind': 'coach', 'text': 'Coach option', 'observedAt': 101.0,
             'sessionId': 's1', 'source': 'coach'},
        ]

    def test_selected_action_has_stable_identity(self):
        action, expired = server.select_action(self.candidates, now=102.0)
        self.assertFalse(expired)
        self.assertEqual(action['kind'], 'alert')
        self.assertEqual(action['id'], 'alert|s1|100500')

    def test_next_skips_only_the_current_action(self):
        current, _ = server.select_action(self.candidates, now=102.0)
        following, expired = server.select_action(
            self.candidates, now=102.0, excluded_ids=[current['id']])
        self.assertFalse(expired)
        # The coach option is newer than the objective reminder, so it is next.
        self.assertEqual(following['kind'], 'coach')

    def test_objective_reminder_still_beats_older_coach_advice(self):
        self.candidates[2]['observedAt'] = 99.0
        action, _ = server.select_action([self.candidates[0], self.candidates[2]], now=102.0)
        self.assertEqual(action['kind'], 'objective')

    def test_game_clock_decides_which_advice_is_newer(self):
        # A slow answer was published later but describes an earlier moment.
        objective = dict(self.candidates[0], gameTime=640.0)
        coach = dict(self.candidates[2], gameTime=620.0)
        self.assertEqual(server.select_action([objective, coach], now=102.0)[0]['kind'], 'objective')

    def test_expired_coach_advice_does_not_hide_an_objective(self):
        objective = dict(self.candidates[0], observedAt=150.0, gameTime=640.0)
        coach = dict(self.candidates[2], observedAt=100.0, gameTime=650.0)
        self.assertEqual(server.select_action([objective, coach], now=195.0)[0]['kind'], 'objective')

    def coach_at(self, text, made=940.0):
        return dict(self.candidates[2], text=text, madeAt=made, observedAt=100.0)

    def test_advice_ends_when_its_named_time_has_passed(self):
        item = self.coach_at('===COACH===\nDO NOW: Start Dragon at 16:00.')
        action, _ = server.select_action([item], now=124.0)
        self.assertEqual(action['expiresAt'], 125.0)  # 20 s ahead plus 5 s of grace
        self.assertEqual(server.select_action([item], now=126.0), (None, True))

    def test_only_future_times_in_the_action_line_end_coach_advice(self):
        for text in ('Context: Dragon spawns at 16:00.\nDO NOW: Ward their raptors.',
                     'DO NOW: Punish the death at 14:20.', 'DO NOW: Group for 25:00.'):
            self.assertEqual(server.select_action([self.coach_at(text)], now=126.0)[0]['expiresAt'], 190.0, text)

    def test_named_time_needs_a_known_game_clock(self):
        item = self.coach_at('DO NOW: Start Dragon at 16:00.', made=None)
        self.assertEqual(server.select_action([item], now=126.0)[0]['expiresAt'], 190.0)

    def test_alert_with_a_closed_window_is_not_shown(self):
        alert = dict(self.candidates[1], text='5v4 until 16:00.', gameTime=950.0, observedAt=100.0)
        self.assertEqual(server.select_action([alert], now=116.0), (None, True))

    def test_confidence_is_passed_on_only_when_stated(self):
        item = dict(self.candidates[2], confidence='low')
        self.assertEqual(server.select_action([item], now=102.0)[0]['confidence'], 'low')
        self.assertNotIn('confidence', server.select_action([dict(item, confidence=None)], now=102.0)[0])

    def test_respawn_call_ends_the_death_report(self):
        death = {'kind': 'death', 'text': 'Buy', 'observedAt': 100.0, 'sessionId': 's1', 'source': 'death', 'gameTime': 600.0}
        call = {'kind': 'alert', 'text': '5v4, FIGHT', 'observedAt': 99.0, 'sessionId': 's1', 'source': 'alert',
                'detector': 'respawn_call', 'gameTime': 625.0}
        self.assertEqual(server.select_action([death, call], now=102.0)[0]['kind'], 'alert')
        self.assertEqual(server.select_action([death, dict(call, gameTime=590.0)], now=102.0)[0]['kind'], 'death')
        self.assertEqual(server.select_action([death, dict(call, detector='level_spike')], now=102.0)[0]['kind'], 'death')

    def test_dismiss_hides_current_and_older_candidates(self):
        current, _ = server.select_action(self.candidates, now=102.0)
        following, expired = server.select_action(
            self.candidates, now=102.0, after_ms=int(current['observedAt'] * 1000))
        self.assertFalse(expired)
        self.assertEqual(following['kind'], 'coach')

    def test_excluding_all_candidates_returns_no_action(self):
        ids = [
            '%s|%s|%d' % (item['kind'], item['sessionId'], int(item['observedAt'] * 1000))
            for item in self.candidates
        ]
        action, expired = server.select_action(
            self.candidates, now=102.0, excluded_ids=ids)
        self.assertIsNone(action)
        self.assertFalse(expired)

    def test_invalid_after_filter_is_ignored(self):
        action, _ = server.select_action(self.candidates, now=102.0, after_ms='invalid')
        self.assertEqual(action['kind'], 'alert')


class KeyPlayerTests(unittest.TestCase):
    def _p(self, champ, pos, k, d, value, **extra):
        return dict({'champ': champ, 'pos': pos, 'k': k, 'd': d, 'value': value}, **extra)

    def test_names_who_is_ahead_and_behind_in_their_role(self):
        mine = [self._p('Neeko', 'JUNGLE', 6, 1, 7000, me=True), self._p('Ahri', 'MIDDLE', 1, 4, 4000), self._p('Lulu', 'UTILITY', 9, 0, 9000)]
        enemy = [self._p('Lee Sin', 'JUNGLE', 1, 5, 5000), self._p('Zed', 'MIDDLE', 7, 1, 7500), self._p('Thresh', 'UTILITY', 0, 6, 1000)]
        people = server.key_players(mine, enemy)
        self.assertEqual((people['carry']['champ'], people['carry']['me'], people['carry']['lead']), ('Neeko', True, 2000))
        self.assertEqual((people['threat']['champ'], people['punish']['champ']), ('Zed', 'Lee Sin'))

    def test_even_or_unknown_game_names_nobody(self):
        even = server.key_players([self._p('Ahri', 'MIDDLE', 2, 2, 5000)], [self._p('Zed', 'MIDDLE', 2, 2, 5200)])
        unknown = server.key_players([self._p('Ahri', '', 9, 0, 9000)], [self._p('Zed', 'MIDDLE', None, None, None)])
        self.assertEqual([even, unknown], [{'carry': None, 'threat': None, 'punish': None}] * 2)


class ObjectiveTextTests(unittest.TestCase):
    def _event(self, label, kind, left, at=925.0):
        return {'label': label, 't_game': at,
                'json': '{"kind": "%s", "secondsLeft": %s}' % (kind, left)}

    def test_reminder_becomes_a_sentence_with_the_spawn_clock(self):
        text = server.objective_text(self._event('dragon', 'dragon', 75))
        self.assertTrue(text.startswith('Dragon spawns at 16:40.'), text)
        text = server.objective_text(self._event('Void Grubs', 'grubs', 60, 420.0))
        self.assertTrue(text.startswith('Void Grubs spawn at 8:00.'), text)

    def test_objective_already_up(self):
        text = server.objective_text(self._event('Baron', 'baron', -10))
        self.assertTrue(text.startswith('Baron is up.'), text)

    def test_unknown_or_old_rows_keep_their_label(self):
        for event in ({'label': 'dragon'}, {'label': 'dragon', 'json': 'broken'},
                      {'label': 'dragon', 'json': '[]', 't_game': 5},
                      self._event('dragon', 'other', 30)):
            self.assertEqual(server.objective_text(event), 'dragon')


if __name__ == '__main__':
    unittest.main()
