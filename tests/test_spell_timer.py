"""The spell timer window's behaviour, without Windows. Needs Pillow (desktop only)."""
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

try:
    from PIL import Image
    from tools import spell_timer
except ImportError:
    spell_timer = None
from tools import desktop_app
from ui import spelltimer


class FakeWindow:
    def __init__(self, title, on_mouse):
        self.title, self.on_mouse, self.visible, self.position, self.image = title, on_mouse, False, (0, 0), None

    def show(self, image, position):
        self.visible, self.image, self.position = True, image, tuple(position)

    def move(self, position):
        self.position = tuple(position)

    def hide(self):
        self.visible = False

    def capture(self):
        pass

    release = raise_up = capture


GAME = {'status': 'live', 'sessionId': 's1', 'time': 900.0, 'assetVersion': None, 'enemyTeam': [
    {'champ': 'Pantheon', 'key': 'Pantheon', 'pos': 'MIDDLE', 'level': 9, 'spells': ['Flash', 'Ignite'],
     'spellIds': ['SummonerFlash', 'SummonerDot'], 'treeIds': [8000, 8300], 'spellHaste': 0},
    {'champ': 'Lee Sin', 'key': 'LeeSin', 'pos': 'JUNGLE', 'level': 9, 'spells': ['Flash', 'Smite'],
     'spellIds': ['SummonerFlash', 'SummonerSmite'], 'treeIds': [8000, 8100], 'spellHaste': 0}]}
FLASH = ('Pantheon', 'SummonerFlash')


@unittest.skipIf(spell_timer is None, 'Pillow is not installed')
class AppTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.cursor = (0, 0)
        self.settings = {**spelltimer.DEFAULTS, 'enabled': True, 'chatArea': [0, 0, 400, 200]}
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        watcher = SimpleNamespace(area=None, state='ok', message='')
        self.app = spell_timer.SpellTimerApp(None, spell_timer.Art(folder.name), FakeWindow, watcher,
                                             lambda: (0, 0, 1920, 1080), now=lambda: self.now)
        self.app._cursor = lambda: self.cursor
        self.update()

    def update(self, game=GAME, preview=False):
        self.app.apply({'settings': self.settings, 'preview': preview}, game)
        self.app.draw()

    def press(self, action, button='down', spell=None, champ=None):
        box = next(h[0] for h in self.app._hits if h[1] == action and (spell is None or h[3] == spell)
                   and (champ is None or h[2]['key'] == champ))
        self.app.panel.on_mouse(button, box[0] + 3, box[1] + 3)

    def test_click_starts_and_right_click_clears(self):
        self.press('spell', spell='SummonerFlash', champ='Pantheon')
        self.assertEqual(self.app.timers.ends[FLASH], 1200.0)
        self.press('spell', 'right', 'SummonerFlash', 'Pantheon')
        self.assertEqual(self.app.timers.ends, {})

    def late(self, seconds):
        box = next(h[0] for h in self.app._late_hits if h[3] == seconds)
        self.app.late.on_mouse('down', box[0] + 3, box[1] + 3)

    def test_late_click_buttons(self):
        self.press('spell', spell='SummonerFlash', champ='Pantheon')
        self.assertTrue(self.app.late.visible)
        self.late(10)
        self.late(5)
        self.assertEqual(self.app.timers.ends[FLASH], 1185.0)
        self.now += 7
        self.app.draw()
        self.assertFalse(self.app.late.visible)
        self.press('spell', spell='SummonerFlash', champ='Pantheon')
        self.assertTrue(self.app.late.visible)
        self.assertEqual(self.app.timers.ends[FLASH], 1185.0)
        self.press('spell', 'right', 'SummonerFlash', 'Pantheon')
        self.assertFalse(self.app.late.visible)

    def test_ultimates_only_with_their_own_switch(self):
        self.app.art.ultimates = {'Pantheon': ([180.0, 165.0, 150.0], 'PantheonR')}
        line = '14:59 Bob (Lux): Pantheon used R'
        self.update()
        self.app.on_chat([line])
        self.assertEqual(self.app.timers.ends, {})
        self.settings['ultimates'] = True
        self.app.reader.restart()
        self.update()
        self.app.on_chat([line])
        self.assertEqual(self.app.timers.ends, {('Pantheon', 'Ultimate'): 899 + 180})
        self.app.draw()
        self.press('spell', 'right', 'Ultimate', 'Pantheon')
        self.press('spell', spell='Ultimate', champ='Pantheon')
        self.assertEqual(self.app.timers.ends, {('Pantheon', 'Ultimate'): 1080})
        self.settings['ultimates'] = False
        self.update()
        self.assertEqual(self.app.timers.ends, {})
        self.assertFalse(any(h[3] == 'Ultimate' for h in self.app._hits))

    def test_a_click_uses_the_newest_boots(self):
        enemy = {**GAME['enemyTeam'][0], 'spellHaste': 10}
        self.update({**GAME, 'enemyTeam': [enemy, GAME['enemyTeam'][1]]})
        self.press('spell', spell='SummonerFlash', champ='Pantheon')
        self.assertEqual(self.app.timers.ends[FLASH], 900 + 273)

    def test_smite_is_not_shown_and_cosmic_only_where_possible(self):
        self.assertEqual(sum(h[1] == 'spell' for h in self.app._hits), 3)
        self.assertEqual([h[2]['key'] for h in self.app._hits if h[1] == 'cosmic'], ['Pantheon'])

    def test_clear_ping_starts_from_its_time_and_unclear_ping_asks(self):
        self.app.on_chat(['14:57 Bob (Lux): Pantheon Flash', '14:58 Bob (Lux): Leo Son Flosh'])
        self.assertEqual(self.app.timers.ends[FLASH], 897 + 300)
        self.app.draw()
        self.assertTrue(self.app.question.visible)
        hit = next(h for h in self.app._question_hits if h[1] == 'choose')
        self.app.question.on_mouse('down', hit[0][0] + 1, hit[0][1] + 1)
        self.assertEqual(self.app.timers.ends[('LeeSin', 'SummonerFlash')], 898 + 300)
        self.assertFalse(self.app.question.visible)

    def test_question_leaves_by_itself_and_can_be_switched_off(self):
        self.app.on_chat(['14:58 Bob (Lux): Leo Son Flosh'])
        self.app.draw()
        self.now += 11
        self.app.draw()
        self.assertFalse(self.app.question.visible)
        self.assertEqual(self.app.timers.ends, {})
        self.settings['ask'] = False
        self.update({**GAME, 'time': 911.0})
        self.app.on_chat(['15:10 Bob (Lux): Panthoan Flosh'])
        self.assertIsNone(self.app.prompt)

    def test_dragging_saves_the_place(self):
        # A fast mouse has already left the spot when the press is handled.
        self.cursor = (self.app.panel.position[0] + 40, self.app.panel.position[1] + 40)
        self.press('drag')
        self.cursor = (303, 203)
        self.app.panel.on_mouse('move', 43, 43)
        self.assertEqual(self.app.panel.position, (300, 200))
        self.app.panel.on_mouse('up', 3, 3)
        self.assertEqual(self.app.outbox.get_nowait(), {'x': 300, 'y': 200})

    def test_choosing_the_chat_area(self):
        self.settings['chatArea'] = None
        self.update()
        self.assertIsNone(self.app.watcher.area)
        self.press('area')
        self.assertFalse(self.app.panel.visible)
        for event, x, y in (('down', 10, 700), ('move', 400, 900), ('up', 500, 950)):
            self.app.picker.on_mouse(event, x, y)
        self.assertEqual(self.app.outbox.get_nowait(), {'chatArea': [10, 700, 500, 950]})
        self.assertFalse(self.app.picker.visible)

    def test_short_gap_keeps_timers_and_game_end_or_new_game_clears_them(self):
        self.press('spell', spell='SummonerFlash', champ='Pantheon')
        self.update({'status': 'api_error'})
        self.assertIn(FLASH, self.app.timers.ends)
        self.update({**GAME, 'sessionId': 's2'})
        self.assertEqual(self.app.timers.ends, {})
        self.update({'status': 'no_game'})
        self.assertFalse(self.app.panel.visible)
        self.assertIsNone(self.app.watcher.area)

    def test_preview_never_reads_the_screen(self):
        self.update({'status': 'no_game'}, preview=True)
        self.assertTrue(self.app.panel.visible)
        self.assertIsNone(self.app.watcher.area)

    def test_switched_off_shows_nothing(self):
        self.settings['enabled'] = False
        self.update()
        self.assertFalse(self.app.panel.visible)
        self.assertIsNone(self.app.watcher.area)


@unittest.skipIf(spell_timer is None, 'Pillow is not installed')
class WatcherTests(unittest.TestCase):
    def watcher(self, image, in_front=True):
        self.emitted = []
        self.grab = mock.Mock(return_value=image)
        watcher = spell_timer.ChatWatcher(self.emitted.append, self.grab, lambda _: ['line'], lambda: in_front)
        watcher.area = [0, 0, 200, 100]
        return watcher

    def test_reads_only_while_league_is_in_front(self):
        image = Image.linear_gradient('L')
        self.watcher(image, in_front=False).step()
        self.grab.assert_not_called()
        self.watcher(image).step()
        self.assertEqual(self.emitted, [('chat', ['line'])])

    def test_black_capture_is_explained(self):
        watcher = self.watcher(Image.new('RGB', (200, 100)))
        for _ in range(5):
            watcher.step()
        self.assertIn('Borderless', watcher.message)


class SupervisorTests(unittest.TestCase):
    def test_process_follows_the_setting_and_does_not_restart_forever(self):
        with tempfile.TemporaryDirectory() as folder:
            started = []

            def spawn(command, **_):
                started.append(command)
                return SimpleNamespace(pid=1, poll=lambda: 1)   # ends at once

            supervisor = desktop_app.DesktopSupervisor(folder, folder, 7777, process_factory=spawn, logger=mock.Mock())
            supervisor._assign_job = lambda *_: None
            supervisor.sync_spell_timer()
            self.assertEqual(started, [])
            path = supervisor.data_dir / spelltimer.SETTINGS_FILE
            path.write_text('{"enabled": true}')
            for _ in range(6):
                supervisor.sync_spell_timer()
            self.assertEqual(len(started), desktop_app.SPELL_TIMER_MAX_STARTS)
            self.assertEqual(started[0][-1], '--spell-timer')
            path.write_text('{"enabled": false}')
            supervisor.sync_spell_timer()
            self.assertIsNone(supervisor.spell_process)


if __name__ == '__main__':
    unittest.main()
