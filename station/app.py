"""PrintCam Station desktop wall."""

import contextlib
import math
import queue
import time
from dataclasses import replace
from datetime import datetime

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QKeySequence, QPalette, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QGridLayout,
    QMainWindow,
    QMenu,
    QStackedWidget,
    QWidget,
)

from . import demo, mirror
from .activity import Activity
from .cards import Card
from .catalog import MODEL_COUNT, PROFILES, ROOT
from .devices import PAGE_INTERVALS, Wall, expected_video, same_endpoint
from .dialogs import About, Appearance, Edit, Models, Scan, confirm
from .discovery import Discovery
from .finder import Finder, Permission
from .klipper import PRIMARY
from .layout import Arrange, Shortcuts
from .monitor import Monitor
from .mosaic import WallPhoto
from .notification import Desktop
from .recording import CaptureDialog, Recordings
from .settings import Store
from .smart import Assistant, Library, valid_query
from .state import State
from .themes import DEFAULT_THEME, THEMES
from .widgets import CutLabel, badge, button, col, glyph, icon_mark, label, panel, recolor, row


class Main(QMainWindow):
    model_names = frozenset(PROFILES)

    def __init__(self, store=None, offline=False, show_demo=False):
        super().__init__()
        self.setWindowTitle("PrintCam Station")
        self.setMinimumSize(640, 475)
        screen = self.screen().availableGeometry()
        self.resize(min(1240, screen.width() - 28), min(845, screen.height() - 58))
        self.store = store or Store()
        self.offline = offline
        self.wall = self.store.load() if not offline else Wall(scan=False)
        self.assistant = Assistant(
            Library(None if offline or self.store.readonly else self.store.folder),
            not offline and self.wall.lookup is True,
        )
        self.theme = THEMES.get(self.wall.theme, DEFAULT_THEME)
        self.scan = None
        self.scan_dialog = None
        self.sightings = {}
        self.flash_ids = {}
        self.received = queue.Queue(maxsize=128)
        self.warnings = set()
        self.moves = {}
        self.workers = {}
        self.secrets = {}
        self.states = {}
        self.tiles = []
        self.page = 0
        self.zoom = None
        self.demo = show_demo
        self.demo_layout = Wall(scan=False)
        self.return_view = (None, 0)
        self.previous_capacity = None
        self.samples = []
        self.activity = Activity()
        self.simulation = Activity()
        self.desktop = Desktop(self)
        self.media = Recordings(self)
        self.alert_key = None
        self.loading = 0
        self.last = 0
        self.last_mirror = 0
        self.scan_epoch = 0
        self.layout_key = None
        self.message_until = 0
        self.scanning_since = 0
        self.defer_cycle()
        self.available = 0
        self.inspector = None
        self.mini = None
        self.setAcceptDrops(True)
        self.build()
        self.apply_theme(self.theme)
        self.shortcut("Escape", self.leave)
        self.shortcut("F1", self.shortcuts)
        self.shortcut("F11", self.fullscreen)
        self.shortcut("Right", lambda: self.change_page(1))
        self.shortcut("Left", lambda: self.change_page(-1))
        self.shortcut("Ctrl+T", self.appearance)
        self.shortcut("Ctrl+N", self.pick)
        self.shortcut("Ctrl+I", self.ip_connect)
        self.shortcut("Ctrl+O", self.open_code)
        self.shortcut("Ctrl+L", self.show_activity)
        self.shortcut("Ctrl+Shift+M", self.mini_wall)
        self.shortcut("+", lambda: self.magnify_camera(1.25))
        self.shortcut("=", lambda: self.magnify_camera(1.25))
        self.shortcut("-", lambda: self.magnify_camera(0.8))
        self.shortcut("0", lambda: self.magnify_camera(0))
        self.shortcut("Ctrl+S", self.capture_current)
        self.shortcut("Ctrl+Shift+S", self.wall_photo)
        self.shortcut("Ctrl+Shift+A", self.arrange)
        for index in range(9):
            self.shortcut(str(index + 1), lambda n=index: self.open_position(n))
        self.shortcut("Ctrl+R", self.discovery)
        if self.demo:
            self.samples = demo.make()
            demo.update(self.samples, 0)
            demo.seed_history(self.simulation, self.samples)
        else:
            for d in self.wall.devices:
                self.secrets[d.uid] = self.store.vault.get(d)
                self.connect_device(d)
                if d.hint:
                    self.assistant.request(d.hint)
        self.layout_wall(force=True)
        self.desktop.sync()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(140)
        if self.store.warning:
            self.message(self.store.warning, 18)
        if not self.demo:
            self.restart_scan()
        self.tick()

    def shortcut(self, key, fn):
        shortcut = QShortcut(QKeySequence(key), self)
        shortcut.activated.connect(fn)

    def build(self):
        surface = QWidget()
        surface.setObjectName("surface")
        self.setCentralWidget(surface)
        all_ = col(surface, gap=0)
        header = panel("rail")
        bar = row(header, 9, (19, 12, 19, 12))
        self.mark = badge(icon_mark(self.theme, 37))
        self.mark.setProperty("mark", 37)
        bar.addWidget(self.mark)
        self.name = label("PrintCam Station", 20, True)
        bar.addWidget(self.name)
        bar.addStretch()
        self.demo_exit = button(
            "Close demo" if self.offline else "Exit demo",
            self.toggle_demo,
            "small",
            "close",
            "Close the offline demo" if self.offline else "Return to your cameras",
        )
        self.demo_exit.hide()
        self.rec_button = button("", self.media.manage, "small", "video", "Manage recordings", 16)
        self.rec_button.setStyleSheet(
            "QPushButton {color:#ffd2d6;background:#541f2d;border:1px solid #e87789;} QPushButton:hover {border-color:#ffccd4;}"
        )
        self.rec_button.setProperty("ink", "#ff9aac")
        self.rec_button.hide()
        bar.addWidget(self.rec_button)
        bar.addWidget(self.demo_exit)
        self.find = button(
            "Discovery", self.discovery, "", "scan", "Find printers and manage discovery  ·  Ctrl+R"
        )
        self.add = button(
            "Add printer", self.pick, "primary", "add", "Add by model or camera URL  ·  Ctrl+N"
        )
        self.theme_btn = button("", self.appearance, "icon", "palette", "Colour theme  ·  Ctrl+T", 21)
        self.about = button("", self.show_about, "icon", "about", "About PrintCam Station", 21)
        self.bell = button(
            "Activity", self.show_activity, "quiet", "bell", "Activity and alerts  ·  Ctrl+L", 18
        )
        bar.addWidget(self.bell)
        bar.addWidget(self.theme_btn)
        bar.addWidget(self.about)
        bar.addSpacing(3)
        bar.addWidget(self.find)
        bar.addWidget(self.add)
        all_.addWidget(header)
        self.notice = CutLabel(13, True, "warn")
        self.notice.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.notice.setMinimumHeight(25)
        self.notice.hide()
        all_.addWidget(self.notice)
        self.stack = QStackedWidget()
        self.wall_view = QWidget()
        self.grid = QGridLayout(self.wall_view)
        self.grid.setContentsMargins(17, 14, 17, 5)
        self.grid.setSpacing(13)
        self.stack.addWidget(self.wall_view)
        self.empty = QWidget()
        center = col(self.empty, gap=11, margin=18)
        center.addStretch()
        logo = badge(icon_mark(self.theme, 69))
        logo.setProperty("mark", 69)
        center.addWidget(logo, alignment=Qt.AlignmentFlag.AlignHCenter)
        center.addSpacing(4)
        center.addWidget(
            label("Bring your printers together", 25, True), alignment=Qt.AlignmentFlag.AlignHCenter
        )
        self.empty_hint = label("", 15, False, "muted", True)
        self.empty_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_hint.setMaximumWidth(490)
        center.addWidget(self.empty_hint, alignment=Qt.AlignmentFlag.AlignHCenter)
        center.addSpacing(9)
        buttons = row(gap=10)
        buttons.addStretch()
        self.manual = button("Choose a model", self.pick, "", "print")
        self.ip_button = button(
            "Connect by IP",
            self.ip_connect,
            "primary",
            "lan",
            "Use a printer or print server address  ·  Ctrl+I",
        )
        self.try_demo = button("Try the demo", self.toggle_demo, "", "screen")
        buttons.addWidget(self.ip_button)
        buttons.addWidget(self.manual)
        buttons.addWidget(self.try_demo)
        buttons.addStretch()
        center.addLayout(buttons)
        center.addSpacing(3)
        center.addWidget(
            label(f"{MODEL_COUNT} model profiles    /    No PrintCam account needed", 12, False, "muted"),
            alignment=Qt.AlignmentFlag.AlignHCenter,
        )
        center.addStretch()
        self.stack.addWidget(self.empty)
        all_.addWidget(self.stack, 1)
        footer = QWidget()
        foot = row(footer, 6, (18, 3, 18, 6))
        self.info = CutLabel(13, False, "muted")
        self.count = label("", 13, True, "accent")
        foot.addWidget(self.count)
        foot.addWidget(self.info, 1)
        self.code_button = button(
            "G-code",
            self.preview_code,
            "quiet",
            "layers",
            "Inspect local G-code, BGCODE or sliced 3MF  ·  Ctrl+O",
            16,
        )
        foot.addWidget(self.code_button)
        self.demo_button = button(
            "Demo", self.toggle_demo, "quiet", "screen", "Preview a simulated workshop", 16
        )
        foot.addWidget(self.demo_button)
        self.prev = button("", lambda: self.change_page(-1), "icon", "left", "Previous page")
        self.pager = label("", 13, True)
        self.nxt = button("", lambda: self.change_page(1), "icon", "right", "Next page")
        self.back = button(
            "All cameras", lambda: self.toggle(None), "small", "grid", "Back to wall  ·  Esc"
        )
        self.options = button("Layout", self.layout_menu, "quiet", "grid", "Wall layout and photos", 16)
        self.screen_btn = button("", self.fullscreen, "icon", "expand", "Full screen  ·  F11", 18)
        for w in (self.prev, self.pager, self.nxt, self.back, self.options, self.screen_btn):
            foot.addWidget(w)
        all_.addWidget(footer)

    def apply_theme(self, t):
        self.theme = t
        app = QApplication.instance()
        palette = app.palette()
        for role, ink in (
            ("Window", t.bg),
            ("Base", t.well),
            ("WindowText", t.text),
            ("Text", t.text),
            ("Button", t.panel),
            ("ButtonText", t.text),
            ("Highlight", t.accent),
            ("HighlightedText", t.accent_ink),
            ("PlaceholderText", t.muted),
        ):
            palette.setColor(getattr(QPalette.ColorRole, role), QColor(ink))
        app.setPalette(palette)
        app.setStyleSheet(t.sheet())
        self.setWindowIcon(QIcon(icon_mark(t, 128)))
        recolor(self, t)
        if self.mini:
            self.mini.recolor()
        if self.desktop.tray:
            self.desktop.sync()
        self.alert_key = None
        for tile in self.tiles:
            tile.refresh(time.monotonic())
            tile.view.update()
        self.update_bell()

    def layout_menu(self):
        m = QMenu(self)
        for value, text in (
            (4, "2 × 2   •   4 cameras"),
            (6, "3 × 2   •   6 cameras"),
            (9, "3 × 3   •   9 cameras"),
        ):
            a = m.addAction(text)
            a.setCheckable(True)
            a.setChecked(value == self.layout_options.capacity)
            a.triggered.connect(lambda checked=False, v=value: self.select_layout(v))
        if self.pages > 1 or self.layout_options.cycle_seconds:
            m.addSeparator()
            menu = m.addMenu("Cycle pages")
            for seconds in PAGE_INTERVALS:
                option = menu.addAction(f"Every {seconds} seconds" if seconds else "Off")
                option.setCheckable(True)
                option.setChecked(seconds == self.layout_options.cycle_seconds)
                option.triggered.connect(lambda checked=False, value=seconds: self.cycle(value))
        m.addSeparator()
        m.addAction(
            QIcon(glyph("panel", self.theme.text, 17)), "Open mini wall    Ctrl+Shift+M", self.mini_wall
        )
        if not self.demo and not self.offline:
            if len(self.current) > 1:
                m.addAction(QIcon(glyph("grid", self.theme.text, 17)), "Arrange cameras…", self.arrange)
            m.addAction(QIcon(glyph("cam", self.theme.text, 17)), "Save wall photo…", self.wall_photo)
        m.exec(self.options.mapToGlobal(QPoint(0, 0)))
        m.deleteLater()

    def mini_wall(self, uid=""):
        from .mini import MiniWall

        if not self.current:
            return
        selected = uid or self.zoom or ""
        if not self.mini:
            self.mini = MiniWall(self)
            self.mini.resize(*((370, 303) if selected or len(self.current) == 1 else (535, 425)))
        self.mini.select(selected, self.page * self.capacity)
        if self.mini.isMinimized():
            self.mini.showNormal()
        self.mini.show()
        self.mini.raise_()
        self.mini.activateWindow()

    def arrange(self, uid=""):
        if self.offline or self.demo or len(self.current) < 2:
            return
        dialog = Arrange(self, uid or self.zoom or self.tiles[0].state.d.uid)
        if not self.open_dialog(dialog):
            return
        selected = dialog.selection()
        self.wall.reorder(dialog.order())
        self.save()
        self.defer_cycle()
        self.page = next((i // self.capacity for i, s in enumerate(self.current) if s.d.uid == selected), 0)
        self.layout_wall()
        for tile in self.tiles:
            if tile.state.d.uid == selected:
                tile.view.setFocus()

    @property
    def layout_options(self):
        return self.demo_layout if self.demo else self.wall

    def defer_cycle(self):
        self.next_page = time.monotonic() + self.layout_options.cycle_seconds

    def cycle(self, seconds):
        if type(seconds) is not int or seconds not in PAGE_INTERVALS:
            return
        self.layout_options.cycle_seconds = seconds
        self.defer_cycle()
        if not self.demo:
            self.save()

    def select_layout(self, count):
        self.layout_options.capacity = count
        self.defer_cycle()
        self.layout_wall(force=True)
        if not self.demo:
            self.save()

    @property
    def current(self):
        return (
            self.samples
            if self.demo
            else [self.states[d.uid] for d in self.wall.devices if d.uid in self.states]
        )

    @property
    def capacity(self):
        maximum = self.layout_options.capacity
        width = 2 if maximum == 4 or self.width() < 980 else 3
        height = 3 if maximum == 9 and self.height() >= 800 else 2
        if self.height() < 570:
            height = 1
        return min(width * height, maximum)

    @property
    def pages(self):
        return max(1, math.ceil(len(self.current) / self.capacity))

    def layout_wall(self, force=False):
        states = self.current
        cap = self.capacity
        if self.previous_capacity != cap and self.tiles and not self.zoom:
            # Keep the first visible camera in view as the available grid changes.
            anchor = self.tiles[0].state.d.uid
            self.page = next((i // cap for i, s in enumerate(states) if s.d.uid == anchor), self.page)
            self.defer_cycle()
        self.previous_capacity = cap
        self.page = min(max(0, self.page), self.pages - 1)
        if not any(s.d.uid == self.zoom for s in states):
            self.zoom = None
        indices = {s.d.uid: j for j, s in enumerate(states)}
        if self.zoom:
            self.page = indices[self.zoom] // cap
        key = (tuple(s.d.uid for s in states), self.page, self.zoom, cap, self.demo, self.width() < 980)
        self.find.setText("Discovery" if self.width() > 765 else "")
        self.name.setVisible(not self.media.live or self.width() >= 840)
        self.code_button.setText("G-code" if self.width() > 900 else "")
        self.code_button.setToolTip(
            "Try simulated layers or open a local file"
            if self.demo
            else "Inspect local G-code, BGCODE or sliced 3MF  ·  Ctrl+O"
        )
        self.update_bell()
        if self.width() <= 765:
            self.find.setFixedWidth(43)
        else:
            self.find.setMinimumWidth(0)
            self.find.setMaximumWidth(16777215)
        if not force and self.layout_key == key:
            return
        self.layout_key = key
        self.stack.setCurrentIndex(0 if states else 1)
        self.back.setVisible(bool(self.zoom))
        self.demo_exit.setVisible(self.demo)
        self.demo_button.setVisible(not self.demo and bool(states) and not self.zoom)
        self.options.setVisible(not self.zoom and bool(states))
        self.add.setVisible(not self.demo)
        self.find.setVisible(not self.demo)
        position, count = (indices[self.zoom], len(states)) if self.zoom else (self.page, self.pages)
        self.pager.setText(f"{position + 1} / {count}")
        for action, prefix in ((self.prev, "Previous"), (self.nxt, "Next")):
            title = prefix + (" camera" if self.zoom else " page")
            action.setToolTip(title)
            action.setAccessibleName(title)
        for w in (self.prev, self.pager, self.nxt):
            w.setVisible(count > 1)
        start = cap * self.page
        visible = [s for s in states if s.d.uid == self.zoom] if self.zoom else states[start : start + cap]
        # A newly discovered printer, resize or zoom should leave other cameras
        # in place. Keep their pixmaps and resources only while they are visible.
        retained = {id(s) for s in visible}
        current = {}
        for tile in self.tiles:
            self.grid.removeWidget(tile)
            if id(tile.state) in retained:
                current[id(tile.state)] = tile
            else:
                tile.retire()
        self.tiles = []
        n = len(visible)
        cols = 1 if n < 2 else 2 if n in (2, 4) or cap <= 4 or self.width() < 980 else 3
        rows = math.ceil(n / cols)
        for idx in range(4):
            self.grid.setRowStretch(idx, int(idx < rows))
            self.grid.setColumnStretch(idx, int(idx < cols))
        for i, state in enumerate(visible):
            index = indices[state.d.uid]
            tile = current.get(id(state))
            if tile is None:
                tile = Card(self, state, index)
            else:
                tile.position(index)
                tile.refresh(time.monotonic())
            self.tiles.append(tile)
            span = 2 if n == 3 and cols == 2 and i == 2 else 1
            self.grid.addWidget(tile, i // cols, i % cols, 1, span)
            recolor(tile, self.theme)
        self.grid.activate()
        self.last = 0
        self.last_mirror = 0

    def toggle(self, uid):
        previous = self.zoom
        self.zoom = None if previous else uid
        self.defer_cycle()
        self.layout_wall()
        for tile in self.tiles:
            if tile.state.d.uid == (previous or uid):
                tile.view.setFocus()

    def magnify_camera(self, factor):
        if self.zoom and len(self.tiles) == 1:
            self.tiles[0].view.magnify(factor)

    def open_position(self, index):
        states = self.current
        slot = self.page * self.capacity + index
        if 0 <= index < self.capacity and slot < len(states):
            self.focus_camera(states[slot].d.uid)

    def leave(self):
        if self.zoom:
            self.toggle(None)
        elif self.isFullScreen():
            self.fullscreen()
        elif self.demo:
            self.toggle_demo()

    def change_page(self, direction):
        if self.zoom:
            order = [s.d.uid for s in self.current]
            if self.zoom in order and len(order) > 1:
                self.focus_camera(order[(order.index(self.zoom) + direction) % len(order)])
            return
        if self.pages < 2:
            return
        self.page = (self.page + direction) % self.pages
        self.layout_wall()
        self.defer_cycle()

    def fullscreen(self):
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()
        self.screen_btn.setProperty("glyph", "restore" if self.isFullScreen() else "expand")
        recolor(self, self.theme)
        self.layout_wall(force=True)

    def toggle_demo(self):
        if self.mini:
            self.mini.close()
        if self.inspector:
            self.inspector.close()
        if self.offline and self.demo:
            self.close()
            return
        self.demo = not self.demo
        self.simulation = Activity()
        if self.demo:
            self.return_view = self.zoom, self.page
            self.zoom = None
            self.page = 0
            self.demo_layout = Wall(scan=False)
            self.samples = demo.make()
            self.loading = 0
            demo.update(self.samples, 0)
            demo.seed_history(self.simulation, self.samples)
        else:
            self.samples = []
            self.zoom, self.page = self.return_view
        self.defer_cycle()
        self.layout_wall(force=True)

    def has_modal(self):
        return QApplication.activeModalWidget() is not None or QApplication.activePopupWidget() is not None

    def message(self, msg, seconds=8):
        self.notice.setText(msg)
        self.notice.setVisible(True)
        self.message_until = time.monotonic() + seconds

    def save(self):
        if not self.offline and not self.store.save(self.wall):
            self.message(self.store.warning, 18)

    def restart_scan(self):
        self.scan_epoch += 1
        self.flash_ids.clear()
        self.warnings.clear()
        if self.scan:
            self.scan.stop()
            self.scan = None
        if self.offline or not self.wall.scan:
            return
        epoch = self.scan_epoch

        def submit(item):
            if epoch == self.scan_epoch:
                with contextlib.suppress(queue.Full):
                    self.received.put_nowait((epoch, item))

        self.scan = Discovery(submit, submit)
        self.scanning_since = time.monotonic()
        self.scan.start()

    def discovery(self):
        if self.demo:
            return
        dlg = Scan(self)
        self.scan_dialog = dlg
        try:
            self.open_dialog(dlg)
        finally:
            self.scan_dialog = None
        if dlg.target:
            action, uid = dlg.target
            if action == "ip":
                self.ip_connect()
            elif uid in self.states:
                if action == "edit":
                    self.edit(uid)
                else:
                    self.focus_camera(uid)

    def ask_lookup(self):
        if self.offline or self.wall.lookup is not None:
            return
        dialog = Permission(self)
        if self.open_dialog(dialog) and dialog.decision is not None:
            self.set_lookup(dialog.decision)

    def set_lookup(self, enabled):
        if self.offline:
            return
        self.wall.lookup = enabled is True
        self.assistant.consent(self.wall.lookup)
        self.save()
        for d in self.wall.devices:
            if d.hint:
                self.assistant.request(d.hint)

    def find_model(self, query="", d=None, *, from_slice=False):
        if self.demo:
            return
        dialog = Finder(self, query, d, from_slice=from_slice)
        if not self.open_dialog(dialog):
            return
        name = (dialog.fact.name if dialog.fact else dialog.query)[:64]
        if d and d.adapter != "identify":
            if dialog.fact:
                updated = replace(d, name=name, hint=name).validation(mirror.WINDOWS)
                self.wall.set_device(updated)
                self.states[d.uid].d = updated
                self.save()
                self.layout_wall(force=True)
            return
        if dialog.selected:
            self.choose(dialog.selected, d, suggested=name if valid_query(name) else "")

    def open_dialog(self, d):
        for tile in self.tiles:
            tile.mirror.close()
        result = d.exec()
        d.deleteLater()
        self.defer_cycle()
        self.last_mirror = 0
        return result

    def appearance(self):
        self.open_dialog(Appearance(self))

    def show_about(self):
        self.open_dialog(About(self))

    def shortcuts(self):
        self.open_dialog(Shortcuts(self))

    @property
    def timeline(self):
        return self.simulation if self.demo else self.activity

    def update_bell(self):
        log = self.timeline
        key = (self.width() < 895, len(log.issues), log.count())
        if key == self.alert_key:
            return
        self.alert_key = key
        compact, problems, new = key
        score = problems or new
        hue = self.theme.warn if problems else self.theme.accent if new else self.theme.muted
        self.bell.setProperty("glyph", "ring" if score else "bell")
        self.bell.setProperty("ink", hue)
        self.bell.setText(
            ("Activity" if not compact else "")
            + (("  " if not compact else "") + str(score) if score else "")
        )
        tip = f"Activity and alerts  ·  Ctrl+L\n{problems} needing attention  ·  {new} new alerts"
        self.bell.setToolTip(tip)
        self.bell.setAccessibleName(tip)
        self.bell.setIcon(QIcon(glyph(self.bell.property("glyph"), hue, 18)))

    def show_activity(self):
        from .center import ActivityCenter

        dlg = ActivityCenter(self)
        self.open_dialog(dlg)
        self.update_bell()
        if dlg.target:
            action, uid = dlg.target
            if action == "edit" and uid in self.states and not self.demo:
                self.edit(uid)
            else:
                self.focus_camera(uid)

    def show_details(self, uid):
        from .details import Details

        if not any(s.d.uid == uid for s in self.current):
            return
        dlg = Details(self, uid)
        self.open_dialog(dlg)
        if self.demo and dlg.target == "slice":
            self.preview_code(uid)
        if not self.demo and uid in self.states:
            if dlg.target == "edit":
                self.edit(uid)
            elif dlg.target == "reconnect":
                self.reconnect(uid)
            elif dlg.target == "capture":
                self.capture(uid)
            elif dlg.target == "slice":
                self.open_current(dlg.selected)

    def wall_photo(self):
        if not self.demo and not self.offline and self.current:
            self.open_dialog(WallPhoto(self))

    def capture_current(self):
        if self.demo or self.offline:
            return
        focus = QApplication.focusWidget()
        tile = next((x for x in self.tiles if focus and (x is focus or x.isAncestorOf(focus))), None)
        if tile or len(self.tiles) == 1:
            self.capture((tile or self.tiles[0]).state.d.uid)
        else:
            self.message("Select a camera first or open its menu for Photo and time-lapse.")

    def capture(self, uid):
        if self.demo or self.offline or uid not in self.states:
            return
        if not expected_video(self.states[uid].d):
            self.message("Capture needs a direct camera feed.")
            return
        self.open_dialog(CaptureDialog(self, uid))

    def focus_camera(self, uid):
        for i, state in enumerate(self.current):
            if state.d.uid == uid:
                self.zoom = uid
                self.page = i // self.capacity
                self.defer_cycle()
                self.layout_wall()
                self.tiles[0].view.setFocus()
                break

    def set_alerts(self, preferences):
        if self.offline or self.demo:
            return
        self.wall.alerts = preferences
        self.desktop.sync()
        self.save()

    def observe(self, now):
        clock = datetime.now()
        for uid, state in self.states.items():
            for event in self.activity.observe(state, now, clock, uid in self.moves):
                if not self.offline:
                    self.desktop.pending.add(event, self.wall.alerts)
        if self.demo:
            for state in self.samples:
                self.simulation.observe(state, now, clock)
        if not self.offline:
            self.desktop.send(now, clock)
        self.update_bell()

    def reset_history(self, uid):
        self.activity.forget(uid)
        self.desktop.pending.remove(uid)
        self.sightings.pop(uid, None)

    def preview_code(self, uid=""):
        from .inspector import Inspector

        if not self.demo:
            self.open_code()
            return
        index = next((i for i, s in enumerate(self.samples) if s.d.uid == (uid or self.zoom)), 0)
        if not self.inspector:
            self.inspector = Inspector(self)
        self.inspector.open_demo(index)
        self.inspector.show()
        self.inspector.raise_()

    def open_current(self, pick):
        from .inspector import Inspector
        from .livefile import selection

        if self.offline or self.demo or not pick:
            return
        state = self.states.get(pick.uid)
        if pick.uid in self.moves or selection(state, time.monotonic()) != pick:
            self.message("The print changed. Reopen Printer details to select the current job.")
            return
        if not self.inspector:
            self.inspector = Inspector(self)
        self.inspector.open_current(pick, state.d, self.secrets.get(pick.uid, ""))
        self.inspector.show()
        self.inspector.raise_()

    def open_code(self, path=None):
        from .inspector import Inspector, choose_file

        path = path if isinstance(path, str) else choose_file(self)
        if not path:
            return
        if not self.inspector:
            self.inspector = Inspector(self)
        self.inspector.open_file(path)
        self.inspector.show()
        self.inspector.raise_()

    def dragEnterEvent(self, event):
        from .inspector import dropped

        if dropped(event.mimeData()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        from .inspector import dropped

        path = dropped(event.mimeData())
        if path:
            event.acceptProposedAction()
            self.open_code(path)

    def ip_connect(self, address=""):
        if not self.demo and not self.offline:
            self.choose(PRIMARY, quick=True, prefill=address if isinstance(address, str) else "")

    def choose(self, model, d=None, *, quick=False, prefill="", suggested=""):
        dialog = Edit(self, model, d, quick=quick, prefill=prefill)
        if suggested:
            dialog.name.setText(suggested)
            dialog.suggested = suggested
        if self.open_dialog(dialog) and dialog.result_data:
            op, *args = dialog.result_data
            if op == "remove":
                self.remove(args[0].uid, confirmed=True)
            elif op == "existing":
                uid = args[0]
                if uid in self.states and (self.states[uid].locked or uid in self.moves):
                    self.edit(uid)
                else:
                    self.focus_camera(uid)
            else:
                self.keep(*args)

    def edit(self, uid):
        d = self.states[uid].d
        if d.adapter == "identify":
            self.find_model(d.hint, d)
        else:
            self.choose(d.model, d)

    def pick(self, uid=None):
        if self.demo:
            return
        dlg = Models(self, allow_ip=not uid)
        if not self.open_dialog(dlg):
            return
        if dlg.finder:
            self.find_model(dlg.search.text().strip(), self.states[uid].d if uid in self.states else None)
        elif dlg.by_ip:
            self.ip_connect(dlg.address)
        elif dlg.model:
            self.choose(dlg.model, self.states[uid].d if uid in self.states else None)

    def validate_unique(self, d):
        if any(s.uid != d.uid and same_endpoint(s, d) for s in self.wall.devices):
            raise ValueError("This connection already has a tile. Edit it on the wall.")

    def keep(self, d, secret, persist):
        if self.offline:
            return
        try:
            self.validate_unique(d)
        except ValueError as ex:
            self.message(str(ex), 12)
            return
        old = self.states.get(d.uid)
        if self.store.readonly:
            persist = False
        chosen = self.store.vault.keep(d, secret, persist)
        if secret and persist and not chosen.saved:
            self.message("Secure storage unavailable. The key will only be used this session.", 13)
        if (
            old
            and (not old.d.same_secret_target(chosen) or (old.d.saved and not chosen.saved))
            and not self.store.readonly
            and not self.store.vault.remove(old.d, clear_session=not old.d.same_secret_target(d))
        ):
            self.message("Check your system credential store to remove the previous key.", 12)
        self.wall.set_device(chosen)
        if old:
            self.media.stop(d.uid, "Printer settings changed")
        if old and not old.d.same_secret_target(chosen):
            self.media.last.pop(d.uid, None)
            self.reset_history(d.uid)
        elif old and (old.d.camera_slot, old.d.camera, old.d.video) != (
            chosen.camera_slot,
            chosen.camera,
            chosen.video,
        ):
            self.activity.new_angle(d.uid)
        self.secrets[d.uid] = secret
        self.moves.pop(d.uid, None)
        if chosen.serial or (old and old.d.ip != chosen.ip):
            self.flash_ids.pop(chosen.uid, None)
        self.connect_device(chosen)
        self.save()
        self.page = self.wall.devices.index(chosen) // self.capacity
        self.zoom = None
        self.layout_wall(force=True)

    def remove(self, uid, confirmed=False):
        if not confirmed and not confirm(
            self,
            "Remove this printer?",
            "Delete its saved key and hide it from discovery until you restore removed printers.",
            "Remove",
        ):
            return
        d = self.states[uid].d
        if uid in self.workers:
            self.workers.pop(uid).stop()
        if not self.store.readonly and not self.store.vault.remove(d):
            self.message("Check your system credential store to remove the previous key.")
        self.wall.forget(d)
        self.media.stop(uid, "Printer removed")
        self.media.last.pop(uid, None)
        self.reset_history(uid)
        self.secrets.pop(uid, None)
        self.flash_ids.pop(uid, None)
        self.moves.pop(uid, None)
        self.states.pop(uid, None)
        self.save()
        self.layout_wall(force=True)

    def reconnect(self, uid):
        d = self.states[uid].d
        if self.states[uid].locked or not d.ready(self.secrets.get(uid, "")):
            self.edit(uid)
            return
        self.connect_device(d)
        self.layout_wall(force=True)

    def set_angle(self, uid, slot):
        old = self.states.get(uid)
        if self.demo or self.offline or not old or slot == old.d.camera_slot:
            return
        if slot and slot not in dict(old.angles):
            self.message("Camera list changed. Reopen the camera menu.")
            return
        d = replace(old.d, camera_slot=slot).validation(mirror.WINDOWS)
        self.activity.new_angle(uid)
        self.media.stop(uid, "Camera angle changed")
        self.activity.record(uid, "angle", time.monotonic(), datetime.now())
        self.wall.set_device(d)
        self.connect_device(d)
        # Keep recent telemetry with its actual original timestamp, never
        # a picture from the previous angle.
        state = self.states[uid]
        state.job, state.updated, state.status_error = old.job, old.updated, old.status_error
        state.angles = old.angles
        self.save()
        self.layout_wall(force=True)

    def connect_device(self, d):
        if d.uid in self.workers:
            self.workers.pop(d.uid).stop()
        state = State(d)
        self.states[d.uid] = state
        key = self.secrets.get(d.uid, "")
        if not d.ready(key):
            state.locked = d.access_label + " needed" if d.link.required else "Confirm this printer"
            return
        if self.offline:
            return
        if d.adapter != "mirror":
            worker = Monitor(d, key)
            self.workers[d.uid] = worker
            worker.start()

    def on_discovery(self, found):
        try:
            event, d = self.wall.discover(found, {uid for uid, key in self.secrets.items() if key})
        except ValueError:
            return
        if d is not None:
            self.sightings[d.uid] = time.monotonic()
            if (
                found.flash_serial
                and not d.serial
                and found.identity == d.identity
                and d.ip == found.ip
                and d.adapter == "flash"
                and d.model == found.model
                and d.port == found.port
            ):
                self.flash_ids[d.uid] = found.flash_serial
        if event == "known" and d.uid in self.moves and d.identity and found.identity == d.identity:
            self.moves.pop(d.uid, None)
        if event in ("added", "upgraded"):
            self.activity.record(
                d.uid, "found" if event == "added" else "identified", time.monotonic(), datetime.now()
            )
            self.secrets.pop(d.uid, None)
            self.connect_device(d)
            if d.hint:
                self.assistant.request(d.hint)
            self.save()
            self.layout_wall(force=True)
            if self.pages > 1 and not self.demo:
                self.message(f"{d.name} appeared on page {self.wall.devices.index(d) // self.capacity + 1}")
        elif event == "identified":
            self.states[d.uid].d = d
            self.save()
        elif event == "moved":
            self.flash_ids.pop(d.uid, None)
            if self.moves.get(d.uid) != found.ip:
                self.moves[d.uid] = found.ip
                self.activity.record(d.uid, "moved", time.monotonic(), datetime.now())
                self.message(f"{d.name} has a new address. Review it in printer settings.", 12)
        elif event == "limit":
            self.message("Automatic setup limit reached. You can still add printers by address.")

    def tick(self):
        now = time.monotonic()
        if not self.demo:
            for name in self.assistant.drain():
                result = self.assistant.results.get(name)
                if result and result.facts and any(d.hint == name for d in self.wall.devices):
                    self.message(
                        "Model details found for "
                        + result.facts.name
                        + ". Open the printer menu to review.",
                        9,
                    )
        if not self.has_modal() or (
            self.scan_dialog
            and QApplication.activeModalWidget() is self.scan_dialog
            and QApplication.activePopupWidget() is None
        ):
            for _ in range(8):
                try:
                    epoch, item = self.received.get_nowait()
                except queue.Empty:
                    break
                if epoch != self.scan_epoch:
                    continue
                if isinstance(item, str):
                    if item not in self.warnings:
                        self.warnings.add(item)
                        self.message(item, 12)
                else:
                    self.on_discovery(item)
        for uid, worker in self.workers.items():
            events = worker.drain()
            if events:
                state = self.states[uid]
                if events.get("pin") and state.d.pin != events["pin"]:
                    state.d = replace(state.d, pin=events["pin"])
                    self.wall.set_device(state.d)
                    self.save()
                state.update(events)
        if self.media.live and not self.media.closing:
            self.media.tick(now)
        if self.demo and now - self.loading >= 1:
            self.loading = now
            demo.update(self.samples, int(now) % 120)
        if (
            self.layout_options.cycle_seconds
            and now >= self.next_page
            and not self.has_modal()
            and self.pages > 1
            and not self.zoom
        ):
            self.change_page(1)
        self.layout_wall()
        if now - self.last_mirror >= 0.8:
            handles = {}
            for tile in self.tiles:
                d = tile.state.d
                if d.adapter == "mirror":
                    if d.profile.vendor not in handles:
                        handles[d.profile.vendor] = mirror.windows(d.profile.vendor)
                    choices = handles[d.profile.vendor]
                    main = choices.get(d.source)
                    tile.sync_mirror(main, mirror.video_window(d.profile.vendor, main, choices))
            self.last_mirror = now
        for tile in self.tiles:
            tile.refresh(now)
        if self.mini:
            self.mini.refresh(now)
        if now - self.last < 0.5:
            return
        self.last = now
        self.observe(now)
        if now > self.message_until:
            self.notice.hide()
        n = len(self.current)
        if self.demo:
            self.count.setText("DEMO")
            self.info.setText("  Simulated cameras and jobs")
        else:
            live = sum(s.health(now) == "Current" for s in self.current)
            printing = sum(bool(s.recent_job(now) and s.job.state == "Printing") for s in self.current)
            setup = sum(bool(s.locked) for s in self.current)
            looking = bool(self.scan and now - self.scanning_since < 14)
            self.count.setText(f"{n} printer" + ("s" if n != 1 else "") if n else "Local network")
            chunks = []
            if n:
                chunks += [f"{live} live", f"{printing} printing"]
                mirrored = sum(s.d.adapter == "mirror" for s in self.current)
                if mirrored:
                    chunks.append(f"{mirrored} slicer view" + ("s" if mirrored > 1 else ""))
                if setup:
                    chunks.append(f"{setup} to connect")
            chunks.append(
                "Searching…"
                if looking
                else "Discovery limited"
                if self.warnings
                else "Discovery on"
                if self.scan
                else "Discovery off"
            )
            self.info.setText("  " + "   ·   ".join(chunks))
            if not n:
                self.empty_hint.setText(
                    "Searching your local network. Compatible cameras appear here automatically."
                    if looking
                    else "Connect to the same network as your printers. Choose a model to add one by address, or explore a simulated workshop."
                    if self.scan
                    else "Turn on Discovery for automatic setup, or choose a model to connect by address."
                )

    def closeEvent(self, event):
        if self.media.wait_on_close():
            event.ignore()
            return
        self.desktop.close()
        self.flash_ids.clear()
        self.assistant.consent(False)
        if self.mini:
            self.mini.close()
        if self.inspector:
            self.inspector.close()
        self.timer.stop()
        if self.scan:
            self.scan.stop()
        for worker in self.workers.values():
            worker.stop()
        for tile in self.tiles:
            tile.retire()
        self.tiles.clear()
        super().closeEvent(event)


def application():
    app = QApplication.instance() or QApplication(["PrintCam Station"])
    app.setApplicationName("PrintCam Station")
    app.setDesktopFileName("printcam-station")
    app.setStyle("Fusion")
    for path in (ROOT / "assets" / "fonts").glob("*.ttf"):
        QFontDatabase.addApplicationFont(str(path))
    font = QFont()
    font.setFamilies(["Inter", "Segoe UI", "Helvetica Neue", "DejaVu Sans"])
    font.setPixelSize(14)
    app.setFont(font)
    return app
