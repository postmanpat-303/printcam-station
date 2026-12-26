"""Live per-printer details and privacy-preserving support tools."""

import time
from datetime import datetime

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QProgressBar

from .devices import expected_video
from .diagnostics import advice, checks, duration, eta, sanitized_report, temp
from .livefile import selection
from .trends import Trends
from .widgets import CutLabel, Dialog, badge, button, col, glyph, label, panel, row


class Details(Dialog):
    def __init__(self, owner, uid):
        super().__init__(owner, "Printer details", 666, 740)
        self.target = None
        self.uid = uid
        self.state = next(s for s in owner.current if s.d.uid == uid)
        self.t = owner.theme
        self.copied = 0
        self.demo = owner.demo
        d = self.state.d
        self.head.addWidget(label("SIMULATION" if self.demo else d.link.label, 13, True, "muted"))
        self.device = CutLabel(19, True)
        self.device.setText(d.name)
        self.status = label("", 13, True, "accent")
        info = panel()
        summary = col(info, gap=5, margin=(15, 13, 15, 12))
        title = row()
        title.addWidget(self.device, 1)
        title.addWidget(self.status)
        summary.addLayout(title)
        self.filename = CutLabel(14, False, "muted")
        self.pct = label("", 15, True, "accent", mono=True)
        job = row()
        job.addWidget(self.filename, 1)
        self.slice = button(
            "Load G-code",
            lambda: self.take("slice"),
            "small",
            "layers",
            "Read this print from the local server for a layer preview. Up to 128 MiB, in memory only.",
        )
        job.addWidget(self.slice)
        job.addWidget(self.pct)
        summary.addLayout(job)
        self.progress = QProgressBar()
        self.progress.setFixedHeight(5)
        self.progress.setRange(0, 1000)
        self.progress.setTextVisible(False)
        self.progress.setAccessibleName("Print progress")
        summary.addWidget(self.progress)
        self.timing = label("", 13, True, "", True)
        self.extra = label("", 13, False, "muted", True)
        summary.addWidget(self.timing)
        summary.addWidget(self.extra)
        self.content.addWidget(info)
        self.temps = panel()
        thermal = col(self.temps, gap=5, margin=(15, 12, 15, 13))
        titles = row(gap=8)
        titles.addWidget(badge(glyph("temp", self.t.muted, 18)))
        titles.addWidget(label("Temperatures", 15, True))
        titles.addStretch()
        self.nozzle = label("", 13, True, "accent")
        self.bed = label("", 13, True, "secondary")
        titles.addWidget(self.nozzle)
        titles.addSpacing(8)
        titles.addWidget(self.bed)
        thermal.addLayout(titles)
        self.readout = CutLabel(12, False, "muted")
        self.chart = Trends(self.t, self.readout)
        thermal.addWidget(self.chart)
        thermal.addWidget(self.readout)
        self.tools = label("", 13, False, "muted", True)
        thermal.addWidget(self.tools)
        self.content.addWidget(self.temps)
        channels = row(gap=10)
        self.rows = []
        for title, symbol in (("Camera", "cam"), ("Print status", "layers")):
            box = panel()
            inner = col(box, gap=6, margin=(14, 11, 14, 12))
            line = row(gap=8)
            line.addWidget(badge(glyph(symbol, self.t.muted, 17)))
            line.addWidget(label(title, 13, True, "muted"), 1)
            status = label("", 13, True)
            line.addWidget(status)
            inner.addLayout(line)
            note = CutLabel(13)
            inner.addWidget(note)
            self.rows.append((status, note))
            channels.addWidget(box, 1)
        self.content.addLayout(channels)
        self.tip = label("", 14, False, "muted", True)
        self.content.addWidget(self.tip)
        self.summary = label("", 13, False, "muted", True)
        self.content.addWidget(self.summary)
        self.copy = button(
            "Copy diagnostics",
            self.copy_summary,
            "quiet",
            "copy",
            "Copies the app version, system family, profile, connection type, state and retry counts only.",
            16,
        )
        self.copy.setVisible(not self.demo)
        self.actions.addWidget(self.copy)
        self.actions.addStretch()
        self.capture = button(
            "", lambda: self.take("capture"), "icon", "video", "Photo and time-lapse  ·  Ctrl+S"
        )
        self.actions.addWidget(self.capture)
        self.capture.setVisible(not self.demo and not owner.offline and expected_video(d))
        self.retry = button("Reconnect", lambda: self.take("reconnect"), "", "retry")
        self.edit = button("Settings", lambda: self.take("edit"), "", "settings")
        self.actions.addWidget(self.retry)
        self.actions.addWidget(self.edit)
        self.edit.setVisible(not self.demo)
        self.actions.addWidget(button("Close", self.reject, "primary"))
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.refresh()
        self.desired.setHeight(446 if self.temps.isHidden() else 692)
        self.timer.start(900)

    def take(self, action):
        self.target = action
        self.accept()

    def copy_summary(self):
        if self.demo:
            return
        QApplication.clipboard().setText(sanitized_report(self.state, time.monotonic()))
        self.copied = time.monotonic() + 7
        self.refresh()

    def refresh(self):
        now = time.monotonic()
        state = self.state
        d = state.d
        job = state.recent_job(now)
        self.selected = (
            None if self.demo or self.owner.offline or d.uid in self.owner.moves else selection(state, now)
        )
        self.slice.setVisible(self.demo or self.selected is not None)
        if self.demo:
            self.slice.setText("Demo layers")
            self.slice.setAccessibleName("View simulated layers")
            self.slice.setToolTip("Try the layer viewer without opening a file")
        channels = checks(state, now)
        for (status, note), item in zip(self.rows, channels, strict=True):
            if status.text() != item.status:
                status.setText(item.status)
                status.setStyleSheet("color:" + getattr(self.t, item.tone))
            note.setText(item.caption)
        self.retry.setVisible(
            not self.demo and not state.locked and d.adapter not in {"identify", "mirror"}
        )
        self.status.setText(job.state if job else "Review setup" if state.locked else d.link.label)
        name = job.name if job and job.name else d.model if d.name != d.model else ""
        self.filename.setText(name)
        pc = job.pct if job else None
        self.filename.setVisible(bool(name) or pc is not None)
        self.pct.setVisible(pc is not None)
        self.pct.setText(f"{pc:g}%" if pc is not None else "")
        self.progress.setVisible(pc is not None)
        self.progress.setValue(round(pc * 10) if pc is not None else 0)
        times = []
        extra = []
        if job:
            if job.layer is not None:
                times.append(f"Layer {job.layer}" + (f" / {job.layers}" if job.layers else ""))
            if job.elapsed is not None:
                times.append(duration(job.elapsed) + " printed")
            if job.duration:
                times.append(("~" if job.estimated else "") + job.duration + " left")
            finish = eta(job, now, datetime.now(), state.updated)
            if finish:
                times.append("ETA " + finish)
            for title, v in (("Speed", job.speed_factor), ("Flow", job.flow_factor), ("Fan", job.fan)):
                if v is not None:
                    extra.append(f"{title} {v:g}%")
            if job.filament_mm is not None:
                extra.append(f"{job.filament_mm / 1000:.2f} m used")
        for control, values in ((self.timing, times), (self.extra, extra)):
            control.setText("   ·   ".join(values))
            control.setVisible(bool(values))
        watch = self.owner.timeline.watches.get(self.uid)
        samples = watch.samples if watch else ()
        self.chart.sync(samples, now)
        current = job and (job.nozzle is not None or job.bed is not None)
        history = any(s.nozzle is not None or s.bed is not None for s in self.chart.data)
        self.temps.setVisible(bool(current or history))
        nozzle = "Nozzle" if not job or job.tool is None else f"Nozzle {job.tool}"
        self.nozzle.setText(
            nozzle + "  " + temp(job.nozzle, job.nozzle_target) if job and job.nozzle is not None else ""
        )
        self.bed.setText("Bed  " + temp(job.bed, job.bed_target) if job and job.bed is not None else "")
        tools = job.heaters if job and len(job.heaters) > 1 else ()
        tool_line = [f"N{h.number}  {temp(h.actual, h.target)}" for h in tools]
        self.tools.setText("    ·    ".join(tool_line))
        self.tools.setVisible(bool(tools))
        tip = advice(state, now, self.uid in self.owner.moves)
        self.tip.setText(tip)
        self.tip.setVisible(bool(tip) and not self.demo)
        if self.demo:
            detail = "This preview uses simulated prints and temperatures."
        elif self.copied > now:
            detail = "Diagnostics copied. Addresses, names, files, images and keys were left out."
        else:
            detail = "Diagnostics include your profile and connection status. Addresses, personal labels, files, images and keys stay private."
        if self.summary.text() != detail:
            self.summary.setText(detail)
            self.summary.setStyleSheet("color:" + (self.t.good if self.copied > now else self.t.muted))

    def done(self, result):
        self.timer.stop()
        super().done(result)
