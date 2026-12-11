"""Local media conversion using an asynchronous FFmpeg process."""

import os
from pathlib import Path
from threading import Event, Thread
from uuid import uuid4

from PySide6.QtCore import QProcess, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .engines import EngineError, require_tool
from .processes import own_process

PRESETS = {
    "MP4 video": (".mp4", ["-c:v", "libx264", "-preset", "medium", "-c:a", "aac", "-movflags", "+faststart"]),
    "MKV video": (".mkv", ["-c:v", "libx264", "-preset", "medium", "-c:a", "aac"]),
    "WebM video": (".webm", ["-c:v", "libvpx-vp9", "-crf", "32", "-b:v", "0", "-c:a", "libopus"]),
    "GIF animation": (".gif", ["-an", "-vf", "fps=12,scale=640:-1:force_original_aspect_ratio=decrease"]),
    "MP3 audio": (".mp3", ["-vn", "-c:a", "libmp3lame", "-b:a", "128k"]),
    "M4A audio": (".m4a", ["-vn", "-c:a", "aac", "-b:a", "128k"]),
    "WAV audio": (".wav", ["-vn", "-c:a", "pcm_s16le"]),
}


class ConverterPage(QWidget):
    _tool_ready = Signal(str, object, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.process = QProcess(self)
        self.process.started.connect(self._own_process)
        self.process.finished.connect(self._finished)
        self.process.errorOccurred.connect(self._process_error)
        self.process.readyReadStandardError.connect(self._read_error)
        self.destination: Path | None = None
        self.temporary: Path | None = None
        self._stderr: bytes = b""
        self._cancelled = False
        self._published: Path | None = None
        self._release_process = None
        self._setup_cancel = Event()
        self._setup_thread: Thread | None = None
        self._tool_ready.connect(self._start_process)
        outer = QVBoxLayout(self)
        outer.setSpacing(18)
        title = QLabel("Converter")
        title.setObjectName("pageTitle")
        description = QLabel("Convert a media file on your device.")
        description.setObjectName("muted")
        outer.addWidget(title)
        outer.addWidget(description)
        panel = QFrame()
        panel.setObjectName("surface")
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(20, 18, 20, 18)
        panel_layout.setSpacing(15)
        outer.addWidget(panel)
        form = QFormLayout()
        form.setSpacing(12)
        source_row = QHBoxLayout()
        self.source = QLineEdit()
        self.source.setPlaceholderText("Choose a video or audio file")
        self.source.textChanged.connect(self._refresh_action)
        self.browse = QPushButton("Browse…")
        self.browse.clicked.connect(self._browse)
        source_row.addWidget(self.source, 1)
        source_row.addWidget(self.browse)
        form.addRow("Source file", source_row)
        self.preset = QComboBox()
        self.preset.addItems(list(PRESETS))
        form.addRow("Output format", self.preset)
        self.quality = QComboBox()
        self.quality.addItems(["Standard", "Smaller file"])
        self.preset.currentTextChanged.connect(
            lambda value: self.quality.setEnabled(value in {"MP4 video", "MKV video", "WebM video"})
        )
        form.addRow("Video compression", self.quality)
        panel_layout.addLayout(form)
        actions = QHBoxLayout()
        self.convert = QPushButton("Convert…")
        self.convert.setObjectName("primaryButton")
        self.convert.clicked.connect(self._start)
        self.cancel = QPushButton("Cancel")
        self.cancel.clicked.connect(self._stop)
        self.open_output = QPushButton("Open converted file")
        self.open_output.clicked.connect(self._open_file)
        actions.addWidget(self.cancel)
        actions.addWidget(self.open_output)
        actions.addStretch(1)
        actions.addWidget(self.convert)
        panel_layout.addLayout(actions)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        panel_layout.addWidget(self.progress)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setObjectName("muted")
        panel_layout.addWidget(self.status)
        outer.addStretch(1)
        self._running(False)
        self.open_output.hide()

    def _refresh_action(self) -> None:
        self.convert.setEnabled(bool(self.source.text().strip()))

    def _browse(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(
            self, "Choose source media", "",
            "Media (*.mp4 *.mkv *.webm *.mov *.avi *.mp3 *.m4a *.wav *.flac *.opus *.ogg *.gif);;All files (*)",
        )
        if filename:
            self.source.setText(filename)

    def _start(self) -> None:
        source = Path(self.source.text().strip()).expanduser().absolute()
        if not source.is_file():
            self.status.setText("Choose an existing source file.")
            return
        selection = self.preset.currentText()
        suffix, arguments = PRESETS[selection]
        filename, _ = QFileDialog.getSaveFileName(
            self, "Save converted media", str(source.with_name(source.stem + "-converted" + suffix)),
            f"{selection} (*{suffix})",
        )
        if not filename:
            return
        destination = Path(filename).absolute().with_suffix(suffix)
        if destination.exists():
            self.status.setText("Choose a new filename. Grabivy preserves existing files.")
            return
        self.destination = destination
        self.temporary = destination.with_name(f".grabivy-{uuid4().hex}{suffix}")
        self._stderr = b""
        self._cancelled = False
        self._published = None
        self.open_output.hide()
        self._running(True)
        arguments = list(arguments)
        if self.quality.currentIndex() == 1 and selection in {"MP4 video", "MKV video", "WebM video"}:
            if "-crf" in arguments:
                arguments[arguments.index("-crf") + 1] = "38"
            else:
                arguments.extend(["-crf", "29"])
        self.status.setText("Preparing FFmpeg…")
        self._setup_cancel.clear()
        command = [
            "-hide_banner", "-loglevel", "error", "-nostdin", "-n", "-protocol_whitelist",
            "file,pipe", "-i", str(source), *arguments, str(self.temporary),
        ]
        self._setup_thread = Thread(target=self._prepare_tool, args=(command,), daemon=True)
        self._setup_thread.start()

    def _prepare_tool(self, command: list[str]) -> None:
        try:
            program = require_tool("ffmpeg", self._setup_cancel)
        except EngineError as error:
            self._tool_ready.emit("", command, str(error))
        else:
            self._tool_ready.emit(program, command, "")

    def _start_process(self, program: str, command: list[str], error: str) -> None:
        self._setup_thread = None
        if self._cancelled or error:
            self.temporary = None
            self._running(False)
            self.status.setText("Conversion cancelled." if self._cancelled else error)
            return
        self.status.setText("Converting media…")
        self.process.start(
            program, command,
        )

    def _running(self, active: bool) -> None:
        self.source.setEnabled(not active)
        self.browse.setEnabled(not active)
        self.preset.setEnabled(not active)
        self.quality.setEnabled(not active and self.preset.currentText() in {"MP4 video", "MKV video", "WebM video"})
        self.cancel.setVisible(active)
        self.progress.setVisible(active)
        self.convert.setEnabled(not active and bool(self.source.text().strip()))

    def _stop(self) -> None:
        self._cancelled = True
        self._setup_cancel.set()
        self.process.kill()

    def _own_process(self) -> None:
        self._release_process = own_process(self.process.processId())

    def _read_error(self) -> None:
        self._stderr = (self._stderr + self.process.readAllStandardError().data())[-2048:]

    def _process_error(self, error: QProcess.ProcessError) -> None:
        if error == QProcess.ProcessError.FailedToStart:
            self._finished(1, QProcess.ExitStatus.CrashExit)

    def _finished(self, code: int, status: QProcess.ExitStatus) -> None:
        self._read_error()
        if self._release_process:
            self._release_process()
            self._release_process = None
        temporary, self.temporary = self.temporary, None
        try:
            if self._cancelled:
                self.status.setText("Conversion cancelled.")
            elif code or status != QProcess.ExitStatus.NormalExit or not temporary or not self.destination:
                details = self._stderr.decode("utf-8", errors="replace").strip().splitlines()
                self.status.setText(details[-1] if details else "FFmpeg could not convert this file.")
            else:
                if os.name == "nt":
                    temporary.rename(self.destination)
                else:
                    os.link(temporary, self.destination)
                self._published = self.destination
                self.status.setText(f"Saved {self.destination.name}.")
                self.open_output.show()
        except OSError as error:
            self.status.setText(f"Could not save the converted file. {error}")
        finally:
            if temporary:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass
            self._running(False)

    def _open_file(self) -> None:
        if self._published:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._published)))

    def shutdown(self) -> None:
        if self._setup_thread is not None:
            self._stop()
            self._setup_thread.join()
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self._stop()
            self.process.waitForFinished(3000)
