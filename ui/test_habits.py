"""Habit tracking, the in-game goal, mode timers, the game summary and asset refresh."""

import json
import os
import tempfile
import unittest
from unittest import mock

from ui import habits, server, timeline


def play(number, deaths=(), minutes=25, mode='CLASSIC', cs=None, role='MIDDLE', end=True, map_number=11, first=1):
    """Record one game the way AutoCoach does. deaths: (t, gold, objectiveIn)."""
    session = 'game-%d' % number
    start = 1700000000.0 + number * 10000
    timeline.record_event('game_start', 'start', champ='Ahri', mode=mode, map_number=map_number,
                          session_id=session, at=start)
    timeline.record_coverage('start', session_id=session, at=start)
    for minute in range(first, minutes + 1):
        count = minute * 7 if cs is None else cs(minute)
        timeline.record_event('heartbeat', habits.SAMPLE_LABEL, {'cs': count, 'role': role},
                              t_game=minute * 60, session_id=session)
    for t, gold, objective_in in deaths:
        timeline.record_event('death', 'died', {'gold': gold, 'objectiveIn': objective_in},
                              t_game=t, session_id=session)
    timeline.record_coverage('stop', session_id=session, at=start + minutes * 60)
    if end:
        timeline.record_event('game_end', 'end', session_id=session, at=start + minutes * 60)
    return session


class HabitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        timeline.configure(os.path.join(self.tmp.name, 'timeline.db'))
        timeline.init_db()
        modes = mock.patch.object(server, 'COACH_MODES_FILE', os.path.join(self.tmp.name, 'coach_modes.json'))
        modes.start()
        self.addCleanup(modes.stop)

    def report(self):
        report = habits.build_habits()
        return report, {h['key']: h for h in report['habits']}

    def test_no_games_reports_nothing_and_no_focus(self):
        report, rows = self.report()
        self.assertTrue(report['ok'])
        self.assertIsNone(report['focus'])
        self.assertFalse(any(h['recurring'] for h in rows.values()))

    def test_watch_list_holds_at_most_two_other_habits(self):
        for n in range(1, 3):
            play(n, [(300, 1800, 30), (400, 100, None)])
        self.assertEqual(self.report()[0]['watch'], [])  # too few games to say anything
        play(3, [(300, 1800, 30), (400, 100, None)])
        report = self.report()[0]
        self.assertEqual(report['focus'], 'gold_on_death')
        self.assertEqual(report['watch'], ['objective_deaths', 'early_deaths'])
        self.assertEqual(server.build_habits()['goal']['key'], 'gold_on_death')

    def add_kills(self, session, kills, taken=()):
        for t, side, actor in kills:
            timeline.record_event('kill', 'k', {'victim': 'x', 'side': side, 'actor': actor, 'target': 'x'},
                                  t_game=t, session_id=session)
        for t in taken:
            timeline.record_event('objective_taken', 'o', {'eventName': 'DragonKill', 'side': 'mine', 'actor': 'Ahri'},
                                  t_game=t, session_id=session)

    def test_pattern_needs_three_games_then_counts_deaths_after_own_kills(self):
        for n in range(1, 4):
            if n == 3:
                self.assertEqual(self.report()[0]['patternMissing'], 'games')
            # Recorded before the game closes, as AutoCoach does.
            session = play(n, [(500, 100, None), (900, 100, None)], end=False)
            self.add_kills(session, [(480, 'mine', 'Ahri'), (880, 'mine', 'Jinx')])
            timeline.record_event('game_end', 'end', session_id=session, at=1700000000.0 + n * 10000 + 1500)
        pattern = self.report()[0]['pattern']
        self.assertEqual((pattern['key'], pattern['hits'], pattern['cases'], pattern['lastGame']), ('after_kill', 3, 6, 1))
        self.assertEqual([m['hit'] for m in pattern['games'][0]['marks']], [True, False])
        self.assertFalse(any(k.startswith('_') for k in pattern))

    def test_pattern_ignores_games_recorded_without_sides(self):
        for n in range(1, 5):
            play(n, [(500, 100, None), (900, 100, None)])
        report = self.report()[0]
        self.assertIsNone(report['pattern'])
        self.assertEqual(report['patternMissing'], 'none')

    def test_won_fights_without_reward(self):
        game = {'sides': True, 'taken': [690], 'kills': [
            {'t': t, 'side': 'mine', 'actor': 'Ahri'} for t in (600, 620, 1000, 1010, 1300)]}
        self.assertEqual(habits._no_payoff(game), [(600, False), (1000, True)])

    def test_death_chain_and_danger_window(self):
        for n in range(1, 6):
            play(n, [(730, 100, None), (800, 100, None)])
        games = habits.load_games(timeline._read_connect())[0]
        self.assertEqual(habits._death_chain(games[0]), [(730, False), (800, True)])
        window = habits._danger_window(games)
        self.assertEqual((window['hits'], window['cases']), (5, 5))
        self.assertIsNone(habits._danger_window(games[:4]))

    def test_two_games_are_not_a_habit_but_three_are(self):
        for n in range(1, 3):
            play(n, [(700, 1800, None)])
        self.assertIsNone(self.report()[0]['focus'])
        play(3, [(700, 1800, None)])
        report, rows = self.report()
        self.assertEqual(report['focus'], 'gold_on_death')
        self.assertIn('3 of your last 3', rows['gold_on_death']['evidence'])

    def test_missing_gold_is_unknown_not_clean(self):
        for n in range(1, 5):
            play(n, [(700, None, None)])
        self.assertEqual(self.report()[1]['gold_on_death']['games'], 0)

    def test_three_clean_games_retire_the_habit(self):
        for n in range(1, 4):
            play(n, [(700, 1800, None)])
        for n in range(4, 7):
            play(n, [(700, 200, None)])
        report, rows = self.report()
        self.assertEqual(rows['gold_on_death']['cleanStreak'], 3)
        self.assertNotEqual(report['focus'], 'gold_on_death')

    def test_other_modes_short_and_open_games_are_ignored(self):
        play(1, [(200, 1800, None)], mode='ARAM', map_number=12)
        play(2, [(200, 1800, None)], minutes=7)
        play(4, [(200, 1800, None)], mode='URF')
        play(3, [(200, 1800, None)], end=False)
        self.assertEqual(self.report()[0]['games'], 0)

    def test_a_game_joined_late_is_not_judged(self):
        play(1, first=14)
        report = self.report()[0]
        self.assertEqual((report['games'], report['skipped']), (0, 1))

    def test_objective_deaths_and_early_deaths(self):
        for n in range(1, 4):
            play(n, [(250, 100, 45), (400, 100, 200)])
        rows = self.report()[1]
        self.assertEqual(rows['objective_deaths']['hits'], 3)
        self.assertEqual(rows['early_deaths']['hits'], 3)

    def test_cs_drop_only_counts_for_lane_roles(self):
        falling = lambda m: m * 8 if m <= 14 else 112 + (m - 14) * 4
        play(1, cs=falling)
        play(2, cs=falling, role='JUNGLE')
        row = self.report()[1]['cs_dropoff']
        self.assertEqual((row['games'], row['hits']), (1, 1))

    def test_focus_modes(self):
        empty = {'focus': None, 'habits': []}
        self.assertIsNone(habits.choose_focus(empty, 'auto'))
        self.assertIsNone(habits.choose_focus(empty, 'off'))
        self.assertEqual(habits.choose_focus(empty, 'on')['source'], 'starter')

    def test_progress_states(self):
        game = {'deaths': [{'t': 200, 'gold': 1500, 'objectiveIn': 30, 'tracked': True}], 'samples': []}
        none = {'deaths': [], 'samples': []}
        self.assertEqual(habits.progress('gold_on_death', none, 500, gold=1400)[0], 'watch')
        self.assertEqual(habits.progress('gold_on_death', none, 500, gold=1400, dead=True)[0], 'good')
        self.assertEqual(habits.progress('gold_on_death', game, 500, gold=10)[0], 'missed')
        self.assertEqual(habits.progress('early_deaths', game, 500)[0], 'watch')
        self.assertEqual(habits.progress('early_deaths', game, 700)[0], 'good')
        self.assertEqual(habits.progress('objective_deaths', game, 700)[0], 'missed')
        self.assertEqual(habits.progress('many_deaths', None, 700, deaths=6)[0], 'missed')
        for key in habits.BY_KEY:
            self.assertEqual(len(habits.progress(key, None, 100)), 2)

    def test_focus_endpoint_uses_history_and_the_open_game(self):
        for n in range(1, 4):
            play(n, [(700, 1800, None)])
        session = play(9, [(300, 1500, None)], minutes=6, end=False)
        state = {'status': 'live', 'sessionId': session, 'time': 400,
                 'myTeam': [{'me': True, 'gold': 100, 'dead': False, 'd': 1}]}
        focus = server.build_focus(state)['focus']
        self.assertEqual((focus['key'], focus['source'], focus['state']), ('gold_on_death', 'history', 'missed'))
        self.assertIsNone(server.build_focus({'status': 'no_game'})['focus'])
        server.write_coach_modes({'learning': 'off'})
        self.assertIsNone(server.build_focus(state)['focus'])

    def test_habit_cache_refreshes_after_another_game(self):
        play(1)
        self.assertEqual(server.build_habits()['games'], 1)
        play(2)
        self.assertEqual(server.build_habits()['games'], 2)

    def test_progress_samples_stay_out_of_the_timeline_list(self):
        play(1, [(700, 100, None)], end=False)
        kinds = [e['kind'] for e in timeline.recent(100)['events']]
        self.assertIn('death', kinds)
        self.assertNotIn('heartbeat', kinds)

    def test_modes_validate_quiet_and_learning(self):
        self.assertEqual(server.read_coach_modes()['modes']['learning'], 'auto')
        saved = server.write_coach_modes({'quiet': True, 'learning': 'on'})['modes']
        self.assertTrue(saved['quiet'])
        self.assertIsNone(server._coach_action(0, None))
        for bad in ({'learning': 'maybe'}, {'quiet': 'yes'}):
            with self.assertRaises(ValueError):
                server.write_coach_modes(bad)


class GameSummaryTests(unittest.TestCase):
    def timers(self, drakes=(), barons=()):
        return server.objective_timers(list(drakes), list(barons))

    def drake(self, t, team='ORDER', kind='Fire'):
        return {'t': t, 'team': team, 'type': kind}

    def test_objective_timers(self):
        got = self.timers()
        self.assertEqual((got['dragonNext'], got['baronNext']), (300, 1200))
        soul = self.timers(drakes=[self.drake(t) for t in (300, 600, 900, 1200)])
        self.assertEqual((soul['elderNext'], soul['dragonNext']), (True, 1560))
        elder = self.timers([self.drake(1600, kind='Elder')], [{'t': 1300}])
        self.assertEqual((elder['dragonNext'], elder['baronNext']), (1960, 1660))

    def player(self, **extra):
        row = {'champ': 'Ahri', 'pos': 'MIDDLE', 'k': 1, 'd': 0, 'cs': 50, 'level': 6, 'value': 1000,
               'dead': False, 'respawn': 0}
        row.update(extra)
        return row

    def test_objective_reminder_rounds_the_spawn_clock(self):
        text = server.objective_text({'t_game': 645.9996, 'json': '{"kind": "baron", "secondsLeft": 74}'})
        self.assertIn('12:00', text)

    def test_summary(self):
        me = self.player()
        foe = self.player(champ='Zed', cs=62, level=7, value=1500, dead=True, respawn=14.0, k=2)
        got = server.game_summary(me, [me], [foe], 600)
        self.assertEqual(got['opponent'], {'champ': 'Zed', 'csDiff': -12, 'levelDiff': -1, 'itemGoldDiff': -500})
        self.assertEqual((got['down'], got['enemyBackAt']), ({'mine': 0, 'enemy': 1}, 614.0))

    def test_summary_without_lanes_or_values(self):
        me = self.player(pos='', value=None)
        got = server.game_summary(me, [me], [self.player(pos='')], None)
        self.assertIsNone(got['opponent'])
        self.assertIsNone(got['itemGoldDiff'])
        self.assertIsNone(server.game_summary(None, [], [], 0)['opponent'])

    def seen(self, *events, **jungler):
        row = self.player(champ='Lee Sin', pos='JUNGLE', name='Foe#EUW', **jungler)
        players = [{'riotId': 'A2#EUW', 'riotIdGameName': 'A2', 'championName': 'Ahri'}]
        return server.jungler_last_seen(players, list(events), [row, self.player()], 400)

    def event(self, kind, t, killer='Foe', **extra):
        return dict({'EventName': kind, 'EventTime': t, 'KillerName': killer}, **extra)

    def test_enemy_jungler_last_seen(self):
        self.assertIsNone(self.seen())
        self.assertIsNone(self.seen(self.event('ChampionKill', 100, 'Other', VictimName='A2')))
        got = self.seen(self.event('ChampionKill', 100, 'Other', VictimName='A2', Assisters=['Foe']))
        self.assertEqual((got['t'], got['what'], got['dead']), (100, 'kill on Ahri', False))
        got = self.seen(self.event('DragonKill', 320), self.event('ChampionKill', 100, VictimName='A2'))
        self.assertEqual((got['t'], got['what']), (320, 'Dragon'))
        # The side of a side-lane tower is not certain from its name.
        self.assertEqual(self.seen(self.event('TurretKilled', 90, TurretKilled='Turret_T1_L_03_A'))['what'], 'side lane tower')
        self.assertEqual(self.seen(self.event('TurretKilled', 90, TurretKilled='Turret_TOrder_L1_P3_1'))['what'], 'mid tower')
        got = self.seen(self.event('ChampionKill', 390, 'A2', VictimName='Foe'), dead=True, respawn=20.0)
        self.assertEqual((got['what'], got['backAt']), ('died', 420))
        self.assertIsNone(self.seen(self.event('DragonKill', 500)))
        self.assertIsNone(server.jungler_last_seen([], [], [self.player()], 400))


class AssetRefreshTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.calls = []
        self.latest = '16.20.1'
        self.have = {'champion': {'version': '16.19.1'}, 'item': {'version': '16.19.1'}}
        for name, value in (('ASSET_CHECK_FILE', os.path.join(tmp.name, 'asset_check.json')),
                            ('_try_catalog', lambda path, kind: self.have[kind]),
                            ('_fetch_latest_version', self.fetch), ('_download_asset', self.download)):
            patch = mock.patch.object(server, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def fetch(self):
        self.calls.append('version')
        return self.latest

    def download(self, kind, path, version):
        self.calls.append(kind)
        if self.latest == 'broken':
            raise OSError('offline')
        self.have[kind] = {'version': version}

    def test_new_patch_replaces_catalogs_once(self):
        server.ensure_assets(now=1000)
        self.assertEqual(self.calls, ['version', 'champion', 'item'])
        server.ensure_assets(now=2000)
        self.assertEqual(len(self.calls), 3)
        server.ensure_assets(now=1000 + server.ASSET_CHECK_SEC + 1)
        self.assertEqual(self.calls[3:], ['version'])

    def test_failures_keep_the_old_catalog_and_retry(self):
        self.latest = 'broken'
        server.ensure_assets(now=1000)
        self.assertEqual(self.have['item']['version'], '16.19.1')
        server.ensure_assets(now=1001)
        self.assertEqual(self.calls.count('version'), 2)
        self.latest = None
        server.ensure_assets(now=1002)
        self.assertFalse(os.path.exists(server.ASSET_CHECK_FILE))


if __name__ == '__main__':
    unittest.main()
