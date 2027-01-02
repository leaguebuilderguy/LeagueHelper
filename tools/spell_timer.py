"""The optional summoner spell timer window (ADR-029).

A small always-on-top window that takes clicks without taking focus from League.
It runs as its own process, started by desktop_app.py while the setting is on, so
a problem here cannot touch coaching or the overlay. It gets the match from the
local server, and while chat reading is on it looks at the chosen chat area only.
It never sends input to the game and never reads game memory.
"""
from __future__ import annotations

import asyncio
import ctypes
from ctypes import wintypes
import io
import json
import logging
import os
from pathlib import Path
import queue
import sys
import threading
import time
import urllib.request

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageGrab, ImageOps

from ui import spelltimer

log = logging.getLogger("leaguehelper.spelltimer")

POLL_SECONDS, IDLE_POLL_SECONDS = 2.0, 4.0
CHAT_SECONDS = 1.0
STATUS_SECONDS = 5.0
PROMPT_SECONDS = 10.0
LATE_MENU_SECONDS = 6.0
SOON_SECONDS = 30
BACK_RING_SECONDS = 10
MAX_GAME_GAP_SECONDS = 20.0
ICON_SIZES = {"small": 28, "medium": 34, "large": 42}
CDN = "https://ddragon.leagueoflegends.com/cdn/"
GAME_PROCESS = "league of legends.exe"

# The approved neutral palette. Colour only marks meaning.
PANEL, LINE = (20, 20, 20, 224), (255, 255, 255, 34)
TILE, TEXT, DIM = (38, 38, 38, 255), (237, 237, 237, 255), (154, 154, 154, 255)
SOON, GOOD = (227, 154, 76, 255), (111, 191, 139, 255)

DEMO = [{"key": key, "champ": champ, "role": role, "level": 9, "boots": 0, "cosmicPossible": cosmic,
         "spells": [{"id": s, "name": spelltimer.SPELL_NAMES[s]} for s in spells]}
        for key, champ, role, cosmic, spells in (
            ("Darius", "Darius", "TOP", False, ("SummonerFlash", "SummonerTeleport")),
            ("LeeSin", "Lee Sin", "JUNGLE", True, ("SummonerFlash",)),
            ("Ahri", "Ahri", "MIDDLE", False, ("SummonerFlash", "SummonerDot")),
            ("Jinx", "Jinx", "BOTTOM", False, ("SummonerFlash", "SummonerBarrier")),
            ("Nami", "Nami", "UTILITY", True, ("SummonerFlash", "SummonerExhaust")))]


# ── drawing (no Windows calls, so it can be tested anywhere) ─────────────────

def font(size, bold=True):
    for name in (("segoeuib.ttf", "Inter-SemiBold.otf", "DejaVuSans-Bold.ttf") if bold
                 else ("segoeui.ttf", "Inter-Regular.otf", "DejaVuSans.ttf")):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


class Art:
    """Riot's champion and spell icons, downloaded once per patch."""

    def __init__(self, folder):
        self.folder = Path(folder)
        self.version = None
        self.bases = {}
        self.ultimates = {}     # champion key -> (cooldowns, icon name), or None when it cannot be timed
        self._images = {}
        self._wanted = queue.Queue()
        self._asked = {}
        threading.Thread(target=self._download, name="SpellIcons", daemon=True).start()

    def use_version(self, version):
        if version and version != self.version:
            self.version = str(version)
            self._images.clear()
            self._asked.clear()
            self.ultimates = {}
            self._wanted.put(("data/en_US", "summoner"))

    def icon(self, kind, name, size):
        """A square icon, or None while it is missing."""
        source = self._images.get((kind, name))
        if source is None:
            if self.version and time.monotonic() - self._asked.get((kind, name), -60.0) >= 60.0:
                self._asked[(kind, name)] = time.monotonic()
                self._wanted.put((kind, name))
            return None
        key = (kind, name, size)
        if key not in self._images:
            # Riot's art has a dark frame, which looks like a second border here.
            self._images[key] = ImageOps.crop(source, source.width // 16).resize((size, size), Image.LANCZOS)
        return self._images[key]

    def want_ultimate(self, key):
        """Fetch a champion's ultimate once; it turns up in self.ultimates."""
        wanted = ("ultimate", key)
        if self.version and key not in self.ultimates and time.monotonic() - self._asked.get(wanted, -60.0) >= 60.0:
            self._asked[wanted] = time.monotonic()
            self._wanted.put(wanted)

    def _fetch(self, path, url):
        if path.is_file():
            return path.read_bytes()
        request = urllib.request.Request(url, headers={"User-Agent": "LeagueHelper/1.0"})
        with urllib.request.urlopen(request, timeout=15) as response:
            payload = response.read(4 * 1024 * 1024)
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_suffix(".part")
        part.write_bytes(payload)
        os.replace(part, path)
        return payload

    def _download(self):
        while True:
            kind, name = self._wanted.get()
            version = self.version
            try:
                folder = self.folder / "".join(c for c in version if c.isalnum() or c in ".-_")
                if name == "summoner":
                    data = json.loads(self._fetch(folder / "summoner.json", CDN + version + "/data/en_US/summoner.json"))
                    self.bases = {key: int(value["cooldown"][0]) for key, value in data["data"].items()
                                  if key in spelltimer.BASE_COOLDOWNS and value["cooldown"][0] >= 60}
                    continue
                if not str(name).replace("_", "").isalnum():
                    continue
                if kind == "ultimate":
                    data = json.loads(self._fetch(folder / (name + ".json"), "%s%s/data/en_US/champion/%s.json" % (CDN, version, name)))
                    if version == self.version:
                        self.ultimates = {**self.ultimates, name: spelltimer.parse_ultimate(data["data"][name])}
                    continue
                payload = self._fetch(folder / (name + ".png"), "%s%s/img/%s/%s.png" % (CDN, version, kind, name))
                self._images[(kind, name)] = Image.open(io.BytesIO(payload)).convert("RGBA")
            except Exception as exc:
                log.warning("icon %s %s not available: %s", kind, name, exc)


def _mask(size, radius):
    big = Image.new("L", (size[0] * 4, size[1] * 4), 0)
    ImageDraw.Draw(big).rounded_rectangle((0, 0, big.width - 1, big.height - 1), radius * 4, fill=255)
    return big.resize(size, Image.LANCZOS)


def _box(canvas, box, fill, outline=None, radius=6, width=1):
    """A rounded box with smooth corners."""
    size = (box[2] - box[0], box[3] - box[1])
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    outer = _mask(size, radius)
    if outline:
        layer.paste(Image.new("RGBA", size, outline), box[:2], outer)
        inner = (size[0] - 2 * width, size[1] - 2 * width)
        layer.paste(Image.new("RGBA", inner, fill), (box[0] + width, box[1] + width), _mask(inner, max(1, radius - width)))
    else:
        layer.paste(Image.new("RGBA", size, fill), box[:2], outer)
    # paste() blends alpha too; keep the corner coverage exact.
    alpha = Image.new("L", canvas.size, 0)
    alpha.paste(outer, box[:2])
    layer.putalpha(ImageChops.multiply(layer.getchannel("A"), alpha))
    canvas.alpha_composite(layer)


def _tile(canvas, art, kind, name, label, xy, size, dimmed=False, ring=None):
    icon = art.icon(kind, name, size) if art else None
    tile = Image.new("RGBA", (size, size), TILE)
    if icon is not None:
        tile.alpha_composite(icon)
    else:
        face = font(max(8, size * 30 // 100))
        ImageDraw.Draw(tile).text((size / 2, size / 2), label[:3], font=face, fill=DIM, anchor="mm")
    if dimmed:
        tile = Image.blend(tile, Image.new("RGBA", tile.size, (12, 12, 12, 255)), 0.72)
    canvas.paste(tile, xy, _mask((size, size), max(3, size // 7)))
    if ring:
        draw = ImageDraw.Draw(canvas)
        draw.rounded_rectangle((xy[0] - 2, xy[1] - 2, xy[0] + size + 1, xy[1] + size + 1),
                               max(3, size // 7) + 2, outline=ring, width=2)


def timer_label(end, now, display):
    left = end - now
    if left <= 0:
        return ""
    if display == "back":
        return spelltimer.clock(end)
    left = int(left + 0.999)
    return spelltimer.clock(left) if left >= 60 else str(left)


def render_panel(enemies, timers, now, settings, art=None, scale=1.0, need_area=False, chat_state=""):
    """Draw the timers. Returns (image, hits): hits are (box, action, enemy, spell id)."""
    icon = round(ICON_SIZES[settings["size"]] * scale)
    pad, gap = round(6 * scale), round(5 * scale)
    tick = round(icon * 0.5)
    ticks = any(enemy["cosmicPossible"] for enemy in enemies)
    columns = 4 if settings["ultimates"] else 3
    width = 2 * pad + columns * icon + (columns - 1) * gap + (tick + gap if ticks else 0)
    header = 0 if settings["locked"] else round(14 * scale)
    button = round(24 * scale) if need_area else 0
    height = 2 * pad + header + button + len(enemies) * (icon + gap) - gap
    image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    _box(image, (0, 0, width, height), PANEL, LINE, radius=round(8 * scale))
    draw = ImageDraw.Draw(image)
    hits, y = [], pad
    if header:
        dot, middle = max(1, round(1.2 * scale)), y + header // 2 - round(3 * scale)
        for column in range(-3, 4):
            x = width // 2 + round(column * 5 * scale)
            draw.ellipse((x - dot, middle - dot, x + dot, middle + dot), fill=DIM)
        hits.append(((0, 0, width, pad + header), "drag", None, None))
        y += header
    if chat_state:
        r = max(2, round(2.5 * scale))
        x, top = width - pad - r, pad
        draw.ellipse((x - r, top, x + r, top + 2 * r), fill=GOOD if chat_state == "ok" else SOON)
    if button:
        box = (pad, y, width - pad, y + button - gap)
        _box(image, box, (58, 46, 32, 255), SOON, radius=round(5 * scale))
        draw.text(((box[0] + box[2]) / 2, (box[1] + box[3]) / 2), "Set chat area",
                  font=font(round(10.5 * scale)), fill=TEXT, anchor="mm")
        hits.append((box, "area", None, None))
        y += button
    for enemy in enemies:
        x = pad
        _tile(image, art, "champion", enemy["key"], enemy["champ"], (x, y), icon)
        hits.append(((x, y, x + icon, y + icon), "haste", enemy, None))
        extra = timers.extra.get(enemy["key"], 0)
        if extra:
            high = round(icon * 0.42)
            _box(image, (x, y + icon - high, x + icon, y + icon), (20, 20, 20, 230), radius=max(2, round(3 * scale)))
            draw.text((x + icon / 2, y + icon - high / 2), "+%d" % extra, font=font(max(8, round(high * 0.72))),
                      fill=TEXT, anchor="mm")
        x += icon + gap
        for spell in enemy["spells"]:
            end = timers.ends.get((enemy["key"], spell["id"]))
            label = timer_label(end, now, settings["display"]) if end else ""
            kind, learned = ("spell", spell["id"]), True
            if spell["id"] == spelltimer.ULTIMATE:
                x = pad + 3 * (icon + gap)      # one column, also beside a jungler
                kind = ("spell", enemy["ultimate"][1])
                learned = spelltimer.ultimate_rank(enemy.get("level"), len(enemy["ultimate"][0])) > 0
            fresh = bool(end) and not label and now - end < BACK_RING_SECONDS
            _tile(image, art, *kind, spelltimer.spell_name(spell["id"]), (x, y), icon,
                  dimmed=bool(label) or not learned, ring=GOOD if fresh else None)
            if label:
                face = font(round(icon * (0.34 if len(label) > 4 else 0.4)))
                draw.text((x + icon / 2, y + icon / 2), label, font=face, anchor="mm",
                          fill=SOON if end - now <= SOON_SECONDS else TEXT,
                          stroke_width=max(1, round(scale)), stroke_fill=(0, 0, 0, 255))
            hits.append(((x, y, x + icon, y + icon), "spell", enemy, spell["id"]))
            x += icon + gap
        if enemy["cosmicPossible"]:
            on = enemy["key"] in timers.cosmic
            x = width - pad - tick
            top = y + (icon - tick) // 2
            box = (x, top, x + tick, top + tick)
            _box(image, box, TEXT if on else TILE, None if on else (96, 96, 96, 255), radius=max(3, tick // 4))
            draw.text((x + tick / 2, top + tick / 2), "CI", font=font(max(8, round(tick * 0.52))),
                      fill=(20, 20, 20, 255) if on else DIM, anchor="mm")
            hits.append((box, "cosmic", enemy, None))
        y += icon + gap
    return image, hits


def _shorten(text, face, width):
    if face.getlength(text) <= width:
        return text
    while text and face.getlength(text + "…") > width:
        text = text[:-1]
    return text.rstrip() + "…"


def render_prompt(ping, art=None, scale=1.0, share=1.0):
    """The question for a ping that was not fully recognised: two choices, or neither."""
    s = lambda value: round(value * scale)
    width, height, pad = s(258), s(134), s(10)
    image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    _box(image, (0, 0, width, height), PANEL[:3] + (244,), LINE, radius=s(8))
    draw = ImageDraw.Draw(image)
    draw.text((pad, s(9)), "Which spell was used?", font=font(s(13)), fill=TEXT)
    small = font(s(11), bold=False)
    draw.text((pad, s(28)), _shorten("Chat: “%s”" % ping["text"], small, width - 2 * pad), font=small, fill=DIM)
    hits, y = [], s(48)
    for index, (enemy, spell) in enumerate(ping["options"]):
        box = (pad, y, width - pad, y + s(26))
        _box(image, box, (46, 46, 46, 255) if index == 0 else (32, 32, 32, 255),
             (150, 150, 150, 255) if index == 0 else (66, 66, 66, 255), radius=s(5))
        _tile(image, art, "champion", enemy["key"], enemy["champ"], (box[0] + s(4), y + s(4)), s(18))
        picture = enemy["ultimate"][1] if spell == spelltimer.ULTIMATE else spell
        _tile(image, art, "spell", picture, spelltimer.spell_name(spell), (box[0] + s(25), y + s(4)), s(18))
        draw.text((box[0] + s(50), y + s(13)), "%s %s" % (enemy["champ"], spelltimer.spell_name(spell)),
                  font=font(s(12)), fill=TEXT, anchor="lm")
        hits.append((box, "choose", enemy, spell))
        y += s(30)
    draw.text((width / 2, y + s(8)), "Neither", font=font(s(11), bold=False), fill=DIM, anchor="mm")
    hits.append(((pad, y, width - pad, height), "dismiss", None, None))
    draw.rectangle((pad, height - s(5), pad + round((width - 2 * pad) * max(0.0, min(1.0, share))), height - s(4)), fill=DIM)
    return image, hits


def render_late(height, scale=1.0):
    """The two corrections for a late click, shown beside the row that was clicked."""
    pad, gap, button = round(4 * scale), round(4 * scale), round(38 * scale)
    image = Image.new("RGBA", (2 * pad + 2 * button + gap, height), (0, 0, 0, 0))
    _box(image, (0, 0, image.width, height), PANEL[:3] + (244,), LINE, radius=round(8 * scale))
    draw, hits = ImageDraw.Draw(image), []
    for index, seconds in enumerate(spelltimer.LATE_SECONDS):
        x = pad + index * (button + gap)
        box = (x, pad, x + button, height - pad)
        _box(image, box, (46, 46, 46, 255), (96, 96, 96, 255), radius=round(5 * scale))
        draw.text((x + button / 2, height / 2), "\u2212%d s" % seconds, font=font(round(12 * scale)), fill=TEXT, anchor="mm")
        hits.append((box, "late", None, seconds))
    return image, hits


def render_picker(size, box, scale=1.0):
    """Dimmed screen with the chosen chat area cut out."""
    image = Image.new("RGBA", size, (0, 0, 0, 120))
    draw = ImageDraw.Draw(image)
    if box:
        draw.rectangle(box, fill=(0, 0, 0, 1), outline=TEXT, width=max(2, round(2 * scale)))
    draw.text((size[0] / 2, size[1] * 0.12), "Drag a box around the whole chat", font=font(round(24 * scale)),
              fill=TEXT, anchor="mm")
    draw.text((size[0] / 2, size[1] * 0.12 + 30 * scale), "Right click to cancel", font=font(round(14 * scale), False),
              fill=TEXT, anchor="mm")
    return image


def hit_at(hits, x, y):
    return next((hit for hit in reversed(hits) if hit[0][0] <= x < hit[0][2] and hit[0][1] <= y < hit[0][3]), None)


# ── reading the chat area ───────────────────────────────────────────────────

def prepare(image):
    """Chat is light or coloured text, so keep the brightest channel and enlarge it."""
    red, green, blue = image.convert("RGB").split()
    grey = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    return grey.resize((grey.width * 2, grey.height * 2), Image.LANCZOS)


def is_blank(image):
    low, high = image.convert("L").getextrema()
    return high - low < 4


def windows_ocr(image):
    """Text lines in the image, read by the OCR that is part of Windows."""
    from winrt.windows.globalization import Language
    from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.storage.streams import DataWriter

    engine = OcrEngine.try_create_from_language(Language("en-US")) or \
        OcrEngine.try_create_from_user_profile_languages()
    if engine is None:
        raise LookupError("Windows text recognition is missing. In Windows Settings > Time & language > "
                          "Language, add English (United States).")
    writer = DataWriter()
    writer.write_bytes(image.convert("RGBA").tobytes("raw", "BGRA"))
    bitmap = SoftwareBitmap.create_copy_from_buffer(
        writer.detach_buffer(), BitmapPixelFormat.BGRA8, image.width, image.height)

    async def read():
        return await engine.recognize_async(bitmap)

    return [line.text for line in asyncio.run(read()).lines]


class ChatWatcher(threading.Thread):
    """Reads the chosen area once a second, only while League is in front."""

    def __init__(self, emit, grab=None, read=windows_ocr, in_front=None):
        super().__init__(name="SpellChat", daemon=True)
        self.emit = emit
        self.area = None          # None switches reading off
        self.state, self.message = "", ""
        self._grab = grab or (lambda area: ImageGrab.grab(bbox=tuple(area), all_screens=True))
        self._read = read
        self._in_front = in_front or league_in_front
        self._blank = 0

    def step(self):
        area = self.area
        if area is None:
            self.state, self.message, self._blank = "", "", 0
            return
        if not self._in_front():
            return
        image = self._grab(area)
        self._blank = self._blank + 1 if is_blank(image) else 0
        if self._blank >= 5:
            self.state = "problem"
            self.message = "The chat area looks empty. Set League to Borderless, or choose the area again."
            return
        lines = self._read(prepare(image))
        self.state, self.message = "ok", ""
        if self.area == area:
            self.emit(("chat", lines))

    def run(self):
        while True:
            pause = CHAT_SECONDS
            try:
                self.step()
            except Exception as exc:
                text = str(exc) if isinstance(exc, LookupError) else "Chat could not be read (%s)." % type(exc).__name__
                if text != self.message:
                    log.warning("chat reading failed: %s: %s", type(exc).__name__, exc)
                self.state, self.message = "problem", text
                pause = 10.0
            time.sleep(pause)


# ── Windows ─────────────────────────────────────────────────────────────────

WM_DESTROY, WM_MOUSEACTIVATE, WM_MOUSEMOVE = 0x0002, 0x0021, 0x0200
WM_LBUTTONDOWN, WM_LBUTTONUP, WM_RBUTTONDOWN, WM_CAPTURECHANGED = 0x0201, 0x0202, 0x0204, 0x0215
MA_NOACTIVATE = 3
EX_STYLE = 0x00080000 | 0x08000000 | 0x00000080 | 0x00000008  # layered, no-activate, tool window, topmost


class _BitmapInfo(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("width", wintypes.LONG), ("height", wintypes.LONG),
                ("planes", wintypes.WORD), ("bits", wintypes.WORD), ("compression", wintypes.DWORD),
                ("image_size", wintypes.DWORD), ("xppm", wintypes.LONG), ("yppm", wintypes.LONG),
                ("used", wintypes.DWORD), ("important", wintypes.DWORD), ("colors", wintypes.DWORD * 3)]


class _Blend(ctypes.Structure):
    _fields_ = [("op", ctypes.c_ubyte), ("flags", ctypes.c_ubyte), ("alpha", ctypes.c_ubyte), ("format", ctypes.c_ubyte)]


class Windows:
    """The few Win32 calls that are needed, with their types declared once."""

    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._load()
        return cls._instance

    def _load(self):
        pointer, handle = ctypes.POINTER, ctypes.c_void_p
        self.u = ctypes.WinDLL("user32", use_last_error=True)
        self.g = ctypes.WinDLL("gdi32", use_last_error=True)
        self.k = ctypes.WinDLL("kernel32", use_last_error=True)
        self.proc_type = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, handle, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t)

        class WindowClass(ctypes.Structure):
            _fields_ = [("style", wintypes.UINT), ("proc", self.proc_type), ("extra", ctypes.c_int),
                        ("window_extra", ctypes.c_int), ("instance", handle), ("icon", handle), ("cursor", handle),
                        ("background", handle), ("menu", wintypes.LPCWSTR), ("name", wintypes.LPCWSTR)]
        self.WindowClass = WindowClass

        def declare(library, name, result, *arguments):
            function = getattr(library, name)
            function.restype, function.argtypes = result, arguments

        u, g, k, integer = self.u, self.g, self.k, ctypes.c_int
        declare(u, "DefWindowProcW", ctypes.c_ssize_t, handle, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t)
        declare(u, "RegisterClassW", wintypes.ATOM, pointer(WindowClass))
        declare(u, "LoadCursorW", handle, handle, handle)
        declare(u, "CreateWindowExW", handle, wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                integer, integer, integer, integer, handle, handle, handle, handle)
        declare(u, "DestroyWindow", wintypes.BOOL, handle)
        declare(u, "ShowWindow", wintypes.BOOL, handle, integer)
        declare(u, "SetWindowPos", wintypes.BOOL, handle, handle, integer, integer, integer, integer, wintypes.UINT)
        declare(u, "SetCapture", handle, handle)
        declare(u, "ReleaseCapture", wintypes.BOOL)
        declare(u, "GetDC", handle, handle)
        declare(u, "ReleaseDC", integer, handle, handle)
        declare(u, "UpdateLayeredWindow", wintypes.BOOL, handle, handle, pointer(wintypes.POINT), pointer(wintypes.SIZE),
                handle, pointer(wintypes.POINT), wintypes.DWORD, pointer(_Blend), wintypes.DWORD)
        declare(u, "PeekMessageW", wintypes.BOOL, pointer(wintypes.MSG), handle, wintypes.UINT, wintypes.UINT, wintypes.UINT)
        declare(u, "DispatchMessageW", ctypes.c_ssize_t, pointer(wintypes.MSG))
        declare(u, "MsgWaitForMultipleObjects", wintypes.DWORD, wintypes.DWORD, handle, wintypes.BOOL, wintypes.DWORD, wintypes.DWORD)
        declare(u, "GetForegroundWindow", handle)
        declare(u, "GetWindowThreadProcessId", wintypes.DWORD, handle, pointer(wintypes.DWORD))
        declare(u, "GetCursorPos", wintypes.BOOL, pointer(wintypes.POINT))
        declare(u, "GetSystemMetrics", integer, integer)
        declare(g, "CreateCompatibleDC", handle, handle)
        declare(g, "CreateDIBSection", handle, handle, pointer(_BitmapInfo), wintypes.UINT, pointer(handle), handle, wintypes.DWORD)
        declare(g, "SelectObject", handle, handle, handle)
        declare(g, "DeleteObject", wintypes.BOOL, handle)
        declare(g, "DeleteDC", wintypes.BOOL, handle)
        declare(k, "GetModuleHandleW", handle, wintypes.LPCWSTR)
        declare(k, "OpenProcess", handle, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        declare(k, "QueryFullProcessImageNameW", wintypes.BOOL, handle, wintypes.DWORD, wintypes.LPWSTR, pointer(wintypes.DWORD))
        declare(k, "CloseHandle", wintypes.BOOL, handle)

    def screen(self):
        """(left, top, width, height) of all displays together."""
        return tuple(self.u.GetSystemMetrics(index) for index in (76, 77, 78, 79))

    def cursor(self):
        point = wintypes.POINT()
        self.u.GetCursorPos(ctypes.byref(point))
        return point.x, point.y

    def front_process(self):
        pid = wintypes.DWORD()
        self.u.GetWindowThreadProcessId(self.u.GetForegroundWindow(), ctypes.byref(pid))
        process = self.k.OpenProcess(0x1000, False, pid.value)
        if not process:
            return ""
        try:
            size = wintypes.DWORD(1024)
            name = ctypes.create_unicode_buffer(size.value)
            ok = self.k.QueryFullProcessImageNameW(process, 0, name, ctypes.byref(size))
            return os.path.basename(name.value).lower() if ok else ""
        finally:
            self.k.CloseHandle(process)

    def pump(self, timeout):
        """Wait up to timeout seconds, then handle every waiting message."""
        self.u.MsgWaitForMultipleObjects(0, None, False, int(timeout * 1000), 0x04FF)
        message = wintypes.MSG()
        while self.u.PeekMessageW(ctypes.byref(message), None, 0, 0, 1):
            self.u.DispatchMessageW(ctypes.byref(message))


def league_in_front():
    return Windows().front_process() == GAME_PROCESS


class LayeredWindow:
    """A window drawn from one picture. Clicking it leaves the focus where it was."""

    _class_name = None
    _windows = {}
    _proc = None

    def __init__(self, title, on_mouse):
        self.api = Windows()
        self.on_mouse = on_mouse      # on_mouse(event, x, y): down, up, move, right
        self.visible = False
        self.position = (0, 0)
        self._register()
        self.hwnd = self.api.u.CreateWindowExW(EX_STYLE, self._class_name, title, 0x80000000,
                                               0, 0, 1, 1, None, None, self.api.k.GetModuleHandleW(None), None)
        if not self.hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        LayeredWindow._windows[self.hwnd] = self

    def _register(self):
        cls = LayeredWindow
        if cls._class_name:
            return
        cls._proc = self.api.proc_type(cls._dispatch)
        window_class = self.api.WindowClass()
        window_class.proc = cls._proc
        window_class.instance = self.api.k.GetModuleHandleW(None)
        window_class.cursor = self.api.u.LoadCursorW(None, ctypes.c_void_p(32512))
        window_class.name = "LeagueHelperSpellTimer"
        if not self.api.u.RegisterClassW(ctypes.byref(window_class)):
            raise ctypes.WinError(ctypes.get_last_error())
        cls._class_name = window_class.name

    @staticmethod
    def _dispatch(hwnd, message, wparam, lparam):
        window = LayeredWindow._windows.get(hwnd)
        if message == WM_MOUSEACTIVATE:
            return MA_NOACTIVATE
        event = {WM_LBUTTONDOWN: "down", WM_LBUTTONUP: "up", WM_MOUSEMOVE: "move",
                 WM_RBUTTONDOWN: "right", WM_CAPTURECHANGED: "lost"}.get(message)
        if window is not None and event:
            try:
                window.on_mouse(event, ctypes.c_short(lparam & 0xFFFF).value, ctypes.c_short(lparam >> 16 & 0xFFFF).value)
            except Exception:
                log.exception("mouse event failed")
            return 0
        return Windows().u.DefWindowProcW(hwnd, message, wparam, lparam)

    def show(self, image, position):
        u, g = self.api.u, self.api.g
        info = _BitmapInfo(size=40, width=image.width, height=-image.height, planes=1, bits=32)
        bits = ctypes.c_void_p()
        screen = u.GetDC(None)
        memory = g.CreateCompatibleDC(screen)
        bitmap = g.CreateDIBSection(memory, ctypes.byref(info), 0, ctypes.byref(bits), None, 0)
        try:
            if not bitmap:
                raise ctypes.WinError(ctypes.get_last_error())
            pixels = image.convert("RGBa").tobytes("raw", "BGRa")
            ctypes.memmove(bits, pixels, len(pixels))
            previous = g.SelectObject(memory, bitmap)
            done = u.UpdateLayeredWindow(
                self.hwnd, screen, ctypes.byref(wintypes.POINT(*position)), ctypes.byref(wintypes.SIZE(*image.size)),
                memory, ctypes.byref(wintypes.POINT(0, 0)), 0, ctypes.byref(_Blend(0, 0, 255, 1)), 2)
            error = ctypes.get_last_error()
            g.SelectObject(memory, previous)
            if not done:
                raise ctypes.WinError(error)
        finally:
            if bitmap:
                g.DeleteObject(bitmap)
            g.DeleteDC(memory)
            u.ReleaseDC(None, screen)
        self.position = tuple(position)
        if not self.visible:
            self.visible = True
            u.ShowWindow(self.hwnd, 4)
            self.raise_up()

    def move(self, position):
        self.position = tuple(position)
        self.api.u.SetWindowPos(self.hwnd, None, position[0], position[1], 0, 0, 0x0001 | 0x0004 | 0x0010)

    def raise_up(self):
        self.api.u.SetWindowPos(self.hwnd, ctypes.c_void_p(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)

    def hide(self):
        if self.visible:
            self.visible = False
            self.api.u.ShowWindow(self.hwnd, 0)

    def capture(self):
        self.api.u.SetCapture(self.hwnd)

    def release(self):
        self.api.u.ReleaseCapture()


# ── the program ─────────────────────────────────────────────────────────────

class Server:
    def __init__(self, port):
        self.base = "http://127.0.0.1:%d" % port

    def get(self, path):
        with urllib.request.urlopen(self.base + path, timeout=5) as response:
            return json.loads(response.read().decode("utf-8"))

    def post(self, payload):
        request = urllib.request.Request(self.base + "/api/spell-timer", data=json.dumps(payload).encode("utf-8"),
                                         headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=5) as response:
            return json.loads(response.read().decode("utf-8"))


class SpellTimerApp:
    def __init__(self, server, art, window_factory=LayeredWindow, watcher=None, screen=None, scale=1.0, now=time.monotonic):
        self.server, self.art, self.scale, self._now = server, art, scale, now
        self.events = queue.Queue()
        self.outbox = queue.Queue()
        self.timers = spelltimer.Timers()
        self.settings = dict(spelltimer.DEFAULTS)
        self.reader = spelltimer.ChatReader(now)
        self.watcher = watcher or ChatWatcher(self.events.put)
        self.enemies, self.session, self.preview = [], None, False
        self._rows = []               # the enemies without their ultimates
        self._game_time, self._game_read_at, self._seen_game_at = 0.0, now(), None
        self.prompt, self.prompt_until, self.last_ping = None, 0.0, ""
        self.panel = window_factory("LeagueHelper spell timers", self.on_panel)
        self.question = window_factory("LeagueHelper spell question", self.on_question)
        self.late = window_factory("LeagueHelper late click", self.on_late)
        self.picker = window_factory("LeagueHelper chat area", self.on_picker)
        self._screen = screen or (lambda: Windows().screen())
        self._cursor = lambda: Windows().cursor()
        self._hits, self._question_hits, self._late_hits = [], [], []
        self._late_key, self._late_until = None, 0.0
        self._grab = self._pick_from = self._pick_box = None
        self._drawn = self._question_drawn = None
        self._raised_at = 0.0

    # time and data
    def game_time(self):
        return self._game_time + (self._now() - self._game_read_at)

    def apply(self, snapshot, game):
        """Take in the newest settings and match from the server."""
        saved = snapshot["settings"]
        if self._grab or not self.outbox.empty():
            # Our own newer position or area has not been saved yet.
            saved = {**saved, **{key: self.settings[key] for key in ("x", "y", "chatArea")}}
        self.settings = saved
        rows = self._rows
        live = game.get("status") == "live" and game.get("enemyTeam")
        if live:
            self.art.use_version(game.get("assetVersion"))
            self.timers.bases = self.art.bases
            if game.get("sessionId") != self.session or self.preview:
                self.session, self.preview = game.get("sessionId"), False
                self.timers.clear()
                self.reader.restart()
                self.close_question()
            rows = spelltimer.enemies_from_game(game)
            self._seen_game_at = self._now()
            self._game_time, self._game_read_at = float(game.get("time") or 0.0), self._now()
        elif snapshot.get("preview"):
            self.art.use_version(game.get("assetVersion"))
            if not self.preview:
                self.preview, self.session, rows = True, None, DEMO
                self.timers.clear()
                self._game_time, self._game_read_at = 900.0, self._now()
        elif self.preview or self._seen_game_at is None or game.get("status") == "no_game" \
                or self._now() - self._seen_game_at > MAX_GAME_GAP_SECONDS:
            self.preview, self.session, rows, self._seen_game_at = False, None, [], None
            self.timers.clear()
            self.close_question()
        self._rows = rows
        if self.settings["ultimates"]:
            for enemy in rows:
                self.art.want_ultimate(enemy["key"])
            self.enemies = spelltimer.with_ultimates(rows, self.art.ultimates)
        else:
            self.enemies = rows
            self.timers.drop_ultimates()
        reading = self.settings["enabled"] and self.settings["chat"] and self.enemies and not self.preview
        area = self.settings["chatArea"] if reading and self._pick_from is None else None
        if area != self.watcher.area:
            self.watcher.area = area
            self.reader.restart()

    def save(self, **changes):
        self.settings = {**self.settings, **changes}
        self.outbox.put(changes)

    def status(self):
        return {"chat": self.watcher.state, "message": self.watcher.message, "lastPing": self.last_ping}

    # chat
    def on_chat(self, lines):
        now = self.game_time()
        for ping in self.reader.read(lines, self.enemies, now):
            options = [(enemy, spell) for enemy, spell in ping["options"]
                       if self.timers.left((enemy["key"], spell), now) <= 0]
            if ping["sure"]:
                for enemy, spell in options:
                    if self.timers.start(enemy, spell, now, ping["usedAt"], ping["remaining"]):
                        self._heard(enemy, spell)
            elif options and self.settings["ask"]:
                self.prompt = {**ping, "options": options}
                self.prompt_until = self._now() + PROMPT_SECONDS

    def _heard(self, enemy, spell):
        self.last_ping = "%s %s" % (enemy["champ"], spelltimer.spell_name(spell))

    def close_question(self):
        self.prompt, self._question_drawn = None, None
        self.question.hide()

    def close_late(self):
        self._late_key = None
        self.late.hide()

    def open_late(self, key, row):
        """Offer the corrections beside the clicked row for a few seconds."""
        if self.prompt:
            return
        self._late_key, self._late_until = key, self._now() + LATE_MENU_SECONDS
        image, self._late_hits = render_late(row[3] - row[1], self.scale)
        self.late.show(image, (self._beside(image.width), self.panel.position[1] + row[1]))

    def _beside(self, width):
        """Left of the panel, or right of it where the screen ends."""
        x = self.panel.position[0]
        if x - width - 8 >= self._screen()[0]:
            return x - width - 8
        return x + max((hit[0][2] for hit in self._hits), default=0) + 14

    # mouse
    def on_late(self, event, x, y):
        hit = hit_at(self._late_hits, x, y)
        if event != "down" or not hit or not self._late_key:
            return
        self.timers.earlier(self._late_key, hit[3], self.game_time())
        self._late_until = self._now() + LATE_MENU_SECONDS
        self.draw()

    def on_panel(self, event, x, y):
        if event == "move" and self._grab:
            cx, cy = self._cursor()
            self.settings = {**self.settings, "x": cx - self._grab[0], "y": cy - self._grab[1]}
            self.panel.move((self.settings["x"], self.settings["y"]))
            return
        if event in ("up", "lost") and self._grab:
            if event == "up":
                left, top = self.panel.position
                self.panel.move((left + x - self._grab[0], top + y - self._grab[1]))
            self._grab = None
            self.save(x=self.panel.position[0], y=self.panel.position[1])
            if event == "up":
                self.panel.release()
            return
        hit = hit_at(self._hits, x, y)
        if not hit or event not in ("down", "right"):
            return
        row, action, enemy, spell = hit
        if enemy:
            # The picture can be older than the newest level and items.
            enemy = next((e for e in self.enemies if e["key"] == enemy["key"]), enemy)
        now = self.game_time()
        self.close_late()
        if event == "right":
            if action == "spell":
                self.timers.reset((enemy["key"], spell))
            elif action == "haste":
                self.timers.add_haste(enemy, -spelltimer.EXTRA_HASTE_STEP, now)
        elif action == "drag":
            # Where the press happened, not where a fast mouse is by now.
            self._grab = (x, y)
            self.panel.capture()
        elif action == "spell":
            self.timers.start(enemy, spell, now)
            if self.timers.left((enemy["key"], spell), now) > 0:
                self.open_late((enemy["key"], spell), row)
        elif action == "haste":
            self.timers.add_haste(enemy, spelltimer.EXTRA_HASTE_STEP, now)
        elif action == "cosmic":
            self.timers.toggle_cosmic(enemy, now)
        elif action == "area":
            self.start_picking()
        self.draw()

    def on_question(self, event, x, y):
        hit = hit_at(self._question_hits, x, y)
        if event != "down" or not hit or not self.prompt:
            return
        ping, (_, action, enemy, spell) = self.prompt, hit
        if action == "choose" and self.timers.start(enemy, spell, self.game_time(), ping["usedAt"], ping["remaining"]):
            self._heard(enemy, spell)
        self.close_question()
        self.draw()

    def start_picking(self):
        self._pick_from, self._pick_box = (), None
        self.panel.hide()
        self._draw_picker()

    def on_picker(self, event, x, y):
        if event == "right":
            self.stop_picking()
        elif event == "down":
            self._pick_from = (x, y)
            self.picker.capture()
        elif self._pick_from and event in ("move", "up"):
            left, top = self._pick_from
            box = (min(left, x), min(top, y), max(left, x), max(top, y))
            if event == "move":
                self._pick_box = box
                self._draw_picker()
                return
            self.picker.release()
            if box[2] - box[0] < spelltimer.CHAT_MIN_WIDTH or box[3] - box[1] < spelltimer.CHAT_MIN_HEIGHT:
                self._pick_from, self._pick_box = (), None
                self._draw_picker()
                return
            sx, sy = self._screen()[:2]
            self.stop_picking()
            self.save(chatArea=[box[0] + sx, box[1] + sy, box[2] + sx, box[3] + sy])

    def _draw_picker(self):
        left, top, width, height = self._screen()
        self.picker.show(render_picker((width, height), self._pick_box, self.scale), (left, top))

    def stop_picking(self):
        self._pick_from = self._pick_box = self._drawn = None
        self.picker.hide()

    # drawing
    def _place(self, size):
        """The saved place, kept fully on the screen; by default the right edge."""
        left, top, width, height = self._screen()
        x, y = self.settings["x"], self.settings["y"]
        if x is None or y is None:
            x, y = left + width - size[0] - 24, top + height // 3
        return (max(left, min(x, left + width - size[0])), max(top, min(y, top + height - size[1])))

    def draw(self):
        if self._pick_from is not None:
            return
        if not self.enemies or not self.settings["enabled"]:
            self.panel.hide()
            self._drawn = None
            self.close_question()
            self.close_late()
            return
        now = self.game_time()
        need_area = self.settings["chat"] and not self.settings["chatArea"]
        state = self.watcher.state if self.watcher.area else ""
        if not self._grab:
            labels = tuple((key, timer_label(end, now, self.settings["display"]), end - now <= SOON_SECONDS,
                            now - end < BACK_RING_SECONDS) for key, end in sorted(self.timers.ends.items()))
            look = (labels, tuple(sorted(self.timers.cosmic)), need_area, state, len(self.art._images),
                    tuple((e["key"], e["cosmicPossible"], tuple(s["id"] for s in e["spells"])) for e in self.enemies),
                    tuple(str(self.settings[k]) for k in ("x", "y", "size", "display", "locked", "ultimates")),
                    tuple(spelltimer.ultimate_rank(e.get("level")) for e in self.enemies if e.get("ultimate")), self._screen())
            if look != self._drawn or not self.panel.visible:
                image, self._hits = render_panel(self.enemies, self.timers, now, self.settings, self.art,
                                                 self.scale, need_area, state)
                self.panel.show(image, self._place(image.size))
                self._drawn = look
        if self._late_key and (self.prompt or self._now() > self._late_until
                               or self.timers.left(self._late_key, now) <= 0):
            self.close_late()
        if self.prompt:
            share = (self.prompt_until - self._now()) / PROMPT_SECONDS
            if share <= 0:
                self.close_question()
            elif self._question_drawn != (id(self.prompt), int(share * 40)):
                self._question_drawn = (id(self.prompt), int(share * 40))
                image, self._question_hits = render_prompt(self.prompt, self.art, self.scale, share)
                self.question.show(image, (self._beside(image.width), self.panel.position[1]))

    def tick(self):
        while True:
            try:
                kind, value = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == "data":
                self.apply(*value)
            elif kind == "chat":
                self.on_chat(value)
        self.draw()
        if self._now() - self._raised_at > 2.0:
            self._raised_at = self._now()
            for window in (self.panel, self.question, self.late):
                if window.visible and not self._grab:
                    window.raise_up()

    # background work
    def _sync(self):
        """Talk to the local server, away from the window thread."""
        status_at = 0.0
        while True:
            game = {}
            try:
                while not self.outbox.empty():
                    self.server.post(self.outbox.queue[0])
                    self.outbox.get()
                if self._now() - status_at > STATUS_SECONDS:
                    snapshot = self.server.post({"status": self.status()})
                    status_at = self._now()
                else:
                    snapshot = self.server.get("/api/spell-timer")
                game = self.server.get("/api/game")
                self.events.put(("data", (snapshot, game)))
            except Exception as exc:
                log.warning("server not reachable: %s", exc)
            deadline = self._now() + (POLL_SECONDS if game.get("status") == "live" or self.preview else IDLE_POLL_SECONDS)
            while self._now() < deadline and self.outbox.empty():
                time.sleep(0.1)

    def run(self):
        self.watcher.start()
        threading.Thread(target=self._sync, name="SpellSync", daemon=True).start()
        api = Windows()
        while True:
            api.pump(0.1)
            try:
                self.tick()
            except Exception:
                log.exception("spell timer update failed")
                time.sleep(1.0)


def use_real_pixels():
    """Windows must not scale this process, or the chat area would be off."""
    try:
        function = ctypes.WinDLL("user32").SetProcessDpiAwarenessContext
        function.argtypes, function.restype = [ctypes.c_void_p], wintypes.BOOL
        function(ctypes.c_void_p(-4))
        return max(1.0, ctypes.windll.user32.GetDpiForSystem() / 96)
    except (AttributeError, OSError):
        return 1.0


def self_test():
    """Packaged check: the text recognition is bundled and can be called."""
    image = Image.new("RGB", (560, 60), (16, 20, 24))
    ImageDraw.Draw(image).text((8, 16), "14:00 Bob (Milio): Pantheon Flash", font=font(20, bold=False), fill=(230, 230, 230))
    try:
        lines = windows_ocr(prepare(image))
    except LookupError as exc:
        print("Spell timer self-test: text recognition loads, but this Windows has no language for it: %s" % exc)
        return True
    print("Spell timer self-test read: %s" % lines)
    return any("Pantheon" in line for line in lines)


def main(data_dir, port):
    logging.basicConfig(level=logging.INFO, stream=sys.stdout, format="%(asctime)s %(levelname)s %(message)s")
    scale = use_real_pixels()
    log.info("spell timer started (scale %.2f)", scale)
    SpellTimerApp(Server(port), Art(Path(data_dir) / "spell_icons"), scale=scale).run()
