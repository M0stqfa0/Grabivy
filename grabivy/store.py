"""SQLite storage owned by the application thread."""

import json
import sqlite3
from dataclasses import asdict
from datetime import date
from pathlib import Path

from .models import FormatChoice, Job, MediaItem


class Store:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(path)
        self.connection.execute("PRAGMA journal_mode = WAL")
        self.connection.executescript("""
            CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, data TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS torrent_sources (
                job_id TEXT PRIMARY KEY,
                metadata TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS usage (day TEXT PRIMARY KEY, bytes INTEGER NOT NULL);
        """)
        self._torrent_sources = {row[0] for row in self.connection.execute("SELECT job_id FROM torrent_sources")}

    def jobs(self) -> list[Job]:
        jobs = []
        for data, metadata in self.connection.execute("""
            SELECT jobs.data, torrent_sources.metadata FROM jobs
            LEFT JOIN torrent_sources ON jobs.id = torrent_sources.job_id ORDER BY jobs.rowid
        """):
            values = json.loads(data)
            item = values.pop("item")
            item["formats"] = tuple(FormatChoice(**choice) for choice in item["formats"])
            if metadata:
                item["torrent_metadata"] = metadata
            choice = FormatChoice(**values.pop("choice"))
            jobs.append(Job(**values, item=MediaItem(**item), choice=choice))
        return jobs

    def save(self, *jobs: Job, transferred: int = 0) -> None:
        sources = [
            (job.id, job.item.torrent_metadata) for job in jobs
            if job.item.torrent_metadata and job.id not in self._torrent_sources
        ]
        with self.connection:
            self.connection.executemany("INSERT OR IGNORE INTO torrent_sources VALUES (?, ?)", sources)
            self.connection.executemany(
                """INSERT INTO jobs (id, data) VALUES (?, ?)
                ON CONFLICT(id) DO UPDATE SET data = excluded.data""",
                ((job.id, self._job_data(job)) for job in jobs),
            )
            if transferred:
                self.connection.execute(
                    """INSERT INTO usage (day, bytes) VALUES (?, ?)
                    ON CONFLICT(day) DO UPDATE SET bytes = bytes + excluded.bytes""",
                    (date.today().isoformat(), transferred),
                )
        self._torrent_sources.update(job_id for job_id, _ in sources)

    @staticmethod
    def _job_data(job: Job) -> str:
        values = asdict(job)
        del values["item"]["torrent_metadata"]
        return json.dumps(values, ensure_ascii=False)

    def forget(self, ids: list[str]) -> None:
        with self.connection:
            self.connection.executemany("DELETE FROM jobs WHERE id = ?", ((i,) for i in ids))
            self.connection.executemany("DELETE FROM torrent_sources WHERE job_id = ?", ((i,) for i in ids))
        self._torrent_sources.difference_update(ids)

    def settings(self) -> dict:
        return {
            key: json.loads(value)
            for key, value in self.connection.execute("SELECT key, value FROM settings")
        }

    def update_settings(self, settings: dict) -> None:
        with self.connection:
            self.connection.executemany(
                """INSERT INTO settings (key, value) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value""",
                ((key, json.dumps(value)) for key, value in settings.items()),
            )

    def usage(self, since: str) -> list[tuple[str, int]]:
        return list(
            self.connection.execute(
                "SELECT day, bytes FROM usage WHERE day >= ? ORDER BY day", (since,)
            )
        )

    def close(self) -> None:
        self.connection.close()
