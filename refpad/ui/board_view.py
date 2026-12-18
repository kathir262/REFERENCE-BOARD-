"""The reference board: an endless canvas of images you can move, resize, flip and rotate.

Smoothness tricks:
- Images small on screen are drawn from their 512 px preview; the large copy loads only when needed.
- When zooming stops, every visible image is pre-scaled (on a background thread) to its exact size on
  screen with flip, rotation and black & white applied. Panning then only copies ready-made pixels.
- The dotted background is one tiled fill, images off screen are skipped entirely.
"""
import dataclasses
import math

from PySide6.QtCore import QElapsedTimer, QEvent, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QFont, QGuiApplication, QImage, QPainter, QPainterPath, QPen, QPixmap,
                           QPolygonF, QTransform)
from PySide6.QtWidgets import QPlainTextEdit, QWidget

from refpad.core import images
from refpad.core import notes
from refpad.ui import gif
from refpad.core.store import NOTE_FONT, NOTE_PAD, note_doc, note_text_width, size_note
from refpad.ui import theme

MIN_ZOOM, MAX_ZOOM = 0.02, 16.0
HANDLE_R = 7
MAX_BAKED_PIXELS = 3200 * 3200


def _bake(src: QImage, item, tw: int, th: int) -> QImage:
    return images.item_picture(item, src, (tw, th))


def item_transform(it) -> QTransform:
    """Image pixels -> board units (the crop's centre sits at the item's centre)."""
    if it.crop:
        x0, y0 = it.crop[0] + it.crop[2] / 2, it.crop[1] + it.crop[3] / 2
    else:
        x0, y0 = it.w / 2, it.h / 2
    t = QTransform()
    t.translate(it.cx, it.cy)
    if it.flip:
        t.scale(-1, 1)
    t.rotate(90 * it.rot)
    t.scale(it.scale, it.scale)
    t.translate(-x0, -y0)
    return t


def describe_color(c: QColor) -> str:
    luma = round((0.2126 * c.redF() + 0.7152 * c.greenF() + 0.0722 * c.blueF()) * 100)
    hue = c.hsvHue()
    return (f"{c.name().upper()}  ·  hue {max(0, hue)}°  ·  saturation {round(c.hsvSaturationF() * 100)}%  ·  "
            f"brightness {round(c.valueF() * 100)}%  ·  value {luma}%")


def paint_grid(p: QPainter, r: QRectF, n: int):
    """An n x n grid over a picture (light lines with a dark edge, visible on any picture)."""
    p.save()
    for pen, off in ((QPen(QColor(0, 0, 0, 90), 1), 1), (QPen(QColor(255, 255, 255, 150), 1), 0)):
        p.setPen(pen)
        for i in range(1, n):
            x = r.left() + r.width() * i / n + off
            y = r.top() + r.height() * i / n + off
            p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
            p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
    p.restore()


SNAP = 50.0   # board grid with snapping: one square, in board units


def ink_path(pts, kind: str, center: QPointF, k: float) -> QPainterPath:
    """The drawing's outline on screen: `pts` around the item's centre, `k` = screen pixels per unit."""
    path = QPainterPath()
    q = [QPointF(center.x() + x * k, center.y() + y * k) for x, y in pts]
    if not q:
        return path
    if kind in ("rect", "ellipse") and len(q) >= 2:
        box = QRectF(q[0], q[-1]).normalized()
        path.addRect(box) if kind == "rect" else path.addEllipse(box)
        return path
    path.moveTo(q[0])
    for pt in q[1:]:
        path.lineTo(pt)
    if kind == "arrow" and len(q) >= 2:
        a, b = q[0], q[-1]
        ang = math.atan2(b.y() - a.y(), b.x() - a.x())
        size = max(10.0, math.hypot(b.x() - a.x(), b.y() - a.y()) * 0.18)
        for d in (2.6, -2.6):
            path.moveTo(b)
            path.lineTo(QPointF(b.x() - size * math.cos(ang - d), b.y() - size * math.sin(ang - d)))
    return path


def paint_ink(p: QPainter, it, r: QRectF, k: float):
    """A drawing (pen line or shape); `k` = screen pixels per board unit at scale 1 (scale x zoom)."""
    ink = it.ink
    p.save()
    p.setOpacity(it.opacity)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor(ink["color"]), max(1.0, ink["width"] * k))
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(ink_path(ink["pts"], ink["kind"], r.center(), k))
    p.restore()


def export_for_drag(items) -> list:
    """The pictures as files (cropped and looking as on the board) in a temporary folder, for dragging out."""
    import os
    import tempfile
    from pathlib import Path
    from refpad import paths
    folder = Path(tempfile.gettempdir()) / "RefPad drag"
    folder.mkdir(exist_ok=True)
    for old in folder.iterdir():   # only RefPad's own earlier drags live here
        try:
            old.unlink()
        except OSError:
            pass
    files, used = [], set()
    for n, it in enumerate(items, 1):
        src = images.read_image(str(paths.IMG / it.image))
        if src is None:
            continue
        img = images.item_picture(it, src)
        alpha = img.hasAlphaChannel()
        stem = Path(it.src).stem if it.src else f"RefPad picture {n}"
        stem = "".join(c for c in stem if c not in '<>:"/\\|?*').strip() or f"RefPad picture {n}"
        name, k = stem, 2
        while name.lower() in used:
            name, k = f"{stem} ({k})", k + 1
        used.add(name.lower())
        path = folder / (name + (".png" if alpha else ".jpg"))
        if img.save(str(path), None, -1 if alpha else 95):
            files.append(os.fspath(path))
    return files


def paint_note(p: QPainter, it, r: QRectF, k: float, show_text: bool = True):
    """A note card; `k` = screen pixels per board unit at scale 1 (scale x zoom)."""
    p.save()
    p.setOpacity(it.opacity)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    rad = max(2.0, 8 * k)
    p.setBrush(QColor(0, 0, 0, 60))
    p.drawRoundedRect(r.translated(0, max(1.0, 3 * k)), rad, rad)
    card, _, bar_colour, _, _ = notes.colours(it.ncolor)
    p.setBrush(QColor(card))
    p.drawRoundedRect(r, rad, rad)
    p.setBrush(theme.color(theme.ACCENT) if not it.ncolor else QColor(bar_colour))
    bar = QPainterPath()
    bar.addRoundedRect(r, rad, rad)
    clip = QPainterPath()
    clip.addRect(QRectF(r.left(), r.top(), max(2.0, 5 * k), r.height()))
    p.drawPath(bar.intersected(clip))
    px = NOTE_FONT * k
    if show_text and px >= 4:
        doc = note_doc(it)
        p.translate(r.left() + NOTE_PAD * k + 3 * k, r.top() + NOTE_PAD * k * 0.8)
        p.scale(k, k)
        doc.drawContents(p, QRectF(0, 0, note_text_width(it), max(1.0, r.height() / k - NOTE_PAD * 1.4)))
    elif show_text:
        p.setBrush(QColor(255, 255, 255, 70) if not it.ncolor else QColor(0, 0, 0, 60))
        lh = max(1.0, r.height() / 6)
        for i in range(1, 4):
            p.drawRect(QRectF(r.left() + r.width() * 0.12, r.top() + lh * i * 1.3,
                              r.width() * (0.75 - 0.15 * (i == 3)), lh * 0.5))
    p.restore()


class BoardView(QWidget):
    contextRequested = Signal(object, object)   # item (or None), global QPointF
    selectionChanged = Signal()
    toolChanged = Signal()                       # crop or colour-picker mode switched on/off

    def __init__(self, state, parent=None):
        super().__init__(parent)
        self.state = state
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.grabGesture(Qt.GestureType.PinchGesture)
        self.cx, self.cy, self.zoom = state.view if state.view else (0.0, 0.0, 0.5)
        self.selected: list = []
        self.pad_top = 0       # parts of the view covered by bars (used when fitting)
        self.pad_bottom = 0
        self.board_locked = False   # Lock board: dragging only moves the view
        self._gifs = {}             # stored GIF name -> GifPlayer
        self._gifs_seen = set()
        self.draw_tool = None       # drawing: {"kind", "color", "width" (screen px)}; None = off
        self.snap = False           # board grid with snapping
        self._drag = None
        self._space = False
        self._display = {}     # item id -> (signature, pre-scaled QImage)
        self._pending = set()
        self._grid = None      # (tile size, pixmap)
        self._idle = QTimer(self, singleShot=True, interval=120, timeout=self._bake_visible)
        self._anim = QTimer(self, interval=12, timeout=self._anim_step)
        self._anim_clock = QElapsedTimer()
        self._target = None    # (cx, cy, zoom) or None
        self._anchor = None    # (board x, board y, screen x, screen y) kept still while zooming
        self._added = []
        self._reveal = QTimer(self, singleShot=True, interval=220, timeout=self._reveal_added)
        self._crop = None      # crop being edited: {"item", "crop", "cx", "cy"}
        self._picking = False  # colour picker on
        self._pick = None      # (screen point, QColor) under the cursor
        self._editor = None    # (QPlainTextEdit, note item, new?)
        state.boardChanged.connect(self._on_board_changed)
        state.itemsMoved.connect(self.update)
        state.itemsAdded.connect(self._on_items_added)
        state.boardReplaced.connect(self._on_replaced)
        images.cache.changed.connect(self._on_cache_changed)

    # ------------------------------------------------------------------ coordinates

    def to_board(self, p: QPointF) -> QPointF:
        return QPointF((p.x() - self.width() / 2) / self.zoom + self.cx, (p.y() - self.height() / 2) / self.zoom + self.cy)

    def screen_rect(self, it) -> QRectF:
        ew, eh = it.ew * self.zoom, it.eh * self.zoom
        x = (it.cx - self.cx) * self.zoom + self.width() / 2 - ew / 2
        y = (it.cy - self.cy) * self.zoom + self.height() / 2 - eh / 2
        return QRectF(x, y, ew, eh)

    def view_transform(self) -> QTransform:
        """Board units -> screen pixels."""
        t = QTransform()
        t.translate(self.width() / 2, self.height() / 2)
        t.scale(self.zoom, self.zoom)
        t.translate(-self.cx, -self.cy)
        return t

    def _turn(self, it) -> QTransform:
        """Screen transform that turns the item's frame by its free angle around its centre."""
        t = QTransform()
        if it.angle:
            c = self.screen_rect(it).center()
            t.translate(c.x(), c.y())
            t.rotate(it.angle)
            t.translate(-c.x(), -c.y())
        return t

    def _local(self, it, p: QPointF) -> QPointF:
        """A screen point as it lies on the item before its free angle."""
        return self._turn(it).inverted()[0].map(p) if it.angle else p

    def screen_bounds(self, it) -> QRectF:
        r = self.screen_rect(it)
        return self._turn(it).mapRect(r) if it.angle else r

    def item_at(self, p: QPointF):
        for it in reversed(self.state.items):
            if self.screen_rect(it).contains(self._local(it, p)):
                return it
        return None

    def _corner(self, it) -> QPointF:
        return self._turn(it).map(self.screen_rect(it).bottomRight())

    def _rotate_handle(self, it) -> QPointF:
        """The round handle above the picture that turns it."""
        r = self.screen_rect(it)
        return self._turn(it).map(QPointF(r.center().x(), r.top() - 26))

    def _handle_hit(self, p: QPointF) -> bool:
        if len(self.selected) != 1 or self.selected[0].locked or self._crop:
            return False
        br = self._corner(self.selected[0])
        return math.hypot(p.x() - br.x(), p.y() - br.y()) <= HANDLE_R + 6

    def _rotate_hit(self, p: QPointF) -> bool:
        if len(self.selected) != 1 or self.selected[0].locked or self._crop or self.selected[0].is_note:
            return False
        h = self._rotate_handle(self.selected[0])
        return math.hypot(p.x() - h.x(), p.y() - h.y()) <= HANDLE_R + 6

    # ------------------------------------------------------------------ selection

    def set_selected(self, items):
        items = [it for it in items if it in self.state.items]
        if items != self.selected:
            self.selected = items
            self.selectionChanged.emit()
            self.update()

    def _drag_out(self, d):
        """Puts the moved pictures back and starts a drag of picture files that other apps accept."""
        from PySide6.QtCore import QMimeData, QPoint, QUrl
        from PySide6.QtGui import QDrag
        for i, x, y in d["origin"]:
            i.cx, i.cy = x, y
        self.state.moved()
        self._drag = None
        self.unsetCursor()
        files = export_for_drag([i for i, _, _ in d["origin"] if i.image and not i.ink])
        if not files:
            return
        md = QMimeData()
        md.setUrls([QUrl.fromLocalFile(f) for f in files])
        first = QImage(files[0])
        if not first.isNull():
            md.setImageData(first)
        drag = QDrag(self)
        drag.setMimeData(md)
        if not first.isNull():
            pm = QPixmap.fromImage(first.scaled(160, 160, Qt.AspectRatioMode.KeepAspectRatio,
                                                Qt.TransformationMode.SmoothTransformation))
            drag.setPixmap(pm)
            drag.setHotSpot(QPoint(pm.width() // 2, pm.height() // 2))
        drag.exec(Qt.DropAction.CopyAction)
        self.update()

    def note_hit(self, it, pos):
        """("box", line) on a checklist box, ("link", url) on a link, or None, for a screen point on a note."""
        if not it.is_note or it.ink or not it.note:
            return None
        r = self.screen_rect(it)
        k = it.scale * self.zoom
        x = (pos.x() - (r.left() + NOTE_PAD * k + 3 * k)) / k
        y = (pos.y() - (r.top() + NOTE_PAD * k * 0.8)) / k
        doc = note_doc(it)
        if not (-6 <= x <= note_text_width(it) and 0 <= y <= doc.size().height()):
            return None
        lay = doc.documentLayout()
        url = lay.anchorAt(QPointF(x, y))
        if url:
            return "link", url
        at = lay.hitTest(QPointF(x, y), Qt.HitTestAccuracy.FuzzyHit)
        if at < 0:
            return None
        block = doc.findBlock(at)
        line = block.blockNumber()
        lines = it.note.split("\n")
        if line < len(lines) and notes.check_state(lines[line]) is not None and at - block.position() <= 1:
            return "box", line
        return None

    def with_groups(self, items):
        """The items plus everything grouped with them."""
        groups = {it.group for it in items if it.group}
        if not groups:
            return list(items)
        extra = [it for it in self.state.items if it.group in groups and it not in items]
        return list(items) + extra

    def select_all(self):
        self.set_selected(list(self.state.items))

    # ------------------------------------------------------------------ camera

    def _clamp(self, z: float) -> float:
        return max(MIN_ZOOM, min(MAX_ZOOM, z))

    def animate_to(self, cx: float, cy: float, zoom: float):
        self._anchor = None
        self._target = (cx, cy, self._clamp(zoom))
        self._start_anim()

    def _zoom_at(self, factor: float, sp: QPointF):
        base = self._target[2] if (self._target and self._anchor) else self.zoom
        z = self._clamp(base * factor)
        b = self.to_board(sp)          # the point under the cursor stays under the cursor
        bx, by = b.x(), b.y()
        self._anchor = (bx, by, sp.x(), sp.y())
        self._target = (bx - (sp.x() - self.width() / 2) / z, by - (sp.y() - self.height() / 2) / z, z)
        self._start_anim()

    def _start_anim(self):
        if not self._anim.isActive():
            self._anim_clock.start()
            self._anim.start()

    def _stop_anim(self):
        self._anim.stop()
        self._target = self._anchor = None

    def _anim_step(self):
        if self._target is None:
            self._anim.stop()
            return
        dt = max(1, self._anim_clock.restart())
        k = 1 - (1 - 0.3) ** (dt / 16)
        tx, ty, tz = self._target
        z = math.exp(math.log(self.zoom) + (math.log(tz) - math.log(self.zoom)) * k)
        done = abs(math.log(tz / z)) < 0.002
        if self._anchor:
            bx, by, sx, sy = self._anchor
            z = tz if done else z
            self.zoom = z
            self.cx = bx - (sx - self.width() / 2) / z
            self.cy = by - (sy - self.height() / 2) / z
        else:
            self.zoom = tz if done else z
            self.cx += (tx - self.cx) * (1 if done else k)
            self.cy += (ty - self.cy) * (1 if done else k)
            done = done and abs(tx - self.cx) * self.zoom < 0.5 and abs(ty - self.cy) * self.zoom < 0.5
        if done:
            self._stop_anim()
            self._camera_settled()
        self.update()

    def _camera_settled(self):
        self.state.view = [round(self.cx, 2), round(self.cy, 2), round(self.zoom, 5)]
        self.state.schedule_save()
        self._idle.start()

    def _fit_rect(self, r: QRectF, animate: bool = True, max_zoom: float = 1.5):
        if r.isEmpty():
            return
        margin = 48
        aw = max(50, self.width() - 2 * margin)
        ah = max(50, self.height() - self.pad_top - self.pad_bottom - 2 * margin)
        z = self._clamp(min(aw / r.width(), ah / r.height(), max_zoom))
        free_center = self.pad_top + (self.height() - self.pad_top - self.pad_bottom) / 2
        cx = r.center().x()
        cy = r.center().y() - (free_center - self.height() / 2) / z
        if animate and self.isVisible():
            self.animate_to(cx, cy, z)
        else:
            self._stop_anim()
            self.cx, self.cy, self.zoom = cx, cy, z
            self._camera_settled()
            self.update()

    def fit_all(self, animate: bool = True):
        items = self.state.items
        if not items:
            return
        r = items[0].bounds()
        for it in items[1:]:
            r = r.united(it.bounds())
        self._fit_rect(r, animate)

    def fit_item(self, it):
        self._fit_rect(it.bounds(), True, max_zoom=MAX_ZOOM)

    def zoom_step(self, factor: float):
        self._zoom_at(factor, QPointF(self.width() / 2, self.pad_top + (self.height() - self.pad_top - self.pad_bottom) / 2))

    # ------------------------------------------------------------------ painting

    def _paint_grid(self, p: QPainter):
        s = 40 * self.zoom
        while s < 22:
            s *= 2
        while s >= 88:
            s /= 2
        t = max(8, round(s))
        bg, dot = theme.board_colors()
        if not self._grid or self._grid[0] != t or self._grid[2] != bg.name():
            pm = QPixmap(t, t)
            pm.fill(bg)
            gp = QPainter(pm)
            gp.setRenderHint(QPainter.RenderHint.Antialiasing)
            gp.setPen(Qt.PenStyle.NoPen)
            gp.setBrush(dot)
            gp.drawEllipse(QPointF(t / 2, t / 2), 1.25, 1.25)
            gp.end()
            self._grid = (t, pm, bg.name())
        ox = (self.width() / 2 - self.cx * self.zoom) % t - t / 2
        oy = (self.height() / 2 - self.cy * self.zoom) % t - t / 2
        p.drawTiledPixmap(self.rect(), self._grid[1], QPointF(-ox, -oy).toPoint())
        if self.snap:   # the snapping grid: thin lines every SNAP board units
            step = SNAP * self.zoom
            while step < 14:
                step *= 2
            line = QColor(dot)
            line.setAlpha(110)
            p.setPen(QPen(line, 1))
            x = (self.width() / 2 - self.cx * self.zoom) % step
            while x < self.width():
                p.drawLine(QPointF(x, 0), QPointF(x, self.height()))
                x += step
            y = (self.height() / 2 - self.cy * self.zoom) % step
            while y < self.height():
                p.drawLine(QPointF(0, y), QPointF(self.width(), y))
                y += step

    def paintEvent(self, e):
        p = QPainter(self)
        self._paint_grid(p)
        items = self.state.items
        self._gifs_seen = set()
        self._paint_items(p, items)
        for name, pl in self._gifs.items():   # GIFs off screen stop ticking until they come back
            pl.set_hidden(name not in self._gifs_seen)

    def _paint_items(self, p: QPainter, items):
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        view = QRectF(self.rect()).adjusted(-4, -4, 4, 4)
        need_bake = False
        for it in items:
            r = self.screen_rect(it)
            if self.screen_bounds(it).intersects(view) and r.width() >= 1 and r.height() >= 1:
                if it.angle and not it.is_note:
                    p.save()
                    p.setTransform(self._turn(it), True)
                    need_bake |= self._draw_item(p, it, r)
                    p.restore()
                else:
                    need_bake |= self._draw_item(p, it, r)
        if need_bake and self._drag is None and self._target is None and not self._idle.isActive():
            self._idle.start()
        if self._crop:
            self._paint_crop(p)
        else:
            self._paint_selection(p)
        if self._picking and self._pick:
            self._paint_loupe(p)
        d = self._drag
        if d is not None and d.get("kind") == "ink" and self.draw_tool:
            t = self.draw_tool
            pen = QPen(QColor(t["color"]), max(1.0, t["width"]))
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            o = self.to_board(QPointF(0, 0))
            p.drawPath(ink_path([[x - o.x(), y - o.y()] for x, y in d["pts"]], t["kind"], QPointF(0, 0), self.zoom))
        if d is not None and d.get("kind") == "band":
            p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            pen = QPen(theme.color(theme.ACCENT), 1, Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.setBrush(QColor(250, 204, 21, 28))
            p.drawRect(QRectF(d["start"], d["pos"]).normalized())

    def _signature(self, it, r: QRectF):
        return (it.image, round(r.width()), round(r.height()), it.rot, it.flip, it.gray, it.crop, it.values, it.blur)

    def gif_player(self, it):
        """The player of an animated GIF picture (made on first use), or None for other pictures."""
        if not gif.is_gif(it.image):
            return None
        pl = self._gifs.get(it.image)
        if pl is None:
            pl = self._gifs[it.image] = gif.GifPlayer(it.image)
            pl.changed.connect(self.update)
        return pl

    def _gif_frame(self, it):
        pl = self.gif_player(it)
        if pl is None or not pl.animated:
            return None
        self._gifs_seen.add(it.image)
        frame = pl.frame()
        if it.gray or it.values or it.blur:
            frame = images.apply_look(frame, it.gray, it.values, it.blur)
        return frame

    def _draw_item(self, p: QPainter, it, r: QRectF) -> bool:
        """Draws one image; returns True when a sharper pre-scaled version is worth making."""
        if it.is_note:
            self._draw_note(p, it, r)
            return False
        if self._crop and self._crop["item"] is it:
            return False   # drawn by the crop editor
        op = it.opacity
        frame = self._gif_frame(it)
        if frame is not None:   # an animated GIF: this frame, turned and cropped like any picture
            if op >= 1 and not frame.hasAlphaChannel():
                self._shadow(p, r)
            self._draw_src(p, it, r, frame, op)
            self._overlays(p, it, r)
            return False
        cached = self._display.get(it.id)
        if cached and cached[0] == self._signature(it, r):
            img = cached[1]
            if op >= 1 and not img.hasAlphaChannel():
                self._shadow(p, r)
            p.setOpacity(op)
            p.drawImage(QPointF(round(r.x()), round(r.y())), img)
            p.setOpacity(1.0)
            self._overlays(p, it, r)
            return False
        plain = not (it.gray or it.values or it.blur)
        src = None
        if max(r.width(), r.height()) > images.PREVIEW_SIDE * 1.1 and plain:
            src = images.cache.large(it.image)
        if src is None:
            src = images.cache.preview(it.image, not plain)
        if src is None:
            p.fillRect(r, theme.color(theme.RAISED))
            return False
        if op >= 1 and not src.hasAlphaChannel():
            self._shadow(p, r)
        self._draw_src(p, it, r, src, op)
        self._overlays(p, it, r)
        return True

    @staticmethod
    def _draw_src(p: QPainter, it, r: QRectF, src: QImage, op: float):
        p.save()
        p.setOpacity(op)
        p.translate(r.center())
        if it.flip:
            p.scale(-1, 1)
        p.rotate(90 * it.rot)
        w, h = (r.width(), r.height()) if it.rot % 2 == 0 else (r.height(), r.width())
        part = images.crop_rect(src, it)
        if part is not None:
            p.drawImage(QRectF(-w / 2, -h / 2, w, h), src, QRectF(part))
        else:
            p.drawImage(QRectF(-w / 2, -h / 2, w, h), src)
        p.restore()

    def _overlays(self, p: QPainter, it, r: QRectF):
        if it.grid and r.width() > 16:
            paint_grid(p, r, it.grid)

    def _draw_note(self, p: QPainter, it, r: QRectF):
        if it.ink:
            paint_ink(p, it, r, it.scale * self.zoom)
            return
        editing = self._editor is not None and self._editor[1] is it
        paint_note(p, it, r, it.scale * self.zoom, show_text=not editing)

    @staticmethod
    def _shadow(p: QPainter, r: QRectF):
        if r.width() < 12:
            return
        p.fillRect(r.adjusted(-2, 1, 2, 5), QColor(0, 0, 0, 34))
        p.fillRect(r.adjusted(-1, 1, 1, 3), QColor(0, 0, 0, 60))

    def _paint_selection(self, p: QPainter):
        if not self.selected:
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(theme.color(theme.ACCENT), 2)
        pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
        for it in self.selected:
            r = self.screen_rect(it).adjusted(-1, -1, 1, 1)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPolygon(self._turn(it).map(QPolygonF(r)))
            if it.locked:
                self._paint_lock(p, self._turn(it).map(r.topLeft()) + QPointF(8, 8))
        if len(self.selected) == 1 and not self.selected[0].locked:
            it = self.selected[0]
            br = self._corner(it)
            p.setPen(QPen(theme.color(theme.BG), 2))
            p.setBrush(theme.color(theme.ACCENT))
            p.drawEllipse(br, HANDLE_R, HANDLE_R)
            if not it.is_note:   # the turn handle: drag it to rotate (15° steps, Shift = free)
                top = self._turn(it).map(QPointF(self.screen_rect(it).center().x(), self.screen_rect(it).top()))
                h = self._rotate_handle(it)
                p.setPen(QPen(theme.color(theme.ACCENT), 1.5))
                p.drawLine(top, h)
                p.setPen(QPen(theme.color(theme.BG), 2))
                p.setBrush(theme.color(theme.ACCENT))
                p.drawEllipse(h, HANDLE_R, HANDLE_R)

    @staticmethod
    def _paint_lock(p: QPainter, at: QPointF):
        """A small padlock badge (the image can't be moved)."""
        p.save()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.color(theme.ACCENT))
        p.drawRoundedRect(QRectF(at.x(), at.y(), 22, 22), 6, 6)
        p.setBrush(theme.color(theme.ON_ACCENT))
        p.drawRoundedRect(QRectF(at.x() + 5, at.y() + 10, 12, 8), 1.5, 1.5)
        p.setPen(QPen(theme.color(theme.ON_ACCENT), 2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawArc(QRectF(at.x() + 7, at.y() + 4, 8, 10), 0, 180 * 16)
        p.restore()

    # ------------------------------------------------------------------ crop

    @property
    def cropping(self) -> bool:
        return self._crop is not None

    def start_crop(self, it=None) -> bool:
        it = it or (self.selected[0] if len(self.selected) == 1 else None)
        if it is None or it.is_note or it.locked:
            return False
        if it.angle:
            self.state.notify("Straighten the picture first (right-click → Straighten), then crop it")
            return True
        self.finish_note()
        self._crop = {"item": it, "crop": it.crop, "cx": it.cx, "cy": it.cy}
        self.set_selected([it])
        self.setFocus()
        self.toolChanged.emit()
        self.update()
        return True

    def finish_crop(self, cancel: bool = False):
        c, self._crop = self._crop, None
        if not c:
            return
        it = c["item"]
        if cancel:
            it.crop, it.cx, it.cy = c["crop"], c["cx"], c["cy"]
            self.state.moved()
        else:
            if it.crop and it.crop[0] < 1 and it.crop[1] < 1 and it.crop[2] > it.w - 1 and it.crop[3] > it.h - 1:
                self._set_crop(it, None)   # the whole picture: no crop
            if (it.crop, it.cx, it.cy) != (c["crop"], c["cx"], c["cy"]):
                self.state.edited()
        self.toolChanged.emit()
        self.update()
        self._idle.start()

    @staticmethod
    def _set_crop(it, crop):
        """Changes the crop without moving the picture on the board."""
        old = item_transform(it)
        it.crop = crop
        cx, cy = (crop[0] + crop[2] / 2, crop[1] + crop[3] / 2) if crop else (it.w / 2, it.h / 2)
        c = old.map(QPointF(cx, cy))
        it.cx, it.cy = c.x(), c.y()

    def reset_crop(self, items):
        for it in items:
            if it.crop:
                self._set_crop(it, None)
        self.state.edited()

    def _crop_points(self):
        it = self._crop["item"]
        x, y, w, h = it.crop or (0, 0, it.w, it.h)
        pts = {"l": (x, y + h / 2), "r": (x + w, y + h / 2), "t": (x + w / 2, y), "b": (x + w / 2, y + h),
               "lt": (x, y), "rt": (x + w, y), "lb": (x, y + h), "rb": (x + w, y + h)}
        t = item_transform(it) * self.view_transform()
        return {k: t.map(QPointF(*v)) for k, v in pts.items()}, t

    def _paint_crop(self, p: QPainter):
        it = self._crop["item"]
        t = item_transform(it) * self.view_transform()
        full = QRectF(0, 0, it.w, it.h)
        crop = QRectF(*(it.crop or (0, 0, it.w, it.h)))
        src = images.cache.large(it.image) or images.cache.preview(it.image)
        p.save()
        p.setTransform(t)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        if src is not None:
            p.drawImage(full, src)
        else:
            p.fillRect(full, theme.color(theme.RAISED))
        outside = QPainterPath()
        outside.addRect(full)
        inside = QPainterPath()
        inside.addRect(crop)
        p.fillPath(outside.subtracted(inside), QColor(0, 0, 0, 150))
        p.restore()
        sr = t.mapRect(crop)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(255, 255, 255, 90), 1))
        for i in (1, 2):
            p.drawLine(QPointF(sr.left() + sr.width() * i / 3, sr.top()), QPointF(sr.left() + sr.width() * i / 3, sr.bottom()))
            p.drawLine(QPointF(sr.left(), sr.top() + sr.height() * i / 3), QPointF(sr.right(), sr.top() + sr.height() * i / 3))
        p.setPen(QPen(theme.color(theme.ACCENT), 2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(sr)
        pts, _ = self._crop_points()
        p.setPen(QPen(theme.color(theme.BG), 1.5))
        p.setBrush(theme.color(theme.ACCENT))
        for k, pt in pts.items():
            s = 6 if len(k) == 1 else 7
            p.drawRect(QRectF(pt.x() - s, pt.y() - s, 2 * s, 2 * s))

    def _crop_press(self, pos: QPointF) -> bool:
        pts, t = self._crop_points()
        it = self._crop["item"]
        start = it.crop or (0, 0, it.w, it.h)
        inv, ok = t.inverted()
        for key, pt in sorted(pts.items(), key=lambda kv: -len(kv[0])):   # corners win
            if math.hypot(pt.x() - pos.x(), pt.y() - pos.y()) <= 12:
                self._drag = {"kind": "crop", "edges": key, "start": start, "from": inv.map(pos)}
                return True
        if t.mapRect(QRectF(*start)).contains(pos):
            self._drag = {"kind": "crop", "edges": "move", "start": start, "from": inv.map(pos)}
            return True
        self.finish_crop()
        return True

    def _crop_move(self, pos: QPointF):
        d = self._drag
        it = self._crop["item"]
        t = item_transform(it) * self.view_transform()
        inv, ok = t.inverted()
        ip = inv.map(pos)
        x, y, w, h = d["start"]
        x0, y0, x1, y1 = x, y, x + w, y + h
        least = max(8.0, 14 / max(1e-6, it.scale * self.zoom))
        e = d["edges"]
        if e == "move":
            dx = ip.x() - d["from"].x()
            dy = ip.y() - d["from"].y()
            x0 = max(0.0, min(it.w - w, x0 + dx))
            y0 = max(0.0, min(it.h - h, y0 + dy))
            x1, y1 = x0 + w, y0 + h
        else:
            if "l" in e:
                x0 = max(0.0, min(x1 - least, ip.x()))
            if "r" in e:
                x1 = min(float(it.w), max(x0 + least, ip.x()))
            if "t" in e:
                y0 = max(0.0, min(y1 - least, ip.y()))
            if "b" in e:
                y1 = min(float(it.h), max(y0 + least, ip.y()))
        self._set_crop(it, (x0, y0, x1 - x0, y1 - y0))
        self.state.moved()

    # ------------------------------------------------------------------ colour picker

    @property
    def picking(self) -> bool:
        return self._picking

    def set_draw_tool(self, tool):
        """Starts drawing with `tool` (pen or a shape), or stops with None."""
        self.draw_tool = tool
        if tool:
            if self._crop:
                self.finish_crop()
            self.set_selected([])
            self.setCursor(Qt.CursorShape.CrossCursor)
        else:
            self.unsetCursor()
        self.toolChanged.emit()
        self.update()

    def set_board_locked(self, on: bool):
        """Lock board: dragging anywhere moves the view and the wheel or a pinch zooms; pictures can't be moved,
        resized or selected by accident (right-click menus still work)."""
        self.board_locked = on
        if on:
            if self._crop:
                self.finish_crop()
            if self._picking:
                self.set_picking(False)
            self.set_selected([])
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        else:
            self.unsetCursor()
        self.update()

    def set_picking(self, on: bool):
        if on == self._picking:
            return
        if on:
            self.finish_crop()
        self._picking = on
        self._pick = None
        if on:
            self.setCursor(Qt.CursorShape.CrossCursor)
        else:
            self.unsetCursor()
        self.toolChanged.emit()
        self.update()

    def _sample(self, pos: QPointF):
        it = self.item_at(pos)
        if it is None or it.is_note:
            return None
        inv, ok = (item_transform(it) * self.view_transform()).inverted()
        ip = inv.map(pos)
        src = images.cache.large(it.image) or images.cache.preview(it.image)
        if src is None:
            return None
        k = src.width() / max(1, it.w)
        x, y = int(ip.x() * k), int(ip.y() * k)
        if not (0 <= x < src.width() and 0 <= y < src.height()):
            return None
        c = QColor(src.pixel(x, y))
        if it.values or it.gray:
            g = round(0.2126 * c.red() + 0.7152 * c.green() + 0.0722 * c.blue())
            if it.values:
                n = it.values
                g = round(round(g / 255 * (n - 1)) * 255 / (n - 1))
            c = QColor(g, g, g)
        return c

    def _paint_loupe(self, p: QPainter):
        pos, c = self._pick
        if c is None:
            return
        luma = round((0.2126 * c.redF() + 0.7152 * c.greenF() + 0.0722 * c.blueF()) * 100)
        lines = [c.name().upper(), f"Hue {max(0, c.hsvHue())}°  Sat {round(c.hsvSaturationF() * 100)}%",
                 f"Bright {round(c.valueF() * 100)}%  Value {luma}%"]
        w, h = 214, 74
        x = pos.x() + 20 if pos.x() + 20 + w < self.width() else pos.x() - 20 - w
        y = pos.y() + 20 if pos.y() + 20 + h < self.height() else pos.y() - 20 - h
        box = QRectF(x, y, w, h)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(theme.color(theme.STROKE_STRONG), 1))
        p.setBrush(theme.color(theme.RAISED))
        p.drawRoundedRect(box, 12, 12)
        p.setPen(QPen(QColor(255, 255, 255, 120), 1))
        p.setBrush(c)
        p.drawRoundedRect(QRectF(x + 10, y + 10, 54, 54), 8, 8)
        f = QFont(p.font())
        f.setPixelSize(13)
        f.setBold(True)
        p.setFont(f)
        p.setPen(theme.color(theme.TEXT))
        p.drawText(QPointF(x + 76, y + 27), lines[0])
        f.setBold(False)
        f.setPixelSize(12)
        p.setFont(f)
        p.setPen(theme.color(theme.TEXT_2))
        p.drawText(QPointF(x + 76, y + 46), lines[1])
        p.drawText(QPointF(x + 76, y + 63), lines[2])
        p.restore()

    # ------------------------------------------------------------------ notes

    def edit_note(self, it, new: bool = False):
        self.finish_note()
        ed = QPlainTextEdit(self)
        ed.setPlainText(it.note)
        ed.setFrameStyle(0)
        px = max(13, min(40, round(NOTE_FONT * it.scale * self.zoom)))
        f = QFont("Segoe UI")
        f.setPixelSize(px)
        ed.setFont(f)
        card, ink, _, _, _ = notes.colours(it.ncolor)
        ed.setStyleSheet(f"QPlainTextEdit {{ background: {card}; color: {ink}; border: 2px solid {theme.ACCENT};"
                         f" border-radius: 8px; padding: 6px; }}")
        r = self.screen_rect(it)
        w = max(240, round(r.width()))
        h = max(90, round(r.height()) + px * 2)
        x = max(8, min(self.width() - w - 8, round(r.x())))
        y = max(8, min(self.height() - h - 8, round(r.y())))
        ed.setGeometry(QRect(x, y, w, h))
        ed.setPlaceholderText("Type a note…  **bold** (Ctrl+B) · [ ] checklist (Ctrl+K) · links work · Ctrl+Enter to finish")
        ed.installEventFilter(self)
        self._editor = (ed, it, new)
        ed.show()
        ed.setFocus()
        if new:
            ed.selectAll()
        self.update()

    @staticmethod
    def _format_note(ed, bold: bool):
        """Ctrl+B: **bold** around the selection; Ctrl+K: a checklist box at the start of the line (or off)."""
        from PySide6.QtGui import QTextCursor
        c = ed.textCursor()
        if bold:
            t = c.selectedText()
            c.insertText(f"**{t}**")
            if not t:
                c.movePosition(QTextCursor.MoveOperation.Left, QTextCursor.MoveMode.MoveAnchor, 2)
            ed.setTextCursor(c)
            return
        c.movePosition(QTextCursor.MoveOperation.StartOfBlock)
        c.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
        line = c.selectedText()
        st = notes.check_state(line)
        c.insertText(line[st[1]:] if st else "[ ] " + line)
        ed.setTextCursor(c)

    def finish_note(self):
        if not self._editor:
            return
        ed, it, new = self._editor
        self._editor = None
        text = ed.toPlainText().strip()
        ed.hide()
        ed.deleteLater()
        if it not in self.state.items:
            return
        if not text:
            self.state.items.remove(it)
            self.state.edited()
        elif text != it.note:
            it.note = text
            size_note(it)
            self.state.edited()
        self.setFocus()
        self.update()

    def eventFilter(self, obj, e):
        if self._editor and obj is self._editor[0]:
            if e.type() == QEvent.Type.FocusOut:
                QTimer.singleShot(0, self.finish_note)
            elif e.type() == QEvent.Type.ShortcutOverride and e.modifiers() == Qt.KeyboardModifier.ControlModifier and \
                    e.key() in (Qt.Key.Key_B, Qt.Key.Key_K):
                e.accept()   # the note editor's own keys win over the window's (Ctrl+B = All boards)
                return True
            elif e.type() == QEvent.Type.KeyPress and e.modifiers() == Qt.KeyboardModifier.ControlModifier and \
                    e.key() in (Qt.Key.Key_B, Qt.Key.Key_K):
                self._format_note(obj, bold=e.key() == Qt.Key.Key_B)
                return True
            elif e.type() == QEvent.Type.KeyPress and (
                    e.key() == Qt.Key.Key_Escape or
                    (e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and e.modifiers() & Qt.KeyboardModifier.ControlModifier)):
                self.finish_note()
                return True
        return super().eventFilter(obj, e)

    # ------------------------------------------------------------------ pre-scaled images

    def _bake_visible(self):
        if self._drag is not None or self._target is not None:
            self._idle.start()
            return
        view = QRectF(self.rect())
        keep = set()
        for it in self.state.items:
            r = self.screen_rect(it)
            if it.is_note or not r.intersects(view):
                continue
            keep.add(it.id)
            w, h = round(r.width()), round(r.height())
            if w < 4 or h < 4 or w * h > MAX_BAKED_PIXELS:
                continue
            sig = self._signature(it, r)
            cached = self._display.get(it.id)
            if (cached and cached[0] == sig) or (it.id, sig) in self._pending:
                continue
            src = images.cache.large(it.image) if max(w, h) > images.PREVIEW_SIDE else images.cache.preview(it.image)
            if src is None:
                continue
            tw, th = (w, h) if it.rot % 2 == 0 else (h, w)
            self._pending.add((it.id, sig))
            images.run_async(lambda s=src, i=dataclasses.replace(it), a=(tw, th): _bake(s, i, *a),
                             lambda img, iid=it.id, sg=sig: self._baked(iid, sg, img))
        for iid in [i for i in self._display if i not in keep]:
            del self._display[iid]

    def _baked(self, iid, sig, img):
        self._pending.discard((iid, sig))
        if not isinstance(img, QImage):
            return
        it = next((i for i in self.state.items if i.id == iid), None)
        if it is not None and self._signature(it, self.screen_rect(it)) == sig:
            self._display[iid] = (sig, img)
            self.update(self.screen_rect(it).toAlignedRect().adjusted(-3, -3, 6, 6))

    def _on_cache_changed(self):
        if self.isVisible():
            self.update()
            self._idle.start()

    def _on_board_changed(self):
        # Undo/redo puts back copies of the items: keep the same ones selected.
        ids = [it.id for it in self.selected]
        by_id = {it.id: it for it in self.state.items}
        sel = [by_id[i] for i in ids if i in by_id]
        if sel != self.selected:
            self.selected = sel
            self.selectionChanged.emit()
        if self._crop and self._crop["item"] not in self.state.items:
            self._crop = None
            self.toolChanged.emit()
        self.update()
        self._idle.start()

    def _on_replaced(self):
        """Another board was opened (or a new one started): its own camera, nothing selected."""
        self._added = []
        self._reveal.stop()
        self._display.clear()
        self._stop_anim()
        self._crop = None
        self.finish_note()
        self.selected = []
        self.selectionChanged.emit()
        if self.state.view:
            self.cx, self.cy, self.zoom = self.state.view
        else:
            self.cx, self.cy, self.zoom = 0.0, 0.0, 0.5
            if self.state.items:
                QTimer.singleShot(0, lambda: self.fit_all(animate=False))
        self.update()
        self._idle.start()

    def _on_items_added(self, new):
        self._added.extend(new)
        self._reveal.start()

    def _reveal_added(self):
        added, self._added = self._added, []
        added = [it for it in added if it in self.state.items]
        if not added:
            return
        view = QRectF(self.rect()).adjusted(0, self.pad_top, 0, -self.pad_bottom)
        if all(view.contains(self.screen_rect(it)) for it in added):
            return
        self.fit_all(animate=len(self.state.items) > len(added))

    # ------------------------------------------------------------------ mouse

    def mousePressEvent(self, e):
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        pos = e.position()
        if self._target is not None:
            self._stop_anim()
            self._camera_settled()
        if e.button() == Qt.MouseButton.MiddleButton or (e.button() == Qt.MouseButton.LeftButton and
                                                          (self._space or self.board_locked)):
            self._drag = {"kind": "pan", "last": pos, "start": pos}
            if self.board_locked and not self._space and e.button() == Qt.MouseButton.LeftButton:
                hit = self.item_at(pos)   # locked board: a click on a note still ticks a box or opens a link
                self._drag["note"] = hit if hit is not None and hit.is_note and not hit.ink else None
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return
        if self.draw_tool and e.button() == Qt.MouseButton.LeftButton:
            b = self.to_board(pos)
            self._drag = {"kind": "ink", "pts": [[b.x(), b.y()]]}
            return
        if self._picking:
            if e.button() == Qt.MouseButton.LeftButton:
                c = self._sample(pos)
                if c is not None:
                    QGuiApplication.clipboard().setText(c.name().upper())
                    self.state.notify("Copied " + describe_color(c))
            else:
                self.set_picking(False)
            return
        if self._crop and e.button() == Qt.MouseButton.LeftButton:
            self._crop_press(pos)
            return
        if e.button() == Qt.MouseButton.RightButton:
            it = self.item_at(pos)
            if it is not None and it not in self.selected:
                self.set_selected([it])
            elif it is None:
                self.set_selected([])
            self.contextRequested.emit(it, e.globalPosition())
            return
        if e.button() != Qt.MouseButton.LeftButton:
            return
        if self._rotate_hit(pos):
            it = self.selected[0]
            self._drag = {"kind": "rotate", "item": it}
            return
        if self._handle_hit(pos):
            it = self.selected[0]
            if it.angle:
                c = self.screen_rect(it).center()
                self._drag = {"kind": "resize_c", "item": it, "scale": it.scale,
                              "d0": max(4.0, math.hypot(pos.x() - c.x(), pos.y() - c.y()))}
                return
            b = it.bounds()
            self._drag = {"kind": "resize", "item": it, "left": b.left(), "top": b.top(),
                          "ew": b.width(), "eh": b.height(), "scale": it.scale}
            return
        it = self.item_at(pos)
        additive = bool(e.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier))
        if it is not None and it.locked and not additive:
            # A locked image can be selected, but dragging it moves the board instead.
            self.set_selected([it])
            self._drag = {"kind": "pan", "last": pos}
            return
        if it is not None:
            was_selected = it in self.selected
            if additive:
                if it in self.selected:
                    self.set_selected([i for i in self.selected if i is not it])
                    return
                self.set_selected(self.selected + [it])
            elif it not in self.selected:
                self.set_selected(self.with_groups([it]))
            self._drag = {"kind": "move", "start": pos, "moved": False, "item": it, "was_selected": was_selected,
                          "origin": [(i, i.cx, i.cy) for i in self.selected if not i.locked]}
        else:
            if additive:   # Ctrl or Shift + drag on empty space: select everything the box touches
                self._drag = {"kind": "band", "start": pos, "pos": pos, "base": list(self.selected)}
                return
            self.set_selected([])
            self._drag = {"kind": "pan", "last": pos}

    def mouseMoveEvent(self, e):
        pos = e.position()
        d = self._drag
        if self._picking and d is None:
            self._pick = (pos, self._sample(pos))
            self.update()
            return
        if d is not None and d["kind"] == "crop":
            self._crop_move(pos)
            return
        if d is None:
            if self.draw_tool:
                self.setCursor(Qt.CursorShape.CrossCursor)
                return
            if self._crop:
                pts, t = self._crop_points()
                near = any(math.hypot(pt.x() - pos.x(), pt.y() - pos.y()) <= 12 for pt in pts.values())
                inside = t.mapRect(QRectF(*(self._crop["item"].crop or (0, 0, self._crop["item"].w, self._crop["item"].h)))).contains(pos)
                self.setCursor(Qt.CursorShape.SizeAllCursor if near else
                               Qt.CursorShape.OpenHandCursor if inside else Qt.CursorShape.ArrowCursor)
                return
            if self._space or self.board_locked:
                self.setCursor(Qt.CursorShape.OpenHandCursor)
            elif self._handle_hit(pos):
                self.setCursor(Qt.CursorShape.SizeFDiagCursor)
            elif self.item_at(pos) is not None and not self.item_at(pos).locked:
                self.setCursor(Qt.CursorShape.SizeAllCursor)
            else:
                self.unsetCursor()
            return
        if d["kind"] == "ink":
            b = self.to_board(pos)
            if self.draw_tool["kind"] == "pen":
                last = d["pts"][-1]
                if math.hypot(b.x() - last[0], b.y() - last[1]) * self.zoom >= 2:
                    d["pts"].append([b.x(), b.y()])
            else:
                d["pts"] = [d["pts"][0], [b.x(), b.y()]]
            self.update()
            return
        if d["kind"] == "rotate":
            it = d["item"]
            c = self.screen_rect(it).center()
            a = math.degrees(math.atan2(pos.y() - c.y(), pos.x() - c.x())) + 90
            if not (e.modifiers() & Qt.KeyboardModifier.ShiftModifier):
                a = round(a / 15) * 15
            from refpad.core.store import normalize_angle
            it.angle = normalize_angle(a)
            self.state.moved()
            return
        if d["kind"] == "resize_c":
            it = d["item"]
            c = self.screen_rect(it).center()
            f = math.hypot(pos.x() - c.x(), pos.y() - c.y()) / d["d0"]
            it.scale = max(0.01, d["scale"] * f)
            self.state.moved()
            return
        if d["kind"] == "band":
            d["pos"] = pos
            box = QRectF(d["start"], pos).normalized()
            hit = self.with_groups([it for it in self.state.items if self.screen_bounds(it).intersects(box)])
            self.set_selected(d["base"] + [it for it in hit if it not in d["base"]])
            self.update()
            return
        if d["kind"] == "pan":
            delta = pos - d["last"]
            d["last"] = pos
            self.cx -= delta.x() / self.zoom
            self.cy -= delta.y() / self.zoom
            if delta.manhattanLength() > 0:
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
            self.update()
        elif d["kind"] == "move":
            delta = pos - d["start"]
            if not d["moved"]:
                if delta.manhattanLength() < 4:
                    return
                d["moved"] = True
                self.state.bring_to_front([i for i, _, _ in d["origin"]])
            if not self.rect().adjusted(-2, -2, 2, 2).contains(pos.toPoint()) and any(i.image and not i.ink for i, _, _ in d["origin"]):
                self._drag_out(d)   # past the window's edge: the pictures go to another app
                return
            for i, x, y in d["origin"]:
                i.cx = x + delta.x() / self.zoom
                i.cy = y + delta.y() / self.zoom
            if self.snap and d["origin"]:   # the moved pictures' top-left corner lands on the grid
                moved = [i for i, _, _ in d["origin"]]
                left = min(i.bounds().left() for i in moved)
                top = min(i.bounds().top() for i in moved)
                dx, dy = round(left / SNAP) * SNAP - left, round(top / SNAP) * SNAP - top
                for i in moved:
                    i.cx += dx
                    i.cy += dy
            self.state.moved()
        elif d["kind"] == "resize":
            b = self.to_board(pos)
            f = max((b.x() - d["left"]) / d["ew"], (b.y() - d["top"]) / d["eh"])
            f = max(f, 24 / max(1.0, min(d["ew"], d["eh"])))
            it = d["item"]
            it.scale = d["scale"] * f
            it.move_to(d["left"], d["top"])
            self.state.moved()

    def mouseReleaseEvent(self, e):
        d, self._drag = self._drag, None
        if d is None:
            return
        if d["kind"] == "pan":
            self.unsetCursor()
            self._camera_settled()
            it, start = d.get("note"), d.get("start")
            if it is not None and start is not None and (e.position() - start).manhattanLength() <= 4:
                hit_note = self.note_hit(it, e.position())
                if hit_note and hit_note[0] == "box" and not it.locked:
                    it.note = notes.toggle(it.note, hit_note[1])
                    self.state.edited()
                elif hit_note and hit_note[0] == "link":
                    from PySide6.QtCore import QUrl
                    from PySide6.QtGui import QDesktopServices
                    QDesktopServices.openUrl(QUrl(hit_note[1]))
        elif d["kind"] == "move":
            hit_note = None if d["moved"] or d.get("item") is None else self.note_hit(d["item"], e.position())
            if hit_note and hit_note[0] == "box" and not d["item"].locked:
                d["item"].note = notes.toggle(d["item"].note, hit_note[1])   # tick / untick
                self.state.edited()
            elif hit_note and hit_note[0] == "link" and d.get("was_selected"):
                from PySide6.QtCore import QUrl
                from PySide6.QtGui import QDesktopServices
                QDesktopServices.openUrl(QUrl(hit_note[1]))
            elif d["moved"]:
                self.state.edited()
            elif not (e.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)):
                hit = self.item_at(e.position())
                if hit is not None:
                    self.set_selected(self.with_groups([hit]))
        elif d["kind"] in ("resize", "resize_c", "rotate"):
            self.state.edited()
        elif d["kind"] == "ink":
            pts = d["pts"]
            if len(pts) >= 2 and max(abs(pts[-1][0] - pts[0][0]), abs(pts[-1][1] - pts[0][1]),
                                     max(abs(x - pts[0][0]) + abs(y - pts[0][1]) for x, y in pts)) * self.zoom > 3:
                from refpad.core.store import ink_item
                t = self.draw_tool
                self.state.add_items([ink_item(t["kind"], pts, t["color"], t["width"] / max(0.05, self.zoom))], place=False)
        self._idle.start()
        self.update()

    def mouseDoubleClickEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        if self._crop:
            self.finish_crop()
            return
        it = self.item_at(e.position())
        if it is not None and it.is_note and not it.ink:
            self.edit_note(it)
        elif it is not None:
            self.fit_item(it)
        else:
            self.fit_all()

    def wheelEvent(self, e):
        d = e.angleDelta().y() or e.angleDelta().x()
        if d:
            self._zoom_at(1.0018 ** d, e.position())
        e.accept()

    def event(self, e):
        if e.type() == QEvent.Type.NativeGesture and e.gestureType() == Qt.NativeGestureType.ZoomNativeGesture:
            self._zoom_at(1.0 + e.value(), e.position())   # touchpad pinch
            return True
        if e.type() == QEvent.Type.Gesture:
            pinch = e.gesture(Qt.GestureType.PinchGesture)
            if pinch is not None:
                f = pinch.scaleFactor()
                if f > 0:
                    c = self.mapFromGlobal(pinch.centerPoint().toPoint())
                    b = self.to_board(QPointF(c))
                    self.zoom = self._clamp(self.zoom * f)
                    self.cx = b.x() - (c.x() - self.width() / 2) / self.zoom
                    self.cy = b.y() - (c.y() - self.height() / 2) / self.zoom
                    self.update()
                if pinch.state() == Qt.GestureState.GestureFinished:
                    self._camera_settled()
                return True
        return super().event(e)

    # ------------------------------------------------------------------ keyboard

    def keyPressEvent(self, e):
        if self.draw_tool and e.key() == Qt.Key.Key_Escape:
            self.set_draw_tool(None)
            return
        if e.key() == Qt.Key.Key_Space and not e.isAutoRepeat():
            self._space = True
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            return
        if self._crop and e.key() in (Qt.Key.Key_Escape, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.finish_crop(cancel=e.key() == Qt.Key.Key_Escape)
            return
        if self._picking and e.key() == Qt.Key.Key_Escape:
            self.set_picking(False)
            return
        if e.key() == Qt.Key.Key_Escape and self.selected:
            self.set_selected([])
            return
        step = 40 / self.zoom
        moves = {Qt.Key.Key_Left: (-step, 0), Qt.Key.Key_Right: (step, 0), Qt.Key.Key_Up: (0, -step), Qt.Key.Key_Down: (0, step)}
        if e.key() in moves and (not self.selected or self.board_locked):
            dx, dy = moves[e.key()]
            self.animate_to(self.cx + dx * 3, self.cy + dy * 3, self.zoom)
            return
        if e.key() in moves and self.selected and not self.board_locked:
            dx, dy = moves[e.key()]
            f = 0.25 if e.modifiers() & Qt.KeyboardModifier.ShiftModifier else 0.05
            for it in [i for i in self.selected if not i.locked]:
                it.cx += dx * f
                it.cy += dy * f
            self.state.edited()
            return
        super().keyPressEvent(e)

    def keyReleaseEvent(self, e):
        if e.key() == Qt.Key.Key_Space and not e.isAutoRepeat():
            self._space = False
            self.unsetCursor()
            return
        super().keyReleaseEvent(e)

    def focusOutEvent(self, e):
        self._space = False
        super().focusOutEvent(e)

    def resizeEvent(self, e):
        free_h = max(1, self.height() - self.pad_top - self.pad_bottom)
        self.state.screen_aspect = max(0.5, min(3.0, self.width() / free_h))
        self._idle.start()

    def hideEvent(self, e):
        self._display.clear()
        self.finish_note()
        self.set_picking(False)

    def showEvent(self, e):
        super().showEvent(e)
        # A board without a saved view (e.g. a fresh install or an imported file): show all of it.
        if not getattr(self, "_shown_once", False):
            self._shown_once = True
            if self.state.view is None and self.state.items:
                QTimer.singleShot(0, lambda: self.fit_all(animate=False))
