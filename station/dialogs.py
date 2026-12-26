"""Setup is progressive. Only the fields for the selected connection are shown."""

import uuid

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QWidget,
)

from . import COFFEE, REPO, SITE, __version__, mirror
from .catalog import ADAPTERS, GENERIC, MODEL_COUNT, PROFILES, matches
from .devices import ROUTED, Device, service_location
from .localname import local_host, with_ip
from .quick import already_on_wall, hint, is_address
from .scan import Scan as Scan
from .themes import DEFAULT_THEME, THEMES
from .widgets import Dialog, badge, button, col, glyph, icon_mark, label, link, panel, recolor, row


def confirm(owner, title, detail, action):
    msg = QMessageBox(owner)
    msg.setWindowTitle("PrintCam Station")
    msg.setTextFormat(Qt.TextFormat.PlainText)
    msg.setText(title)
    msg.setInformativeText(detail)
    action_button = msg.addButton(action, QMessageBox.ButtonRole.AcceptRole)
    cancel = msg.addButton(QMessageBox.StandardButton.Cancel)
    msg.setDefaultButton(cancel)
    msg.exec()
    return msg.clickedButton() == action_button


class About(Dialog):
    def __init__(self, owner):
        super().__init__(owner, "About", 535, 565)
        box = panel()
        hero = row(box, 15, 16)
        hero.addWidget(badge(icon_mark(self.t, 55)))
        desc = col(gap=3)
        desc.addWidget(label("PrintCam Station", 20, True))
        desc.addWidget(label(f"Version {__version__}   /   MIT licence", 13, False, "muted"))
        hero.addLayout(desc, 1)
        self.content.addWidget(box)
        self.content.addWidget(
            label("A single window for the printers in your workshop.", 17, True, wrap=True)
        )
        self.content.addWidget(
            label(
                "Built by postmanpat-303 with AI assistance. Free to use, change and share. PrintCam Station has no print controls or tracking. A mirrored slicer may use its own cloud service.",
                14,
                False,
                "muted",
                True,
            )
        )
        self.content.addWidget(
            label(
                f"{MODEL_COUNT} model profiles • Support varies by firmware and camera. Check the connection notes for your printer.",
                14,
                False,
                "muted",
                True,
            )
        )
        feedback = REPO + "/issues/new/choose"
        self.content.addWidget(button("Give feedback", link(feedback), "", "message", feedback))
        self.content.addWidget(button("Buy me a coffee", link(COFFEE), "coffee", "cup", COFFEE))
        self.content.addWidget(
            label(
                "If this saves you a trip to the workshop, you can support development.",
                13,
                False,
                "muted",
                True,
            )
        )
        self.content.addWidget(
            label(
                "Icons by Lucide and its contributors, including Feather by Cole Bemis.",
                13,
                False,
                "muted",
                True,
            )
        )
        links = row(gap=6)
        for t, url in [
            ("GitHub", REPO),
            ("Setup guide", SITE + "#setup"),
            ("Lucide", "https://lucide.dev/license"),
            ("Licences", REPO + "/blob/main/NOTICES.md"),
        ]:
            links.addWidget(button(t, link(url), "small", "external", url, size=14))
        self.content.addLayout(links)
        self.actions.addWidget(button("Keyboard shortcuts   F1", owner.shortcuts, "quiet"))
        self.actions.addStretch()
        self.actions.addWidget(button("Close", self.accept, "primary"))


class ThemeButton(QPushButton):
    def __init__(self, t):
        super().__init__()
        self.theme = t
        self.setAccessibleName(t.name)
        self.setFixedHeight(64)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAutoDefault(False)
        wrap = row(self, 11, 12)
        for _i, c in enumerate([t.bg, t.accent, t.secondary]):
            spot = QFrame()
            spot.setFixedSize(21, 27)
            spot.setStyleSheet(f"background:{c}; border:1px solid {t.line}; border-radius:5px;")
            spot.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            wrap.addWidget(spot)
        self.text_label = label(t.name, 15, True)
        wrap.addWidget(self.text_label, 1)
        self.check = label()
        wrap.addWidget(self.check)
        for child in self.findChildren(QWidget):
            child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def choose(self, selected):
        t = self.theme
        self.setStyleSheet(
            f"QPushButton {{ background:{t.panel}; border:{'2px solid ' + t.accent if selected else '1px solid ' + t.line}; border-radius:10px; }} QPushButton:hover, QPushButton:focus {{border:2px solid {t.secondary};}}"
        )
        self.text_label.setStyleSheet(f"color:{t.text}")
        self.check.setPixmap(glyph("check", t.accent, 21)) if selected else self.check.clear()
        self.setAccessibleDescription("Selected" if selected else "Preview theme")


class Appearance(Dialog):
    def __init__(self, owner):
        super().__init__(owner, "Colour theme", 640, 501)
        self.initial = owner.theme
        self.buttons = []
        self.content.addWidget(
            label("Choose a palette to preview it. Camera colours stay the same.", 14, False, "muted", True)
        )
        for i, t in enumerate(THEMES.values()):
            if i % 2 == 0:
                line = row(gap=10)
                self.content.addLayout(line)
            b = ThemeButton(t)
            b.choose(t == self.initial)
            b.clicked.connect(lambda checked=False, palette=t: self.preview(palette))
            self.buttons.append(b)
            line.addWidget(b, 1)
        self.actions.addWidget(button("Reset to dark", lambda: self.preview(DEFAULT_THEME), "quiet"))
        self.actions.addStretch()
        self.actions.addWidget(button("Cancel", self.reject))
        self.actions.addWidget(button("Use theme", self.accept, "primary", "check"))

    def preview(self, t):
        self.owner.apply_theme(t)
        for b in self.buttons:
            b.choose(b.theme == t)

    def done(self, result):
        if result == self.DialogCode.Accepted:
            self.owner.wall.theme = self.owner.theme.name
            self.owner.save()
        else:
            self.owner.apply_theme(self.initial)
        super().done(result)


class Models(Dialog):
    def __init__(self, owner, allow_ip=True):
        super().__init__(owner, "Add a printer", 610, 630)
        self.model = None
        self.by_ip = False
        self.finder = False
        self.address = ""
        self.allow_ip = allow_ip
        self.search = QLineEdit()
        self.search.setPlaceholderText(
            "Search by model, IP or .local name" if allow_ip else "Search printer models"
        )
        self.search.setAccessibleName("Search printer models")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(
            QIcon(glyph("search", self.t.muted, 18)), QLineEdit.ActionPosition.LeadingPosition
        )
        searchbar = row(gap=8)
        searchbar.addWidget(self.search, 1)
        if allow_ip:
            searchbar.addWidget(
                button("Connect by IP", self.use_ip, "", "lan", "Connect without a listed model")
            )
        self.body.insertLayout(1, searchbar)
        self.results = QListWidget()
        self.results.setAccessibleName("Printer profiles")
        self.results.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.results.setUniformItemSizes(True)
        self.body.insertWidget(2, self.results, 2)
        self.alternate = panel()
        alt = col(self.alternate, 10, (20, 19, 20, 19))
        alt.addStretch()
        self.graphic = badge(glyph("lan", self.t.accent, 35))
        alt.addWidget(self.graphic, alignment=Qt.AlignHCenter)
        self.title_alt = label("", 18, True, wrap=True)
        self.hint_alt = label("", 14, False, "muted", True)
        for w in (self.title_alt, self.hint_alt):
            w.setAlignment(Qt.AlignCenter)
            alt.addWidget(w)
        self.services = QWidget()
        choices = row(self.services, gap=8)
        choices.addStretch()
        for text, adapter, icon in (
            ("Klipper", "moon", "lan"),
            ("OctoPrint", "octo", "print"),
            ("Camera", "camera", "cam"),
        ):
            choices.addWidget(
                button(text, lambda checked=False, a=adapter: self.select_service(a), "small", icon)
            )
        choices.addStretch()
        alt.addWidget(self.services)
        alt.addStretch()
        self.body.insertWidget(3, self.alternate, 2)
        self.details = label("", 14, False, "muted", True)
        self.content.addWidget(self.details)
        self.source = button("Manufacturer specifications", self.open_source, "quiet", "external", size=14)
        self.content.addWidget(self.source, alignment=Qt.AlignmentFlag.AlignLeft)
        self.scroll.setFixedHeight(180)
        self.go = button("Continue", self.proceed, "primary", "right")
        self.count = label("", 13, False, "muted")
        self.actions.addWidget(self.count)
        self.find_profile = button(
            "Find a profile", self.lookup, "quiet", "search", "Look for an unlisted printer"
        )
        self.actions.addWidget(self.find_profile)
        self.actions.addStretch()
        self.actions.addWidget(button("Cancel", self.reject))
        self.actions.addWidget(self.go)
        self.results.currentItemChanged.connect(self.changed)
        self.results.itemDoubleClicked.connect(lambda _: self.proceed())
        self.search.textChanged.connect(self.filter)
        self.search.returnPressed.connect(self.proceed)
        self.filter("")
        self.search.setFocus()

    def select_service(self, adapter):
        self.model = next(title for title, a in GENERIC.items() if a == adapter)
        self.accept()

    def blank(self, address):
        self.results.hide()
        self.scroll.hide()
        self.alternate.show()
        self.services.setVisible(not address)
        self.graphic.setPixmap(glyph("lan" if address else "search", self.t.accent, 35))
        if address:
            self.title_alt.setText(
                "Local camera address" if hint(self.search.text()) == "camera" else "Local network address"
            )
            self.hint_alt.setText(
                "Continue to check this address and preview the connection. No online model lookup is needed."
            )
        else:
            self.title_alt.setText("No matching profile in this list")
            self.hint_alt.setText(
                "Try a shorter model name, look up a profile, or use a connection your printer already supports."
            )

    def lookup(self):
        if is_address(self.search.text()):
            if self.allow_ip:
                self.use_ip()
            return
        self.finder = True
        self.accept()

    def use_ip(self):
        self.by_ip = True
        value = self.search.text().strip()
        if is_address(value):
            self.address = value
        self.accept()

    def proceed(self):
        if self.allow_ip and is_address(self.search.text()):
            self.use_ip()
        elif self.model:
            self.accept()
        elif self.search.text().strip():
            self.lookup()

    def filter(self, text):
        self.results.blockSignals(True)
        self.results.clear()
        address = is_address(text)
        self.alternate.hide()
        self.scroll.show()
        self.results.show()
        self.find_profile.setVisible(not address)
        if self.allow_ip and address:
            self.model = None
            self.source.hide()
            self.go.setText("Connect by IP")
            self.go.setEnabled(True)
            self.count.setText("Local address")
            self.blank(True)
            self.results.blockSignals(False)
            return
        for title, p in matches(text):
            a = ADAPTERS[p.adapter]
            suffix = a.label if p.brand else "Generic connection"
            if p.brand == "Anycubic":
                suffix = "Slicer window or LAN" if mirror.WINDOWS else "LAN or external camera"
            item = QListWidgetItem(f"{title}     ·     {suffix}")
            item.setData(Qt.ItemDataRole.UserRole, title)
            self.results.addItem(item)
        n = self.results.count()
        self.count.setText(f"{n} option" + ("s" if n != 1 else "") if n else "")
        self.results.blockSignals(False)
        if self.results.count():
            self.results.setCurrentRow(0)
        else:
            self.changed(None)
            self.blank(False)

    def open_source(self):
        if self.model:
            link(PROFILES[self.model].source)()

    def changed(self, item, *args):
        self.model = item.data(Qt.ItemDataRole.UserRole) if item else None
        unknown = bool(not item and self.search.text().strip() and not is_address(self.search.text()))
        self.go.setEnabled(bool(item) or unknown)
        self.go.setText("Find a profile" if unknown else "Continue")
        self.find_profile.setVisible(bool(item))
        if not item:
            self.source.hide()
            return
        p = PROFILES[self.model]
        self.details.setText(
            "   ·   ".join(filter(None, [p.process, p.size, p.tier, p.camera]))
            + ("  " + p.note if p.note else "")
            + "\n"
            + p.evidence
            if p.brand
            else ADAPTERS[p.adapter].guidance
        )
        self.source.setVisible(bool(p.source))
        self.details.setMinimumHeight(self.details.heightForWidth(self.desired.width() - 80) + 4)


def field(layout, title, w):
    box = QWidget()
    lines = col(box, gap=5)
    lab = label(title, 13, True)
    lab.setBuddy(w)
    w.setAccessibleName(title)
    lines.addWidget(lab)
    lines.addWidget(w)
    layout.addWidget(box)
    return box, lab


class Edit(Dialog):
    def __init__(self, owner, model, d=None, *, quick=False, prefill=""):
        super().__init__(
            owner,
            "Connect by IP"
            if quick
            else "Connect printer"
            if not d or not d.confirmed
            else "Printer settings",
            555,
            700,
        )
        self.quick = quick
        self.manual_method = False
        self.existing_uid = ""
        self.suggested = ""
        self.theme = self.t
        self.d = d
        self.result_data = None
        self.model = model
        p = PROFILES[model]
        self.p = p
        top = panel()
        head = row(top, gap=12, margin=13)
        head.addWidget(badge(glyph("lan" if quick else "print" if p.brand else "cam", self.t.accent, 26)))
        desc = col(gap=3)
        desc.addWidget(label("Use a local address" if quick else model, 17, True, wrap=True))
        desc.addWidget(
            label(
                "Enter an IP, a name like octopi.local or a camera URL. Preview the connection before adding it."
                if quick
                else "  ·  ".join(filter(None, [p.size, p.tier, p.camera])),
                12,
                False,
                "muted",
                True,
            )
        )
        head.addLayout(desc, 1)
        if p.source:
            head.addWidget(
                button("", link(p.source), "icon", "external", "View manufacturer specifications")
            )
        self.content.addWidget(top)
        self.moved = owner.moves.get(d.uid) if d else None
        if self.moved:
            self.content.addWidget(
                label(
                    "This printer announced a new address. Verify it before entering a key again.",
                    13,
                    False,
                    "warn",
                    True,
                )
            )
            self.content.addWidget(button("Use " + self.moved, self.move_ip))
        self.name = QLineEdit(d.name if d else model)
        self.name.setMaxLength(64)
        self.name_box, _ = field(self.content, "Display name", self.name)
        self.method = QComboBox()
        if quick:
            for name, a in GENERIC.items():
                self.method.addItem("OctoPrint (including Marlin)" if a == "octo" else name, a)
            suggested = hint(prefill)
            if suggested:
                self.method.setCurrentIndex(self.method.findData(suggested))
        else:
            for a in p.choices(mirror.WINDOWS):
                self.method.addItem(ADAPTERS[a].label, a)
        if d and d.adapter != "identify":
            self.method.setCurrentIndex(max(0, self.method.findData(d.adapter)))
        elif not quick and mirror.WINDOWS and p.vendor == "Anycubic":
            # A factory-configured printer can keep the mobile app in cloud mode.
            self.method.setCurrentIndex(self.method.findData("mirror"))
        mode, _ = field(self.content, "Connection", self.method)
        mode.setVisible(self.method.count() > 1)
        self.hint = label("", 13, False, "muted", True)
        self.content.addWidget(self.hint)
        self.host = QLineEdit(
            (f"{d.ip}:{d.port}" if d.adapter == "marlin" else d.ip + d.prefix)
            if d
            else ("" if self.method.currentData() == "camera" else prefill)
        )
        self.host.setPlaceholderText("192.168.1.50")
        self.host.setMaxLength(512)
        self.host_box, self.host_label = field(self.content, "Printer address", self.host)
        self.known = button("", self.visit_saved, "small", "arrow")
        self.known.hide()
        self.content.addWidget(self.known)
        self.recognize = QCheckBox("Recognise Klipper or OctoPrint at this address")
        self.recognize.setChecked(quick)
        self.recognize.setToolTip(
            "During a check without a key, try the other print service only if the selected service returns an incompatible response. No other address or port is tried."
        )
        self.content.addWidget(self.recognize)
        self.title = QComboBox()
        self.areas = {d.source: (d.view_area, d.status_area)} if d and d.source else {}
        self.window_box, _ = field(self.content, "Open slicer window", self.title)
        self.refresh = button("Refresh windows", self.populate, "small", "retry")
        self.adjust = button(
            "Adjust areas", self.adjust_areas, "small", "expand", "Adjust the camera and status crops"
        )
        window_actions = row(gap=8)
        window_actions.addWidget(self.refresh)
        window_actions.addWidget(self.adjust)
        window_actions.addStretch()
        self.title.currentIndexChanged.connect(
            lambda: self.adjust.setEnabled(bool(self.title.currentData()))
        )
        self.content.addLayout(window_actions)
        self.serial = QLineEdit(d.serial if d else "")
        self.serial_box, _ = field(self.content, "Serial number for status", self.serial)
        self.fill_serial = button(
            "Use detected serial",
            self.use_serial,
            "small",
            "print",
            "Fill the serial from this printer’s local announcement. It is stored with settings only if you save.",
        )
        self.content.addWidget(self.fill_serial, alignment=Qt.AlignmentFlag.AlignLeft)
        self.detected = ""
        self.use_key = QCheckBox("This print server needs an API key")
        self.use_key.setChecked(bool(d and (d.saved or owner.secrets.get(d.uid))))
        self.content.addWidget(self.use_key)
        self.login = QComboBox()
        self.login.addItem("Username and password (HTTP Digest)", "digest")
        self.login.addItem("API key", "key")
        self.login_box, _ = field(self.content, "PrusaLink login", self.login)
        if d and d.adapter == "prusa" and not d.prusa_user and (d.confirmed or d.saved):
            self.login.setCurrentIndex(1)
        self.username = QLineEdit(d.prusa_user if d and d.prusa_user else "")
        self.username.setPlaceholderText("Username shown in PrusaLink")
        self.username.setMaxLength(96)
        self.user_box, _ = field(self.content, "Local username", self.username)
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setMaxLength(256)
        self.key_box, self.key_label = field(self.content, "Access key", self.key)
        self.old = owner.secrets.get(d.uid, "") if d else ""
        self.remember = QCheckBox("Remember in this computer’s secure store")
        self.remember.setChecked(bool(d and d.saved))
        self.content.addWidget(self.remember)
        self.forget = QCheckBox("Forget saved key")
        self.content.addWidget(self.forget)
        self.url = QLineEdit(d.camera if d else prefill if self.method.currentData() == "camera" else "")
        self.url.setPlaceholderText("http://192.168.1.50:8080/stream or rtsp://192.168.1.50/live")
        self.url.setMaxLength(512)
        self.url_box, self.url_label = field(self.content, "Camera URL", self.url)
        if quick:
            for w in (
                self.host_box,
                self.known,
                mode,
                self.hint,
                self.recognize,
                self.name_box,
                self.url_box,
            ):
                self.content.removeWidget(w)
            for w in (
                self.name_box,
                self.recognize,
                self.hint,
                mode,
                self.known,
                self.url_box,
                self.host_box,
            ):
                self.content.insertWidget(1, w)
        self.more = QCheckBox("Camera options and custom port")
        self.content.addWidget(self.more)
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.port_box, _ = field(self.content, "Service port", self.port)
        self.video = QCheckBox("Show camera")
        self.video.setChecked(d.video if d else True)
        self.content.addWidget(self.video)
        self.auto_orient = QCheckBox("Use the camera orientation reported by the print server")
        self.auto_orient.setChecked(not d or (d.auto_orient and not d.rotate and not d.flip))
        self.content.addWidget(self.auto_orient)
        self.turn = QComboBox()
        self.turn.addItems(["Upright", "90° clockwise", "180°", "90° left"])
        self.turn.setCurrentIndex(d.rotate // 90 if d else 0)
        self.turn_box, _ = field(self.content, "Orientation", self.turn)
        self.flip = QCheckBox("Flip camera horizontally")
        self.flip.setChecked(bool(d and d.flip))
        self.content.addWidget(self.flip)
        self.reset_pin = QCheckBox("Recheck certificate on next connection")
        self.content.addWidget(self.reset_pin)
        self.trust = label("", 12, False, "warn", True)
        self.content.addWidget(self.trust)
        self.error = label("", 13, False, "bad", True)
        self.error.hide()
        self.body.insertWidget(2, self.error)
        if d:
            self.actions.addWidget(button("Remove", self.remove, "danger", "trash"))
        self.actions.addStretch()
        self.actions.addWidget(button("Cancel", self.reject))
        self.test_button = button(
            "Check and preview" if not d else "Check",
            self.try_connection,
            "primary" if not d else "",
            "scan",
            "Check status and camera before saving",
        )
        self.connect_button = button("Connect", self.validate, "primary", "check")
        self.actions.addWidget(self.test_button if d else self.connect_button)
        self.actions.addWidget(self.connect_button if d else self.test_button)
        self.method.currentIndexChanged.connect(self.switch)
        self.method.activated.connect(self.chosen_method)
        self.host.textEdited.connect(self.edited_address)
        self.use_key.toggled.connect(self.key_changed)
        self.host.returnPressed.connect(self.proceed)
        self.url.returnPressed.connect(self.proceed)
        self.key.returnPressed.connect(self.proceed)
        self.more.toggled.connect(self.visibility)
        self.auto_orient.toggled.connect(self.visibility)
        self.url.textChanged.connect(self.visibility)
        self.port.valueChanged.connect(self.visibility)
        self.port.valueChanged.connect(self.port_edited)
        self.host.textChanged.connect(self.visibility)
        self.serial.textChanged.connect(self.visibility)
        self.login.currentIndexChanged.connect(self.login_changed)
        self.username.textChanged.connect(self.login_changed)
        self.forget.toggled.connect(self.visibility)
        self.switch()
        if self.digest() and not self.username.text() and d and d.ip:
            self.username.setFocus()
        elif d and d.ip and ADAPTERS[self.method.currentData()].required:
            self.key.setFocus()
        elif self.method.currentData() == "camera":
            self.url.setFocus()
        else:
            self.host.setFocus()

    def detected_serial(self):
        if (
            self.d
            and self.d.adapter == "flash"
            and self.method.currentData() == "flash"
            and self.host.text().strip() == self.d.ip
            and self.port.value() == self.d.port
            and not self.moved
        ):
            return self.owner.flash_ids.get(self.d.uid, "")
        return ""

    def use_serial(self):
        value = self.detected_serial()
        if value and not self.serial.text():
            self.detected = value
            self.serial.setText(value)
            self.key.setFocus()

    def proceed(self):
        if (
            not self.test_button.isHidden()
            and self.test_button.isEnabled()
            and (not self.d or self.local_field() is not None)
        ):
            self.try_connection()
        else:
            self.validate()

    def chosen_method(self, *_):
        self.manual_method = True
        self.recognize.setChecked(False)
        self.visibility()

    def edited_address(self, text):
        # A newly typed credential belongs to the exact address the owner saw.
        self.key.clear()
        if not self.quick or self.manual_method:
            return
        candidate = hint(text)
        if candidate == "camera":
            self.url.setText(text.strip())
            self.host.clear()
            self.method.setCurrentIndex(self.method.findData(candidate))
            self.url.setFocus()
            self.url.setCursorPosition(len(self.url.text()))
        elif self.method.currentData() in ("moon", "octo"):
            self.method.setCurrentIndex(self.method.findData(candidate or "moon"))

    def port_edited(self, *_):
        if self.port.hasFocus():
            self.key.clear()

    def key_changed(self, enabled):
        if not enabled:
            self.key.clear()
        self.visibility()
        if enabled:
            self.key.setFocus()

    def visit_saved(self):
        if self.existing_uid in self.owner.states:
            self.result_data = ("existing", self.existing_uid)
            self.accept()

    def adjust_areas(self):
        from .framing import Areas

        title = self.title.currentData()
        if not title:
            return
        dialog = Areas(self, self.p.vendor, title, self.areas.get(title, ((), ())))
        if dialog.exec():
            self.areas[title] = tuple(dialog.areas)
        dialog.deleteLater()

    def populate(self):
        chosen = self.title.currentData() or (self.d.source if self.d else "")
        self.title.clear()
        self.title.addItem("Select a window…", "")
        for text, handle in sorted(mirror.windows(self.p.vendor).items()):
            if handle and text != mirror.VIDEO_PANEL:
                self.title.addItem(text, text)
        if self.title.findData(chosen) > 0:
            self.title.setCurrentIndex(self.title.findData(chosen))
        elif not chosen and self.title.count() == 2:
            self.title.setCurrentIndex(1)

    def move_ip(self):
        self.host.setText(self.moved + self.d.prefix)
        self.key.clear()
        self.key.setFocus()

    def switch(self):
        a = self.method.currentData()
        spec = ADAPTERS[a]
        if self.quick:
            title = next(name for name, kind in GENERIC.items() if kind == a)
            if self.name.text() == self.model:
                self.name.setText(title)
            self.model = title
            self.p = PROFILES[title]
        self.error.hide()
        self.test_button.setVisible(a != "mirror" and not self.owner.offline)
        direct = not self.d and not self.test_button.isHidden()
        self.connect_button.setText(
            "Add directly" if direct else "Save" if self.d and self.d.confirmed else "Connect"
        )
        self.connect_button.setToolTip("Save without a preview" if direct else "Apply these settings")
        self.connect_button.setAccessibleName(self.connect_button.text())
        self.connect_button.setProperty("role", "quiet" if direct else "primary")
        self.connect_button.style().unpolish(self.connect_button)
        self.connect_button.style().polish(self.connect_button)
        recolor(self, self.t)
        self.host.setPlaceholderText(
            "192.168.1.50:5001"
            if a == "marlin"
            else "192.168.1.50 or 192.168.1.50:7125"
            if a == "moon"
            else "192.168.1.50"
        )
        self.hint.setText(spec.guidance)
        if a == "mirror" and self.p.vendor == "Anycubic":
            self.hint.setText(
                "Keep Anycubic Cloud and the mobile app. Open Slicer Next → Workbench → Cloud Printer and start the camera. Leave the window open behind PrintCam. This mirrors part of the window, so keep that tab selected."
            )
        elif a == "mirror" and self.p.vendor == "Bambu Lab":
            self.hint.setText(
                "Open Bambu Studio → Device → Status and play the camera. Leave Studio open with the correct printer selected. This mirrors Studio and its full-screen camera. If Studio pauses the video, press Play there."
            )
        elif a.startswith("bambu") and mirror.WINDOWS:
            self.hint.setText(
                spec.guidance + " To use an open Bambu Studio camera instead, choose Slicer window."
            )
        elif a == "kobra":
            self.hint.setText(
                spec.guidance
                + (
                    " To keep cloud mode, choose Slicer window."
                    if mirror.WINDOWS
                    else " In cloud mode you can use a separate local camera."
                )
            )
        self.key.clear()
        if a in ROUTED and self.d and self.d.adapter != a:
            self.use_key.setChecked(False)
        self.port.setValue(self.d.port if self.d and self.d.adapter == a else spec.port or 1)
        if a == "mirror":
            self.populate()
        if a == "camera" and not self.url.text() and self.host.text() and self.p.adapter != "camera":
            sample = ADAPTERS[self.p.adapter].sample
            if sample:
                self.url.setText("http://" + self.host.text() + sample)
        self.visibility()

    def digest(self):
        return self.method.currentData() == "prusa" and self.login.currentData() == "digest"

    def login_changed(self, *_):
        self.key.clear()
        self.visibility()

    def same(self):
        a = self.method.currentData()
        if not self.d or self.d.model != self.model or a != self.d.adapter:
            return False
        if self.digest():
            if not self.d.prusa_user or self.username.text().strip() != self.d.prusa_user:
                return False
        elif self.d.prusa_user:
            return False
        try:
            target = service_location(self.host.text(), a, self.port.value() if ADAPTERS[a].port else 0)
        except ValueError:
            return False
        return target == (self.d.ip, self.d.port, self.d.prefix) and (
            a != "flash" or self.serial.text().strip() == self.d.serial
        )

    def local_field(self):
        a = self.method.currentData()
        if a != "mirror":
            if a != "camera" and local_host(self.host.text()):
                return self.host
            if local_host(self.url.text()):
                return self.url
        return None

    def resolve_address(self, field):
        from .addresschoice import AddressChoice

        name = local_host(field.text())
        if self.owner.offline or not name:
            return
        choice = AddressChoice(self, name)
        if choice.exec() and local_host(field.text()) == name:
            address = with_ip(field.text(), name, choice.address)
            if field is self.host:
                self.key.clear()
            field.setText(address)
            self.error.hide()
            field.setFocus()
            field.selectAll()
        choice.deleteLater()

    def visibility(self):
        a = self.method.currentData()
        spec = ADAPTERS[a]
        more = self.more.isChecked()
        pending = self.local_field()
        check_label = "Find local IP" if pending is not None else "Check" if self.d else "Check and preview"
        self.test_button.setText(check_label)
        self.test_button.setAccessibleName(check_label)
        self.test_button.setToolTip(
            "Look up only this .local name using multicast DNS"
            if pending is not None
            else "Check status and camera before saving"
        )
        self.connect_button.setEnabled(pending is None)
        self.key.setEnabled(pending is not self.host)
        self.host_box.setVisible(a not in {"camera", "mirror"})
        match = (
            already_on_wall(self.host.text(), self.owner.wall.devices)
            if self.quick and a != "camera"
            else None
        )
        self.existing_uid = match.uid if match else ""
        self.known.setVisible(bool(match))
        if match:
            self.known.setText("Already on the wall   ·   Open " + match.name[:32].replace("&", "&&"))
            self.known.setAccessibleName("Open " + match.name + " on the wall")
        optional_key = a in ROUTED or a == "snap"
        self.use_key.setVisible(
            optional_key and not (self.d and self.d.adapter == a and (self.old or self.d.saved))
        )
        show_key = bool(spec.key and (self.use_key.isHidden() or self.use_key.isChecked()))
        self.recognize.setVisible(self.quick and a in ("moon", "octo") and not show_key)
        self.host_label.setText(
            "Report stream address and port"
            if a == "marlin"
            else "Print server address"
            if a in ("moon", "octo")
            else "Printer address"
        )
        self.window_box.setVisible(a == "mirror")
        self.refresh.setVisible(a == "mirror")
        self.adjust.setVisible(a == "mirror")
        self.serial_box.setVisible(a == "flash")
        known_serial = self.detected_serial()
        if self.detected and not known_serial and self.serial.text() == self.detected:
            self.detected = ""
            self.key.clear()
            self.serial.clear()
        self.fill_serial.setVisible(bool(known_serial and not self.serial.text()))
        self.login_box.setVisible(a == "prusa")
        self.user_box.setVisible(self.digest())
        key_title = "PrusaLink password" if self.digest() else spec.key
        self.key_box.setVisible(show_key)
        self.key_label.setText(key_title + ("" if spec.required else " (optional)"))
        self.key.setAccessibleName(key_title)
        stored = bool(self.old and self.same() and not self.forget.isChecked())
        self.key.setPlaceholderText(
            "Leave blank to keep existing login" if stored else "Enter " + key_title
        )
        self.forget.setText("Forget saved password" if self.digest() else "Forget saved key")
        self.remember.setVisible(show_key)
        self.forget.setVisible(bool(self.d and self.d.saved and self.same()))
        self.url_box.setVisible(
            a != "mirror"
            and (
                a in {"camera", "prusa", "bambu-status", "marlin", "rrf"}
                or more
                or bool(self.url.text())
                or bool(self.d and self.d.camera)
            )
        )
        self.url_label.setText(
            "Camera URL"
            if a == "camera"
            else "Separate camera URL (optional)"
            if a in {"prusa", "marlin", "bambu-status", "rrf"}
            else "Camera URL (optional override)"
        )
        self.more.setVisible(a != "mirror")
        self.more.setText(
            "Camera orientation"
            if a == "camera"
            else "Camera options and custom port"
            if spec.port and not a.startswith("bambu")
            else "Camera options"
        )
        self.video.setVisible(more and a not in {"camera", "mirror"})
        self.port_box.setVisible(more and spec.port > 0 and not a.startswith("bambu"))
        use_auto = a in ROUTED and not self.url.text().strip()
        self.auto_orient.setVisible(more and use_auto)
        manual = more and a != "mirror" and not (use_auto and self.auto_orient.isChecked())
        self.turn_box.setVisible(manual)
        self.flip.setVisible(manual)
        self.reset_pin.setVisible(bool(self.d and self.d.pin and self.same() and a.startswith("bambu")))
        if pending is not None:
            self.trust.setText(
                "Find the IP on your local network first. You can review it before connecting."
            )
        elif a.startswith("bambu"):
            self.trust.setText(
                "Verify the printer address. The first connection remembers its certificate."
            )
        elif self.digest():
            self.trust.setText(
                "Use your local PrusaLink credentials on a trusted network. The username is kept in local settings."
            )
        elif show_key:
            self.trust.setText(
                "This local API uses HTTP. Only enter a key on a trusted network after verifying the address."
            )
        elif a == "camera":
            self.trust.setText("Use a trusted local address. Avoid URLs that contain passwords or tokens.")
        else:
            self.trust.setText("")
        self.trust.setVisible(bool(self.trust.text()))

    def remove(self):
        if confirm(
            self,
            "Remove this printer?",
            "Its stored key will be deleted from PrintCam Station. You can show it again from Discovery.",
            "Remove",
        ):
            self.result_data = ("remove", self.d)
            self.accept()

    def try_connection(self):
        pending = self.local_field()
        if pending is not None:
            self.resolve_address(pending)
            return
        values = self.collect()
        if not values or self.owner.offline:
            return
        from .check import Check

        d, key, persist = values
        dialog = Check(
            self, d, key, detect=self.quick and self.recognize.isChecked() and not self.recognize.isHidden()
        )
        if dialog.exec():
            try:
                self.owner.validate_unique(dialog.device)
            except ValueError as ex:
                self.error.setText(str(ex))
                self.error.show()
            else:
                self.result_data = ("keep", dialog.device, key, persist)
                self.accept()
        elif dialog.switched and self.quick:
            self.method.setCurrentIndex(self.method.findData(dialog.device.adapter))
            self.port.setValue(dialog.device.port)
            self.recognize.setChecked(False)
        if dialog.state.locked and not self.use_key.isHidden():
            self.use_key.setChecked(True)
        dialog.deleteLater()

    def validate(self):
        values = self.collect()
        if values:
            self.result_data = ("keep", *values)
            self.accept()

    def collect(self):
        try:
            a = self.method.currentData()
            spec = ADAPTERS[a]
            port = self.port.value() if spec.port else 0
            prefix = ""
            if a not in ("camera", "mirror"):
                host, port, prefix = service_location(self.host.text(), a, port)
                if spec.port and port != self.port.value():
                    self.port.setValue(port)
                    self.more.setChecked(True)
                if a != "marlin":
                    self.host.setText(host + prefix)
            same = self.same()
            address = (
                host if a not in ("camera", "mirror") else self.d.ip if a == "mirror" and self.d else ""
            )
            serial = self.serial.text().strip() if a == "flash" else ""
            username = self.username.text().strip() if self.digest() else ""
            if self.digest() and not username:
                raise ValueError("Enter the username shown in PrusaLink.")
            key = self.key.text() if self.digest() else self.key.text().strip() if spec.key else ""
            if self.forget.isChecked() and same and key:
                raise ValueError("Uncheck Forget to replace the saved key.")
            if not key and spec.key and same and not self.forget.isChecked():
                key = self.old
            forget = bool(same and self.forget.isChecked())
            if spec.required and not key and not forget:
                raise ValueError(
                    "Enter the " + ("PrusaLink password" if self.digest() else spec.key) + " to connect."
                )
            if (
                a.startswith("bambu")
                and key
                and not (key.isascii() and 4 <= len(key) <= 32 and key.isprintable())
            ):
                raise ValueError("Check the LAN access code.")
            if a == "flash" and bool(serial) != bool(key):
                raise ValueError(
                    "Use both the serial and check code for status, or leave both blank for video."
                )
            if key and (not key.isascii() or not key.isprintable()):
                raise ValueError("Check the key for invalid characters.")
            pin = self.d.pin if same else ""
            if pin and self.reset_pin.isChecked():
                if not confirm(
                    self,
                    "Trust a new printer certificate?",
                    "Verify that the IP address belongs to your printer first. The next connection will remember its current certificate.",
                    "Recheck",
                ):
                    return
                pin = ""
            url = self.url.text().strip() if a != "mirror" else ""
            if url and "://" not in url:
                url = "http://" + url
            source = self.title.currentData() if a == "mirror" else ""
            view_area, status_area = self.areas.get(source, ((), ()))
            auto_orient = a in ROUTED and not url and self.auto_orient.isChecked()
            d = Device(
                self.name.text().strip(),
                self.model,
                address,
                a,
                port,
                camera=url,
                prefix=prefix,
                camera_slot=self.d.camera_slot if same and not url else "",
                hint=self.suggested or (self.d.hint if self.d else ""),
                source=source,
                view_area=view_area,
                status_area=status_area,
                serial=serial,
                prusa_user=username,
                uid=self.d.uid if self.d else uuid.uuid4().hex,
                identity=self.d.identity
                if self.d
                and (
                    same
                    or (address == self.moved and prefix == self.d.prefix)
                    or (a == "mirror" and address == self.d.ip)
                )
                else "",
                pin=pin,
                confirmed=not (forget and spec.required),
                auto_orient=self.auto_orient.isChecked(),
                rotate=0 if auto_orient else self.turn.currentIndex() * 90,
                flip=False if auto_orient else self.flip.isChecked(),
                video=self.video.isChecked() or a in ("camera", "mirror"),
            )
            d.validation(mirror.WINDOWS)
            self.owner.validate_unique(d)
            self.error.hide()
            return d, key, self.remember.isChecked()
        except ValueError as ex:
            self.error.setText(str(ex))
            self.error.show()
            return
