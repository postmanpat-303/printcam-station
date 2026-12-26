"""Desktop delivery is optional. No background service, messages on startup or alerts in demos."""

from PySide6.QtWidgets import QSystemTrayIcon

from .alerts import Notices


def supported():
    return QSystemTrayIcon.isSystemTrayAvailable() and QSystemTrayIcon.supportsMessages()


class Desktop:
    def __init__(self, owner):
        self.owner = owner
        self.pending = Notices()
        self.tray = None

    def close(self):
        if self.tray:
            self.tray.hide()
            self.tray.deleteLater()
            self.tray = None
        self.pending = Notices()

    def activate(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.open_center()

    def open_center(self):
        w = self.owner
        if w.isMinimized():
            w.showNormal()
        w.raise_()
        w.activateWindow()
        if not w.has_modal():
            if w.demo and not w.offline:
                w.toggle_demo()
            w.show_activity()

    def sync(self):
        w = self.owner
        if w.offline or not w.wall.alerts.enabled:
            if self.tray:
                self.close()
            return
        if not self.tray and supported():
            self.tray = QSystemTrayIcon(w.windowIcon(), w)
            self.tray.setToolTip("PrintCam Station")
            self.tray.messageClicked.connect(self.open_center)
            self.tray.activated.connect(self.activate)
            self.tray.show()
        elif self.tray:
            self.tray.setIcon(w.windowIcon())

    def send(self, now, clock):
        w = self.owner
        if self.pending.due is None:
            return
        if not self.tray:
            self.sync()
        text = self.pending.take(
            now,
            clock,
            w.wall.alerts,
            {d.uid: i for i, d in enumerate(w.wall.devices, 1)},
            w.activity.issues,
        )
        if text and self.tray:
            self.tray.showMessage("PrintCam Station", text, QSystemTrayIcon.MessageIcon.Information, 7000)
