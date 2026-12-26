"""Camera order and in-app key reference. Reordering never replaces a monitor."""

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QAbstractItemView, QListWidget, QListWidgetItem

from .widgets import Dialog, button, col, label, panel, row


class Arrange(Dialog):
    def __init__(self, owner, selected=""):
        super().__init__(owner, "Arrange cameras", 545, 620)
        self.items = QListWidget()
        self.items.setAccessibleName("Cameras in display order")
        self.items.setDragDropMode(QAbstractItemView.InternalMove)
        self.items.setDefaultDropAction(Qt.MoveAction)
        self.items.setSelectionMode(QAbstractItemView.SingleSelection)
        self.items.setAlternatingRowColors(True)
        self.items.setMinimumHeight(290)
        self.items.setMaximumHeight(368)
        self.items.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.items.setTextElideMode(Qt.ElideRight)
        start = 0
        self.names = {}
        for i, d in enumerate(owner.wall.devices):
            self.names[d.uid] = d.name
            item = QListWidgetItem()
            item.setSizeHint(QSize(10, 43))
            item.setData(Qt.UserRole, d.uid)
            self.items.addItem(item)
            if d.uid == selected:
                start = i
        self.content.addWidget(
            label(
                "Drag cameras into position, or select one and move it with the buttons. Live feeds and recordings keep running.",
                14,
                False,
                "muted",
                True,
            )
        )
        self.content.addWidget(self.items, 1)
        controls = row(gap=8)
        self.first = button("First", lambda: self.move_to(0), "small")
        self.up = button("Move up", lambda: self.shift(-1), "small")
        self.down = button("Move down", lambda: self.shift(1), "small")
        self.last = button("Last", lambda: self.move_to(self.items.count() - 1), "small")
        for control in (self.first, self.up, self.down, self.last):
            controls.addWidget(control)
        self.content.addLayout(controls)
        self.where = label("", 13, True, "muted")
        self.content.addWidget(self.where)
        self.actions.addStretch()
        self.actions.addWidget(button("Cancel", self.reject))
        self.actions.addWidget(button("Save order", self.accept, "primary", "save"))
        self.items.currentRowChanged.connect(self.status)
        self.items.model().rowsMoved.connect(self.renumber)
        for key, step in (("Ctrl+Up", -1), ("Ctrl+Down", 1)):
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.activated.connect(lambda offset=step: self.shift(offset))
        self.items.setCurrentRow(start)
        self.renumber()
        self.items.setFocus()

    def renumber(self, *_):
        for i, uid in enumerate(self.order()):
            self.items.item(i).setText(f"{i + 1:02d}      {self.names[uid]}")
        self.status()

    def status(self, *_):
        index = self.items.currentRow()
        self.first.setEnabled(index > 0)
        self.up.setEnabled(index > 0)
        self.down.setEnabled(0 <= index < self.items.count() - 1)
        self.last.setEnabled(self.down.isEnabled())
        if index < 0:
            self.where.clear()
        else:
            page, slot = divmod(index, self.owner.capacity)
            self.where.setText(f"Page {page + 1}   ·   Position {slot + 1} at this window size")

    def shift(self, step):
        self.move_to(self.items.currentRow() + step)

    def move_to(self, index):
        old = self.items.currentRow()
        if old < 0 or index == old or not 0 <= index < self.items.count():
            return
        item = self.items.takeItem(old)
        self.items.insertItem(index, item)
        self.items.setCurrentRow(index)
        self.renumber()
        self.items.scrollToItem(item)

    def order(self):
        return [self.items.item(i).data(Qt.UserRole) for i in range(self.items.count())]

    def selection(self):
        item = self.items.currentItem()
        return item.data(Qt.UserRole) if item else ""


GROUPS = (
    (
        "Camera wall",
        (
            ("1 to 9", "Enlarge a tile on the current page"),
            ("+ / - / 0", "Zoom a direct camera or fit it again. Drag to pan."),
            ("Left / Right", "Change page or step through enlarged cameras"),
            ("Space", "Enlarge a focused camera or return to the wall"),
            ("Esc", "Go back, leave full screen or exit the demo"),
            ("F11", "Toggle full screen"),
            ("D", "Show details for a focused camera"),
            ("Ctrl+Shift+M", "Open the mini wall or close it while focused"),
            ("Ctrl+Shift+A", "Arrange cameras"),
        ),
    ),
    (
        "Save and inspect",
        (
            ("Ctrl+S", "Photo and time-lapse for a focused camera"),
            ("Ctrl+Shift+S", "Preview a wall photo"),
            ("Ctrl+O", "Open a local print file"),
            ("Ctrl+L", "Activity and alerts"),
        ),
    ),
    (
        "Setup",
        (
            ("Ctrl+I", "Connect by IP address"),
            ("Ctrl+N", "Add a printer by model"),
            ("Ctrl+R", "Manage discovery"),
            ("Ctrl+T", "Choose a colour theme"),
            ("F1", "Keyboard shortcuts"),
        ),
    ),
)


class Shortcuts(Dialog):
    def __init__(self, owner):
        super().__init__(owner, "Keyboard shortcuts", 580, 738)
        for title, shortcuts in GROUPS:
            box = panel()
            contents = col(box, 7, 13)
            contents.addWidget(label(title, 15, True))
            for key, action in shortcuts:
                line = row()
                text = (
                    QKeySequence(key).toString(QKeySequence.NativeText) if key.startswith("Ctrl+") else key
                )
                shortcut = label(text, 13, True, "accent", mono=True)
                shortcut.setFixedWidth(126)
                line.addWidget(shortcut)
                line.addWidget(label(action, 13, False, "", True), 1)
                contents.addLayout(line)
            self.content.addWidget(box)
        self.actions.addStretch()
        self.actions.addWidget(button("Done", self.accept, "primary"))
