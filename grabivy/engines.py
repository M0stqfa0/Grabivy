"""Analyze and download files, media pages, and playlists."""

from __future__ import annotations

import json
import math
import mimetypes
import os
import re
import shutil
import signal
import subprocess
import sys
from collections import deque
from collections.abc import Callable
from contextlib import contextmanager
from email.message import Message
from hashlib import sha256
from http.client import HTTPException
from importlib.util import find_spec
from pathlib import Path
from queue import Empty, Queue
from threading import Event, Thread
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, unquote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from . import torrent
from .media_tools import MediaToolError, MediaTools
from .models import Analysis, FormatChoice, MediaItem, Progress
from .processes import own_process


class EngineError(Exception):
    """An actionable media engine failure."""

    def __init__(self, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


class DownloadCancelled(EngineError):
    def __init__(self):
        super().__init__("Download cancelled.")


_DIRECT = "Direct URL"
_CHUNK = 128 * 1024
_TIMEOUT = 12
_MEDIA_EXTENSIONS = frozenset({
    "3gp", "aac", "aiff", "avi", "avif", "bmp", "flac", "gif", "heic", "ico",
    "jpeg", "jpg", "m2ts", "m4a", "m4v", "mka", "mkv", "mov", "mp3", "mp4",
    "mpeg", "mpg", "oga", "ogg", "ogv", "opus", "png", "tif", "tiff", "ts",
    "wav", "webm", "webp", "wmv",
})
_HEIGHTS = (360, 480, 720, 1080, 1440, 2160)
_PLAYLIST_BITRATES = dict(zip(_HEIGHTS, (850, 1_350, 2_600, 5_000, 9_000, 18_000)))
_PROGRESS_MARK = "GRABIVY_PROGRESS:"
_PHASE_MARK = "GRABIVY_PHASE:"
_PATH_MARK = "GRABIVY_PATH:"
_GALLERY_MARK = "GRABIVY_GALLERY:"
_PART = ".download.part"
_VALIDATOR = ".download.validator"
_media_tools: MediaTools | None = None


def configure_media_tools(tools: MediaTools) -> None:
    global _media_tools
    _media_tools = tools


def is_media_filename(path: Path) -> bool:
    return path.suffix.lower().lstrip(".") in _MEDIA_EXTENSIONS


def find_tool(name: str) -> str | None:
    suffix = ".exe" if os.name == "nt" else ""
    interpreter_dir = Path(sys.executable).parent
    if getattr(sys, "frozen", False):
        bundle_dir = Path(getattr(sys, "_MEIPASS", interpreter_dir))
        paths = (interpreter_dir / "bin", bundle_dir / "bin", bundle_dir)
    else:
        app_dir = Path(__file__).resolve().parent.parent
        paths = (app_dir / "bin", app_dir / ".build-tools" / "bin", interpreter_dir)
    for directory in paths:
        path = directory / f"{name}{suffix}"
        if path.is_file():
            return str(path)
    return shutil.which(name)


def _check_cancel(cancel: Event) -> None:
    if cancel.is_set():
        raise DownloadCancelled()


def require_tool(name: str, cancel: Event) -> str:
    _check_cancel(cancel)
    if tool := find_tool(name):
        return tool
    if _media_tools is None:
        raise EngineError(f"{name} is unavailable. Install the media tools for source runs.")
    try:
        return _media_tools.ensure(name, cancel)
    except MediaToolError as error:
        _check_cancel(cancel)
        raise EngineError(str(error)) from error


def _validate_url(url: str) -> str:
    value = url.strip()
    try:
        parsed = urlsplit(value)
        if (
            parsed.scheme not in {"http", "https"} or not parsed.hostname
            or parsed.username is not None or parsed.password is not None
            or any(character.isspace() for character in value)
        ):
            raise ValueError
        _ = parsed.port
    except ValueError:
        raise EngineError("Enter a valid HTTP or HTTPS URL.") from None
    return value


class _MediaRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, code, msg, headers, _validate_url(newurl))


def _open_http(url: str, method: str, headers: dict[str, str] | None = None):
    request = Request(
        url, method=method, headers={"Accept-Encoding": "identity", **(headers or {})},
    )
    return build_opener(_MediaRedirects()).open(request, timeout=_TIMEOUT)


def _safe_name(name: str) -> str:
    name = re.split(r"[/\\]", name)[-1]
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    stem, suffix = os.path.splitext(name)
    stem = stem.rstrip(" .")
    if stem.split(".")[0].rstrip().upper() in {
        "CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$",
        *(f"COM{i}" for i in "123456789¹²³"), *(f"LPT{i}" for i in "123456789¹²³"),
    }:
        stem = "_" + stem
    return (stem[:120] or "download") + suffix[:12]


def _response_file(headers: Message, url: str) -> tuple[str, str] | None:
    disposition = Message()
    disposition["Content-Disposition"] = headers.get("Content-Disposition", "")
    attached = disposition.get_content_disposition() == "attachment"
    candidate = disposition.get_filename() or unquote(urlsplit(url).path.rsplit("/", 1)[-1])
    filename = _safe_name(candidate)
    extension = Path(filename).suffix.lower().lstrip(".")
    content_type = headers.get_content_type() if headers.get("Content-Type") else ""
    if not attached and (
        content_type in {"text/html", "application/xhtml+xml"}
        or "mpegurl" in content_type or content_type == "application/dash+xml"
        or extension in {"m3u8", "mpd"}
        or (not content_type and extension not in _MEDIA_EXTENSIONS and not mimetypes.guess_type(filename)[0])
    ):
        return None
    if content_type.startswith(("video/", "audio/", "image/")) and content_type != "image/svg+xml":
        guessed = {
            "audio/mp4": ".m4a", "audio/ogg": ".ogg", "audio/wav": ".wav",
            "image/jpeg": ".jpg",
        }.get(content_type) or mimetypes.guess_extension(content_type)
        if extension not in _MEDIA_EXTENSIONS and guessed:
            filename = _safe_name(Path(filename).stem + guessed)
            extension = guessed.lstrip(".")
    elif not extension and content_type not in {"application/octet-stream", "binary/octet-stream"}:
        guessed = mimetypes.guess_extension(content_type)
        if guessed:
            filename += guessed
            extension = guessed.lstrip(".")
    return filename, extension


def _positive_number(value) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if math.isfinite(result) and result > 0 else None


def _positive_int(value) -> int | None:
    number = _positive_number(value)
    return int(number) if number is not None and number >= 1 else None


def _http_error(error: Exception) -> EngineError:
    if isinstance(error, HTTPError):
        return EngineError(
            f"The file server returned HTTP {error.code}.",
            retryable=error.code in {408, 425, 429} or 500 <= error.code < 600,
        )
    return EngineError("The connection to the file server failed or timed out.", retryable=True)


def probe_file(url: str, cancel: Event, *, inspect_torrent: bool = False) -> Analysis:
    """Inspect an HTTP response without invoking a media extractor."""
    _check_cancel(cancel)
    url = _validate_url(url)
    try:
        try:
            response = _open_http(url, "HEAD")
        except HTTPError as error:
            if error.code not in {403, 405, 501}:
                raise
            error.close()
            response = _open_http(url, "GET", {"Range": "bytes=0-0"})
        with response:
            _check_cancel(cancel)
            media = _response_file(response.headers, response.url)
            if inspect_torrent and response.headers.get_content_type() == "application/x-bittorrent":
                media = (media[0] if media else "torrent", "torrent")
            if media is None:
                raise EngineError("This address did not return a direct file.")
            name, extension = media
            total = _content_range(response.headers)
            size = total[2] if total else None
            if response.status != 206:
                size = _positive_int(response.headers.get("Content-Length"))
            title = Path(name).stem
            choice = FormatChoice(
                "original", f"Original {extension.upper()}" if extension else "Original file", extension,
                source_bytes=size, final_bytes=size, peak_bytes=size,
            )
            item = MediaItem(url, title, formats=(choice,), platform=_DIRECT, media_id=url)
            return Analysis(url, title, (item,), _DIRECT)
    except (HTTPError, URLError, TimeoutError) as error:
        raise _http_error(error) from None


def _content_range(headers: Message) -> tuple[int, int, int] | None:
    value = headers.get("Content-Range", "")
    match = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", value, flags=re.IGNORECASE)
    if match:
        first, last, total = map(int, match.groups())
        if first <= last < total:
            return first, last, total
    return None


def _validator(headers: Message) -> str:
    etag = headers.get("ETag", "").strip()
    if etag and not etag.startswith("W/"):
        return etag
    return headers.get("Last-Modified", "")


@contextmanager
def _direct_response(url: str, offset: int, validator: str, resource: str):
    headers = {"Range": f"bytes={offset}-", "If-Range": validator} if offset and validator else {}
    try:
        response = _open_http(url, "GET", headers)
    except HTTPError as error:
        if error.code != 416 or not headers:
            raise
        error.close()
        response = _open_http(url, "GET")
    with response:
        if response.status != 206:
            yield response, 0, _positive_int(response.headers.get("Content-Length"))
            return
        content_range = _content_range(response.headers)
        if (
            not headers or content_range is None or content_range[0] != offset
            or _validator(response.headers) != validator
            or sha256(response.url.encode()).hexdigest() != resource
        ):
            response.close()
            with _open_http(url, "GET") as fresh:
                if fresh.status == 206:
                    raise EngineError("The server returned an unexpected partial response.", retryable=True)
                yield fresh, 0, _positive_int(fresh.headers.get("Content-Length"))
            return
        yield response, offset, content_range[2]


def _direct_download(
    item: MediaItem,
    staging: Path,
    progress: Callable[[Progress], None],
    cancel: Event,
    rate_limit: int,
) -> Path:
    completed = [
        path for path in staging.iterdir()
        if path.name not in {_PART, _VALIDATOR} and not path.is_symlink()
        and path.is_file() and path.resolve().parent == staging
    ]
    if len(completed) == 1:
        return completed[0]
    partial = staging / _PART
    validator_file = staging / _VALIDATOR
    offset = partial.stat().st_size if partial.is_file() else 0
    validator, _, resource = (
        validator_file.read_text(encoding="utf-8").partition("\n")
        if validator_file.is_file() else ("", "", "")
    )
    if not resource:
        validator = ""
    try:
        with _direct_response(item.url, offset, validator, resource) as (response, offset, total):
            _check_cancel(cancel)
            media = _response_file(response.headers, response.url)
            if media is None:
                raise EngineError("The download link did not return a direct file.")
            if response.headers.get("Content-Encoding", "identity").lower() != "identity":
                raise EngineError("The server returned an unsupported compressed transfer.")
            name = media[0]
            transferred = 0
            start = monotonic()
            with partial.open("ab" if offset else "wb") as output:
                effective = sha256(response.url.encode()).hexdigest()
                validator_file.write_text(f"{_validator(response.headers)}\n{effective}", encoding="utf-8")
                while True:
                    _check_cancel(cancel)
                    chunk = response.read1(_CHUNK)
                    if not chunk:
                        break
                    output.write(chunk)
                    transferred += len(chunk)
                    delay = transferred / rate_limit - (monotonic() - start) if rate_limit else 0
                    interrupted = delay > 0 and cancel.wait(delay)
                    elapsed = max(monotonic() - start, 0.001)
                    speed = transferred / elapsed
                    downloaded = offset + transferred
                    eta = max(0.0, (total - downloaded) / speed) if total else None
                    progress(Progress(downloaded, total, speed, eta, transferred=transferred))
                    if interrupted:
                        raise DownloadCancelled()
            _check_cancel(cancel)
            if total is not None and offset + transferred != total:
                raise EngineError("The server closed the transfer before the file was complete.", retryable=True)
            final = staging / name
            partial.replace(final)
            validator_file.unlink(missing_ok=True)
            return final
    except (HTTPError, URLError, TimeoutError, ConnectionError, HTTPException) as error:
        raise _http_error(error) from None


def _yt_command(cancel: Event, url: str, ffmpeg: str | None) -> list[str]:
    if _media_tools is not None:
        command = [require_tool("yt-dlp", cancel)]
    elif tool := find_tool("yt-dlp"):
        command = [tool]
    else:
        command = [sys.executable, "-m", "yt_dlp"]
    command.extend((
        "--ignore-config", "--no-plugin-dirs", "--no-cache-dir", "--no-color",
        "--no-remote-components", "--socket-timeout", str(_TIMEOUT),
    ))
    ffmpeg = ffmpeg or find_tool("ffmpeg")
    if ffmpeg:
        command.extend(("--ffmpeg-location", str(Path(ffmpeg).parent)))
    deno = find_tool("deno")
    if not deno and _media_tools is not None and _is_youtube(urlsplit(url).hostname or ""):
        deno = require_tool("deno", cancel)
    if deno:
        command.extend(("--js-runtimes", f"deno:{deno}"))
    return command


def _gallery_command(cancel: Event) -> list[str]:
    if _media_tools is not None:
        command = [require_tool("gallery-dl", cancel)]
    elif tool := find_tool("gallery-dl"):
        command = [tool]
    elif find_spec("gallery_dl"):
        command = [sys.executable, "-m", "gallery_dl"]
    else:
        raise EngineError("Gallery support is unavailable. Repair the Pickup installation.")
    return [
        *command, "--config-ignore", "--cache-file", ":memory:", "--no-input", "--no-colors",
        "-o", f"extractor.timeout={_TIMEOUT}", "-o", "extractor.retries=2",
    ]


def _stop_process(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    if os.name == "nt":
        taskkill = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "taskkill.exe"
        try:
            subprocess.run(
                [str(taskkill), "/PID", str(process.pid), "/T", "/F"], timeout=4,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW, check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            pass
        if process.poll() is None:
            process.kill()
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    process.wait()


def _engine_error(lines: deque[str]) -> EngineError:
    last = next((line for line in reversed(lines) if "ERROR:" in line or "[error]" in line), None)
    message = last or (lines[-1] if lines else "The media engine returned no details.")
    if "No module named yt_dlp" in message:
        message = "yt-dlp is missing. Repair the Pickup installation."
    # Signed URLs and their query parameters can show up in extractor errors.
    message = re.sub(r'https?://[^\s<>"\x27]+', "[URL]", message)
    retryable = any(
        marker in message.lower() for marker in (
            "timed out", "timeout", "connection reset", "temporary failure", "failed to resolve",
            "http error 408", "http error 429", "http error 500",
            "http error 502", "http error 503", "http error 504",
        )
    )
    return EngineError(message.removeprefix("ERROR: ").strip(), retryable=retryable)


def _run_process(
    command: list[str], cancel: Event, on_line: Callable[[str], None], *, cwd: Path | None = None,
    on_idle: Callable[[], None] | None = None,
) -> None:
    _check_cancel(cancel)
    try:
        proc = subprocess.Popen(
            command, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
            env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"},
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            start_new_session=os.name != "nt",
        )
    except OSError as error:
        raise EngineError(f"Could not start the media engine ({error.strerror}).") from None
    release_process = own_process(proc.pid)
    output: Queue[str | None] = Queue()
    pipe = proc.stdout
    assert pipe is not None

    def read_output() -> None:
        try:
            for line in pipe:
                output.put(line.rstrip("\r\n"))
        finally:
            output.put(None)

    reader = Thread(target=read_output, daemon=True)
    reader.start()
    diagnostics: deque[str] = deque(maxlen=12)
    try:
        while True:
            _check_cancel(cancel)
            try:
                line = output.get(timeout=0.1)
            except Empty:
                if on_idle is not None:
                    on_idle()
                continue
            if line is None:
                break
            if line:
                on_line(line)
                if not line.startswith(("{", _PROGRESS_MARK, _PHASE_MARK, _PATH_MARK, _GALLERY_MARK)):
                    diagnostics.append(line[:1_000])
        while proc.poll() is None:
            if cancel.wait(0.05):
                raise DownloadCancelled()
        _check_cancel(cancel)
        if proc.returncode:
            raise _engine_error(diagnostics)
    finally:
        try:
            _stop_process(proc)
        finally:
            if release_process:
                release_process()
        reader.join(timeout=0.5)
        if not reader.is_alive():
            pipe.close()


def _run_yt(
    args: list[str], cancel: Event, on_line: Callable[[str], None], *, cwd: Path | None = None,
) -> None:
    ffmpeg = require_tool("ffmpeg", cancel) if cwd is not None and _media_tools is not None else None
    _run_process([*_yt_command(cancel, args[-1], ffmpeg), *args], cancel, on_line, cwd=cwd)


def _run_gallery(
    args: list[str], cancel: Event, on_line: Callable[[str], None], *, cwd: Path | None = None,
    on_idle: Callable[[], None] | None = None,
) -> None:
    _run_process([*_gallery_command(cancel), *args], cancel, on_line, cwd=cwd, on_idle=on_idle)


def _duration(info: dict) -> float | None:
    return _positive_number(info.get("duration"))


def _thumbnail(info: dict) -> str | None:
    previews = info.get("thumbnails") or []
    value = info.get("thumbnail") or (previews[-1].get("url") if previews else None)
    if value:
        try:
            return _validate_url(value)
        except EngineError:
            pass
    return None


def _stream_size(stream: dict, duration: float | None) -> tuple[int | None, bool]:
    size = _positive_int(stream.get("filesize"))
    if size is not None:
        return size, False
    approx = _positive_int(stream.get("filesize_approx"))
    if approx is not None:
        return approx, True
    bitrate = _positive_number(stream.get("tbr") or stream.get("abr") or stream.get("vbr"))
    return (int(duration * bitrate * 125), True) if duration and bitrate else (None, False)


def _sizes(streams: tuple[dict, ...], duration: float | None) -> tuple[int | None, bool]:
    sizes = [_stream_size(stream, duration) for stream in streams]
    if not sizes or any(size is None for size, _ in sizes):
        return None, False
    return sum(size for size, _ in sizes if size is not None), any(approx for _, approx in sizes)


def _best_streams(formats: tuple[dict, ...], cap: int | None) -> tuple[dict, ...]:
    video = next((
        stream for stream in reversed(formats)
        if stream.get("vcodec") not in {None, "none"}
        and (cap is None or 0 < (_positive_int(stream.get("height")) or 0) <= cap)
    ), None)
    if video is None:
        return ()
    audio = next((
        stream for stream in reversed(formats)
        if stream.get("vcodec") == "none" and stream.get("acodec") not in {None, "none"}
    ), None)
    if video.get("acodec") not in {None, "none"} or audio is None:
        return (video,)
    return video, audio


def _video_choice(label: str, key: str, streams: tuple[dict, ...], duration: float | None) -> FormatChoice:
    size, estimated = _sizes(streams, duration)
    merged = len(streams) > 1
    extension = "mkv" if merged or not streams else streams[0].get("ext") or "mkv"
    peak = size * 2 if merged and size is not None else size
    return FormatChoice(key, label, extension, "merge" if merged else "original", size, size, peak, estimated or merged)


def _audio_choices(
    formats: tuple[dict, ...], duration: float | None, *, unknown: bool = False,
) -> tuple[FormatChoice, ...]:
    audio = next((
        stream for stream in reversed(formats)
        if stream.get("vcodec") == "none" and stream.get("acodec") not in {None, "none"}
    ), None)
    if audio is None:
        audio = next((
            stream for stream in reversed(formats) if stream.get("acodec") not in {None, "none"}
        ), None)
    if audio is None and not unknown:
        return ()
    size, estimated = _stream_size(audio, duration) if audio else (None, False)
    if size is None and duration and unknown:
        size, estimated = int(duration * 160 * 125), True
    choices = []
    for extension, bitrate in (("mp3", 128), ("m4a", 128), ("wav", 1_536)):
        final = int(duration * bitrate * 125) if duration else None
        peak = size + final if size is not None and final is not None else None
        choices.append(FormatChoice(
            f"audio:{extension}", f"{extension.upper()} audio", extension, "convert",
            size, final, peak, estimated or final is not None,
        ))
    return tuple(choices)


def _format_choices(info: dict, *, flat: bool = False) -> tuple[FormatChoice, ...]:
    duration = _duration(info)
    formats = tuple(stream for stream in info.get("formats") or () if not stream.get("has_drm"))
    streams = tuple(info.get("requested_formats") or ()) or _best_streams(formats, None)
    choices = []
    if streams or flat:
        choices.append(_video_choice("Best available video", "best", streams, duration))
        heights = {_positive_int(stream.get("height")) for stream in formats}
        for height in _HEIGHTS:
            if flat or height in heights:
                label = "Up to 4K" if height == 2160 else f"Up to {height}p"
                key = f"video:{height}"
                if flat and duration:
                    size = int(duration * _PLAYLIST_BITRATES[height] * 125)
                    choices.append(FormatChoice(key, label, "mkv", "merge", size, size, size * 2, True))
                else:
                    choices.append(_video_choice(label, key, _best_streams(formats, height), duration))
    choices.extend(_audio_choices(formats, duration, unknown=flat))
    return tuple(choices)


def _platform(info: dict, fallback: str = "") -> str:
    key = info.get("extractor_key") or info.get("ie_key") or info.get("extractor") or fallback
    if key.lower().startswith("youtube"):
        return "YouTube"
    return key or "Website"


def _format_item(info: dict, fallback_url: str, platform: str, *, flat: bool = False) -> MediaItem | None:
    item_id = str(info.get("id") or "")
    item_url = info.get("webpage_url") or (info.get("url") if flat else None) or fallback_url
    if flat and platform == "YouTube" and re.fullmatch(r"[A-Za-z0-9_-]{11}", item_id):
        item_url = f"https://www.youtube.com/watch?v={item_id}"
    title = str(info.get("title") or "Untitled media")
    if flat and (not item_url or title in {"[Private video]", "[Deleted video]"}):
        return None
    try:
        item_url = _validate_url(item_url)
    except EngineError:
        return None
    choices = _format_choices(info, flat=flat)
    if not choices:
        return None
    if info.get("is_live"):
        platform = f"{platform} live"
    return MediaItem(item_url, title, _duration(info), _thumbnail(info), choices, platform, item_id)


def _yt_analysis(url: str, cancel: Event) -> Analysis:
    args = ["--flat-playlist", "--dump-single-json", "--no-warnings", "--skip-download"]
    parsed = urlsplit(url)
    if parsed.path == "/watch" and parse_qs(parsed.query).get("v"):
        args.append("--no-playlist")
    result: dict = {}

    def load_metadata(line: str) -> None:
        if line.startswith("{"):
            result.update(json.loads(line))

    _run_yt([*args, "--", url], cancel, load_metadata)
    platform = _platform(result)
    title = str(result.get("title") or "Untitled media")
    if result.get("entries") is not None:
        items = tuple(
            item for entry in result["entries"]
            if isinstance(entry, dict)
            and (item := _format_item(entry, "", _platform(entry, platform), flat=True))
        )
    else:
        item = _format_item(result, url, platform)
        items = (item,) if item else ()
    if not items:
        raise EngineError("No accessible media with a usable download format was found.")
    return Analysis(url, title, items, platform)


def _gallery_records(url: str, cancel: Event) -> list[tuple[str, dict]]:
    records: list[tuple[str, dict]] = []

    def load_metadata(line: str) -> None:
        if not line.startswith("["):
            return
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            return
        if (
            isinstance(record, list) and len(record) == 3 and record[0] == 3
            and isinstance(record[1], str) and isinstance(record[2], dict)
        ):
            records.append((record[1], record[2]))

    _run_gallery(
        ["--dump-json", "-o", "output.jsonl=true", "--", url], cancel, load_metadata,
    )
    return records


def _gallery_url_key(media_url: str) -> tuple[str | None, str]:
    parsed = urlsplit(media_url)
    return parsed.hostname, parsed.path


def _gallery_record_key(media_url: str, info: dict) -> str:
    identity = (
        *_gallery_url_key(media_url),
        str(info.get("media_id") or ""), str(info.get("filename") or ""),
    )
    return sha256(json.dumps(identity).encode("utf-8")).hexdigest()[:24]


def _gallery_analysis(url: str, cancel: Event) -> Analysis:
    records = _gallery_records(url, cancel)
    items = []
    title = ""
    source = sha256(url.encode("utf-8")).hexdigest()[:24]
    for index, (media_url, info) in enumerate(records, 1):
        extension = str(info.get("extension") or Path(urlsplit(media_url).path).suffix[1:]).lower()
        if extension not in _MEDIA_EXTENSIONS:
            continue
        platform = str(info.get("category") or "Gallery").capitalize()
        if platform == "Twitter":
            platform = "X / Twitter"
        stem = Path(str(info.get("filename") or "")).stem
        display_name = str(info.get("title") or stem or f"{platform} media")[:160]
        size = _positive_int(info.get("filesize"))
        choice = FormatChoice(
            "gallery", "Original gallery media", extension,
            source_bytes=size, final_bytes=size, peak_bytes=size,
        )
        title = title or display_name
        items.append(MediaItem(
            url, f"{display_name} ({index})", _duration(info), _thumbnail(info),
            (choice,), platform, f"gallery:{index}:{source}:{_gallery_record_key(media_url, info)}",
        ))
    if not items:
        raise EngineError("No accessible images or media were found in this gallery.")
    if len(items) > 1 and all(item.title == f"{title} ({index})" for index, item in enumerate(items, 1)):
        title = f"{title} gallery"
    return Analysis(url, title, tuple(items), items[0].platform)


def _is_youtube(host: str) -> bool:
    return host in {"youtu.be", "youtube.com"} or host.endswith(".youtube.com")


def _remote_torrent(url: str, cancel: Event) -> Analysis:
    try:
        with _open_http(url, "GET") as response:
            return torrent.analyze_file(url, response, cancel)
    except (HTTPError, URLError, TimeoutError) as error:
        raise _http_error(error) from None


def analyze(url: str, cancel: Event) -> Analysis:
    """Inspect a direct file or resolve media and playlists from a page."""
    _check_cancel(cancel)
    if url.lower().startswith("magnet:"):
        return torrent.analyze_magnet(url)
    url = _validate_url(url)
    parsed = urlsplit(url)
    if unquote(parsed.path).lower().endswith(".torrent"):
        return _remote_torrent(url, cancel)
    host = parsed.hostname or ""
    if _is_youtube(host):
        return _yt_analysis(url, cancel)
    prefer_gallery = (
        (re.search(r"(?:^|\.)instagram\.com$", host) and parsed.path.startswith("/p/"))
        or (re.search(r"(?:^|\.)tiktok\.com$", host) and "/photo/" in parsed.path)
        or re.search(r"(?:^|\.)(?:pinterest\.[a-z.]+|pin\.it)$", host)
    )
    if prefer_gallery:
        primary, fallback = _gallery_analysis, _yt_analysis
    else:
        primary, fallback = _yt_analysis, _gallery_analysis
        try:
            direct = probe_file(url, cancel, inspect_torrent=True)
        except DownloadCancelled:
            raise
        except EngineError:
            pass
        else:
            if direct.items[0].formats[0].extension == "torrent":
                return _remote_torrent(url, cancel)
            return direct
    try:
        return primary(url, cancel)
    except DownloadCancelled:
        raise
    except EngineError as first:
        try:
            return fallback(url, cancel)
        except DownloadCancelled:
            raise
        except EngineError:
            raise first from None


def _yt_selection(choice: FormatChoice) -> list[str]:
    if choice.key == "best":
        return ["-f", "bv*+ba/b", "--merge-output-format", "mkv"]
    if match := re.fullmatch(r"video:(\d{3,4})", choice.key):
        height = match[1]
        return [
            "-f", f"bv*[height<={height}]+ba/b[height<={height}]",
            "--merge-output-format", "mkv",
        ]
    if match := re.fullmatch(r"audio:(mp3|m4a|wav)", choice.key):
        extension = match[1]
        return ["-f", "ba/b", "-x", "--audio-format", extension, "--audio-quality", "128K"]
    raise EngineError("This download format is no longer available.")


def _yt_download(
    item: MediaItem, choice: FormatChoice, staging: Path,
    progress: Callable[[Progress], None], cancel: Event, rate_limit: int,
) -> Path:
    selected = _yt_selection(choice)
    if _media_tools is None and choice.mode in {"convert", "merge"}:
        require_tool("ffmpeg", cancel)
    output: Path | None = None
    last_progress = Progress()
    received: dict[str, int] = {}
    totals: dict[str, int] = {}
    transferred = 0
    args = [
        "--no-playlist", "--no-simulate", "--continue", "--no-overwrites", "--no-mtime",
        "--newline", "--progress", "--progress-delta", "0.2", "--no-skip-unavailable-fragments",
        "--retries", "2", "--fragment-retries", "2", "--windows-filenames",
        "-o", "%(title).120s [%(id).40s].%(ext)s",
        "--progress-template", f"download:{_PROGRESS_MARK}%(progress)j",
        "--progress-template", f"postprocess:{_PHASE_MARK}%(progress.postprocessor)s",
        "--print", f"after_move:{_PATH_MARK}%(filepath)j",
        *selected,
    ]
    if rate_limit:
        args.extend(("--limit-rate", str(rate_limit)))

    def on_line(line: str) -> None:
        nonlocal output, last_progress, transferred
        if line.startswith(_PATH_MARK):
            candidate = Path(json.loads(line.removeprefix(_PATH_MARK)))
            output = candidate if candidate.is_absolute() else staging / candidate
        elif line.startswith(_PROGRESS_MARK):
            data = json.loads(line.removeprefix(_PROGRESS_MARK))
            downloaded = _positive_int(data.get("downloaded_bytes")) or 0
            filename = Path(str(data.get("filename") or "")).name.removesuffix(".part")
            previous = received.get(filename)
            # yt-dlp starts this counter at the resumed offset. Use the first sample
            # as the baseline when the transfer starts with files already on disk.
            if previous is None:
                previous = initial_sizes.get(filename, 0)
            transferred += max(0, downloaded - previous)
            received[filename] = downloaded
            total = _positive_int(data.get("total_bytes") or data.get("total_bytes_estimate"))
            if total is not None:
                totals[filename] = total
            if choice.mode == "merge" or len(totals) > 1:
                total = max(sum(totals.values()), choice.source_bytes or 0) or None
            last_progress = Progress(
                sum(received.values()), total, _positive_number(data.get("speed")),
                _positive_number(data.get("eta")), transferred=transferred,
            )
            progress(last_progress)
        elif line.startswith(_PHASE_MARK):
            processor = line.removeprefix(_PHASE_MARK)
            if processor in {"Merger", "ExtractAudio", "VideoConvertor", "VideoRemuxer"}:
                phase = "merging" if processor == "Merger" else "converting"
                progress(Progress(last_progress.downloaded, last_progress.total, phase=phase,
                                  transferred=transferred))

    initial_sizes = {
        str(path.relative_to(staging)).removesuffix(".part"): path.stat().st_size
        for path in staging.glob("*.part")
    }
    _run_yt([*args, "--", item.url], cancel, on_line, cwd=staging)
    if output is None or not _usable_output(output, staging):
        raise EngineError("The media engine finished without a usable output file.")
    return output


def _usable_output(path: Path, staging: Path) -> bool:
    return (
        path.suffix.lower().lstrip(".") in _MEDIA_EXTENSIONS
        and path.resolve().parent == staging.resolve()
        and path.is_file()
        and path.stat().st_size > 0
    )


def _gallery_download(
    item: MediaItem, choice: FormatChoice, staging: Path,
    progress: Callable[[Progress], None], cancel: Event, rate_limit: int,
) -> Path:
    indexed = re.fullmatch(r"gallery:([1-9]\d*):[a-f0-9]{24}:([a-f0-9]{24})", item.media_id)
    if indexed is None:
        raise EngineError("The selected gallery item is invalid. Analyze the URL again.")
    final = staging / _safe_name(f"{item.title}.{choice.extension}")
    if _usable_output(final, staging):
        return final
    records = _gallery_records(item.url, cancel)
    matches = {
        str(index): media_url for index, (media_url, info) in enumerate(records, 1)
        if _gallery_record_key(media_url, info) == indexed[2]
    }
    if not matches:
        raise EngineError("This item changed or was removed. Analyze the gallery again.")
    selected_index = indexed[1] if indexed[1] in matches else next(iter(matches))
    prefix = f"gallery-{indexed[2]}"
    args = [
        "--warning", "--windows-filenames", "--range", selected_index,
        "--directory", str(staging), "--filename", prefix + ".{extension}",
        "--Print", f"prepare:{_GALLERY_MARK}{{_url!j}}",
    ]
    if rate_limit:
        args.extend(("-o", f"downloader.http.rate={rate_limit}"))
    initial = max((path.stat().st_size for path in staging.glob(f"{prefix}.*.part")), default=0)
    previous = initial
    start = monotonic()
    seen_url = False
    expected_url = _gallery_url_key(matches[selected_index])
    changed = False

    def verify_url(line: str) -> None:
        nonlocal seen_url, changed
        if line.startswith(_GALLERY_MARK):
            media_url = json.loads(line.removeprefix(_GALLERY_MARK))
            if not isinstance(media_url, str) or _gallery_url_key(media_url) != expected_url:
                changed = True
                raise EngineError("The selected gallery item changed. Analyze the gallery again.")
            seen_url = True

    def report_size() -> None:
        nonlocal previous
        candidates = (*staging.glob(f"{prefix}.*.part"), *staging.glob(f"{prefix}.*"))
        sizes = []
        for path in candidates:
            try:
                sizes.append(path.stat().st_size)
            except FileNotFoundError:
                continue
        current = max(sizes, default=0)
        if current != previous:
            transferred = max(0, current - initial)
            speed = transferred / max(0.001, monotonic() - start)
            total = choice.source_bytes
            eta = max(0.0, (total - current) / speed) if total and speed else None
            progress(Progress(current, total, speed or None, eta, transferred=transferred))
            previous = current

    try:
        _run_gallery([*args, "--", item.url], cancel, verify_url, cwd=staging, on_idle=report_size)
    finally:
        report_size()
        if changed:
            for path in staging.glob(f"{prefix}.*"):
                path.unlink(missing_ok=True)
    outputs = [path for path in staging.glob(f"{prefix}.*") if _usable_output(path, staging)]
    if not seen_url or len(outputs) != 1:
        raise EngineError("The gallery engine did not return one usable media file.")
    output = outputs[0]
    if output.suffix.lower() != f".{choice.extension}":
        raise EngineError("The selected gallery item changed format. Analyze the gallery again.")
    return output.replace(final)


def supported_pause(item: MediaItem) -> bool:
    """A paused job can be restarted. Byte continuation depends on the source."""
    return not item.platform.casefold().endswith(" live")


def download(
    item: MediaItem,
    choice: FormatChoice,
    staging: Path,
    progress: Callable[[Progress], None],
    cancel: Event,
    *,
    rate_limit: int = 0,
    prior_bytes: int = 0,
) -> Path:
    """Write a selected format to a job-specific staging directory."""
    _check_cancel(cancel)
    if choice.key == "torrent":
        return torrent.download(item, staging, progress, cancel, rate_limit, prior_bytes)
    _validate_url(item.url)
    staging = staging.resolve()
    staging.mkdir(parents=True, exist_ok=True)
    rate_limit = max(0, rate_limit)
    if choice.key == "original":
        return _direct_download(item, staging, progress, cancel, rate_limit)
    if choice.key == "gallery":
        return _gallery_download(item, choice, staging, progress, cancel, rate_limit)
    return _yt_download(item, choice, staging, progress, cancel, rate_limit)
