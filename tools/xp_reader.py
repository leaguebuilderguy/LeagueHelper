"""Reads how full the experience bar is, from the picture on screen (ADR-032).

The game does not offer experience through its local interface. This looks at one
small rectangle beside the champion portrait, every two seconds, only while League is
in front. The picture is measured in memory and dropped: nothing is saved or sent,
only the filled share goes to the local server. No game file or game memory is read.

The shape of the bar and the way to follow it come from Farmy (MIT, Copyright (c)
2026 Jamy Haas). Finding the interface size from the picture is our own addition.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import json
import logging
import math
import threading
import time
import urllib.request

log = logging.getLogger("leaguehelper.desktop")

# The bar from empty (top) to where it starts filling (bottom), measured from the
# middle of the bottom edge of a 1440 pixel high game at the smallest interface size.
ARC = tuple((x - 1720, y - 1440) for x, y in (
    (1443, 1313), (1447, 1330), (1452, 1345), (1455, 1358), (1456, 1370), (1455, 1382), (1451, 1393), (1446, 1401)))
SCALES = tuple(1 + step / 200 for step in range(101))    # interface size 0 to 100
NEAR = 3              # pixels beside the line that still count, at 1440p
GAP = 4               # unlit pixels that are allowed in between
FIRST_SHARE = 0.12    # enough of the bar to be sure of the size
SECONDS, IDLE_SECONDS = 2.0, 5.0


def is_experience(pixel):
    return pixel[2] > 150 and pixel[1] < 70 and pixel[0] > 80


def region(width, height):
    """The rectangle that holds the bar at every interface size, inside the game window."""
    res, biggest = height / 1440, SCALES[-1]
    xs, ys = [p[0] for p in ARC], [p[1] for p in ARC]
    pad = math.ceil(NEAR * res * biggest) + 2
    return (max(0, math.floor(width / 2 + min(xs) * res * biggest) - pad),
            max(0, math.floor(height + min(ys) * res * biggest) - pad),
            min(width, math.ceil(width / 2 + max(xs) * res) + pad),
            min(height, math.ceil(height + max(ys) * res) + pad))


def measure(image, width, height, scale):
    """(filled share, filled pixels) along the bar for one interface size."""
    left, top, _, _ = region(width, height)
    factor = height / 1440 * scale
    pixels, size = image.load(), image.size
    near = max(1, round(NEAR * height / 1440))
    points = [(width / 2 + x * factor - left, height + y * factor - top) for x, y in reversed(ARC)]

    def lit(x, y):
        y = round(y)
        return 0 <= y < size[1] and any(
            0 <= round(x) + d < size[0] and is_experience(pixels[round(x) + d, y]) for d in range(-near, near + 1))

    total = filled = 0.0
    gap, done = 0, False
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        length = math.hypot(x1 - x0, y1 - y0)
        for step in range(int(length)):
            if done:
                break
            if lit(x0 + (x1 - x0) * step / length, y0 + (y1 - y0) * step / length):
                filled, gap = total + step + 1, 0
            else:
                gap += 1
                done = gap > GAP
        total += length
    return min(1.0, filled / total), filled


def find_scale(image, width, height):
    """The interface size whose line follows the lit bar furthest, or None when unsure."""
    # The bar is a thin line. A picture full of its colour is a spell effect or another screen.
    spots = [image.getpixel((x, y)) for x in range(0, image.width, 8) for y in range(0, image.height, 8)]
    if sum(map(is_experience, spots)) > 0.25 * len(spots):
        return None
    found = [(measure(image, width, height, scale), scale) for scale in SCALES]
    best = max(filled for (_, filled), _ in found)
    good = [(share, scale) for (share, filled), scale in found if filled >= 0.97 * best]
    # A clear answer is one narrow group of sizes. Anything else is the background.
    if not good or min(share for share, _ in good) < FIRST_SHARE or good[-1][1] - good[0][1] > 0.06:
        return None
    return good[len(good) // 2][1]


class Reader:
    def __init__(self):
        self._size, self._scale = None, None

    def read(self, image, width, height):
        """Filled share from 0 to 1, or None while the interface size is unknown."""
        if self._size != (width, height):
            self._size, self._scale = (width, height), None
        if self._scale is None:
            self._scale = find_scale(image, width, height)
            if self._scale is None:
                return None
        return measure(image, width, height, self._scale)[0]

    def forget(self):
        self._scale = None


def game_window():
    """(left, top, width, height) of League when it is in front, else None."""
    user32 = ctypes.WinDLL("user32")
    user32.FindWindowW.restype = user32.GetForegroundWindow.restype = ctypes.c_void_p
    user32.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
    user32.GetClientRect.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    user32.ClientToScreen.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    window = user32.FindWindowW("RiotWindowClass", None)
    if not window or window != user32.GetForegroundWindow():
        return None
    rect, point = wintypes.RECT(), wintypes.POINT(0, 0)
    if not user32.GetClientRect(window, ctypes.byref(rect)) or not user32.ClientToScreen(window, ctypes.byref(point)):
        return None
    return (point.x, point.y, rect.right, rect.bottom) if rect.bottom >= 600 else None


def grab(box):
    from PIL import ImageGrab
    return ImageGrab.grab(bbox=box, all_screens=True).convert("RGB")


def send(port, share):
    request = urllib.request.Request(
        "http://127.0.0.1:%d/api/experience" % port, data=json.dumps({"share": round(share, 3)}).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST")
    urllib.request.urlopen(request, timeout=2).close()


def step(reader, port, window=game_window, take=grab, post=send):
    """One reading. Returns the share, or None when there was nothing to read."""
    place = window()
    if not place:
        return None
    left, top, width, height = place
    box = region(width, height)
    share = reader.read(take((left + box[0], top + box[1], left + box[2], top + box[3])), width, height)
    if share is not None:
        post(port, share)
    return share


def watch(stop, active, port):
    """Run until stop is set. active() covers both the setting and the running game."""
    reader, failed = Reader(), False
    while not stop.is_set():
        pause = SECONDS
        if active():
            try:
                step(reader, port)
            except Exception:
                if not failed:
                    log.exception("The experience bar could not be read")
                failed, pause = True, IDLE_SECONDS
        else:
            reader.forget()
            pause = IDLE_SECONDS
        stop.wait(pause)
