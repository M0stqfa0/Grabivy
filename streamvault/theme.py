"""StreamVault's native Qt theme and navigation icons."""

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QPolygonF

PALETTES = {
    "light": {
        "canvas": "#f4f5ef",
        "surface": "#ffffff",
        "subtle": "#f5f8f2",
        "text": "#142a24",
        "muted": "#4d6258",
        "border": "#dbe4d9",
        "accent": "#08634c",
        "accent_hover": "#07523f",
        "accent_text": "#ffffff",
        "soft_accent": "#e3f1e8",
        "danger": "#a12d33",
        "warning": "#865000",
        "track": "#e2eae1",
        "highlight": "#a5d9c3",
    },
    "dark": {
        "canvas": "#111b18",
        "surface": "#192622",
        "subtle": "#202e29",
        "text": "#e9f4ec",
        "muted": "#aac0b4",
        "border": "#354840",
        "accent": "#95dfbf",
        "accent_hover": "#b4ebd3",
        "accent_text": "#09291e",
        "soft_accent": "#26483b",
        "danger": "#ff9b9d",
        "warning": "#ffcf83",
        "track": "#30433a",
        "highlight": "#76caaa",
    },
}


def stylesheet(theme: str) -> str:
    p = PALETTES.get(theme, PALETTES["light"])
    return f"""
        QWidget {{
            font-family: "Segoe UI", "Noto Sans", sans-serif;
            font-size: 14px; color: {p["text"]};
        }}
        QMainWindow, QWidget#canvas, QWidget#scrollBody, QScrollArea {{
            background: {p["canvas"]};
        }}
        QScrollArea {{ border: none; }}
        QFrame#sidebar, QFrame#sidebar QLabel {{
            background: #112d25; color: #b4cbbf;
        }}
        QFrame#sidebar QLabel#brand {{ color: #f3fff6; font-size: 23px; font-weight: 700; }}
        QFrame#sidebar QLabel#sidebarMeta {{ color: #c1d6ca; font-size: 12px; }}
        QFrame#sidebar QPushButton {{
            background: transparent; border: 1px solid transparent; border-radius: 8px;
            color: #d6e9de; text-align: left; padding: 9px 11px;
        }}
        QFrame#sidebar QPushButton:hover {{ background: #1a3c31; }}
        QFrame#sidebar QPushButton:checked {{
            color: #ebfff3; font-weight: 700; background: #285144;
        }}
        QFrame#sidebar QPushButton:focus {{ border: 1px solid #a5d9c3; }}
        QLabel#title, QLabel#pageTitle {{ font-size: 36px; font-weight: 700; }}
        QLabel#sectionTitle {{ font-size: 20px; font-weight: 700; }}
        QLabel#muted {{ color: {p["muted"]}; }}
        QLabel#small {{ color: {p["muted"]}; font-size: 12px; }}
        QLabel#metric {{ font-size: 20px; font-weight: 700; }}
        QLabel#selectionTitle {{ font-size: 18px; font-weight: 600; }}
        QLabel#feedback {{ color: {p["muted"]}; }}
        QLabel#feedback[tone="error"] {{ color: {p["danger"]}; }}
        QLabel#feedback[tone="warning"] {{ color: {p["warning"]}; }}
        QLabel#feedback[tone="success"] {{ color: {p["accent"]}; }}
        QLabel#pill {{
            color: {p["accent"]}; background: {p["soft_accent"]};
            border-radius: 9px; padding: 4px 9px; font-size: 12px; font-weight: 600;
        }}
        QFrame#surface {{
            background: {p["surface"]}; border: 1px solid {p["border"]}; border-radius: 12px;
        }}
        QFrame#divider {{ background: {p["border"]}; max-height: 1px; border: none; }}
        QPushButton, QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
            background: {p["surface"]}; border: 1px solid {p["border"]};
            border-radius: 7px; padding: 7px 10px; min-height: 22px;
            selection-color: {p["text"]}; selection-background-color: {p["highlight"]};
        }}
        QLineEdit#urlInput {{ padding: 9px 12px; }}
        QPushButton {{ font-weight: 600; }}
        QPushButton:hover {{ background: {p["subtle"]}; border-color: {p["highlight"]}; }}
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
        QProgressBar {{
            background: {p["track"]}; border: 0; border-radius: 3px; text-align: center;
        }}
        QProgressBar::chunk {{ background: {p["accent"]}; border-radius: 3px; }}
        QToolTip {{
            background: {p["surface"]}; color: {p["text"]};
            border: 1px solid {p["border"]}; padding: 4px;
        }}
    """


def app_icon() -> QIcon:
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#b9f2d3"))
    painter.drawRoundedRect(1, 1, 62, 62, 15, 15)
    pen = QPen(QColor("#133a2b"), 4.5)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPolyline(QPolygonF([
        QPointF(16, 37), QPointF(16, 47), QPointF(48, 47), QPointF(48, 37),
    ]))
    painter.drawLine(32, 16, 32, 37)
    painter.drawPolyline(QPolygonF([
        QPointF(24, 29), QPointF(32, 37), QPointF(40, 29),
    ]))
    painter.end()
    return QIcon(pixmap)


def nav_icon(name: str) -> QIcon:
    pixmap = QPixmap(32, 32)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor("#b9d7c8"), 2.1)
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
    }
    for path in paths.get(name, []):
        painter.drawPolyline(QPolygonF([QPointF(x, y) for x, y in path]))
    painter.end()
    return QIcon(pixmap)
