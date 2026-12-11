"""Verify torrent inspection and the queue with a loopback BitTorrent peer."""

import base64
import os
import socket
import subprocess
from hashlib import sha1
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Thread
from urllib.parse import urlencode

import pytest
from PySide6.QtWidgets import QFileDialog
from test_controller import app as application
from test_controller import wait_for

from grabivy import engines, torrent
from grabivy.controller import Controller
from grabivy.models import Job
from grabivy.store import Store
from grabivy.ui import MainWindow

app = application


def bencode(value):
    if isinstance(value, int):
        return f"i{value}e".encode()
    if isinstance(value, bytes):
        return str(len(value)).encode() + b":" + value
    if isinstance(value, list):
        return b"l" + b"".join(map(bencode, value)) + b"e"
    return b"d" + b"".join(bencode(key) + bencode(value[key]) for key in sorted(value)) + b"e"


def torrent_info(files):
    piece_length = 16_384
    combined = b"".join(files.values())
    return {
        b"name": b"Fixture", b"piece length": piece_length,
        b"pieces": b"".join(
            sha1(combined[i:i + piece_length]).digest() for i in range(0, len(combined), piece_length)
        ),
        b"files": [{b"path": list(path), b"length": len(data)} for path, data in files.items()],
    }


def test_magnet_and_file_share_identity():
    info = torrent_info({(b"sub", b"hello.txt"): b"hello"})
    payload = bencode({b"info": info})
    expected = sha1(bencode(info)).digest()
    hex_link = torrent.analyze_magnet(f"magnet:?xt=urn:btih:{expected.hex()}&dn=Two+words")
    base32_link = torrent.analyze_magnet(f"magnet:?xt=urn:btih:{base64.b32encode(expected).decode()}")
    assert hex_link.title == "Two words"
    assert hex_link.items[0].media_id == base32_link.items[0].media_id == torrent.metadata(payload).identity
    assert torrent.metadata(payload).size == 5
    with pytest.raises(engines.EngineError, match="BitTorrent v1"):
        torrent.analyze_magnet("magnet:?xt=urn:btmh:1220" + "0" * 64)


@pytest.mark.parametrize("paths", [
    [(b"..", b"escape")], [(b"drive:ads",)], [(b"COM1.txt",)], [(b"name. ",)], [(b"one/two",)],
    [(b"Folder", b"first"), (b"folder", b"second")], [(b"file",), (b"file", b"nested")],
])
def test_torrent_rejects_unsafe_windows_paths(paths):
    with pytest.raises(engines.EngineError):
        torrent.metadata(bencode({b"info": torrent_info({p: b"x" for p in paths})}))


def test_torrent_picker_persists_metadata(app, tmp_path, monkeypatch):
    source = tmp_path / "source.torrent"
    payload = bencode({b"info": torrent_info({(b"a.txt",): b"hello"})})
    source.write_bytes(payload)
    database = tmp_path / "profile.db"
    store = Store(database)
    store.update_settings({"monthly_limit": 1})
    store.save(transferred=1)
    store.close()
    controller = Controller(database, tmp_path / "downloads")
    window = MainWindow(controller)
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *_: ([str(source)], ""))
    try:
        window.torrent_button.click()
        wait_for(app, lambda: window.analysis is not None)
        analysis = window.analysis
        item, = analysis.items
        assert item.formats[0].key == "torrent"
        window._enqueue_selection()
        assert controller.jobs()[0].status == "queued"
    finally:
        window.close()
        controller.shutdown()
    source.unlink()
    reopened = Store(database)
    try:
        job, = reopened.jobs()
        assert base64.b64decode(job.item.torrent_metadata) == payload
    finally:
        reopened.close()


def test_recover_published_torrent_folder(app, tmp_path):
    destination = tmp_path / "downloads"
    output = destination / "Fixture"
    output.mkdir(parents=True)
    (output / "test.txt").write_bytes(b"completed")
    stage = destination / ".grabivy" / "test" / "payload"
    stage.mkdir(parents=True)
    database = tmp_path / "profile.db"
    item, = torrent.analyze_magnet("magnet:?xt=urn:btih:" + "a" * 40).items
    store = Store(database)
    store.save(Job(
        "test", item, item.formats[0], str(destination), status="downloading", pending_output=str(output),
        pending_source=str(Path("payload") / output.name), destination_root=str(destination),
    ))
    store.close()
    controller = Controller(database, destination)
    try:
        job, = controller.jobs()
        assert job.status == "completed" and job.output == str(output)
        assert (output / "test.txt").read_bytes() == b"completed"
        assert not stage.exists()
    finally:
        controller.shutdown()


def test_download_from_local_peer(app, tmp_path, monkeypatch):
    executable = os.environ.get("PICKUP_ARIA2_TEST")
    if not executable:
        pytest.skip("Set PICKUP_ARIA2_TEST to an aria2c executable for the loopback peer test.")
    monkeypatch.setattr(engines, "find_tool", lambda _: executable)
    files = {(b"sub", b"a.txt"): b"seed data" * 65_536, (b"b.txt",): b"second file" * 65_536}
    info = torrent_info(files)
    with socket.socket() as port:
        port.bind(("127.0.0.1", 0))
        peer_port = port.getsockname()[1]

    class Tracker(BaseHTTPRequestHandler):
        def do_GET(self):
            compact = socket.inet_aton("127.0.0.1") + peer_port.to_bytes(2, "big")
            is_torrent = self.path == "/metadata"
            data = payload if is_torrent else bencode({b"interval": 1, b"peers": compact})
            self.send_response(200)
            self.send_header("Content-Type", "application/x-bittorrent" if is_torrent else "text/plain")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_HEAD(self):
            self.send_response(200)
            self.send_header("Content-Type", "application/x-bittorrent")
            self.end_headers()

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Tracker) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        url = f"http://127.0.0.1:{server.server_port}"
        tracker = url + "/announce"
        payload = bencode({b"announce": tracker.encode(), b"info": info})
        source = tmp_path / "fixture.torrent"
        source.write_bytes(payload)
        seed_root = tmp_path / "seed"
        for parts, data in files.items():
            path = seed_root / "Fixture" / Path(*(part.decode() for part in parts))
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        seeder = subprocess.Popen([
            executable, "--no-conf=true", "--enable-dht=false", "--enable-dht6=false", "--check-integrity=true",
            f"--listen-port={peer_port}", f"--dir={seed_root}", "--seed-ratio=0", "--seed-time=2",
            "--bt-tracker-interval=1", str(source),
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        destination = tmp_path / "downloads"
        (destination / "Fixture").mkdir(parents=True)
        controller = Controller(tmp_path / "queue.db", destination)
        try:
            remote = engines.analyze(url + "/metadata", Event())
            assert remote.items[0].torrent_metadata == base64.b64encode(payload).decode()
            query = urlencode({"xt": "urn:btih:" + sha1(bencode(info)).hexdigest(), "tr": tracker})
            magnet = torrent.analyze_magnet("magnet:?" + query)
            item, = magnet.items
            controller.update_settings(rate_limit=96 * 1024)
            assert controller.enqueue(magnet, [item], {("bittorrent", item.media_id): item.formats[0]}) == 1
            job, = controller.jobs()
            wait_for(app, lambda: job.downloaded > 0 or job.status == "failed", timeout=25)
            assert job.status == "downloading", job.error
            controller.pause(job.id)
            wait_for(app, lambda: controller.can_resume(job), timeout=12)
            assert job.downloaded < sum(map(len, files.values()))
            controller.shutdown()
            controller = Controller(tmp_path / "queue.db", destination)
            job, = controller.jobs()
            assert job.status == "paused"
            controller.update_settings(rate_limit=0)
            controller.resume(job.id)
            wait_for(app, lambda: job.status in {"completed", "failed"}, timeout=25)
            assert job.status == "completed", job.error
            assert Path(job.output).name == "Fixture (2)"
            for parts, data in files.items():
                assert Path(job.output).joinpath(*(part.decode() for part in parts)).read_bytes() == data
            assert controller.enqueue(magnet, [item], {("bittorrent", item.media_id): item.formats[0]}) == 0
            assert not (destination / ".grabivy").exists()
        finally:
            controller.shutdown()
            seeder.terminate()
            seeder.wait(timeout=8)
            server.shutdown()
            thread.join(timeout=5)
