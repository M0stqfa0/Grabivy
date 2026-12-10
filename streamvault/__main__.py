"""StreamVault's executable entry point."""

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
        from yt_dlp import main as yt_main

        _restore_worker_output()
        return yt_main(sys.argv[2:]) or 0
    if sys.argv[1:2] == ["--internal-gallery-dl"]:
        from gallery_dl import main as gallery_main

        _restore_worker_output()
        del sys.argv[1]
        return gallery_main() or 0

    from PySide6.QtCore import QLockFile, QStandardPaths, QTimer
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

    from streamvault import __version__
    from streamvault.controller import Controller
    from streamvault.converter import ConverterPage
    from streamvault.ui import MainWindow

    app = QApplication([sys.argv[0]])
    app.setStyle("Fusion")
    app.setApplicationName("StreamVault")
    app.setApplicationVersion(__version__)

    smoke = "--smoke-test" in sys.argv
    temporary = TemporaryDirectory(prefix="streamvault-smoke-") if smoke else None
    app_data = Path(
        temporary.name if temporary else QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.AppLocalDataLocation
        )
    )
    app_data.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(app_data / "instance.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(0):
        QMessageBox.information(None, "StreamVault", "StreamVault is already running.")
        return 1
    log = RotatingFileHandler(app_data / "streamvault.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    logging.basicConfig(level=logging.INFO, handlers=[log], format="%(asctime)s %(levelname)s %(message)s")

    downloads = (
        app_data / "downloads" if temporary else Path(
            QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)
        ) / "StreamVault"
    )
    controller = Controller(app_data / "streamvault.sqlite3", downloads)
    window = MainWindow(controller)
    icon_path = Path(__file__).parent / "assets" / "streamvault.ico"
    if icon_path.is_file():
        app.setWindowIcon(QIcon(str(icon_path)))
    elif not window.windowIcon().isNull():
        app.setWindowIcon(window.windowIcon())
    tray = QSystemTrayIcon(app.windowIcon(), app)
    tray.setToolTip("StreamVault")

    def show_window() -> None:
        window.showNormal()
        window.raise_()
        window.activateWindow()

    menu = QMenu(window)
    menu.addAction("Open StreamVault", show_window)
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
