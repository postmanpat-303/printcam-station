"""Non-modal local G-code viewer. Printer activity continues independently."""

import queue
import threading
import time
from pathlib import Path

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QCheckBox, QComboBox, QDialog, QFileDialog, QProgressBar, QSlider, QWidget

from .gcode import Report, clock_text, inspect_file
from .printfile import Document, supported
from .widgets import CutLabel, button, col, font, label, panel, recolor, row


def choose_file(parent):
    return QFileDialog.getOpenFileName(
        parent,
        "Inspect a local print file",
        "",
        "Sliced print files (*.gcode *.gc *.gco *.3mf *.gcode.gz *.gc.gz *.gco.gz);;Sliced projects (*.3mf);;G-code (*.gcode *.gc *.gco *.gcode.gz *.gc.gz *.gco.gz)",
    )[0]


def dropped(mime):
    urls = mime.urls()
    if len(urls) == 1 and urls[0].isLocalFile() and not urls[0].host():
        path = urls[0].toLocalFile()
        if supported(path):
            return path
    return ""


def read_task(filename, out, stop, plate=None):
    try:
        result = inspect_file(filename, stop.is_set, out.put, plate=plate, catalog=out.put)
    except InterruptedError:
        return
    except OSError:
        result = "Unable to open the local file. Check file access and try again."
    except (ValueError, OverflowError) as error:
        result = str(error)[:160]
    except Exception:
        result = "Unable to read this file. Try a plain-text G-code export."
    if not stop.is_set():
        out.put(result)


class Traces(QWidget):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.path = QPainterPath()
        self.bed = None
        self.setMinimumSize(250, 110)
        self.setAccessibleName("Top view of XY extrusion moves")
        self.empty = "Reading G-code…"

    def display(self, layer=None, empty="No straight extrusion moves in this layer"):
        self.empty = empty
        self.path = QPainterPath()
        if layer:
            points = layer.traces
            for i in range(0, len(points), 4):
                self.path.moveTo(points[i], -points[i + 1])
                self.path.lineTo(points[i + 2], -points[i + 3])
        self.update()

    def paintEvent(self, event):
        t = self.owner.theme
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect())
        w, h = self.width(), self.height()
        clip = QPainterPath()
        clip.addRoundedRect(r, 11, 11)
        p.setClipPath(clip)
        p.fillPath(clip, QColor(t.well))
        p.setPen(QPen(QColor(t.line), 0.65))
        for x in range(w // 2 % 24, w, 24):
            p.drawLine(x, 0, x, h)
        for y in range(h // 2 % 24, h, 24):
            p.drawLine(0, y, w, y)
        if self.path.isEmpty():
            p.setPen(QColor(t.muted))
            p.setFont(font(14, True))
            p.drawText(
                r.adjusted(20, 10, -20, -10),
                Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                self.empty,
            )
        else:
            box = self.bed or self.path.boundingRect()
            a = min((w - 50) / max(box.width(), 1), (h - 48) / max(box.height(), 1))
            p.translate(w / 2, h / 2)
            p.scale(a, a)
            p.translate(-box.center())
            pen = QPen(QColor(t.accent), max(0.8 / a, min(0.31, 3.8 / a)))
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawPath(self.path)
        p.end()


class Inspector(QDialog):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.setWindowTitle("G-code · PrintCam Station")
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setAcceptDrops(True)
        self.out = None
        self.cancel = None
        self.report = None
        self.match = None
        self.filename = None
        self.by_number = {}
        main = col(self, gap=11, margin=19)
        head = row(gap=10)
        head.addWidget(label("G-code", 21, True))
        head.addWidget(label("LOCAL FILE", 11, True, "accent", mono=True))
        head.addStretch()
        self.plates = QComboBox()
        self.plates.setAccessibleName("Sliced plate")
        self.plates.activated.connect(self.select_plate)
        self.plates.hide()
        head.addWidget(self.plates)
        self.abort = button("Cancel", self.cancel_read, "small", "close")
        self.abort.hide()
        head.addWidget(self.abort)
        head.addWidget(button("Open file", self.browse, "small", "layers"))
        main.addLayout(head)
        self.name = CutLabel(16, True)
        self.details = CutLabel(13, False, "muted")
        main.addWidget(self.name)
        main.addWidget(self.details)
        summary = panel()
        stats = row(summary, 11, (14, 9, 14, 9))
        self.stats = []
        for title in ("Slicer estimate", "Layers", "Material", "Tools"):
            stack = col(gap=1)
            stack.addWidget(label(title, 12, False, "muted"))
            value = CutLabel(15, True)
            stack.addWidget(value)
            self.stats.append(value)
            stats.addLayout(stack, 1)
        main.addWidget(summary)
        self.view = Traces(owner)
        main.addWidget(self.view, 1)
        self.progress = QProgressBar()
        self.progress.setFixedHeight(5)
        self.progress.setTextVisible(False)
        main.addWidget(self.progress)
        self.layerline = row()
        self.mark = CutLabel(14, True, "accent", True)
        self.layerline.addWidget(self.mark, 1)
        self.follow = QCheckBox()
        self.follow.setToolTip(
            "Match by filename and layer number. Check it is the same slice before following."
        )
        self.follow.clicked.connect(self.follow_now)
        self.layerline.addWidget(self.follow)
        main.addLayout(self.layerline)
        controls = row(gap=9)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setAccessibleName("Layer")
        self.slider.setMinimumHeight(28)
        self.prev = button("", lambda: self.shift(-1), "icon", "left", "Previous layer")
        self.nxt = button("", lambda: self.shift(1), "icon", "right", "Next layer")
        controls.addWidget(self.prev)
        controls.addWidget(self.slider, 1)
        controls.addWidget(self.nxt)
        main.addLayout(controls)
        self.slider.valueChanged.connect(self.render_layer)
        self.slider.actionTriggered.connect(self.manual)
        self.notes = label("", 12, False, "muted", True)
        main.addWidget(self.notes)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.next_match = 0
        area = owner.screen().availableGeometry()
        self.resize(min(724, area.width() - 40), min(740, area.height() - 80))
        recolor(self, owner.theme)

    def dragEnterEvent(self, event):
        if dropped(event.mimeData()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        path = dropped(event.mimeData())
        if path:
            event.acceptProposedAction()
            self.open_file(path)

    def browse(self):
        path = choose_file(self)
        if path:
            self.open_file(path)

    def stop(self):
        if self.cancel:
            self.cancel.set()
        self.timer.stop()
        self.out = None
        self.report = None
        self.by_number.clear()

    def done(self, result):
        self.stop()
        super().done(result)

    def cancel_read(self):
        self.stop()
        self.abort.hide()
        self.progress.hide()
        self.details.setText("Reading cancelled")
        self.view.display(empty="Choose another file or plate to continue")

    def show_catalog(self, info):
        self.plates.clear()
        for plate in info.plates:
            self.plates.addItem(f"Plate {plate}", plate)
        self.plates.setVisible(bool(info.plates))
        if info.plates:
            self.plates.setCurrentIndex(self.plates.findData(info.selected))
            count = len(info.plates)
            self.plates.setToolTip(
                "One sliced plate" if count == 1 else f"{count} sliced plates in this project"
            )

    def select_plate(self, index):
        plate = self.plates.itemData(index)
        if self.filename and plate is not None:
            self.open_file(self.filename, plate)

    def open_file(self, path, plate=None):
        self.stop()
        self.filename = path
        if plate is None:
            self.plates.hide()
            self.plates.clear()
        self.abort.show()
        self.name.setText(Path(path).name)
        self.details.setText("Reading slicer metadata and extrusion moves…")
        self.notes.setText("Local preview only. Nothing is sent to a printer.")
        self.view.display(empty="Reading G-code…")
        self.view.bed = None
        self.mark.setText("")
        for v in self.stats:
            v.setText("—")
        self.match = None
        self.follow.setChecked(False)
        self.follow.hide()
        self.progress.setValue(0)
        self.progress.show()
        for w in self.slider, self.prev, self.nxt:
            w.setEnabled(False)
        self.cancel = threading.Event()
        self.out = queue.SimpleQueue()
        self.timer.start(85)
        threading.Thread(
            target=read_task,
            args=(path, self.out, self.cancel, plate),
            name="Local slicer preview",
            daemon=True,
        ).start()

    def tick(self):
        if self.out:
            while not self.out.empty():
                item = self.out.get()
                if isinstance(item, int):
                    self.progress.setValue(item)
                    continue
                if isinstance(item, Document):
                    self.show_catalog(item)
                    continue
                self.abort.hide()
                self.progress.hide()
                self.out = None
                if isinstance(item, Report):
                    self.display(item)
                else:
                    self.details.setText("File unavailable")
                    self.view.display(empty=item)
                    self.timer.stop()
                break
        if self.report and time.monotonic() >= self.next_match:
            self.next_match = time.monotonic() + 1
            self.find_match()

    def display(self, r):
        self.report = r
        if r.bounds:
            x, y, right, top = r.bounds
            self.view.bed = QRectF(x, -top, right - x, top - y)
        self.details.setText(
            "   ·   ".join(filter(None, [r.slicer, r.dialect, r.machine, "M73" if r.has_m73 else ""]))
        )
        tools = r.tool_names
        if "snapmaker u1" in r.machine.lower() and len(r.tools) == 1 and max(r.tools) < 4:
            tools += f" · Nozzle {max(r.tools) + 1}"
        material = " · ".join(filter(None, [r.material, f"{r.grams:g} g" if r.grams else ""]))
        for widget, value in zip(
            self.stats, [clock_text(r.seconds), str(r.layer_count or "—"), material, tools], strict=True
        ):
            widget.setText(value or "—")
        self.slider.blockSignals(True)
        self.slider.setRange(0, max(0, len(r.layers) - 1))
        self.slider.setValue(0)
        self.slider.blockSignals(False)
        self.by_number = {layer.number: i for i, layer in enumerate(r.layers)}
        if len(self.by_number) != len(r.layers):
            self.by_number.clear()
        self.slider.setEnabled(len(r.layers) > 1)
        self.render_layer(0)
        self.next_match = 0

    def manual(self, *_):
        self.follow.setChecked(False)

    def shift(self, step):
        self.manual()
        self.slider.setValue(self.slider.value() + step)

    def find_match(self):
        r = self.report
        if r.document and r.document.plates:
            # A project filename does not identify a particular sliced plate.
            self.match = None
            self.follow.hide()
            return
        matches = []
        for state in self.owner.states.values():
            job = state.recent_job(time.monotonic())
            if (
                job
                and job.name == r.filename
                and job.layer in self.by_number
                and (not job.layers or job.layers == r.layer_count)
                and job.state in {"Printing", "Paused", "Complete"}
            ):
                matches.append((state.d, job))
        current = matches[0] if len(matches) == 1 else None
        if not current or not self.match or current[0].uid != self.match[0].uid:
            self.follow.setChecked(False)
        self.match = current
        self.follow.setVisible(bool(current))
        if current:
            d, job = current
            self.follow.setText(f"Follow {d.name[:16]} · {job.layer}")
            self.follow_now()

    def follow_now(self):
        if self.match and self.follow.isChecked():
            self.slider.setValue(self.by_number[self.match[1].layer])

    def render_layer(self, index):
        if not self.report:
            return
        layers = self.report.layers
        self.prev.setEnabled(index > 0)
        self.nxt.setEnabled(index < len(layers) - 1)
        if not layers:
            self.view.display(empty="No supported layer markers in this file")
            self.mark.setText("File summary")
            return
        layer = layers[index]
        bits = [f"Layer {layer.number}"]
        if layer.z is not None:
            bits.append(f"Z {layer.z:g} mm")
        if layer.pct is not None:
            bits.append(f"~{layer.pct:g}%")
        if layer.left:
            bits.append(f"~{clock_text(layer.left)} left")
        self.mark.setText("   ·   ".join(bits))
        self.view.display(
            layer, "Preview limit reached" if layer.partial else "No straight extrusion moves in this layer"
        )
        self.notes.setText(
            ("Partial preview. " if layer.partial else "")
            + "Straight XY extrusion moves only. Estimates show the start of this layer in the file. No commands are sent."
        )
