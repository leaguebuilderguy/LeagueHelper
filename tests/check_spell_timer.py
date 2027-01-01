"""Windows check of the real spell timer window. Run by CI, not by unittest.

Starts the packaged app's spell timer (or the source, without an argument) against a
stand-in server, clicks it with the real mouse and looks at the real screen.

    python tests/check_spell_timer.py [path to LeagueHelper.exe]
"""
import ctypes
from ctypes import wintypes
import http.server
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from PIL import Image, ImageChops, ImageDraw, ImageGrab  # noqa: E402
from tools import spell_timer  # noqa: E402
from ui import spelltimer  # noqa: E402

results, posts = [], []
# "back" shows a fixed time, so its picture changes only when the timer does.
settings = {**spelltimer.DEFAULTS, "display": "back", "enabled": True, "x": 500, "y": 200}
started = time.time()


def check(condition, text):
    if not condition:
        raise AssertionError(text)
    results.append("ok  " + text)
    print(results[-1], flush=True)


def wait_for(condition, text, timeout=30.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = condition()
        if value:
            return value
        time.sleep(0.1)
    raise AssertionError("timed out: " + text)


class Handler(http.server.BaseHTTPRequestHandler):
    def _send(self, value):
        body = json.dumps(value).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/api/game":
            self._send({"status": "live", "sessionId": "s", "time": 900 + time.time() - started, "assetVersion": None,
                        "enemyTeam": [{"champ": e["champ"], "key": e["key"], "pos": e["role"], "level": 9,
                                       "spells": [s["name"] for s in e["spells"]], "spellIds": [s["id"] for s in e["spells"]],
                                       "treeIds": [8000, 8300], "spellHaste": 0} for e in spell_timer.DEMO]})
        else:
            self._send({"ok": True, "settings": settings, "preview": False})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        posts.append(body)
        settings.update({k: v for k, v in body.items() if k in settings})
        self._send({"ok": True, "settings": settings, "preview": False})

    def log_message(self, *args):
        pass


def chat_picture():
    """Chat as League draws it: light text with a dark edge over a busy picture."""
    image = Image.effect_noise((620, 150), 40).convert("RGB")
    image = Image.blend(image, Image.new("RGB", image.size, (30, 46, 32)), 0.75)
    draw, face = ImageDraw.Draw(image), spell_timer.font(17, bold=False)
    for row, (text, colour) in enumerate((
            ("14:00 Bob (Milio): gl hf everyone", (230, 230, 230)),
            ("14:12 LYON Isles (Milio): Pantheon Flash", (120, 190, 255)),
            ("14:15 Bob (Lux): Lee Sin Flash", (120, 190, 255)),
            ("14:19 Bob (Lux): Kayle used R - Divine Judgment", (120, 190, 255)))):
        draw.text((8, 8 + row * 34), text, font=face, fill=colour, stroke_width=1, stroke_fill=(0, 0, 0))
    return image


def main():
    spell_timer.use_real_pixels()
    api = spell_timer.Windows()
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.FindWindowW.restype = ctypes.c_void_p
    user32.IsWindowVisible.argtypes = [ctypes.c_void_p]
    user32.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.RECT)]
    find = lambda title: (lambda h: h if h and user32.IsWindowVisible(h) else None)(user32.FindWindowW(None, title))

    def rect(hwnd):
        r = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(r))
        return r.left, r.top, r.right, r.bottom

    def click(x, y, down=0x0002, up=0x0004):
        user32.SetCursorPos(x, y)
        time.sleep(0.15)
        user32.mouse_event(down, 0, 0, 0, 0)
        time.sleep(0.05)
        user32.mouse_event(up, 0, 0, 0, 0)
        time.sleep(0.5)

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    command = [sys.argv[1]] if len(sys.argv) > 1 else [sys.executable, str(ROOT / "tools" / "desktop_app.py")]
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        environment = {**os.environ, "LEAGUEHELPER_DATA_DIR": folder, "LEAGUEHELPER_PORT": str(server.server_port)}
        front = subprocess.Popen(["notepad.exe"])
        log_path = Path(folder) / "spelltimer-check.log"
        with open(log_path, "wb") as output:
            process = subprocess.Popen([*command, "--spell-timer"], env=environment, stdout=output, stderr=output)
        try:
            panel = wait_for(lambda: find("LeagueHelper spell timers"), "the panel appears")
            time.sleep(1.5)
            box = rect(panel)
            check(box[:2] == (500, 200), "the panel opens at its saved place, %dx%d" % (box[2] - box[0], box[3] - box[1]))
            # Put an ordinary window in front, as League would be.
            notepad = wait_for(api.u.GetForegroundWindow, "a front window")
            scale = max(1.0, ctypes.windll.user32.GetDpiForSystem() / 96)
            image, hits = spell_timer.render_panel(
                spelltimer.enemies_from_game({"enemyTeam": [
                    {"champ": e["champ"], "key": e["key"], "pos": e["role"], "spellIds": [s["id"] for s in e["spells"]],
                     "treeIds": [8000, 8300]} for e in spell_timer.DEMO]}),
                spelltimer.Timers(), 0, settings, None, scale, need_area=True)
            check(image.size == (box[2] - box[0], box[3] - box[1]), "the window is as large as its picture")
            centre = lambda h: (box[0] + (h[0][0] + h[0][2]) // 2, box[1] + (h[0][1] + h[0][3]) // 2)
            flash = next(h for h in hits if h[1] == "spell")
            area = tuple(box[i % 2] + flash[0][i] for i in range(4))
            before = ImageGrab.grab(area)
            click(*centre(flash))
            running = ImageGrab.grab(area)
            check(ImageChops.difference(before, running).getbbox() is not None, "a click starts the timer on screen")
            check(api.u.GetForegroundWindow() == notepad, "the click leaves the focus in the other window")
            late = wait_for(lambda: find("LeagueHelper late click"), "the late click buttons appear")
            spot = rect(late)
            before_late = ImageGrab.grab(area)
            click(spot[2] - 15, (spot[1] + spot[3]) // 2)
            check(ImageChops.difference(before_late, ImageGrab.grab(area)).getbbox() is not None, "the -10 s button changes the timer")
            check(api.u.GetForegroundWindow() == notepad, "the button leaves the focus alone too")
            click(*centre(flash), down=0x0008, up=0x0010)
            check(not find("LeagueHelper late click"), "clearing the timer hides the buttons")
            user32.SetCursorPos(5, 5)
            time.sleep(0.3)
            check(ImageChops.difference(before, ImageGrab.grab(area)).getbbox() is None, "a right click clears it")

            user32.SetCursorPos(box[0] + 20, box[1] + 8)
            time.sleep(0.15)
            user32.mouse_event(0x0002, 0, 0, 0, 0)
            for step in range(1, 6):
                user32.SetCursorPos(box[0] + 20 + step * 10, box[1] + 8 + step * 10)
                time.sleep(0.05)
            user32.mouse_event(0x0004, 0, 0, 0, 0)
            places = wait_for(lambda: [p for p in posts if "x" in p], "dragging saves a place")
            check(places == [{"x": 550, "y": 250}], "the drag saves where it was dropped: %s, window at %s" % (places, rect(panel)[:2]))
            check(rect(panel)[:2] == (550, 250), "dragging moves the panel and saves its place")

            button = next(h for h in hits if h[1] == "area")
            click(centre(button)[0] + 50, centre(button)[1] + 50)
            wait_for(lambda: find("LeagueHelper chat area"), "the chat area chooser opens")
            user32.SetCursorPos(100, 400)
            user32.mouse_event(0x0002, 0, 0, 0, 0)
            for x in (200, 350, 500):
                user32.SetCursorPos(x, 400 + x // 3)
                time.sleep(0.2)
            user32.mouse_event(0x0004, 0, 0, 0, 0)
            saved = wait_for(lambda: next((p["chatArea"] for p in posts if "chatArea" in p), None), "the area is saved")
            check(saved == [100, 400, 500, 566], "the chosen chat area is saved in real pixels: %s" % saved)
            check(api.u.GetForegroundWindow() == notepad, "choosing the area leaves the focus alone")
            time.sleep(7)
            status = [p["status"] for p in posts if "status" in p][-1]
            check(status["chat"] == "" and not status["message"], "nothing is read while League is not in front")
            settings["enabled"] = False
            wait_for(lambda: not find("LeagueHelper spell timers"), "switching it off hides the panel")
            check(process.poll() is None, "the process is still healthy")
        finally:
            subprocess.run(["taskkill.exe", "/PID", str(process.pid), "/T", "/F"], capture_output=True)
            front.kill()
            process.wait(10)
            print(log_path.read_text(encoding="utf-8", errors="replace"), flush=True)
            shown = Path(folder) / "logs" / "spelltimer.log"
            if shown.is_file():
                print(shown.read_text(encoding="utf-8", errors="replace"), flush=True)


def check_reading():
    enemies = [{**spell_timer.DEMO[1]}] + [{**spell_timer.DEMO[0], "key": c, "champ": c} for c in ("Pantheon", "Kayle")]
    clock = time.perf_counter()
    try:
        lines = spell_timer.windows_ocr(spell_timer.prepare(chat_picture()))
    except LookupError as exc:
        results.append("skipped: this Windows has no text recognition language: %s" % exc)
        return
    results.append("read in %.0f ms: %s" % ((time.perf_counter() - clock) * 1000, " | ".join(lines)))
    pings = [(p["sure"], [(e["champ"], s) for e, s in p["options"]])
             for p in (spelltimer.read_ping(line, enemies) for line in lines) if p]
    results.append("understood: %s" % pings)
    found = [options[0] for _, options in pings]
    check(found == [("Pantheon", "SummonerFlash"), ("Lee Sin", "SummonerFlash")],
          "both spell pings are found and the ultimate is ignored")


def check_riot_data():
    """The real files of this patch still have the fields that the timers read."""
    def get(path):
        with urllib.request.urlopen("https://ddragon.leagueoflegends.com/" + path, timeout=30) as response:
            return json.load(response)
    version = get("api/versions.json")[0]
    items = get("cdn/%s/data/en_US/item.json" % version)
    haste = spelltimer.ultimate_item_haste(items)
    with tempfile.TemporaryDirectory() as folder:
        art = spell_timer.Art(folder)
        art.use_version(version)
        for key in ("Kayle", "MonkeyKing", "Nidalee"):
            art.want_ultimate(key)
        wait_for(lambda: len(art.ultimates) == 3, "the ultimates are downloaded")
        wait_for(lambda: art.icon("spell", art.ultimates["Kayle"][1], 32), "the ultimate icon is downloaded")
    champions = get("cdn/%s/data/en_US/championFull.json" % version)["data"]
    found = {key: spelltimer.parse_ultimate(value) for key, value in champions.items()}
    results.append("patch %s: %d items with haste on ultimates; boots %s; Kayle %s; %d of %d ultimates can be timed, not: %s" % (
        version, len(haste), spelltimer.item_haste(items), found["Kayle"], sum(map(bool, found.values())), len(found),
        " ".join(key for key, value in found.items() if not value)))
    check(len(haste) > 30 and sum(map(bool, found.values())) > 140 and found["Nidalee"] is None, "Riot's data is understood")


if __name__ == "__main__":
    failed = False
    for part in (main, check_reading, check_riot_data):
        try:
            part()
        except BaseException:
            failed = True
            results.append(traceback.format_exc())
    print("::%s title=Spell timer::%s" % ("error" if failed else "notice", "\n".join(results).replace("%", "%25").replace("\r", "").replace("\n", "%0A")))
    sys.exit(1 if failed else 0)
