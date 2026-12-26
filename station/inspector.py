"""Non-modal local G-code viewer. Printer activity continues independently."""

import queue
import threading
import time
from pathlib import Path

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import QCheckBox, QComboBox, QDialog, QFileDialog, QProgressBar, QSlider, QSpinBox

from . import livefile
from .gcode import Report, clock_text, inspect_file
from .pathview import Traces
from .printfile import Document, supported
from .smart import sliced_model
from .widgets import CutLabel, button, col, glyph, label, panel, recolor, row


def choose_file(parent):
    return QFileDialog.getOpenFileName(
        parent,
        "Inspect a local print file",
        "",
        "Sliced print files (*.gcode *.gc *.gco *.3mf *.bgcode *.gcode.gz *.gc.gz *.gco.gz);;Sliced projects (*.3mf);;Prusa binary G-code (*.bgcode);;G-code (*.gcode *.gc *.gco *.gcode.gz *.gc.gz *.gco.gz)",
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
        self.remote = None
        self.example = None
        self.by_number = {}
        main = col(self, gap=9, margin=18)
        head = row(gap=10)
        head.addWidget(label("G-code", 21, True))
        self.origin = label("LOCAL FILE", 11, True, "accent", mono=True)
        head.addWidget(self.origin)
        head.addStretch()
        self.plates = QComboBox()
        self.plates.setAccessibleName("Sliced plate")
        self.plates.activated.connect(self.select_plate)
        self.plates.hide()
        head.addWidget(self.plates)
        self.abort = button("Cancel", self.cancel_read, "small", "close")
        self.abort.hide()
        head.addWidget(self.abort)
        self.profile = button("Printer profile", self.review_profile, "small", "search")
        self.profile.hide()
        head.addWidget(self.profile)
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
        self.toolbar = panel("tools")
        modes = row(self.toolbar, 7)
        self.palette_mode = QComboBox()
        self.palette_mode.setAccessibleName("Path colours")
        self.palette_mode.addItem("Tool colours", "tools")
        self.palette_mode.addItem("Slicer colours", "file")
        self.palette_mode.addItem("Single colour", "mono")
        self.palette_mode.setToolTip("Slicer colours come from the file. The physical spools can differ.")
        self.tool = QComboBox()
        self.tool.setAccessibleName("Show tool")
        self.tool.setMaximumWidth(185)
        self.tool.setMinimumContentsLength(8)
        self.tool.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.context = QCheckBox("Previous layer")
        self.context.setToolTip("Show the layer below in grey")
        self.palette_mode.currentIndexChanged.connect(self.redraw)
        self.tool.currentIndexChanged.connect(self.redraw)
        self.context.toggled.connect(self.redraw)
        modes.addWidget(self.palette_mode)
        modes.addWidget(self.tool, 1)
        modes.addWidget(self.context)
        modes.addStretch()
        modes.addWidget(button("", lambda: self.view.magnify(0.7), "icon", "smaller", "Zoom out"))
        modes.addWidget(button("", lambda: self.view.magnify(1.45), "icon", "bigger", "Zoom in"))
        modes.addWidget(button("", self.view.fit, "icon", "focus", "Fit the print  ·  Ctrl+0"))
        self.toolbar.hide()
        main.addWidget(self.toolbar)
        main.addWidget(self.view, 1)
        self.progress = QProgressBar()
        self.progress.setFixedHeight(5)
        self.progress.setTextVisible(False)
        self.progress.hide()
        main.addWidget(self.progress)
        self.layerline = row()
        self.mark = CutLabel(14, True, "accent", True)
        self.layerline.addWidget(self.mark, 1)
        self.follow = QCheckBox()
        self.follow.setToolTip(
            "Match by filename and layer number. Check it is the same slice before following."
        )
        self.follow.clicked.connect(self.follow_now)
        self.follow.hide()
        self.layerline.addWidget(self.follow)
        main.addLayout(self.layerline)
        controls = row(gap=9)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setAccessibleName("Layer")
        self.slider.setMinimumHeight(28)
        self.prev = button("", lambda: self.shift(-1), "icon", "left", "Previous layer")
        self.nxt = button("", lambda: self.shift(1), "icon", "right", "Next layer")
        self.anim = QTimer(self)
        self.anim.setInterval(140)
        self.anim.timeout.connect(self.advance)
        self.play = button("", self.playback, "icon", "play", "Play layers")
        self.position = QSpinBox()
        self.position.setKeyboardTracking(False)
        self.position.setAccessibleName("Go to layer")
        self.position.valueChanged.connect(self.go_to)
        controls.addWidget(self.play)
        controls.addWidget(self.prev)
        controls.addWidget(self.slider, 1)
        controls.addWidget(self.nxt)
        controls.addWidget(self.position)
        main.addLayout(controls)
        self.slider.valueChanged.connect(self.render_layer)
        self.slider.actionTriggered.connect(self.manual)
        self.notes = label("", 12, False, "muted", True)
        main.addWidget(self.notes)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        fit = QShortcut(QKeySequence("Ctrl+0"), self)
        fit.activated.connect(self.view.fit)
        browse_shortcut = QShortcut(QKeySequence("Ctrl+O"), self)
        browse_shortcut.activated.connect(self.browse)
        self.next_match = 0
        area = owner.screen().availableGeometry()
        self.resize(min(840, area.width() - 32), min(805, area.height() - 68))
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
        self.profile.hide()
        self.remote = None
        self.example = None
        self.match = None
        self.follow.setChecked(False)
        self.follow.hide()
        if self.cancel:
            self.cancel.set()
        self.timer.stop()
        self.set_playing(False)
        self.view.display()
        self.view.bed = None
        self.view.colours = {}
        self.view.only = None
        self.view.fit()
        self.toolbar.hide()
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
        if info.binary:
            self.origin.setText("LOCAL BGCODE")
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
        if self.example is not None:
            self.open_demo(index)
        elif self.filename and plate is not None:
            self.open_file(self.filename, plate)

    def open_demo(self, index):
        from . import examples

        if not self.owner.demo or not 0 <= index < len(self.owner.samples):
            return
        self.prepare(examples.NAMES[index])
        self.out = self.cancel = None
        self.abort.hide()
        self.progress.hide()
        self.example = index
        self.origin.setText("DEMO")
        self.origin.setToolTip("Illustrative shapes, with no printer or print file access")
        self.palette_mode.setItemText(1, "Demo colours")
        self.palette_mode.setToolTip("Use the colours of the simulated prints")
        self.plates.setAccessibleName("Simulated print")
        self.plates.setToolTip("Switch between demo prints")
        self.plates.addItems(examples.NAMES)
        self.plates.setCurrentIndex(index)
        self.plates.show()
        self.display(examples.report(index, self.owner.samples[index].job))
        self.palette_mode.setCurrentIndex(1)
        self.find_match()
        self.follow.setChecked(self.match is not None)
        self.follow_now()

    def open_file(self, path, plate=None):
        self.prepare(Path(path).name, plate)
        self.filename = path
        self.origin.setText("LOCAL FILE")
        self.origin.setToolTip("")
        self.details.setText("Reading slicer metadata and extrusion moves…")
        self.notes.setText("Local preview only. Nothing is sent to a printer.")
        threading.Thread(
            target=read_task,
            args=(path, self.out, self.cancel, plate),
            name="Local slicer preview",
            daemon=True,
        ).start()

    def open_current(self, pick, device, key):
        self.prepare(pick.name)
        self.remote = pick
        self.origin.setText("PRINT SERVER")
        self.origin.setToolTip("Loaded from " + device.name)
        self.details.setText("Reading the current print from " + device.name + "…")
        self.notes.setText("Read-only preview in memory. No file is saved.")
        self.progress.setRange(0, 0)
        threading.Thread(
            target=livefile.read_task,
            args=(device, key, pick, self.out, self.cancel),
            name="Local print server preview",
            daemon=True,
        ).start()

    def prepare(self, name, plate=None):
        self.stop()
        self.palette_mode.setItemText(1, "Slicer colours")
        self.palette_mode.setToolTip("Slicer colours come from the file. The physical spools can differ.")
        self.plates.setAccessibleName("Sliced plate")
        self.filename = None
        if plate is None:
            self.plates.hide()
            self.plates.clear()
        self.abort.show()
        self.name.setText(name)
        self.view.display(empty="Reading G-code…")
        self.view.bed = None
        self.mark.setText("")
        for v in self.stats:
            v.setText("—")
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.show()
        for w in self.slider, self.prev, self.nxt, self.play, self.position:
            w.setEnabled(False)
        self.cancel = threading.Event()
        self.out = queue.SimpleQueue()
        self.timer.start(85)

    def same_job(self):
        if not self.remote or self.owner.demo or self.remote.uid in self.owner.moves:
            return False
        state = self.owner.states.get(self.remote.uid)
        return livefile.selection(state, time.monotonic()) == self.remote

    def tick(self):
        if self.out:
            if self.remote and not self.same_job():
                self.cancel_read()
                self.view.display(empty="The print changed or stopped reporting. Check Printer details.")
                return
            while not self.out.empty():
                item = self.out.get()
                if isinstance(item, int):
                    if not self.progress.maximum():
                        self.progress.setRange(0, 100)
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
        model = sliced_model(r.machine, self.owner.assistant.library)
        self.profile.setVisible(bool(model) and not (self.owner.demo or self.owner.offline))
        self.profile.setToolTip(
            f"Review {model} in local printer setup. This does not start a search online."
        )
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
        self.toolbar.setVisible(bool(r.segments))
        self.view.colours = r.colours
        self.tool.blockSignals(True)
        self.tool.clear()
        self.tool.addItem("All tools", None)
        active = sorted(r.tools)
        for number in active:
            parts = [f"T{number}"]
            if number in r.materials:
                parts.append(r.materials[number])
            if number in r.weights:
                parts.append(f"{r.weights[number]:g} g")
            self.tool.addItem(" · ".join(parts), number)
        self.tool.setVisible(len(active) > 1)
        self.tool.blockSignals(False)
        self.palette_mode.model().item(1).setEnabled(bool(r.colours))
        if self.palette_mode.currentData() == "file" and not r.colours:
            self.palette_mode.setCurrentIndex(0)
        self.position.blockSignals(True)
        self.position.setRange(1, max(1, len(r.layers)))
        self.position.setValue(1)
        self.position.setSuffix(f" / {len(r.layers)}")
        self.position.blockSignals(False)
        self.position.setEnabled(len(r.layers) > 1)
        self.position.setToolTip("Position in the layer list")
        self.position.setVisible(bool(r.layers))
        self.context.setEnabled(len(r.layers) > 1)
        self.play.setEnabled(len(r.layers) > 1)
        self.slider.setEnabled(len(r.layers) > 1)
        self.render_layer(0)
        self.next_match = 0

    def review_profile(self):
        if self.report and not (self.owner.demo or self.owner.offline):
            model = sliced_model(self.report.machine, self.owner.assistant.library)
            if model:
                self.set_playing(False)
                self.owner.find_model(model, from_slice=True)

    def manual(self, *_):
        self.set_playing(False)
        self.follow.setChecked(False)

    def go_to(self, number):
        self.manual()
        self.slider.setValue(number - 1)

    def set_playing(self, enabled):
        if enabled:
            self.anim.start()
        else:
            self.anim.stop()
        name, description = ("pause", "Pause layer playback") if enabled else ("play", "Play layers")
        self.play.setProperty("glyph", name)
        self.play.setIcon(QIcon(glyph(name, self.owner.theme.text, 18)))
        self.play.setAccessibleName(description)
        self.play.setToolTip(description)

    def playback(self):
        if self.anim.isActive() or not self.report or len(self.report.layers) < 2:
            self.set_playing(False)
        else:
            self.follow.setChecked(False)
            if self.slider.value() >= self.slider.maximum():
                self.slider.setValue(0)
            self.set_playing(True)

    def advance(self):
        if not self.anim.isActive():
            return
        self.slider.setValue(self.slider.value() + 1)
        if self.slider.value() == self.slider.maximum():
            self.set_playing(False)

    def redraw(self, *_):
        self.render_layer(self.slider.value())

    def shift(self, step):
        self.manual()
        self.slider.setValue(self.slider.value() + step)

    def find_match(self):
        r = self.report
        if self.remote and not self.same_job():
            self.match = None
            self.follow.setChecked(False)
            self.follow.hide()
            self.origin.setText("STATIC VIEW")
            return
        if self.remote:
            self.origin.setText("PRINT SERVER")
        if r.inferred or (r.document and r.document.plates):
            # A project filename does not identify a particular sliced plate.
            self.match = None
            self.follow.hide()
            return
        matches = []
        if self.example is not None:
            candidates = self.owner.samples[self.example : self.example + 1]
        else:
            candidates = () if self.owner.demo else self.owner.states.values()
        for state in candidates:
            if self.remote and self.remote.uid != state.d.uid:
                continue
            job = state.recent_job(time.monotonic())
            if (
                job
                and job.name == r.filename
                and (not job.layers or job.layers == r.layer_count)
                and job.state in {"Printing", "Paused", "Complete"}
            ):
                layer = job.layer
                derived = not layer and self.remote is not None
                if derived:
                    layer = livefile.layer_at_position(r, job)
                if layer in self.by_number:
                    matches.append((state.d, layer, derived))
        current = matches[0] if len(matches) == 1 else None
        if not current or not self.match or current[0].uid != self.match[0].uid:
            self.follow.setChecked(False)
        self.match = current
        self.follow.setVisible(bool(current))
        if current:
            d, layer, derived = current
            self.follow.setText(f"Follow {d.name[:16]} · {'~' if derived else ''}{layer}")
            if self.example is not None:
                self.follow.setToolTip("Follow this simulated layer as the demo runs")
                self.follow_now()
                return
            self.follow.setToolTip(
                "Approximate layer from the server’s file position. Buffered moves can print later."
                if derived
                else "Match by filename and layer number. Check it is the same slice before following."
            )
            self.follow_now()

    def follow_now(self):
        if self.match and self.follow.isChecked():
            self.set_playing(False)
            self.slider.setValue(self.by_number[self.match[1]])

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
        self.position.blockSignals(True)
        self.position.setValue(index + 1)
        self.position.blockSignals(False)
        layer = layers[index]
        if self.example is not None:
            from . import examples

            examples.draw(self.report, self.example, index)
            if self.context.isChecked() and index:
                examples.draw(self.report, self.example, index - 1)
        self.view.mode = self.palette_mode.currentData()
        self.view.only = self.tool.currentData()
        bits = [f"Estimated layer {layer.number}" if self.report.inferred else f"Layer {layer.number}"]
        if layer.z is not None:
            bits.append(f"Z {layer.z:g} mm")
        if layer.pct is not None:
            bits.append(f"~{layer.pct:g}%")
        if layer.left:
            bits.append(f"~{clock_text(layer.left)} left")
        self.mark.setText("   ·   ".join(bits))
        self.view.display(
            layer,
            "No supported moves to show" if layer.partial else "No extrusion moves in this layer",
            layers[index - 1] if index and self.context.isChecked() else None,
        )
        has_tool = self.view.only is not None
        hint = (
            "Scroll to zoom and drag to pan. Double-click to fit."
            if not has_tool
            else "Showing one tool. Previous layer includes all tools."
            if self.context.isChecked()
            else "Showing one tool."
        )
        if self.view.mode == "file":
            hint = "Colours come from the slice. Actual spools may differ."
        if self.report.inferred:
            hint = "No layer markers. Groups are estimated from extrusion height. Live follow is off."
        if self.example is not None:
            self.notes.setText(
                "Simulated layers. Drag the slider or press Play to see the shape change. Open file to inspect your own slice."
            )
            return
        self.notes.setText(
            ("Partial preview. " if layer.partial else "")
            + hint
            + " XY preview only. No commands are sent."
        )
