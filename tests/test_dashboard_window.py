from pathlib import Path
import re
import sys
import tempfile
import threading
import types
import unittest
from unittest import mock

from tools import dashboard_window
from tools.dashboard_window import DashboardBridge, DashboardWindow, fit_geometry

AREAS = [(0, 0, 2560, 1400), (2560, 0, 1920, 1040)]
ROOT = Path(__file__).resolve().parents[1]


class GeometryTests(unittest.TestCase):
    def test_first_window_is_centred_and_scaled(self):
        place = fit_geometry(None, AREAS, 1.5)
        self.assertEqual(place, {"x": 320, "y": 85, "width": 1920, "height": 1230, "maximized": False})

    def test_saved_window_returns_to_its_display(self):
        saved = {"x": 2700, "y": 50, "width": 1000, "height": 700, "maximized": True}
        self.assertEqual(fit_geometry(saved, AREAS), saved)

    def test_window_on_a_removed_display_moves_to_the_primary(self):
        saved = {"x": 2700, "y": 50, "width": 1000, "height": 700}
        place = fit_geometry(saved, AREAS[:1])
        self.assertEqual((place["x"], place["y"], place["width"]), (780, 350, 1000))

    def test_window_never_exceeds_the_work_area(self):
        place = fit_geometry({"x": -50, "y": 900, "width": 9000, "height": 600}, [(0, 0, 1280, 680)])
        self.assertEqual((place["x"], place["y"], place["width"], place["height"]), (0, 40, 1280, 600))

    def test_saved_file_round_trips_and_bad_files_are_ignored(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertIsNone(dashboard_window.load_geometry(folder))
            saved = {"x": 1, "y": 2, "width": 900, "height": 700, "maximized": False}
            dashboard_window.save_geometry(folder, saved)
            self.assertEqual(dashboard_window.load_geometry(folder), saved)
            for bad in ("{", "[]", '{"x": 1}', '{"x":0,"y":0,"width":0,"height":5}'):
                (Path(folder) / dashboard_window.GEOMETRY_FILE).write_text(bad, encoding="utf-8")
                self.assertIsNone(dashboard_window.load_geometry(folder))


class LifecycleTests(unittest.TestCase):
    def make(self, renderer="edgechromium", timeout=30.0, **kwargs):
        """A window whose GUI work is collected in self.queue instead of running."""
        self.queue, self.browser = [], mock.Mock()
        fake = types.ModuleType("webview")
        fake.renderer, fake.create_window = renderer, mock.Mock()
        patcher = mock.patch.dict(sys.modules, {"webview": fake})
        patcher.start()
        self.addCleanup(patcher.stop)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        window = DashboardWindow("http://127.0.0.1:1", folder.name,
                                 lambda callback, *args: self.queue.append((callback, args)) or True,
                                 self.browser, mock.Mock(), timeout=timeout, **kwargs)
        self.addCleanup(window._settle)
        return window

    def run_queue(self):
        while self.queue:
            callback, args = self.queue.pop(0)
            callback(*args)

    def test_browser_opens_once_when_webview2_is_missing(self):
        window = self.make(renderer="mshtml")
        window.open()
        self.run_queue()
        self.browser.assert_called_once_with()
        window.open()  # later requests go straight to the browser
        self.assertEqual(self.queue, [])
        self.assertEqual(self.browser.call_count, 2)

    def test_browser_opens_when_the_window_never_reports_back(self):
        window = self.make(timeout=0.05)
        opened = threading.Event()
        self.browser.side_effect = opened.set
        window.open()
        self.assertTrue(opened.wait(5))
        self.assertTrue(window.unavailable)
        self.run_queue()  # the late GUI callback must not open a second dashboard
        sys.modules["webview"].create_window.assert_not_called()

    def test_failure_without_a_waiting_user_opens_nothing(self):
        window = self.make()
        window.fail("WebView2 could not start")
        self.browser.assert_not_called()

    def test_failed_initialization_closes_the_window_and_uses_the_browser(self):
        window = self.make()
        window.open()
        self.queue.clear()
        window.window = mock.Mock()
        window._on_initialized(None, types.SimpleNamespace(IsSuccess=False, InitializationException="x"))
        self.run_queue()
        window.window.native.Close.assert_called_once_with()
        self.browser.assert_called_once_with()

    def test_launch_during_a_match_waits_for_its_end(self):
        window = self.make()
        window.open = mock.Mock()
        window.game_changed(True)
        window.open_at_launch()
        window.open.assert_not_called()
        window.game_changed(None)  # unknown is not "over"
        window.open.assert_not_called()
        window.game_changed(False)
        window.open.assert_called_once_with(page="review", focus=False)
        window.game_changed(False)
        window.open.assert_called_once()

    def test_window_hides_for_a_match_and_returns_only_if_it_was_open(self):
        window = self.make()
        window.open = mock.Mock()
        window.game_changed(False)
        window.game_changed(True)
        self.run_queue()
        window.game_changed(False)
        window.open.assert_not_called()  # closed before the match: stays closed

        native = mock.Mock(Visible=True)
        native.webview.CoreWebView2 = None
        window.window = types.SimpleNamespace(native=native)
        window.game_changed(True)
        self.run_queue()
        native.Hide.assert_called_once_with()
        self.assertFalse(native.webview.Visible)
        window.game_changed(False)
        window.open.assert_called_once_with(page="review", focus=False)

    def test_quit_refuses_new_windows(self):
        window = self.make()
        window.shutdown_ui()
        window.open()
        self.assertEqual(self.queue, [])
        self.browser.assert_not_called()

    def test_bridge_exposes_only_the_edit_action(self):
        edit = mock.Mock()
        bridge = DashboardBridge(edit)
        self.assertEqual([name for name in vars(bridge) if not name.startswith("_")], [])
        self.assertTrue(bridge.edit_overlay())
        edit.assert_called_once_with()


class PageTests(unittest.TestCase):
    def test_page_works_with_the_window(self):
        html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
        self.assertIn("function setMode(mode)", html)
        self.assertIn("setMode(location.hash.slice(1))", html)
        self.assertIn("api.edit_overlay()", html)
        # Alerts with sound keep polling while hidden; the rest waits.
        for name in ("pollGame", "pollAction", "pollCoach", "pollDeath"):
            self.assertRegex(html, r"scheduleLoop\(%s, \d+, true\)" % name)
        self.assertRegex(html, r"scheduleLoop\(pollTimeline, \d+\)")

    def test_icon_stylesheets_do_not_block_the_first_paint(self):
        html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
        for tag in re.findall(r'<link rel="stylesheet"[^>]*>', html):
            self.assertIn('media="print"', tag)

    def test_starting_with_windows_stays_in_the_tray(self):
        script = (ROOT / "packaging" / "LeagueHelper.iss").read_text(encoding="utf-8")
        run_key = next(line for line in script.splitlines() if "CurrentVersion\\Run" in line)
        self.assertIn('LeagueHelper.exe"" --startup"', run_key)


if __name__ == "__main__":
    unittest.main()
