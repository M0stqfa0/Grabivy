"""Native desktop views for Pickup."""

from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from PySide6.QtCore import (
    QBuffer,
    QByteArray,
    QEasingCurve,
    QIODevice,
    QPropertyAnimation,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QUrl,
)
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QImageReader,
    QKeySequence,
    QPainter,
    QPalette,
    QPixmap,
    QShortcut,
)
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QSystemTrayIcon,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import APP_DISPLAY_NAME, APP_NAME, __version__
from .converter import ConverterPage
from .engines import is_media_filename
from .models import Analysis, FormatChoice, MediaItem, media_identity
from .theme import PALETTES, app_icon, nav_icon, stylesheet
from .updates import LATEST_RELEASE_API, available_update

STATUS_LABELS = {
    "queued": "Queued",
    "downloading": "Downloading",
    "processing": "Processing",
    "paused": "Paused",
    "cancelled": "Cancelled",
    "completed": "Completed",
    "failed": "Needs attention",
}
TERMINAL = {"cancelled", "completed", "failed"}
VIDEO_PLAYLISTS = "Video & playlists"
QUEUE_FILTERS = {
    "Active": {"downloading", "processing"},
    "Queued": {"queued"},
    "Paused": {"paused"},
}
UPDATE_RETRYABLE_ERRORS = {
    QNetworkReply.NetworkError.ConnectionRefusedError,
    QNetworkReply.NetworkError.RemoteHostClosedError,
    QNetworkReply.NetworkError.HostNotFoundError,
    QNetworkReply.NetworkError.TimeoutError,
    QNetworkReply.NetworkError.TemporaryNetworkFailureError,
    QNetworkReply.NetworkError.UnknownNetworkError,
}

def _label(text: str = "", name: str = "", wrap: bool = False) -> QLabel:
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setObjectName(name)
    widget.setWordWrap(wrap)
    return widget


def _button(text: str, *, primary: bool = False) -> QPushButton:
    widget = QPushButton(text)
    if primary:
        widget.setObjectName("primary")
    return widget


def _box(name: str = "surface") -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame()
    frame.setObjectName(name)
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(18, 17, 18, 17)
    layout.setSpacing(12)
    return frame, layout


def _row(*widgets: QWidget | None) -> QHBoxLayout:
    layout = QHBoxLayout()
    layout.setSpacing(8)
    for widget in widgets:
        if widget is None:
            layout.addStretch()
        else:
            layout.addWidget(widget)
    return layout


def _bytes(value: float | None) -> str:
    if value is None:
        return "Unknown"
    size = float(value)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(size) < 1000 or unit == "TB":
            precision = 0 if unit in {"B", "KB"} else 1
            return f"{size:,.{precision}f} {unit}"
        size /= 1000
    return "Unknown"


def _duration(seconds: float | None) -> str:
    if seconds is None:
        return "—"
    hours, remainder = divmod(max(0, int(seconds)), 3600)
    minutes, remainder = divmod(remainder, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{remainder:02d}"
    return f"{minutes}:{remainder:02d}"


def _download_urls(text: str) -> list[str]:
    urls = []
    for part in text.split():
        try:
            url = urlsplit(part)
        except ValueError:
            continue
        if (url.scheme in {"https", "http"} and url.hostname) or url.scheme == "magnet":
            urls.append(part)
    return list(dict.fromkeys(urls))


class ProgressDelegate(QStyledItemDelegate):
    """Keep percentage text accessible while rendering a compact progress bar."""

    def __init__(self, table: JobTable) -> None:
        super().__init__(table)
        self.table = table

    def paint(self, painter, option, index) -> None:
        label = index.data()
        percent = index.data(Qt.ItemDataRole.UserRole)
        if percent is None:
            super().paint(painter, option, index)
            return
        item = QStyleOptionViewItem(option)
        self.initStyleOption(item, index)
        item.text = ""
        item.widget.style().drawControl(QStyle.ControlElement.CE_ItemViewItem, item, painter, item.widget)
        p = PALETTES[self.table.theme]
        area = item.rect.adjusted(9, 1, -9, -1)
        track = QRectF(area.left(), area.bottom() - 8, max(1, area.width()), 4)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(p["track"]))
        painter.drawRoundedRect(track, 2, 2)
        track.setWidth(track.width() * percent / 100)
        painter.setBrush(QColor(p["muted"] if "Paused" in label else p["progress"]))
        painter.drawRoundedRect(track, 2, 2)
        painter.setPen(QColor(p["text"]))
        painter.drawText(area.adjusted(0, 3, 0, -10), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, label)
        painter.restore()


class JobTable(QTableWidget):
    def __init__(self, *, history: bool = False) -> None:
        super().__init__(0, 4 if history else 5)
        self.history = history
        self.theme = "light"
        if not history:
            self.setItemDelegateForColumn(1, ProgressDelegate(self))
        self.empty_label = _label("", "muted", True)
        self.empty_label.setParent(self.viewport())
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAccessibleName("Downloads")
        self.setHorizontalHeaderLabels(
            ["Name", "Status", "Progress", "Finished"] if history else ["Name", "Status", "Size", "Speed", "ETA"]
        )
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(44)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setShowGrid(False)
        self.setAlternatingRowColors(True)
        self.setWordWrap(False)
        header = self.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        widths = (132, 105, 138) if history else (152, 88, 98, 66)
        for column, width in enumerate(widths, start=1):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
            self.setColumnWidth(column, width)
        self.setMinimumHeight(124)
        self.ids: list[str] = []

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.empty_label.setGeometry(self.viewport().rect().adjusted(14, 10, -14, -10))

    def set_empty_text(self, message: str) -> None:
        self.empty_label.setText(message)
        self.empty_label.setVisible(not self.ids)
        self.empty_label.raise_()

    def selected_id(self) -> str | None:
        row = self.currentRow()
        return self.ids[row] if 0 <= row < len(self.ids) else None

    def set_jobs(self, jobs: list) -> None:
        selected = self.selected_id()
        new_ids = [job.id for job in jobs]
        if new_ids != self.ids:
            scroll = self.verticalScrollBar().value()
            self.setRowCount(0)
            self.ids = new_ids
            self.setRowCount(len(jobs))
            for row in range(len(jobs)):
                for column in range(self.columnCount()):
                    self.setItem(row, column, QTableWidgetItem())
            if selected in new_ids:
                self.selectRow(new_ids.index(selected))
            self.verticalScrollBar().setValue(scroll)
        for row, job in enumerate(jobs):
            progress = "—"
            if job.status == "completed":
                progress = "100%"
            elif job.total and job.downloaded is not None:
                progress = f"{min(100, max(0, job.downloaded / job.total * 100)):.0f}%"
            elif job.downloaded:
                progress = _bytes(job.downloaded)
            status = STATUS_LABELS.get(job.status, job.status)
            percent = int(progress[:-1]) if progress.endswith("%") else None
            if self.history:
                finished = datetime.fromtimestamp(job.finished_at).strftime("%d %b, %H:%M") if job.finished_at else "—"
                values = (job.item.title, status, progress, finished)
            else:
                if progress != "—":
                    status = f"{status} · {progress}"
                speed = f"{_bytes(job.speed)}/s" if job.status == "downloading" and job.speed else "—"
                eta = _duration(job.eta) if job.status == "downloading" and job.eta is not None else "—"
                values = (job.item.title, status, _bytes(job.total), speed, eta)
            for column, value in enumerate(values):
                cell = self.item(row, column)
                if cell is None:
                    continue
                if cell.text() != value:
                    cell.setText(value)
                if not self.history and column == 1 and cell.data(Qt.ItemDataRole.UserRole) != percent:
                    cell.setData(Qt.ItemDataRole.UserRole, percent)
                details = job.error if column == 1 and job.error else value
                if cell.toolTip() != details:
                    cell.setToolTip(details)


class MainWindow(QMainWindow):
    """Main window driven by the download controller on the Qt event loop."""

    def __init__(self, controller, *, portable: bool = False) -> None:
        super().__init__()
        self.controller = controller
        self._portable = portable
        self._update_url: str | None = None
        self.analysis = None
        self._jobs = {}
        self.batch_analyses: list[Analysis] = []
        self._destination: Path | None = None
        self._input_started = False
        self._thumbnail_reply = None
        self._network = QNetworkAccessManager(self)
        self._analysis_in_progress = False
        self._tool_setup: dict[str, tuple[str, int]] = {}
        self._clipboard_seen = ""
        self._last_output: Path | None = None
        self._current_page = "Downloads"
        self._queue_filter = "Downloads"
        self.close_to_tray = False
        self._active_theme = ""
        self._loaded_preferences: dict | None = None
        self.setWindowTitle(APP_DISPLAY_NAME)
        self.setWindowIcon(app_icon())
        self.setMinimumSize(860, 620)
        self.resize(1170, 770)
        self.setAcceptDrops(True)

        body = QWidget()
        body.setObjectName("canvas")
        root = QVBoxLayout(body)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.setCentralWidget(body)
        workspace = QWidget()
        columns = QHBoxLayout(workspace)
        columns.setContentsMargins(0, 0, 0, 0)
        columns.setSpacing(0)
        root.addWidget(workspace, 1)
        self.sidebar, navigation = self._sidebar()
        columns.addWidget(self.sidebar)
        self.pages = QStackedWidget()
        columns.addWidget(self.pages, 1)
        footer, footer_layout = _box("workspaceFooter")
        footer_layout.setContentsMargins(16, 6, 16, 6)
        self.clipboard_status = _label("", "small")
        self.tray_status = _label("", "small")
        self.tool_setup_row = QWidget()
        setup_layout = QHBoxLayout(self.tool_setup_row)
        setup_layout.setContentsMargins(0, 0, 0, 0)
        self.tool_setup_label = _label("", "small", wrap=True)
        self.tool_setup_progress = QProgressBar()
        self.tool_setup_progress.setAccessibleName("First-time tool setup progress")
        self.tool_setup_progress.setFixedSize(120, 8)
        self.tool_setup_progress.setTextVisible(False)
        setup_layout.addWidget(self.tool_setup_label, 1)
        setup_layout.addWidget(self.tool_setup_progress)
        footer_layout.addWidget(self.tool_setup_row)
        self.tool_setup_row.hide()
        footer_layout.addLayout(_row(self.sidebar_status, None, self.clipboard_status, self.tray_status))
        root.addWidget(footer)

        self.navigation = navigation
        converter = ConverterPage(self)
        converter_layout = converter.layout()
        if converter_layout is not None:
            converter_layout.setContentsMargins(32, 24, 32, 24)
        self._pages = {
            "Downloads": self._downloads_page(),
            "History": self._history_page(),
            "Converter": converter,
            "Statistics": self._statistics_page(),
            "Settings": self._settings_page(),
        }
        for name, page in self._pages.items():
            self.pages.addWidget(page)
            navigation[name].clicked.connect(lambda checked=False, target=name: self._show_page(target))
        navigation["Downloads"].setChecked(True)
        for name in QUEUE_FILTERS:
            navigation[name].clicked.connect(lambda checked=False, target=name: self._show_queue(target))
        navigation[VIDEO_PLAYLISTS].clicked.connect(self._focus_media)

        controller.jobs_changed.connect(self._refresh_jobs)
        controller.analysis_finished.connect(self._analysis_ready)
        controller.notice.connect(self._notice)
        controller.media_tool_status.connect(self._show_media_setup)
        controller.batch_analysis_finished.connect(self._set_batch_results)
        controller.completed.connect(self._show_completed)
        controller.busy_changed.connect(self._set_busy)
        controller.settings_changed.connect(self._load_settings)
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setInterval(2500)
        self._refresh_timer.timeout.connect(self._tick)
        self._refresh_timer.start()

        self._focus_url_shortcut = QShortcut(QKeySequence("Ctrl+L"), self)
        self._focus_url_shortcut.activated.connect(self._focus_url)
        self._load_settings()
        QApplication.clipboard().dataChanged.connect(self._capture_clipboard)
        self._refresh_jobs()
        self.url_input.setFocus()

    def closeEvent(self, event) -> None:
        if self.close_to_tray:
            self.hide()
            event.ignore()
            return
        super().closeEvent(event)

    def _sidebar(self) -> tuple[QFrame, dict[str, QPushButton]]:
        panel = QFrame()
        panel.setObjectName("sidebar")
        panel.setFixedWidth(206)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(14, 19, 14, 14)
        layout.setSpacing(3)
        mark = _label()
        mark.setPixmap(app_icon().pixmap(36, 36))
        mark.setFixedSize(36, 36)
        brand_box = _row()
        brand_box.setSpacing(9)
        brand_box.addWidget(mark)
        wordmark = QVBoxLayout()
        wordmark.setSpacing(0)
        wordmark.addWidget(_label(APP_NAME, "brand"))
        wordmark.addWidget(_label("Download Manager", "brandSubtitle"))
        brand_box.addLayout(wordmark, 1)
        layout.addLayout(brand_box)
        layout.addSpacing(15)
        navigation = {}
        group = QButtonGroup(panel)
        for name in ("Downloads", *QUEUE_FILTERS, "History", VIDEO_PLAYLISTS, "Converter", "Statistics", "Settings"):
            if name in {"Downloads", VIDEO_PLAYLISTS}:
                if name == VIDEO_PLAYLISTS:
                    layout.addSpacing(13)
                layout.addWidget(_label("Downloads" if name == "Downloads" else "Tools", "navHeading"))
            if name == "Settings":
                layout.addStretch()
            button = _button("All downloads" if name == "Downloads" else name)
            if name == VIDEO_PLAYLISTS:
                button.setText(name.replace("&", "&&"))
                button.setAccessibleName(name)
            button.setObjectName("navItem")
            button.setCheckable(True)
            button.setIconSize(QSize(18, 18))
            group.addButton(button)
            navigation[name] = button
            layout.addWidget(button)
        self.sidebar_status = _label("No active downloads", "sidebarMeta")
        layout.addSpacing(6)
        switch = QFrame()
        switch.setObjectName("themeSwitch")
        theme_layout = QHBoxLayout(switch)
        theme_layout.setContentsMargins(3, 3, 3, 3)
        theme_layout.setSpacing(3)
        theme_group = QButtonGroup(switch)
        self.theme_buttons: dict[str, QPushButton] = {}
        for theme in ("light", "dark"):
            button = _button(theme.title())
            button.setObjectName("themeOption")
            button.setAccessibleName(f"{theme.title()} theme")
            button.setIconSize(QSize(13, 13))
            button.setCheckable(True)
            button.clicked.connect(lambda checked=False, choice=theme: self._change_theme(choice))
            theme_group.addButton(button)
            self.theme_buttons[theme] = button
            theme_layout.addWidget(button, 1)
        layout.addWidget(switch)
        return panel, navigation

    @staticmethod
    def _page(title: str, description: str) -> tuple[QScrollArea, QVBoxLayout]:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName("scrollBody")
        content = QVBoxLayout(body)
        content.setContentsMargins(30, 24, 30, 24)
        content.setSpacing(15)
        if title:
            content.addWidget(_label(title, "title"))
        if description:
            content.addWidget(_label(description, "muted", wrap=True))
        scroll.setWidget(body)
        return scroll, content

    def _downloads_page(self) -> QScrollArea:
        page, content = self._page("", "")
        entry, entry_layout = _box("capture")
        self.capture_layout = entry_layout
        entry_layout.setContentsMargins(12, 11, 12, 11)
        entry_layout.setSpacing(7)
        entry_layout.addWidget(_label("Download files, YouTube videos, and full playlists", "sectionTitle", wrap=True))
        self.url_input = QLineEdit()
        self.url_input.setObjectName("urlInput")
        self.url_input.setAccessibleName("Download URL")
        self.url_input.setPlaceholderText("Paste a file, video, playlist, or magnet link")
        self.url_input.setClearButtonEnabled(True)
        self.url_input.setMinimumWidth(100)
        self.url_input.setMaxLength(1_000_000)
        self.url_input.returnPressed.connect(self._submit_url)
        self.batch_button = _button("Add multiple")
        self.batch_button.setToolTip("Paste several URLs to review together")
        self.batch_button.clicked.connect(self._batch_dialog)
        self.torrent_button = _button("Open torrent")
        self.torrent_button.setToolTip("Choose one or more .torrent files")
        self.torrent_button.clicked.connect(self._browse_torrents)
        self.paste_button = _button("Paste")
        self.paste_button.setAccessibleName("Paste download link from clipboard")
        self.paste_button.clicked.connect(self._paste_links)
        self.analyze_button = _button("Add link", primary=True)
        self.analyze_button.clicked.connect(self._submit_url)
        input_row = _row()
        input_row.addWidget(self.url_input, 1)
        input_row.addWidget(self.paste_button)
        input_row.addWidget(self.batch_button)
        input_row.addWidget(self.torrent_button)
        input_row.addWidget(self.analyze_button)
        entry_layout.addLayout(input_row)
        self.input_feedback = _label("", "feedback", True)
        shortcut = _label("Ctrl+L to focus", "small")
        self.capture_footer = QWidget()
        capture_footer = _row()
        capture_footer.setContentsMargins(0, 0, 0, 0)
        capture_footer.addWidget(self.input_feedback, 1)
        capture_footer.addWidget(shortcut)
        self.capture_footer.setLayout(capture_footer)
        entry_layout.addWidget(self.capture_footer)
        content.addWidget(entry)
        content.addWidget(self._selection_panel())

        self.queue_title = _label("Downloads", "sectionTitle")
        self.pause_all = _button("Pause all")
        self.pause_all.clicked.connect(self.controller.pause_all)
        self.resume_all = _button("Resume all")
        self.resume_all.clicked.connect(self.controller.resume_all)
        self.queue_rate = self._rate_input()
        self.queue_rate.setFixedWidth(147)
        self.queue_rate.setAccessibleName("Speed limit for each new download")
        self.queue_rate.setToolTip("Per-download limit for transfers that start or resume after this change.")
        self.queue_rate.editingFinished.connect(self._save_queue_rate)
        rate_label = _label("Speed limit", "small")
        rate_label.setBuddy(self.queue_rate)
        content.addLayout(_row(self.queue_title, None, self.pause_all, self.resume_all, rate_label, self.queue_rate))
        self.queue_table = JobTable()
        self.queue_table.setAccessibleName("Download queue")
        self.queue_table.setMinimumHeight(170)
        content.addWidget(self.queue_table, 1)
        self.queue_empty, empty_layout = _box()
        self.queue_empty.setMinimumHeight(184)
        self.queue_mark = _label("", "iconTile")
        self.queue_mark.setFixedSize(47, 47)
        self.queue_mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.setSpacing(7)
        empty_layout.addStretch(1)
        empty_layout.addWidget(self.queue_mark, 0, Qt.AlignmentFlag.AlignHCenter)
        self.queue_empty_title = _label("No downloads queued", "emptyTitle", True)
        self.queue_empty_hint = _label("Add a link to preview formats and file sizes.", "muted", True)
        for message in (self.queue_empty_title, self.queue_empty_hint):
            message.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty_layout.addWidget(message)
        empty_layout.addStretch(1)
        content.addWidget(self.queue_empty)

        self.limit_notice = _label("", "feedback", True)
        self.limit_notice.hide()
        content.addWidget(self.limit_notice)
        self.queue_selection, selection = _box("queueSelection")
        selection.setContentsMargins(14, 11, 14, 11)
        selection.setSpacing(5)
        self.selected_title = _label("", "selectionTitle", True)
        self.selected_status = _label("", "small")
        self.selected_progress = QProgressBar()
        self.selected_progress.setAccessibleName("Selected download progress")
        self.selected_progress.setTextVisible(False)
        self.selected_progress.setFixedHeight(4)
        self.selected_source = _label("", "muted", True)
        self.selected_destination = _label("", "muted", True)
        self.queue_details = _label("", "feedback", True)
        self.queue_controls = self._job_actions(self.queue_table)
        selection.addLayout(_row(self.selected_title, None, self.selected_status))
        selection.addWidget(self.selected_progress)
        for label in (self.selected_source, self.selected_destination, self.queue_details):
            selection.addWidget(label)
        selection.addLayout(_row(*self.queue_controls.values(), None))
        content.addWidget(self.queue_selection)

        self.completed_strip, result_layout = _box()
        result_layout.setContentsMargins(12, 6, 9, 6)
        self.completed_label = _label("", "feedback", True)
        self.open_result = _button("Open file")
        self.open_result.clicked.connect(self._open_last_output)
        view_history = _button("History")
        view_history.clicked.connect(lambda: self._show_page("History"))
        result_row = _row()
        result_row.addWidget(self.completed_label, 1)
        result_row.addWidget(self.open_result)
        result_row.addWidget(view_history)
        result_layout.addLayout(result_row)
        self.completed_strip.hide()
        content.addWidget(self.completed_strip)
        self.queue_spacer = QWidget()
        content.addWidget(self.queue_spacer, 1)
        return page

    def _selection_panel(self) -> QFrame:
        panel, layout = _box()
        self.selection_panel = panel
        self._selection_opacity = QGraphicsOpacityEffect(panel)
        self._selection_opacity.setOpacity(1.0)
        panel.setGraphicsEffect(self._selection_opacity)
        self._selection_animation = QPropertyAnimation(self._selection_opacity, b"opacity", panel)
        self._selection_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._selection_animation.setStartValue(0.72)
        self._selection_animation.setEndValue(1.0)
        self._selection_animation.setDuration(160)
        self.media_title = _label("", "selectionTitle", True)
        self.media_summary = _label("", "muted", True)
        self.media_kind = _label("", "pill")
        hide_details = _button("Dismiss")
        hide_details.clicked.connect(self._dismiss_analysis)
        heading = QVBoxLayout()
        heading.setSpacing(2)
        heading.addWidget(self.media_title)
        heading.addWidget(self.media_summary)
        heading_row = _row()
        self.thumbnail = _label()
        self.thumbnail.setAccessibleName("Media thumbnail")
        self.thumbnail.setFixedSize(112, 63)
        self.thumbnail.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.thumbnail.hide()
        heading_row.addWidget(self.thumbnail, 0, Qt.AlignmentFlag.AlignTop)
        heading_row.addLayout(heading, 1)
        heading_row.addWidget(self.media_kind, 0, Qt.AlignmentFlag.AlignTop)
        heading_row.addWidget(hide_details, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(heading_row)

        self.playlist_area = QWidget()
        playlist_layout = QVBoxLayout(self.playlist_area)
        playlist_layout.setContentsMargins(0, 0, 0, 0)
        playlist_layout.setSpacing(5)
        self.playlist_title = _label("Playlist items")
        mark_all = _button("Select all")
        mark_none = _button("Select none")
        mark_all.clicked.connect(lambda: self._check_all(True))
        mark_none.clicked.connect(lambda: self._check_all(False))
        playlist_layout.addLayout(_row(self.playlist_title, None, mark_all, mark_none))
        self.item_list = QListWidget()
        self.item_list.setAccessibleName("Playlist items")
        self.item_list.setUniformItemSizes(True)
        self.item_list.setMinimumHeight(92)
        self.item_list.setMaximumHeight(107)
        self.item_list.itemChanged.connect(self._refresh_selection)
        playlist_layout.addWidget(self.item_list)
        layout.addWidget(self.playlist_area)

        self.format_choice = QComboBox()
        self.format_choice.setAccessibleName("Download format and quality")
        self.format_choice.setMinimumContentsLength(18)
        self.format_choice.currentIndexChanged.connect(self._refresh_selection)
        format_label = _label("Format")
        format_label.setBuddy(self.format_choice)
        self.destination_button = _button("Change folder")
        self.destination_button.clicked.connect(self._choose_download_folder)
        self.destination_label = _label("", "small", True)
        form = _row()
        form.addWidget(format_label)
        form.addWidget(self.format_choice, 1)
        form.addWidget(self.destination_button)
        layout.addLayout(form)
        layout.addWidget(self.destination_label)

        divider = QFrame()
        divider.setObjectName("divider")
        divider.setFixedHeight(1)
        layout.addWidget(divider)
        self.estimate_labels = {}
        metrics = QHBoxLayout()
        for key, title in (("transfer", "Data transfer"), ("final", "Final file size"), ("peak", "Peak disk space")):
            cell = QVBoxLayout()
            value = _label("Unknown", "metric")
            self.estimate_labels[key] = value
            cell.setSpacing(1)
            cell.addWidget(_label(title, "small"))
            cell.addWidget(value)
            metrics.addLayout(cell, 1)
        self.enqueue_button = _button("Add to queue", primary=True)
        self.enqueue_button.clicked.connect(self._enqueue_selection)
        metrics.addWidget(self.enqueue_button, 0, Qt.AlignmentFlag.AlignBottom)
        layout.addLayout(metrics)
        self.estimate_feedback = _label("", "feedback", True)
        layout.addWidget(self.estimate_feedback)
        panel.hide()
        return panel

    def _job_actions(self, table: JobTable, *, history: bool = False) -> dict[str, QPushButton]:
        actions = {}
        keys = ("open", "folder", "retry") if history else ("pause", "resume", "priority", "cancel")
        for key in keys:
            title = {"open": "Open file", "folder": "Show folder", "retry": "Retry",
                     "pause": "Pause", "resume": "Resume", "priority": "Move to front",
                     "cancel": "Cancel"}[key]
            button = _button(title)
            button.setEnabled(False)
            button.clicked.connect(lambda checked=False, action=key, source=table: self._job_action(source, action))
            actions[key] = button
        table.itemSelectionChanged.connect(self._refresh_actions)
        return actions

    def _history_page(self) -> QScrollArea:
        page, content = self._page("History", "Find completed downloads and retry failed jobs.")
        self.history_search = QLineEdit()
        self.history_search.setAccessibleName("Search download history")
        self.history_search.setPlaceholderText("Search by title, status, or file name")
        self.history_search.setClearButtonEnabled(True)
        self.history_search.textChanged.connect(self._refresh_history)
        self.history_filter = QComboBox()
        self.history_filter.setAccessibleName("History status filter")
        for label, status in (("All results", ""), ("Completed", "completed"), ("Failed", "failed"), ("Cancelled", "cancelled")):
            self.history_filter.addItem(label, status)
        self.history_filter.currentIndexChanged.connect(self._refresh_history)
        clear_history = _button("Clear history")
        clear_history.clicked.connect(self._clear_history)
        search = _row()
        search.addWidget(self.history_search, 1)
        search.addWidget(self.history_filter)
        search.addWidget(clear_history)
        content.addLayout(search)
        self.history_table = JobTable(history=True)
        self.history_table.setAccessibleName("Download history")
        self.history_table.itemDoubleClicked.connect(lambda item: self._job_action(self.history_table, "open"))
        content.addWidget(self.history_table, 1)
        self.history_details = _label("", "feedback", True)
        self.history_details.hide()
        content.addWidget(self.history_details)
        self.history_controls = self._job_actions(self.history_table, history=True)
        content.addLayout(_row(*self.history_controls.values(), None))
        return page

    def _statistics_page(self) -> QScrollArea:
        page, content = self._page("Statistics", "Transfer usage and free space at your download destination.")
        self.stat_labels = {}
        metrics, layout = _box()
        metrics_row = QHBoxLayout()
        for key, label in (("session", "This session"), ("today", "Today"), ("month", "This month"), ("disk_free", "Available disk")):
            metric = QVBoxLayout()
            metric.addWidget(_label(label, "small"))
            value = _label("Unknown", "metric")
            metric.addWidget(value)
            self.stat_labels[key] = value
            metrics_row.addLayout(metric, 1)
        layout.addLayout(metrics_row)
        content.addWidget(metrics)

        usage, usage_layout = _box()
        usage_layout.addWidget(_label("Recent usage", "sectionTitle"))
        self.usage_rows = []
        for _ in range(7):
            label = _label("", "small")
            label.setMinimumWidth(82)
            bar = QProgressBar()
            bar.setRange(0, 1000)
            bar.setTextVisible(False)
            bar.setFixedHeight(6)
            amount = _label("", "small")
            amount.setMinimumWidth(76)
            amount.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            usage_row = _row()
            usage_row.addWidget(label)
            usage_row.addWidget(bar, 1)
            usage_row.addWidget(amount)
            usage_layout.addLayout(usage_row)
            self.usage_rows.append((label, bar, amount))
        self.usage_empty = _label("Usage appears after your first download.", "muted")
        usage_layout.addWidget(self.usage_empty)
        content.addWidget(usage)
        content.addWidget(self._calculator_panel())
        content.addStretch()
        return page

    def _calculator_panel(self) -> QFrame:
        panel, layout = _box()
        layout.addWidget(_label("Estimate a batch", "sectionTitle"))
        self.calc_count = QSpinBox()
        self.calc_count.setRange(1, 10000)
        self.calc_duration = QDoubleSpinBox()
        self.calc_duration.setRange(0.1, 1440)
        self.calc_duration.setValue(10)
        self.calc_duration.setDecimals(1)
        self.calc_quality = QComboBox()
        for title, kbps in (("Audio · 128 kbps", 128), ("360p", 800), ("480p", 1500), ("720p", 3000),
                            ("1080p", 5000), ("1440p", 10000), ("4K", 20000)):
            self.calc_quality.addItem(title, kbps)
        self.calc_quality.setCurrentIndex(4)
        self.calc_merge = QCheckBox("Allow space for a separate audio and video merge")
        self.calc_merge.setChecked(True)
        form = QFormLayout()
        form.addRow("Items", self.calc_count)
        form.addRow("Minutes per item", self.calc_duration)
        form.addRow("Quality", self.calc_quality)
        form.addRow(self.calc_merge)
        layout.addLayout(form)
        metrics = _row()
        self.calc_labels = {}
        for key, title in (("transfer", "Data transfer"), ("final", "Final file size"), ("peak", "Suggested free space")):
            metric = QVBoxLayout()
            metric.addWidget(_label(title, "small"))
            value = _label("", "metric")
            self.calc_labels[key] = value
            metric.addWidget(value)
            metrics.addLayout(metric, 1)
        self.calc_result = _label("", "small")
        self.calc_note = _label("Bitrate-based planning estimate. Link analysis uses source sizes when available.", "small", True)
        layout.addLayout(metrics)
        layout.addWidget(self.calc_result)
        layout.addWidget(self.calc_note)
        self.calc_count.valueChanged.connect(self._calculate)
        self.calc_duration.valueChanged.connect(self._calculate)
        self.calc_quality.currentIndexChanged.connect(self._calculate)
        self.calc_merge.toggled.connect(self._calculate)
        self._calculate()
        return panel

    def _settings_page(self) -> QScrollArea:
        page, content = self._page("Settings", "")
        downloads, layout = _box()
        layout.addWidget(_label("Download defaults", "sectionTitle"))
        self.settings_destination = QLineEdit()
        self.settings_destination.setAccessibleName("Default destination")
        pick = _button("Browse")
        pick.clicked.connect(self._choose_default_folder)
        path_row = _row()
        path_row.addWidget(self.settings_destination, 1)
        path_row.addWidget(pick)
        self.settings_concurrency = QSpinBox()
        self.settings_concurrency.setRange(1, 8)
        self.settings_rate = self._rate_input()
        self.settings_rate.setToolTip("Maximum download rate per job")
        form = QFormLayout()
        form.addRow("Destination", path_row)
        form.addRow("Simultaneous downloads", self.settings_concurrency)
        form.addRow("Speed limit per download", self.settings_rate)
        self.settings_monthly = QDoubleSpinBox()
        self.settings_monthly.setRange(0, 999_999)
        self.settings_monthly.setDecimals(2)
        self.settings_monthly.setSuffix(" GB")
        self.settings_monthly.setSpecialValueText("Unlimited")
        self.settings_monthly.setToolTip("Hold queued downloads when the monthly limit is reached")
        form.addRow("Monthly data limit", self.settings_monthly)
        layout.addLayout(form)
        content.addWidget(downloads)

        preferences, layout = _box()
        layout.addWidget(_label("Appearance and behavior", "sectionTitle"))
        self.settings_theme = QComboBox()
        self.settings_theme.addItem("Light", "light")
        self.settings_theme.addItem("Dark", "dark")
        self.settings_theme.activated.connect(lambda _: self._change_theme(self.settings_theme.currentData()))
        self.settings_clipboard = QCheckBox("Offer links copied to the clipboard")
        self.settings_clipboard_auto = QCheckBox("Automatically download direct file links copied to the clipboard")
        self.settings_clipboard_auto.setToolTip(
            "Check copied HTTP or HTTPS links while Pickup runs, including in the system tray. "
            "Detected files go to your default download folder."
        )
        self.settings_tray = QCheckBox("Keep downloads running in the system tray")
        self.settings_notifications = QCheckBox("Show Windows download completion notifications")
        form = QFormLayout()
        form.addRow("Theme", self.settings_theme)
        form.addRow(self.settings_clipboard)
        form.addRow(self.settings_clipboard_auto)
        form.addRow(self.settings_tray)
        form.addRow(self.settings_notifications)
        layout.addLayout(form)
        content.addWidget(preferences)

        updates, layout = _box()
        self.check_updates = _button("Check for updates")
        self.check_updates.clicked.connect(self._check_for_updates)
        layout.addLayout(_row(_label("Updates", "sectionTitle"), None, self.check_updates))
        layout.addWidget(_label(f"Current version {__version__}", "muted"))
        self.update_status = _label("", "feedback", True)
        self.update_status.hide()
        download_label = "Download portable update" if self._portable else "Download installer"
        self.download_update = _button(download_label, primary=True)
        self.download_update.clicked.connect(self._download_update)
        self.download_update.hide()
        layout.addLayout(_row(self.update_status, None, self.download_update))
        content.addWidget(updates)

        diagnostics, layout = _box()
        open_logs = _button("Open log folder")
        open_logs.clicked.connect(self._open_logs)
        layout.addLayout(_row(_label("Diagnostics", "sectionTitle"), None, open_logs))
        content.addWidget(diagnostics)
        self.settings_notice = _label("", "feedback", True)
        save = _button("Save settings", primary=True)
        save.clicked.connect(self._save_settings)
        content.addLayout(_row(self.settings_notice, None, save))
        notice = Path(__file__).with_name("assets") / "copyright.txt"
        content.addWidget(_label(notice.read_text(encoding="utf-8").strip(), "small", True))
        content.addStretch()
        return page

    def _check_for_updates(self) -> None:
        self.check_updates.setEnabled(False)
        self._update_url = None
        self.download_update.hide()
        self.update_status.show()
        self._feedback(self.update_status, "Checking GitHub for updates…")
        self._request_latest_release(retry=True)

    def _request_latest_release(self, *, retry: bool) -> None:
        request = QNetworkRequest(QUrl(LATEST_RELEASE_API))
        request.setRawHeader(b"Accept", b"application/vnd.github+json")
        request.setRawHeader(b"User-Agent", f"{APP_NAME}/{__version__}".encode("ascii"))
        request.setAttribute(
            QNetworkRequest.Attribute.RedirectPolicyAttribute,
            QNetworkRequest.RedirectPolicy.SameOriginRedirectPolicy,
        )
        request.setTransferTimeout(15000)
        reply = self._network.get(request)
        limit = 2 * 1024 * 1024
        reply.setReadBufferSize(limit + 1)
        reply.readyRead.connect(lambda: reply.abort() if reply.bytesAvailable() > limit else None)
        reply.finished.connect(lambda: self._update_check_finished(reply, limit, retry=retry))

    def _update_check_finished(self, reply: QNetworkReply, limit: int, *, retry: bool) -> None:
        reply.deleteLater()
        status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
        error = reply.error()
        headers = {bytes(name).lower(): bytes(value) for name, value in reply.rawHeaderPairs()}
        retry_after = b"retry-after" in headers
        transient = status in (408, 500, 502, 503, 504) or error in UPDATE_RETRYABLE_ERRORS
        if retry and transient and not retry_after:
            self._feedback(self.update_status, "Retrying GitHub…")
            QTimer.singleShot(750, self, lambda: self._request_latest_release(retry=False))
            return

        self.check_updates.setEnabled(True)
        if error != QNetworkReply.NetworkError.NoError or reply.bytesAvailable() > limit:
            rate_limited = status == 429 or (
                status == 403 and (retry_after or headers.get(b"x-ratelimit-remaining") == b"0")
            )
            message = (
                "GitHub’s request limit was reached. Try again later."
                if rate_limited else "Couldn’t check GitHub. Try again in a moment."
            )
            self._feedback(self.update_status, message, "warning")
            return
        try:
            release = json.loads(bytes(reply.readAll()))
            update = available_update(release, __version__, portable=self._portable)
        except ValueError:
            self._feedback(self.update_status, "GitHub returned unexpected release information.", "warning")
            return

        if update is None:
            self._feedback(self.update_status, "You’re up to date.", "success")
            return
        version, self._update_url = update
        if self._update_url is None:
            self._feedback(
                self.update_status, f"Version {version} is available. Your Windows download isn’t ready yet.",
                "warning",
            )
            return
        self._feedback(self.update_status, f"Version {version} is available.", "success")
        self.download_update.show()

    def _download_update(self) -> None:
        if self._update_url and not QDesktopServices.openUrl(QUrl(self._update_url)):
            self._feedback(self.update_status, "Couldn’t open the download in your browser.", "warning")

    def _focus_url(self) -> None:
        self._show_page("Downloads")
        self.url_input.setFocus()
        self.url_input.selectAll()

    def _focus_media(self) -> None:
        self._focus_url()
        self.navigation[VIDEO_PLAYLISTS].setChecked(True)
        if not self._analysis_in_progress and self.analysis is None:
            self._feedback(self.input_feedback, "Paste a video or playlist link, then select Add link.")

    def _show_queue(self, name: str) -> None:
        self._show_page("Downloads", queue_filter=name)

    def _show_page(self, name: str, *, queue_filter: str = "Downloads") -> None:
        self._current_page = name
        self.navigation[queue_filter if name == "Downloads" else name].setChecked(True)
        self.pages.setCurrentWidget(self._pages[name])
        if name == "Statistics":
            self._refresh_statistics()
        elif name == "Downloads" and self._queue_filter != queue_filter:
            self._queue_filter = queue_filter
            self._refresh_jobs()

    @staticmethod
    def _feedback(label: QLabel, message: str, tone: str = "") -> None:
        label.setText(message)
        if label.property("tone") != tone:
            label.setProperty("tone", tone)
            label.style().unpolish(label)
            label.style().polish(label)

    def _notice(self, message: str) -> None:
        if self._current_page == "Settings":
            self._feedback(self.settings_notice, message, "warning")
        elif self._current_page == "History":
            self._feedback(self.history_details, message, "warning")
            self.history_details.show()
        elif self.queue_table.selected_id() and not self._input_started and self.analysis is None:
            self._feedback(self.queue_details, message, "warning")
            self.queue_details.show()
        else:
            self.capture_footer.show()
            self._feedback(self.input_feedback, message, "warning")

    def _show_media_setup(self, name: str, phase: str, percent: int) -> None:
        if phase:
            self._tool_setup[name] = (phase, percent)
        else:
            self._tool_setup.pop(name, None)
        if not self._tool_setup:
            self.tool_setup_row.hide()
            return

        tool, (phase, percent) = next(iter(self._tool_setup.items()))
        feature = "torrent" if tool == "aria2c" else "media"
        progress = f" · {percent}%" if percent >= 0 else "…"
        self.tool_setup_label.setText(f"First-time {feature} setup · {phase} {tool}{progress}")
        self.tool_setup_progress.setRange(0, 100 if percent >= 0 else 0)
        if percent >= 0:
            self.tool_setup_progress.setValue(percent)
        self.tool_setup_row.show()

    def _set_busy(self, busy: bool) -> None:
        self._analysis_in_progress = busy
        self.analyze_button.setText("Cancel analysis" if busy else "Add link")
        self.url_input.setReadOnly(busy)
        self.batch_button.setEnabled(not busy)
        self.torrent_button.setEnabled(not busy)
        self.paste_button.setEnabled(not busy)
        if busy:
            self._feedback(self.input_feedback, "Checking the download link…")

    def _paste_links(self) -> None:
        urls = _download_urls(QApplication.clipboard().text())
        if not urls:
            self._feedback(self.input_feedback, "Copy a download or magnet link, then select Paste.", "warning")
            return
        self._clear_analysis()
        self.url_input.setText(" ".join(urls))
        self._feedback(self.input_feedback, "Link pasted. Select Add link to review it.")
        self.analyze_button.setFocus()

    def _submit_url(self) -> None:
        if self._analysis_in_progress:
            self.controller.cancel_analysis()
            self._feedback(self.input_feedback, "Cancelling analysis…")
            return
        value = self.url_input.text().strip()
        self._clear_analysis()
        self._input_started = True
        self.controller.analyze(value)
        if not self._analysis_in_progress:
            self._input_started = False

    def _batch_dialog(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle("Add links")
        dialog.resize(560, 300)
        layout = QVBoxLayout(dialog)
        layout.addWidget(_label("Paste several download URLs, one per line.", "muted"))
        editor = QPlainTextEdit()
        editor.setAccessibleName("Download URLs")
        editor.setPlaceholderText("https://…")
        editor.setPlainText(self.url_input.text().replace(" ", "\n"))
        layout.addWidget(editor, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Analyze links")
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        editor.setFocus()
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.url_input.setText(" ".join(editor.toPlainText().split()))
            self._submit_url()

    def _browse_torrents(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(self, "Open torrent files", "", "BitTorrent files (*.torrent)")
        if files:
            self._inspect_torrents([Path(path) for path in files])

    def _inspect_torrents(self, files: list[Path]) -> None:
        self._show_page("Downloads")
        self._clear_analysis()
        self.url_input.clear()
        self._input_started = True
        self.controller.analyze_torrent_files(files)

    def _clear_analysis(self) -> None:
        self.analysis = None
        self.batch_analyses = []
        self._load_thumbnail(None)
        self._selection_animation.stop()
        self.selection_panel.hide()
        self._compact_capture(False)

    def _compact_capture(self, compact: bool) -> None:
        self.capture_footer.setVisible(not compact)
        vertical = 7 if compact else 11
        self.capture_layout.setContentsMargins(12, vertical, 12, vertical)

    def _dismiss_analysis(self) -> None:
        self._clear_analysis()
        self._focus_url()

    def _set_batch_results(self, analyses: list[Analysis]) -> None:
        self.batch_analyses = analyses

    def _analysis_ready(self, analysis: Analysis | None) -> None:
        self._input_started = False
        if analysis is None or not analysis.items:
            if self.input_feedback.property("tone") != "warning":
                self._feedback(self.input_feedback, "Analysis cancelled. Change the link or try again.")
            return

        self.analysis = analysis
        self._compact_capture(True)
        self._destination = None
        multiple = len(analysis.items) > 1
        self.media_title.setText(analysis.title)
        platforms = list(dict.fromkeys(item.platform for item in analysis.items if item.platform))
        platform = analysis.platform or " · ".join(platforms)
        durations = [item.duration for item in analysis.items if item.duration is not None]
        summary = f"{len(analysis.items)} items" if multiple else ""
        if durations:
            duration = _duration(sum(durations))
            if len(durations) < len(analysis.items):
                duration = f"{duration} known duration"
            summary = " · ".join(part for part in (summary, duration) if part)
        self.media_summary.setText(summary)
        self.media_summary.setVisible(bool(summary))
        self.media_kind.setText(platform)
        self.media_kind.setVisible(bool(platform))
        self.playlist_area.setVisible(multiple)
        gallery = all(item.media_id.startswith("gallery:") for item in analysis.items)
        list_label = "Batch items" if self.batch_analyses else ("Gallery items" if gallery else "Playlist items")
        self.playlist_title.setText(list_label)
        self.item_list.setAccessibleName(list_label)
        self.item_list.blockSignals(True)
        self.item_list.clear()
        self.format_choice.blockSignals(True)
        self.format_choice.clear()
        if multiple:
            self.format_choice.addItem("Recommended for each item", None)
        choices = {}
        for index, item in enumerate(analysis.items, start=1):
            if multiple:
                item_label = f"{index:02d}  {item.title}"
                if item.duration is not None:
                    item_label += f"  ·  {_duration(item.duration)}"
                row = QListWidgetItem(item_label)
                row.setToolTip(item.title)
                row.setCheckState(Qt.CheckState.Checked)
                self.item_list.addItem(row)
            for choice in item.formats:
                if choice.key in choices and choices[choice.key] != choice.label:
                    choices[choice.key] = "Original format" if choice.key == "original" else choices[choice.key]
                else:
                    choices[choice.key] = choice.label
        for selector, label in choices.items():
            self.format_choice.addItem(label, selector)
        self.item_list.blockSignals(False)
        self.format_choice.blockSignals(False)
        self.selection_panel.show()
        if self.style().styleHint(QStyle.StyleHint.SH_Widget_Animate):
            self._selection_animation.start()
        else:
            self._selection_opacity.setOpacity(1.0)
        self._load_thumbnail(analysis.items[0].thumbnail)
        self._refresh_selection()
        if self.input_feedback.property("tone") != "warning":
            self._feedback(self.input_feedback, "Link analyzed.", "success")

    def _load_thumbnail(self, thumbnail: str | None) -> None:
        previous = self._thumbnail_reply
        self._thumbnail_reply = None
        if previous is not None:
            previous.abort()
        self.thumbnail.clear()
        self.thumbnail.hide()
        if not thumbnail:
            return
        url = QUrl(thumbnail)
        if not url.isValid() or url.scheme() != "https" or not url.host() or url.userInfo():
            return
        request = QNetworkRequest(url)
        request.setAttribute(
            QNetworkRequest.Attribute.RedirectPolicyAttribute,
            QNetworkRequest.RedirectPolicy.NoLessSafeRedirectPolicy,
        )
        request.setTransferTimeout(5000)
        reply = self._network.get(request)
        limit = 2 * 1024 * 1024
        reply.setReadBufferSize(limit + 1)
        reply.readyRead.connect(lambda: reply.abort() if reply.bytesAvailable() > limit else None)
        reply.finished.connect(lambda: self._thumbnail_done(reply, limit))
        self._thumbnail_reply = reply

    def _thumbnail_done(self, reply: QNetworkReply, limit: int) -> None:
        if reply is self._thumbnail_reply:
            self._thumbnail_reply = None
            if reply.error() == QNetworkReply.NetworkError.NoError and reply.bytesAvailable() <= limit:
                buffer = QBuffer()
                buffer.setData(QByteArray(reply.readAll()))
                buffer.open(QIODevice.OpenModeFlag.ReadOnly)
                reader = QImageReader(buffer)
                intrinsic = reader.size()
                if intrinsic.isValid() and intrinsic.width() * intrinsic.height() <= 20_000_000:
                    reader.setScaledSize(intrinsic.scaled(QSize(112, 63), Qt.AspectRatioMode.KeepAspectRatio))
                    image = reader.read()
                    if not image.isNull():
                        self.thumbnail.setPixmap(QPixmap.fromImage(image))
                        self.thumbnail.show()
        reply.deleteLater()

    def _check_all(self, selected: bool) -> None:
        self.item_list.blockSignals(True)
        state = Qt.CheckState.Checked if selected else Qt.CheckState.Unchecked
        for index in range(self.item_list.count()):
            self.item_list.item(index).setCheckState(state)
        self.item_list.blockSignals(False)
        self._refresh_selection()

    def _selected_formats(self) -> list[tuple[MediaItem, FormatChoice | None]]:
        if not self.analysis:
            return []
        selector = self.format_choice.currentData()
        results = []
        for index, item in enumerate(self.analysis.items):
            if self.item_list.count() and self.item_list.item(index).checkState() != Qt.CheckState.Checked:
                continue
            if selector is None:
                choice = item.formats[0] if item.formats else None
            else:
                choice = next((entry for entry in item.formats if entry.key == selector), None)
            results.append((item, choice))
        return results

    @staticmethod
    def _estimate_value(choices: list[FormatChoice], field: str) -> tuple[str, int | None]:
        amounts = [getattr(choice, field) for choice in choices]
        known = [value for value in amounts if value is not None]
        if not known:
            return "Unknown", None
        total = sum(known)
        if len(known) != len(amounts):
            known_estimates = any(choice.estimated and getattr(choice, field) is not None for choice in choices)
            return (f"≈ {_bytes(total)} known" if known_estimates else f"≥ {_bytes(total)}"), total
        if any(choice.estimated for choice in choices):
            return f"≈ {_bytes(total)}", total
        return _bytes(total), total

    def _active_destination(self) -> Path:
        return self._destination or Path(str(self.controller.settings["destination"]))

    def _destination_free(self) -> int | None:
        path = self._active_destination()
        try:
            while not path.exists() and path != path.parent:
                path = path.parent
            return shutil.disk_usage(path).free
        except OSError:
            return None

    def _refresh_selection(self, *_args) -> None:
        if not self.analysis:
            return
        selected = self._selected_formats()
        choices = [choice for _, choice in selected if choice is not None]
        unavailable = len(selected) - len(choices)
        free = self._destination_free()
        destination = str(self._active_destination())
        self.destination_label.setText(f"{destination}  ·  {_bytes(free)} free" if free is not None else destination)
        peak = None
        for key, field in (("transfer", "source_bytes"), ("final", "final_bytes"), ("peak", "peak_bytes")):
            label, total = self._estimate_value(choices, field)
            self.estimate_labels[key].setText(label if choices else "—")
            if key == "peak":
                peak = total
        warning = ""
        if not selected:
            warning = "Select at least one item."
        elif unavailable:
            label = "item is" if unavailable == 1 else "items are"
            warning = f"{unavailable} selected {label} unavailable in this format."
        if peak is not None and free is not None and peak > free:
            warning = f"{warning} Estimated peak disk space exceeds space available.".strip()
        if not warning and choices:
            if any(choice.source_bytes is None or choice.final_bytes is None or choice.peak_bytes is None for choice in choices):
                warning = "Some items have no size information and are excluded from the estimate."
            elif any(choice.estimated for choice in choices):
                warning = "Approximate sizes based on available media information."
        disk_short = peak is not None and free is not None and peak > free
        self._feedback(self.estimate_feedback, warning, "warning" if unavailable or disk_short else "")
        self.estimate_feedback.setVisible(bool(warning))
        self.enqueue_button.setEnabled(bool(choices))
        self.enqueue_button.setText(f"Add {len(choices)} to queue" if self.item_list.count() and choices else "Add to queue")

    def _enqueue_selection(self) -> None:
        if not self.analysis:
            return
        selected = self._selected_formats()
        choices = {media_identity(item): choice for item, choice in selected if choice is not None}
        if not choices:
            return
        destination = self._active_destination()
        accepted = 0
        assigned = set()
        for analysis in self.batch_analyses or [self.analysis]:
            items = [
                item for item in analysis.items
                if media_identity(item) in choices and media_identity(item) not in assigned
            ]
            if items:
                accepted += self.controller.enqueue(analysis, items, choices, destination)
                assigned.update(media_identity(item) for item in items)
        if accepted:
            suffix = "download" if accepted == 1 else "downloads"
            message = f"Added {accepted} {suffix} to the queue."
            if accepted < len(choices):
                message += f" Skipped {len(choices) - accepted} duplicate or unavailable items."
            self._feedback(self.input_feedback, message, "success")
            self._clear_analysis()
            self.url_input.clear()

    def _choose_download_folder(self) -> None:
        selection = QFileDialog.getExistingDirectory(self, "Choose download folder", str(self._active_destination()))
        if selection:
            self._destination = Path(selection)
            self._refresh_selection()

    def _choose_default_folder(self) -> None:
        selection = QFileDialog.getExistingDirectory(self, "Choose default folder", self.settings_destination.text())
        if selection:
            self.settings_destination.setText(selection)

    def _open_logs(self) -> None:
        folder = Path(self.controller.data_directory)
        if folder.is_dir() and QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
            return
        self._feedback(self.settings_notice, "The application data folder could not be opened.", "error")

    def _save_settings(self) -> None:
        destination = self.settings_destination.text().strip()
        if not destination:
            self._feedback(self.settings_notice, "Enter a download destination.", "error")
            self.settings_destination.setFocus()
            return
        self.controller.update_settings(
            destination=destination,
            concurrency=self.settings_concurrency.value(),
            rate_limit=self.settings_rate.value() * 1000,
            theme=self.settings_theme.currentData(),
            clipboard=self.settings_clipboard.isChecked(),
            clipboard_auto=self.settings_clipboard_auto.isChecked(),
            tray=self.settings_tray.isChecked(),
            notifications=self.settings_notifications.isChecked(),
            monthly_limit=round(self.settings_monthly.value() * 1_000_000_000),
        )
        self._feedback(self.settings_notice, "Settings saved.", "success")

    def _change_theme(self, theme: str) -> None:
        if theme in PALETTES and theme != self._active_theme:
            self.controller.update_settings(theme=theme)

    @staticmethod
    def _rate_input() -> QSpinBox:
        rate = QSpinBox()
        rate.setRange(0, 999_999)
        rate.setSuffix(" KB/s")
        rate.setSpecialValueText("Unlimited")
        return rate

    def _save_queue_rate(self) -> None:
        rate = self.queue_rate.value()
        if rate != int(self.controller.settings.get("rate_limit", 0)) // 1000:
            self.controller.update_settings(rate_limit=rate * 1000)

    def _apply_theme(self, theme: str) -> None:
        if theme == self._active_theme:
            return
        self._active_theme = theme
        colors = PALETTES[theme]
        palette = self.palette()
        for role, color in (
            (QPalette.ColorRole.Window, colors["canvas"]),
            (QPalette.ColorRole.WindowText, colors["text"]),
            (QPalette.ColorRole.Base, colors["surface"]),
            (QPalette.ColorRole.Button, colors["subtle"]),
            (QPalette.ColorRole.ButtonText, colors["text"]),
            (QPalette.ColorRole.Mid, colors["border"]),
            (QPalette.ColorRole.Text, colors["text"]),
            (QPalette.ColorRole.Highlight, colors["highlight"]),
            (QPalette.ColorRole.HighlightedText, colors["highlight_text"]),
            (QPalette.ColorRole.PlaceholderText, colors["muted"]),
        ):
            palette.setColor(role, QColor(color))
        self.setPalette(palette)
        self.setStyleSheet(stylesheet(theme))
        for name, button in self.navigation.items():
            button.setIcon(nav_icon(name, colors["accent"]))
        for name, button in self.theme_buttons.items():
            button.setIcon(nav_icon(name.title(), colors["accent"]))
            button.setChecked(name == theme)
        self.queue_mark.setPixmap(app_icon().pixmap(30, 30))
        self.settings_theme.setCurrentIndex(max(0, self.settings_theme.findData(theme)))
        for table in (self.queue_table, self.history_table):
            table.theme = theme
            table.viewport().update()

    def _load_settings(self) -> None:
        settings = self.controller.settings
        theme = settings.get("theme", "light")
        self._apply_theme(theme if theme in PALETTES else "light")
        preferences = {key: value for key, value in settings.items() if key != "theme"}
        if preferences == self._loaded_preferences:
            return
        self._loaded_preferences = preferences
        self.settings_destination.setText(str(settings["destination"]))
        self.settings_concurrency.setValue(int(settings["concurrency"]))
        rate = int(settings.get("rate_limit", 0)) // 1000
        self.settings_rate.setValue(rate)
        if not self.queue_rate.hasFocus():
            self.queue_rate.setValue(rate)
        self.settings_clipboard.setChecked(bool(settings.get("clipboard")))
        self.settings_clipboard_auto.setChecked(bool(settings.get("clipboard_auto")))
        self.clipboard_status.setText("Clipboard auto-download on" if settings.get("clipboard_auto") else "Clipboard auto-download off")
        self.settings_tray.setChecked(bool(settings.get("tray")))
        tray_available = QSystemTrayIcon.isSystemTrayAvailable()
        self.tray_status.setText("Tray on" if settings.get("tray") and tray_available else "Tray off")
        self.settings_notifications.setChecked(bool(settings.get("notifications", True)))
        self.settings_monthly.setValue(int(settings.get("monthly_limit", 0)) / 1_000_000_000)
        if settings.get("clipboard"):
            self._clipboard_seen = QApplication.clipboard().text()
        self._refresh_selection()
        self._refresh_statistics()
        self._refresh_limit()

    def _refresh_jobs(self) -> None:
        jobs = self.controller.jobs()
        self._jobs = {job.id: job for job in jobs}
        queue = [job for job in jobs if job.status not in TERMINAL]
        queue.sort(key=lambda job: (job.status not in {"downloading", "processing"}, -job.priority, job.created_at))
        for name, statuses in QUEUE_FILTERS.items():
            count = sum(job.status in statuses for job in queue)
            self.navigation[name].setText(f"{name}  ({count})")
        statuses = QUEUE_FILTERS.get(self._queue_filter)
        visible = [job for job in queue if job.status in statuses] if statuses is not None else queue
        self.queue_title.setText(self._queue_filter if statuses is not None else "Downloads")
        self.queue_table.set_jobs(visible)
        self.queue_table.setVisible(bool(visible))
        self.queue_empty.setVisible(not visible)
        self.queue_spacer.setVisible(not visible)
        self.queue_empty_title.setText(f"No {self._queue_filter.lower()} downloads" if statuses is not None else "No downloads queued")
        self.queue_empty_hint.setVisible(statuses is None)
        self.pause_all.setEnabled(any(self.controller.can_pause(job) for job in queue))
        self.resume_all.setEnabled(any(self.controller.can_resume(job) for job in queue))
        speed = sum(job.speed or 0 for job in queue if job.status == "downloading")
        active = any(job.status in QUEUE_FILTERS["Active"] for job in queue)
        self.sidebar_status.setText(
            f"Total speed  {_bytes(speed)}/s" if speed else "Transfers active" if active else "No active transfers"
        )
        self._refresh_history()
        self._refresh_limit()
        if self._current_page == "Statistics":
            self._refresh_statistics()

    def _refresh_limit(self) -> None:
        limit = self.controller.settings.get("monthly_limit", 0)
        reached = (
            limit and any(job.status == "queued" for job in self._jobs.values())
            and self.controller.statistics()["month"] >= limit
        )
        self._feedback(self.limit_notice, "Monthly data limit reached. Change the limit in Settings to start queued downloads.", "warning")
        self.limit_notice.setVisible(bool(reached))

    def _show_completed(self, title: str) -> None:
        latest = max(
            (job for job in self.controller.jobs() if job.status == "completed" and job.item.title == title),
            key=lambda job: job.finished_at or 0,
            default=None,
        )
        if latest is not None and latest.output:
            self._last_output = Path(latest.output)
            self._feedback(self.completed_label, f"Downloaded {self._last_output.name}", "success")
            self.open_result.setText("Open file" if is_media_filename(self._last_output) else "Show folder")
            self.completed_strip.show()

    def _open_last_output(self) -> None:
        if self._last_output is not None:
            self._open_output(self._last_output)

    def _refresh_history(self, *_args) -> None:
        query = self.history_search.text().strip().casefold()
        status = self.history_filter.currentData()
        history = [
            job for job in self._jobs.values()
            if job.status in TERMINAL and (not status or status == job.status)
        ]
        matches = [
            job for job in history
            if query in " ".join((job.item.title, job.output, STATUS_LABELS.get(job.status) or job.status)).casefold()
        ]
        matches.sort(key=lambda job: job.finished_at or job.created_at, reverse=True)
        self.history_table.set_jobs(matches)
        self.history_table.set_empty_text(
            "No downloads match these filters." if query or status else "Completed and failed downloads will appear here."
        )
        self._refresh_actions()

    def _refresh_actions(self) -> None:
        selected = self._jobs.get(self.queue_table.selected_id())
        self.queue_selection.setVisible(selected is not None)
        if selected:
            source = urlsplit(selected.item.url).hostname or selected.item.platform
            self.selected_title.setText(selected.item.title)
            status_label = STATUS_LABELS.get(selected.status, selected.status)
            status_text = status_label
            if selected.total:
                percent = min(100, max(0, round(selected.downloaded * 100 / selected.total)))
                self.selected_progress.setValue(percent)
                status_text = f"{status_label} · {_bytes(selected.downloaded)} of {_bytes(selected.total)}"
            elif selected.downloaded:
                status_text = f"{status_label} · {_bytes(selected.downloaded)}"
            self.selected_progress.setVisible(bool(selected.total))
            self.selected_status.setText(status_text)
            self.selected_source.setText(f"Source  {source}")
            self.selected_source.setVisible(bool(source))
            self.selected_destination.setText(f"Destination  {selected.destination}")
        for table, buttons, details in (
            (self.queue_table, self.queue_controls, self.queue_details),
            (self.history_table, self.history_controls, self.history_details),
        ):
            job = self._jobs.get(table.selected_id())
            status = job.status if job else ""
            available = {
                "pause": bool(job and self.controller.can_pause(job)),
                "resume": bool(job and self.controller.can_resume(job)),
                "priority": status == "queued",
                "cancel": status in {"queued", "paused", "downloading", "processing"},
                "open": bool(job and status == "completed" and job.output and is_media_filename(Path(job.output))),
                "folder": bool(job and status == "completed" and job.output),
                "retry": status in {"failed", "cancelled"},
            }
            for key, button in buttons.items():
                button.setEnabled(available[key])
            error = job.error if job else ""
            self._feedback(details, error, "error" if error else "")
            details.setVisible(bool(error))

    def _job_action(self, table: JobTable, action: str) -> None:
        job = self._jobs.get(table.selected_id())
        if job is None:
            return
        if action in {"open", "folder"}:
            if not job.output:
                return
            self._open_output(Path(job.output), folder=action == "folder")
            return
        handler = {
            "pause": self.controller.pause,
            "resume": self.controller.resume,
            "priority": self.controller.prioritize,
            "cancel": self.controller.cancel,
            "retry": self.controller.retry,
        }
        handler[action](job.id)

    def _open_output(self, path: Path, *, folder: bool = False) -> None:
        if not path.is_dir() and (folder or not is_media_filename(path)):
            path = path.parent
        if not path.exists() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            self._notice("The downloaded file or folder could not be opened.")

    def _clear_history(self) -> None:
        result = QMessageBox.question(self, "Clear download history",
                                      "Clear completed, cancelled, and failed records? Downloaded files will be kept.")
        if result == QMessageBox.StandardButton.Yes:
            self.controller.clear_history()

    def _refresh_statistics(self) -> None:
        stats = self.controller.statistics()
        for key, value in self.stat_labels.items():
            value.setText(_bytes(stats.get(key)))
        days = stats.get("usage_by_day", [])[-7:]
        maximum = max((amount for _, amount in days), default=0)
        for index, (label, bar, amount) in enumerate(self.usage_rows):
            visible = index < len(days)
            if visible:
                day, raw_size = days[index]
                label.setText(str(day))
                amount.setText(_bytes(raw_size))
                bar.setValue(round(raw_size / maximum * 1000) if maximum else 0)
            for widget in (label, bar, amount):
                widget.setVisible(visible)
        self.usage_empty.setVisible(not days)

    def _calculate(self, *_args) -> None:
        seconds = self.calc_count.value() * self.calc_duration.value() * 60
        kbps = int(self.calc_quality.currentData())
        size = seconds * kbps * 1000 / 8
        video = self.calc_quality.currentIndex() > 0
        self.calc_merge.setEnabled(video)
        merging = video and self.calc_merge.isChecked()
        self.calc_labels["transfer"].setText(f"≈ {_bytes(size)}")
        self.calc_labels["final"].setText(f"≈ {_bytes(size)}")
        self.calc_labels["peak"].setText(f"≈ {_bytes(size * (2 if merging else 1))}")
        self.calc_result.setText(f"{_duration(seconds)} total duration")

    def _tick(self) -> None:
        if self._current_page == "Statistics":
            self._refresh_statistics()
        if not self.controller.settings.get("clipboard") or not self.isActiveWindow():
            return
        text = QApplication.clipboard().text()
        if text == self._clipboard_seen:
            return
        self._clipboard_seen = text
        if not self.url_input.text() and not self.analysis and not self._analysis_in_progress:
            urls = _download_urls(text)
            if urls:
                self.url_input.setText(" ".join(urls))
                self._feedback(self.input_feedback, "Link from your clipboard. Select Add link to review it.")

    def _capture_clipboard(self) -> None:
        if self.controller.settings["clipboard_auto"]:
            self.controller.capture_clipboard(_download_urls(QApplication.clipboard().text()))

    @staticmethod
    def _drop_torrents(event) -> list[Path]:
        return [
            Path(url.toLocalFile()) for url in event.mimeData().urls()
            if url.isLocalFile() and Path(url.toLocalFile()).suffix.lower() == ".torrent"
        ]

    @staticmethod
    def _drop_urls(event) -> list[str]:
        mime = event.mimeData()
        from_mime = " ".join(url.toString(QUrl.ComponentFormattingOption.FullyEncoded) for url in mime.urls())
        return _download_urls(from_mime or mime.text())

    def dragEnterEvent(self, event) -> None:
        if not self._analysis_in_progress and (self._drop_torrents(event) or self._drop_urls(event)):
            event.acceptProposedAction()
            return
        event.ignore()

    def dropEvent(self, event) -> None:
        files = self._drop_torrents(event) if not self._analysis_in_progress else []
        if files:
            self._inspect_torrents(files)
            event.acceptProposedAction()
            return
        urls = self._drop_urls(event) if not self._analysis_in_progress else []
        if urls:
            self._show_page("Downloads")
            self.url_input.setText(" ".join(urls))
            self.url_input.setFocus()
            self._feedback(self.input_feedback, "Link ready. Select Add link to review it.")
            event.acceptProposedAction()
            return
        event.ignore()
