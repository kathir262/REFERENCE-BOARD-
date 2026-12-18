"""RefPad's window. It has two looks, like the Android app:

- the full window: top bar with Board / Practice / PDF, tools in a floating bar at the bottom;
- "Float on top": a small always-on-top window to keep next to your drawing app, with compact controls
  and adjustable see-through.

Every tool is a QAction, so keyboard shortcuts, toolbar buttons and the "More" menus share one state.
"""
import ctypes
import os
import time
from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QIcon, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QApplication, QDialog, QFileDialog, QHBoxLayout, QLabel, QPushButton, QSizeGrip,
                               QStackedWidget, QToolButton,
                               QVBoxLayout, QWidget, QWidgetAction)

from refpad import __version__, paths
from refpad.core import images, updater, winapps
from refpad.core import boards
from refpad.core.importer import split_paths
from refpad.core.store import BOARD, INTERVALS, PDF, PRACTICE
from refpad.core.timer import clock, interval_label
from refpad.settings import settings
from refpad.ui import theme
from refpad.ui.board_files import BoardFiles
from refpad.ui.board_gallery import BoardGallery
from refpad.ui.board_view import BoardView
from refpad.ui.pdf_pages import PdfPagesDialog
from refpad.ui.pdf_panel import PdfPagesPanel, SearchBar
from refpad.ui.pin_window import PinWindow
from refpad.ui.dialogs import AboutDialog, SettingsDialog, ShortcutsDialog, UpdateDialog
from refpad.ui.pdf_view import PdfView
from refpad.ui.practice_view import PracticeView
from refpad.ui.widgets import (AdaptiveToolbar, EmptyState, Hud, IconButton, Segments, StatusChip, ToolButton, header,
                               item, make_action, menu)

IMAGE_FILTER = "Pictures (*.png *.jpg *.jpeg *.jfif *.webp *.bmp *.gif *.tif *.tiff *.tga);;All files (*.*)"
PDF_FILTER = "PDF files (*.pdf)"
OPACITIES = (1.0, 0.85, 0.7, 0.55)
EDGE = 5   # resize border of the floating window
SIDES = ("bottom", "left", "right")
BOARD_DIRECT_PAGES = 30   # a PDF this short goes onto the board without asking which pages
# No two of these can match the same key press (Qt then treats the press as ambiguous and does nothing):
# Ctrl+Shift+= arrives as Ctrl++, Shift+= as +, and number-pad keys fall back to the plain ones.
ZOOM_IN_KEYS = ["Ctrl+=", "Ctrl++", "=", "+"]
ZOOM_OUT_KEYS = ["Ctrl+-", "Ctrl+_", "-", "_"]
# Windows key codes of the =/+ and -/_ keys, on the main keyboard and the number pad (a last resort for
# keys that arrive in a form no shortcut above matches, e.g. from some macro pads)
VK_ZOOM_IN, VK_ZOOM_OUT = (0xBB, 0x6B), (0xBD, 0x6D)
BUBBLE = 48   # the folded tool bar


class Content(QWidget):
    """The views plus what floats over them (tool bar, empty card, status chip)."""

    def __init__(self, win):
        super().__init__()
        self.win = win

    def resizeEvent(self, e):
        self.win.layout_overlays()

    def chip_bottom(self):
        return self.win.chip_bottom()

    def chip_left(self, chip_w: int):
        return self.win.chip_left(chip_w)


class Dock(QWidget):
    """Bottom tool row of the floating window."""

    def __init__(self, win):
        super().__init__()
        self.win = win

    def resizeEvent(self, e):
        self.win.fit_dock()


class MainWindow(QWidget):
    def __init__(self, state, timer, engine, importer):
        super().__init__()
        self.state, self.timer, self.engine, self.importer = state, timer, engine, importer
        self.float_mode = False
        self.pinned = False
        self.update_rel = None     # a newer RefPad found on GitHub
        self._grips = []
        self._grip_drag = None
        self.setWindowTitle("RefPad")
        self.setWindowIcon(QIcon(str(paths.resource("refpad/assets/refpad.ico"))))
        self.setAcceptDrops(True)
        self.setMouseTracking(True)
        self.setMinimumSize(340, 300)
        self.files = BoardFiles(self, state)
        self._build_actions()
        self.shortcut_defaults = {n: [k.toString() for k in a.shortcuts()] for n, a in self.named_actions()}
        self.apply_shortcuts()
        self._top_state = None   # keep on top of one app: is RefPad on top right now
        self._top_timer = QTimer(self, interval=400, timeout=self._check_top_app)
        if settings["top_app"]:
            QTimer.singleShot(1500, lambda: self.set_top_app(settings["top_app"], quiet=True))
        self._build_ui()
        self.gallery = BoardGallery(self)
        self._connect()
        self.apply_modes()
        self._restore_geometry(False)
        if settings["float_mode"]:
            self.set_float(True, initial=True)
        self.board.set_board_locked(bool(settings["board_locked"]))
        self.board.snap = bool(settings["snap_grid"])
        self._apply_mode(state.mode)
        QTimer.singleShot(7000, self._auto_check_updates)

    # ================================================================== actions

    def _act(self, *args, **kw) -> QAction:
        a = make_action(self, *args, **kw)
        self.addAction(a)   # shortcuts work anywhere in the window
        return a

    def _build_actions(self):
        A = self._act
        # Board
        self.a_image = A("Image", "image", lambda: self.pick_images(BOARD), "Ctrl+I", "Add images to the board", accent=True)
        self.a_pdf = A("PDF", "pdf", lambda: self.pick_pdf(None), tip="Add a PDF", accent=True)
        self.a_open_any = A("Open", "folder", self.open_any, "Ctrl+O", "Open a board (or a PDF in the PDF reader)")
        self.a_new_board = A("New board", "add", lambda: self.files.new_board(), "Ctrl+N")
        self.a_rename = A("Rename board…", "note", lambda: self.files.rename(), "F2")
        self.a_save = A("Save board", "copy", lambda: self.files.save(), "Ctrl+S")
        self.a_save_as = A("Save board as…", "copy", lambda: self.files.save_as(), "Ctrl+Shift+S")
        self.a_flip = A("Flip", "flip", self.flip_selected, "H", "Flip horizontally", checkable=True)
        self.a_bw = A("B&W", "bw", self.bw_selected, "G", "Black & white", checkable=True)
        self.a_rotate = A("Rotate", "rotate", lambda: self.rotate_selected(1), "R", "Rotate right")
        self.a_rotate_left = A("Rotate left", "rotate_left", lambda: self.rotate_selected(-1), "Shift+R")
        self.a_copy = A("Copy", "copy", self.copy_selected, "Ctrl+C", "Copy image")
        self.a_paste = A("Paste", "paste", self.paste, "Ctrl+V", "Paste images")
        self.a_delete = A("Delete", "delete", self.delete_selected, ["Del", "Backspace"], danger=True)
        self.a_arrange = A("Arrange", "arrange", self.arrange, "Ctrl+Shift+A", "Arrange in rows")
        self.a_fit = A("Fit", "fit", self.fit, ["F", "1"], "Fit to window")
        self.a_select_all = A("Select all", "arrange", lambda: self.board.select_all(), "Ctrl+A")
        self.a_front = A("Bring to front", "arrange", lambda: self.state.bring_to_front(self.board.selected), "PgUp")
        self.a_back = A("Send to back", "arrange", lambda: self.state.send_to_back(self.board.selected), "PgDown")
        # Every usual zoom key, so the same shortcut (or tablet key, macro pad) as in a drawing app works here too.
        self.a_zoom_in = A("Zoom in", "zoom", lambda: self.zoom(1.25), ZOOM_IN_KEYS)
        self.a_zoom_out = A("Zoom out", "zoom", lambda: self.zoom(0.8), ZOOM_OUT_KEYS)
        self.a_undo = A("Undo", "undo", self.state.undo, "Ctrl+Z", "Undo")
        self.a_redo = A("Redo", "redo", self.state.redo, ["Ctrl+Y", "Ctrl+Shift+Z"], "Redo")
        self.a_crop = A("Crop", "crop", self.toggle_crop, "C", "Crop the selected image", checkable=True)
        self.a_note = A("Note", "note", self.add_note, "N", "Add a note to the board")
        self.a_picker = A("Colour", "picker", self.toggle_picker, "I", "Pick a colour from a picture", checkable=True)
        self.a_lock = A("Lock", "lock", self.toggle_lock, "L", "Lock the selected images in place", checkable=True)
        self.a_export = A("Export board as PNG…", "export", self.export_board, "Ctrl+E")
        self.a_layout = A("Layout", "arrange", self.show_layout_menu, tip="Arrange, make the same size, align")
        self.a_draw = A("Draw", "draw", self.show_draw_menu, tip="Draw on the board: pen, lines, arrows, boxes, ellipses (Esc stops)",
                        checkable=True)
        self.a_group = A("Group", "group", self.group_selected, "Ctrl+G", "Group: move and select together")
        self.a_ungroup = A("Ungroup", "group", self.ungroup_selected, "Ctrl+Shift+G")
        self.a_snap = A("Snap to grid", "grid", self.toggle_snap, "Ctrl+'", checkable=True)
        self.a_snap.setChecked(bool(settings["snap_grid"]))
        self._ink = {"kind": "pen", "color": "#FACC15", "width": 5.0}
        self.a_shortcuts = A("Keyboard shortcuts…", "settings", lambda: ShortcutsDialog(self).exec())
        self.a_turn = A("Turn 15° right", "rotate", lambda: self.turn_selected(15), "]")
        self.a_turn_left = A("Turn 15° left", "rotate_left", lambda: self.turn_selected(-15), "[")
        self.a_straighten = A("Straighten", "reset", self.straighten_selected)
        self.a_flip_v = A("Flip upside down", "flip", self.flip_v_selected, "Shift+H")
        self.a_save_pics = A("Save pictures to a folder…", "export", self.save_pictures)
        self.a_info = A("Picture info…", "info", self.picture_info, "Alt+Return")
        self.a_click_through = A("Click-through", "opacity", self.toggle_click_through, checkable=True,
                                 tip="Clicks go through RefPad to the app below; Ctrl+Shift+X turns it off again")
        self.a_lock_board = A("Lock", "lock", self.toggle_board_lock, "Ctrl+L",
                              "Lock the board: dragging only moves the view, pictures stay put", checkable=True)
        self.a_lock_board.setChecked(bool(settings["board_locked"]))
        self._pins = []
        # Practice
        self.a_prev = A("Prev", "prev", self.state.prev_pose, ["Left", "A"], "Previous pose")
        self.a_play = A("Play", "play", self.timer.toggle, "Space", "Play or pause", accent=True)
        self.a_next = A("Next", "next", lambda: self.timer.advance(), ["Right", "D"], "Next pose")
        self.a_class = A("Class", "class", self.show_class_menu, tip="Timed class: short poses first, then longer ones")
        self.a_memory = A("Memory", "memory", self.toggle_memory, "M",
                          "Memory mode: each pose hides after its time, then you draw it from memory", checkable=True)
        self.a_memory.setChecked(self.timer.memory)
        self.a_history = A("Practice history", "chart", self.show_history)
        self.a_p_flip = A("Flip", "flip", self.toggle_practice_flip, "H", "Flip horizontally", checkable=True)
        self.a_p_bw = A("B&W", "bw", self.toggle_practice_bw, "G", "Black & white", checkable=True)
        self.a_interval = A("1 min", "timer", self.show_interval_menu, tip="Time per pose")
        self.a_p_add = A("Add", "add", lambda: self.show_practice_menu(), tip="Add poses", accent=True)
        self.a_restart = A("Restart pose", "reset", self.timer.restart, "Home")
        # PDF
        self.a_open = A("Open", "pdf", lambda: self.pick_pdf(PDF), tip="Open a PDF", accent=True)
        self.a_recent = A("Recent", "history", self.show_recent_menu, tip="Recent PDFs")
        self.a_page_prev = A("Prev", "page_up", lambda: self.pdf.prev_page(), tip="Previous page")
        self.a_page_next = A("Next", "page_down", lambda: self.pdf.next_page(), tip="Next page")
        self.a_to_board = A("To board", "image", lambda: self.page_to_board(self.pdf.current_page), tip="Add this page to the board")
        self.a_pdf_practise = A("Practise", "timer", lambda: self.practise_from(self.pdf.current_page), tip="Practise from this page")
        self.a_spread = A("Two pages", "spread", lambda: self.pdf.set_spread(not self.pdf.spread),
                          tip="Two pages side by side", checkable=True)
        self.a_page_list = A("Pages", "pages", self.toggle_page_list, tip="Page list", checkable=True)
        self.a_search = A("Search", "search", self.open_search, "Ctrl+F", "Find text in this PDF")
        self.a_find_next = A("Next match", "page_down", lambda: self._hit(+1), "F3")
        self.a_find_prev = A("Previous match", "page_up", lambda: self._hit(-1), "Shift+F3")
        self.a_snip = A("Snip", "snip", lambda: self.pdf.set_snipping(not self.pdf.snipping), "S",
                        "Snip: drag a box around part of a page to put it on the board", checkable=True)
        self.a_bookmark = A("Bookmark", "bookmark", self.toggle_bookmark, "Ctrl+D", "Bookmark this page", checkable=True)
        self._hits = []
        self._search_token = 0
        # Window
        self.a_mode = [A(t, "image", lambda m=m: self.state.set_mode(m), k) for t, m, k in
                       (("Board", BOARD, "Ctrl+1"), ("Practice", PRACTICE, "Ctrl+2"), ("PDF", PDF, "Ctrl+3"))]
        self.a_float = A("Float on top", "float", self.toggle_float, "Ctrl+T", "Small window that stays on top of other apps")
        self.a_pin = A("Keep window on top", "float", self.toggle_pin, "Ctrl+Shift+T", checkable=True)
        self.a_fullscreen = A("Full screen", "open_full", self.toggle_fullscreen, "F11")
        self.a_about = A("About RefPad and privacy", "info", self.show_about, "F1")
        self.a_settings = A("Settings", "settings", self.show_settings, "Ctrl+,")
        self.a_gallery = A("All boards", "grid", self.show_gallery, "Ctrl+B")
        self.a_hide_bar = A("Hide", "tools_hide", lambda: self.set_toolbar_hidden(True),
                            tip="Fold the tool bar into a small round button")
        self.a_chime = A("Chime when the pose changes", "timer", self.toggle_chime, checkable=True)
        self.a_chime.setChecked(bool(settings["chime"]))
        self.board_actions = [self.a_undo, self.a_redo, self.a_crop, self.a_note, self.a_picker, self.a_lock, self.a_export,
                              self.a_rename, self.a_lock_board, self.a_layout, self.a_turn, self.a_turn_left,
                              self.a_straighten, self.a_flip_v, self.a_save_pics, self.a_info,
                              self.a_draw, self.a_group, self.a_ungroup, self.a_snap,
                              self.a_image, self.a_flip, self.a_bw, self.a_rotate, self.a_rotate_left, self.a_copy,
                              self.a_delete, self.a_arrange, self.a_select_all, self.a_front, self.a_back]
        self.practice_actions = [self.a_class, self.a_memory, self.a_history,
                                 self.a_prev, self.a_play, self.a_next, self.a_p_flip, self.a_p_bw, self.a_interval,
                                 self.a_p_add, self.a_restart]
        self.pdf_actions = [self.a_open, self.a_recent, self.a_page_prev, self.a_page_next, self.a_to_board, self.a_pdf_practise,
                            self.a_spread, self.a_page_list, self.a_search, self.a_find_next, self.a_find_prev,
                            self.a_snip, self.a_bookmark]

    # ================================================================== layout

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.root_layout = root

        # Top bar (full window)
        self.top = QWidget(objectName="TopBar")
        self.top.setFixedHeight(60)
        tl = QHBoxLayout(self.top)
        tl.setContentsMargins(16, 0, 10, 0)
        tl.setSpacing(6)
        self.logo = logo = QLabel()
        logo.setPixmap(QPixmap(str(paths.resource("refpad/assets/icon-128.png"))).scaled(
            30, 30, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        self.title = QPushButton("Untitled board", objectName="BoardName")
        self.title.setCursor(Qt.CursorShape.PointingHandCursor)
        self.title.setToolTip("Boards: new, open, save, recent")
        self.segments = Segments(compact=False)
        self.hud = Hud(compact=False)
        self.btn_add = IconButton("add", "Add images or PDFs", 40, theme.ACCENT)
        self.btn_float = IconButton("float", "Float on top of other apps  (Ctrl+T)", 40)
        self.btn_menu = IconButton("more", "More", 40)
        self.btn_gallery = IconButton("grid", "All boards  (Ctrl+B)", 40)
        tl.addWidget(logo)
        tl.addWidget(self.btn_gallery)
        tl.addWidget(self.title)
        tl.addSpacing(14)
        tl.addWidget(self.segments)
        tl.addStretch(1)
        tl.addWidget(self.hud)
        tl.addStretch(1)
        tl.addWidget(self.btn_add)
        tl.addWidget(self.btn_float)
        tl.addWidget(self.btn_menu)
        root.addWidget(self.top)

        # Header of the floating window
        self.fheader = QWidget(objectName="FloatHeader")
        self.fheader.setFixedHeight(46)
        fl = QHBoxLayout(self.fheader)
        fl.setContentsMargins(4, 0, 4, 0)
        fl.setSpacing(2)
        self.grip = IconButton("drag", "Drag to move", 30, theme.MUTED)
        self.grip.setCursor(Qt.CursorShape.SizeAllCursor)
        self.segments_c = Segments(compact=True)
        self.btn_add_c = IconButton("add", "Add", 32, theme.ACCENT)
        self.btn_menu_c = IconButton("more", "More", 32)
        self.btn_opacity = IconButton("opacity", "See-through", 32)
        self.btn_full = IconButton("open_full", "Back to the full window  (Ctrl+T)", 32)
        self.btn_min = IconButton("minimize", "Minimise", 32)
        self.btn_close = IconButton("close", "Close RefPad", 32)
        self.btn_close.setObjectName("WindowClose")
        fl.addWidget(self.grip)
        fl.addWidget(self.segments_c)
        fl.addStretch(1)
        for b in (self.btn_add_c, self.btn_menu_c, self.btn_opacity, self.btn_full, self.btn_min, self.btn_close):
            fl.addWidget(b)
        self.fheader.hide()
        root.addWidget(self.fheader)

        # Content: the three views and what floats over them
        self.content = Content(self)
        self.stack = QStackedWidget(self.content)
        self.board = BoardView(self.state)
        self.practice = PracticeView(self.state, self.timer, self.engine)
        self.pdf = PdfView(self.state, self.engine)
        for v in (self.board, self.practice, self.pdf):
            self.stack.addWidget(v)
        self.empty = EmptyState(self.content)
        self.chip = StatusChip(self.content)
        self.page_list = PdfPagesPanel(self.engine, self.content)
        self.page_list.hide()
        self.search_bar = SearchBar(self.content)
        self.page_label = QLabel("", objectName="PageLabel")
        self.page_label_c = QLabel("", objectName="PageLabel")
        self.hud_c = Hud(compact=True)
        self.bars = {m: self._toolbar(False, m) for m in (BOARD, PRACTICE, PDF)}
        # The folded tool bar: click to unfold, right-click for every tool
        self.bubble = QToolButton(self.content, objectName="ToolsBubble")
        self.bubble.setIcon(theme.icon("tools_show", theme.ON_ACCENT))
        self.bubble.setIconSize(QSize(24, 24))
        self.bubble.setFixedSize(BUBBLE, BUBBLE)
        self.bubble.setCursor(Qt.CursorShape.PointingHandCursor)
        self.bubble.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.bubble.setToolTip("Show the tool bar  ·  right-click for all the tools")
        self.bubble.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.bubble.clicked.connect(lambda: self.set_toolbar_hidden(False))
        self.bubble.customContextMenuRequested.connect(lambda _p: self.show_tools_menu())
        self.bubble.hide()
        root.addWidget(self.content, 1)

        # Bottom row of the floating window
        self.dock = Dock(self)
        dl = QHBoxLayout(self.dock)
        dl.setContentsMargins(0, 0, 0, 0)
        dl.setSpacing(0)
        self.dock_bars = {m: self._toolbar(True, m) for m in (BOARD, PRACTICE, PDF)}
        for bar in self.dock_bars.values():
            dl.addWidget(bar, 1)
        grip = QSizeGrip(self.dock)
        grip.setFixedSize(18, 18)
        dl.addWidget(grip, 0, Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignRight)
        self.dock.hide()
        root.addWidget(self.dock)
        # The floating window shows a resize arrow on its thin edge. Without a pointer of their own, the parts
        # inside inherited that arrow and kept it (a pen crossing the edge left it on the whole window).
        for w in (self.top, self.fheader, self.content, self.dock):
            w.setCursor(Qt.CursorShape.ArrowCursor)

    def _toolbar(self, compact: bool, mode: str) -> AdaptiveToolbar:
        tb = AdaptiveToolbar(compact, floating=not compact, parent=None if compact else self.content)

        def T(action, rank=None, accent=False, danger=False):
            return tb.add(ToolButton(action, compact, accent, danger), rank)

        if not compact:   # handle: drag the bar to the left, the right or the bottom (click: the same choices)
            grip = IconButton("drag", "Drag to move the tool bar to the left, the right or the bottom", 30, theme.MUTED)
            grip.setCursor(Qt.CursorShape.SizeAllCursor)
            grip.installEventFilter(self)
            self._grips.append(grip)
            tb.add(grip)
        if mode == BOARD:
            T(self.a_image, accent=True)
            T(self.a_pdf, accent=True)
            tb.add_separator()
            T(self.a_undo, 11)
            T(self.a_redo, 1)
            tb.add_separator()
            T(self.a_flip, 10)
            T(self.a_bw, 8)
            T(self.a_rotate, 7)
            T(self.a_crop, 9)
            T(self.a_copy, 2)
            T(self.a_paste, 3)
            T(self.a_delete, 12, danger=True)
            tb.add_separator()
            T(self.a_note, 4)
            T(self.a_picker, 5)
            T(self.a_layout, 0)
            T(self.a_draw, 13)
            T(self.a_fit, 6)
            T(self.a_lock_board, 13)
        elif mode == PRACTICE:
            if compact:
                tb.add(self.hud_c)
            else:   # the timer moves here when the top bar has no room for it
                self.hud_t = Hud(compact=True)
                tb.add(self.hud_t)
                tb.set_off(self.hud_t, True)
            T(self.a_prev, None if compact else 5)   # last to go; the arrow keys always work
            T(self.a_play, accent=True)
            T(self.a_next, None if compact else 6)
            tb.add_separator()
            T(self.a_p_flip, 2)
            T(self.a_p_bw, 1)
            tb.add_separator()
            T(self.a_memory, 1)
            T(self.a_class, 4)
            T(self.a_interval, 5)
            T(self.a_p_add, 0, accent=True)
        else:
            T(self.a_open, 9, accent=True)
            T(self.a_recent, 5)
            tb.add_separator()
            T(self.a_page_prev)
            tb.add(self.page_label_c if compact else self.page_label)
            T(self.a_page_next)
            tb.add_separator()
            T(self.a_fit, 8)
            T(self.a_spread, 2)
            T(self.a_page_list, 4)
            T(self.a_search, 6)
            T(self.a_snip, 7)
            T(self.a_bookmark, 3)
            T(self.a_to_board, 1)
            T(self.a_pdf_practise, 0)
        if not compact:
            tb.add_separator()
            T(self.a_hide_bar)
        tb.finish()
        tb.hide()
        return tb

    def toolbar_side(self) -> str:
        side = settings["toolbar_side"]
        return side if side in SIDES else "bottom"

    def toolbar_folded(self) -> bool:
        """The full window's tool bar is folded into the round button (the floating window keeps its tools)."""
        return bool(settings["toolbar_hidden"]) and not self.float_mode

    def layout_overlays(self):
        w, h = self.content.width(), self.content.height()
        folded = self.toolbar_folded()
        bar = None if self.float_mode or folded else self.bars.get(self.state.mode)
        side = self.toolbar_side()
        pad_bottom = left = right = 0
        for m, b in self.bars.items():
            if b is not bar and not b.isHidden():
                b.hide()
        if bar is not None:
            bar.set_side(side)
            if bar.vertical:   # a column at the side; the board gets narrower instead of going under it
                bh = bar.fit(max(160, h + 8))
                bw = bar.sizeHint().width()
                y = (h - bh) // 2
                if side == "left":
                    bar.setGeometry(-4, y, bw, bh)
                    left = bw - 14
                else:
                    bar.setGeometry(w - bw + 4, y, bw, bh)
                    right = bw - 14
            else:
                bw = bar.fit(max(200, w - 16))
                bh = bar.sizeHint().height()
                bar.setGeometry((w - bw) // 2, h - bh + 2, bw, bh)
                pad_bottom = bh - 14
            bar.show()
            bar.raise_()
        self.stack.setGeometry(left, 0, w - left - right, h)
        self._area = (left, w - left - right)
        self.bubble.setVisible(folded)
        if folded:
            x = w - BUBBLE - 18 if side == "right" else 18
            self.bubble.move(x, h - BUBBLE - 18)
            self.bubble.raise_()
        self._pad_bottom = pad_bottom
        self.board.pad_bottom = pad_bottom
        self.practice.pad_bottom = pad_bottom
        show_list = self.state.mode == PDF and self.a_page_list.isChecked() and self.pdf.ready and w - left - right > 560
        self.page_list.setVisible(show_list)
        if show_list:
            self.page_list.setGeometry(left, 0, PdfPagesPanel.WIDTH, h - pad_bottom - 6)
            self.page_list.raise_()
        self.pdf.set_padding(0, pad_bottom, PdfPagesPanel.WIDTH if show_list else 0)
        if self.state.mode != PDF and not self.search_bar.isHidden():
            self.search_bar.hide()
        if not self.search_bar.isHidden():
            self.search_bar.adjustSize()
            sw = min(self.search_bar.sizeHint().width(), w - left - right - 24)
            self.search_bar.setGeometry(w - right - sw - 18, 12, sw, self.search_bar.sizeHint().height())
            self.search_bar.raise_()
        if not self.empty.isHidden():
            self.empty.place(w - left - right, h, 0, pad_bottom)
            self.empty.move(self.empty.x() + left, self.empty.y())
        self.chip.reposition()

    def chip_left(self, chip_w: int) -> int:
        left, area_w = getattr(self, "_area", (0, self.content.width()))
        return left + (area_w - chip_w) // 2

    def chip_bottom(self) -> int:
        return self.content.height() - getattr(self, "_pad_bottom", 0) - 14

    def fit_dock(self):
        bar = self.dock_bars.get(self.state.mode)
        if bar is not None and self.float_mode:
            bar.fit(max(120, self.dock.width() - 20))

    # ================================================================== header fitting

    def _fit_headers(self):
        """Drops the least important parts of the header when the window is narrow, so nothing overlaps,
        and keeps the window from getting narrower than the leanest header."""
        if getattr(self, "_fitting", False) or not hasattr(self, "fheader"):
            return
        self._fitting = True
        try:
            if self.float_mode:
                levels = (
                    lambda: None,
                    lambda: self.btn_opacity.hide(),
                    lambda: self.btn_min.hide(),
                    lambda: self.btn_full.hide(),
                    lambda: self.grip.hide(),
                )
                for b in (self.btn_opacity, self.btn_min, self.btn_full, self.grip):
                    b.show()
                row = self.fheader
            else:
                levels = (
                    lambda: None,
                    lambda: (setattr(self.segments, "show_counts", False), self.segments.refresh_counts()),
                    lambda: self.hud.set_short(True),
                    lambda: self.title.hide(),
                    lambda: self.segments.set_compact(True),
                    lambda: self.btn_float.hide(),
                    lambda: self.logo.hide(),
                    lambda: self.hud.hide(),
                )
                practice_hud = self.state.mode == PRACTICE
                self.hud.setVisible(practice_hud)
                self.segments.show_counts = True
                self.segments.refresh_counts()
                self.segments.set_compact(False)
                self.hud.set_short(False)
                for w in (self.title, self.btn_float, self.logo):
                    w.show()
                row = self.top
            lay = row.layout()
            avail = row.width()
            fitted = False
            for apply in levels:
                apply()
                lay.invalidate()
                need = lay.sizeHint().width()
                if need <= avail:
                    fitted = True
                    break
            if not self.float_mode:
                in_bar = self.state.mode == PRACTICE and self.hud.isHidden()
                if in_bar != (not getattr(self.hud_t, "_off", True)):
                    self.bars[PRACTICE].set_off(self.hud_t, not in_bar)
                    QTimer.singleShot(0, self.layout_overlays)
            # The leanest header decides how narrow the window may get.
            lean = need if not fitted else self._lean_width(levels, lay) if avail > 0 else need
            self.setMinimumWidth(max(300, lean + 2 * (EDGE if self.float_mode else 0)))
        finally:
            self._fitting = False

    def _lean_width(self, levels, lay):
        """Width of the header with every optional part dropped (measured without showing it)."""
        key = (self.float_mode, self.hud.isVisibleTo(self.top), len(self.state.items) > 0)
        cache = self.__dict__.setdefault("_lean_cache", {})
        if key not in cache:
            state = [(w, w.isVisibleTo(w.parentWidget())) for w in
                     (self.btn_opacity, self.btn_min, self.btn_full, self.grip, self.title, self.btn_float, self.logo,
                      self.hud)]
            pose_vis = self.hud.pose.isVisibleTo(self.hud)
            compact = self.segments._compact
            show_counts = self.segments.show_counts
            for apply in levels:
                apply()
            lay.invalidate()
            cache[key] = lay.sizeHint().width()
            for w, vis in state:
                w.setVisible(vis)
            self.hud.pose.setVisible(pose_vis)
            self.segments.set_compact(compact)
            self.segments.show_counts = show_counts
            self.segments.refresh_counts()
            lay.invalidate()
        return cache[key]

    # ================================================================== signals

    def _connect(self):
        st = self.state
        self.segments.modeClicked.connect(st.set_mode)
        self.segments_c.modeClicked.connect(st.set_mode)
        self.btn_add.clicked.connect(lambda: self.show_add_menu(self.btn_add))
        self.btn_add_c.clicked.connect(lambda: self.show_add_menu(self.btn_add_c))
        self.btn_float.clicked.connect(self.toggle_float)
        self.btn_full.clicked.connect(self.toggle_float)
        self.btn_menu.clicked.connect(lambda: self.show_main_menu(self.btn_menu))
        self.btn_gallery.clicked.connect(self.show_gallery)
        self.title.clicked.connect(lambda: self.show_boards_menu(self.title))
        self.state.boardFileChanged.connect(self._sync_title)
        self.state.task.connect(lambda text, stop: self.chip.show_message(text, True, stop, "STOP"))
        self.btn_menu_c.clicked.connect(lambda: self.show_main_menu(self.btn_menu_c))
        self.btn_opacity.clicked.connect(self.cycle_opacity)
        self.btn_min.clicked.connect(self.showMinimized)
        self.btn_close.clicked.connect(self.close)
        self.grip.pressed.connect(self._system_move)
        self.fheader.installEventFilter(self)
        self.top.installEventFilter(self)

        st.modeChanged.connect(self._apply_mode)
        st.boardChanged.connect(self._sync_board)
        st.practiceChanged.connect(self._sync_practice)
        st.poseChanged.connect(self._sync_practice)
        st.docsChanged.connect(self._sync_pdf)
        st.status.connect(lambda text, busy, undo: self.chip.show_message(text, busy, undo))
        self.board.selectionChanged.connect(self._sync_board)
        self.board.toolChanged.connect(self._sync_board)
        self.board.contextRequested.connect(self._board_context)
        self.practice.contextRequested.connect(lambda pos: self.show_practice_menu(at=pos.toPoint()))
        self.pdf.contextRequested.connect(lambda page, pos: self.show_pdf_menu(at=pos.toPoint(), page=page))
        self.pdf.pageChanged.connect(self._sync_pdf)
        self.pdf.snipped.connect(lambda page, frac: self.state.doc and self.importer.region_to_board(self.state.doc.path, page, frac))
        self.pdf.snipModeChanged.connect(lambda on: (self.a_snip.setChecked(on),
                                                     on and self.state.notify("Drag a box around part of a page · Esc to stop")))
        self.page_list.pageClicked.connect(lambda i: self.pdf.go_to_page(i))
        self.search_bar.searched.connect(self._search)
        self.search_bar.nextHit.connect(lambda: self._hit(+1))
        self.search_bar.prevHit.connect(lambda: self._hit(-1))
        self.search_bar.closed.connect(self.close_search)
        self.timer.tick.connect(self._sync_hud)
        self.timer.classChanged.connect(self._sync_practice)
        self.timer.phaseChanged.connect(self._sync_hud)
        self.timer.runningChanged.connect(lambda _r: self._sync_practice())

    def eventFilter(self, obj, e):
        if obj in self._grips:
            return self._grip_event(obj, e)
        if e.type() == QEvent.Type.Resize and obj in (self.top, self.fheader):
            self._fit_headers()
            return False
        if obj is self.fheader and e.type() == QEvent.Type.MouseButtonPress and e.button() == Qt.MouseButton.LeftButton:
            self._system_move()
            return True
        if obj is self.fheader and e.type() == QEvent.Type.MouseButtonDblClick:
            return True
        return super().eventFilter(obj, e)

    # ================================================================== tool bar position

    def _grip_event(self, grip, e) -> bool:
        """Dragging the tool bar's handle: it jumps to the left, the right or the bottom as you drag.
        A click without dragging shows the same choices as a menu."""
        t = e.type()
        if t == QEvent.Type.MouseButtonPress and e.button() == Qt.MouseButton.LeftButton:
            self._grip_drag = [e.globalPosition().toPoint(), False]
            return True
        if t == QEvent.Type.MouseMove and self._grip_drag is not None:
            g = e.globalPosition().toPoint()
            if not self._grip_drag[1] and (g - self._grip_drag[0]).manhattanLength() < 12:
                return True
            self._grip_drag[1] = True
            p = self.content.mapFromGlobal(g)
            w = max(1, self.content.width())
            side = "left" if p.x() < w * 0.3 else "right" if p.x() > w * 0.7 else "bottom"
            if side != self.toolbar_side():
                self.set_toolbar_side(side, quiet=True)
            return True
        if t == QEvent.Type.MouseButtonRelease and self._grip_drag is not None:
            moved = self._grip_drag[1]
            self._grip_drag = None
            if moved:
                self.state.notify(self._side_text(self.toolbar_side()))
            else:
                QTimer.singleShot(0, lambda: self.show_toolbar_menu(grip))
            return True
        return t in (QEvent.Type.MouseButtonDblClick, QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease)

    @staticmethod
    def _side_text(side: str) -> str:
        return {"left": "Tool bar on the left", "right": "Tool bar on the right"}.get(side, "Tool bar at the bottom")

    def set_toolbar_side(self, side: str, quiet: bool = False):
        side = side if side in SIDES else "bottom"
        settings["toolbar_side"] = side
        self.layout_overlays()
        if not quiet:
            self.state.notify(self._side_text(side))

    def set_toolbar_hidden(self, on: bool):
        on = bool(on)
        if on == bool(settings["toolbar_hidden"]):
            return
        settings["toolbar_hidden"] = on
        self.layout_overlays()
        if on and not self.float_mode:
            self.state.notify("Tool bar folded · click the round button to open it, right-click it for every tool")

    def show_toolbar_menu(self, anchor=None):
        m = menu(self)
        header(m, "Tool bar")
        current = self.toolbar_side()
        for key, label in (("bottom", "At the bottom"), ("left", "On the left side"), ("right", "On the right side")):
            a = item(m, label, "drag", lambda k=key: self.set_toolbar_side(k))
            a.setCheckable(True)
            a.setChecked(key == current)
        item(m, "Fold into a round button", "tools_hide", lambda: self.set_toolbar_hidden(True))
        if anchor is not None:
            size = m.sizeHint()
            if current == "left":
                at = anchor.mapToGlobal(QPoint(anchor.width() + 8, 0))
            elif current == "right":
                at = anchor.mapToGlobal(QPoint(-size.width() - 8, 0))
            else:
                at = anchor.mapToGlobal(QPoint(0, -size.height() - 8))
            m.exec(at)
        else:
            m.exec(self._menu_point())

    def show_tools_menu(self):
        """Right-click on the folded tool bar: every tool of this tab."""
        mode = self.state.mode
        bar = self.bars.get(mode)
        m = menu(self)
        header(m, {BOARD: "Board tools", PRACTICE: "Practice tools", PDF: "PDF tools"}.get(mode, "Tools"))
        for w, _ in bar._entries:
            act = w.defaultAction() if isinstance(w, QToolButton) else None
            if act is not None and act is not self.a_hide_bar:
                m.addAction(act)
        m.addSeparator()
        item(m, "Show the tool bar", "tools_show", lambda: self.set_toolbar_hidden(False))
        size = m.sizeHint()
        b = self.bubble
        x = b.width() - size.width() if self.toolbar_side() == "right" else 0
        m.exec(b.mapToGlobal(QPoint(x, -size.height() - 8)))

    def _quick_row(self, m, actions):
        """A row of icon buttons at the top of a right-click menu (used while the tool bar is folded)."""
        row = QWidget(objectName="MenuTools")
        lay = QHBoxLayout(row)
        lay.setContentsMargins(6, 2, 6, 4)
        lay.setSpacing(2)
        for act, danger in actions:
            b = ToolButton(act, compact=True, danger=danger)
            b.clicked.connect(m.close)
            lay.addWidget(b)
        lay.addStretch(1)
        wa = QWidgetAction(m)
        wa.setDefaultWidget(row)
        m.addAction(wa)

    # ================================================================== mode & state sync

    def _apply_mode(self, mode: str):
        self.segments.set_mode(mode)
        self.segments_c.set_mode(mode)
        view = {BOARD: self.board, PRACTICE: self.practice, PDF: self.pdf}[mode]
        self.stack.setCurrentWidget(view)
        for m, bar in self.dock_bars.items():
            bar.setVisible(m == mode)
        for a in self.board_actions:
            a.setEnabled(mode == BOARD)
        for a in self.practice_actions:
            a.setEnabled(mode == PRACTICE)
        for a in self.pdf_actions:
            a.setEnabled(mode == PDF)
        self.a_paste.setEnabled(mode in (BOARD, PRACTICE))
        self.a_fit.setText("Fit" if mode != PRACTICE else "Reset zoom")
        self.hud.setVisible(mode == PRACTICE and not self.float_mode)
        if mode != PRACTICE:
            self.timer.pause()
        self._sync_board()
        self._sync_practice()
        self._sync_pdf()
        self._fit_headers()
        self.layout_overlays()
        self.fit_dock()
        view.setFocus()

    def _sync_board(self):
        st = self.state
        self.segments.set_counts(len(st.items), len(st.practice))
        self._fit_headers()
        if st.mode != BOARD:
            self._sync_empty()
            return
        sel = self.board.selected
        pics = [i for i in sel if not i.is_note]
        for a in (self.a_copy, self.a_delete, self.a_front, self.a_back, self.a_lock):
            a.setEnabled(bool(sel))
        for a in (self.a_flip, self.a_bw, self.a_rotate, self.a_rotate_left):
            a.setEnabled(bool(pics))
        self.a_flip.setChecked(bool(pics) and pics[-1].flip)
        self.a_bw.setChecked(bool(pics) and pics[-1].gray)
        self.a_crop.setEnabled(self.board.cropping or (len(pics) == 1 and len(sel) == 1 and not pics[0].locked))
        self.a_crop.setChecked(self.board.cropping)
        self.a_picker.setChecked(self.board.picking)
        self.a_draw.setChecked(bool(self.board.draw_tool))
        self.a_lock.setChecked(bool(sel) and sel[-1].locked)
        self.a_undo.setEnabled(st.can_undo)
        self.a_redo.setEnabled(st.can_redo)
        self.a_export.setEnabled(bool(st.items))
        self.a_arrange.setEnabled(bool(st.items))
        self.a_select_all.setEnabled(bool(st.items))
        self._sync_empty()

    def _sync_practice(self):
        st = self.state
        self.segments.set_counts(len(st.items), len(st.practice))
        self._fit_headers()
        has = bool(st.practice)
        if st.mode == PRACTICE:
            for a in (self.a_prev, self.a_next, self.a_play, self.a_p_flip, self.a_p_bw, self.a_restart):
                a.setEnabled(has)
            self.a_prev.setEnabled(len(st.practice) > 1)
            self.a_next.setEnabled(len(st.practice) > 1)
        running = self.timer.running
        icon = "pause" if running else "play"
        if getattr(self.a_play, "icon_name", "") != icon:
            self.a_play.icon_name = icon
            self.a_play.setIcon(theme.icon(icon, theme.ACCENT))
            self.a_play.setText("Pause" if running else "Play")
        self.a_p_flip.setChecked(st.practice_flip)
        self.a_p_bw.setChecked(st.practice_gray)
        self.a_interval.setText(interval_label(self.timer.total_ms // 1000) if self.timer.plan else interval_label(st.interval))
        self.a_class.setText("Class ✓" if self.timer.plan else "Class")
        self.a_memory.setChecked(self.timer.memory)
        self._sync_hud()
        self._sync_empty()

    def _sync_hud(self):
        st = self.state
        n = len(st.practice)
        tm = self.timer
        t = clock(tm.remaining_ms) if n else "–:––"
        if tm.hidden:
            long_, short = "Draw from memory", "draw"
        elif tm.plan:
            long_, short = f"Class {tm.plan_pos + 1}/{len(tm.plan)}", f"{tm.plan_pos + 1}/{len(tm.plan)}"
        else:
            long_, short = (f"Pose {st.practice_index + 1} of {n}" if n else "No poses"), (f"{st.practice_index + 1}/{n}" if n else "")
        self.hud.set(t, long_)
        self.hud_c.set(t, short)
        self.hud_t.set(t, short)

    def _sync_pdf(self):
        st = self.state
        self._sync_title()
        text = f"{self.pdf.current_page + 1} / {self.pdf.page_count}" if self.pdf.ready else ""
        for lab in (self.page_label, self.page_label_c):
            if lab.text() != text:
                lab.setText(text)
        doc = st.doc
        if st.mode == PDF:
            ready = self.pdf.ready
            for a in (self.a_page_prev, self.a_page_next, self.a_to_board, self.a_pdf_practise, self.a_spread,
                      self.a_page_list, self.a_search, self.a_snip, self.a_bookmark):
                a.setEnabled(ready)
            self.a_recent.setEnabled(bool(st.docs))
            self.a_spread.setChecked(self.pdf.spread)
            self.a_bookmark.setChecked(bool(doc) and self.pdf.current_page in doc.bookmarks)
            self.a_snip.setChecked(self.pdf.snipping)
            if ready and not self.page_list.isHidden():
                self.page_list.set_doc(doc.path, self.pdf.page_count, doc.bookmarks)
                self.page_list.set_current(self.pdf.current_page)
        self._sync_empty()

    def _sync_empty(self):
        st = self.state
        mode = st.mode
        show = (mode == BOARD and not st.items) or (mode == PRACTICE and not st.practice) or (mode == PDF and st.doc is None)
        if not show:
            # isHidden, not isVisible: before the window is first shown nothing counts as visible,
            # so the card would stay un-hidden and appear blank over a full board.
            if not self.empty.isHidden():
                self.empty.hide()
            return
        compact = self.float_mode
        if mode == BOARD:
            self.empty.set_content(
                "image", "Your board is empty",
                "Add pictures or a PDF art book, then keep the board floating on top of your drawing app.",
                ("Add images", lambda: self.pick_images(BOARD)), ("Open PDF", lambda: self.pick_pdf(None)),
                None if compact else ("Import folder", lambda: self.pick_folder(BOARD)),
                ("Open a saved board", self.files.open_dialog),
                "" if compact else "Drop pictures, PDFs or folders anywhere · Ctrl+V to paste · Scroll to zoom · Double-click to fit")
        elif mode == PRACTICE:
            link = ("Use board images", lambda: self.importer.board_to_practice(st.items)) if st.items else ("Back to the board", lambda: st.set_mode(BOARD))
            self.empty.set_content(
                "timer", "Nothing to practise yet",
                "Open a PDF art book, a folder or some pictures. Each pose stays up for the time you choose, then moves on by itself.",
                ("Open a PDF art book", lambda: self.pick_pdf(PRACTICE)), ("Add images", lambda: self.pick_images(PRACTICE)),
                None if compact else ("Use a folder", lambda: self.pick_folder(PRACTICE)), link,
                "" if compact else "Space to pause · ← → to change pose · Scroll to zoom into a pose")
        else:
            self.empty.set_content(
                "pdf", "Read a PDF",
                "Open art books, tutorials and comics. Pages load as you scroll, so even very large books stay light and smooth.",
                ("Open a PDF", lambda: self.pick_pdf(PDF)), ("Back to board", lambda: st.set_mode(BOARD)), None,
                ("Practise with a PDF instead", lambda: self.pick_pdf(PRACTICE)),
                "" if compact else "Ctrl + scroll to zoom · Double-click to switch between fit width and whole page")
        self.empty.body.setVisible(not compact or self.content.height() > 420)
        self.empty.show()
        self.empty.raise_()
        self.chip.raise_()
        self.layout_overlays()

    # ================================================================== board actions

    def _edit_selected(self, fn):
        sel = self.board.selected
        if sel:
            for it in sel:
                fn(it)
            self.state.edited()

    def flip_selected(self):
        sel = self.board.selected
        if sel:
            value = not sel[-1].flip
            self._edit_selected(lambda it: setattr(it, "flip", value))

    def bw_selected(self):
        sel = self.board.selected
        if sel:
            value = not sel[-1].gray
            self._edit_selected(lambda it: setattr(it, "gray", value))

    def rotate_selected(self, direction: int):
        # When an image is flipped, turning it clockwise on screen means turning the picture the other way.
        self._edit_selected(lambda it: setattr(it, "rot", (it.rot + (-direction if it.flip else direction)) % 4))

    def copy_selected(self):
        if not self.importer.copy_items(self.board.selected):
            self.state.notify("Click an image first")

    def paste(self):
        if not self.importer.paste(self.state.mode == PRACTICE, self.ask_pdf_destination):
            self.state.notify("Nothing to paste – copy a picture first")

    def delete_selected(self):
        self.state.remove_items(list(self.board.selected))

    def arrange(self):
        self.state.auto_arrange()
        self.board.fit_all()

    # ------------------------------------------------------------------ layout, turning, pictures

    def _layout_targets(self):
        """The selected items (two or more), otherwise the whole board."""
        sel = self.board.selected
        return list(sel) if len(sel) >= 2 else list(self.state.items)

    def _layout_menus(self, m):
        def sub(title, icon_name):
            s = menu(m)
            s.setTitle(title)
            s.setIcon(theme.icon(icon_name, theme.TEXT_2))
            m.addMenu(s)
            return s
        has = bool(self.state.items)
        a = sub("Arrange", "arrange")
        a.setEnabled(has)
        for label, how in (("In rows", "rows"), ("Tightly packed", "packed"), ("By file name", "name"), ("Randomly", "random")):
            item(a, label, "arrange", lambda h=how: self.do_layout("arrange", h))
        s = sub("Make the same size", "fit")
        s.setEnabled(has)
        for label, how in (("Same height", "height"), ("Same width", "width"), ("Same size", "size")):
            item(s, label, "fit", lambda h=how: self.do_layout("same", h))
        al = sub("Align", "arrange")
        al.setEnabled(len(self._layout_targets()) >= 2)
        for label, how in (("Left edges", "left"), ("Right edges", "right"), ("Top edges", "top"), ("Bottom edges", "bottom"),
                           ("In one column (centres)", "hcenter"), ("In one row (centres)", "vcenter")):
            item(al, label, "arrange", lambda h=how: self.do_layout("align", h))
        al.addSeparator()
        item(al, "Spread evenly across", "arrange", lambda: self.do_layout("spread", "x"))
        item(al, "Spread evenly down", "arrange", lambda: self.do_layout("spread", "y"))
        m.addAction(self.a_snap)
        sel = self.board.selected
        if len(sel) >= 2:
            item(m, "Group", "group", self.group_selected, shortcut="Ctrl+G")
        if any(i.group for i in sel):
            item(m, "Ungroup", "group", self.ungroup_selected, shortcut="Ctrl+Shift+G")

    def show_layout_menu(self):
        m = menu(self)
        header(m, "Selected pictures" if len(self.board.selected) >= 2 else "Whole board")
        self._layout_menus(m)
        self._popup(m, self.a_layout)

    def do_layout(self, kind: str, how: str):
        from refpad.core import layout
        items = self._layout_targets()
        if not items:
            return
        if kind == "arrange":
            layout.arrange(items, layout.row_width_for(items, self.state.screen_aspect), how)
        elif kind == "same":
            layout.same_size(items, how)
        elif kind == "align":
            layout.align(items, how)
        else:
            layout.distribute(items, how)
        self.state.edited()
        if kind == "arrange" and len(items) == len(self.state.items):
            self.board.fit_all()

    # ------------------------------------------------------------------ drawing, groups, snapping

    INK_COLOURS = (("Yellow", "#FACC15"), ("Red", "#EF4444"), ("Blue", "#3B82F6"), ("Green", "#22C55E"),
                   ("White", "#F4F4F5"), ("Black", "#111111"))
    INK_WIDTHS = (("Thin", 2.5), ("Medium", 5.0), ("Thick", 10.0))

    @staticmethod
    def _swatch(color: str) -> QIcon:
        pm = QPixmap(16, 16)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(QColor(color))
        p.setPen(QPen(QColor("#71717A"), 1))
        p.drawEllipse(1, 1, 14, 14)
        p.end()
        return QIcon(pm)

    def show_draw_menu(self):
        """The Draw button: pick a tool (it starts drawing), a colour and a thickness; Esc stops."""
        drawing = bool(self.board.draw_tool)
        self.a_draw.setChecked(drawing)
        m = menu(self)
        header(m, "Draw on the board")
        for label, kind in (("Pen", "pen"), ("Straight line", "line"), ("Arrow", "arrow"), ("Box", "rect"), ("Ellipse", "ellipse")):
            a = item(m, label, "draw", lambda k=kind: self._start_ink(kind=k))
            a.setCheckable(True)
            a.setChecked(drawing and self._ink["kind"] == kind)
        header(m, "Colour")
        for label, c in self.INK_COLOURS:
            a = item(m, label, "draw", lambda c=c: self._start_ink(color=c))
            a.setIcon(self._swatch(c))
            a.setCheckable(True)
            a.setChecked(self._ink["color"] == c)
        header(m, "Thickness")
        for label, w in self.INK_WIDTHS:
            a = item(m, label, "draw", lambda w=w: self._start_ink(width=w))
            a.setCheckable(True)
            a.setChecked(self._ink["width"] == w)
        if drawing:
            m.addSeparator()
            item(m, "Stop drawing", "close", lambda: self.board.set_draw_tool(None), shortcut="Esc")
        self._popup(m, self.a_draw)

    def _start_ink(self, **change):
        self._ink.update(change)
        self.state.set_mode(BOARD)
        self.board.set_draw_tool(dict(self._ink))
        if "kind" in change:
            self.state.notify("Drawing: drag on the board · Esc or the Draw button to stop")

    def _ink_menus(self, m, it):
        def recolour(c):
            it.ink = dict(it.ink, color=c)
            self.state.edited()

        def rewidth(w):
            it.ink = dict(it.ink, width=w / max(0.05, it.scale))
            self.state.edited()
        for label, c in self.INK_COLOURS:
            a = item(m, label, "draw", lambda c=c: recolour(c))
            a.setIcon(self._swatch(c))
        s = menu(m)
        s.setTitle("Thickness")
        s.setIcon(theme.icon("draw", theme.TEXT_2))
        for label, w in self.INK_WIDTHS:
            item(s, label, "draw", lambda w=w: rewidth(w))
        m.addMenu(s)

    def _gif_menus(self, m, it):
        """Play / pause, step a frame and speed for an animated GIF."""
        pl = self.board.gif_player(it)
        if pl is None or not pl.animated:
            return
        header(m, f"Animation · frame {pl.index + 1} of {len(pl.frames)}")
        self._quick_row_items(m, (("Play" if pl.paused else "Pause", "play" if pl.paused else "pause", pl.toggle),
                                  ("Back a frame", "prev", lambda: pl.step(-1)),
                                  ("Next frame", "next", lambda: pl.step(1))))
        s = menu(m)
        s.setTitle(f"Speed ({pl.speed:g}×)")
        s.setIcon(theme.icon("timer", theme.TEXT_2))
        for v in (0.25, 0.5, 1.0, 1.5, 2.0):
            a = item(s, f"{v:g}×", "timer", lambda v=v: pl.set_speed(v))
            a.setCheckable(True)
            a.setChecked(abs(pl.speed - v) < 1e-6)
        m.addMenu(s)
        header(m, "Image")

    def _quick_row_items(self, m, entries):
        for label, icon, fn in entries:
            item(m, label, icon, fn)

    def _note_menus(self, m, it):
        from refpad.core import notes
        from refpad.core.store import size_note

        def recolour(name):
            it.ncolor = name
            size_note(it)
            self.state.edited()
        s = menu(m)
        s.setTitle("Note colour")
        s.setIcon(theme.icon("palette", theme.TEXT_2))
        for name, (card, _, _, _, label) in notes.COLOURS.items():
            a = item(s, label, "palette", lambda n=name: recolour(n))
            a.setIcon(self._swatch(card))
            a.setCheckable(True)
            a.setChecked(it.ncolor == name)
        m.addMenu(s)
        for url in notes.links(it.note)[:5]:
            short = url.split("//", 1)[-1]
            item(m, "Open " + (short[:40] + "…" if len(short) > 41 else short), "open_full",
                 lambda u=url: self._open_url(u))

    @staticmethod
    def _open_url(url: str):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl(url))

    def group_selected(self):
        sel = self.board.selected
        if len(sel) < 2:
            return self.state.notify("Select two or more things first (Ctrl + drag a box)")
        gid = os.urandom(4).hex()
        for it in sel:
            it.group = gid
        self.state.edited()
        self.state.notify(f"Grouped {len(sel)} · they move together · Ctrl+Shift+G to ungroup")

    def ungroup_selected(self):
        sel = [i for i in self.board.with_groups(self.board.selected) if i.group]
        for it in sel:
            it.group = ""
        if sel:
            self.state.edited()
            self.state.notify("Ungrouped")

    def toggle_snap(self):
        on = self.a_snap.isChecked()
        settings["snap_grid"] = on
        self.board.snap = on
        self.board.update()
        self.state.notify("Snap to grid on: moved pictures line up on the grid" if on else "Snap to grid off")

    def _turnable(self):
        pics = [i for i in self.board.selected if not i.is_note and not i.locked]
        if not pics:
            self.state.notify("Click a picture first")
        return pics

    def turn_selected(self, degrees: float):
        from refpad.core.store import normalize_angle
        for it in self._turnable():
            it.angle = normalize_angle(it.angle + degrees)
        self.state.edited(merge="turn")

    def straighten_selected(self):
        for it in self._turnable():
            it.angle = 0.0
        self.state.edited()

    def flip_v_selected(self):
        """Upside down = mirrored left-right and turned half way round."""
        for it in self._turnable():
            it.flip = not it.flip
            it.rot = (it.rot + 2) % 4
        self.state.edited()

    def save_pictures(self):
        """The selected pictures (or all of them) as files in a folder, at the size RefPad keeps them."""
        pics = [i for i in (self.board.selected or self.state.items) if not i.is_note]
        if not pics:
            return self.state.notify("No pictures to save")
        folder = QFileDialog.getExistingDirectory(self, "Save pictures to a folder", str(Path.home() / "Pictures"))
        if not folder:
            return
        import shutil
        saved = 0
        for n, it in enumerate(pics, start=1):
            src = paths.IMG / it.image
            if not src.exists():
                continue
            stem = Path(it.src).stem if it.src else f"{self.state.board_name} {n}"
            target = Path(folder) / f"{stem}{src.suffix}"
            k = 2
            while target.exists():
                target = Path(folder) / f"{stem} ({k}){src.suffix}"
                k += 1
            try:
                shutil.copyfile(src, target)
                saved += 1
            except OSError:
                pass
        self.state.notify(f"Saved {saved} picture{'s' if saved != 1 else ''} to {folder}")

    def picture_info(self):
        pics = [i for i in self.board.selected if not i.is_note]
        if len(pics) != 1:
            return self.state.notify("Click one picture first")
        from refpad.ui.dialogs import PictureInfoDialog
        PictureInfoDialog(self, pics[0]).exec()

    # ------------------------------------------------------------------ click-through

    def toggle_click_through(self):
        """Clicks and the pen go through the floating window to the app below (Ctrl+Shift+X anywhere turns it off)."""
        on = self.a_click_through.isChecked()
        if on and not self.float_mode:
            self.set_float(True)
        geo = self.geometry()
        self.setWindowFlag(Qt.WindowType.WindowTransparentForInput, on)
        self.setGeometry(geo)
        self.show()
        from refpad.ui import hotkey
        if on:
            ok = hotkey.register(self.click_through_off)
            self.state.notify("Click-through on: clicks go to the app below · " +
                              ("press Ctrl+Shift+X to turn it off" if ok else "click RefPad on the taskbar to turn it off"))
            self._ct_since = time.monotonic()
        else:
            hotkey.unregister()
            self.state.notify("Click-through off")

    def click_through_off(self):
        if self.a_click_through.isChecked():
            self.a_click_through.setChecked(False)
            self.toggle_click_through()

    def fit(self):
        mode = self.state.mode
        if mode == BOARD:
            self.board.fit_all()
        elif mode == PRACTICE:
            self.practice.reset_zoom()
        else:
            self.pdf.toggle_fit()

    def zoom(self, factor: float):
        mode = self.state.mode
        if mode == BOARD:
            self.board.zoom_step(factor)
        elif mode == PDF:
            self.pdf.zoom_by(factor)
        else:
            self.practice.zoom_by(factor)

    def keyPressEvent(self, e):
        """Zoom keys that no shortcut caught (the views pass keys they don't use up to here)."""
        vk = e.nativeVirtualKey()
        if vk in VK_ZOOM_IN or e.key() in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
            self.zoom(1.25)
        elif vk in VK_ZOOM_OUT or e.key() in (Qt.Key.Key_Minus, Qt.Key.Key_Underscore):
            self.zoom(0.8)
        else:
            super().keyPressEvent(e)

    # ================================================================== practice actions

    def toggle_practice_flip(self):
        self.state.practice_flip = not self.state.practice_flip
        self.state.schedule_save()
        self.practice.refresh()
        self._sync_practice()

    def toggle_practice_bw(self):
        self.state.practice_gray = not self.state.practice_gray
        self.state.schedule_save()
        self.practice.refresh()
        self._sync_practice()

    def toggle_chime(self):
        settings["chime"] = self.a_chime.isChecked()

    def practise_from(self, page: int):
        doc = self.state.doc
        if doc is not None:
            self.importer.pdf_to_practice(doc.path, page)

    def page_to_board(self, page: int):
        doc = self.state.doc
        if doc is not None:
            self.importer.page_to_board(doc.path, page)

    # ================================================================== pickers & dropping

    def pick_images(self, target: str):
        files, _ = QFileDialog.getOpenFileNames(self, "Add pictures to the " + ("practice list" if target == PRACTICE else "board"),
                                                "", IMAGE_FILTER)
        if files:
            (self.importer.images_to_practice if target == PRACTICE else self.importer.images_to_board)(files)

    def pick_folder(self, target: str):
        folder = QFileDialog.getExistingDirectory(self, "Choose a folder of pictures")
        if folder:
            (self.importer.folder_to_practice if target == PRACTICE else self.importer.folder_to_board)(folder)

    def pick_pdf(self, target):
        path, _ = QFileDialog.getOpenFileName(self, "Open a PDF", "", PDF_FILTER)
        if path:
            self.open_pdf(path, target)

    def open_pdf(self, path: str, target, at: QPoint = None):
        if target == PDF:
            self.importer.pdf_to_reader(path)
        elif target == PRACTICE:
            self.importer.pdf_to_practice(path)
        elif target == BOARD:
            self.choose_pdf_pages(path)
        else:
            self.ask_pdf_destination(path, at)

    def ask_pdf_destination(self, path: str, at: QPoint = None):
        m = menu(self)
        header(m, f"Open “{Path(path).stem}” in")
        item(m, "PDF reader", "pdf", lambda: self.importer.pdf_to_reader(path))
        item(m, "Practice (every page)", "timer", lambda: self.importer.pdf_to_practice(path))
        item(m, "Board (the pictures of its pages)", "image", lambda: self.choose_pdf_pages(path))
        m.exec(at or self._menu_point())

    def open_paths(self, paths_, at: QPoint = None):
        board_files = [p for p in paths_ if boards.is_board_file(p) and os.path.isfile(p)]
        if board_files:
            self.files.open(board_files[0])
            paths_ = [p for p in paths_ if p not in board_files]
            if not paths_:
                return
        imgs, pdfs, folders = split_paths(paths_)
        to_practice = self.state.mode == PRACTICE
        if imgs:
            (self.importer.images_to_practice if to_practice else self.importer.images_to_board)(imgs)
        for f in folders:
            (self.importer.folder_to_practice if to_practice else self.importer.folder_to_board)(f)
        if len(pdfs) == 1:
            target = {PDF: PDF, PRACTICE: PRACTICE}.get(self.state.mode)
            self.open_pdf(pdfs[0], target, at)
        else:
            for p in pdfs:
                (self.importer.pdf_to_practice if to_practice else self.importer.pdf_to_reader)(p)
        if not (imgs or pdfs or folders):
            self.state.notify("RefPad opens pictures, PDFs and folders")

    def dragEnterEvent(self, e):
        md = e.mimeData()
        if e.source() is not None:   # RefPad's own drag-out coming back: nothing to add
            return
        if md.hasUrls() or md.hasImage():
            e.acceptProposedAction()

    def dropEvent(self, e):
        if e.source() is not None:
            return
        md = e.mimeData()
        local = [u.toLocalFile() for u in md.urls() if u.isLocalFile()] if md.hasUrls() else []
        if local:
            at = self.mapToGlobal(e.position().toPoint())   # read now: the drop event is gone after this method
            QTimer.singleShot(0, lambda: self.open_paths(local, at))
        elif md.hasImage():
            img = QImage(md.imageData())
            if self.state.mode == PRACTICE:
                self.importer.qimages_to_practice([img])
            else:
                self.importer.qimages_to_board([img])
        elif md.hasUrls():   # a picture dragged from a web page
            web = [u.toString() for u in md.urls() if u.scheme() in ("http", "https")]
            self.importer.download_images(web, self.state.mode == PRACTICE)
        e.acceptProposedAction()

    # ================================================================== boards & PDF pages

    def open_any(self):
        """Ctrl+O: a board on the Board tab, a PDF on the other tabs."""
        mode = self.state.mode
        if mode == BOARD:
            self.files.open_dialog()
        else:
            self.pick_pdf(mode)

    def show_boards_menu(self, anchor):
        m = menu(self)
        self.files.fill_menu(m)
        m.exec(anchor.mapToGlobal(QPoint(0, anchor.height() + 4)))

    def _sync_title(self):
        st = self.state
        unsaved = st.board_dirty and st.has_content
        name = st.board_name + ("  •" if unsaved else "")
        if self.title.text() != name:
            self.title.setText(name)
            self.title.setToolTip(("Not saved yet. " if unsaved else "") + "Boards: new, open, save, recent")
        doc = st.doc
        if st.mode == PDF and doc is not None:
            title = f"{doc.title} – RefPad"
        else:
            title = f"{st.board_name}{' •' if unsaved else ''} – RefPad"
        if self.windowTitle() != title:
            self.setWindowTitle(title)
        self._fit_headers()

    def choose_pdf_pages(self, path: str, preselect=None):
        """A short PDF goes straight onto the board, every page. For a longer one (or when you asked to choose)
        you pick the pages: all, page numbers, or by clicking."""
        def go(info):
            self.chip.fade_out()
            if preselect is None and 0 < info.count <= BOARD_DIRECT_PAGES:
                self.state.set_mode(BOARD)
                self.importer.pdf_pages_to_board(path, range(info.count))
                return
            dlg = PdfPagesDialog(self, path, info.count, self.engine, preselect)
            if dlg.exec() == QDialog.DialogCode.Accepted and dlg.pages:
                self.state.set_mode(BOARD)
                self.importer.pdf_pages_to_board(path, dlg.pages)
        self.importer.with_info(path, go)

    # ================================================================== board tools

    def toggle_crop(self):
        if self.board.cropping:
            self.board.finish_crop()
        elif not self.board.start_crop():
            self.state.notify("Click one picture first, then Crop")
        self._sync_board()

    def toggle_board_lock(self):
        on = self.a_lock_board.isChecked()
        settings["board_locked"] = on
        self.board.set_board_locked(on)
        self._sync_board()
        self.state.notify("Board locked: drag to move, scroll to zoom · click Lock again to unlock" if on
                          else "Board unlocked")

    def toggle_picker(self):
        self.board.set_picking(not self.board.picking)
        if self.board.picking:
            self.state.notify("Click a picture to copy its colour · Esc to stop")

    def toggle_lock(self):
        sel = self.board.selected
        if sel:
            value = not sel[-1].locked
            self._edit_selected(lambda it: setattr(it, "locked", value))
            self.state.notify(("Locked" if value else "Unlocked") + (" – drag moves the board" if value else ""))

    def add_note(self):
        from refpad.core.store import note_item
        self.state.set_mode(BOARD)
        b = self.board.to_board(QPointF(self.board.width() / 2, self.board.height() / 2))
        note = note_item("", b.x(), b.y())
        note.scale = max(0.4, min(3.0, 1 / max(0.05, self.board.zoom) * 0.6))
        self.state.add_items([note], place=False)
        self.board.set_selected([note])
        self.board.edit_note(note, new=True)

    def set_background(self, key: str):
        settings["board_bg"] = key
        self.board.update()
        self.practice.update()

    def pin_items(self, items):
        from refpad.core.importer import item_image
        for it in items[:6]:
            img = item_image(it)
            if img is None:
                continue
            w = PinWindow(img)
            w.destroyed.connect(lambda _=None, w=w: self._pins.remove(w) if w in self._pins else None)
            self._pins.append(w)
            off = 30 * (len(self._pins) - 1)
            g = self.geometry()
            w.move(g.right() - w.width() - 60 - off, g.top() + 90 + off)
            w.show()
        self.state.notify("Pinned on top · drag to move, scroll to resize, right-click for options")

    def export_board(self):
        import dataclasses
        from refpad.ui.board_export import render_board
        st = self.state
        items = self.board.selected or st.items
        if not items:
            return
        folder = Path.home() / "Pictures"
        path, _ = QFileDialog.getSaveFileName(self, "Export board as picture", str(folder / f"{st.board_name}.png"),
                                              "PNG picture (*.png)")
        if not path:
            return
        snap = [dataclasses.replace(i) for i in items]
        bg = theme.board_colors()[0]
        st.busy("Exporting the board…")

        def work():
            img = render_board(snap, bg)
            if not img.save(path, "PNG"):
                raise OSError("Couldn't write the picture")
            return img.size()

        def done(res):
            if isinstance(res, Exception):
                st.notify(f"Export failed: {res}")
            else:
                st.notify(f"Exported {Path(path).name} · {res.width()} × {res.height()} px")

        images.run_async(work, done)

    # ================================================================== PDF tools

    def toggle_page_list(self):
        on = not self.page_list.isVisible() if self.sender() is not self.a_page_list else self.a_page_list.isChecked()
        self.a_page_list.setChecked(on)
        doc = self.state.doc
        if on and doc is not None and self.pdf.ready:
            self.page_list.set_doc(doc.path, self.pdf.page_count, doc.bookmarks)
            self.page_list.set_current(self.pdf.current_page)
        self.layout_overlays()

    def toggle_bookmark(self, page: int = None):
        if self.state.doc is None:
            return
        on = self.pdf.toggle_bookmark(page)
        p = (self.pdf.current_page if page is None else page) + 1
        self.state.notify(f"Bookmarked page {p}" if on else f"Removed the bookmark on page {p}")
        if not self.page_list.isHidden():
            self.page_list.set_marks(self.state.doc.bookmarks)

    def open_search(self):
        if self.state.doc is None or not self.pdf.ready:
            return
        self.search_bar.open()
        self.layout_overlays()

    def close_search(self):
        self._search_token += 1
        self._hits = []
        self.pdf.set_hits([])
        self.search_bar.hide()
        self.pdf.setFocus()

    def _search(self, text: str):
        from refpad.core import pdf as pdfmod
        self._search_token += 1
        token = self._search_token
        self._hits = []
        self.pdf.set_hits([])
        doc = self.state.doc
        if not text or doc is None:
            self.search_bar.set_count("")
            return
        self.search_bar.set_count("Searching…")

        def on_hits(batch):
            if token != self._search_token:
                return
            first = not self._hits
            self._hits.extend(batch)
            self.pdf.set_hits(self._hits, self.pdf.hit_index)
            if first:
                self._hit(+1)
            self.search_bar.set_count(f"{self.pdf.hit_index + 1} of {len(self._hits)}…")

        def done(found):
            if token != self._search_token:
                return
            n = len(self._hits)
            self.search_bar.set_count(f"{self.pdf.hit_index + 1} of {n}" if n else "No matches")

        pdfmod.search(doc.path, text, on_hits, lambda: token != self._search_token, done)

    def _hit(self, step: int):
        if not self._hits:
            return
        i = self.pdf.hit_index + step if self.pdf.hit_index >= 0 else 0
        self.pdf.show_hit(i)
        self.search_bar.set_count(f"{self.pdf.hit_index + 1} of {len(self._hits)}")

    # ================================================================== menus

    def _menu_point(self) -> QPoint:
        p = self.mapFromGlobal(QPoint(*self._cursor()))
        if self.rect().contains(p):
            return QPoint(*self._cursor())
        return self.mapToGlobal(self.rect().center())

    @staticmethod
    def _cursor():
        from PySide6.QtGui import QCursor
        c = QCursor.pos()
        return c.x(), c.y()

    def _popup(self, m, anchor_action: QAction = None, anchor_widget: QWidget = None, at: QPoint = None):
        """Shows a menu at `at`, above the visible button of `anchor_action`, or below `anchor_widget`."""
        if at is None and anchor_action is not None:
            btns = [w for w in anchor_action.associatedObjects() if isinstance(w, QToolButton) and w.isVisible()]
            if btns:
                b = btns[0]
                size = m.sizeHint()
                at = b.mapToGlobal(QPoint((b.width() - size.width()) // 2, -size.height() - 8))
        if at is None and anchor_widget is not None:
            size = m.sizeHint()
            at = anchor_widget.mapToGlobal(QPoint(anchor_widget.width() - size.width(), anchor_widget.height() + 4))
        m.exec(at or self._menu_point())

    def show_add_menu(self, anchor):
        st = self.state
        m = menu(self)
        header(m, "Add to board")
        item(m, "Images", "image", lambda: self.pick_images(BOARD))
        item(m, "PDF pages", "pdf", lambda: self.pick_pdf(BOARD))
        item(m, "Folder of images", "folder", lambda: self.pick_folder(BOARD))
        header(m, "Add to practice")
        item(m, "PDF art book (every page)", "pdf", lambda: self.pick_pdf(PRACTICE))
        item(m, "Images", "image", lambda: self.pick_images(PRACTICE))
        item(m, "Folder of images", "folder", lambda: self.pick_folder(PRACTICE))
        item(m, "Use board images", "arrange", lambda: self.importer.board_to_practice(st.items), enabled=bool(st.items))
        header(m, "Read")
        item(m, "Open a PDF to read", "pdf", lambda: self.pick_pdf(PDF))
        self._popup(m, anchor_widget=anchor)

    def tools_shown(self) -> bool:
        """True while the tool bar (or the floating window's tool row) is on screen, so menus can leave out
        what it already has."""
        return self.float_mode or not self.toolbar_folded()

    def _settings_item(self, m):
        rel = self.update_rel
        if rel is not None and not paths.is_store_app():
            a = item(m, f"Settings  ·  RefPad {rel.version_text} is ready", "settings", self.show_settings,
                     shortcut="Ctrl+,")
            a.setIcon(theme.icon("settings", theme.ACCENT))
            f = a.font()
            f.setBold(True)
            a.setFont(f)
        else:
            item(m, "Settings", "settings", self.show_settings, shortcut="Ctrl+,")

    def show_main_menu(self, anchor):
        st = self.state
        m = menu(self)
        if st.mode == BOARD:
            # The board name (top left) has every board command; here only the everyday ones, unless it's hidden.
            self.files.fill_menu(m, short=self.title.isVisible())
            self._fill_board_menu(m, short=self.tools_shown())
        elif st.mode == PRACTICE:
            self._fill_practice_menu(m, short=self.tools_shown())
        else:
            self._fill_pdf_menu(m, self.pdf.current_page, short=self.tools_shown())
        header(m, "Window")
        if self.float_mode:
            item(m, "Back to the full window", "open_full", self.toggle_float, shortcut="Ctrl+T")
            self._top_app_menu(m)
            m.addAction(self.a_click_through)
            item(m, f"See-through ({round(self.windowOpacity() * 100)}%)", "opacity", self.cycle_opacity)
            item(m, "Minimise", "minimize", self.showMinimized)
        else:
            item(m, "Float on top of other apps", "float", self.toggle_float, shortcut="Ctrl+T")
            m.addAction(self.a_pin)
            self._top_app_menu(m)
            m.addAction(self.a_click_through)
            item(m, "Exit full screen" if self.isFullScreen() else "Full screen", "open_full", self.toggle_fullscreen, shortcut="F11")
            if self.toolbar_folded():
                item(m, "Show the tool bar", "tools_show", lambda: self.set_toolbar_hidden(False))
        m.addSeparator()
        self._settings_item(m)
        m.addAction(self.a_shortcuts)
        self._popup(m, anchor_widget=anchor)

    def _fill_board_menu(self, m, short: bool = False):
        """short: without what the tool bar already has."""
        st = self.state
        has = bool(st.items)
        header(m, "Board")
        item(m, "Paste", "paste", self.paste, shortcut="Ctrl+V")
        if not short:
            item(m, "Add images", "image", lambda: self.pick_images(BOARD), shortcut="Ctrl+I")
            item(m, "Add PDF pages…", "pdf", lambda: self.pick_pdf(BOARD))
        item(m, "Import folder", "folder", lambda: self.pick_folder(BOARD))
        if not short:
            item(m, "Fit everything", "fit", self.board.fit_all, enabled=has, shortcut="F")
            self._layout_menus(m)
        item(m, "Select all", "arrange", self.board.select_all, enabled=has, shortcut="Ctrl+A")
        item(m, "Practise with these images", "timer", lambda: self.importer.board_to_practice(st.items), enabled=has)
        if not short:
            item(m, "Add a note", "note", self.add_note, shortcut="N")
            item(m, "Pick a colour", "picker", self.toggle_picker, enabled=has, shortcut="I")
            item(m, "Undo", "undo", st.undo, enabled=st.can_undo, shortcut="Ctrl+Z")
            item(m, "Redo", "redo", st.redo, enabled=st.can_redo, shortcut="Ctrl+Y")
        item(m, "Export board as PNG…", "export", self.export_board, enabled=has, shortcut="Ctrl+E")
        item(m, "Clear board", "delete", st.clear_board, enabled=has, danger=True)

    def _board_context(self, it, pos):
        at = pos.toPoint()
        m = menu(self)
        short = self.tools_shown()   # the tool bar has Copy, Flip, Rotate, Crop, B&W and Delete
        if it is None:
            self._fill_board_menu(m, short=short)
            m.exec(at)
            return
        sel = self.board.selected
        pics = [i for i in sel if not i.is_note]
        if it.ink and len(sel) <= 1:
            header(m, "Drawing")
            self._ink_menus(m, it)
        elif it.is_note and len(sel) <= 1:
            header(m, "Note")
            if not short:
                self._quick_row(m, ((self.a_copy, False), (self.a_delete, True)))
            item(m, "Edit note", "note", lambda: self.board.edit_note(it))
            self._note_menus(m, it)
        else:
            header(m, "Image" if len(sel) <= 1 else f"{len(sel)} images")
            if not short:
                self._quick_row(m, ((self.a_copy, False), (self.a_flip, False), (self.a_rotate, False),
                                    (self.a_crop, False), (self.a_bw, False), (self.a_delete, True)))
            item(m, "Rotate left", "rotate_left", lambda: self.rotate_selected(-1), shortcut="Shift+R")
            if len(sel) == 1:
                self._gif_menus(m, it)
            if any(i.crop for i in pics):
                item(m, "Show the whole picture", "fit", lambda: self.board.reset_crop(pics))
        self._look_menus(m, sel, pics, with_bw=False)
        item(m, "Unlock" if it.locked else "Lock in place", "lock", self.toggle_lock, shortcut="L")
        if not it.is_note:
            item(m, "Zoom to this image", "zoom", lambda: self.board.fit_item(it))
            item(m, "Pin on top of other apps", "pin", lambda: self.pin_items(pics))
        item(m, "Bring to front", "arrange", lambda: self.state.bring_to_front(list(sel)), shortcut="PgUp")
        item(m, "Send to back", "arrange", lambda: self.state.send_to_back(list(sel)), shortcut="PgDown")
        if pics:
            item(m, "Turn 15° right", "rotate", lambda: self.turn_selected(15), shortcut="]")
            item(m, "Turn 15° left", "rotate_left", lambda: self.turn_selected(-15), shortcut="[")
            if any(i.angle for i in pics):
                item(m, "Straighten", "reset", self.straighten_selected)
            item(m, "Flip upside down", "flip", self.flip_v_selected, shortcut="Shift+H")
            if len(sel) >= 2:
                self._layout_menus(m)
            if len(pics) == 1:
                item(m, "Picture info…", "info", self.picture_info, shortcut="Alt+Enter")
            item(m, "Save " + ("this picture" if len(pics) == 1 else "these pictures") + " to a folder…", "export",
                 self.save_pictures)
            item(m, "Practise with " + ("this image" if len(pics) <= 1 else "these images"), "timer",
                 lambda: self.importer.board_to_practice(pics))
            item(m, "Reset size and look", "reset", lambda: self._edit_selected(lambda i: i.reset()))
        m.exec(at)

    def _look_menus(self, m, sel, pics, with_bw: bool = True):
        """Opacity, black & white, value steps, squint and grid sub-menus."""
        last = sel[-1]

        def sub(title, icon_name):
            s = menu(m)
            s.setTitle(title)
            s.setIcon(theme.icon(icon_name, theme.TEXT_2))
            m.addMenu(s)
            return s

        def choice(s, label, icon_name, current, value, apply):
            a = item(s, label, icon_name, lambda: self._edit_selected(apply))
            a.setCheckable(True)
            a.setChecked(current == value)

        if pics:
            p = pics[-1]
            if with_bw:
                item(m, "Show in colour" if p.gray else "Black & white", "bw", self.bw_selected, shortcut="G")
            vs = sub("Value steps", "values")
            for n, label in ((0, "Off"), (2, "2 values"), (3, "3 values"), (4, "4 values"), (5, "5 values")):
                choice(vs, label, "values", p.values, n, lambda i, n=n: setattr(i, "values", n) if not i.is_note else None)
            a = item(m, "Squint (blur)", "squint", lambda: self._edit_selected(
                lambda i, v=not p.blur: setattr(i, "blur", v) if not i.is_note else None))
            a.setCheckable(True)
            a.setChecked(p.blur)
            gs = sub("Grid", "grid")
            for n, label in ((0, "Off"), (2, "2 × 2"), (3, "3 × 3 (thirds)"), (4, "4 × 4"), (6, "6 × 6"), (8, "8 × 8")):
                choice(gs, label, "grid", p.grid, n, lambda i, n=n: setattr(i, "grid", n) if not i.is_note else None)
        os_ = sub("Opacity", "opacity")
        for pct in (100, 75, 50, 25):
            choice(os_, f"{pct}%", "opacity", round(last.opacity * 100), pct,
                   lambda i, v=pct / 100: setattr(i, "opacity", v))

    def current_pose(self):
        st = self.state
        return st.practice[st.practice_index] if 0 <= st.practice_index < len(st.practice) else None

    def pose_to_board(self):
        pose = self.current_pose()
        if pose is not None:
            self.importer.pose_to_board(pose)

    def _fill_practice_menu(self, m, short: bool = False):
        """short: without what the tool bar already has (Memory, Class)."""
        st = self.state
        has = bool(st.practice)
        header(m, "Practice")
        item(m, "Add this pose to the board", "image", self.pose_to_board, enabled=self.current_pose() is not None)
        item(m, "Open a PDF art book", "pdf", lambda: self.pick_pdf(PRACTICE))
        item(m, "Add images", "image", lambda: self.pick_images(PRACTICE))
        item(m, "Practise a folder of pictures", "folder", lambda: self.pick_folder(PRACTICE))
        item(m, "Use board images", "arrange", lambda: self.importer.board_to_practice(st.items), enabled=bool(st.items))
        item(m, "Shuffle poses", "reset", st.shuffle_practice, enabled=len(st.practice) > 1)
        item(m, "Restart this pose", "timer", self.timer.restart, enabled=has, shortcut="Home")
        item(m, "Reset zoom", "fit", self.practice.reset_zoom, enabled=has, shortcut="F")
        if not short:
            m.addAction(self.a_memory)
            item(m, "Timed class…", "class", self.show_class_menu, enabled=has)
        item(m, "Practice history", "chart", self.show_history)
        item(m, "Back to the board", "image", lambda: st.set_mode(BOARD))
        item(m, "Clear practice list", "delete", st.clear_practice, enabled=has, danger=True)

    def show_practice_menu(self, at: QPoint = None):
        m = menu(self)
        self._fill_practice_menu(m, short=self.tools_shown())
        self._popup(m, None if at else self.a_p_add, at=at)

    def show_interval_menu(self):
        m = menu(self)
        header(m, "Time per pose")
        for sec in INTERVALS:
            a = item(m, interval_label(sec), "timer", lambda s=sec: (self.timer.set_interval(s), self._sync_practice()))
            a.setCheckable(True)
            a.setChecked(sec == self.state.interval)
        self._popup(m, self.a_interval)

    def show_class_menu(self):
        from refpad.core.timer import CLASSES, parse_plan, plan_text
        tm = self.timer
        m = menu(self)
        header(m, "Timed class")
        if not self.state.practice:
            item(m, "Add poses first", "add", lambda: None, enabled=False)
        for name, text in CLASSES:
            plan = parse_plan(text)
            item(m, f"{name}  ({len(plan)} poses)", "class", lambda p=plan, n=name: self._start_class(p, n),
                 enabled=bool(self.state.practice))
        item(m, "Custom class…", "class", self._custom_class, enabled=bool(self.state.practice))
        if tm.plan:
            m.addSeparator()
            item(m, f"Stop the class ({plan_text(tm.plan[tm.plan_pos:])} left)", "close", tm.stop_class)
        self._popup(m, self.a_class)

    def _start_class(self, plan, name):
        self.state.set_mode(PRACTICE)
        self.timer.start_class(plan, name)
        self.state.notify(f"{name} started · {len(plan)} poses")

    def _custom_class(self):
        from PySide6.QtWidgets import QInputDialog
        from refpad.core.timer import parse_plan
        text, ok = QInputDialog.getText(self, "Custom class", "Poses and times, for example  10x30s, 5x1m, 2x5m",
                                        text=settings["class_plan"] or "10x30s, 5x1m, 2x5m")
        if not ok:
            return
        plan = parse_plan(text)
        if not plan:
            return self.state.notify("Write it like 10x30s, 5x1m, 2x5m")
        settings["class_plan"] = text
        self._start_class(plan, "Custom class")

    def toggle_memory(self):
        on = not self.timer.memory
        self.timer.set_memory(on)
        self._sync_practice()
        self.state.notify("Memory mode on: each pose hides after its time, then draw it from memory" if on
                          else "Memory mode off")

    def show_history(self):
        from refpad.ui.dialogs import HistoryDialog
        HistoryDialog(self).exec()

    def _fill_pdf_menu(self, m, page: int, short: bool = False):
        """The page's board and practice choices first; short: without what the tool bar already has."""
        st = self.state
        doc = st.doc
        header(m, doc.title if doc else "PDF")
        ready = doc is not None and self.pdf.ready
        if ready:
            item(m, f"Add page {page + 1} to the board", "image", lambda: self.page_to_board(page))
            item(m, "Add pages to the board…", "image", lambda: self.choose_pdf_pages(doc.path, [page]))
            item(m, f"Practise from page {page + 1}", "timer", lambda: self.practise_from(page))
        item(m, "Open another PDF…", "pdf", lambda: self.pick_pdf(PDF))
        if ready:
            item(m, "Go to first page", "page_up", lambda: self.pdf.go_to_page(0), shortcut="Home")
            item(m, "Go to last page", "page_down", lambda: self.pdf.go_to_page(self.pdf.page_count - 1), shortcut="End")
            item(m, "Remove bookmark" if page in doc.bookmarks else f"Bookmark page {page + 1}", "bookmark",
                 lambda: self.toggle_bookmark(page), shortcut="Ctrl+D")
            if not short:
                item(m, self.pdf.fit_label(), "fit", self.pdf.toggle_fit, shortcut="F")
                item(m, "Snip part of a page onto the board", "snip", lambda: self.pdf.set_snipping(True), shortcut="S")
                item(m, "Find text…", "search", self.open_search, shortcut="Ctrl+F")
                a = item(m, "Two pages side by side", "spread", lambda: self.pdf.set_spread(not self.pdf.spread))
                a.setCheckable(True)
                a.setChecked(self.pdf.spread)
                a = item(m, "Page list", "pages", self.toggle_page_list)
                a.setCheckable(True)
                a.setChecked(self.a_page_list.isChecked())
            if doc.bookmarks:
                header(m, "Bookmarks")
                for b in doc.bookmarks[:12]:
                    item(m, f"Page {b + 1}", "bookmark", lambda b=b: self.pdf.go_to_page(b))
        others = st.docs[1:7]
        if others:
            header(m, "Recent")
            for d in others:
                item(m, d.title, "history", lambda d=d: self.importer.pdf_to_reader(d.path))
        if doc is not None:
            m.addSeparator()
            item(m, "Remove from recent", "delete", lambda: st.remove_doc(doc), danger=True)

    def show_pdf_menu(self, at: QPoint = None, page: int = None):
        m = menu(self)
        self._fill_pdf_menu(m, self.pdf.current_page if page is None else page, short=self.tools_shown())
        self._popup(m, at=at)

    def show_recent_menu(self):
        st = self.state
        m = menu(self)
        header(m, "Recent PDFs")
        for i, d in enumerate(st.docs):
            pages = f"  ·  {d.pages} pages" if d.pages else ""
            a = item(m, d.title + pages, "pdf", lambda d=d: self.importer.pdf_to_reader(d.path))
            a.setCheckable(True)
            a.setChecked(i == 0)
        if not st.docs:
            item(m, "Nothing opened yet", "history", lambda: None, enabled=False)
        m.addSeparator()
        item(m, "Open a PDF…", "add", lambda: self.pick_pdf(PDF), shortcut="Ctrl+O")
        self._popup(m, self.a_recent)

    # ================================================================== window modes

    def toggle_float(self):
        self.set_float(not self.float_mode)

    def set_float(self, on: bool, initial: bool = False):
        if on == self.float_mode and not initial:
            return
        if not initial:
            self._save_geometry()
            if self.isFullScreen() or self.isMaximized():
                self.showNormal()
        self.float_mode = on
        settings["float_mode"] = on
        if on and hasattr(self, "gallery"):
            self.gallery.hide()
        visible = self.isVisible()
        flags = Qt.WindowType.Window
        if on:
            flags |= Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
        elif self.pinned:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        self._top_state = None   # a new native window: keep-on-top must be set again
        self.top.setVisible(not on)
        self.fheader.setVisible(on)
        self.dock.setVisible(on)
        m = EDGE if on else 0
        self.root_layout.setContentsMargins(m, m, m, m)
        self.setWindowOpacity(float(settings["float_opacity"]) if on else 1.0)
        self._restore_geometry(on)
        if visible or not initial:
            self.show()
        if not initial:
            self._apply_mode(self.state.mode)

    def cycle_opacity(self):
        cur = round(self.windowOpacity(), 2)
        nxt = next((o for o in OPACITIES if o < cur - 0.01), OPACITIES[0])
        self.setWindowOpacity(nxt)
        settings["float_opacity"] = nxt
        self.state.notify(f"See-through: {round((1 - nxt) * 100)}%" if nxt < 1 else "Solid window")

    # ------------------------------------------------------------------ keep on top of one app

    def _top_app_menu(self, m):
        if not winapps.IS_WINDOWS:
            return
        cur = settings["top_app"]
        s = menu(m)
        s.setTitle(f"Keep on top of {winapps.app_name(cur)}" if cur else "Keep on top of one app")
        s.setIcon(theme.icon("pin", theme.TEXT_2))
        header(s, "Stay above this app while it's in front")
        apps = winapps.open_apps()
        if cur and cur not in dict(apps):
            apps = [(cur, "")] + apps
        for exe, title in apps:
            label = winapps.app_name(exe) + (f"  ·  {title[:42]}" if title else "")
            a = item(s, label, "pin", lambda e=exe: self.set_top_app(e))
            a.setCheckable(True)
            a.setChecked(exe == cur)
        if not apps:
            item(s, "Open the app first, then choose it here", "pin", lambda: None).setEnabled(False)
        if cur:
            s.addSeparator()
            item(s, "Off", "close", lambda: self.set_top_app(""))
        m.addMenu(s)

    def set_top_app(self, exe: str, quiet: bool = False):
        """RefPad stays above `exe` while it (or RefPad) is in front, and goes behind other apps; "" = off."""
        settings["top_app"] = exe
        self._top_state = None
        if exe:
            if self.a_pin.isChecked():   # one or the other
                self.a_pin.setChecked(False)
                self.toggle_pin()
            self._top_timer.start()
            self._check_top_app()
            if not quiet:
                self.state.notify(f"RefPad stays on top while {winapps.app_name(exe)} is in front")
        else:
            self._top_timer.stop()
            winapps.set_topmost(int(self.winId()), self.float_mode or self.pinned)
            if not quiet:
                self.state.notify("Keep on top of one app: off")

    def _check_top_app(self):
        app = settings["top_app"]
        if not app or not self.isVisible() or self.isMinimized():
            return
        fg = winapps.foreground()
        if fg is None:
            return
        hwnd, exe, mine = fg
        if mine:
            return   # RefPad (or one of its dialogs) is in front: nothing changes
        want = exe == app
        if want != self._top_state:
            winapps.set_topmost(int(self.winId()), want, behind=None if want else hwnd)
            self._top_state = want

    # ------------------------------------------------------------------ custom shortcuts

    def named_actions(self):
        """[(name, action)] of every command that can have a shortcut, by its label."""
        found = [(n, a) for n, a in vars(self).items()
                 if n.startswith("a_") and isinstance(a, QAction) and a.text() and n != "a_shortcuts"]
        return sorted(found, key=lambda na: self.action_label(*na).lower())

    SHORTCUT_LABELS = {"a_bw": "B&W (board)", "a_p_bw": "B&W (practice)", "a_flip": "Flip (board)",
                       "a_p_flip": "Flip (practice)", "a_lock": "Lock picture in place", "a_lock_board": "Lock board",
                       "a_next": "Next pose (practice)", "a_prev": "Previous pose (practice)",
                       "a_page_next": "Next page (PDF)", "a_page_prev": "Previous page (PDF)",
                       "a_open_any": "Open a board or PDF", "a_open": "Open a PDF (PDF reader)"}

    def action_label(self, name: str, a) -> str:
        return self.SHORTCUT_LABELS.get(name) or a.text().replace("&&", "&")

    def apply_shortcuts(self):
        from PySide6.QtGui import QKeySequence
        custom = settings["shortcuts"] or {}
        for name, a in self.named_actions():
            keys = custom[name] if name in custom else None
            if keys is None:
                a.setShortcuts([QKeySequence(k) for k in self.shortcut_defaults.get(name, [])])
            else:
                a.setShortcuts([QKeySequence(keys)] if keys else [])

    def toggle_pin(self):
        self.pinned = self.a_pin.isChecked()
        if self.pinned and settings["top_app"]:
            self.set_top_app("", quiet=True)
        if not self.float_mode:
            geo = self.geometry()
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, self.pinned)
            self.setGeometry(geo)
            self.show()

    def toggle_fullscreen(self):
        if self.float_mode:
            return
        if self.isFullScreen():
            self.showMaximized() if settings["maximized"] else self.showNormal()
        else:
            self.showFullScreen()

    def _system_move(self):
        if self.windowHandle():
            self.windowHandle().startSystemMove()

    # geometry ---------------------------------------------------------------

    def _save_geometry(self):
        if self.float_mode:
            g = self.geometry()
            settings["float_geometry"] = [g.x(), g.y(), g.width(), g.height()]
        elif not self.isFullScreen():
            settings["maximized"] = self.isMaximized()
            g = self.normalGeometry() if self.isMaximized() else self.geometry()
            settings["geometry"] = [g.x(), g.y(), g.width(), g.height()]

    def _restore_geometry(self, floating: bool):
        screen = QApplication.primaryScreen().availableGeometry()
        saved = settings["float_geometry" if floating else "geometry"]
        if saved and len(saved) == 4:
            r = QRect(*saved)
            if any(s.availableGeometry().intersects(r) for s in QApplication.screens()):
                self.setGeometry(r)
                return
        if floating:
            w, h = 440, min(620, screen.height() - 80)
            self.setGeometry(screen.right() - w - 24, screen.top() + (screen.height() - h) // 2, w, h)
        else:
            w, h = min(1360, screen.width() - 80), min(860, screen.height() - 80)
            self.setGeometry(screen.left() + (screen.width() - w) // 2, screen.top() + (screen.height() - h) // 2, w, h)

    def show_initial(self):
        if not self.float_mode and settings["maximized"]:
            self.showMaximized()
        else:
            self.show()

    # frameless resizing (floating window) -----------------------------------

    def _edges(self, p: QPoint):
        if not self.float_mode:
            return None
        e = Qt.Edge(0)
        if p.x() <= EDGE + 1:
            e |= Qt.Edge.LeftEdge
        if p.x() >= self.width() - EDGE - 2:
            e |= Qt.Edge.RightEdge
        if p.y() <= EDGE + 1:
            e |= Qt.Edge.TopEdge
        if p.y() >= self.height() - EDGE - 2:
            e |= Qt.Edge.BottomEdge
        return e if e != Qt.Edge(0) else None

    def leaveEvent(self, e):
        self.unsetCursor()
        super().leaveEvent(e)

    def mouseMoveEvent(self, e):
        edges = self._edges(e.position().toPoint())
        if edges is None:
            self.unsetCursor()
            return
        diag1 = (Qt.Edge.LeftEdge | Qt.Edge.TopEdge, Qt.Edge.RightEdge | Qt.Edge.BottomEdge)
        diag2 = (Qt.Edge.RightEdge | Qt.Edge.TopEdge, Qt.Edge.LeftEdge | Qt.Edge.BottomEdge)
        if edges in diag1:
            self.setCursor(Qt.CursorShape.SizeFDiagCursor)
        elif edges in diag2:
            self.setCursor(Qt.CursorShape.SizeBDiagCursor)
        elif edges in (Qt.Edge.LeftEdge, Qt.Edge.RightEdge):
            self.setCursor(Qt.CursorShape.SizeHorCursor)
        else:
            self.setCursor(Qt.CursorShape.SizeVerCursor)

    def mousePressEvent(self, e):
        edges = self._edges(e.position().toPoint())
        if edges is not None and e.button() == Qt.MouseButton.LeftButton and self.windowHandle():
            self.windowHandle().startSystemResize(edges)

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), theme.color(theme.SURFACE if self.float_mode else theme.BG))
        if self.float_mode:
            p.setPen(QPen(theme.color(theme.STROKE_STRONG), 1))
            p.drawRect(self.rect().adjusted(0, 0, -1, -1))

    # Windows title bar --------------------------------------------------------

    def _style_native_frame(self):
        if os.name != "nt":
            return
        try:
            hwnd = int(self.winId())
            dwm = ctypes.windll.dwmapi

            def setattr_(attr, value):
                v = ctypes.c_int(value)
                dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(v), ctypes.sizeof(v))

            setattr_(20, 1)              # dark title bar
            setattr_(35, 0x001A1717)     # caption colour #17171A (Windows 11)
            setattr_(34, 0x00332C2C)     # border colour #2C2C33 (Windows 11)
            setattr_(33, 2)              # rounded corners, also for the frameless floating window
        except Exception:
            pass

    # ================================================================== events

    def showEvent(self, e):
        super().showEvent(e)
        self._style_native_frame()
        QTimer.singleShot(0, self.layout_overlays)

    def changeEvent(self, e):
        if (e.type() == QEvent.Type.ActivationChange and self.isActiveWindow() and self.a_click_through.isChecked()
                and time.monotonic() - getattr(self, "_ct_since", 0) > 1.5):
            QTimer.singleShot(0, self.click_through_off)
        if e.type() == QEvent.Type.WindowStateChange and self.isMinimized():
            self.timer.pause()          # no one is looking: pause and free memory
            images.cache.trim()
            self.engine.trim()
        super().changeEvent(e)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._sync_empty()
        if hasattr(self, "gallery") and self.gallery.isVisible():
            self.gallery.setGeometry(self.rect())

    def closeEvent(self, e):
        self._save_geometry()
        self.files.save_now_if_needed()
        self.pdf._remember()
        self.state.save_now()
        super().closeEvent(e)

    # ================================================================== about & updates

    def show_about(self):
        AboutDialog(self, self.open_update).exec()

    def show_gallery(self):
        """The board gallery (full window only, and only while the Board mode is on)."""
        if self.float_mode or not settings["mode_board"]:
            return
        self.gallery.open_gallery()

    def board_background(self):
        return theme.board_colors()[0]

    def apply_modes(self):
        """Shows only the modes turned on in Settings → Modes; a mode that is off doesn't stay open."""
        on = {m: bool(settings["mode_" + m]) for m in (BOARD, PRACTICE, PDF)}
        if not any(on.values()):
            on[BOARD] = True
        for seg in (self.segments, self.segments_c):
            for m, b in seg.buttons.items():
                b.setVisible(on[m])
        for a, m in zip(self.a_mode, (BOARD, PRACTICE, PDF)):
            a.setEnabled(on[m])
        self.btn_gallery.setVisible(on[BOARD])
        self.a_gallery.setEnabled(on[BOARD])
        if not on[BOARD] and self.gallery.isVisible():
            self.gallery.hide()
        if not on.get(self.state.mode, True):
            self.state.set_mode(next(m for m in (BOARD, PRACTICE, PDF) if on[m]))

    def show_settings(self):
        SettingsDialog(self).exec()

    def open_update(self, rel):
        self.set_update_available(rel)
        UpdateDialog(self, rel, self._before_restart).exec()
        if settings["skip_version"] == rel.version_text:   # "Skip this version": no more reminders for it
            self.set_update_available(None)

    def set_update_available(self, rel):
        """A newer RefPad (or None): a yellow dot on the More buttons and a highlighted Settings row."""
        self.update_rel = rel
        tip = f"More  ·  RefPad {rel.version_text} is available" if rel is not None else "More"
        for b in (self.btn_menu, self.btn_menu_c):
            b.setIcon(self._badged("more") if rel is not None else theme.icon("more", theme.TEXT))
            b.setToolTip(tip)

    def _badged(self, name: str) -> QIcon:
        dpr = max(1.0, self.devicePixelRatioF())
        pm = theme.icon(name, theme.TEXT).pixmap(QSize(20, 20), dpr)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(theme.color(theme.SURFACE), 1.6))
        p.setBrush(theme.color(theme.ACCENT))
        p.drawEllipse(QRectF(12.5, 0.8, 7, 7))
        p.end()
        return QIcon(pm)

    def _before_restart(self):
        self._save_geometry()
        self.files.save_now_if_needed()
        self.pdf._remember()
        self.state.save_now()

    def _auto_check_updates(self):
        if paths.is_store_app():   # the Microsoft Store keeps the Store copy up to date
            return
        if not settings["auto_update"] or not updater.due_for_check(settings["last_update_check"]):
            return

        def work():
            try:
                return updater.check()
            except updater.UpdateError:
                return False

        def done(rel):
            if rel is False or isinstance(rel, Exception):
                return
            settings["last_update_check"] = time.time()
            if rel is not None and rel.version_text != settings["skip_version"]:
                self.set_update_available(rel)
                if self.isActiveWindow() and not self.float_mode and QApplication.activeModalWidget() is None:
                    self.open_update(rel)   # Update now / Later / Skip this version
                else:   # busy drawing next to RefPad: a quiet note instead of a pop-up
                    self.chip.show_message(f"RefPad {rel.version_text} is available", False,
                                           lambda: self.open_update(rel), "UPDATE")

        images.run_async(work, done)

    def after_update(self, ok: bool):
        if ok:
            self.chip.show_message(f"RefPad is up to date ({__version__})")
        else:
            self.chip.show_message("The update couldn't be installed – your previous version is still here")
