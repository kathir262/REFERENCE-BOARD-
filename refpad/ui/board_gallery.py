"""The board gallery ("Your boards"): every board in Documents\\RefPad Boards, plus recent boards kept
elsewhere, as cards with a preview, like the canvas gallery of a drawing app. RefPad opens on it.

Click a card to continue that board; right-click it for Float on top, Rename, Duplicate, Show in folder and
Delete (to the Recycle Bin). New board opens an empty canvas; RefPad asks for its name when you leave it.
"""
import os
import shutil
import time
from pathlib import Path

from PySide6.QtCore import QFile, QPoint, QSize, Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QFileDialog, QFrame, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QMessageBox,
                               QPushButton, QScrollArea, QToolButton, QVBoxLayout, QWidget)

from refpad.core import boards, images
from refpad.core.store import BOARD, PDF, PRACTICE
from refpad.settings import settings
from refpad.ui import theme
from refpad.ui.widgets import header, item, menu

CARD_W = 290
GAP = 20


def mode_on(mode: str) -> bool:
    return bool(settings["mode_" + mode])


def ago(t: float) -> str:
    s = max(0, time.time() - t)
    if s < 60:
        return "just now"
    for unit, size in (("minute", 60), ("hour", 3600), ("day", 86400), ("week", 604800)):
        n = int(s // size)
        nxt = {"minute": 3600, "hour": 86400, "day": 604800, "week": 10 ** 12}[unit]
        if s < nxt:
            return f"{n} {unit}{'s' if n != 1 else ''} ago"
    return time.strftime("%d %b %Y", time.localtime(t))


class Card(QFrame):
    def __init__(self, gallery, entry: dict, width: int):
        super().__init__(objectName="BoardCard")
        self.gallery, self.entry = gallery, entry
        st = gallery.win.state
        current = bool(st.board_path) and os.path.normcase(os.path.abspath(st.board_path)) == \
            os.path.normcase(os.path.abspath(entry["path"]))
        self.setProperty("current", current)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedWidth(width)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 14)
        lay.setSpacing(4)
        pw = width - 20
        self.pic = QLabel(objectName="CardPreview")
        self.pic.setFixedSize(pw, round(pw * 0.66))
        self.pic.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.pic.setText("No preview yet")
        lay.addWidget(self.pic)
        # The board's menu (also on right-click): Rename, Duplicate, Show in folder, Delete…
        more = QToolButton(self.pic, objectName="CardMore")
        more.setIcon(theme.icon("more", theme.TEXT))
        more.setIconSize(QSize(18, 18))
        more.setFixedSize(32, 32)
        more.setCursor(Qt.CursorShape.PointingHandCursor)
        more.setToolTip("Rename, duplicate, delete…")
        more.setStyleSheet(f"QToolButton#CardMore {{ background: rgba(14,14,16,215); border: 1px solid {theme.STROKE};"
                           f" border-radius: 16px; }} QToolButton#CardMore:hover {{ background: {theme.RAISED}; }}")
        more.move(pw - 32 - 6, 6)
        more.clicked.connect(lambda: gallery.card_menu(entry, more.mapToGlobal(QPoint(0, more.height() + 2))))
        self.more = more
        name = QLabel(entry["name"], objectName="CardName")
        name.setContentsMargins(4, 8, 4, 0)
        lay.addWidget(name)
        parts = [f"{entry['pictures']} picture{'s' if entry['pictures'] != 1 else ''}"] if entry["pictures"] else []
        if entry["notes"]:
            parts.append(f"{entry['notes']} note{'s' if entry['notes'] != 1 else ''}")
        if entry.get("poses"):
            parts.append(f"{entry['poses']} pose{'s' if entry['poses'] != 1 else ''}")
        if entry.get("pdfs"):
            parts.append(f"{entry['pdfs']} PDF{'s' if entry['pdfs'] != 1 else ''}")
        parts.append(ago(entry["mtime"]))
        info = QLabel(("Open now · " if current else "") + " · ".join(parts), objectName="CardInfo")
        info.setProperty("current", current)
        info.setContentsMargins(4, 0, 4, 0)
        lay.addWidget(info)
        self.setToolTip(entry["path"])

    def set_preview(self, img):
        if img is None or img.isNull():
            return
        size = self.pic.size()
        pm = QPixmap.fromImage(img).scaled(size, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                           Qt.TransformationMode.SmoothTransformation)
        x, y = (pm.width() - size.width()) // 2, (pm.height() - size.height()) // 2
        self.pic.setPixmap(pm.copy(x, y, size.width(), size.height()))

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.gallery.open_board(self.entry["path"])
        elif e.button() == Qt.MouseButton.RightButton:
            self.gallery.card_menu(self.entry, e.globalPosition().toPoint())


class NewCard(QFrame):
    def __init__(self, gallery, width: int, height: int):
        super().__init__(objectName="NewCard")
        self.gallery = gallery
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(width, height)
        lay = QVBoxLayout(self)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        plus = QLabel("+", objectName="PlusCircle")
        plus.setFixedSize(64, 64)
        plus.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(plus, 0, Qt.AlignmentFlag.AlignHCenter)
        t = QLabel("New board", objectName="CardName")
        t.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addSpacing(10)
        lay.addWidget(t, 0, Qt.AlignmentFlag.AlignHCenter)
        sub = QLabel("A mood board for a new series", objectName="CardInfo")
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(sub, 0, Qt.AlignmentFlag.AlignHCenter)
        self.setToolTip("New board  (Ctrl+N)")

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.gallery.new_board()


class BoardGallery(QWidget):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setObjectName("Gallery")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(34, 26, 34, 0)
        lay.setSpacing(18)
        head = QHBoxLayout()
        head.addWidget(QLabel("Your boards", objectName="GalleryTitle"), 1)
        self.btn_practice = self._pill("timer", "Practice", lambda: self.start_fresh(PRACTICE))
        self.btn_pdf = self._pill("pdf", "PDF", lambda: self.start_fresh(PDF))
        self.btn_open = self._pill("folder", "Open file", self.open_file)
        self.btn_settings = self._pill("settings", "Settings", self.open_settings)
        self.btn_settings.setToolTip("Settings (Ctrl+,)")
        for b in (self.btn_practice, self.btn_pdf, self.btn_open, self.btn_settings):
            head.addWidget(b)
        lay.addLayout(head)
        self.scroll = QScrollArea(objectName="GalleryScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)   # cards always fit the width
        self.body = QWidget(objectName="GalleryBody")
        self.grid = QGridLayout(self.body)
        self.grid.setContentsMargins(0, 0, 0, 30)
        self.grid.setSpacing(GAP)
        self.grid.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.scroll.setWidget(self.body)
        lay.addWidget(self.scroll, 1)
        self._entries = []
        self._token = 0
        self._columns = 0
        self._card_w = 0
        # A bar at the bottom for a few seconds ("… saved automatically", "Copied as …").
        self.bar = QLabel(self, objectName="GalleryBar")
        self.bar.setStyleSheet(f"QLabel#GalleryBar {{ background: {theme.RAISED}; color: {theme.TEXT};"
                               f" border: 1px solid {theme.STROKE}; border-radius: 20px; padding: 10px 20px;"
                               f" font-size: 14px; }}")
        self.bar.hide()
        self._bar_token = 0
        self.hide()

    def show_bar(self, text: str):
        """Shows `text` at the bottom of the boards screen for 3 seconds."""
        self.bar.setText(f"<span style='color:{theme.ACCENT}'>✓</span>&nbsp;&nbsp;{text}")
        self.bar.adjustSize()
        self._place_bar()
        self.bar.show()
        self.bar.raise_()
        self._bar_token += 1
        token = self._bar_token
        QTimer.singleShot(3000, lambda: token == self._bar_token and self.bar.hide())

    def _place_bar(self):
        self.bar.move((self.width() - self.bar.width()) // 2, self.height() - self.bar.height() - 28)

    def _pill(self, icon: str, text: str, fn) -> QPushButton:
        b = QPushButton(theme.icon(icon, theme.TEXT), "  " + text)
        b.setProperty("kind", "pill")
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.clicked.connect(fn)
        return b

    # ------------------------------------------------------------------ showing

    def open_gallery(self):
        """Keeps the board on screen (saved, named if it has pictures), then shows the gallery."""
        if self.isVisible():
            return self.refresh()
        st = self.win.state
        left = st.has_content   # the board you leave is saved (and named, if RefPad asks): say so

        def then():
            self._show_now()
            if left:
                self.show_bar(f"“{st.board_name}” saved automatically")
        self.win.files._before_switch(then)

    def _show_now(self):
        self.btn_practice.setVisible(mode_on(PRACTICE))
        self.btn_pdf.setVisible(mode_on(PDF))
        self.setGeometry(self.win.rect())
        self.show()
        self.raise_()
        self.refresh()

    def refresh(self):
        self._token += 1
        token = self._token
        recent = self.win.files.recent()
        images.run_async(lambda: boards.list_library(recent), lambda res: self._fill(res, token))

    def _fill(self, entries, token):
        if token != self._token or isinstance(entries, Exception):
            return
        self._entries = entries
        self._layout_cards()

    def _layout_cards(self):
        while self.grid.count():
            w = self.grid.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        avail = self._avail()
        cols = max(2, (avail + GAP) // (CARD_W + GAP))
        width = (avail - GAP * (cols - 1)) // cols
        self._columns = cols
        self._card_w = width
        height = 10 + round((width - 20) * 0.66) + 78
        self.grid.addWidget(NewCard(self, width, height), 0, 0)
        cards = []
        for i, e in enumerate(self._entries, start=1):
            c = Card(self, e, width)
            c.setMinimumHeight(height)
            self.grid.addWidget(c, i // cols, i % cols)
            cards.append(c)
        token = self._token
        for c in cards:
            path = c.entry["path"]
            images.run_async(lambda p=path: boards.read_preview(p),
                             lambda img, c=c: token == self._token and not isinstance(img, Exception) and c.set_preview(img))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.bar.isVisible():
            self._place_bar()
        if self._entries is not None and self.isVisible():
            avail = self._avail()
            too_wide = self._columns * self._card_w + GAP * (self._columns - 1) > avail
            if max(2, (avail + GAP) // (CARD_W + GAP)) != self._columns or too_wide:
                self._layout_cards()

    def _avail(self) -> int:
        """Width for the cards, leaving room for the scroll bar that many boards bring (or the right column
        would be cut off when it appears)."""
        sb = self.scroll.verticalScrollBar()
        return max(300, self.scroll.viewport().width() - (0 if sb.isVisible() else sb.sizeHint().width()))

    # ------------------------------------------------------------------ actions

    def open_board(self, path: str):
        st = self.win.state
        same = st.board_path and os.path.normcase(os.path.abspath(st.board_path)) == os.path.normcase(os.path.abspath(path))
        self.hide()
        if not same:
            self.win.files.open(path)
        st.set_mode(BOARD)

    def new_board(self):
        self.hide()
        self.win.files.new_board()

    def start_fresh(self, mode: str):
        """Practice or PDF from the gallery start a new board of their own: empty, with no practice poses and no
        PDFs from other boards (the last board stays in the gallery). PDF asks for the PDF to read straight away."""
        self.hide()
        self.win.files.new_board(mode, then=(lambda: self.win.pick_pdf(PDF)) if mode == PDF else None)

    def open_settings(self):
        """Settings from the boards screen; a mode turned off there leaves this screen too."""
        self.win.show_settings()
        self.btn_practice.setVisible(mode_on(PRACTICE))
        self.btn_pdf.setVisible(mode_on(PDF))
        self.refresh()

    def open_file(self):
        folder = boards.default_folder()
        path, _ = QFileDialog.getOpenFileName(self.win, "Open a board", str(folder) if folder.exists() else "",
                                              boards.FILTER)
        if path:
            self.hide()
            self.win.files.open(path)

    def card_menu(self, e: dict, at: QPoint):
        m = menu(self)
        header(m, e["name"])
        item(m, "Open", "image", lambda: self.open_board(e["path"]))
        item(m, "Float on top of other apps", "float", lambda: (self.open_board(e["path"]), self.win.set_float(True)))
        item(m, "Rename…", "note", lambda: self.rename(e))
        item(m, "Duplicate", "copy", lambda: self.duplicate(e))
        item(m, "Show in folder", "folder", lambda: _show(e["path"]))
        m.addSeparator()
        item(m, "Delete board…", "delete", lambda: self.delete(e), danger=True)
        m.exec(at)

    def _is_current(self, path: str) -> bool:
        p = self.win.state.board_path
        return bool(p) and os.path.normcase(os.path.abspath(p)) == os.path.normcase(os.path.abspath(path))

    def rename(self, e: dict):
        if self._is_current(e["path"]):
            self.win.files.rename()
            return self.refresh()
        text, ok = QInputDialog.getText(self.win, "Rename board", "New name for this board", text=e["name"])
        name = boards.clean_name(text) if ok else ""
        if not name or name == e["name"]:
            return
        new = str(Path(e["path"]).with_name(name + boards.EXT))
        if os.path.exists(new) and os.path.normcase(new) != os.path.normcase(e["path"]):
            return self.show_bar(f"There is already a board called “{name}” there")
        try:
            os.replace(e["path"], new)
        except OSError:
            return self.show_bar("This board can't be renamed (is it open in another app?)")
        self.win.files._forget(e["path"])
        self.win.files._remember(new)
        self.refresh()

    def duplicate(self, e: dict):
        if self._is_current(e["path"]):
            self.win.files.save_now_if_needed()
        target = self.win.files.unique_path(e["name"] + " copy")
        try:
            shutil.copy2(e["path"], target)
        except OSError:
            return self.show_bar("Couldn't copy this board")
        os.utime(target, None)   # newest first in the gallery
        self.show_bar(f"Copied as “{Path(target).stem}”")
        self.refresh()

    def delete(self, e: dict):
        box = QMessageBox(self.win)
        box.setWindowTitle("Delete board")
        box.setText(f"Move “{e['name']}” to the Recycle Bin?")
        box.setInformativeText("You can get it back from the Recycle Bin.")
        ok = box.addButton("Move to Recycle Bin", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is not ok:
            return
        current = self._is_current(e["path"])
        if not QFile.moveToTrash(e["path"]):
            return self.show_bar("This board can't be deleted (is it open in another app?)")
        self.win.files._forget(e["path"])
        if current:   # the deleted board was on screen: an empty one takes its place (not saved again)
            self.win.state.replace_board([], None, None)
        self.refresh()


def _show(path: str):
    from refpad.ui.board_files import show_in_folder
    show_in_folder(path)
