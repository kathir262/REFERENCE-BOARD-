"""Boards as files: the board gallery, New / Open / Save as / Rename.

Every board is a .refpad file. Boards live in Documents\\RefPad Boards (the gallery lists that folder and
recent boards kept elsewhere) and save themselves a few seconds after each change, when you switch boards
and when you close RefPad. An untitled board with pictures is saved into that folder when you leave it,
after RefPad asks for its name.
"""
import dataclasses
import os
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox

from refpad.core import boards, images
from refpad.core.store import BOARD
from refpad.settings import settings
from refpad.ui.widgets import header, item

MAX_RECENT = 10


class BoardFiles:
    def __init__(self, win, state):
        self.win = win
        self.state = state
        self._saving = False
        self._queue = []
        # A board with a file saves itself shortly after the last change.
        self._auto = QTimer(win)
        self._auto.setSingleShot(True)
        self._auto.setInterval(3000)
        self._auto.timeout.connect(self._autosave)
        state.boardChanged.connect(self._kick)

    def _kick(self):
        if self.state.board_path:
            self._auto.start()

    def _autosave(self):
        st = self.state
        if st.board_path and st.board_dirty and st.items and not self._saving and not self._queue:
            self._write(st.board_path, quiet=True)

    def unique_path(self, name: str) -> str:
        """A new file for a board called `name` in Documents\\RefPad Boards ("name 2" if it is taken)."""
        folder = boards.default_folder()
        folder.mkdir(parents=True, exist_ok=True)
        base = boards.clean_name(name) or "Untitled board"
        path, n = folder / (base + boards.EXT), 2
        while path.exists():
            path, n = folder / f"{base} {n}{boards.EXT}", n + 1
        return str(path)

    # ------------------------------------------------------------------ recent list

    def recent(self) -> list:
        out = [p for p in settings["recent_boards"] or [] if os.path.exists(p)]
        return out[:MAX_RECENT]

    def _remember(self, path: str):
        key = os.path.normcase(os.path.abspath(path))
        rest = [p for p in settings["recent_boards"] or [] if os.path.normcase(os.path.abspath(p)) != key]
        settings["recent_boards"] = [path] + rest[:MAX_RECENT - 1]

    # ------------------------------------------------------------------ saving

    def _snapshot(self):
        st = self.state
        b = self.win.board
        return [it.to_json() for it in st.items], [round(b.cx, 2), round(b.cy, 2), round(b.zoom, 5)]

    def save(self, then=None) -> bool:
        """Ctrl+S: saves now (an untitled board goes into Documents\\RefPad Boards under its name)."""
        if not self.state.board_path:
            if not self.state.items:
                return False
            self._write(self.unique_path(self.name_for_untitled()), then)
            return True
        self._write(self.state.board_path, then)
        return True

    def save_as(self, then=None) -> bool:
        st = self.state
        folder = Path(st.board_path).parent if st.board_path else boards.default_folder()
        folder.mkdir(parents=True, exist_ok=True)
        path, _ = QFileDialog.getSaveFileName(self.win, "Save board", str(folder / (st.board_name + boards.EXT)),
                                              "RefPad boards (*.refpad)")
        if not path:
            return False
        if not path.lower().endswith(boards.EXT):
            path += boards.EXT
        self._write(path, then)
        return True

    def _write(self, path: str, then=None, quiet: bool = False):
        """Saves the board as it is right now; writes happen one after another on a worker thread."""
        items_json, view = self._snapshot()
        snap = [dataclasses.replace(i) for i in self.state.items]   # for the gallery preview
        self._queue.append((path, items_json, view, then, snap, quiet))
        if not self._saving:
            self._next()

    def _next(self):
        if not self._queue:
            return
        self._saving = True
        path, items_json, view, then, snap, quiet = self._queue.pop(0)
        st = self.state
        if not quiet:
            st.busy(f"Saving “{Path(path).stem}”…")

        def done(result):
            self._saving = False
            if isinstance(result, Exception):
                st.notify(str(result))
            else:
                same = st.board_path and os.path.normcase(os.path.abspath(st.board_path)) == os.path.normcase(os.path.abspath(path))
                if same or st.board_path is None:
                    st.mark_saved(path)
                self._remember(path)
                if not quiet:
                    st.notify(f"Saved “{Path(path).stem}”")
            if then:
                then()
            self._next()

        bg = self.win.board_background()

        def work():
            from refpad.ui.board_export import render_board
            try:
                preview = render_board(snap, bg, max_side=720, small=True) if snap else None
            except Exception:
                preview = None   # the board is still saved, just without a gallery picture
            boards.write_board(path, items_json, view, preview)

        images.run_async(work, done)

    def save_now_if_needed(self):
        """On close: a board that has a file is written straight away (it only takes a moment)."""
        st = self.state
        if st.board_path and st.board_dirty and st.items:
            items_json, view = self._snapshot()
            try:
                boards.write_board(st.board_path, items_json, view)
                st.mark_saved(st.board_path)
                self._remember(st.board_path)
            except boards.BoardError:
                pass   # the board itself is still kept by RefPad and comes back next time

    def _before_switch(self, then):
        """Keeps the board on screen before another one is shown, then calls then(): a board with a file saves
        itself; an untitled one with pictures is saved into Documents\\RefPad Boards (named first)."""
        st = self.state
        if not st.items:
            return then()
        if st.board_path:
            return self._write(st.board_path, then, quiet=True) if st.board_dirty else then()
        self._write(self.unique_path(self.name_for_untitled()), then)

    def name_for_untitled(self) -> str:
        """The name an untitled board is saved under: the one it was given, or one asked for now."""
        st = self.state
        if st.board_suggested:
            return st.board_suggested
        return self.ask_name("Name this board", "Name this board", "") or "Untitled board"

    # ------------------------------------------------------------------ new / open

    def new_board(self, mode=BOARD):
        """An empty canvas right away (name it from its title, or RefPad asks when you leave it)."""
        def go():
            self.state.replace_board([], None, None)
            self.state.set_mode(mode)
        st = self.state
        if not st.items and not st.board_path and not st.board_suggested:
            return go()   # already an empty, unnamed board
        self._before_switch(go)

    # ------------------------------------------------------------------ naming

    @property
    def has_name(self) -> bool:
        return bool(self.state.board_path or self.state.board_suggested)

    def ask_name(self, title: str, label: str, current: str):
        """Asks for a board name. None = cancelled or left empty."""
        dlg = QInputDialog(self.win)
        dlg.setWindowTitle(title)
        dlg.setLabelText(label + "\n(for example: Chapter 3 references)")
        dlg.setTextValue(current)
        dlg.setOkButtonText("OK")
        dlg.setCancelButtonText("Skip" if not current else "Cancel")
        dlg.resize(380, dlg.sizeHint().height())
        if dlg.exec() != QInputDialog.DialogCode.Accepted:
            return None
        return boards.clean_name(dlg.textValue()) or None

    def rename(self):
        """Names an untitled board, or renames the board's file (in the same folder)."""
        st = self.state
        named = self.has_name
        name = self.ask_name("Rename board" if named else "Name this board",
                             "New name for this board" if named else "Name this board", st.board_name if named else "")
        if name is None or name == st.board_name:
            return
        old = st.board_path
        if not old:
            st.name_board(name)
            return st.notify(f"Board named “{name}”")
        new = str(Path(old).with_name(name + boards.EXT))
        same_file = os.path.normcase(os.path.abspath(new)) == os.path.normcase(os.path.abspath(old))
        if os.path.exists(new) and not same_file:
            return st.notify(f"There is already a board called “{name}” in that folder")
        if self._saving or self._queue:
            return st.notify("Still saving – try again in a moment")
        if os.path.exists(old):
            try:
                os.replace(old, new)
            except OSError:
                return st.notify("This board's file can't be renamed (is it open in another app?)")
            self._forget(old)
            st.name_board(name, new)
            self._remember(new)
        else:   # the file is gone (moved or deleted): the next save writes it under the new name
            st.name_board(name, new)
            if st.items:
                self._write(new)
        st.notify(f"Renamed to “{name}”")

    def _forget(self, path: str):
        key = os.path.normcase(os.path.abspath(path))
        settings["recent_boards"] = [p for p in settings["recent_boards"] or []
                                     if os.path.normcase(os.path.abspath(p)) != key]

    def open_dialog(self):
        folder = boards.default_folder()
        start = str(folder) if folder.exists() else ""
        path, _ = QFileDialog.getOpenFileName(self.win, "Open a board", start, boards.FILTER)
        if path:
            self.open(path)

    def open(self, path: str):
        st = self.state
        if st.board_path and os.path.normcase(os.path.abspath(st.board_path)) == os.path.normcase(os.path.abspath(path)):
            # The file of the board that is showing: bring back the saved version from disk.
            if st.items and not st.board_dirty:
                st.set_mode(BOARD)
                st.notify(f"“{Path(path).stem}” is already open")
                return
            if st.items and not self._confirm_revert(Path(path).stem):
                return
            return self._load(path)
        self._before_switch(lambda: self._load(path))

    def _confirm_revert(self, name: str) -> bool:
        box = QMessageBox(self.win)
        box.setWindowTitle("Open the saved board?")
        box.setText(f"Go back to the saved version of “{name}”?")
        box.setInformativeText("The changes you made since you last saved it will be lost.")
        ok = box.addButton("Open saved version", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(ok)
        box.exec()
        return box.clickedButton() is ok

    def _load(self, path: str):
        self.state.busy(f"Opening “{Path(path).stem}”…")
        images.run_async(lambda: boards.read_board(path), lambda res: self._opened(path, res))

    def _opened(self, path: str, res):
        st = self.state
        if isinstance(res, Exception):
            msg = str(res) if isinstance(res, boards.BoardError) else "This board file can't be opened."
            st.notify(msg)
            return
        own = res.kind == "refpad" or res.kind == "refpad-v1"
        st.replace_board(res.items, path if own else None, res.view, "" if own else Path(path).stem)
        if own:
            self._remember(path)
        st.set_mode(BOARD)
        n = len(res.items)
        extra = f" · {res.missing} picture{'s' if res.missing != 1 else ''} couldn't be found" if res.missing else ""
        older = " (from RefPad 1.0; it will be saved in the new format)" if res.kind == "refpad-v1" else ""
        if res.kind == "bee":
            older = " (from BeeRef; use Save as to keep it as a RefPad board)"
        st.notify(f"Opened “{Path(path).stem}” · {n} picture{'s' if n != 1 else ''}{extra}{older}")

    # ------------------------------------------------------------------ menu

    def fill_menu(self, m, with_header: bool = True, short: bool = False):
        """The board name menu: all boards, rename, new, open, and a copy as a file (boards save themselves)."""
        st = self.state
        if with_header:
            header(m, st.board_name)
        if getattr(self.win, "gallery", None) is not None:
            item(m, "All boards", "grid", self.win.show_gallery, shortcut="Ctrl+B")
        item(m, "Rename board…" if self.has_name else "Name this board…", "note", self.rename, shortcut="F2")
        item(m, "New board", "add", self.new_board, shortcut="Ctrl+N")
        item(m, "Open a board file…", "folder", self.open_dialog, shortcut="Ctrl+O")
        if short:
            return
        item(m, "Save a copy as…", "copy", self.save_as, enabled=bool(st.items), shortcut="Ctrl+Shift+S")
        if st.board_path:
            item(m, "Show in folder", "folder", lambda: show_in_folder(st.board_path))


def show_in_folder(path: str):
    """Opens File Explorer with the file selected."""
    import subprocess
    try:
        subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
    except OSError:
        pass
