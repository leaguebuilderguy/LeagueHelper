"""Overlay shortcuts that also work while League is in front.

League keeps registered hotkeys from arriving while it has the focus, but the state
of a key can still be read. So during a game a few keys are looked at 30 times a
second, and nothing else: no key is stored, sent or passed to the game.
The finding comes from Farmy (MIT, Copyright (c) 2026 Jamy Haas).
"""
from __future__ import annotations

import ctypes
import os
import threading
import time

CTRL, SHIFT, LEFT_ALT = 0x11, 0x10, 0xA4
SHORTCUTS = {0x78: "info", 0x79: "show", 0x7A: "edit"}     # Ctrl+Shift+F9, F10, F11
POLL_SECONDS = 0.03
IDLE_SECONDS = 1.0
HOLD_SECONDS = 0.2      # a shorter Ctrl+Alt is part of another shortcut
REPEAT_SECONDS = 0.4    # the registered hotkey may report the same press


class KeyWatch:
    """Turns key states into actions. down(code) tells whether a key is pressed."""

    def __init__(self, down):
        self._down = down
        self._held = None        # unknown at the start, so a key already held does nothing
        self._since = None
        self.holding = False

    def step(self, now):
        both = self._down(CTRL) and self._down(SHIFT)
        pressed = {code for code in SHORTCUTS if self._down(code)} if both or self._held is None else set()
        actions = [SHORTCUTS[code] for code in sorted(pressed - self._held)] if self._held is not None else []
        self._held = pressed
        # Only the left Alt key: AltGr also counts as Ctrl+Alt on many keyboards.
        move = self._down(CTRL) and self._down(LEFT_ALT) and not self._down(SHIFT)
        if not move:
            self._since = None
            if self.holding:
                self.holding = False
                actions.append("release")
        elif self._since is None:
            self._since = now
        elif not self.holding and now - self._since >= HOLD_SECONDS:
            self.holding = True
            actions.append("hold")
        return actions


class Once:
    """Lets one press through when two ways of listening both report it."""

    def __init__(self, now=time.monotonic):
        self._now, self._last, self._lock = now, {}, threading.Lock()

    def __call__(self, action):
        with self._lock:
            now = self._now()
            if now - self._last.get(action, -REPEAT_SECONDS) < REPEAT_SECONDS:
                return False
            self._last[action] = now
            return True


def key_down():
    """A function that reads one key, or None outside Windows."""
    if os.name != "nt":
        return None
    user32 = ctypes.WinDLL("user32")
    user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    user32.GetAsyncKeyState.restype = ctypes.c_short
    return lambda code: bool(user32.GetAsyncKeyState(code) & 0x8000)


def watch(stop, active, act, down=None, wait=None):
    """Run until stop is set. Keys are read only while active() is true."""
    down = down or key_down()
    if down is None:
        return
    wait = wait or stop.wait
    keys = None
    while not stop.is_set():
        if not active():
            if keys is not None and keys.holding:
                act("release")
            keys = None
            wait(IDLE_SECONDS)
            continue
        keys = keys or KeyWatch(down)
        for action in keys.step(time.monotonic()):
            act(action)
        wait(POLL_SECONDS)
