"""Exercise worker delivery, persistence, and recovery across process lifecycles."""

import json
import wave
from functools import partial
from http.server import (
    BaseHTTPRequestHandler,
    SimpleHTTPRequestHandler,
    ThreadingHTTPServer,
)
from pathlib import Path
from threading import Thread
from time import monotonic, sleep

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog

from grabivy import engines
from grabivy.controller import Controller
from grabivy.models import (
    Analysis,
    FormatChoice,
    Job,
    MediaItem,
    Progress,
    media_identity,
)
from grabivy.store import Store


@pytest.fixture(scope="module")
def app():
    application = QApplication.instance()
    if application is None:
        application = QApplication([])
    assert isinstance(application, QApplication)
    application.setStyle("Fusion")
    return application


@pytest.fixture
def media():
    choice = FormatChoice("original", "Original", "mp4", source_bytes=8)
    item = MediaItem("https://example.test/video.mp4", "Fixture", formats=(choice,))
    return Analysis(item.url, item.title, (item,)), item, choice


def wait_for(app, predicate, timeout=5.0):
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        app.processEvents()
        if predicate():
            return
        sleep(0.01)
    assert predicate(), "Timed out waiting for the application state"


def deliver(item, choice, staging, progress, event, *, rate_limit=0):
    output = staging / "Fixture.mp4"
    output.write_bytes(b"new file")
    progress(Progress(8, 8, transferred=8))
    return output


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_sidebar_and_history_keep_their_borders_on_click(app, tmp_path, theme):
    from grabivy.theme import PALETTES
    from grabivy.ui import MainWindow

    controller = Controller(tmp_path / "queue.db", tmp_path / "downloads")
    controller.update_settings(theme=theme)
    window = MainWindow(controller)
    window.show()
    window.activateWindow()
    try:
        history = window.navigation["History"]
        table = window.history_table
        QTest.mouseClick(history, Qt.MouseButton.LeftButton)
        wait_for(app, history.hasFocus)
        assert history.isChecked()
        focused_sidebar = history.grab().toImage()

        QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton)
        wait_for(app, table.hasFocus)
        assert history.grab().toImage() == focused_sidebar
        assert focused_sidebar.pixelColor(0, focused_sidebar.height() // 2).name() == PALETTES[theme]["progress"]
        focused_table = table.grab().toImage()

        QTest.mouseClick(history, Qt.MouseButton.LeftButton)
        wait_for(app, history.hasFocus)
        assert table.grab().toImage() == focused_table
        assert focused_table.pixelColor(focused_table.width() // 2, focused_table.height() - 1).name() == (
            PALETTES[theme]["border"]
        )
    finally:
        window.close()
        controller.shutdown()


@pytest.mark.parametrize(
    ("statuses", "expected"),
    [
        ((503, 200), "You’re up to date."),
        ((503, 503), "Couldn’t check GitHub. Try again in a moment."),
        ((429,), "GitHub’s request limit was reached. Try again later."),
        ((403,), "GitHub’s request limit was reached. Try again later."),
    ],
)
def test_update_check_handles_github_errors(app, tmp_path, monkeypatch, statuses, expected):
    from grabivy import __version__, ui

    requests = []

    class ReleaseHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            status = statuses[len(requests)]
            requests.append(self.path)
            self.send_response(status)
            response = b""
            if status == 200:
                response = json.dumps({
                    "tag_name": f"v{__version__}", "draft": False, "prerelease": False, "assets": [],
                }).encode()
            if status == 403:
                self.send_header("X-RateLimit-Remaining", "0")
            self.send_header("Content-Length", str(len(response)))
            self.end_headers()
            self.wfile.write(response)

    with ThreadingHTTPServer(("127.0.0.1", 0), ReleaseHandler) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        monkeypatch.setattr(ui, "LATEST_RELEASE_API", f"http://127.0.0.1:{server.server_port}/latest")
        controller = Controller(tmp_path / "queue.db", tmp_path / "downloads")
        window = ui.MainWindow(controller)
        try:
            window.navigation["Settings"].click()
            window.check_updates.click()
            wait_for(app, window.check_updates.isEnabled)
            assert window.update_status.text() == expected
            assert requests == ["/latest"] * len(statuses)
        finally:
            window.close()
            controller.shutdown()
            server.shutdown()


def test_first_use_tool_progress_stays_visible_across_pages(app, tmp_path):
    from grabivy.ui import MainWindow

    controller = Controller(tmp_path / "queue.db", tmp_path / "downloads")
    window = MainWindow(controller)
    try:
        window.url_input.setText("https://www.youtube.com/playlist?list=example")
        window.navigation["Video & playlists"].click()
        assert window.url_input.selectedText() == window.url_input.text()
        worker = Thread(target=controller.media_tool_status.emit, args=("yt-dlp", "Downloading", 50))
        worker.start()
        worker.join()
        assert window.tool_setup_row.isHidden()
        wait_for(app, lambda: not window.tool_setup_row.isHidden())
        assert not window.tool_setup_row.isHidden()
        assert window.tool_setup_progress.value() == 50
        assert "Downloading yt-dlp · 50%" in window.tool_setup_label.text()

        window.navigation["Converter"].click()
        controller.media_tool_status.emit("ffmpeg", "Downloading", -1)
        controller.media_tool_status.emit("yt-dlp", "", -1)
        assert not window.tool_setup_row.isHidden()
        assert "Downloading ffmpeg" in window.tool_setup_label.text()
        assert window.tool_setup_progress.maximum() == 0

        controller.media_tool_status.emit("ffmpeg", "Installing", -1)
        assert "Installing ffmpeg" in window.tool_setup_label.text()
        controller.media_tool_status.emit("ffmpeg", "", -1)
        assert window.tool_setup_row.isHidden()
    finally:
        window.close()
        controller.shutdown()


def test_queue_filters_and_bulk_controls_preserve_job_order(app, tmp_path, monkeypatch):
    from grabivy.ui import MainWindow

    choice = FormatChoice("original", "Original", "zip", source_bytes=64)
    low = MediaItem("https://example.test/low.zip", "Low priority", formats=(choice,))
    high = MediaItem("https://example.test/high.zip", "High priority", formats=(choice,))
    database = tmp_path / "queue.db"
    destination = tmp_path / "downloads"
    store = Store(database)
    store.save(
        Job("low", low, choice, str(destination), status="queued", destination_root=str(destination)),
        Job("high", high, choice, str(destination), status="queued", destination_root=str(destination), priority=10),
        Job("failed", low, choice, str(destination), status="failed"),
        Job("completed", high, choice, str(destination), status="completed"),
    )
    store.close()
    started = []

    def transfer(item, choice, staging, progress, event, *, rate_limit=0):
        started.append((item.title, rate_limit))
        event.wait(5)
        raise engines.DownloadCancelled()

    monkeypatch.setattr(engines, "download", transfer)
    controller = Controller(database, destination)
    window = MainWindow(controller)
    try:
        window.navigation["Queued"].click()
        assert window.queue_table.ids == ["high", "low"]
        window.pause_all.click()
        assert window.queue_table.ids == []
        window.navigation["Paused"].click()
        assert set(window.queue_table.ids) == {"low", "high"}
        window.navigation["History"].click()
        window.history_filter.setCurrentIndex(window.history_filter.findData("failed"))
        assert window.history_table.ids == ["failed"]
        window.navigation["Paused"].click()
        controller.update_settings(concurrency=1)
        window.queue_rate.setValue(250)
        window.queue_rate.editingFinished.emit()
        window.resume_all.click()
        wait_for(app, lambda: bool(started))
        assert started == [("High priority", 250_000)]
        window.navigation["Active"].click()
        assert window.queue_table.ids == ["high"]
        window.pause_all.click()
        wait_for(app, lambda: not controller._running)
        assert all(job.status == "paused" for job in controller.jobs() if job.id in {"low", "high"})
        assert started == [("High priority", 250_000)]
    finally:
        window.close()
        controller.shutdown()


def test_clipboard_auto_downloads_direct_files_while_window_is_hidden(app, tmp_path, monkeypatch):
    from grabivy.ui import MainWindow

    class NoMediaTools:
        def ensure(self, name, cancel):
            pytest.fail(f"Direct downloads unexpectedly requested {name}")

    monkeypatch.setattr(engines, "_media_tools", NoMediaTools())

    source = tmp_path / "source"
    source.mkdir()
    (source / "example.zip").write_bytes(b"archive payload")
    (source / "page.html").write_text("<html>Media page</html>", encoding="utf-8")
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=source))
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    controller = Controller(tmp_path / "queue.db", tmp_path / "downloads")
    clipboard = app.clipboard()
    previous = clipboard.text()
    window = MainWindow(controller)
    assert controller.settings["tray"]
    window.close_to_tray = True
    window.show()
    window.close()
    assert not window.isVisible()
    root = f"http://127.0.0.1:{server.server_port}"
    link = f"{root}/page.html\n{root}/example.zip"
    try:
        clipboard.setText(link)
        app.processEvents()
        assert not controller.jobs()
        controller.update_settings(clipboard_auto=True)
        assert not controller.jobs()
        clipboard.setText("")
        clipboard.setText(link)
        wait_for(app, lambda: any(job.status == "completed" for job in controller.jobs()))
        (job,) = controller.jobs()
        assert Path(job.output).read_bytes() == b"archive payload"
        assert window.url_input.text() == ""
        clipboard.setText("")
        clipboard.setText(link)
        wait_for(app, lambda: controller._clipboard_stop is None)
        assert len(controller.jobs()) == 1
    finally:
        window.close()
        controller.shutdown()
        clipboard.setText(previous)
        server.shutdown()
        server.server_close()
        worker.join()


def test_publish_preserves_existing_file_and_recovers_history(app, media, tmp_path, monkeypatch):
    analysis, item, choice = media
    destination = tmp_path / "downloads"
    destination.mkdir()
    existing = destination / "Fixture.mp4"
    existing.write_bytes(b"existing")
    database = tmp_path / "queue.db"
    controller = Controller(database, destination)
    monkeypatch.setattr(engines, "download", deliver)
    try:
        assert controller.enqueue(analysis, [item], {media_identity(item): choice}) == 1
        wait_for(app, lambda: controller.jobs()[0].status == "completed")
        completed = controller.jobs()[0]
        assert existing.read_bytes() == b"existing"
        assert Path(completed.output).name == "Fixture (2).mp4"
        assert Path(completed.output).read_bytes() == b"new file"
        assert controller.statistics()["today"] == 8
        assert controller.enqueue(analysis, [item], {media_identity(item): choice}) == 0
    finally:
        controller.shutdown()

    reopened = Controller(database, destination)
    try:
        assert reopened.jobs()[0] == completed
        assert reopened.statistics()["today"] == 8
        assert reopened.statistics()["session"] == 0
        reopened.clear_history()
        assert not reopened.jobs()
        assert Path(completed.output).exists()
        assert reopened.statistics()["month"] == 8
    finally:
        reopened.shutdown()


def test_pause_and_restart_preserve_job(app, media, tmp_path, monkeypatch):
    analysis, item, choice = media
    database, destination = tmp_path / "queue.db", tmp_path / "downloads"

    def interrupted(item, choice, staging, progress, event, *, rate_limit=0):
        (staging / "unfinished.part").write_bytes(b"partial")
        assert event.wait(3)
        raise engines.DownloadCancelled()

    monkeypatch.setattr(engines, "download", interrupted)
    controller = Controller(database, destination)
    try:
        controller.enqueue(analysis, [item], {media_identity(item): choice})
        job = controller.jobs()[0]
        wait_for(app, lambda: (destination / ".pickup" / job.id / "unfinished.part").exists())
        controller.pause(job.id)
        wait_for(app, lambda: controller.statistics()["active"] == 0)
        assert job.status == "paused"
    finally:
        controller.shutdown()

    monkeypatch.setattr(engines, "download", deliver)
    replacement = Controller(database, destination)
    try:
        assert replacement.jobs()[0].status == "paused"
        replacement.resume(job.id)
        wait_for(app, lambda: replacement.jobs()[0].status == "completed")
        assert not (destination / ".pickup" / job.id).exists()
    finally:
        replacement.shutdown()


def test_recover_published_file_after_interrupted_database_update(app, media, tmp_path):
    _, item, choice = media
    database = tmp_path / "queue.db"
    destination = tmp_path / "downloads"
    destination.mkdir()
    output = destination / "Fixture.mp4"
    output.write_bytes(b"saved")
    store = Store(database)
    store.save(Job(
        "recovered", item, choice, str(destination), status="processing",
        pending_output=str(output), pending_source="Fixture.mp4",
    ))
    store.close()

    controller = Controller(database, destination)
    try:
        job = controller.jobs()[0]
        assert job.status == "completed"
        assert job.output == str(output)
        assert job.pending_output == ""
    finally:
        controller.shutdown()


def test_gallery_items_sharing_url_keep_their_own_formats(app, tmp_path, monkeypatch):
    url = "https://example.test/post"
    first = MediaItem(url, "First", platform="Gallery", media_id="first")
    second = MediaItem(url, "Second", platform="Gallery", media_id="second")
    analysis = Analysis(url, "Test gallery", (first, second))
    choices = {
        media_identity(first): FormatChoice("gallery", "Image", "jpg"),
        media_identity(second): FormatChoice("gallery", "Video", "mp4"),
    }

    def gallery_download(item, choice, staging, progress, event, *, rate_limit=0):
        output = staging / f"{item.title}.{choice.extension}"
        output.write_bytes(item.media_id.encode())
        return output

    monkeypatch.setattr(engines, "download", gallery_download)
    controller = Controller(tmp_path / "queue.db", tmp_path / "downloads")
    try:
        assert controller.enqueue(analysis, [first, second], choices) == 2
        wait_for(app, lambda: all(job.status == "completed" for job in controller.jobs()))
        gallery = tmp_path / "downloads" / "Test gallery"
        assert (gallery / "001 - First.jpg").read_bytes() == b"first"
        assert (gallery / "002 - Second.mp4").read_bytes() == b"second"
    finally:
        controller.shutdown()


def test_transient_worker_error_retries_and_completes(app, media, tmp_path, monkeypatch):
    analysis, item, choice = media
    attempts = 0

    def transient(*args, **kwargs):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise engines.EngineError("Temporary connection failure.", retryable=True)
        return deliver(*args, **kwargs)

    monkeypatch.setattr(engines, "download", transient)
    controller = Controller(tmp_path / "queue.db", tmp_path / "downloads")
    try:
        controller.enqueue(analysis, [item], {media_identity(item): choice})
        wait_for(app, lambda: controller.jobs()[0].status == "completed")
        assert controller.jobs()[0].attempts == 2
        assert controller.statistics()["session"] == 8
    finally:
        controller.shutdown()


def test_reserved_staging_path_preserves_existing_user_file(app, media, tmp_path):
    analysis, item, choice = media
    destination = tmp_path / "downloads"
    destination.mkdir()
    existing = destination / ".pickup"
    existing.write_bytes(b"user file")
    controller = Controller(tmp_path / "queue.db", destination)
    try:
        controller.enqueue(analysis, [item], {media_identity(item): choice})
        wait_for(app, lambda: controller.jobs()[0].status == "failed")
        assert "regular folder" in controller.jobs()[0].error
        controller.clear_history()
        assert existing.read_bytes() == b"user file"
    finally:
        controller.shutdown()


def test_desktop_download_from_url_to_file(app, tmp_path):
    from grabivy.ui import MainWindow

    fixture = tmp_path / "served"
    fixture.mkdir()
    media = b"Grabivy download fixture"
    (fixture / "sample.mp4").write_bytes(media)
    handler = partial(SimpleHTTPRequestHandler, directory=fixture)
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        destination = tmp_path / "downloads"
        controller = Controller(tmp_path / "queue.db", destination)
        window = MainWindow(controller)
        window.show()
        try:
            window.url_input.setText(f"http://127.0.0.1:{server.server_port}/sample.mp4")
            window.url_input.returnPressed.emit()
            wait_for(app, window.selection_panel.isVisible)
            assert window.estimate_labels["transfer"].text() == f"{len(media)} B"
            window.enqueue_button.click()
            wait_for(app, lambda: window.history_table.rowCount() == 1)
            assert controller.jobs()[0].status == "completed"
            assert (destination / "sample.mp4").read_bytes() == media
        finally:
            window.close()
            controller.shutdown()
            server.shutdown()
            worker.join()


def test_theme_switch_preserves_unsaved_settings_and_persists(app, tmp_path):
    from grabivy.ui import MainWindow

    database = tmp_path / "queue.db"
    destination = tmp_path / "downloads"
    controller = Controller(database, destination)
    window = MainWindow(controller)
    try:
        window.settings_destination.setText("Unsaved destination")
        window.theme_buttons["dark"].click()
        assert controller.settings["theme"] == "dark"
        assert window.settings_theme.currentData() == "dark"
        assert window.settings_destination.text() == "Unsaved destination"
        window.theme_buttons["light"].click()
        assert controller.settings["theme"] == "light"
        assert window.theme_buttons["light"].isChecked()
        window.theme_buttons["dark"].click()
    finally:
        window.close()
        controller.shutdown()

    reopened = Controller(database, destination)
    try:
        assert reopened.settings["theme"] == "dark"
        assert reopened.settings["destination"] == str(destination)
    finally:
        reopened.shutdown()


@pytest.mark.parametrize("portable,kind", [(False, "Setup"), (True, "Portable")])
@pytest.mark.parametrize("brand", ["PDM", "Pickup", "Grabivy"])
def test_update_check_offers_only_the_matching_download(app, tmp_path, monkeypatch, portable, kind, brand):
    from grabivy import ui

    fixture = tmp_path / "release.json"
    filename = f"{brand}-{kind}.exe"
    release_url = "https://github.com/M0stqfa0/Pickup-Download-Manager/releases/download/v0.4.0"
    release = {
        "tag_name": "v0.4.0", "draft": False, "prerelease": False,
        "assets": [
            {"name": name, "state": "uploaded", "browser_download_url": f"{release_url}/{name}"}
            for name in (f"{brand}-Setup.exe", f"{brand}-Portable.exe")
        ],
    }
    fixture.write_text(json.dumps(release), encoding="utf-8")
    opened = []

    def open_download(url):
        opened.append(url.toString())
        return True

    monkeypatch.setattr(ui, "__version__", "0.3.0")
    monkeypatch.setattr(ui.QDesktopServices, "openUrl", open_download)
    handler = partial(SimpleHTTPRequestHandler, directory=tmp_path)
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        monkeypatch.setattr(ui, "LATEST_RELEASE_API", f"http://127.0.0.1:{server.server_port}/release.json")
        controller = Controller(tmp_path / "queue.db", tmp_path / "downloads")
        window = ui.MainWindow(controller, portable=portable)
        try:
            window.navigation["Settings"].click()
            window.check_updates.click()
            wait_for(app, window.check_updates.isEnabled)
            assert window.update_status.text() == "Version 0.4.0 is available."
            assert not window.download_update.isHidden()
            window.download_update.click()
            assert opened == [f"{release_url}/{filename}"]

            next(asset for asset in release["assets"] if asset["name"] == filename)["state"] = "starter"
            fixture.write_text(json.dumps(release), encoding="utf-8")
            window.check_updates.click()
            wait_for(app, window.check_updates.isEnabled)
            assert "download isn’t ready" in window.update_status.text()
            assert window.download_update.isHidden()
        finally:
            window.close()
            controller.shutdown()
            server.shutdown()
            worker.join()


def test_converter_uses_ffmpeg_and_publishes_file(app, tmp_path, monkeypatch):
    from grabivy.converter import ConverterPage

    if not engines.find_tool("ffmpeg"):
        pytest.skip("FFmpeg is unavailable")
    source, destination = tmp_path / "input.wav", tmp_path / "output.mp3"
    with wave.open(str(source), "wb") as audio:
        audio.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        audio.writeframes(b"\0\0" * 8000)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(destination), ""))
    page = ConverterPage()
    try:
        page.source.setText(str(source))
        page.preset.setCurrentText("MP3 audio")
        page.convert.click()
        wait_for(app, destination.is_file)
        assert destination.stat().st_size > 0
        assert page.status.text() == "Saved output.mp3."
    finally:
        page.shutdown()
