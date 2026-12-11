"""Shared data for analysis, estimates, and the persistent queue."""

from dataclasses import dataclass, field
from time import time


@dataclass(frozen=True, slots=True)
class FormatChoice:
    key: str
    label: str
    extension: str
    mode: str = "original"
    source_bytes: int | None = None
    final_bytes: int | None = None
    peak_bytes: int | None = None
    estimated: bool = False


@dataclass(frozen=True, slots=True)
class MediaItem:
    url: str
    title: str
    duration: float | None = None
    thumbnail: str | None = None
    formats: tuple[FormatChoice, ...] = ()
    platform: str = ""
    media_id: str = ""
    torrent_metadata: str = ""


def media_identity(item: MediaItem) -> tuple[str, str]:
    if item.media_id:
        if item.media_id.startswith("gallery:"):
            parts = item.media_id.split(":")
            if len(parts) == 4:
                return item.platform.casefold(), f"gallery:{parts[2]}:{parts[3]}"
        return item.platform.casefold(), item.media_id
    return "", item.url


@dataclass(frozen=True, slots=True)
class Analysis:
    url: str
    title: str
    items: tuple[MediaItem, ...]
    platform: str = ""


@dataclass(frozen=True, slots=True)
class Progress:
    downloaded: int = 0
    total: int | None = None
    speed: float | None = None
    eta: float | None = None
    phase: str = "downloading"
    transferred: int | None = None


@dataclass(slots=True)
class Job:
    id: str
    item: MediaItem
    choice: FormatChoice
    destination: str
    status: str = "queued"
    downloaded: int = 0
    total: int | None = None
    speed: float | None = None
    eta: float | None = None
    error: str = ""
    output: str = ""
    created_at: float = field(default_factory=time)
    finished_at: float | None = None
    priority: int = 0
    playlist: str = ""
    attempts: int = 0
    number: int = 0
    pending_output: str = ""
    pending_source: str = ""
    destination_root: str = ""
