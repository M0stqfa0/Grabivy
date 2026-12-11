"""Pickup's native Qt theme and navigation icons."""

from pathlib import Path

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import (
    QColor,
    QIcon,
    QPainter,
    QPen,
    QPixmap,
    QPolygonF,
)

PALETTES = {
    "light": {
        "canvas": "#f1f3f6",
        "surface": "#ffffff",
        "subtle": "#f5f7fa",
        "text": "#202630",
        "muted": "#535e70",
        "border": "#d4dbe5",
        "accent": "#2459d6",
        "accent_hover": "#1e49b2",
        "accent_text": "#ffffff",
        "soft_accent": "#e5edfc",
        "danger": "#a12d33",
        "warning": "#865000",
        "success": "#157060",
        "track": "#dce3ec",
        "progress": "#2459d6",
        "highlight": "#d3e2ff",
        "highlight_text": "#1e2d48",
        "sidebar": "#fafbfd",
        "scroll": "#748297",
    },
    "dark": {
        "canvas": "#111317",
        "surface": "#191c22",
        "subtle": "#21252c",
        "text": "#f2f4f8",
        "muted": "#aab3c0",
        "border": "#303641",
        "accent": "#2860e8",
        "accent_hover": "#2455d0",
        "accent_text": "#ffffff",
        "soft_accent": "#2b333e",
        "danger": "#ff9b9d",
        "warning": "#ffcf83",
        "success": "#7adecb",
        "track": "#39414d",
        "progress": "#5388ff",
        "highlight": "#304669",
        "highlight_text": "#ffffff",
        "sidebar": "#16191e",
        "scroll": "#677386",
    },
}


def stylesheet(theme: str) -> str:
    p = PALETTES.get(theme, PALETTES["light"])
    arrow = Path(__file__).with_name("assets") / f"chevron-{theme}.png"
    up_arrow = arrow.with_name(f"chevron-up-{theme}.png")
    return f"""
        QWidget {{
            font-family: "Segoe UI", "Noto Sans", sans-serif;
            font-size: 14px; color: {p["text"]};
        }}
        QMainWindow, QWidget#canvas, QWidget#scrollBody, QScrollArea {{
            background: {p["canvas"]};
        }}
        QScrollArea {{ border: none; }}
        QFrame#sidebar {{
            background: {p["sidebar"]}; border-right: 1px solid {p["border"]};
        }}
        QFrame#sidebar QLabel#brand {{ font-size: 25px; font-weight: 700; }}
        QLabel#brandSubtitle {{ color: {p["muted"]}; font-size: 11px; }}
        QLabel#navHeading {{ color: {p["muted"]}; font-size: 11px; font-weight: 700; padding: 4px 8px; }}
        QFrame#workspaceFooter QLabel#sidebarMeta {{ color: {p["muted"]}; font-size: 12px; }}
        QPushButton#navItem {{
            background: transparent; border: 1px solid transparent; border-radius: 8px;
            color: {p["muted"]}; text-align: left; padding: 5px 8px;
        }}
        QPushButton#navItem:hover {{ background: {p["subtle"]}; color: {p["text"]}; }}
        QPushButton#navItem:checked {{
            color: {p["text"]}; font-weight: 700; background: {p["soft_accent"]};
            border-left: 3px solid {p["progress"]}; padding-left: 6px;
        }}
        QPushButton#navItem:focus, QPushButton#themeOption:focus {{
            border: 1px solid {p["accent"]};
        }}
        QFrame#themeSwitch {{
            background: {p["subtle"]}; border: 1px solid {p["border"]}; border-radius: 10px;
        }}
        QPushButton#themeOption {{
            border: 1px solid transparent; background: transparent; font-size: 12px;
            color: {p["muted"]}; padding: 3px 6px; min-height: 24px;
        }}
        QPushButton#themeOption:hover {{ color: {p["text"]}; background: {p["surface"]}; }}
        QPushButton#themeOption:checked {{
            color: {p["text"]}; background: {p["surface"]}; border-color: {p["border"]};
        }}
        QLabel#title, QLabel#pageTitle {{ font-size: 28px; font-weight: 700; }}
        QLabel#sectionTitle {{ font-size: 17px; font-weight: 700; }}
        QLabel#emptyTitle {{ font-size: 17px; font-weight: 600; }}
        QLabel#iconTile {{
            color: {p["accent"]}; background: {p["soft_accent"]}; border-radius: 11px;
        }}
        QLabel#muted {{ color: {p["muted"]}; }}
        QLabel#small {{ color: {p["muted"]}; font-size: 12px; }}
        QLabel#metric {{ font-size: 22px; font-weight: 700; }}
        QLabel#selectionTitle {{ font-size: 18px; font-weight: 600; }}
        QLabel#feedback {{ color: {p["muted"]}; }}
        QLabel#feedback[tone="error"] {{ color: {p["danger"]}; }}
        QLabel#feedback[tone="warning"] {{ color: {p["warning"]}; }}
        QLabel#feedback[tone="success"] {{ color: {p["success"]}; }}
        QLabel#pill {{
            color: {p["accent"]}; background: {p["soft_accent"]};
            border-radius: 9px; padding: 4px 9px; font-size: 12px; font-weight: 600;
        }}
        QFrame#surface {{
            background: {p["surface"]}; border: 1px solid {p["border"]}; border-radius: 14px;
        }}
        QFrame#capture, QFrame#queueSelection {{
            background: {p["surface"]}; border: 1px solid {p["border"]}; border-radius: 8px;
        }}
        QFrame#workspaceFooter {{
            background: {p["sidebar"]}; border-top: 1px solid {p["border"]};
        }}
        QFrame#summary {{
            background: {p["subtle"]}; border: 1px solid {p["border"]}; border-radius: 10px;
        }}
        QFrame#divider {{ background: {p["border"]}; max-height: 1px; border: none; }}
        QPushButton, QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
            background: {p["surface"]}; border: 1px solid {p["border"]};
            border-radius: 8px; padding: 7px 11px; min-height: 22px;
            selection-color: {p["highlight_text"]}; selection-background-color: {p["highlight"]};
        }}
        QLineEdit#urlInput {{ padding: 10px 13px; }}
        QComboBox {{ combobox-popup: 0; }}
        QComboBox::drop-down {{ border: none; width: 24px; }}
        QComboBox::down-arrow {{ image: url("{arrow.as_posix()}"); width: 12px; height: 8px; }}
        QSpinBox, QDoubleSpinBox {{ padding-right: 36px; }}
        QSpinBox::up-button, QSpinBox::down-button,
        QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{
            subcontrol-origin: border; width: 28px; height: 17px;
            background: {p["subtle"]}; border: 1px solid {p["border"]};
        }}
        QSpinBox::up-button, QDoubleSpinBox::up-button {{
            subcontrol-position: top right; border-top-right-radius: 8px;
        }}
        QSpinBox::down-button, QDoubleSpinBox::down-button {{
            subcontrol-position: bottom right; border-bottom-right-radius: 8px;
        }}
        QSpinBox::up-button:hover, QSpinBox::down-button:hover,
        QDoubleSpinBox::up-button:hover, QDoubleSpinBox::down-button:hover {{
            background: {p["soft_accent"]};
        }}
        QSpinBox::up-button:pressed, QSpinBox::down-button:pressed,
        QDoubleSpinBox::up-button:pressed, QDoubleSpinBox::down-button:pressed {{
            background: {p["track"]};
        }}
        QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{
            image: url("{up_arrow.as_posix()}"); width: 12px; height: 8px;
        }}
        QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{
            image: url("{arrow.as_posix()}"); width: 12px; height: 8px;
        }}
        QSpinBox::up-arrow:disabled, QSpinBox::down-arrow:disabled,
        QDoubleSpinBox::up-arrow:disabled, QDoubleSpinBox::down-arrow:disabled {{
            image: none;
        }}
        QSpinBox::up-button:off, QSpinBox::down-button:off,
        QDoubleSpinBox::up-button:off, QDoubleSpinBox::down-button:off {{
            background: {p["surface"]};
        }}
        QSpinBox::up-arrow:off, QDoubleSpinBox::up-arrow:off {{
            image: url("{arrow.with_name('chevron-up-disabled.png').as_posix()}");
        }}
        QSpinBox::down-arrow:off, QDoubleSpinBox::down-arrow:off {{
            image: url("{arrow.with_name('chevron-disabled.png').as_posix()}");
        }}
        QPushButton {{ font-weight: 600; }}
        QPushButton:hover {{ background: {p["subtle"]}; border-color: {p["highlight"]}; }}
        QPushButton:pressed {{ background: {p["soft_accent"]}; }}
        QPushButton#primary, QPushButton#primaryButton {{
            background: {p["accent"]}; color: {p["accent_text"]}; border-color: {p["accent"]};
            padding-left: 19px; padding-right: 19px;
        }}
        QPushButton#primary:hover, QPushButton#primaryButton:hover {{ background: {p["accent_hover"]}; }}
        QPushButton:focus, QLineEdit:focus, QComboBox:focus, QSpinBox:focus,
        QDoubleSpinBox:focus, QListWidget:focus, QTableWidget:focus, QPlainTextEdit:focus {{
            border: 1px solid {p["accent"]};
        }}
        QPushButton#primary:focus, QPushButton#primaryButton:focus {{ border: 1px solid {p["text"]}; }}
        QPushButton:disabled, QPushButton#primary:disabled, QPushButton#primaryButton:disabled {{
            color: {p["muted"]}; background: {p["subtle"]}; border-color: {p["border"]};
        }}
        QComboBox QAbstractItemView, QListWidget, QPlainTextEdit {{
            background: {p["surface"]}; border: 1px solid {p["border"]}; border-radius: 6px;
            selection-color: {p["text"]}; selection-background-color: {p["soft_accent"]};
        }}
        QComboBox QAbstractItemView::item {{ min-height: 24px; padding: 2px 8px; }}
        QPlainTextEdit {{ padding: 6px; }}
        QListWidget::item {{ padding: 6px; }}
        QTableWidget {{
            background: {p["surface"]}; alternate-background-color: {p["subtle"]};
            border: 1px solid {p["border"]}; border-radius: 8px;
            selection-color: {p["text"]}; selection-background-color: {p["soft_accent"]};
            gridline-color: {p["border"]};
        }}
        QTableWidget::item {{ padding-left: 9px; padding-right: 9px; }}
        QHeaderView::section {{
            color: {p["muted"]}; background: {p["subtle"]};
            border: none; border-bottom: 1px solid {p["border"]};
            padding: 10px 9px; font-size: 12px; font-weight: 600;
        }}
        QScrollBar:vertical {{ background: {p["canvas"]}; width: 12px; margin: 1px 0; }}
        QScrollBar::handle:vertical {{
            background: {p["scroll"]}; border-radius: 4px; min-height: 24px; margin: 0 2px;
        }}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
        QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
        QProgressBar {{
            background: {p["track"]}; border: 0; border-radius: 3px; text-align: center;
        }}
        QProgressBar::chunk {{ background: {p["progress"]}; border-radius: 3px; }}
        QToolTip {{
            background: {p["surface"]}; color: {p["text"]};
            border: 1px solid {p["border"]}; padding: 4px;
        }}
    """


def _pickup_pixmap(size: int, *, monochrome: bool = False) -> QPixmap:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(size / 64, size / 64)
    painter.setPen(Qt.PenStyle.NoPen)
    paper = ((17, 7), (34, 7), (34, 20), (47, 20), (47, 38), (17, 38))
    fold = ((38, 7), (47, 16), (38, 16))
    tray = ((4, 31), (12, 31), (12, 40), (17, 44), (47, 44), (52, 40),
            (52, 31), (60, 31), (60, 49), (51, 58), (13, 58), (4, 49))
    for path, color in ((paper, "#8fb9fa"), (fold, "#608adc"), (tray, "#2861e7")):
        if monochrome and path == fold:
            continue
        painter.setBrush(QColor("#577dd8" if monochrome else color))
        painter.drawPolygon(QPolygonF([QPointF(x, y) for x, y in path]))
    painter.end()
    return pixmap


def app_icon(*, monochrome: bool = False) -> QIcon:
    icon = QIcon()
    sizes = (16, 20, 24, 32) if monochrome else (16, 24, 32, 48, 64, 128, 256)
    for size in sizes:
        icon.addPixmap(_pickup_pixmap(size, monochrome=monochrome))
    return icon


def nav_icon(name: str, color: str) -> QIcon:
    pixmap = QPixmap(32, 32)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor(color), 2.1)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    paths = {
        "Downloads": [
            [(16, 4), (16, 19)], [(10, 13), (16, 19), (22, 13)],
            [(5, 21), (5, 27), (27, 27), (27, 21)],
        ],
        "History": [
            [(5, 7), (5, 14), (12, 14)], [(16, 10), (16, 17), (21, 19)],
            [(5, 14), (8, 9), (12, 6), (18, 5), (24, 8), (27, 13), (27, 19),
             (24, 24), (19, 27), (13, 27), (8, 24)],
        ],
        "Active": [[(5, 17), (11, 17), (15, 8), (19, 23), (23, 15), (27, 15)]],
        "Queued": [[(6, 8), (26, 8)], [(6, 16), (26, 16)], [(6, 24), (26, 24)]],
        "Paused": [[(12, 7), (12, 25)], [(21, 7), (21, 25)]],
        "Video & playlists": [
            [(5, 6), (27, 6), (27, 26), (5, 26), (5, 6)], [(13, 11), (21, 16), (13, 21), (13, 11)],
        ],
        "Statistics": [
            [(5, 5), (5, 27), (28, 27)], [(11, 22), (11, 17)],
            [(18, 22), (18, 12)], [(25, 22), (25, 7)],
        ],
        "Settings": [
            [(5, 8), (13, 8)], [(18, 8), (27, 8)], [(15, 5), (15, 11)],
            [(5, 16), (21, 16)], [(25, 16), (27, 16)], [(23, 13), (23, 19)],
            [(5, 24), (9, 24)], [(14, 24), (27, 24)], [(12, 21), (12, 27)],
        ],
        "Converter": [
            [(5, 10), (26, 10), (20, 4)], [(27, 22), (6, 22), (12, 28)],
        ],
        "Link": [
            [(13, 10), (18, 5), (23, 4), (27, 8), (26, 13), (21, 18)],
            [(11, 14), (6, 19), (5, 24), (9, 28), (14, 27), (19, 22)],
            [(12, 20), (20, 12)],
        ],
        "Light": [
            [(16, 3), (16, 6)], [(16, 26), (16, 29)], [(3, 16), (6, 16)],
            [(26, 16), (29, 16)], [(7, 7), (9, 9)], [(23, 23), (25, 25)],
            [(7, 25), (9, 23)], [(23, 9), (25, 7)],
        ],
        "Dark": [
            [(14, 5), (11, 10), (11, 16), (15, 21), (21, 22), (27, 19), (24, 25),
             (18, 28), (12, 27), (6, 23), (4, 17), (6, 11), (10, 7), (14, 5)],
        ],
    }
    for path in paths.get(name, []):
        painter.drawPolyline(QPolygonF([QPointF(x, y) for x, y in path]))
    if name == "Light":
        painter.drawEllipse(QPointF(16, 16), 6, 6)
    painter.end()
    return QIcon(pixmap)
