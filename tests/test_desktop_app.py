import ast
import json
import sys
import threading
import types
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from tools import desktop_app


class FakeProcess:
    pid = 1234
    stdout = None

    def __init__(self, code=None):
        self.code = code
        self.terminated = False
        self.killed = False

    def poll(self):
        return self.code

    def wait(self, timeout=None):
        self.code = 0
        return 0

    def terminate(self):
        self.terminated = True
        self.code = 0

    def kill(self):
        self.killed = True
        self.code = 1


class DesktopPathTests(unittest.TestCase):
    def test_port_and_urls_honor_environment(self):
        self.assertEqual(desktop_app.resolve_port({"LEAGUEHELPER_PORT": "8888"}), 8888)
        self.assertEqual(desktop_app.dashboard_url(8888), "http://127.0.0.1:8888")
        self.assertEqual(desktop_app.health_url(8888), "http://127.0.0.1:8888/api/health")

    def test_invalid_port_is_rejected(self):
        for value in ("zero", "0", "65536", "-1"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                desktop_app.resolve_port({"LEAGUEHELPER_PORT": value})

    def test_windows_default_data_dir_and_override(self):
        path = desktop_app.resolve_data_dir(
            {"LOCALAPPDATA": r"C:\Users\Tester\AppData\Local"},
            platform="nt", home=r"C:\Users\Tester"
        )
        # On a POSIX CI runner, pathlib intentionally models the host OS.
        # Assert the selected AppData root and final folder without assuming
        # that the host can instantiate a native WindowsPath.
        self.assertEqual(path.name, "LeagueHelper")
        self.assertIn(r"C:\Users\Tester\AppData\Local", str(path))
        override = desktop_app.resolve_data_dir(
            {"LEAGUEHELPER_DATA_DIR": "/tmp/lh-custom"}, platform="nt"
        )
        self.assertEqual(str(override), str(Path("/tmp/lh-custom").resolve()))

    def test_first_run_seeds_only_missing_configs(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "resources"
            data = Path(temp) / "user-data"
            root.mkdir()
            (root / "build_intent.txt").write_text("default plan", encoding="utf-8")
            (root / "coach_modes.json").write_text('{"triage": false}', encoding="utf-8")
            data.mkdir()
            (data / "build_intent.txt").write_text("my personal plan", encoding="utf-8")

            desktop_app.seed_user_config(root, data)

            self.assertEqual(
                (data / "build_intent.txt").read_text(encoding="utf-8"),
                "my personal plan"
            )
            self.assertEqual(
                json.loads((data / "coach_modes.json").read_text(encoding="utf-8")),
                {"triage": False}
            )


class OverlayNativeStyleTests(unittest.TestCase):
    def test_user_close_hides_overlay_and_cancels_form_close(self):
        app = desktop_app.DesktopApplication.__new__(desktop_app.DesktopApplication)
        app._quit_event = threading.Event()
        app._overlay_visible = True
        app.window = mock.Mock()
        app.supervisor = mock.Mock()

        # pywebview cancels the close only when a handler returns False.
        self.assertIs(app._on_overlay_closing(), False)
        app.window.hide.assert_called_once_with()
        self.assertFalse(app._overlay_visible)

    def test_explicit_quit_allows_native_form_close(self):
        app = desktop_app.DesktopApplication.__new__(desktop_app.DesktopApplication)
        app._quit_event = threading.Event()
        app._quit_event.set()
        app._overlay_visible = True
        app.window = mock.Mock()
        app.supervisor = mock.Mock()

        self.assertIs(app._on_overlay_closing(), True)
        app.window.hide.assert_not_called()
        self.assertTrue(app._overlay_visible)

    def test_user_close_failure_does_not_veto_form_close(self):
        app = desktop_app.DesktopApplication.__new__(desktop_app.DesktopApplication)
        app._quit_event = threading.Event()
        app._overlay_visible = True
        app.window = mock.Mock()
        app.window.hide.side_effect = RuntimeError("hide failed")
        app.supervisor = mock.Mock()

        self.assertIs(app._on_overlay_closing(), True)
        app.supervisor.logger.exception.assert_called_once()

    def test_overlay_is_tool_window_not_taskbar_app_window(self):
        app_window = 0x00040000
        tool_window = 0x00000080
        layered = 0x00080000
        transparent = 0x00000020
        no_activate = 0x08000000
        original = app_window | transparent | no_activate | 0x100
        normal = desktop_app.overlay_extended_style(original, interactive=False)
        self.assertFalse(normal & app_window)
        self.assertTrue(normal & tool_window)
        self.assertTrue(normal & layered)
        self.assertTrue(normal & transparent)
        self.assertTrue(normal & no_activate)
        editing = desktop_app.overlay_extended_style(original, interactive=True)
        self.assertFalse(editing & app_window)
        self.assertTrue(editing & tool_window)
        self.assertFalse(editing & transparent)
        self.assertFalse(editing & no_activate)

    def test_tray_uses_its_own_message_loop_thread(self):
        source = (Path(__file__).resolve().parents[1] / "tools" / "desktop_app.py").read_text(
            encoding="utf-8"
        )
        self.assertIn('target=self.icon.run, name="LeagueHelperTray"', source)
        self.assertNotIn("self.icon.run_detached()", source)

    def test_tray_actions_use_pystray_signature_and_never_block_the_tray(self):
        app = desktop_app.DesktopApplication.__new__(desktop_app.DesktopApplication)
        release, finished = threading.Event(), threading.Event()
        action = app._in_background(lambda: (release.wait(5), finished.set()))
        self.assertEqual(action.__code__.co_argcount, 2)
        action(object(), object())  # returns while the callback is still waiting
        self.assertFalse(finished.is_set())
        release.set()
        self.assertTrue(finished.wait(5))

    def test_tray_is_complete_before_the_backend_starts(self):
        source = (Path(__file__).resolve().parents[1] / "tools" / "desktop_app.py").read_text(encoding="utf-8")
        run = source[source.index("    def run(self):"):]
        self.assertLess(run.index("self.icon = self._make_tray()"), run.index("self.supervisor.start()"))
        self.assertLess(run.index("self._tray_thread.start()"), run.index("self.supervisor.start()"))
        menu = source[source.index("    def _make_tray(self):"):source.index("    def _open_logs_folder")]
        for slow in ("urlopen", "probe_health", "fetch_latest_release", "subprocess"):
            self.assertNotIn(slow, menu)

    def test_tray_menu_contents_shortcuts_and_check_marks(self):
        class Item:
            def __init__(self, text, action, checked=None, enabled=True, default=False):
                self.text, self.action, self.checked, self.enabled = text, action, checked, enabled

        class Menu(tuple):
            SEPARATOR = object()

            def __new__(cls, *items):
                return super().__new__(cls, items)

        fake = types.ModuleType("pystray")
        fake.MenuItem, fake.Menu = Item, Menu
        fake.Icon = type("Icon", (), {"__init__": lambda self, *args: setattr(self, "menu", args[3])})
        app = desktop_app.DesktopApplication.__new__(desktop_app.DesktopApplication)
        app.supervisor = types.SimpleNamespace(
            resources=Path(__file__).resolve().parents[1], logger=mock.Mock())
        app._overlay_visible = app._overlay_wanted = app._overlay_edit_mode = False
        with mock.patch.dict(sys.modules, {"pystray": fake}), \
                mock.patch.object(desktop_app, "create_tray_image"), \
                mock.patch.object(desktop_app, "use_dark_menus") as dark:
            menu = app._make_tray().menu
        dark.assert_called_once()
        items = {item.text.split("\t")[0]: item for item in menu if item is not Menu.SEPARATOR}
        for label, shortcut in (("Show overlay", "F10"), ("Edit overlay layout", "F11"),
                                ("Fold game summary", "F9")):
            self.assertTrue(items[label].text.endswith("\tCtrl+Shift+" + shortcut))
        for label in ("Open dashboard", "Reset overlay layout", "Restart AutoCoach",
                      "Check for Updates", "Quit"):
            self.assertIn(label, items)
        self.assertEqual([item.text for item in items["Troubleshooting"].action],
                         ["Start Debugging Run", "Record Test Result", "Export Debug Bundle",
                          "Open logs folder"])
        self.assertFalse(items["LeagueHelper " + app._app_version()].enabled)
        show = items["Show overlay"]
        self.assertFalse(show.checked(show))
        app._overlay_wanted = True  # waiting for the next match still counts as on
        self.assertTrue(show.checked(show))

    def test_tray_check_marks_are_refreshed_before_the_menu_opens(self):
        calls = []

        class Base:
            def update_menu(self):
                calls.append("rebuild")

            def _on_notify(self, wparam, lparam):
                calls.append("open" if lparam == 0x0205 else "other")

        icon = desktop_app.tray_icon_class(Base)()
        icon._on_notify(0, 0x0205)
        icon._on_notify(0, 0x0200)
        self.assertEqual(calls, ["rebuild", "open", "other"])

    def test_dark_menus_are_skipped_where_windows_does_not_support_them(self):
        old = types.SimpleNamespace(build=17763)
        with mock.patch.object(desktop_app.os, "name", "nt"), \
                mock.patch.object(desktop_app.sys, "getwindowsversion", lambda: old, create=True), \
                mock.patch.object(desktop_app.ctypes, "WinDLL", create=True) as library:
            self.assertFalse(desktop_app.use_dark_menus())
        library.assert_not_called()

    def test_bridge_exposes_no_object_graph_to_pywebview(self):
        bridge = desktop_app.OverlayBridge(mock.Mock())
        self.assertEqual([name for name in vars(bridge) if not name.startswith("_")], [])

    def test_dashboard_request_waits_for_the_server(self):
        app = desktop_app.DesktopApplication.__new__(desktop_app.DesktopApplication)
        app.dashboard, app._backend_ready, app._dashboard_requested = mock.Mock(), False, False
        app._request_dashboard()
        app.dashboard.open.assert_not_called()
        self.assertTrue(app._dashboard_requested)
        app._backend_ready = True
        app._request_dashboard()
        app.dashboard.open.assert_called_once_with()

    def test_ui_actions_are_queued_until_the_native_window_exists(self):
        app = desktop_app.DesktopApplication.__new__(desktop_app.DesktopApplication)
        app._window_lock = threading.RLock()
        app._pending_ui_actions = []
        app.window = types.SimpleNamespace(native=None)
        app.supervisor = types.SimpleNamespace(logger=mock.Mock())
        calls = []
        native = types.SimpleNamespace(
            IsHandleCreated=True, IsDisposed=False, BeginInvoke=mock.Mock()
        )
        system = types.ModuleType("System")
        system.Action = lambda callback: callback

        self.assertTrue(app._dispatch_ui(lambda value: calls.append(value), "queued"))
        self.assertEqual(calls, [])
        self.assertEqual(len(app._pending_ui_actions), 1)

        app.window.native = native
        with mock.patch.dict(sys.modules, {"System": system}):
            self.assertTrue(app._flush_pending_ui_actions())

        native.BeginInvoke.assert_called_once()
        self.assertEqual(app._pending_ui_actions, [])
        native.BeginInvoke.call_args.args[0]()
        self.assertEqual(calls, ["queued"])

    def test_ui_actions_from_tray_thread_use_winforms_begin_invoke(self):
        app = desktop_app.DesktopApplication.__new__(desktop_app.DesktopApplication)
        app._window_lock = threading.RLock()
        app._pending_ui_actions = []
        native = types.SimpleNamespace(
            IsHandleCreated=True, IsDisposed=False, BeginInvoke=mock.Mock()
        )
        app.window = types.SimpleNamespace(native=native)
        app.supervisor = types.SimpleNamespace(logger=mock.Mock())
        calls = []
        system = types.ModuleType("System")
        system.Action = lambda callback: callback

        with mock.patch.dict(sys.modules, {"System": system}):
            self.assertTrue(app._dispatch_ui(lambda: calls.append("ran")))

        native.BeginInvoke.assert_called_once()
        self.assertEqual(calls, [])
        native.BeginInvoke.call_args.args[0]()
        self.assertEqual(calls, ["ran"])

    def test_summary_shortcut_runs_off_the_calling_thread(self):
        app = desktop_app.DesktopApplication.__new__(desktop_app.DesktopApplication)
        app.supervisor = types.SimpleNamespace(logger=mock.Mock())
        app.window = None
        app._toggle_overlay_info()
        done = threading.Event()
        seen = []
        app.window = types.SimpleNamespace(
            evaluate_js=lambda script: (seen.append((script, threading.current_thread())), done.set()))
        app._toggle_overlay_info()
        self.assertTrue(done.wait(5))
        self.assertIn("__leagueHelperToggleInfo", seen[0][0])
        self.assertIsNot(seen[0][1], threading.current_thread())

    def test_quit_closes_native_form_without_waiting_for_overlay_shown_event(self):
        app = desktop_app.DesktopApplication.__new__(desktop_app.DesktopApplication)
        native = mock.Mock()
        app.window = types.SimpleNamespace(native=native, destroy=mock.Mock())
        app.supervisor = types.SimpleNamespace(logger=mock.Mock())

        app._destroy_overlay_window()

        native.Close.assert_called_once_with()
        app.window.destroy.assert_not_called()

    def test_quit_closes_the_dashboard_before_the_last_window(self):
        order = []
        app = desktop_app.DesktopApplication.__new__(desktop_app.DesktopApplication)
        app.dashboard = mock.Mock(shutdown_ui=lambda: order.append("dashboard"))
        app.window = types.SimpleNamespace(native=mock.Mock(Close=lambda: order.append("overlay")))
        app.supervisor = types.SimpleNamespace(logger=mock.Mock())
        app._destroy_overlay_window()
        self.assertEqual(order, ["dashboard", "overlay"])

    def test_quit_dispatches_window_close_even_if_supervisor_shutdown_fails(self):
        app = desktop_app.DesktopApplication.__new__(desktop_app.DesktopApplication)
        app._quit_event = threading.Event()
        app._hotkey_thread_id = 0
        app.icon = mock.Mock()
        app._record_debug_event = mock.Mock()
        app._save_overlay_geometry = mock.Mock()
        app._dispatch_ui = mock.Mock()
        app.supervisor = types.SimpleNamespace(
            logger=mock.Mock(),
            shutdown=mock.Mock(side_effect=RuntimeError("shutdown failed"))
        )

        app._on_quit()

        app.icon.stop.assert_called_once_with()
        app.supervisor.logger.exception.assert_called_once()
        app._dispatch_ui.assert_called_once_with(app._destroy_overlay_window)

    def test_bundled_download_mark_cleanup_is_windows_only_and_scoped(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            pythonnet_dir = root / "pythonnet" / "runtime"
            webview_dir = root / "webview" / "lib"
            pythonnet_dir.mkdir(parents=True)
            webview_dir.mkdir(parents=True)
            pythonnet_dll = pythonnet_dir / "Python.Runtime.dll"
            interop_dll = webview_dir / "Microsoft.Web.WebView2.Core.dll"
            nested_dir = webview_dir / "win-x64"
            nested_dir.mkdir()
            nested_dll = nested_dir / "WebView2Loader.dll"
            unrelated_dll = root / "other" / "unrelated.dll"
            unrelated_dll.parent.mkdir()
            for path in (pythonnet_dll, interop_dll, nested_dll, unrelated_dll):
                path.write_bytes(b"test")

            with mock.patch("tools.desktop_app.os.unlink") as unlink:
                unlink.side_effect = [None, None, FileNotFoundError()]
                cleared = desktop_app.clear_bundled_download_marks(root, platform="nt")

            self.assertEqual(cleared, 2)
            self.assertEqual(
                [call.args[0] for call in unlink.call_args_list],
                [str(pythonnet_dll) + ":Zone.Identifier",
                 str(interop_dll) + ":Zone.Identifier",
                 str(nested_dll) + ":Zone.Identifier"]
            )
            unlink.reset_mock()
            self.assertEqual(
                desktop_app.clear_bundled_download_marks(root, platform="posix"), 0
            )
            unlink.assert_not_called()

    def test_exiting_edit_mode_does_not_resurface_a_hidden_overlay(self):
        app = desktop_app.DesktopApplication.__new__(desktop_app.DesktopApplication)
        app._overlay_edit_mode = True
        app._overlay_visible = False
        app.window = mock.Mock()
        app.supervisor = mock.Mock()
        with mock.patch("tools.desktop_app.threading.Timer") as timer:
            self.assertTrue(app._set_overlay_edit_mode_ui(False))
        app.window.show.assert_not_called()
        self.assertFalse(app._overlay_edit_mode)
        timer.assert_called_once()

    def test_entering_edit_mode_shows_a_hidden_overlay(self):
        app = desktop_app.DesktopApplication.__new__(desktop_app.DesktopApplication)
        app._overlay_edit_mode = False
        app._overlay_visible = False
        app.window = mock.Mock()
        app.supervisor = mock.Mock()
        with mock.patch("tools.desktop_app.threading.Timer"):
            self.assertTrue(app._set_overlay_edit_mode_ui(True))
        app.window.show.assert_called_once()
        self.assertTrue(app._overlay_visible)
        self.assertTrue(app._overlay_edit_mode)


class OverlayLayoutTests(unittest.TestCase):
    def test_default_overlay_covers_the_primary_display(self):
        with tempfile.TemporaryDirectory() as temp:
            bounds = desktop_app.load_overlay_geometry(temp, (0, 0, 2560, 1440))
        self.assertEqual(bounds, {"x": 0, "y": 0, "width": 2560, "height": 1440})

    def test_overlay_geometry_round_trips_beyond_the_old_cap(self):
        with tempfile.TemporaryDirectory() as temp:
            desktop_app.save_overlay_geometry(temp, {"x": 2560, "y": 0, "width": 3840, "height": 2159})
            self.assertEqual(desktop_app.load_overlay_geometry(temp),
                             {"x": 2560, "y": 0, "width": 3840, "height": 2159})
            desktop_app.save_overlay_geometry(temp, {"x": 0, "y": 0, "width": 99999, "height": 20})
            bounds = desktop_app.load_overlay_geometry(temp)
        self.assertEqual((bounds["width"], bounds["height"]), (16384, 180))

    def test_invalid_overlay_geometry_uses_safe_default(self):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / "overlay_layout.json").write_text("{broken", encoding="utf-8")
            bounds = desktop_app.load_overlay_geometry(temp, (0, 0, 1280, 720))
        self.assertEqual(bounds["width"], 1280)

    def test_overlay_follows_the_display_that_held_the_old_window(self):
        monitors = [(0, 0, 2560, 1440), (2560, 0, 1920, 1080)]
        old_window = {"x": 2115, "y": 561, "width": 452, "height": 193}
        self.assertEqual(desktop_app.monitor_index(old_window, monitors), 0)
        self.assertEqual(desktop_app.monitor_index(dict(old_window, x=3000), monitors), 1)
        self.assertEqual(desktop_app.monitor_index(dict(old_window, x=-9000), monitors), 0)
        self.assertEqual(desktop_app.overlay_window_bounds(monitors[0]),
                         {"x": 0, "y": 0, "width": 2560, "height": 1439})


class OverlayEditorMarkupTests(unittest.TestCase):
    def test_overlay_editor_supports_card_dragging_and_reset(self):
        html = (Path(__file__).resolve().parents[1] / "ui" / "overlay.html").read_text(
            encoding="utf-8"
        )
        self.assertIn("window.__leagueHelperSetEditMode", html)
        self.assertIn("window.__leagueHelperResetLayout", html)
        self.assertIn("LAYOUT_KEY", html)
        self.assertIn("next_overlay_display", html)


class HealthAndLifecycleTests(unittest.TestCase):
    def test_health_probe_accepts_degraded_but_valid_leaguehelper_response(self):
        class Response:
            status = 200
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self): return b'{"app":"1.0.0","status":"degraded"}'

        opener = mock.Mock(return_value=Response())
        self.assertTrue(desktop_app.probe_health(7777, opener=opener))
        opener.assert_called_once_with(
            "http://127.0.0.1:7777/api/health", timeout=2.0
        )

    def test_health_probe_rejects_non_leaguehelper_response(self):
        class Response:
            status = 200
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self): return b'{"ok":true}'

        self.assertFalse(
            desktop_app.probe_health(
                7777, opener=lambda *args, **kwargs: Response()
            )
        )

    def test_autocoach_is_gated_on_server_readiness(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "build_intent.txt").write_text("", encoding="utf-8")
            (root / "coach_modes.json").write_text("{}", encoding="utf-8")
            supervisor = desktop_app.DesktopSupervisor(
                resources=root, data_dir=root / "data", port=7777,
                process_factory=mock.Mock(), logger=mock.Mock()
            )
            with mock.patch.object(
                supervisor, "ensure_server", side_effect=RuntimeError("not ready")
            ), mock.patch.object(supervisor, "start_autocoach") as start_coach:
                with self.assertRaises(RuntimeError):
                    supervisor.start()
                start_coach.assert_not_called()

    def test_restart_autocoach_stops_old_process_before_new_start(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "AutoCoach.ps1").write_text("", encoding="utf-8")
            old = FakeProcess()
            factory = mock.Mock(return_value=FakeProcess())
            supervisor = desktop_app.DesktopSupervisor(
                resources=root, data_dir=root / "data", port=7777,
                process_factory=factory, logger=mock.Mock()
            )
            supervisor.coach_process = old

            with mock.patch(
                "tools.desktop_app.shutil.which", return_value="powershell.exe"
            ), mock.patch(
                "tools.desktop_app.terminate_process_tree", return_value=True
            ) as stop:
                new_process = supervisor.restart_autocoach()

            stop.assert_called_once_with(old, supervisor.logger)
            self.assertIs(new_process, supervisor.coach_process)
            self.assertIsNot(new_process, old)
            self.assertEqual(factory.call_args.args[0][0], "powershell.exe")
            self.assertIn(
                "http://127.0.0.1:7777/api/events",
                factory.call_args.args[0]
            )

    def test_children_write_to_files_so_a_hung_desktop_cannot_freeze_them(self):
        with tempfile.TemporaryDirectory() as temp:
            factory = mock.Mock(return_value=FakeProcess())
            supervisor = desktop_app.DesktopSupervisor(
                resources=temp, data_dir=Path(temp) / "data", process_factory=factory, logger=mock.Mock()
            )
            supervisor._spawn(["child"], "autocoach")
            self.assertNotEqual(factory.call_args.kwargs["stdout"], desktop_app.subprocess.PIPE)
            self.assertTrue((Path(temp) / "data" / "logs" / "autocoach.log").is_file())

    def test_shutdown_does_not_stop_a_reused_external_server(self):
        with tempfile.TemporaryDirectory() as temp:
            supervisor = desktop_app.DesktopSupervisor(
                resources=temp, data_dir=Path(temp) / "data",
                logger=mock.Mock()
            )
            external = FakeProcess()
            supervisor.server_process = external
            supervisor.server_owned = False

            supervisor.shutdown()

            self.assertFalse(external.terminated)

    def test_process_tree_shutdown_uses_taskkill_tree_on_windows(self):
        process = FakeProcess()
        with mock.patch("tools.desktop_app.os.name", "nt"), mock.patch(
            "tools.desktop_app.subprocess.run"
        ) as run:
            self.assertTrue(desktop_app.terminate_process_tree(process))

        command = run.call_args.args[0]
        self.assertEqual(command[:4], ["taskkill.exe", "/PID", "1234", "/T"])
        self.assertIn("/F", command)
        # CREATE_NO_WINDOW: the windowed app has no console for taskkill to share.
        self.assertTrue(run.call_args.kwargs["creationflags"] & 0x08000000)

    def test_every_desktop_child_process_sets_creation_flags(self):
        tree = ast.parse(Path(desktop_app.__file__).read_text(encoding="utf-8"))
        calls = [
            node for node in ast.walk(tree)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name) and node.func.value.id == "subprocess"
            and node.func.attr in ("run", "Popen", "call", "check_call", "check_output")
        ]
        self.assertTrue(calls)
        for call in calls:
            with self.subTest(line=call.lineno):
                self.assertIn("creationflags", [keyword.arg for keyword in call.keywords])

    def test_shutdown_terminates_owned_server_tree_and_closes_jobs(self):
        with tempfile.TemporaryDirectory() as temp:
            supervisor = desktop_app.DesktopSupervisor(
                resources=temp, data_dir=Path(temp) / "data", logger=mock.Mock()
            )
            coach = FakeProcess()
            server = FakeProcess()
            coach_job = mock.Mock()
            server_job = mock.Mock()
            supervisor.coach_process = coach
            supervisor.coach_job = coach_job
            supervisor.server_process = server
            supervisor.server_owned = True
            supervisor.server_job = server_job

            with mock.patch(
                "tools.desktop_app.terminate_process_tree", return_value=True
            ) as stop:
                supervisor.shutdown()

            self.assertEqual(
                [call.args[0] for call in stop.call_args_list], [coach, server]
            )
            coach_job.close.assert_called_once_with()
            server_job.close.assert_called_once_with()
            self.assertIsNone(supervisor.coach_process)
            self.assertIsNone(supervisor.server_process)
            self.assertFalse(supervisor.server_owned)

    def test_terminate_child_processes_kills_matching_webview_and_worker_trees(self):
        runner = mock.Mock()
        with mock.patch("tools.desktop_app.os.name", "nt"), mock.patch(
            "tools.desktop_app.list_child_pids", return_value=[4242, 5151]
        ):
            killed = desktop_app.terminate_child_processes(runner=runner)

        self.assertEqual(killed, [4242, 5151])
        self.assertEqual(
            [call.args[0][:5] for call in runner.call_args_list],
            [
                ["taskkill.exe", "/PID", "4242", "/T", "/F"],
                ["taskkill.exe", "/PID", "5151", "/T", "/F"],
            ]
        )

    def test_quit_cleans_process_tree_before_releasing_instance_guard(self):
        order = []
        app = desktop_app.DesktopApplication.__new__(desktop_app.DesktopApplication)
        app._quit_event = threading.Event()
        app._quit_done = threading.Event()
        app._overlay_destroyed = threading.Event()
        app._hotkey_thread_id = 0
        app.window = mock.Mock()
        app.icon = mock.Mock(stop=lambda: order.append("icon_stop"))
        app._record_debug_event = mock.Mock()
        app.instance_guard = mock.Mock(close=lambda: order.append("guard_close"))
        app.supervisor = types.SimpleNamespace(
            logger=mock.Mock(),
            shutdown=lambda: order.append("supervisor_shutdown")
        )

        def dispatch(callback, *args):
            order.append("overlay_destroy")
            callback(*args)
            return True

        app._dispatch_ui = dispatch
        with mock.patch(
            "tools.desktop_app.terminate_child_processes",
            side_effect=lambda **kwargs: order.append("child_cleanup")
        ):
            app._on_quit()

        self.assertEqual(
            order,
            ["icon_stop", "supervisor_shutdown", "overlay_destroy", "child_cleanup", "guard_close"]
        )
        self.assertTrue(app._overlay_destroyed.is_set())
        self.assertTrue(app._quit_done.is_set())

    def test_main_enforces_single_instance_guard_on_all_platforms(self):
        guard = mock.Mock()
        data_dir = Path("C:/tmp/lh-test")
        with mock.patch("tools.desktop_app.resolve_data_dir", return_value=data_dir), \
             mock.patch("tools.desktop_app.resource_root", return_value=data_dir), \
             mock.patch("tools.desktop_app.configure_logging", return_value=mock.Mock()), \
             mock.patch("tools.desktop_app.single_instance.InstanceGuard", return_value=guard), \
             mock.patch("tools.desktop_app.claim_single_instance", return_value=False) as claim, \
             mock.patch("tools.desktop_app.DesktopSupervisor") as sup, \
             mock.patch("tools.desktop_app.os.name", "posix"):
            sup.return_value.logger = mock.Mock()
            self.assertEqual(desktop_app.main([]), 0)
        claim.assert_called_once_with(guard, sup.return_value.logger)

    def test_probe_game_active_distinguishes_live_idle_and_unknown(self):
        def response_for(payload, status=200):
            class Response:
                def __enter__(self): return self
                def __exit__(self, *args): return False
                def read(self): return json.dumps(payload).encode("utf-8")
            resp = Response()
            resp.status = status
            return resp

        self.assertIs(desktop_app.probe_game_active(
            7777, opener=lambda *a, **k: response_for({"inGame": True, "status": "live"})
        ), True)
        self.assertIs(desktop_app.probe_game_active(
            7777, opener=lambda *a, **k: response_for({"inGame": False, "status": "no_game"})
        ), False)
        self.assertIsNone(desktop_app.probe_game_active(
            7777, opener=lambda *a, **k: response_for({"inGame": False, "status": "api_error"})
        ))
        self.assertIsNone(desktop_app.probe_game_active(
            7777, opener=mock.Mock(side_effect=OSError("offline"))
        ))

    def test_overlay_returns_for_each_match_until_the_user_hides_it(self):
        app = desktop_app.DesktopApplication.__new__(desktop_app.DesktopApplication)
        app._window_lock = threading.RLock()
        app._overlay_visible = app._overlay_edit_mode = app._overlay_game_active = False
        app._overlay_wanted = False
        app.disable_clickthrough = True
        app.window, app.supervisor, app._record_debug_event = mock.Mock(), mock.Mock(), mock.Mock()
        app._dispatch_ui = lambda callback, *args: callback(*args)
        app._show_overlay_ui = lambda: setattr(app, "_overlay_visible", True)

        app._sync_overlay_visibility_for_game(True)
        self.assertFalse(app._overlay_visible, "never forced on")
        app._sync_overlay_visibility_for_game(False)
        app._toggle_overlay_ui()  # pressed before the match
        self.assertFalse(app._overlay_visible)
        for _ in range(2):
            app._sync_overlay_visibility_for_game(True)
            self.assertTrue(app._overlay_visible)
            app._sync_overlay_visibility_for_game(None)
            self.assertTrue(app._overlay_visible, "a failed probe does not hide it")
            app._sync_overlay_visibility_for_game(False)
            self.assertFalse(app._overlay_visible)
        app._sync_overlay_visibility_for_game(True)
        app._toggle_overlay_ui()  # hidden by the user during the match
        app._sync_overlay_visibility_for_game(True)
        self.assertFalse(app._overlay_visible)

    def test_overlay_stays_hidden_outside_active_match_unless_editing(self):
        app = desktop_app.DesktopApplication.__new__(desktop_app.DesktopApplication)
        app._window_lock = threading.RLock()
        app._overlay_visible = False
        app._overlay_edit_mode = False
        app._overlay_game_active = False
        app.disable_clickthrough = True
        app.window = mock.Mock()
        app.supervisor = mock.Mock()
        app._record_debug_event = mock.Mock()
        app._dispatch_ui = lambda callback, *args: callback(*args)

        # Showing outside a match is blocked when not editing.
        app._toggle_overlay_ui()
        app.window.show.assert_not_called()
        self.assertFalse(app._overlay_visible)

        # Match ends while overlay is visible -> auto-hides.
        app._overlay_visible = True
        app._sync_overlay_visibility_for_game(False)
        app.window.hide.assert_called_once_with()
        self.assertFalse(app._overlay_visible)

        # Entering Edit Mode outside a match still shows the overlay; exiting hides it.
        app.window.hide.reset_mock()
        with mock.patch("tools.desktop_app.threading.Timer"):
            self.assertTrue(app._set_overlay_edit_mode_ui(True))
            self.assertTrue(app._overlay_visible)
            self.assertTrue(app._set_overlay_edit_mode_ui(False))
        self.assertFalse(app._overlay_visible)
        app.window.hide.assert_called_once_with()



class AutomaticUpdateTests(unittest.TestCase):
    def test_game_process_detection_matches_the_game_executable(self):
        class Result:
            returncode = 0
            stdout = '"League of Legends.exe","1234","Console","1","123,456 K"\n'
        with mock.patch("tools.desktop_app.os.name", "nt"):
            self.assertTrue(desktop_app.league_game_running(runner=lambda *a, **k: Result()))

    def test_game_process_detection_reports_closed_when_tasklist_succeeds_without_game(self):
        class Result:
            returncode = 0
            stdout = '"LeagueClient.exe","1234","Console","1","10,000 K"\n'
        with mock.patch("tools.desktop_app.os.name", "nt"):
            self.assertFalse(desktop_app.league_game_running(runner=lambda *a, **k: Result()))

    def test_game_process_detection_fails_safe_when_tasklist_fails(self):
        with mock.patch("tools.desktop_app.os.name", "nt"):
            self.assertIsNone(desktop_app.league_game_running(
                runner=mock.Mock(side_effect=OSError("tasklist unavailable"))
            ))

    def test_automatic_update_loop_retries_when_game_status_unknown(self):
        app = desktop_app.DesktopApplication.__new__(desktop_app.DesktopApplication)
        app._quit_event = mock.Mock()
        app._quit_event.wait.side_effect = [False, True]
        app.supervisor = mock.Mock()
        app.debug_run = mock.Mock()
        with mock.patch("tools.desktop_app.league_game_running", return_value=None), \
             mock.patch.object(app, "_perform_update_check") as check:
            app._automatic_update_loop()
        check.assert_not_called()
        app.supervisor.logger.info.assert_called_once()

    def _run_update_check(self, folder):
        app = desktop_app.DesktopApplication.__new__(desktop_app.DesktopApplication)
        app._update_lock = threading.Lock()
        app.supervisor = mock.Mock(resources=Path(folder))
        app._record_debug_event = mock.Mock()
        (Path(folder) / "VERSION").write_text("1.0.5\n", encoding="utf-8")
        release = {"ok": True, "status": "update_available", "latest": "1.0.6"}
        dll = mock.Mock()
        dll.user32.MessageBoxW.return_value = 6
        with mock.patch.object(desktop_app.sys, "executable", str(Path(folder) / "LeagueHelper.exe")), \
             mock.patch.object(desktop_app.ctypes, "windll", dll, create=True), \
             mock.patch("tools.desktop_app.league_game_running", return_value=False), \
             mock.patch("tools.desktop_app.webbrowser.open") as opened, \
             mock.patch.object(desktop_app.installer_updater, "fetch_latest_release", return_value=release), \
             mock.patch.object(desktop_app.installer_updater, "download_verified_installer",
                               return_value={"ok": False, "error": "stop here"}) as download:
            return app._perform_update_check(source="automatic"), opened, download

    def test_portable_copy_opens_the_download_page_instead_of_installing(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "PORTABLE.txt").write_text("portable", encoding="utf-8")
            result, opened, download = self._run_update_check(folder)
        self.assertEqual(result, "portable")
        opened.assert_called_once_with("https://github.com/leaguebuilderguy/LeagueHelper/releases/latest")
        download.assert_not_called()

    def test_installed_copy_still_uses_the_installer_updater(self):
        for portable_zip_extracted_over_it in (False, True):
            with tempfile.TemporaryDirectory() as folder:
                (Path(folder) / "unins000.exe").write_bytes(b"")
                if portable_zip_extracted_over_it:
                    (Path(folder) / "PORTABLE.txt").write_text("portable", encoding="utf-8")
                _, opened, download = self._run_update_check(folder)
            download.assert_called_once()
            opened.assert_not_called()

    def test_tray_source_exposes_debug_run_and_test_feedback(self):
        source = (Path(__file__).resolve().parents[1] / "tools" / "desktop_app.py").read_text(
            encoding="utf-8"
        )
        self.assertIn('pystray.MenuItem("Start Debugging Run"', source)
        self.assertIn('pystray.MenuItem("Record Test Result"', source)
        self.assertIn('pystray.MenuItem("Export Debug Bundle"', source)

    def test_installer_handoff_waits_for_the_game_process_to_exit(self):
        helper = (Path(__file__).resolve().parents[1] / "tools" / "apply_installer_update.ps1").read_text(
            encoding="utf-8"
        )
        self.assertIn("Get-Process -Name 'League of Legends'", helper)
        self.assertIn("Start-Sleep -Seconds 15", helper)
        self.assertLess(helper.index("Get-Process -Name 'League of Legends'"),
                        helper.index("$installer = Start-Process"))


if __name__ == "__main__":
    unittest.main()
