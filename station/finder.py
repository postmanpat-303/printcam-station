"""First-run consent and a review screen for printers outside the bundled list."""

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QComboBox, QLineEdit, QListWidget

from . import mirror
from .catalog import ADAPTERS, GENERIC, PROFILES, UNLISTED, WINDOW_MODES
from .smart import manufacturer
from .widgets import Dialog, badge, button, col, icon_mark, label, link, panel, row

DISCLOSURE = "PrintCam downloads public profiles from GitHub. GitHub can see your public IP and the brand or model in the file path. PrintCam never sends your search text, printer addresses, serial numbers, access codes, photos or jobs for a lookup."


class Permission(Dialog):
    def __init__(self, owner):
        super().__init__(owner, "Welcome to PrintCam Station", 545, 376)
        self.decision = None
        self.head.insertWidget(0, badge(icon_mark(self.t, 37)))
        self.content.addWidget(label("OK to check online for new printer models?", 20, True, wrap=True))
        self.content.addWidget(
            label(
                "When a new model appears, check the PrintCam and OrcaSlicer catalogues for specifications and connection options. You decide which settings to use.",
                14,
                False,
                "",
                True,
            )
        )
        self.content.addWidget(label(DISCLOSURE, 13, False, "muted", True))
        self.content.addWidget(
            label(
                "Local discovery works either way. You can change this in Discovery.",
                13,
                True,
                "accent",
                True,
            )
        )
        self.actions.addStretch()
        self.no = button("Stay offline", lambda: self.choose(False))
        self.yes = button("Allow lookups", lambda: self.choose(True), "primary", "check")
        self.actions.addWidget(self.no)
        self.actions.addWidget(self.yes)
        self.no.setFocus()

    def choose(self, decision):
        self.decision = decision
        self.accept()


class Finder(Dialog):
    def __init__(self, owner, query="", d=None, *, from_slice=False):
        super().__init__(owner, "Find a printer profile", 590, 610)
        self.device = d
        self.assistant = owner.assistant
        self.query = ""
        self.shown = None
        self.fact = None
        self.selected = None
        self.mode = label("Public lookup on" if self.assistant.online else "Offline", 12, True, "accent")
        self.head.addWidget(self.mode)
        self.edit = QLineEdit(query)
        self.edit.setMaxLength(80)
        self.edit.setClearButtonEnabled(True)
        self.edit.setPlaceholderText("Manufacturer and model")
        self.edit.setAccessibleName("Manufacturer and printer model")
        self.edit.returnPressed.connect(self.search)
        top = row(gap=8)
        top.addWidget(self.edit, 1)
        self.find = button("Look up", self.search, "", "search")
        top.addWidget(self.find)
        self.body.insertLayout(1, top)
        if not self.assistant.online:
            self.enable = button("Online lookup options", self.ask, "quiet", "lan")
            self.content.addWidget(self.enable, alignment=Qt.AlignmentFlag.AlignLeft)
        self.card = panel()
        info = col(self.card, gap=8, margin=15)
        self.title = label("Search by model name", 17, True, wrap=True)
        self.summary = label(
            "An exact profile gives you printer details. Similar names are suggestions only.",
            14,
            False,
            "muted",
            True,
        )
        info.addWidget(self.title)
        info.addWidget(self.summary)
        self.details = label("", 14, False, "", True)
        info.addWidget(self.details)
        self.source = button("Profile source", self.visit, "quiet", "external")
        info.addWidget(self.source, alignment=Qt.AlignmentFlag.AlignLeft)
        self.source.hide()
        self.details.hide()
        self.content.addWidget(self.card)
        self.alternatives = label("Similar model names", 13, True, "muted")
        self.list = QListWidget()
        self.list.setAccessibleName("Similar printer profiles")
        self.list.setMaximumHeight(140)
        self.list.itemClicked.connect(self.pick)
        self.list.itemActivated.connect(self.pick)
        self.alternatives.hide()
        self.list.hide()
        self.content.addWidget(self.alternatives)
        self.content.addWidget(self.list)
        self.service = label("", 14, True, "accent", True)
        self.content.addWidget(self.service)
        self.methods = QComboBox()
        self.methods.setAccessibleName("Connection to try")
        self.methods.currentIndexChanged.connect(self.validate)
        self.content.addWidget(self.methods)
        self.note = label("", 13, False, "muted", True)
        self.content.addWidget(self.note)
        self.actions.addStretch()
        self.actions.addWidget(button("Close", self.reject))
        self.go = button("Continue", self.apply, "primary", "right")
        self.actions.addWidget(self.go)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.finished.connect(lambda: self.timer.stop())
        self.edit.textChanged.connect(self.changed)
        self.reset_choices()
        if from_slice and query:
            # A local project can supply an untrusted printer_model comment.
            # Opening the profile is offline even when discovery may go online.
            self.query = query
            result = self.assistant.library.search(query, lambda: False)
            self.present(result)
            self.summary.setText(
                "Local match for the printer model in your slice. Check it matches your machine."
                if self.fact
                else "Model from the slice. No local match. Select Look up to check public profiles."
                if self.assistant.online
                else "Model from the slice. No local match. You can still choose a connection below."
            )
        elif query:
            self.request(False)
        self.edit.setFocus()

    def changed(self):
        self.shown = None
        self.query = ""
        self.timer.stop()
        self.fact = None
        self.title.setText("Search by model name")
        self.summary.setText("Press Look up to check this name.")
        self.find.setEnabled(True)
        self.alternatives.hide()
        self.list.hide()
        self.details.hide()
        self.source.hide()
        self.reset_choices()

    def ask(self):
        dialog = Permission(self.owner)
        dialog.setParent(self, dialog.windowFlags())
        if dialog.exec() and dialog.decision is not None:
            self.owner.set_lookup(dialog.decision)
        dialog.deleteLater()
        if self.assistant.online:
            self.enable.hide()
            self.mode.setText("Public lookup on")
            if self.edit.text().strip():
                self.request(False)

    def visit(self):
        if self.fact:
            link(self.fact.url)()

    def search(self):
        self.request(self.edit.text().strip() == self.query and self.shown is not None)

    def request(self, refresh):
        self.query = self.edit.text().strip()
        if not self.query:
            self.changed()
            return
        self.find.setEnabled(False)
        self.go.setEnabled(False)
        self.shown = None
        self.fact = None
        self.source.hide()
        self.details.hide()
        self.title.setText("Checking printer profiles…")
        self.summary.setText("Your printer settings stay unchanged.")
        self.list.hide()
        self.alternatives.hide()
        self.assistant.request(self.query, refresh)
        self.timer.start(140)
        self.poll()

    def pick(self, item):
        self.edit.setText(item.text())
        self.request(False)

    def poll(self):
        result = self.assistant.results.get(self.query)
        if not result:
            return
        self.present(result)

    def present(self, result):
        self.shown = result
        self.timer.stop()
        self.find.setEnabled(True)
        self.fact = result.facts
        self.title.setText(self.fact.name if self.fact else "No exact match")
        self.summary.setText(result.note)
        self.details.setText(
            "\n".join(
                filter(None, [self.fact.volume, self.fact.nozzles, self.fact.flavor, self.fact.camera])
            )
            if self.fact
            else ""
        )
        self.details.setMinimumHeight(20 * len(self.details.text().splitlines()))
        self.details.setVisible(bool(self.details.text()))
        if self.fact:
            self.source.setText(
                "Manufacturer specifications"
                if self.fact.source == "Built in"
                else self.fact.source + " profile"
            )
        self.source.setVisible(bool(self.fact))
        self.alternatives.setVisible(bool(result.suggestions))
        self.list.setVisible(bool(result.suggestions))
        self.list.clear()
        self.list.addItems(result.suggestions)
        self.reset_choices()

    def reset_choices(self):
        self.methods.clear()
        d = self.device
        fact = self.fact
        if d and d.adapter != "identify":
            self.service.setText(d.link.label + " is already configured")
            self.note.setText(
                "The detected service takes priority. You can use this model name without changing the address, camera or login."
            )
            self.methods.hide()
            self.go.setText("Use model name")
            self.validate()
            return
        self.methods.show()
        self.service.setText("Choose a connection to check")
        self.methods.addItem("Select the service your printer provides…", "")
        included = fact and fact.name in PROFILES and PROFILES[fact.name].brand
        if included:
            self.methods.addItem("Use the included " + fact.name + " setup", fact.name)
        elif fact and fact.source == "PrintCam" and fact.adapter in UNLISTED:
            title = UNLISTED[fact.adapter]
            self.methods.addItem(title + " (experimental)", title)
        if mirror.WINDOWS:
            for title in WINDOW_MODES:
                self.methods.addItem(title + " window", title)
        for key in GENERIC:
            self.methods.addItem(key, key)
        selected = ""
        if included:
            selected = fact.name
        elif fact and mirror.WINDOWS and manufacturer(self.query) in {"Anycubic", "BBL"}:
            selected = "Anycubic Slicer Next" if manufacturer(self.query) == "Anycubic" else "Bambu Studio"
        elif fact and fact.source == "PrintCam":
            selected = next(
                (key for key, adapter in GENERIC.items() if adapter == fact.adapter),
                UNLISTED.get(fact.adapter, ""),
            )
        elif fact and fact.source == "OrcaSlicer" and fact.flavor.casefold() == "klipper g-code":
            selected = "Klipper / Moonraker"
        self.methods.setCurrentIndex(max(0, self.methods.findData(selected)))
        self.go.setText("Continue")
        self.validate()

    def validate(self, *_):
        if self.device and self.device.adapter != "identify":
            self.go.setEnabled(bool(self.fact))
            return
        selected = self.methods.currentData()
        self.go.setEnabled(bool(selected))
        if selected in WINDOW_MODES:
            note = (
                "Keep your usual printer settings. In Windows you can show the camera from the open slicer."
            )
        elif selected and PROFILES[selected].brand:
            note = PROFILES[selected].evidence
        elif (
            selected == "Klipper / Moonraker"
            and self.fact
            and self.fact.flavor.casefold() == "klipper g-code"
        ):
            note = "The profile uses Klipper G-code. Check that the printer runs Moonraker and use Check to test status and camera before saving."
        elif selected:
            note = ADAPTERS[PROFILES[selected].adapter].guidance
        elif self.fact and self.fact.flavor.casefold().startswith("marlin"):
            note = "For Marlin, choose an existing OctoPrint server or a Marlin report stream. A network camera can work on its own."
        else:
            note = (
                "Use a service your printer already provides. You can check the connection before saving."
            )
        self.note.setText(note)

    def apply(self):
        if self.go.isEnabled():
            self.selected = self.methods.currentData() or ""
            self.accept()
