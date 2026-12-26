"""Session activity, active problems and desktop delivery controls."""

import time
from datetime import datetime

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QCheckBox, QComboBox, QWidget

from . import notification
from .activity import CAMERA_GRACE, HINTS, HISTORY_LIMIT, SEVERITY, STATUS_GRACE, TITLES
from .alerts import AlertOptions
from .dialogs import confirm
from .widgets import CutLabel, Dialog, badge, button, col, glyph, label, panel, recolor, row


def time_picker(name, minute):
    control = QComboBox()
    control.setAccessibleName(name)
    for i in range(0, 1440, 15):
        control.addItem(f"{i // 60:02}:{i % 60:02}", i)
    control.setCurrentIndex(control.findData(minute))
    return control


def wipe(layout):
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget:
            widget.hide()
            widget.deleteLater()


class ActivityCenter(Dialog):
    PAGE = 15

    def __init__(self, owner):
        super().__init__(owner, "Activity", 636, 688)
        self.log = owner.timeline
        self.target = None
        self.section = -1
        self.page = 0
        self.anchor = 0
        self.key = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.filter = None
        self.log.acknowledge()
        self.head.addWidget(
            label("SIMULATION" if owner.demo else "THIS SESSION", 12, True, "muted", mono=True)
        )
        nav = row(gap=8)
        self.tabs = []
        for i, (name, icon) in enumerate(
            (("Overview", "activity"), ("History", "history"), ("Alerts", "bell"))
        ):
            tab = button(name, lambda checked=False, index=i: self.select(index), "", icon)
            tab.setCheckable(True)
            self.tabs.append(tab)
            nav.addWidget(tab, 1)
        self.body.insertLayout(1, nav)
        self.top = QWidget()
        self.stats = []
        stats = row(self.top, gap=9)
        for text, color in (("Printing", "good"), ("Live feeds", "accent"), ("Needs attention", "warn")):
            box = panel()
            body = col(box, gap=3, margin=(14, 11, 14, 12))
            count = label("0", 25, True, color, mono=True)
            body.addWidget(count)
            body.addWidget(label(text, 13, True, "muted"))
            self.stats.append(count)
            stats.addWidget(box, 1)
        self.content.addWidget(self.top)
        self.filters = QWidget()
        tools = row(self.filters, gap=6)
        self.filter = QComboBox()
        self.filter.setAccessibleName("Show activity for printer")
        self.filter.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.filter.addItem("All printers", "")
        for i, state in enumerate(owner.current, 1):
            self.filter.addItem(f"{i:02}   {state.d.name}", state.d.uid)
        self.filter.currentIndexChanged.connect(self.first_page)
        tools.addWidget(self.filter, 1)
        self.clear = button("Clear history", self.erase, "quiet", "trash")
        tools.addWidget(self.clear)
        self.content.addWidget(self.filters)
        self.groups = QWidget()
        self.listing = col(self.groups, gap=10)
        self.content.addWidget(self.groups)
        self.make_alerts()
        self.foot = CutLabel(12, role="muted")
        self.foot.setMinimumWidth(94)
        self.prev = button("", lambda: self.step(-1), "icon", "left", "Newer updates")
        self.pager = label("", 13, True)
        self.next = button("", lambda: self.step(1), "icon", "right", "Older updates")
        self.actions.addWidget(self.foot, 1)
        for w in (self.prev, self.pager, self.next):
            self.actions.addWidget(w)
        self.close_btn = button("Close", self.reject)
        self.actions.addWidget(self.close_btn)
        self.save = button("Save alerts", self.apply_options, "primary", "check")
        self.actions.addWidget(self.save)
        self.select(0)
        self.timer.start(900)

    def select(self, index):
        self.section = index
        self.top.setVisible(index == 0)
        self.filters.setVisible(index == 1)
        self.groups.setVisible(index != 2)
        self.alerts.setVisible(index == 2)
        for i, tab in enumerate(self.tabs):
            tab.setChecked(i == index)
            tab.setProperty("role", "primary" if i == index else "")
            tab.style().unpolish(tab)
            tab.style().polish(tab)
        self.save.setVisible(index == 2 and self.enabled.isEnabled())
        self.close_btn.setText("Cancel" if not self.save.isHidden() else "Close")
        self.first_page()
        recolor(self, self.t)

    def first_page(self, *_):
        self.page = self.anchor = 0
        self.key = None
        self.scroll.verticalScrollBar().setValue(0)
        self.refresh()

    def step(self, delta):
        if self.page == 0:
            self.anchor = self.log.sequence
        self.page = max(0, self.page + delta)
        if self.page == 0:
            self.anchor = 0
        self.refresh()
        self.scroll.verticalScrollBar().setValue(0)

    def erase(self):
        if confirm(
            self,
            "Clear this session’s history?",
            "This clears activity for all printers. Current issues and live readings stay visible.",
            "Clear history",
        ):
            self.log.clear()
            self.first_page()

    def jump(self, uid, action):
        self.target = action, uid
        self.accept()

    def event_row(self, uid, kind, event=None):
        box = panel()
        line = row(box, 12, (13, 12, 10, 12))
        ink, icon = SEVERITY.get(kind, ("muted", "lan"))
        line.addWidget(badge(glyph(icon, getattr(self.t, ink), 21)))
        stack = col(gap=3)
        title = CutLabel(14, True)
        index, name = self.identities[uid]
        title.setText(f"{index:02}   {name}")
        stack.addWidget(title)
        stack.addWidget(label(TITLES[kind], 13, True, ink, True))
        if not event:
            stack.addWidget(label(HINTS[kind], 13, False, "muted", True))
        line.addLayout(stack, 1)
        if event:
            same_day = event.when.date() == datetime.now().date()
            clock = event.when.strftime("%H:%M:%S" if same_day else "%d %b  %H:%M")
            line.addWidget(label(clock, 12, False, "muted", mono=True))
        action = (
            "edit"
            if not event
            and kind in ("access", "identify", "moved", "camera_missing", "status_missing")
            and not self.owner.demo
            else "view"
        )
        if event:
            go = button("", lambda: self.jump(uid, action), "icon", "right", f"View printer {index:02}")
        elif action == "edit":
            go = button("Review", lambda: self.jump(uid, action), "small", "settings", size=15)
        else:
            go = button("View", lambda: self.jump(uid, action), "small", "expand", size=15)
        go.setAccessibleName(("Review " if action == "edit" else "View ") + name)
        line.addWidget(go)
        self.listing.addWidget(box)

    def message(self, icon, title, caption, ink="accent"):
        box = panel()
        inner = col(box, 9, (24, 23, 24, 24))
        inner.addWidget(badge(glyph(icon, getattr(self.t, ink), 32)), alignment=Qt.AlignHCenter)
        inner.addWidget(label(title, 17, True), alignment=Qt.AlignHCenter)
        msg = label(caption, 13, False, "muted", True)
        msg.setAlignment(Qt.AlignCenter)
        inner.addWidget(msg)
        self.listing.addWidget(box)

    def refresh(self):
        main = self.owner
        log = self.log
        log.acknowledge()
        self.identities = {s.d.uid: (i, s.d.name) for i, s in enumerate(main.current, 1)}
        seq = self.anchor or log.sequence
        key = (
            self.section,
            seq,
            self.page,
            self.filter.currentData(),
            tuple(log.issues.items()),
            len(log.events),
        )
        if self.section == 0:
            n = time.monotonic()
            self.stats[0].setText(
                str(sum(1 for s in main.current if s.recent_job(n) and s.job.state == "Printing"))
            )
            self.stats[1].setText(str(sum(1 for s in main.current if s.health(n) == "Current")))
            self.stats[2].setText(str(len(log.issues)))
        if self.key == key:
            return
        self.key = key
        for w in (self.prev, self.next, self.pager):
            w.hide()
        if self.section == 2:
            self.foot.setText("Demo only" if main.demo or main.offline else "Saved on this computer")
            return
        wipe(self.listing)
        events = [e for e in log.events if e.uid in self.identities and e.seq <= seq]
        if self.section == 1:
            self.clear.setEnabled(bool(log.events))
            uid = self.filter.currentData()
            if uid:
                events = [e for e in events if e.uid == uid]
            if not events:
                self.message(
                    "history",
                    "No activity yet",
                    "Printer updates will appear here while PrintCam Station is open.",
                )
            pages = max(1, (len(events) + self.PAGE - 1) // self.PAGE)
            self.page = min(self.page, pages - 1)
            for w in (self.prev, self.next, self.pager):
                w.setVisible(pages > 1)
            self.prev.setEnabled(self.page > 0)
            self.next.setEnabled(self.page + 1 < pages)
            self.pager.setText(f"{self.page + 1} / {pages}")
            self.foot.setText(f"{len(events)} of {HISTORY_LIMIT} updates   ·   Cleared on exit")
            for event in events[self.page * self.PAGE : (self.page + 1) * self.PAGE]:
                self.event_row(event.uid, event.kind, event)
        else:
            if not self.identities:
                self.message(
                    "print",
                    "No printers yet",
                    "Add your first printer to see its live status and connection history.",
                )
            elif log.issues:
                self.listing.addWidget(label("Needs attention", 15, True))
                for uid in self.identities:
                    for kind in log.issues.get(uid, ()):
                        self.event_row(uid, kind)
            else:
                self.message(
                    "success",
                    "No current alerts",
                    "Print and camera changes appear below as they happen.",
                    "good",
                )
            if events:
                self.listing.addWidget(label("Latest activity", 15, True))
                for event in events[:3]:
                    self.event_row(event.uid, event.kind, event)
            self.foot.setText("Simulated activity only" if main.demo else "Session history stays in memory")
        recolor(self.groups, self.t)

    def make_alerts(self):
        self.alerts = QWidget()
        self.content.addWidget(self.alerts)
        body = col(self.alerts, gap=12)
        pref = self.owner.wall.alerts
        demo = self.owner.demo or self.owner.offline
        self.available = not demo and notification.supported()
        box = panel()
        main = col(box, 7, 15)
        self.enabled = QCheckBox("Show desktop notifications")
        self.enabled.setChecked(pref.enabled)
        self.enabled.setEnabled(self.available or (not demo and pref.enabled))
        main.addWidget(self.enabled)
        main.addWidget(
            label(
                "Notifications use the tile number only. Names, file paths and images stay off your lock screen.",
                13,
                False,
                "muted",
                True,
            )
        )
        if demo or not self.available:
            text = (
                "Leave the demo to set up alerts."
                if demo
                else (
                    "Desktop notifications are unavailable in this session. Activity still works while the app is open."
                )
            )
            main.addWidget(label(text, 13, True, "warn", True))
        body.addWidget(box)
        self.more = panel()
        choices = col(self.more, 9, 15)
        choices.addWidget(label("Notify me when", 14, True))
        self.flags = []
        for text, on in (
            ("The printer reports a completed print", pref.finish),
            ("A print pauses, fails, cancels or needs attention", pref.attention),
            ("A connection drops or the picture stops changing", pref.connection),
        ):
            option = QCheckBox(text)
            option.setChecked(on)
            self.flags.append(option)
            choices.addWidget(option)
        choices.addWidget(
            label(
                f"After detecting a loss, PrintCam waits {CAMERA_GRACE} seconds for video or {STATUS_GRACE} seconds for status to recover. Identical images only count after two minutes of printing.",
                13,
                False,
                "muted",
                True,
            )
        )
        body.addWidget(self.more)
        self.night = panel()
        hours = col(self.night, 8, 15)
        self.quiet = QCheckBox("Quiet hours")
        self.quiet.setChecked(pref.quiet)
        hours.addWidget(self.quiet)
        self.times = QWidget()
        times = row(self.times)
        times.addWidget(label("From", 13, True))
        self.start = time_picker("Quiet hours start", pref.start)
        self.end = time_picker("Quiet hours end", pref.end)
        times.addWidget(self.start, 1)
        times.addWidget(label("to", 13, True))
        times.addWidget(self.end, 1)
        times.addWidget(label("Local time", 13, False, "muted"))
        hours.addWidget(self.times)
        body.addWidget(self.night)
        self.summary = label("", 13, False, "muted", True)
        body.addWidget(self.summary)
        for control in (self.quiet, self.enabled, *self.flags):
            control.toggled.connect(self.describe)
        for picker in (self.start, self.end):
            picker.currentIndexChanged.connect(self.describe)
        self.describe()

    def options(self):
        return AlertOptions(
            self.enabled.isChecked(),
            *(option.isChecked() for option in self.flags),
            self.quiet.isChecked(),
            self.start.currentData(),
            self.end.currentData(),
        )

    def describe(self, *_):
        pref = self.options()
        for w in (self.more, self.night):
            w.setEnabled(pref.enabled and self.available)
        self.times.setEnabled(pref.quiet)
        if not pref.enabled:
            text = "Desktop alerts are off. Activity stays available in the app."
        elif not (pref.finish or pref.attention or pref.connection):
            text = "No alerts selected. Choose at least one type to receive notifications."
        elif pref.quiet and pref.start == pref.end:
            text = "Equal start and end times silence all desktop notifications."
        else:
            text = "Keep PrintCam Station open to receive alerts. Your system notification settings also apply."
        self.summary.setText(text)

    def apply_options(self):
        self.owner.set_alerts(self.options())
        self.accept()

    def done(self, result):
        self.timer.stop()
        self.log.acknowledge()
        super().done(result)
