"""Coordinate background work and durable download state."""

import logging
import os
import re
import shutil
import stat
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from threading import Event
from time import monotonic, time
from urllib.parse import urlsplit
from uuid import uuid4

from PySide6.QtCore import QCoreApplication, QEvent, QObject, Qt, QTimer, Signal

from . import engines, torrent
from .models import Analysis, FormatChoice, Job, MediaItem, Progress, media_identity
from .store import Store

LOGGER = logging.getLogger(__name__)
ACTIVE = {"downloading", "processing"}
HISTORY = {"completed", "cancelled", "failed"}
MAX_ATTEMPTS = 3


class Controller(QObject):
    jobs_changed = Signal()
    analysis_finished = Signal(object)
    notice = Signal(str)
    media_tool_status = Signal(str, str, int)
    busy_changed = Signal(bool)
    settings_changed = Signal()
    completed = Signal(str)
    batch_analysis_finished = Signal(object)
    _analysis_result = Signal(object, object)
    _clipboard_result = Signal(object, object)
    _progress_result = Signal(str, object)
    _download_result = Signal(str, object, object)

    def __init__(self, database: Path, destination: Path) -> None:
        super().__init__()
        self.data_directory = database.parent
        self.store = Store(database)
        self.settings = {
            "destination": str(destination),
            "concurrency": 2,
            "rate_limit": 0,
            "theme": "dark",
            "clipboard": False,
            "clipboard_auto": False,
            "tray": True,
            "notifications": True,
            "monthly_limit": 0,
        } | self.store.settings()
        self._jobs = {job.id: job for job in self.store.jobs()}
        self._pool = ThreadPoolExecutor(max_workers=9, thread_name_prefix="grabivy")
        self._analysis_stop: Event | None = None
        self._clipboard_stop: Event | None = None
        self._clipboard_pending: dict[str, None] = {}
        self._running: dict[str, Event] = {}
        self._stopping: dict[str, str] = {}
        self._delayed: set[str] = set()
        self._attempt_bytes: dict[str, int] = {}
        self._session_bytes = 0
        self._closing = False
        self._analysis_result.connect(self._on_analysis, Qt.ConnectionType.QueuedConnection)
        self._clipboard_result.connect(self._on_clipboard, Qt.ConnectionType.QueuedConnection)
        self._progress_result.connect(self._on_progress, Qt.ConnectionType.QueuedConnection)
        self._download_result.connect(self._on_download, Qt.ConnectionType.QueuedConnection)
        self._recover()
        QTimer.singleShot(0, self._schedule)
        self._schedule_timer = QTimer(self)
        self._schedule_timer.setInterval(60_000)
        self._schedule_timer.timeout.connect(self._schedule)
        self._schedule_timer.start()

    def _recover(self) -> None:
        for job in self._jobs.values():
            if job.pending_output:
                pending = Path(job.pending_output)
                if pending.is_file() or (job.choice.key == "torrent" and pending.is_dir()):
                    source = job.pending_source or pending.name
                    try:
                        staging = checked_staging(self._staging(job), job.destination_root)
                        staged = staging / source
                        recovered = (
                            (Path(source).name == source or (
                                job.choice.key == "torrent" and Path(source).parts == ("payload", Path(source).name)
                            ))
                            and not pending.is_symlink()
                            and pending.parent.resolve() == staging.parent.parent
                            and (not staged.exists() or self._same_file(staged, pending))
                        )
                    except OSError:
                        recovered = False
                    if recovered:
                        job.status = "completed"
                        job.output = str(pending)
                        job.finished_at = time()
                        self._clean_staging(job)
                job.pending_output = ""
                job.pending_source = ""
            if job.status in ACTIVE:
                job.status = "queued"
                job.speed = job.eta = None
                job.attempts = max(job.attempts - 1, 0)
        self.store.save(*self._jobs.values())

    def jobs(self) -> list[Job]:
        return list(reversed(self._jobs.values()))

    def analyze(self, url: str) -> None:
        if self._analysis_stop is not None or self._closing:
            return
        urls = tuple(dict.fromkeys(url.split()))
        if not urls:
            self.notice.emit("Paste a download URL to analyze.")
            return
        if any(not (self._valid_url(value) or value.lower().startswith("magnet:")) for value in urls):
            self.notice.emit("Enter HTTP or HTTPS URLs without embedded credentials, or paste a magnet link.")
            return
        self._start_analysis(urls)

    def analyze_torrent_files(self, files: list[Path]) -> None:
        if files and self._analysis_stop is None and not self._closing:
            self._start_analysis(tuple(dict.fromkeys(files)))

    def _start_analysis(self, sources: tuple[str | Path, ...]) -> None:
        event = Event()
        self._analysis_stop = event
        self.busy_changed.emit(True)
        self._pool.submit(self._inspect, sources, event)

    def cancel_analysis(self) -> None:
        if self._analysis_stop is not None:
            self._analysis_stop.set()

    def capture_clipboard(self, urls: list[str]) -> None:
        if self._closing or not self.settings["clipboard_auto"]:
            return
        for url in urls:
            if len(self._clipboard_pending) == 20:
                break
            if self._valid_url(url):
                self._clipboard_pending[url] = None
        self._start_clipboard_probe()

    def _start_clipboard_probe(self) -> None:
        if self._clipboard_stop is not None or not self._clipboard_pending:
            return
        event = Event()
        self._clipboard_stop = event
        urls = tuple(self._clipboard_pending)
        self._clipboard_pending.clear()
        self._pool.submit(self._inspect_clipboard, urls, event)

    def _inspect_clipboard(self, urls: tuple[str, ...], event: Event) -> None:
        for url in urls:
            if event.is_set():
                break
            try:
                result = engines.probe_file(url, event)
            except engines.DownloadCancelled:
                break
            except engines.EngineError:
                continue
            except Exception:
                LOGGER.exception("Clipboard file detection failed")
                continue
            self._clipboard_result.emit(event, result)
        self._clipboard_result.emit(event, None)

    def _on_clipboard(self, event: Event, result: Analysis | None) -> None:
        if result is None:
            self._clipboard_stop = None
            if not self._closing and self.settings["clipboard_auto"]:
                self._start_clipboard_probe()
        elif not self._closing and self.settings["clipboard_auto"] and not event.is_set():
            (item,) = result.items
            self.enqueue(result, [item], {media_identity(item): item.formats[0]})

    @staticmethod
    def _valid_url(value: str) -> bool:
        try:
            parsed = urlsplit(value)
            return (
                parsed.scheme in {"http", "https"}
                and bool(parsed.hostname)
                and parsed.username is None
                and all(ord(character) >= 32 for character in value)
            )
        except ValueError:
            return False

    def _inspect(self, sources: tuple[str | Path, ...], event: Event) -> None:
        results = []
        errors = []
        for source in sources:
            if event.is_set():
                break
            try:
                if isinstance(source, Path):
                    with source.open("rb") as stream:
                        result = torrent.analyze_file(source.absolute().as_uri(), stream, event)
                else:
                    result = engines.analyze(source, event)
                if result.items:
                    results.append(result)
                else:
                    errors.append("The link did not contain downloadable media.")
            except engines.DownloadCancelled:
                break
            except engines.EngineError as error:
                errors.append(str(error))
            except OSError:
                errors.append("The source could not be read. Check the file or connection and try again.")
            except Exception:
                LOGGER.exception("Media analysis failed")
                errors.append("Media analysis failed. See the diagnostic log.")
        self._analysis_result.emit(results if not event.is_set() else [], errors)

    def _on_analysis(self, results: list[Analysis], errors: list[str]) -> None:
        self._analysis_stop = None
        self.busy_changed.emit(False)
        if self._closing:
            return
        if errors:
            self.notice.emit(errors[0] if len(errors) == 1 else f"{len(errors)} links failed. {errors[0]}")
        if len(results) > 1:
            items = tuple({media_identity(item): item for result in results for item in result.items}.values())
            self.batch_analysis_finished.emit(results)
            self.analysis_finished.emit(Analysis("", "Batch download", items, "Batch"))
        else:
            self.analysis_finished.emit(results[0] if results else None)

    def enqueue(
        self,
        analysis: Analysis,
        items: list[MediaItem],
        choices: dict[tuple[str, str], FormatChoice],
        destination: Path | None = None,
    ) -> int:
        target = Path(destination or self.settings["destination"]).expanduser().absolute()
        destination_root = str(target)
        is_playlist = bool(analysis.url and len(analysis.items) > 1)
        playlist = safe_name(analysis.title) if is_playlist else ""
        if playlist:
            target /= playlist
        positions = {}
        for position, item in enumerate(analysis.items, 1):
            positions.setdefault(media_identity(item), position)
        existing = {self._job_key(job) for job in self._jobs.values() if self._blocks_duplicate(job)}
        additions = []
        for item in items:
            identity = media_identity(item)
            choice = choices.get(identity)
            if choice is None:
                continue
            job = Job(
                uuid4().hex, replace(item, formats=()), choice, str(target),
                total=choice.source_bytes, playlist=playlist,
                number=positions.get(identity, 0) if is_playlist else 0,
                destination_root=destination_root,
            )
            key = self._job_key(job)
            if key in existing:
                continue
            existing.add(key)
            additions.append(job)
        self.store.save(*additions)
        self._jobs.update((job.id, job) for job in additions)
        skipped = len(items) - len(additions)
        if skipped:
            self.notice.emit(f"Added {len(additions)}. Skipped {skipped} duplicates or unavailable items.")
        self.jobs_changed.emit()
        self._schedule()
        return len(additions)

    @staticmethod
    def _job_key(job: Job) -> tuple[tuple[str, str], str, str]:
        return media_identity(job.item), job.choice.key, os.path.normcase(job.destination)

    @staticmethod
    def _blocks_duplicate(job: Job) -> bool:
        if job.status == "completed":
            return bool(job.output and (
                Path(job.output).is_file() or (job.choice.key == "torrent" and Path(job.output).is_dir())
            ))
        return job.status not in HISTORY

    def _schedule(self) -> None:
        if self._closing:
            return
        queued = sorted(
            (job for job in self._jobs.values() if job.status == "queued" and job.id not in self._delayed),
            key=lambda job: (-job.priority, job.created_at),
        )
        slots = max(0, self.settings["concurrency"] - len(self._running))
        limit = self.settings["monthly_limit"]
        if queued and slots and limit and self._monthly_usage() >= limit:
            return
        for job in queued[:slots]:
            self._start(job)

    def _start(self, job: Job) -> None:
        job.status = "downloading"
        job.attempts += 1
        job.error = ""
        self.store.save(job)
        event = Event()
        self._running[job.id] = event
        self._attempt_bytes[job.id] = 0
        self._pool.submit(
            self._transfer, job.id, job.item, job.choice, self._staging(job), event,
            self.settings["rate_limit"], job.destination_root, job.downloaded,
        )
        self.jobs_changed.emit()

    def _transfer(
        self, job_id: str, item: MediaItem, choice: FormatChoice,
        staging: Path, event: Event, rate_limit: int, destination_root: str, prior_bytes: int = 0,
    ) -> None:
        last_at = 0.0
        last_phase = ""
        latest = None

        def report(progress: Progress) -> None:
            nonlocal last_at, last_phase, latest
            now = monotonic()
            latest = progress
            if now - last_at >= 0.25 or progress.phase != last_phase:
                self._progress_result.emit(job_id, progress)
                last_at, last_phase = now, progress.phase

        output, error = None, None
        try:
            checked = checked_staging(staging, destination_root)
            checked.mkdir(parents=True, exist_ok=True)
            checked_staging(staging, destination_root)
            options = {"prior_bytes": prior_bytes} if choice.key == "torrent" else {}
            output = engines.download(item, choice, checked, report, event, rate_limit=rate_limit, **options)
        except (engines.EngineError, OSError) as failure:
            error = failure
        except Exception as failure:
            LOGGER.exception("Download worker failed")
            error = failure
        if latest is not None:
            self._progress_result.emit(job_id, latest)
        self._download_result.emit(job_id, output, error)

    def _on_progress(self, job_id: str, progress: Progress) -> None:
        if job_id not in self._running:
            return
        job = self._jobs[job_id]
        current = progress.transferred
        previous = self._attempt_bytes[job_id]
        delta = max(0, current - previous) if current is not None else 0
        self._attempt_bytes[job_id] += delta
        self._session_bytes += delta
        job.downloaded = progress.downloaded
        job.total = progress.total or job.total
        job.speed, job.eta = progress.speed, progress.eta
        if job_id not in self._stopping:
            job.status = "downloading" if progress.phase == "downloading" else "processing"
        self.store.save(job, transferred=delta)
        self.jobs_changed.emit()

    def _on_download(self, job_id: str, output: Path | None, error: Exception | None) -> None:
        if job_id not in self._running:
            return
        self._running.pop(job_id)
        self._attempt_bytes.pop(job_id)
        job = self._jobs[job_id]
        requested = self._stopping.pop(job_id, None)
        job.speed = job.eta = None
        if requested == "cancelled":
            job.status = requested
            self._clean_staging(job)
        elif output is not None:
            try:
                self._publish(job, output)
            except OSError as failure:
                job.status = "failed"
                job.error = str(failure)
        elif requested in {"paused", "queued"}:
            job.status = requested
            job.attempts = max(0, job.attempts - 1)
        elif getattr(error, "retryable", False) and job.attempts < MAX_ATTEMPTS:
            job.status = "queued"
            job.error = f"Retrying shortly. {error}"
            self._delayed.add(job_id)
            QTimer.singleShot(1500 * job.attempts, lambda: self._retry_ready(job_id))
        else:
            job.status = "failed"
            job.error = str(error or "No file was returned by the download engine.")
            LOGGER.info("Download %s exhausted or failed (%s)", job.id, type(error).__name__)
        if job.status in HISTORY:
            job.finished_at = time()
        self.store.save(job)
        if job.status == "completed":
            self._clean_staging(job)
            self.completed.emit(job.item.title)
        self.jobs_changed.emit()
        self._schedule()

    def _retry_ready(self, job_id: str) -> None:
        self._delayed.discard(job_id)
        self._schedule()

    @staticmethod
    def _staging(job: Job) -> Path:
        destination = Path(job.destination)
        legacy = destination / ".grabivy" / job.id
        current = destination / ".pickup" / job.id
        return legacy if not current.exists() and legacy.exists() else current

    @staticmethod
    def _same_file(first: Path, second: Path) -> bool:
        try:
            return first.samefile(second)
        except OSError:
            return False

    def _publish(self, job: Job, output: Path) -> None:
        staging = checked_staging(self._staging(job), job.destination_root)
        output = output.resolve(strict=True)
        is_torrent = job.choice.key == "torrent"
        directory = is_torrent and output.is_dir()
        expected_parent = staging / "payload" if is_torrent else staging
        if not (output.is_file() or directory) or output.parent != expected_parent:
            raise OSError("The engine returned a file outside the download workspace.")
        folder = staging.parent.parent
        prefix = f"{job.number:03d} - " if job.number else ""
        stem = safe_name(output.name if directory else output.stem)
        extension = "" if directory else output.suffix
        index = 1
        while True:
            suffix = "" if index == 1 else f" ({index})"
            final = folder / f"{prefix}{stem}{suffix}{extension}"
            if os.path.lexists(final):
                index += 1
                continue
            job.pending_output = str(final)
            job.pending_source = str(output.relative_to(staging))
            self.store.save(job)
            try:
                if os.name == "nt" or directory:
                    output.rename(final)
                else:
                    os.link(output, final)
            except FileExistsError:
                job.pending_output = ""
                job.pending_source = ""
                self.store.save(job)
                index += 1
                continue
            except OSError:
                job.pending_output = ""
                job.pending_source = ""
                raise
            job.pending_output = ""
            job.pending_source = ""
            job.output = str(final)
            job.status = "completed"
            job.error = ""
            return

    def _clean_staging(self, job: Job) -> None:
        try:
            staging = checked_staging(self._staging(job), job.destination_root)
        except OSError:
            return
        shutil.rmtree(staging, ignore_errors=True)
        try:
            staging.parent.rmdir()
        except OSError:
            pass

    def pause(self, job_id: str) -> None:
        job = self._jobs.get(job_id)
        if job and self.can_pause(job):
            self._request_stop(job, "paused")

    @staticmethod
    def can_pause(job: Job) -> bool:
        return (
            job.status == "queued"
            or (job.status == "downloading" and engines.supported_pause(job.item))
        )

    def can_resume(self, job: Job) -> bool:
        return job.status == "paused" and job.id not in self._running

    def pause_all(self) -> None:
        jobs = [job for job in self._jobs.values() if self.can_pause(job)]
        if not jobs:
            return
        for job in jobs:
            self._stop_job(job, "paused")
        self.store.save(*jobs)
        self.jobs_changed.emit()

    def resume_all(self) -> None:
        jobs = [job for job in self._jobs.values() if self.can_resume(job) and not self._has_duplicate(job)]
        if not jobs:
            return
        for job in jobs:
            self._requeue(job)
        self.store.save(*jobs)
        self.jobs_changed.emit()
        self._schedule()

    def cancel(self, job_id: str) -> None:
        job = self._jobs.get(job_id)
        if job and job.status not in HISTORY:
            self._request_stop(job, "cancelled")

    def _request_stop(self, job: Job, status: str) -> None:
        self._stop_job(job, status)
        self.store.save(job)
        self.jobs_changed.emit()
        self._schedule()

    def _stop_job(self, job: Job, status: str) -> None:
        if job.id in self._running:
            self._stopping[job.id] = status
            self._running[job.id].set()
        elif status == "cancelled":
            job.finished_at = time()
            self._clean_staging(job)
        job.status = status
        job.error = ""

    def retry(self, job_id: str) -> None:
        job = self._jobs.get(job_id)
        if job and job.status in {"failed", "cancelled", "paused"}:
            if job_id in self._running:
                self.notice.emit("The worker is stopping. Try again in a moment.")
                return
            if self._has_duplicate(job):
                self.notice.emit("An equivalent download is already available or queued.")
                return
            self._requeue(job)
            self.store.save(job)
            self.jobs_changed.emit()
            self._schedule()

    resume = retry

    def _has_duplicate(self, job: Job) -> bool:
        key = self._job_key(job)
        return any(
            other.id != job.id and self._blocks_duplicate(other) and self._job_key(other) == key
            for other in self._jobs.values()
        )

    @staticmethod
    def _requeue(job: Job) -> None:
        job.status = "queued"
        job.attempts = 0
        job.finished_at = None
        job.error = ""

    def prioritize(self, job_id: str) -> None:
        job = self._jobs.get(job_id)
        if job and job.status == "queued":
            job.priority = max((other.priority for other in self._jobs.values()), default=0) + 1
            self.store.save(job)
            self.jobs_changed.emit()
            self._schedule()

    def clear_history(self) -> None:
        finished = [job for job in self._jobs.values() if job.status in HISTORY and job.id not in self._running]
        self.store.forget([job.id for job in finished])
        for job in finished:
            self._clean_staging(job)
            del self._jobs[job.id]
        self.jobs_changed.emit()

    def update_settings(self, **settings: object) -> None:
        updates = {key: value for key, value in settings.items() if key in self.settings}
        if "destination" in updates:
            updates["destination"] = str(Path(str(updates["destination"])).expanduser().absolute())
        if "concurrency" in updates:
            updates["concurrency"] = min(8, max(1, int(str(updates["concurrency"]))))
        for key in ("rate_limit", "monthly_limit"):
            if key in updates:
                updates[key] = max(0, int(str(updates[key])))
        self.store.update_settings(updates)
        self.settings.update(updates)
        if not self.settings["clipboard_auto"]:
            self._clipboard_pending.clear()
            if self._clipboard_stop is not None:
                self._clipboard_stop.set()
        self.settings_changed.emit()
        self._schedule()

    def _monthly_usage(self) -> int:
        month = date.today().replace(day=1).isoformat()
        return sum(value for _, value in self.store.usage(month))

    def statistics(self) -> dict:
        today = date.today()
        month = today.replace(day=1).isoformat()
        days = self.store.usage(min(month, (today - timedelta(days=13)).isoformat()))
        path = Path(self.settings["destination"])
        while not path.exists() and path != path.parent:
            path = path.parent
        try:
            free = shutil.disk_usage(path).free
        except OSError:
            free = None
        return {
            "active": len(self._running),
            "queued": sum(job.status == "queued" for job in self._jobs.values()),
            "completed": sum(job.status == "completed" for job in self._jobs.values()),
            "session": self._session_bytes,
            "today": sum(value for day, value in days if day == today.isoformat()),
            "month": sum(value for day, value in days if day >= month),
            "disk_free": free,
            "usage_by_day": days,
        }

    def shutdown(self) -> None:
        if self._closing:
            return
        self._closing = True
        self._schedule_timer.stop()
        self.cancel_analysis()
        if self._clipboard_stop is not None:
            self._clipboard_stop.set()
        for job_id, event in self._running.items():
            self._stopping.setdefault(job_id, "queued")
            event.set()
        self._pool.shutdown(wait=True, cancel_futures=True)
        # Flush worker results already posted to the main thread before closing SQLite.
        QCoreApplication.sendPostedEvents(self, QEvent.Type.MetaCall)
        self.store.close()


def safe_name(value: str) -> str:
    name = "".join(
        character if ord(character) >= 32 and character not in '<>:"/\\|?*' else "_"
        for character in value
    ).strip(" .")[:100].rstrip(" .")
    reserved = {"CON", "PRN", "AUX", "NUL"}
    reserved.update(f"{prefix}{number}" for prefix in ("COM", "LPT") for number in "123456789¹²³")
    if name.split(".")[0].upper() in reserved:
        name = f"_{name}"
    return name or "Playlist"


def checked_staging(staging: Path, destination_root: str = "") -> Path:
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", staging.name) or staging.parent.name not in {".pickup", ".grabivy"}:
        raise OSError("Invalid download workspace.")
    target = staging.parent.parent
    chosen = Path(destination_root) if destination_root else target
    if target == chosen:
        destination = chosen.resolve()
        protected = []
    elif target.parent == chosen:
        destination = chosen.resolve() / target.name
        protected = [destination]
    else:
        raise OSError("The download destination is outside the selected folder.")
    root = destination / staging.parent.name
    job_folder = root / staging.name
    for folder in (*protected, root, job_folder):
        try:
            info = folder.lstat()
        except FileNotFoundError:
            continue
        if not stat.S_ISDIR(info.st_mode) or (
            getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise OSError("The download workspace must be a regular folder inside the destination.")
    return job_folder
