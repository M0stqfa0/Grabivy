"""Pickup's executable entry point."""

import logging
import sys
from hashlib import sha256
from logging.handlers import RotatingFileHandler
from pathlib import Path
from tempfile import TemporaryDirectory


def main() -> int:
    from PySide6.QtCore import QLockFile, QStandardPaths, QTimer
    from PySide6.QtNetwork import QLocalServer, QLocalSocket
    from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

    from grabivy import APP_DISPLAY_NAME, APP_NAME, __version__
    from grabivy.controller import Controller
    from grabivy.converter import ConverterPage
    from grabivy.engines import configure_media_tools
    from grabivy.media_tools import MediaTools
    from grabivy.theme import app_icon
    from grabivy.ui import MainWindow
    from grabivy.updates import PORTABLE_BUILD_MARKER

    app = QApplication([sys.argv[0]])
    app.setStyle("Fusion")
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_DISPLAY_NAME)
    app.setApplicationVersion(__version__)

    smoke = "--smoke-test" in sys.argv
    temporary = TemporaryDirectory(prefix="pickup-smoke-") if smoke else None
    app_data = Path(
        temporary.name if temporary else QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.AppLocalDataLocation
        )
    )
    if not smoke and not app_data.exists():
        legacy = app_data.with_name("Grabivy")
        if (legacy / "grabivy.sqlite3").is_file():
            legacy_lock = QLockFile(str(legacy / "instance.lock"))
            legacy_lock.setStaleLockTime(0)
            if not legacy_lock.tryLock(0):
                QMessageBox.information(None, APP_NAME, "Quit the older copy of Pickup from the system tray, then reopen Pickup.")
                return 1
            legacy_lock.unlock()
            try:
                legacy.rename(app_data)
            except OSError:
                if not app_data.is_dir() or legacy.exists():
                    QMessageBox.warning(None, APP_NAME, "Pickup couldn’t move your existing profile. Close the older app and try again.")
                    return 1
    app_data.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(app_data / "instance.lock"))
    lock.setStaleLockTime(0)
    socket_name = "pickup-" + sha256(str(app_data).casefold().encode()).hexdigest()[:24]
    if not lock.tryLock(0):
        client = QLocalSocket()
        client.connectToServer(socket_name)
        if client.state() == QLocalSocket.LocalSocketState.ConnectedState or client.waitForConnected(1000):
            return 0
        QMessageBox.information(None, APP_NAME, f"{APP_NAME} is already running.")
        return 1
    log = RotatingFileHandler(app_data / "pickup.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    logging.basicConfig(level=logging.INFO, handlers=[log], format="%(asctime)s %(levelname)s %(message)s")

    downloads = (
        app_data / "downloads" if temporary else Path(
            QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)
        ) / APP_NAME
    )
    database = app_data / "grabivy.sqlite3"
    if not database.exists():
        database = app_data / "pickup.sqlite3"
    controller = Controller(database, downloads)
    portable = getattr(sys, "frozen", False) and Path(__file__).with_name(PORTABLE_BUILD_MARKER).is_file()
    if getattr(sys, "frozen", False):
        configure_media_tools(MediaTools(app_data / "media-tools", controller.media_tool_status.emit))
    window = MainWindow(controller, portable=portable)
    app.setWindowIcon(window.windowIcon())
    tray = QSystemTrayIcon(app_icon(monochrome=True), app)
    tray.setToolTip(APP_DISPLAY_NAME)

    def show_window() -> None:
        window.showNormal()
        window.raise_()
        window.activateWindow()

    server = QLocalServer(app)
    server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)

    def reopen_window() -> None:
        while server.hasPendingConnections():
            connection = server.nextPendingConnection()
            connection.disconnectFromServer()
            connection.deleteLater()
        show_window()

    # The instance lock is held before removing a stale endpoint.
    QLocalServer.removeServer(socket_name)
    if server.listen(socket_name):
        server.newConnection.connect(reopen_window)
    else:
        logging.getLogger(__name__).warning("Could not start the single-instance activation listener.")

    def quit_app() -> None:
        window.close_to_tray = False
        app.quit()

    def allow_session_shutdown(_manager) -> None:
        window.close_to_tray = False

    app.commitDataRequest.connect(allow_session_shutdown)

    menu = QMenu(window)
    menu.addAction(f"Open {APP_NAME}", show_window)
    menu.addAction("Quit", quit_app)
    tray.setContextMenu(menu)
    tray.activated.connect(
        lambda reason: show_window() if reason == QSystemTrayIcon.ActivationReason.Trigger else None
    )

    def update_tray() -> None:
        enabled = bool(controller.settings["tray"] and QSystemTrayIcon.isSystemTrayAvailable())
        window.close_to_tray = enabled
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
        QTimer.singleShot(350, quit_app)
    result = app.exec()
    tray.hide()
    server.close()
    lock.unlock()
    log.close()
    if temporary:
        temporary.cleanup()
    return result


if __name__ == "__main__":
    raise SystemExit(main())
