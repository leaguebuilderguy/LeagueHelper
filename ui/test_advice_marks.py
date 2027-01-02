import http.server
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

try:
    from ui import server, timeline, updater
except ImportError:  # unittest discover -s ui
    import server
    import timeline
    import updater


class AdviceMarkTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        timeline.configure(os.path.join(self.tmp.name, 'timeline.db'))
        timeline.init_db()
        self.httpd = http.server.ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.tmp.cleanup()

    def request(self, path, payload=None):
        data = json.dumps(payload).encode() if payload is not None else None
        req = urllib.request.Request('http://127.0.0.1:%d%s' % (self.httpd.server_address[1], path),
                                     data=data, headers={'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(req, timeout=5) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as ex:
            return ex.code, json.load(ex)

    def advise(self, session, kind, text, t, **meta):
        # The same body that AutoCoach posts.
        return self.request('/api/events', {'kind': 'advice', 'adviceKind': kind, 'text': text, 'sessionId': session,
                                            'gameTime': t, 'data': meta, 'meta': meta})

    def play(self, session, end=True):
        self.request('/api/events', {'kind': 'game_start', 'sessionId': session, 'champ': 'Neeko', 'data': {}})
        self.advise(session, 'alert', 'Enemy Dragon at 6:00.', 300, detector='dragon_spawn')
        self.advise(session, 'coach', 'WHY: gold\nDO NOW: Recall and buy.', 200)
        self.advise(session, 'note', 'the plan', 5, type='game_plan')
        if end:
            self.request('/api/events', {'kind': 'game_end', 'sessionId': session, 'data': {'reason': 'restart'}})

    def test_calls_are_listed_marked_changed_and_cleared(self):
        self.play('one')
        _, body = self.request('/api/advice/marks')
        self.assertEqual([(c['kind'], c['text'], c['detector'], c['mark']) for c in body['calls']],
                         [('coach', 'Recall and buy.', None, None),
                          ('alert', 'Enemy Dragon at 6:00.', 'dragon_spawn', None)])
        alert = body['calls'][1]['id']
        for mark in ('right', 'late', None):
            status, _ = self.request('/api/advice/mark', {'adviceId': alert, 'mark': mark})
            self.assertEqual(status, 200)
            timeline.init_db()  # a restart keeps it
            self.assertEqual(self.request('/api/advice/marks')[1]['calls'][1]['mark'], mark)

    def test_bad_marks_change_nothing(self):
        self.play('one')
        call = self.request('/api/advice/marks')[1]['calls'][0]['id']
        for payload in ({'adviceId': call, 'mark': 'great'}, {'adviceId': call}, {'adviceId': True, 'mark': 'right'},
                        {'adviceId': call, 'mark': ['right']}):
            self.assertEqual(self.request('/api/advice/mark', payload)[0], 400)
        self.assertEqual(self.request('/api/advice/mark', {'adviceId': 999, 'mark': 'right'})[0], 404)
        self.assertEqual(self.request('/api/advice/marks?gameId=x')[0], 400)
        self.assertIsNone(self.request('/api/advice/marks')[1]['calls'][0]['mark'])

    def test_games_can_be_paged_and_a_running_game_is_left_out(self):
        self.assertEqual(self.request('/api/advice/marks')[1]['calls'], [])
        self.play('one')
        self.play('two')
        self.play('three', end=False)
        newest = self.request('/api/advice/marks')[1]
        self.assertIsNone(newest['nextId'])
        older = self.request('/api/advice/marks?gameId=%d' % newest['previousId'])[1]
        self.assertEqual((older['previousId'], older['nextId']), (None, newest['gameId']))

    def test_a_restarted_coach_is_still_one_game(self):
        self.play('one')
        self.play('one')
        body = self.request('/api/advice/marks')[1]
        self.assertEqual(len(body['calls']), 4)
        self.assertIsNone(body['previousId'])

    def test_missed_play_note_is_kept_per_game(self):
        self.play('one')
        game = self.request('/api/advice/marks')[1]['gameId']
        self.assertEqual(self.request('/api/advice/missed', {'gameId': game, 'text': ' Free Dragon at 14:20 '})[0], 200)
        self.assertEqual(self.request('/api/advice/marks')[1]['missed'], 'Free Dragon at 14:20')
        self.assertEqual(self.request('/api/advice/missed', {'gameId': game, 'text': 'x' * 501})[0], 400)
        self.assertEqual(self.request('/api/advice/missed', {'gameId': 999, 'text': 'x'})[0], 404)
        self.request('/api/advice/missed', {'gameId': game, 'text': ''})
        self.assertEqual(self.request('/api/advice/marks')[1]['missed'], '')

    def test_alerts_do_not_push_ai_advice_out_of_the_history(self):
        self.play('one', end=False)
        recent = timeline.recent(50)
        self.assertEqual({a['kind'] for a in recent['history'] + recent['advice']}, {'coach', 'note'})

    def test_app_version_is_saved_with_the_game(self):
        self.play('one', end=False)
        row = timeline.latest_events(('game_start',))[0]
        self.assertEqual(json.loads(row['json'])['appVersion'], updater.app_version())

    def test_autocoach_saves_each_published_alert(self):
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'AutoCoach.ps1')
        with open(path, encoding='utf-8-sig') as f:
            block = f.read().split('if ($localAlert) {', 1)[1].split('Update-Workers', 1)[0]
        self.assertLess(block.index('Publish-Record'), block.index("-AdviceKind 'alert'"))


if __name__ == '__main__':
    unittest.main()
