"""Install verified Windows media tools into a versioned per-user cache."""

import os
import subprocess
from dataclasses import dataclass
from hashlib import sha256
from http.client import HTTPException
from pathlib import Path
from shutil import copyfileobj
from tempfile import TemporaryDirectory
from threading import Event, Lock
from urllib.request import Request, urlopen
from zipfile import BadZipFile, ZipFile


@dataclass(frozen=True)
class ToolPackage:
    version: str
    url: str
    digest: str
    executable: str
    archive: str = ""
    members: tuple[str, ...] = ()


_FFMPEG = "ffmpeg-9.1-full_build-shared"
_ARIA2 = "aria2-1.37.0-win-64bit-build1"
PACKAGES = {
    "aria2c": ToolPackage(
        "1.37.0", f"https://github.com/aria2/aria2/releases/download/release-1.37.0/{_ARIA2}.zip",
        "67d015301eef0b612191212d564c5bb0a14b5b9c4796b76454276a4d28d9b288",
        "aria2c.exe", "zip", tuple(f"{_ARIA2}/{name}" for name in ("aria2c.exe", "COPYING", "LICENSE.OpenSSL")),
    ),
    "yt-dlp": ToolPackage(
        "2026.12.06",
        "https://github.com/yt-dlp/yt-dlp/releases/download/2026.12.06/yt-dlp.exe",
        "ac8abef21e2c2a6a341cff7969b05497aad40390b22beb5ab1bd1cdcf8792df5",
        "yt-dlp.exe",
    ),
    "gallery-dl": ToolPackage(
        "1.32.22", "https://codeberg.org/mikf/gallery-dl/releases/download/v1.32.22/gallery-dl.exe",
        "93b935caee40296ce1d0a0498bd8cd711d9da77502e7c213bef2db6e1a9655b7",
        "gallery-dl.exe",
    ),
    "deno": ToolPackage(
        "2.9.9", "https://github.com/denoland/deno/releases/download/v2.9.9/deno-x86_64-pc-windows-msvc.zip",
        "efdeb5d780faba02b4af2dddaaae6b360c188f97f0e43774df56e0240b7aeade",
        "deno.exe", "zip", ("deno.exe",),
    ),
    "ffmpeg": ToolPackage(
        "9.1", f"https://github.com/GyanD/codexffmpeg/releases/download/9.1/{_FFMPEG}.7z",
        "6bc6f09cd4379ed914489728044c1e0115861a9d47f7a1c07d71b8bec02708d7",
        "ffmpeg.exe", "7z",
        tuple(f"{_FFMPEG}/bin/{name}" for name in (
            "ffmpeg.exe", "ffprobe.exe", "avcodec-63.dll", "avdevice-63.dll", "avfilter-12.dll",
            "avformat-63.dll", "avutil-61.dll", "swresample-7.dll", "swscale-10.dll",
        )) + (f"{_FFMPEG}/LICENSE",),
    ),
}


class MediaToolError(Exception):
    pass


class MediaTools:
    def __init__(self, root: Path, status=None):
        self.root = root
        self.status = status
        self._locks = {name: Lock() for name in PACKAGES}

    @staticmethod
    def _directory(name: str, package: ToolPackage) -> str:
        return f"{name}-{package.version}-{package.digest[:12]}"

    def ensure(self, name: str, cancel: Event) -> str:
        package = PACKAGES[name]
        folder = self.root / self._directory(name, package)
        required = tuple(Path(member).name for member in package.members) or (package.executable,)
        lock = self._locks[name]
        while not lock.acquire(timeout=0.1):
            self._check_cancel(cancel)
        setting_up = False
        try:
            self._check_cancel(cancel)
            if folder.exists() and all((folder / file).is_file() for file in required):
                return str(folder / package.executable)
            setting_up = True
            self._report(name, "Downloading")
            self.root.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(prefix=f".{name}-", dir=self.root) as workspace:
                scratch = Path(workspace)
                payload = scratch / "download"
                self._fetch(name, package, payload, cancel)
                self._report(name, "Installing")
                ready = scratch / "ready"
                ready.mkdir()
                self._unpack(package, payload, ready, cancel)
                self._check_cancel(cancel)
                if not all((ready / file).is_file() for file in required):
                    raise MediaToolError(f"The {name} package is incomplete.")
                if folder.exists():
                    # A previous cache entry lost files. Move it aside before the atomic replacement.
                    folder.rename(scratch / "incomplete")
                ready.rename(folder)
            return str(folder / package.executable)
        except (OSError, ValueError, KeyError, HTTPException, BadZipFile, subprocess.SubprocessError) as error:
            raise MediaToolError(f"Could not set up {name}. Check your connection and disk space, then retry.") from error
        finally:
            try:
                if setting_up:
                    self._report(name, "")
            finally:
                lock.release()

    def _report(self, name: str, phase: str, percent: int = -1) -> None:
        if self.status:
            self.status(name, phase, percent)

    @staticmethod
    def _check_cancel(cancel: Event) -> None:
        if cancel.is_set():
            raise MediaToolError("Media tool setup cancelled.")

    def _fetch(self, name: str, package: ToolPackage, payload: Path, cancel: Event) -> None:
        request = Request(package.url, headers={"User-Agent": "Grabivy", "Accept-Encoding": "identity"})
        digest = sha256()
        with urlopen(request, timeout=12) as response, payload.open("wb") as output:
            if response.url.split(":", 1)[0] != "https":
                raise MediaToolError("Media tools require an HTTPS download.")
            total = response.length
            received = 0
            percent = 0
            if total:
                self._report(name, "Downloading", percent)
            while chunk := response.read1(128 * 1024):
                self._check_cancel(cancel)
                digest.update(chunk)
                output.write(chunk)
                if total:
                    received += len(chunk)
                    current = min(100, received * 100 // total)
                    if current != percent:
                        percent = current
                        self._report(name, "Downloading", percent)
        self._report(name, "Verifying")
        if digest.hexdigest() != package.digest:
            raise MediaToolError("Media tool update failed its SHA-256 check. Retry to download a new copy.")

    def _unpack(self, package: ToolPackage, payload: Path, ready: Path, cancel: Event) -> None:
        if package.archive == "zip":
            with ZipFile(payload) as archive:
                for member in package.members:
                    self._check_cancel(cancel)
                    with archive.open(member) as source, (ready / Path(member).name).open("wb") as output:
                        copyfileobj(source, output)
        elif package.archive == "7z":
            tar = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "tar.exe"
            with subprocess.Popen(
                [str(tar), "-xf", str(payload), "-C", str(payload.parent), "--", *package.members],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW,
            ) as process:
                while process.poll() is None:
                    if cancel.wait(0.1):
                        process.kill()
                        self._check_cancel(cancel)
                if process.returncode:
                    raise MediaToolError("Windows could not extract the FFmpeg package.")
            for member in package.members:
                (payload.parent / member).rename(ready / Path(member).name)
        else:
            payload.rename(ready / package.executable)
