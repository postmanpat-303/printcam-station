"""Confirm a numeric address returned by the local name resolver."""

import queue
import threading

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QComboBox

from .devices import private
from .localname import lookup
from .widgets import Dialog, button, label


class AddressChoice(Dialog):
    def __init__(self, owner, name):
        super().__init__(owner, "Find the local address", 506, 361)
        self.name = name
        self.address = ""
        self.content.addWidget(label(name, 16, True, "accent", True, mono=True))
        self.info = label("Checking this name on your local network…", 14, False, "", True)
        self.content.addWidget(self.info)
        self.options = QComboBox()
        self.options.setAccessibleName("Local IPv4 address")
        self.options.currentIndexChanged.connect(self.validate)
        self.options.hide()
        self.content.addWidget(self.options)
        self.content.addWidget(
            label(
                "Check the IP before using an access code. PrintCam saves the address you choose and won’t switch to a new one automatically.",
                13,
                False,
                "muted",
                True,
            )
        )
        self.retry = button("Try again", self.run, "quiet", "retry")
        self.actions.addWidget(self.retry)
        self.actions.addStretch()
        self.actions.addWidget(button("Cancel", self.reject))
        self.use = button("Use address", self.choose, "primary", "check")
        self.actions.addWidget(self.use)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.result_queue = None
        self.run()

    def run(self):
        self.options.clear()
        self.options.hide()
        self.retry.hide()
        self.use.setEnabled(False)
        self.info.setText("Looking for this name on your local network…")
        self.result_queue = queue.SimpleQueue()
        threading.Thread(
            target=lookup, args=(self.name, self.result_queue), name="PrintCam local name", daemon=True
        ).start()
        self.timer.start(75)

    def poll(self):
        try:
            addresses = self.result_queue.get_nowait()
        except queue.Empty:
            return
        self.timer.stop()
        self.retry.show()
        if not addresses:
            self.info.setText(
                "No private IPv4 address found. Check the name and Wi-Fi network or enter the IP manually."
            )
            return
        if len(addresses) > 1:
            self.info.setText("More than one device answered. Choose the address you recognise.")
            self.options.addItem("Select an address…", "")
        else:
            self.info.setText("One private IPv4 address found. Is this your device?")
        for ip in addresses:
            self.options.addItem(ip, ip)
        self.options.show()
        self.validate()

    def validate(self, *_):
        self.use.setEnabled(private(self.options.currentData()))

    def choose(self):
        address = self.options.currentData()
        if private(address):
            self.address = address
            self.accept()

    def done(self, result):
        self.timer.stop()
        super().done(result)
