"""Windows check of the real dashboard window. Run by CI, not by unittest.

Starts the desktop app from source with its real server and WebView2, drives the
dashboard window through its whole life and measures it. Then it repeats the basics
with the packaged LeagueHelper.exe. Needs the desktop requirements and a desktop.

    python tests/check_dashboard_window.py [path to LeagueHelper.exe]
"""
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import traceback

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
WM_CLOSE = 0x0010
results = []


def note(text):
    print(text, flush=True)
    results.append(text)


def check(condition, text):
    if not condition:
        raise AssertionError(text)
    note("ok  " + text)


def wait_for(condition, text, timeout=60.0):
    started = time.monotonic()
    while time.monotonic() - started < timeout:
        value = condition()
        if value:
            return value
        time.sleep(0.05)
    raise AssertionError("timed out: " + text)


def dashboards(pids):
    """Visible top-level windows with the exact dashboard title."""
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _):
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        title = ctypes.create_unicode_buffer(200)
        user32.GetWindowTextW(hwnd, title, 200)
        if pid.value in pids and title.value == "LeagueHelper" and user32.IsWindowVisible(hwnd):
            found.append(hwnd)
        return True

    user32.EnumWindows(visit, 0)
    return found


def webviews(root_pid):
    """(number, private MB) of the WebView2 processes below root_pid."""
    script = (
        "$all = Get-CimInstance Win32_Process | Select-Object ProcessId, ParentProcessId, Name, PrivatePageCount;"
        "$ids = @(%d); do { $n = $ids.Count; $ids = @($all | Where-Object { $ids -contains $_.ParentProcessId -or"
        " $ids -contains $_.ProcessId } | ForEach-Object { $_.ProcessId }) + %d | Select-Object -Unique }"
        " while (@($ids).Count -ne $n);"
        "$w = @($all | Where-Object { $ids -contains $_.ProcessId -and $_.Name -eq 'msedgewebview2.exe' });"
        "'{0} {1}' -f $w.Count, [int](($w | Measure-Object PrivatePageCount -Sum).Sum / 1MB)" % (root_pid, root_pid)
    )
    out = subprocess.run(["powershell.exe", "-NoProfile", "-Command", script], capture_output=True, text=True).stdout
    count, size = out.split()
    return int(count), int(size)


def check_source():
    from tools import dashboard_window, desktop_app

    data = Path(tempfile.mkdtemp())
    supervisor = desktop_app.DesktopSupervisor(resources=ROOT, data_dir=data, port=17790)
    browser = []
    supervisor.open_dashboard = lambda: browser.append(1)
    game = [False]
    desktop_app.probe_game_active = lambda *a, **k: game[0]
    desktop_app.GAME_STATE_POLL_SECONDS = 0.3
    app = desktop_app.DesktopApplication(supervisor)
    failure, me = [], {os.getpid()}
    started = time.monotonic()

    def js(code):
        return app.dashboard.window.evaluate_js(code)

    def drive():
        try:
            hwnd = wait_for(lambda: dashboards(me), "the window opens at launch", 120)[0]
            note("launch to visible window: %.1f s (includes starting the server)" % (time.monotonic() - started))
            wait_for(lambda: app.dashboard._attempt is None, "WebView2 reports success")
            wait_for(lambda: app.dashboard.window.events.loaded.is_set(), "the page loads")
            check(js("document.title") == "LeagueHelper", "the page is the dashboard")
            wait_for(lambda: js("!!(window.pywebview && pywebview.api && pywebview.api.edit_overlay)"), "bridge")
            check(js("document.hidden") is False, "the page is visible")
            # A silent WAV with sound on: the browser rule against sound before a click rejects it.
            js("var w='RIFF$\\x00\\x00\\x00WAVEfmt \\x10\\x00\\x00\\x00\\x01\\x00\\x01\\x00\\x40\\x1f\\x00\\x00\\x40\\x1f"
               "\\x00\\x00\\x01\\x00\\x08\\x00data\\x00\\x00\\x00\\x00';window.soundTest='waiting';"
               "new Audio('data:audio/wav;base64,'+btoa(w)).play().then(function(){soundTest='allowed'},"
               "function(e){soundTest=e.name});0")
            time.sleep(1)
            sound = js("soundTest")
            note("info sound before any click: %s; the page shows: %s"
                 % (sound, js("document.getElementById('audioState').textContent")))
            check(sound != "NotAllowedError", "sound is not blocked before the first click")
            style = user32.GetWindowLongPtrW(hwnd, -20)
            check(not style & 0x80 and not user32.GetWindow(hwnd, 4), "it has its own taskbar button")
            check(not style & 0x8, "it is not always on top")
            time.sleep(4)
            opened = webviews(os.getpid())

            user32.ShowWindow(hwnd, 6)
            wait_for(lambda: js("document.hidden"), "a minimized page sleeps")
            app.dashboard.open()
            wait_for(lambda: not user32.IsIconic(hwnd) and not js("document.hidden"), "opening again restores it")
            note("ok  minimize puts the page to sleep and opening restores it")

            game[0] = True
            wait_for(lambda: not dashboards(me), "a match hides it")
            wait_for(lambda: js("document.hidden"), "the page sleeps during a match", 10)
            note("ok  the page sleeps during a match")
            time.sleep(4)
            asleep = webviews(os.getpid())
            user32.CreateWindowExW.restype = ctypes.c_void_p
            other = user32.CreateWindowExW(0x80, "STATIC", "", 0x90000000, 0, 0, 200, 200, None, None, None, None)
            game[0] = False
            wait_for(lambda: dashboards(me), "it returns after the match")
            time.sleep(1)
            user32.GetWindow.restype = ctypes.c_void_p
            below, seen = other, False
            while below and not seen:
                below = user32.GetWindow(ctypes.c_void_p(below), 2)
                seen = below == hwnd
            user32.DestroyWindow(ctypes.c_void_p(other))
            check(seen, "after the match it opens behind other windows")
            check(user32.GetForegroundWindow() != hwnd, "after the match it does not take the focus")
            wait_for(lambda: js("document.getElementById('reviewView').hidden") is False, "on the Review page")
            note("ok  a match hides it and it returns on Review")

            user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, ctypes.c_wchar_p("ImmersiveColorSet"), 2, 2000, None)
            user32.MoveWindow(hwnd, 60, 40, 900, 640, True)
            user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
            wait_for(lambda: app.dashboard.window is None and not dashboards(me), "X closes it")
            check(not app._quit_event.is_set() and supervisor.server_process.poll() is None, "X leaves the app running")
            time.sleep(4)
            closed = webviews(os.getpid())
            note("WebView2 memory (private MB, with the overlay): open %d, asleep in a match %d, closed %d; "
                 "processes %d, %d, %d" % (opened[1], asleep[1], closed[1], opened[0], asleep[0], closed[0]))
            check(closed[1] < opened[1], "closing gives memory back")
            user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, ctypes.c_wchar_p("ImmersiveColorSet"), 2, 2000, None)

            again = time.monotonic()
            app._request_dashboard()
            hwnd = wait_for(lambda: dashboards(me), "it opens again")[0]
            shown = time.monotonic() - again
            wait_for(lambda: app.dashboard.window.events.loaded.is_set(), "the page loads again")
            note("open from the tray: window %.2f s, page ready %.2f s" % (shown, time.monotonic() - again))
            rect = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
            check((rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top) == (60, 40, 900, 640),
                  "it remembers its place and size")
            check(not browser, "the browser was never used")
        except BaseException:
            failure.append(traceback.format_exc())
        finally:
            quit_started[0] = time.monotonic()
            app._on_quit()

    quit_started = [0.0]
    threading.Thread(target=drive, daemon=True).start()
    app.run()
    if failure:
        log = (data / "logs" / "desktop.log").read_text(encoding="utf-8", errors="replace")
        raise AssertionError(failure[0] + "\n" + log[-6000:])
    note("quit with the window open: %.1f s" % (time.monotonic() - quit_started[0]))
    check(webviews(os.getpid())[0] == 0, "Quit leaves no WebView2 process behind")
    log = (data / "logs" / "desktop.log").read_text(encoding="utf-8", errors="replace")
    check("Traceback" not in log, "the desktop log has no errors")


def check_packaged(exe):
    data = tempfile.mkdtemp()
    env = dict(os.environ, LEAGUEHELPER_DATA_DIR=data, LEAGUEHELPER_PORT="17791")
    started = time.monotonic()
    app = subprocess.Popen([exe], env=env)
    try:
        hwnd = wait_for(lambda: dashboards({app.pid}), "the packaged window opens", 120)[0]
        note("packaged app, launch to visible window: %.1f s" % (time.monotonic() - started))
        log = Path(data) / "logs" / "desktop.log"
        wait_for(lambda: "Dashboard window opened" in log.read_text(encoding="utf-8", errors="replace"), "page")
        user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
        wait_for(lambda: not dashboards({app.pid}), "X closes the packaged window")
        time.sleep(1)
        check(app.poll() is None, "the packaged app stays in the tray after X")
        second = subprocess.run([exe], env=env, timeout=60)
        check(second.returncode == 0, "a second launch exits")
        wait_for(lambda: dashboards({app.pid}), "a second launch brings the window back")
        note("ok  a second launch brings the window back")
        text = log.read_text(encoding="utf-8", errors="replace")
        check("Traceback" not in text and "in the browser" not in text, "no errors and no browser")
    finally:
        subprocess.run(["taskkill.exe", "/PID", str(app.pid), "/T", "/F"], capture_output=True)

    quiet = subprocess.Popen([exe, "--startup"], env=env)
    try:
        log = Path(data) / "logs" / "desktop.log"
        size = log.stat().st_size
        wait_for(lambda: "overlay initialized" in log.read_text(encoding="utf-8", errors="replace")[size:],
                 "--startup finishes starting", 120)
        time.sleep(4)
        check(not dashboards({quiet.pid}), "--startup stays in the tray")
    finally:
        subprocess.run(["taskkill.exe", "/PID", str(quiet.pid), "/T", "/F"], capture_output=True)


if __name__ == "__main__":
    code = 0
    try:
        check_source()
        if len(sys.argv) > 1:
            check_packaged(sys.argv[1])
    except BaseException:
        code = 1
        results.append(traceback.format_exc())
        traceback.print_exc()
    if os.environ.get("GITHUB_ACTIONS") == "true":
        text = "\n".join(results)[-12000:].replace("%", "%25").replace("\r", "").replace("\n", "%0A")
        print("::%s title=Dashboard window::%s" % ("error" if code else "notice", text), flush=True)
    sys.stdout.flush()
    os._exit(code)
