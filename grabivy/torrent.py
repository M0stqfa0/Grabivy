"""Inspect BitTorrent v1 sources and run a private aria2 worker per transfer."""

import base64
import binascii
import json
import re
import socket
import stat
import subprocess
from dataclasses import dataclass
from hashlib import sha1
from http.client import HTTPConnection, HTTPException
from itertools import chain
from pathlib import Path
from secrets import token_hex
from time import monotonic
from urllib.parse import parse_qs, urlsplit

from . import engines
from .models import Analysis, FormatChoice, MediaItem, Progress
from .processes import own_process

MAX_METADATA = 4 * 1024 * 1024
_BAD_METADATA = "This is not a valid or supported BitTorrent v1 file."
_UNSAFE_NAMES = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"}
_UNSAFE_NAMES.update(f"{prefix}{n}" for prefix in ("COM", "LPT") for n in "123456789¹²³")


@dataclass(frozen=True)
class Metadata:
    identity: str
    title: str
    size: int


def _decode(data: bytes) -> tuple[dict, bytes]:
    position = 0
    info_bytes = b""

    def read(depth: int = 0):
        nonlocal position, info_bytes
        if depth > 24 or position >= len(data):
            raise ValueError
        marker = data[position:position + 1]
        if marker in {b"d", b"l"}:
            position += 1
            result = {} if marker == b"d" else []
            while data[position:position + 1] != b"e":
                value = read(depth + 1)
                if isinstance(result, list):
                    result.append(value)
                    continue
                if not isinstance(value, bytes) or value in result:
                    raise ValueError
                start = position
                result[value] = read(depth + 1)
                if depth == 0 and value == b"info":
                    info_bytes = data[start:position]
            position += 1
            return result
        if marker == b"i":
            number = re.match(rb"i(0|-?[1-9][0-9]{0,18})e", data[position:position + 23])
            if not number:
                raise ValueError
            position += number.end()
            return int(number[1])
        length = re.match(rb"(0|[1-9][0-9]{0,7}):", data[position:position + 9])
        if not length:
            raise ValueError
        start = position + length.end()
        position = start + int(length[1])
        if position > len(data):
            raise ValueError
        return data[start:position]

    result = read()
    if not isinstance(result, dict) or position != len(data):
        raise ValueError
    return result, info_bytes


def _component(value: bytes) -> str:
    name = value.decode("utf-8", errors="strict")
    if (
        not name or len(name.encode("utf-16-le")) > 510 or name.endswith((" ", "."))
        or re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
        or name.split(".")[0].rstrip().upper() in _UNSAFE_NAMES
    ):
        raise ValueError
    return name


def _preferred(container: dict, key: bytes):
    original = container[key]
    preferred = container.get(key + b".utf-8", original)
    # aria2 may consult either key. Require both to describe the same paths.
    if preferred != original:
        raise ValueError
    return preferred


def metadata(data: bytes) -> Metadata:
    if len(data) > MAX_METADATA:
        raise engines.EngineError("This torrent file exceeds the 4 MiB metadata limit.")
    try:
        root, info_bytes = _decode(data)
        info = root[b"info"]
        title = _component(_preferred(info, b"name"))
        paths, folders = set(), {}
        size = 0
        files = info.get(b"files", [info])
        if not isinstance(files, list) or not files or (b"files" in info and b"length" in info):
            raise ValueError
        for file in files:
            length = file[b"length"]
            if type(length) is not int or length < 0 or b"l" in file.get(b"attr", b""):
                raise ValueError
            size += length
            if b"files" in info:
                parts = _preferred(file, b"path")
                if not isinstance(parts, list) or not parts:
                    raise ValueError
                path = tuple(_component(part) for part in parts)
                key = tuple(part.casefold() for part in path)
                if key in paths or key in folders:
                    raise ValueError
                for index in range(1, len(key)):
                    parent = key[:index]
                    if parent in paths or folders.setdefault(parent, path[:index]) != path[:index]:
                        raise ValueError
                paths.add(key)
        chunk = info[b"piece length"]
        if (
            type(chunk) is not int or not 0 < chunk <= 2**31 - 1
            or size >= 2**63 or not isinstance(info[b"pieces"], bytes)
            or len(info[b"pieces"]) != 20 * ((size + chunk - 1) // chunk)
        ):
            raise ValueError
        return Metadata(sha1(info_bytes).hexdigest(), title, size)
    except (AttributeError, KeyError, TypeError, ValueError):
        raise engines.EngineError(_BAD_METADATA) from None


def analyze_magnet(url: str) -> Analysis:
    try:
        parsed = urlsplit(url)
        if len(url) > 16_384 or parsed.scheme != "magnet" or parsed.netloc or parsed.path or parsed.fragment:
            raise ValueError
        query = parse_qs(parsed.query, max_num_fields=128)
        hashes = []
        for value in query.get("xt", ()):
            if not value.lower().startswith("urn:btih:"):
                continue
            digest = value[9:]
            if re.fullmatch(r"[a-fA-F0-9]{40}", digest):
                hashes.append(digest.lower())
            elif re.fullmatch(r"[a-zA-Z2-7]{32}", digest):
                hashes.append(base64.b32decode(digest, casefold=True).hex())
            else:
                raise ValueError
        if len(set(hashes)) != 1:
            raise ValueError
        title = " ".join(query.get("dn", [""])[0].split())[:200] or f"Torrent {hashes[0][:12]}"
        return _analysis(url, title, hashes[0])
    except (binascii.Error, ValueError):
        raise engines.EngineError("Enter a magnet link with a valid BitTorrent v1 info hash.") from None


def _analysis(url: str, title: str, identity: str, data: bytes = b"", size: int | None = None) -> Analysis:
    choice = FormatChoice("torrent", "Torrent files", "", source_bytes=size, final_bytes=size, peak_bytes=size)
    item = MediaItem(
        url, title, formats=(choice,), platform="BitTorrent", media_id=identity,
        torrent_metadata=base64.b64encode(data).decode("ascii"),
    )
    return Analysis(url, title, (item,), item.platform)


def analyze_file(url: str, stream, cancel) -> Analysis:
    data = bytearray()
    while len(data) <= MAX_METADATA:
        engines._check_cancel(cancel)
        block = stream.read(min(128 * 1024, MAX_METADATA + 1 - len(data)))
        if not block:
            break
        data.extend(block)
    payload = bytes(data)
    info = metadata(payload)
    return _analysis(url, info.title, info.identity, payload, info.size)


class _Worker:
    def __init__(self, executable: str, workspace: Path, rate_limit: int):
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            self.port = listener.getsockname()[1]
        self.secret = token_hex(32)
        self.command = [
            executable, "--no-conf=true", "--enable-rpc=true", "--rpc-listen-all=false",
            f"--rpc-listen-port={self.port}", f"--rpc-secret={self.secret}",
            f"--rpc-max-request-size={2 * MAX_METADATA}", "--rpc-save-upload-metadata=false",
            "--follow-torrent=false", "--follow-metalink=false", "--seed-time=0",
            "--continue=true", "--check-integrity=true", "--auto-file-renaming=false",
            "--allow-overwrite=false", "--file-allocation=none",
            f"--dht-file-path={workspace / 'dht.dat'}", f"--dht-file-path6={workspace / 'dht6.dat'}",
            f"--max-overall-download-limit={rate_limit}",
        ]

    def __enter__(self):
        self.process = subprocess.Popen(
            self.command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.release_process = own_process(self.process.pid)
        return self

    def __exit__(self, *_error):
        try:
            if self.process.poll() is None:
                try:
                    self.call("shutdown")
                    self.process.wait(timeout=5)
                except (OSError, HTTPException, engines.EngineError, subprocess.TimeoutExpired):
                    self.process.kill()
                    self.process.wait()
        finally:
            if self.release_process:
                self.release_process()

    def call(self, method: str, *args):
        connection = HTTPConnection("127.0.0.1", self.port, timeout=1)
        try:
            body = json.dumps({
                "jsonrpc": "2.0", "id": 1, "method": f"aria2.{method}",
                "params": [f"token:{self.secret}", *args],
            })
            connection.request("POST", "/jsonrpc", body, {"Content-Type": "application/json"})
            response = connection.getresponse()
            reply = json.loads(response.read())
            if "result" not in reply:
                raise engines.EngineError("The torrent engine could not perform the requested operation.")
            return reply["result"]
        finally:
            connection.close()

    def ready(self, cancel):
        deadline = monotonic() + 8
        while self.process.poll() is None and monotonic() < deadline:
            engines._check_cancel(cancel)
            try:
                self.call("getVersion")
                return
            except (OSError, HTTPException):
                cancel.wait(0.15)
        raise engines.EngineError("The torrent engine could not start. Retry the download.", retryable=True)

    def wait(self, gid, progress, cancel, *, getting_metadata=False, prior_bytes=0):
        deadline = monotonic() + 180
        previous = 0
        while True:
            engines._check_cancel(cancel)
            keys = ["status", "completedLength", "totalLength", "downloadSpeed", "errorCode"]
            try:
                status = self.call("tellStatus", gid, keys)
            except (OSError, HTTPException) as error:
                raise engines.EngineError("Lost the connection to the torrent engine.", retryable=True) from error
            done = int(status.get("completedLength", 0))
            total = int(status.get("totalLength", 0)) or None
            speed = int(status.get("downloadSpeed", 0))
            if not getting_metadata:
                eta = max(0, total - done) / speed if total is not None and speed else None
                progress(Progress(done, total, speed or None, eta, transferred=max(0, done - prior_bytes)))
            if status["status"] == "complete":
                return
            if status["status"] in {"error", "removed"}:
                code = status.get("errorCode", "unknown")
                raise engines.EngineError(
                    f"The torrent engine stopped (aria2 error {code}).",
                    retryable=code in {"2", "5", "6", "19", "21", "23", "29"},
                )
            if done != previous or speed:
                deadline = monotonic() + 180
                previous = done
            if monotonic() >= deadline:
                message = "No peers supplied the magnet metadata." if getting_metadata else "No torrent data arrived for three minutes."
                raise engines.EngineError(f"{message} Retry when peers or a web seed are available.")
            cancel.wait(0.35)


def _check_tree(folder: Path) -> None:
    for entry in chain((folder,), folder.rglob("*")):
        info = entry.lstat()
        if (
            not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode))
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or (stat.S_ISREG(info.st_mode) and info.st_nlink != 1)
        ):
            raise engines.EngineError("The torrent workspace contains a linked or invalid file.")


def download(item, staging, progress, cancel, rate_limit, prior_bytes):
    executable = engines.require_tool("aria2c", cancel)
    _check_tree(staging)
    payload = staging / "payload"
    payload.mkdir(exist_ok=True)
    with _Worker(executable, staging, rate_limit) as worker:
        worker.ready(cancel)
        if item.torrent_metadata:
            data = base64.b64decode(item.torrent_metadata, validate=True)
        else:
            saved = staging / f"{item.media_id}.torrent"
            if not saved.exists():
                gid = worker.call("addUri", [item.url], {
                    "dir": str(staging), "bt-metadata-only": "true", "bt-save-metadata": "true",
                })
                worker.wait(gid, progress, cancel, getting_metadata=True)
            with saved.open("rb") as stream:
                data = stream.read(MAX_METADATA + 1)
        info = metadata(data)
        if info.identity != item.media_id:
            raise engines.EngineError("The torrent metadata does not match its info hash.")
        engines._check_cancel(cancel)
        gid = worker.call("addTorrent", base64.b64encode(data).decode("ascii"), [], {"dir": str(payload)})
        worker.wait(gid, progress, cancel, prior_bytes=prior_bytes)
    _check_tree(payload)
    output = payload / info.title
    if not output.exists():
        raise engines.EngineError("The torrent engine did not return the expected file or folder.")
    return output
