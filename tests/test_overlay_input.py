"""Shortcut key states and the experience bar, without Windows."""
import threading
import unittest
from unittest import mock

try:
    from PIL import Image, ImageDraw
except ImportError:
    Image = None

from tools import desktop_app, game_keys, xp_reader

F11 = 0x7A


class KeyTests(unittest.TestCase):
    def run_keys(self, *steps):
        keys, out = set(), []
        watch = game_keys.KeyWatch(lambda code: code in keys)
        for now, held in steps:
            keys.clear()
            keys.update(held)
            out.append(watch.step(now))
        return out

    def test_one_press_is_one_action(self):
        combo = {game_keys.CTRL, game_keys.SHIFT, F11}
        self.assertEqual(self.run_keys((0, ()), (.03, combo), (.06, combo), (.09, ()), (.12, combo)),
                         [[], ["edit"], [], [], ["edit"]])

    def test_keys_held_when_the_game_starts_do_nothing(self):
        combo = {game_keys.CTRL, game_keys.SHIFT, F11}
        self.assertEqual(self.run_keys((0, combo), (.03, combo)), [[], []])

    def test_hold_and_release(self):
        held = {game_keys.CTRL, game_keys.LEFT_ALT}
        self.assertEqual(self.run_keys((0, held), (.1, held), (.25, held), (.3, held), (.35, {game_keys.CTRL})),
                         [[], [], ["hold"], [], ["release"]])
        self.assertEqual(self.run_keys((0, held), (.1, ()), (.3, held)), [[], [], []], "a short press is ignored")
        self.assertEqual(self.run_keys((0, {game_keys.CTRL, 0xA5}), (1, {game_keys.CTRL, 0xA5})), [[], []], "AltGr is ignored")

    def test_leaving_the_game_releases_the_cards(self):
        stop, acts, clock = threading.Event(), [], iter([0.0, 1.0, 2.0])
        states = iter([True, True, False])

        def active():
            try:
                return next(states)
            except StopIteration:
                stop.set()
                return False
        with mock.patch.object(game_keys.time, "monotonic", lambda: next(clock)):
            game_keys.watch(stop, active, acts.append, down=lambda c: c in (game_keys.CTRL, game_keys.LEFT_ALT), wait=lambda s: None)
        self.assertEqual(acts, ["hold", "release"])

    def test_both_ways_of_listening_count_once(self):
        now = [10.0]
        once = game_keys.Once(lambda: now[0])
        self.assertTrue(once("edit"))
        self.assertFalse(once("edit"))
        self.assertTrue(once("show"))
        now[0] += 0.5
        self.assertTrue(once("edit"))


class HoldTests(unittest.TestCase):
    def app(self, editing=False, visible=True):
        app = desktop_app.DesktopApplication.__new__(desktop_app.DesktopApplication)
        app._overlay_edit_mode, app._overlay_visible, app._overlay_hold = editing, visible, False
        app.changes = []

        def change(enabled, quick=False):
            app._overlay_edit_mode = enabled
            app.changes.append((enabled, quick))
        app._set_overlay_edit_mode_ui = change
        return app

    def test_hold_moves_cards_and_release_locks_them(self):
        app = self.app()
        app._hold_overlay_edit_ui(True)
        app._hold_overlay_edit_ui(False)
        self.assertEqual(app.changes, [(True, True), (False, True)])

    def test_edit_mode_and_a_hidden_overlay_are_left_alone(self):
        for app in (self.app(editing=True), self.app(visible=False)):
            app._hold_overlay_edit_ui(True)
            app._hold_overlay_edit_ui(False)
            self.assertEqual(app.changes, [])

    def test_the_shortcut_during_hold_keeps_edit_mode(self):
        app = self.app()
        app._hold_overlay_edit_ui(True)
        app._toggle_overlay_edit_mode_ui()
        app._hold_overlay_edit_ui(False)
        self.assertTrue(app._overlay_edit_mode)

    def test_moving_does_not_take_the_focus_from_league(self):
        style = desktop_app.overlay_extended_style(0, interactive=True, keep_focus=True)
        self.assertTrue(style & 0x08000000)
        self.assertFalse(style & 0x20)


def bar_picture(width, height, scale, share):
    """A picture of the bar as the game would draw it, on a busy background."""
    left, top, right, bottom = xp_reader.region(width, height)
    image = Image.effect_noise((right - left, bottom - top), 60).convert("RGB")
    draw, factor = ImageDraw.Draw(image), height / 1440 * scale
    points = [(width / 2 + x * factor - left, height + y * factor - top) for x, y in reversed(xp_reader.ARC)]
    lengths = [((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2) ** .5 for a, b in zip(points, points[1:])]
    todo = share * sum(lengths)
    for (a, b), length in zip(zip(points, points[1:]), lengths):
        if todo <= 0:
            break
        part = min(1, todo / length)
        draw.line([a, (a[0] + (b[0] - a[0]) * part, a[1] + (b[1] - a[1]) * part)], fill=(140, 30, 200), width=max(2, round(4 * factor)))
        todo -= length
    return image


@unittest.skipIf(Image is None, 'Pillow is not installed')
class ExperienceBarTests(unittest.TestCase):
    def test_reads_the_bar_at_different_screens_and_interface_sizes(self):
        for width, height in ((2560, 1440), (1920, 1080), (3440, 1440), (3840, 2160)):
            for scale in (1.0, 1.25, 1.5):
                reader = xp_reader.Reader()
                for share in (0.5, 0.2, 0.9):
                    got = reader.read(bar_picture(width, height, scale, share), width, height)
                    self.assertIsNotNone(got, (width, height, scale, share))
                    self.assertAlmostEqual(got, share, delta=0.07, msg=str((width, height, scale, share)))
                self.assertLess(reader.read(bar_picture(width, height, scale, 0), width, height), 0.05)

    def test_says_nothing_without_a_bar(self):
        self.assertIsNone(xp_reader.Reader().read(bar_picture(2560, 1440, 1.2, 0), 2560, 1440))
        box = xp_reader.region(2560, 1440)
        purple = Image.new("RGB", (box[2] - box[0], box[3] - box[1]), (140, 30, 200))
        self.assertIsNone(xp_reader.Reader().read(purple, 2560, 1440))

    def test_looks_only_at_the_bar_and_only_with_league_in_front(self):
        boxes, sent = [], []

        def take(box):
            boxes.append(box)
            return bar_picture(2560, 1440, 1.2, .5)
        reader = xp_reader.Reader()
        self.assertIsNone(xp_reader.step(reader, 7777, lambda: None, take, lambda *a: sent.append(a)))
        self.assertEqual((boxes, sent), ([], []))
        xp_reader.step(reader, 7777, lambda: (100, 50, 2560, 1440), take, lambda *a: sent.append(a))
        left, top, right, bottom = boxes[0]
        self.assertLess((right - left) * (bottom - top), 0.02 * 2560 * 1440)
        self.assertEqual(len(sent), 1)


if __name__ == "__main__":
    unittest.main()
