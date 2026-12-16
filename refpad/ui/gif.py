"""Animated GIFs on the board: frames decoded once in the background, played with their own timing.

One player per stored GIF (copies of the same picture play in step). Pause, step a frame and speed are
per picture file and last while RefPad runs.
"""
import os

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QImageReader

from refpad import paths
from refpad.core import images

MAX_FILE = 40 * 1024 * 1024     # bigger GIFs stay still pictures
MAX_PIXELS = 160_000_000        # all frames together (about 640 MB in memory): beyond that, still


def is_gif(name: str) -> bool:
    return bool(name) and name.lower().endswith(".gif")


def _decode(path: str):
    """[(frame, delay ms)] of an animated GIF, or [] when it is still or too big."""
    try:
        if os.path.getsize(path) > MAX_FILE:
            return []
    except OSError:
        return []
    r = QImageReader(path)
    if not r.supportsAnimation():
        return []
    frames, pixels = [], 0
    while True:
        img = r.read()
        if img.isNull():
            break
        delay = r.nextImageDelay()
        pixels += img.width() * img.height()
        if pixels > MAX_PIXELS:
            return []
        frames.append((images.normalize(img), max(20, delay if delay > 0 else 100)))
        if not r.canRead():
            break
    return frames if len(frames) > 1 else []


class GifPlayer(QObject):
    changed = Signal()

    def __init__(self, name: str):
        super().__init__()
        self.name = name
        self.frames = None        # None while decoding, [] when it doesn't animate
        self.index = 0
        self.speed = 1.0
        self.paused = False       # paused by the user
        self.hidden = False       # off screen: no need to tick
        self._timer = QTimer(self, singleShot=True, timeout=self._next)
        path = str(paths.IMG / name)
        images.run_async(lambda: _decode(path), self._loaded)

    def _loaded(self, frames):
        self.frames = frames if isinstance(frames, list) else []
        self._schedule()
        self.changed.emit()

    @property
    def animated(self) -> bool:
        return bool(self.frames)

    def frame(self):
        return self.frames[self.index][0] if self.frames else None

    def _schedule(self):
        if self.frames and not self.paused and not self.hidden:
            self._timer.start(max(10, round(self.frames[self.index][1] / self.speed)))
        else:
            self._timer.stop()

    def _next(self):
        if self.frames:
            self.index = (self.index + 1) % len(self.frames)
            self._schedule()
            self.changed.emit()

    def set_hidden(self, hidden: bool):
        if hidden != self.hidden:
            self.hidden = hidden
            self._schedule()

    def toggle(self):
        self.paused = not self.paused
        self._schedule()
        self.changed.emit()

    def step(self, by: int):
        """One frame forward (1) or back (-1); stepping pauses the animation."""
        if not self.frames:
            return
        self.paused = True
        self.index = (self.index + by) % len(self.frames)
        self._schedule()
        self.changed.emit()

    def set_speed(self, speed: float):
        self.speed = speed
        self._schedule()
