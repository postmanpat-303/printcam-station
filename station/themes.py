"""Palette tokens apply to interface elements only. Camera pixels are never tinted."""

from dataclasses import dataclass

from .catalog import ROOT


@dataclass(frozen=True)
class Theme:
    name: str
    bg: str
    panel: str
    well: str
    line: str
    text: str
    muted: str
    accent: str
    accent_ink: str
    secondary: str
    good: str
    warn: str
    bad: str
    light: bool = False

    def sheet(self):
        caret = (ROOT / "assets" / ("caret-ink.svg" if self.light else "caret.svg")).as_posix()
        return f"""
        QMainWindow, QDialog, QWidget#surface {{ background-color: {self.bg}; }}
        QWidget {{ color:{self.text}; selection-background-color:{self.accent}; selection-color:{self.accent_ink}; }}
        QLabel {{ background:transparent; border:none; }}
        QLabel[role="muted"] {{ color:{self.muted}; }}
        QLabel[role="accent"] {{ color:{self.accent}; }}
        QLabel[role="secondary"] {{ color:{self.secondary}; }}
        QLabel[role="warn"] {{ color:{self.warn}; }}
        QLabel[role="bad"] {{ color:{self.bad}; }}
        QLabel[role="good"] {{ color:{self.good}; }}
        QFrame#card, QFrame#box {{ border:1px solid {self.line}; border-radius:14px; background:{self.panel}; }}
        QFrame#rail {{ background:{self.panel}; border:none; border-bottom:1px solid {self.line}; }}
        QFrame#split {{ background:{self.line}; border:none; }}
        QPushButton, QToolButton {{ border:1px solid {self.line}; border-radius:8px; background:{self.panel}; padding:7px 12px; font-weight:600; }}
        QPushButton[role="icon"] {{ padding:0; border:1px solid transparent; background:transparent; }}
        QPushButton[role="quiet"] {{ border:1px solid transparent; background:transparent; color:{self.muted}; }}
        QPushButton[role="small"] {{ padding:4px 10px; background:{self.well}; }}
        QPushButton[role="danger"] {{ color:{self.bad}; border:none; background:transparent; }}
        QPushButton:hover, QPushButton[role="icon"]:hover,QPushButton[role="quiet"]:hover,
        QPushButton[role="small"]:hover,QPushButton[role="danger"]:hover {{ color:{self.accent}; border:1px solid {self.accent}; background:{self.well}; }}
        QPushButton[role="primary"] {{ border:1px solid {self.accent}; background:{self.accent}; color:{self.accent_ink}; }}
        QPushButton[role="primary"]:hover {{ border:1px solid {self.text}; background:{self.text}; color:{self.bg}; }}
        QPushButton[role="coffee"] {{ border:1px solid #ffdc35; color:#241d08; background:#ffdc35; padding:10px 18px; }}
        QPushButton[role="coffee"]:hover {{ border:1px solid #241d08; background:#ffe974; }}
        QPushButton:focus, QLineEdit:focus,QComboBox:focus,QListWidget:focus {{ border:2px solid {self.secondary}; }}
        QPushButton:disabled, QLineEdit:disabled {{ color:{self.muted}; background:{self.well}; }}
        QComboBox,QLineEdit,QSpinBox {{ background:{self.well}; color:{self.text}; padding:6px 9px; border:1px solid {self.line}; border-radius:7px; min-height:21px; }}
        QComboBox::drop-down {{ border:none; width:24px; }}
        QComboBox::down-arrow {{ image:url("{caret}"); width:14px; height:14px; }}
        QCheckBox {{ spacing:9px; padding:3px 0; }}
        QCheckBox::indicator {{ width:16px; height:16px; border-radius:5px; background:{self.well}; border:1px solid {self.muted}; }}
        QCheckBox::indicator:checked {{ background:{self.accent}; border:3px solid {self.panel}; width:12px; height:12px; }}
        QCheckBox:focus {{ color:{self.secondary}; }}
        QCheckBox:disabled, QComboBox:disabled {{ color:{self.muted}; }}
        QCheckBox::indicator:disabled:checked {{ background:{self.muted}; }}
        QCheckBox::indicator:disabled:unchecked {{ border:1px solid {self.line}; }}
        QAbstractItemView, QMenu {{ border:1px solid {self.line}; border-radius:6px; background:{self.panel}; alternate-background-color:{self.well}; outline:none; }}
        QAbstractItemView::item, QMenu::item {{ padding:8px; }}
        QAbstractItemView::item:selected, QMenu::item:selected {{ background:{self.accent}; color:{self.accent_ink}; }}
        QAbstractItemView::item:hover:!selected {{ background:{self.well}; color:{self.accent}; }}
        QScrollArea,QScrollArea > QWidget > QWidget {{ border:none; background:transparent; }}
        QScrollBar:vertical {{ border:none; width:11px; background:transparent; }}
        QScrollBar::handle:vertical {{ background:{self.line}; border-radius:4px; min-height:28px; }}
        QScrollBar::handle:vertical:hover {{ background:{self.muted}; }}
        QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {{height:0;}}
        QProgressBar {{ border:none; border-radius:2px; background:{self.line}; }}
        QProgressBar::chunk {{ border:none; border-radius:2px; background:{self.accent}; }}
        QSlider::groove:horizontal {{ height:5px; background:{self.line}; border-radius:2px; }}
        QSlider::sub-page:horizontal {{background:{self.accent}; border-radius:2px; }}
        QSlider::handle:horizontal {{ width:15px; margin:-5px 0; border-radius:7px; background:{self.accent}; }}
        QToolTip {{ background:{self.panel}; color:{self.text}; border:1px solid {self.line}; padding:6px; }}
        """


THEMES = {
    t.name: t
    for t in (
        Theme(
            "Standard Dark",
            "#0e1116",
            "#191e25",
            "#10151b",
            "#303941",
            "#f1f5f8",
            "#a9b5c3",
            "#62e7c2",
            "#071e19",
            "#9ac5ff",
            "#78e9bc",
            "#ffc275",
            "#ff949a",
        ),
        Theme(
            "Synthwave",
            "#120d27",
            "#24163e",
            "#180f31",
            "#503567",
            "#fff2fd",
            "#c9aedf",
            "#ff73cc",
            "#27072a",
            "#5eeaff",
            "#68f9e3",
            "#ffd177",
            "#ff957e",
        ),
        Theme(
            "Star Wars",
            "#060b18",
            "#111a2b",
            "#090f1d",
            "#33425a",
            "#f6f7fe",
            "#b2bfd7",
            "#ffdb57",
            "#211c06",
            "#8fd4ff",
            "#81edce",
            "#ffb175",
            "#ff8885",
        ),
        Theme(
            "The Matrix",
            "#020904",
            "#08170d",
            "#051209",
            "#214a30",
            "#e1ffea",
            "#97c6a4",
            "#53ff8e",
            "#011b09",
            "#b4ff52",
            "#72ff8d",
            "#f0de70",
            "#ff998c",
        ),
        Theme(
            "Deep Sea",
            "#04141f",
            "#0b2637",
            "#061b2b",
            "#25485c",
            "#e3faff",
            "#a3c8da",
            "#52dbff",
            "#032534",
            "#6bffca",
            "#68ecc5",
            "#ffca78",
            "#ff9c99",
        ),
        Theme(
            "Solar Flare",
            "#18100f",
            "#291d1a",
            "#1f1312",
            "#533831",
            "#fff3ec",
            "#d4b8aa",
            "#ff985f",
            "#381408",
            "#ffcf6a",
            "#7fe1b4",
            "#ffd37f",
            "#ff8c9b",
        ),
        Theme(
            "Arctic Lab",
            "#edf2f7",
            "#ffffff",
            "#e5edf6",
            "#c0cddd",
            "#13283c",
            "#425970",
            "#0058b0",
            "#ffffff",
            "#7042ae",
            "#006342",
            "#855000",
            "#ad242b",
            True,
        ),
        Theme(
            "High Contrast",
            "#000000",
            "#080808",
            "#000000",
            "#b9b9b9",
            "#ffffff",
            "#ececec",
            "#ffff00",
            "#000000",
            "#00ffff",
            "#92ff9e",
            "#ffca66",
            "#ff8686",
        ),
    )
}
DEFAULT_THEME = next(iter(THEMES.values()))
