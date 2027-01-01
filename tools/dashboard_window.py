"""The dashboard in its own LeagueHelper window (WebView2 through pywebview).

The window shows the same page as the browser and talks to the same local server.
It is created when it is opened and destroyed when it is closed, so a closed
dashboard uses no memory. During a match it is hidden and asleep, and afterwards
it returns on the Review page. If the window cannot be shown, the dashboard
opens in the browser instead.

Methods ending in _ui, and all form event handlers, run on the GUI thread only.
"""
from __future__ import annotations

import ctypes
import json
from pathlib import Path
import threading
import time

TITLE = "LeagueHelper"
OPEN_TIMEOUT_SECONDS = 30.0
DEFAULT_SIZE = (1280, 820)  # logical pixels, scaled by the Windows display setting
MINIMUM_SIZE = (820, 560)
BACKGROUND = "#141414"
GEOMETRY_FILE = "dashboard_window.json"


def load_geometry(data_dir):
    """Return the saved window rectangle in physical pixels, or None."""
    try:
        value = json.loads((Path(data_dir) / GEOMETRY_FILE).read_text(encoding="utf-8"))
        saved = {key: int(value[key]) for key in ("x", "y", "width", "height")}
        saved["maximized"] = value.get("maximized") is True
        return saved if saved["width"] > 0 and saved["height"] > 0 else None
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
        return None


def save_geometry(data_dir, geometry):
    path = Path(data_dir) / GEOMETRY_FILE
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(geometry), encoding="utf-8")
    temporary.replace(path)


def fit_geometry(saved, areas, scale=1.0):
    """Place the window fully inside one display's work area.

    areas are (x, y, width, height), primary display first. Without a saved
    rectangle, or when its display is gone, the window is centred on the primary.
    """
    area, known = areas[0], False
    if saved:
        center = (saved["x"] + saved["width"] // 2, saved["y"] + saved["height"] // 2)
        for candidate in areas:
            left, top, width, height = candidate
            if left <= center[0] < left + width and top <= center[1] < top + height:
                area, known = candidate, True
                break
    left, top, area_width, area_height = area
    wanted = (saved["width"], saved["height"]) if saved else [int(v * scale) for v in DEFAULT_SIZE]
    minimum = [int(v * scale) for v in MINIMUM_SIZE]
    width = min(area_width, max(minimum[0], wanted[0]))
    height = min(area_height, max(minimum[1], wanted[1]))
    if known:
        x = max(left, min(saved["x"], left + area_width - width))
        y = max(top, min(saved["y"], top + area_height - height))
    else:
        x, y = left + (area_width - width) // 2, top + (area_height - height) // 2
    return {"x": x, "y": y, "width": width, "height": height,
            "maximized": bool(saved and saved.get("maximized"))}


class DashboardBridge:
    """What the dashboard page may ask the desktop app to do.

    Keep every attribute private: pywebview scans public ones recursively and
    froze the app when it reached the native window.
    """
    def __init__(self, edit_overlay):
        self._edit_overlay = edit_overlay

    def edit_overlay(self):
        self._edit_overlay()
        return True


class FlashInfo(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint32), ("hwnd", ctypes.c_void_p), ("dwFlags", ctypes.c_uint32),
                ("uCount", ctypes.c_uint32), ("dwTimeout", ctypes.c_uint32)]


class DashboardWindow:
    def __init__(self, url, data_dir, dispatch, open_browser, logger, bridge=None,
                 icon=None, record=None, timeout=OPEN_TIMEOUT_SECONDS):
        self.url = url
        self.data_dir = Path(data_dir)
        self.dispatch = dispatch
        self.open_browser = open_browser
        self.logger = logger
        self.bridge = bridge
        self.icon = icon
        self.record = record or (lambda event, **details: None)
        self.timeout = timeout
        self.unavailable = False  # the browser is used for the rest of this run
        self.window = None
        self._attempt = None      # set while an opening window has not reported success
        self._stopped = False
        self._asleep = False
        self._game = None                # last known match state; unknown changes nothing
        self._return_after_game = False  # it was open when the match started
        self._started = 0.0
        self._lock = threading.Lock()

    # Any thread

    def open_at_launch(self):
        """Open unless a match is running; then wait for its end."""
        if self._game:
            self._return_after_game = True
        else:
            self.open()

    def game_changed(self, active):
        """Get out of the way during a match and come back on Review after it."""
        if active is None or active == self._game:
            return
        was_active, self._game = self._game, active
        if active:
            self.dispatch(self._hide_for_game_ui)
        elif was_active and self._return_after_game:
            self._return_after_game = False
            if not self.unavailable:  # never push a browser tab at the player
                self.open(page="review", focus=False)

    def open(self, page=None, focus=True):
        """Show the dashboard, or bring the open one forward."""
        attempt = None
        with self._lock:
            if self._stopped:
                return
            unavailable = self.unavailable
            if not unavailable and self.window is None and self._attempt is None:
                attempt = self._attempt = threading.Event()
                self._started = time.monotonic()
        if unavailable:
            self.open_browser()
            return
        if attempt is not None:
            threading.Thread(target=self._watch, args=(attempt,),
                             name="LeagueHelperDashboardOpen", daemon=True).start()
        if not self.dispatch(self._open_ui, page, focus):
            self.fail("the window could not be requested")

    def fail(self, reason):
        """Use the browser from now on, and open it now if the user is waiting."""
        with self._lock:
            if self.unavailable or self._stopped:
                return
            self.unavailable = True
            waiting = self._attempt is not None
        self._settle()
        self.logger.warning("Dashboard window unavailable (%s); using the browser", reason)
        self.record("dashboard_window_unavailable", reason=reason)
        if self.window is not None:
            self.dispatch(self._close_ui)
        if waiting:
            self.open_browser()

    def _watch(self, attempt):
        if not attempt.wait(self.timeout):
            self.fail("it did not open within %.0f seconds" % self.timeout)

    def _settle(self):
        with self._lock:
            attempt, self._attempt = self._attempt, None
        if attempt is not None:
            attempt.set()

    # GUI thread

    def _open_ui(self, page=None, focus=True):
        if self._stopped or self.unavailable:
            return
        try:
            if self.window is None:
                self._create_ui(page)
            elif page:
                # Not evaluate_js: it waits for the GUI thread, which is this one.
                self.window.native.webview.ExecuteScriptAsync("setMode(%s)" % json.dumps(page))
            if self.window is not None:
                self._return_after_game = False
                self._show_ui(focus)
        except Exception:
            self.logger.exception("Could not show the dashboard window")
            self.fail("an error occurred while opening it")

    def _create_ui(self, page):
        import webview
        if webview.renderer != "edgechromium":
            # pywebview falls back to Internet Explorer, which cannot show this page.
            self.fail("the WebView2 Runtime is not installed")
            return
        # Hidden at first: the size, title bar and handlers are set before it shows.
        # On the GUI thread the form exists when create_window returns, and WebView2
        # reports back later, so no event can be missed.
        window = webview.create_window(
            TITLE, self.url + ("/#" + page if page else ""), width=DEFAULT_SIZE[0], height=DEFAULT_SIZE[1],
            min_size=MINIMUM_SIZE, hidden=True, background_color=BACKGROUND,
            text_select=True, zoomable=True, js_api=self.bridge
        )
        native = getattr(window, "native", None)
        if native is None:
            self.fail("Windows did not create it")
            return
        self.window = window
        self._asleep = False
        native.webview.CoreWebView2InitializationCompleted += self._on_initialized
        native.Resize += self._on_resize
        native.FormClosing += self._on_closing
        native.FormClosed += self._on_closed
        try:
            self._style_ui(native)
        except Exception:
            self.logger.exception("Could not style the dashboard window")

    def _style_ui(self, native):
        from Microsoft.Win32 import SystemEvents
        from System.Drawing import Icon
        from System.Windows.Forms import FormWindowState, Screen
        # This static event would keep every closed window in memory, call into it
        # after it is gone, and put back a light title bar.
        SystemEvents.UserPreferenceChanged -= native.on_system_theme_changed
        handle = native.Handle.ToInt64()
        set_attribute = ctypes.windll.dwmapi.DwmSetWindowAttribute
        set_attribute.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32]
        for attribute, value in ((20, 1), (35, 0x141414)):  # dark title bar; its colour (Windows 11)
            set_attribute(handle, attribute, ctypes.byref(ctypes.c_int(value)), 4)
        if self.icon and Path(self.icon).is_file():
            native.Icon = Icon(str(self.icon))
        areas = [(a.X, a.Y, a.Width, a.Height) for a in
                 [Screen.PrimaryScreen.WorkingArea] + [s.WorkingArea for s in Screen.AllScreens]]
        place = fit_geometry(load_geometry(self.data_dir), areas, native._scale)
        native.SetBounds(place["x"], place["y"], place["width"], place["height"])
        if place["maximized"]:
            native.WindowState = FormWindowState.Maximized

    def _show_ui(self, focus):
        native = self.window.native
        handle = ctypes.c_void_p(native.Handle.ToInt64())
        user32 = ctypes.windll.user32
        if user32.IsIconic(handle):
            user32.ShowWindow(handle, 9 if focus else 4)  # SW_RESTORE or SW_SHOWNOACTIVATE
        if not focus:
            user32.ShowWindow(handle, 8)  # SW_SHOWNA: visible without becoming active
        native.Show()
        self._set_asleep_ui(False, focus)
        if not focus:
            # Behind everything else, with a flashing taskbar button that stays lit.
            user32.SetWindowPos(handle, ctypes.c_void_p(1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)
            flash = FlashInfo(ctypes.sizeof(FlashInfo), handle, 0x0002 | 0x000C, 3, 0)
            user32.FlashWindowEx(ctypes.byref(flash))
            return
        # Topmost and back puts it above other windows even when Windows refuses
        # to move the keyboard focus. Flags: keep size, position and focus.
        for order in (-1, -2):
            user32.SetWindowPos(handle, ctypes.c_void_p(order), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)
        user32.SetForegroundWindow(handle)
        native.Activate()

    def _hide_for_game_ui(self):
        if self.window is None or not self.window.native.Visible:
            return
        self._return_after_game = True
        # Sleep first: WinForms does not pass on a visibility change below a hidden form.
        self._set_asleep_ui(True)
        self.window.native.Hide()
        self.logger.info("Dashboard window hidden: match active")
        self.record("dashboard_window_hidden_for_match")

    def _set_asleep_ui(self, asleep, focus=True):
        """Stop drawing and release memory while the window cannot be seen.

        The page keeps its sound and voice alerts, as a background browser tab does.
        """
        if asleep == self._asleep:
            return
        self._asleep = asleep
        webview = self.window.native.webview
        webview.Visible = not asleep
        core = webview.CoreWebView2
        if core is not None:
            from Microsoft.Web.WebView2.Core import CoreWebView2MemoryUsageTargetLevel as Level
            core.MemoryUsageTargetLevel = Level.Low if asleep else Level.Normal
        if not asleep and focus:
            webview.Focus()

    def _on_initialized(self, sender, args):
        try:
            if not args.IsSuccess:
                self.fail("WebView2 did not start: %s" % args.InitializationException)
                return
            # Right-click Copy and Paste, for example for the Gemini key.
            sender.CoreWebView2.Settings.AreDefaultContextMenusEnabled = True
            elapsed = time.monotonic() - self._started
            self._settle()
            self.logger.info("Dashboard window opened in %.1f s", elapsed)
            self.record("dashboard_window_opened", seconds=round(elapsed, 2))
        except Exception:
            self.logger.exception("Dashboard window setup failed")

    def _on_resize(self, _sender, _args):
        try:
            native = self.window.native
            # Windows does not put a minimized page to sleep by itself.
            self._set_asleep_ui(str(native.WindowState) == "Minimized" or not native.Visible)
        except Exception:
            self.logger.debug("Could not adjust the minimized dashboard", exc_info=True)

    def _on_closing(self, _sender, _args):
        try:
            native = self.window.native
            state = str(native.WindowState)
            bounds = native.Bounds if state == "Normal" else native.RestoreBounds
            save_geometry(self.data_dir, {
                "x": bounds.X, "y": bounds.Y, "width": bounds.Width, "height": bounds.Height,
                "maximized": state == "Maximized"
            })
        except Exception:
            self.logger.exception("Could not save the dashboard window position")

    def _on_closed(self, _sender, _args):
        self.window = None
        self._settle()
        self.logger.info("Dashboard window closed")
        self.record("dashboard_window_closed")

    def _close_ui(self):
        if self.window is not None:
            self.window.native.Close()

    def shutdown_ui(self):
        """Quit: close the window and refuse to open another one."""
        self._stopped = True
        self._settle()
        self._close_ui()
