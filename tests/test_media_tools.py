from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
from threading import Event
from zipfile import ZipFile

import pytest

from grabivy import engines, media_tools


class Response(BytesIO):
    url = "https://downloads.example.test/tool"
    length = None


def test_media_install_is_atomic_and_shared_between_jobs(tmp_path, monkeypatch):
    package = BytesIO()
    with ZipFile(package, "w") as archive:
        archive.writestr("deno.exe", b"tool")
    payload = package.getvalue()
    monkeypatch.setitem(media_tools.PACKAGES, "deno", media_tools.ToolPackage(
        "test", Response.url, sha256(payload).hexdigest(), "deno.exe", "zip", ("deno.exe",),
    ))
    requests = []
    progress = []

    def fetch(request, *, timeout):
        requests.append(request.full_url)
        response = Response(payload)
        response.length = len(payload)
        return response

    monkeypatch.setattr(media_tools, "urlopen", fetch)
    cache = media_tools.MediaTools(tmp_path, lambda *update: progress.append(update))
    with ThreadPoolExecutor(max_workers=2) as pool:
        paths = list(pool.map(lambda _: cache.ensure("deno", Event()), range(2)))
    assert paths[0] == paths[1] == cache.ensure("deno", Event())
    assert requests == [Response.url]
    assert (next(tmp_path.iterdir()) / "deno.exe").read_bytes() == b"tool"
    assert progress == [
        ("deno", "Downloading", -1),
        ("deno", "Downloading", 0),
        ("deno", "Downloading", 100),
        ("deno", "Verifying", -1),
        ("deno", "Installing", -1),
        ("deno", "", -1),
    ]


def test_invalid_download_is_rejected_without_poisoning_retry(tmp_path, monkeypatch):
    payload = b"verified content"
    monkeypatch.setitem(media_tools.PACKAGES, "yt-dlp", media_tools.ToolPackage(
        "test", Response.url, sha256(payload).hexdigest(), "yt-dlp.exe",
    ))
    responses = iter((b"invalid content", payload))
    monkeypatch.setattr(media_tools, "urlopen", lambda *args, **kwargs: Response(next(responses)))
    progress = []
    cache = media_tools.MediaTools(tmp_path, lambda *update: progress.append(update))
    with pytest.raises(media_tools.MediaToolError, match="SHA-256"):
        cache.ensure("yt-dlp", Event())
    assert progress == [("yt-dlp", "Downloading", -1), ("yt-dlp", "Verifying", -1), ("yt-dlp", "", -1)]
    assert not list(tmp_path.iterdir())
    cancelled = Event()
    cancelled.set()
    with pytest.raises(media_tools.MediaToolError, match="cancelled"):
        cache.ensure("yt-dlp", cancelled)
    assert cache.ensure("yt-dlp", Event()).endswith("yt-dlp.exe")


def test_playlist_analysis_requests_only_its_engines(monkeypatch, tmp_path):
    class Tools:
        def ensure(self, name, cancel):
            requested.append(name)
            return str(tmp_path / f"{name}.exe")

    requested = []
    monkeypatch.setattr(engines, "_media_tools", Tools())
    monkeypatch.setattr(engines, "find_tool", lambda name: None)

    def run(command, cancel, on_line, **kwargs):
        assert "--js-runtimes" in command
        assert "--ffmpeg-location" not in command
        on_line('{"title":"Mix","extractor_key":"YoutubeTab","entries":'
                '[{"id":"abcdefghijk","title":"One"},{"id":"abcdefghijkl","title":"Two",'
                '"url":"https://www.youtube.com/watch?v=abcdefghijl"}]}')

    monkeypatch.setattr(engines, "_run_process", run)
    analysis = engines.analyze("https://www.youtube.com/playlist?list=example", Event())
    assert [item.title for item in analysis.items] == ["One", "Two"]
    assert requested == ["yt-dlp", "deno"]
