import json
import tempfile
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.util import find_spec
from pathlib import Path
from threading import Event, Thread
from typing import ClassVar
from unittest.mock import patch

from grabivy import engines
from grabivy.models import FormatChoice, MediaItem


class MediaServer(BaseHTTPRequestHandler):
    data = b"test media" * 100_000
    requests: ClassVar[list[tuple[str, str | None]]] = []

    def log_message(self, format, *args):
        pass

    def do_HEAD(self):
        if self.path.startswith("/archive"):
            self.send_error(403)
        else:
            self.serve_file(head=True)

    def do_GET(self):
        self.serve_file()

    def serve_file(self, head=False):
        requested_range = self.headers.get("Range")
        self.requests.append((self.command, requested_range))
        start, end = 0, len(self.data) - 1
        if requested_range:
            first, last = requested_range.split("=")[1].split("-")
            start = int(first)
            if last:
                end = min(int(last), end)
        self.send_response(206 if requested_range else 200)
        if requested_range:
            self.send_header("Content-Range", f"bytes {start}-{end}/{len(self.data)}")
        if self.path.startswith("/archive"):
            self.send_header("Content-Type", "application/zip")
            self.send_header("Content-Disposition", "attachment; filename*=UTF-8''backups%2Farchive.zip")
        elif self.path == "/page":
            self.send_header("Content-Type", "text/html")
        else:
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Disposition", "attachment; filename*=UTF-8''R%C3%A9sum%C3%A9.mp4")
        self.send_header("ETag", '"server-version"')
        self.send_header("Content-Length", str(end - start + 1))
        self.end_headers()
        if not head:
            try:
                self.wfile.write(self.data[start:end + 1])
            except ConnectionError:
                pass


class DirectDownloadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), MediaServer)
        cls.thread = Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}/asset?temporary-token=test"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.thread.join()
        cls.server.server_close()

    def test_extensionless_url_analysis_and_download(self):
        (item,) = engines.analyze(self.url, Event()).items
        (choice,) = item.formats
        self.assertEqual(item.title, "R\u00e9sum\u00e9")
        self.assertEqual(choice.source_bytes, len(MediaServer.data))
        with tempfile.TemporaryDirectory() as directory:
            reports = []
            path = engines.download(item, choice, Path(directory), reports.append, Event())
            self.assertEqual(path.name, "R\u00e9sum\u00e9.mp4")
            self.assertEqual(path.read_bytes(), MediaServer.data)
            self.assertEqual(reports[-1].transferred, len(MediaServer.data))

    def test_cancelled_job_resumes_using_intact_partial_file(self):
        (item,) = engines.analyze(self.url, Event()).items
        with tempfile.TemporaryDirectory() as directory:
            staging = Path(directory)
            cancel = Event()
            with self.assertRaises(engines.DownloadCancelled):
                engines.download(item, item.formats[0], staging, lambda _: cancel.set(), cancel)
            partial_size = (staging / ".download.part").stat().st_size
            self.assertGreater(partial_size, 0)
            self.assertLess(partial_size, len(MediaServer.data))
            reports = []
            path = engines.download(item, item.formats[0], staging, reports.append, Event())
            self.assertEqual(path.read_bytes(), MediaServer.data)
            self.assertEqual(reports[-1].transferred + partial_size, len(MediaServer.data))
            self.assertIn(("GET", f"bytes={partial_size}-"), MediaServer.requests)

    def test_general_file_uses_existing_resume_and_recovery(self):
        url = self.url.replace("/asset", "/archive")
        (item,) = engines.analyze(url, Event()).items
        (choice,) = item.formats
        self.assertEqual((item.title, choice.extension), ("archive", "zip"))
        self.assertEqual(choice.source_bytes, len(MediaServer.data))
        with tempfile.TemporaryDirectory() as directory:
            staging = Path(directory)
            cancel = Event()
            with self.assertRaises(engines.DownloadCancelled):
                engines.download(item, choice, staging, lambda _: cancel.set(), cancel)
            offset = (staging / ".download.part").stat().st_size
            path = engines.download(item, choice, staging, lambda _: None, Event())
            self.assertIn(("GET", f"bytes={offset}-"), MediaServer.requests)
            self.assertEqual(path.name, "archive.zip")
            self.assertEqual(path.read_bytes(), MediaServer.data)
            with patch.object(engines, "_open_http", side_effect=AssertionError("unexpected network access")):
                self.assertEqual(engines.download(item, choice, staging, lambda _: None, Event()), path)

    def test_file_probe_leaves_web_pages_for_media_analysis(self):
        url = self.url.split("/asset")[0] + "/page"
        with self.assertRaisesRegex(engines.EngineError, "direct file"):
            engines.probe_file(url, Event())
        with patch.object(engines, "_yt_analysis") as analyze:
            self.assertIs(engines.analyze(url, Event()), analyze.return_value)
            analyze.assert_called_once()

    def test_completed_staging_file_is_reused_without_another_transfer(self):
        (item,) = engines.analyze(self.url, Event()).items
        with tempfile.TemporaryDirectory() as directory:
            staging = Path(directory)
            completed = engines.download(item, item.formats[0], staging, lambda _: None, Event())
            transfers = len(MediaServer.requests)
            resumed = engines.download(item, item.formats[0], staging, lambda _: None, Event())
            self.assertEqual(resumed, completed)
            self.assertEqual(len(MediaServer.requests), transfers)

    def test_rejects_file_and_credential_urls(self):
        for url in ("file:///etc/passwd", "https://user:secret@example.test/video"):
            with self.subTest(url=url), self.assertRaises(engines.EngineError):
                engines.analyze(url, Event())

    @unittest.skipUnless(engines.find_tool("yt-dlp") or find_spec("yt_dlp"), "requires yt-dlp")
    def test_ytdlp_progress_and_final_file_through_real_subprocess(self):
        item = MediaItem(self.url + "&source=.mp4", "Test source")
        with tempfile.TemporaryDirectory() as directory:
            reports = []
            path = engines.download(
                item, FormatChoice("best", "Best", "mp4"), Path(directory), reports.append, Event(),
            )
            self.assertEqual(path.read_bytes(), MediaServer.data)
            self.assertEqual(reports[-1].transferred, len(MediaServer.data))


class YtMediaTests(unittest.TestCase):
    def test_estimates_merge_peak_using_both_streams(self):
        formats = [
            {"height": None, "ext": "m4a", "vcodec": "none", "acodec": "aac", "filesize": 100},
            {"height": 720, "ext": "mp4", "vcodec": "avc", "acodec": "none", "filesize": 900},
        ]
        choices = engines._format_choices({"duration": 60, "formats": formats})
        hd = next(choice for choice in choices if choice.key == "video:720")
        self.assertEqual((hd.source_bytes, hd.final_bytes, hd.peak_bytes), (1000, 1000, 2000))
        self.assertTrue(hd.estimated)

    def test_flat_playlist_preserves_selection_urls_and_skips_deleted_items(self):
        def command(args, cancel, callback, **kwargs):
            callback(
                '{"title":"A playlist","extractor_key":"YoutubeTab","entries":'
                '[{"id":"abcdefghijk","title":"One","duration":60},'
                '{"id":"lmnopqrstuv","title":"[Deleted video]"}]}'
            )

        with patch.object(engines, "_run_yt", side_effect=command):
            playlist = engines.analyze("https://www.youtube.com/playlist?list=test", Event())
        (item,) = playlist.items
        self.assertEqual(item.url, "https://www.youtube.com/watch?v=abcdefghijk")
        self.assertEqual(item.platform, "YouTube")
        self.assertIn("audio:mp3", {choice.key for choice in item.formats})
        quality = next(choice for choice in item.formats if choice.key == "video:720")
        assert quality.source_bytes is not None
        self.assertGreater(quality.source_bytes, 0)
        self.assertTrue(quality.estimated)

    def test_unsafe_executable_output_is_rejected(self):
        def command(args, cancel, on_line, *, cwd):
            path = cwd / "unexpected.exe"
            path.write_bytes(b"not a media file")
            on_line("GRABIVY_PATH:" + json.dumps(str(path)))

        with (
            patch.object(engines, "_run_yt", side_effect=command),
            tempfile.TemporaryDirectory() as directory,
            self.assertRaisesRegex(engines.EngineError, "usable output"),
        ):
            engines.download(
                MediaItem("https://example.test/watch", "A clip"),
                FormatChoice("best", "Best", "mkv"), Path(directory), lambda _: None, Event(),
            )


class GalleryTests(unittest.TestCase):
    def test_selected_media_index_and_extension_validation(self):
        url = "https://www.instagram.com/p/example/"
        engine_calls = []
        media_names = ["one.jpg", "unrecognized.exe", "two.png"]

        def run(args, cancel, on_line, **options):
            engine_calls.append(args)
            if "--dump-json" in args:
                for name in media_names:
                    on_line(json.dumps([
                        3, "https://example.test/" + name,
                        {"category": "instagram", "title": "Album", "filename": name},
                    ]))
            else:
                selected = int(args[args.index("--range") + 1])
                on_line("GRABIVY_GALLERY:" + json.dumps("https://example.test/" + media_names[selected - 1]))
                name = args[args.index("--filename") + 1].format(extension="png")
                (options["cwd"] / name).write_bytes(b"image bytes")

        with patch.object(engines, "_run_gallery", side_effect=run):
            analysis = engines.analyze(url, Event())
            first, second = analysis.items
            self.assertEqual(first.formats[0].key, second.formats[0].key)
            self.assertEqual(first.formats[0].extension, "jpg")
            self.assertEqual(second.formats[0].extension, "png")
            media_names.reverse()
            with tempfile.TemporaryDirectory() as directory:
                reports = []
                path = engines.download(
                    second, second.formats[0], Path(directory), reports.append, Event(), rate_limit=4096,
                )
                self.assertEqual(path.read_bytes(), b"image bytes")
                self.assertEqual(path.name, "Album (3).png")
        args = engine_calls[-1]
        self.assertEqual(args[args.index("--range") + 1], "1")
        self.assertIn("downloader.http.rate=4096", args)
        self.assertEqual(reports[-1].transferred, len(b"image bytes"))


if __name__ == "__main__":
    unittest.main()
