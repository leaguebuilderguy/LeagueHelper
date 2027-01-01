"""The review of the play that swung the game."""

import json
import os
import tempfile
import unittest
from unittest import mock

try:
    from ui import server, swing, timeline
except ImportError:  # unittest discover -s ui
    import server
    import swing
    import timeline


class SwingReviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch.object(timeline, 'DB_PATH', os.path.join(self.tmp.name, 'timeline.db'))
        patcher.start()
        self.addCleanup(patcher.stop)
        timeline.init_db()

    def _game(self, end=1500):
        def add(kind, t, label='x', **data):
            return timeline.record_event(kind, label=label, payload=data, t_game=t, session_id='s1',
                                         champ='Neeko', mode='CLASSIC', map_number=11)
        add('game_start', 0)
        for minute, gold in ((590, 200), (650, 300), (890, 500), (1190, 400), (1300, -3600)):
            add('heartbeat', minute, 'progress_sample', itemGoldDiff=gold, role='JUNGLE')
        # Won fight at 10:00 with nothing taken, then a lost fight that gives Baron.
        for t, target in ((600, 'Zed'), (605, 'Lee Sin')):
            add('kill', t, victim='v', side='mine', actor='Neeko', target=target)
        for t in (1200, 1205, 1210):
            add('kill', t, victim='v', side='enemy', actor='Zed', target='Ahri')
        add('death', 1210, gold=1800)
        add('objective_taken', 1240, eventName='BaronKill', side='enemy', actor='Lee Sin')
        return add('game_end', end, reason='game_over', result='lose')['gameId']

    def test_moments_come_from_recorded_events(self):
        game = swing.load_game(self._game())
        moments, missed = swing.find_moments(game)
        self.assertEqual((game['result'], game['role']), ('lose', 'JUNGLE'))
        self.assertEqual((moments[0]['clock'], moments[0]['side'], moments[0]['gold']), ('20:00', 'enemy', -4000))
        self.assertIn('1 Baron', moments[0]['what'])
        self.assertTrue(moments[0]['youDied'])
        self.assertEqual([m['clock'] for m in missed], ['10:00'])

    def test_ai_may_only_choose_recorded_moments(self):
        game = swing.load_game(self._game())
        moments, missed = swing.find_moments(game)
        good = '```json\n{"swing":{"id":"S1","why":"Baron"},"missed":{"id":"M9","why":"x"},"next":"Ward"}\n```'
        answer = swing.parse_answer(good, moments, missed)
        self.assertEqual((answer['swing']['clock'], answer['missed'], answer['next']), ('20:00', None, 'Ward'))
        for bad in ('', 'no json', '{"swing":{"id":"S9","why":"x"}}', '{"swing":{"id":"S1","why":""}}', '[]'):
            self.assertIsNone(swing.parse_answer(bad, moments, missed), bad)

    def test_review_is_asked_once_and_saved(self):
        game_id = self._game()
        reply = json.dumps({'swing': {'id': 'S1', 'why': 'Lost Baron'}, 'missed': {'id': 'M1', 'why': 'Take mid tower'}, 'next': 'Convert'})
        with mock.patch.object(swing.gemini, 'has_key', return_value=True), \
                mock.patch.object(swing.gemini, 'generate', return_value=reply) as ask:
            self.assertEqual(swing.get_review(game_id)['status'], 'basic')
            first = swing.run_review(game_id, automatic=True)
            swing.run_review(game_id)
        self.assertEqual(ask.call_count, 1)
        self.assertEqual((first['status'], first['review']['missed']['clock']), ('ready', '10:00'))
        self.assertEqual(swing.get_review()['review']['next'], 'Convert')

    def test_failures_keep_the_measured_moment(self):
        game_id = self._game()
        with mock.patch.object(swing.gemini, 'has_key', return_value=True), \
                mock.patch.object(swing.gemini, 'generate', side_effect=RuntimeError('quota')):
            self.assertFalse(swing.run_review(game_id)['ok'])
        self.assertEqual(swing.get_review(game_id)['status'], 'basic')
        self.assertEqual(swing.get_review(999)['status'], 'no_game')

    def test_automatic_review_only_after_a_real_ending(self):
        with mock.patch.object(server.gemini, 'has_key', return_value=True), \
                mock.patch.object(server.swing, 'review_in_background') as start:
            server._start_game_review({'gameId': 1}, {'reason': 'collector_stopped'})
            start.assert_not_called()
            server._start_game_review({'gameId': 1}, {'reason': 'game_over'})
            start.assert_called_once_with(1)


class GamePlanTests(unittest.TestCase):
    def _plan(self, **changes):
        plan = dict({'schema': 'leaguehelper.v1', 'kind': 'plan', 'status': 'ok', 'sessionId': 's1', 'observedGameTime': 30,
                     'lines': [{'key': 'win', 'label': 'WIN', 'text': 'Scale'}]}, **changes)
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'plan.json')
            with open(path, 'w', encoding='utf-8-sig') as handle:
                json.dump(plan, handle)
            with mock.patch.object(server, 'PLAN_META_FILE', path), mock.patch.object(server, '_current_session', return_value='s1'):
                return server.build_game_plan()['plan']

    def test_only_the_plan_of_this_game_is_returned(self):
        self.assertEqual(self._plan()['lines'][0]['text'], 'Scale')
        for changes in ({'sessionId': 's0'}, {'status': 'idle'}, {'kind': 'coach'}, {'lines': None}):
            self.assertIsNone(self._plan(**changes), changes)


if __name__ == '__main__':
    unittest.main()
