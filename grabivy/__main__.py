"""Grabivy's executable entry point."""

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path
from tempfile import TemporaryDirectory


def _restore_worker_output() -> None:
    if sys.stdout is not None and sys.stderr is not None:
        return
    if sys.platform != "win32":
        return
    import ctypes
    import msvcrt
    import os

    get_handle = ctypes.WinDLL("kernel32").GetStdHandle
    get_handle.argtypes = [ctypes.c_ulong]
    get_handle.restype = ctypes.c_void_p
    for name, handle_id in (("stdout", -11), ("stderr", -12)):
        if getattr(sys, name) is None:
            handle = get_handle(handle_id)
            if handle in (None, ctypes.c_void_p(-1).value):
                stream = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
            else:
                fd = msvcrt.open_osfhandle(handle, os.O_WRONLY | os.O_BINARY)
                stream = open(  # noqa: SIM115 - This becomes the process-wide output stream.
                    fd, "w", encoding="utf-8", errors="replace", buffering=1, closefd=False
                )
            setattr(sys, name, stream)


def main() -> int:
    if sys.argv[1:2] == ["--internal-yt-dlp"]:
        _restore_worker_output()
        from yt_dlp import main as yt_main

        return yt_main(sys.argv[2:]) or 0
    if sys.argv[1:2] == ["--internal-gallery-dl"]:
        _restore_worker_output()
        from gallery_dl import main as gallery_main

        del sys.argv[1]
        return gallery_main() or 0

    from PySide6.QtCore import QLockFile, QStandardPaths, QTimer
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

    from grabivy import __version__
    from grabivy.controller import Controller
    from grabivy.converter import ConverterPage
    from grabivy.engines import _run_gallery, _run_yt, find_tool
    from grabivy.ui import MainWindow
    from grabivy.updates import PORTABLE_BUILD_MARKER

    app = QApplication([sys.argv[0]])
    app.setStyle("Fusion")
    app.setApplicationName("Grabivy")
    app.setApplicationVersion(__version__)

    smoke = "--smoke-test" in sys.argv
    temporary = TemporaryDirectory(prefix="grabivy-smoke-") if smoke else None
    app_data = Path(
        temporary.name if temporary else QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.AppLocalDataLocation
        )
    )
    app_data.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(app_data / "instance.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(0):
        QMessageBox.information(None, "Grabivy", "Grabivy is already running.")
        return 1
    log = RotatingFileHandler(app_data / "grabivy.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    logging.basicConfig(level=logging.INFO, handlers=[log], format="%(asctime)s %(levelname)s %(message)s")

    if smoke and getattr(sys, "frozen", False):
        import subprocess
        from threading import Event

        for run in (_run_yt, _run_gallery):
            output = []
            run(["--version"], Event(), output.append)
            if not any(line[:1].isdigit() for line in output):
                raise RuntimeError(f"{run.__name__} did not return a version.")
        for name in ("ffmpeg", "ffprobe", "deno"):
            tool = find_tool(name)
            if not tool:
                raise RuntimeError(f"{name} is missing from the runtime.")
            version_flag = "--version" if name == "deno" else "-version"
            subprocess.run([tool, version_flag], check=True, capture_output=True, timeout=30)

    downloads = (
        app_data / "downloads" if temporary else Path(
            QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)
        ) / "Grabivy"
    )
    controller = Controller(app_data / "grabivy.sqlite3", downloads)
    portable = getattr(sys, "frozen", False) and Path(__file__).with_name(PORTABLE_BUILD_MARKER).is_file()
    window = MainWindow(controller, portable=portable)
    icon_path = Path(__file__).parent / "assets" / "grabivy.ico"
    if icon_path.is_file():
        app.setWindowIcon(QIcon(str(icon_path)))
    elif not window.windowIcon().isNull():
        app.setWindowIcon(window.windowIcon())
    tray = QSystemTrayIcon(app.windowIcon(), app)
    tray.setToolTip("Grabivy")

    def show_window() -> None:
        window.showNormal()
        window.raise_()
        window.activateWindow()

    menu = QMenu(window)
    menu.addAction("Open Grabivy", show_window)
    menu.addAction("Quit", app.quit)
    tray.setContextMenu(menu)
    tray.activated.connect(
        lambda reason: show_window() if reason == QSystemTrayIcon.ActivationReason.Trigger else None
    )

    def update_tray() -> None:
        enabled = bool(controller.settings["tray"] and QSystemTrayIcon.isSystemTrayAvailable())
        tray.setVisible(enabled)
        app.setQuitOnLastWindowClosed(not enabled)
        if not enabled and not window.isVisible():
            window.showNormal()

    def notify(title: str) -> None:
        if not controller.settings["notifications"] or not QSystemTrayIcon.isSystemTrayAvailable():
            return
        tray.show()
        tray.showMessage("Download complete", title, QSystemTrayIcon.MessageIcon.Information)
        if not controller.settings["tray"]:
            QTimer.singleShot(6000, lambda: tray.setVisible(bool(controller.settings["tray"])))

    controller.settings_changed.connect(update_tray)
    controller.completed.connect(notify)
    for converter in window.findChildren(ConverterPage):
        app.aboutToQuit.connect(converter.shutdown)
    app.aboutToQuit.connect(controller.shutdown)
    window.show()
    update_tray()
    if smoke:
        QTimer.singleShot(350, app.quit)
    result = app.exec()
    tray.hide()
    lock.unlock()
    log.close()
    if temporary:
        temporary.cleanup()
    return result


if __name__ == "__main__":
    raise SystemExit(main())
