"""Live discovery results and optional lookup controls."""

import time

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QCheckBox, QListWidget, QListWidgetItem

from .widgets import Dialog, badge, button, glyph, label, row


class Scan(Dialog):
    """Keep receiving announcements while the discovery window is visible."""

    def __init__(self, owner):
        from .finder import DISCLOSURE

        super().__init__(owner, "Discovery", 634, 710)
        self.target = None
        self.snapshot = None
        self.head.addWidget(badge(glyph("scan", self.t.accent, 20)))
        self.mode = label("", 13, True, "accent")
        self.head.addWidget(self.mode)
        self.enabled = QCheckBox("Find printers automatically on this network")
        self.enabled.setChecked(owner.wall.scan)
        self.content.addWidget(self.enabled)
        self.content.addWidget(
            label(
                "Compatible cameras join the wall as printers announce themselves. Protected printers wait for your permission.",
                13,
                False,
                "muted",
                True,
            )
        )
        header = row()
        self.title = label("Seen this session", 15, True)
        header.addWidget(self.title, 1)
        self.again = button(
            "Refresh", self.restart, "small", "retry", "Listen for fresh printer announcements", 15
        )
        header.addWidget(self.again)
        self.content.addLayout(header)
        self.results = QListWidget()
        self.results.setAccessibleName("Printers seen on this network")
        self.results.setIconSize(QSize(21, 21))
        self.results.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.results.setUniformItemSizes(True)
        self.results.setFixedHeight(181)
        self.results.currentItemChanged.connect(self.selection)
        self.results.itemDoubleClicked.connect(lambda _: self.visit())
        self.content.addWidget(self.results)
        self.waiting = label("", 14, False, "muted", True)
        self.waiting.setMinimumHeight(72)
        self.waiting.setAlignment(Qt.AlignCenter)
        self.content.addWidget(self.waiting)
        self.problems = label("", 13, False, "warn", True)
        self.content.addWidget(self.problems)
        self.actions_row = row()
        self.ip = button("Connect by IP", self.connect_ip, "small", "lan", size=16)
        self.actions_row.addWidget(self.ip)
        self.actions_row.addStretch()
        self.open = button("View", self.visit, "small", "right", size=16)
        self.actions_row.addWidget(self.open)
        self.content.addLayout(self.actions_row)
        self.content.addWidget(
            label(
                "Local announcements include Klipper, OctoPrint, PrusaLink, Snapmaker, Bambu Lab, Anycubic, Flashforge, Creality, UltiMaker and SDCP 3. No IP range scanning.",
                12,
                False,
                "muted",
                True,
            )
        )
        self.lookup = QCheckBox("Check online for new printer models")
        self.lookup.setChecked(owner.wall.lookup is True)
        self.content.addWidget(self.lookup)
        self.content.addWidget(label(DISCLOSURE, 13, False, "muted", True))
        self.restore = QCheckBox("Show removed printers again")
        self.restore.setEnabled(bool(owner.wall.hidden))
        self.restore.setVisible(bool(owner.wall.hidden))
        self.content.addWidget(self.restore)
        self.actions.addStretch()
        self.cancel = button("Cancel", self.reject)
        self.actions.addWidget(self.cancel)
        self.go = button("Done", self.apply, "primary", "check")
        self.actions.addWidget(self.go)
        for option in (self.enabled, self.lookup, self.restore):
            option.toggled.connect(self.update_controls)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh_list)
        self.timer.start(850)
        self.refresh_list()

    def dirty(self):
        return (
            self.enabled.isChecked() != self.owner.wall.scan
            or self.lookup.isChecked() != (self.owner.wall.lookup is True)
            or self.restore.isChecked()
        )

    def update_controls(self, *_):
        pending = self.dirty()
        self.go.setText(
            "Save and find"
            if pending
            and self.enabled.isChecked()
            and (not self.owner.wall.scan or self.restore.isChecked())
            else "Save"
            if pending
            else "Done"
        )
        self.cancel.setVisible(pending)
        self.again.setEnabled(
            bool(
                self.owner.wall.scan
                and not pending
                and not self.owner.offline
                and time.monotonic() - self.owner.scanning_since >= 4
            )
        )
        self.ip.setEnabled(not pending)
        self.selection()

    def selection(self, *_):
        uid = self.selected()
        self.open.setVisible(bool(uid))
        if not uid:
            return
        action = self.action(uid)
        self.open.setEnabled(not self.dirty())
        self.open.setText(
            "Review address"
            if uid in self.owner.moves
            else "Set up"
            if action == "edit"
            else "View printer"
        )
        self.open.setAccessibleName(self.open.text() + " " + self.owner.states[uid].d.name)

    def action(self, uid):
        state = self.owner.states[uid]
        return "edit" if state.locked or uid in self.owner.moves else "view"

    def selected(self):
        item = self.results.currentItem()
        uid = item.data(Qt.UserRole) if item else None
        return uid if uid in self.owner.states else ""

    def visit(self):
        uid = self.selected()
        if uid and not self.dirty():
            self.target = (self.action(uid), uid)
            self.accept()

    def connect_ip(self):
        if not self.dirty():
            self.target = ("ip", "")
            self.accept()

    def restart(self):
        if self.owner.wall.scan and not self.dirty():
            self.owner.restart_scan()
            self.refresh_list()

    def refresh_list(self):
        w = self.owner
        now = time.monotonic()
        starting = w.scan and now - w.scanning_since < 14
        message = "Searching…" if starting else "Listening" if w.scan else "Discovery off"
        self.mode.setText(message)
        rows = []
        for d in w.wall.devices:
            if d.uid not in w.sightings or d.uid not in w.states:
                continue
            state = w.states[d.uid]
            if d.uid in w.moves:
                title, symbol, ink = "New address", "lan", "warn"
            elif state.locked:
                title, symbol, ink = "Setup needed", "lock", "warn"
            elif d.adapter == "mirror":
                title, symbol, ink = "Slicer view", "screen", "muted"
            elif state.health(now) == "Current":
                title, symbol, ink = "Live camera", "cam", "good"
            elif state.recent_job(now):
                title, symbol, ink = "Status connected", "activity", "accent"
            elif now - state.started < 15:
                title, symbol, ink = "Connecting", "wifi", "muted"
            else:
                title, symbol, ink = "Check connection", "lost", "warn"
            address = d.ip + (f":{d.port}" if d.port else "") + d.prefix
            rows.append((d.uid, d.name, d.link.label, address, title, symbol, ink))
        if rows != self.snapshot:
            self.snapshot = rows
            uid = self.selected()
            self.results.blockSignals(True)
            self.results.clear()
            index = 0
            for i, (key, name, service, address, title, symbol, ink) in enumerate(rows):
                picture = QIcon(glyph(symbol, getattr(self.t, ink), 21))
                picture.addPixmap(glyph(symbol, self.t.accent_ink, 21), QIcon.Selected)
                item = QListWidgetItem(picture, f"{name}    ·    {title}\n{service}    ·    {address}")
                item.setData(Qt.UserRole, key)
                self.results.addItem(item)
                if key == uid:
                    index = i
            self.results.blockSignals(False)
            if rows:
                self.results.setCurrentRow(index)
            self.results.setVisible(bool(rows))
            self.waiting.setVisible(not rows)
            self.title.setText(f"Seen this session   ·   {len(rows)}")
        self.waiting.setText(
            "Searching your local network. You can leave this window open or return to your wall."
            if starting
            else "No announcements yet. Check that the printer is on the same network or connect by IP."
            if w.scan
            else "Enable automatic discovery and choose Save and find, or add a printer by IP."
        )
        self.problems.setText("\n".join(sorted(w.warnings)))
        self.problems.setVisible(bool(w.warnings))
        self.update_controls()

    def commit(self):
        w = self.owner
        restart = self.enabled.isChecked() != w.wall.scan or self.restore.isChecked()
        w.wall.scan = self.enabled.isChecked()
        if self.lookup.isChecked() != (w.wall.lookup is True):
            w.set_lookup(self.lookup.isChecked())
        if self.restore.isChecked():
            w.wall.hidden.clear()
            self.restore.setChecked(False)
            self.restore.hide()
        if restart:
            w.restart_scan()
        w.save()
        return restart and w.wall.scan

    def apply(self):
        if self.dirty() and self.commit():
            self.refresh_list()
        else:
            self.accept()

    def done(self, result):
        if result == self.DialogCode.Accepted and self.dirty():
            self.commit()
        self.timer.stop()
        super().done(result)
