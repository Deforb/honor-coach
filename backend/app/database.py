"""SQLite persistence for videos and analysis runs."""

from __future__ import annotations

import json
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from .models import AnalysisMode, AnalysisStatus


def utc_now() -> str:
    """Return the current UTC timestamp in ISO format."""
    return datetime.now(UTC).isoformat()


class Database:
    """Small SQLite repository kept behind explicit application methods."""

    def __init__(self, path: Path) -> None:
        """Initialize the database and create required tables."""
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        """Open a connection configured to return rows by column name."""
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        return connection

    @contextmanager
    def _session(self) -> Iterator[sqlite3.Connection]:
        """Open, commit or roll back, and always close one database connection."""
        connection = self._connect()
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _initialize(self) -> None:
        """Create the videos and analysis_runs tables if missing."""
        with self._session() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS videos (
                    id TEXT PRIMARY KEY,
                    filename TEXT NOT NULL,
                    stored_path TEXT NOT NULL,
                    sha256 TEXT NOT NULL UNIQUE,
                    duration_seconds REAL NOT NULL,
                    width INTEGER NOT NULL,
                    height INTEGER NOT NULL,
                    fps REAL NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS analysis_runs (
                    id TEXT PRIMARY KEY,
                    video_id TEXT NOT NULL REFERENCES videos(id),
                    target_seconds REAL NOT NULL,
                    player_hero TEXT NOT NULL,
                    player_lane TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    cache_key TEXT NOT NULL,
                    status TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    result_json TEXT,
                    error TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_analysis_cache_key
                    ON analysis_runs(cache_key, status);
                CREATE INDEX IF NOT EXISTS idx_analysis_created_at
                    ON analysis_runs(created_at DESC);
                """
            )

    def find_video_by_sha(self, sha256: str) -> sqlite3.Row | None:
        """Find a previously stored video by its content hash."""
        with self._session() as connection:
            return connection.execute("SELECT * FROM videos WHERE sha256 = ?", (sha256,)).fetchone()

    def insert_video(
        self,
        filename: str,
        stored_path: str,
        sha256: str,
        duration_seconds: float,
        width: int,
        height: int,
        fps: float,
    ) -> str:
        """Insert a video record and return its stable identifier."""
        video_id = uuid.uuid4().hex
        with self._session() as connection:
            connection.execute(
                """
                INSERT INTO videos (
                    id, filename, stored_path, sha256, duration_seconds,
                    width, height, fps, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    video_id,
                    filename,
                    stored_path,
                    sha256,
                    duration_seconds,
                    width,
                    height,
                    fps,
                    utc_now(),
                ),
            )
        return video_id

    def get_video(self, video_id: str) -> sqlite3.Row | None:
        """Return one video row by identifier."""
        with self._session() as connection:
            return connection.execute("SELECT * FROM videos WHERE id = ?", (video_id,)).fetchone()

    def create_analysis(
        self,
        video_id: str,
        target_seconds: float,
        player_hero: str,
        player_lane: str,
        mode: AnalysisMode,
        cache_key: str,
    ) -> str:
        """Create a queued analysis run."""
        analysis_id = uuid.uuid4().hex
        with self._session() as connection:
            connection.execute(
                """
                INSERT INTO analysis_runs (
                    id, video_id, target_seconds, player_hero, player_lane,
                    mode, cache_key, status, stage, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    analysis_id,
                    video_id,
                    target_seconds,
                    player_hero,
                    player_lane,
                    mode.value,
                    cache_key,
                    AnalysisStatus.QUEUED.value,
                    "等待开始",
                    utc_now(),
                ),
            )
        return analysis_id

    def find_completed_cache(self, cache_key: str) -> sqlite3.Row | None:
        """Return the newest completed run for a cache key."""
        with self._session() as connection:
            return connection.execute(
                """
                SELECT * FROM analysis_runs
                WHERE cache_key = ? AND status = ?
                ORDER BY created_at DESC LIMIT 1
                """,
                (cache_key, AnalysisStatus.COMPLETED.value),
            ).fetchone()

    def update_analysis_status(
        self,
        analysis_id: str,
        status: AnalysisStatus,
        stage: str,
        error: str | None = None,
    ) -> None:
        """Update lifecycle state and optional error text."""
        with self._session() as connection:
            connection.execute(
                """
                UPDATE analysis_runs SET status = ?, stage = ?, error = ?
                WHERE id = ?
                """,
                (status.value, stage, error, analysis_id),
            )

    def complete_analysis(self, analysis_id: str, result: dict) -> None:
        """Persist a validated analysis result."""
        with self._session() as connection:
            connection.execute(
                """
                UPDATE analysis_runs
                SET status = ?, stage = ?, result_json = ?, error = NULL
                WHERE id = ?
                """,
                (
                    AnalysisStatus.COMPLETED.value,
                    "分析完成",
                    json.dumps(result, ensure_ascii=False),
                    analysis_id,
                ),
            )

    def get_analysis(self, analysis_id: str) -> sqlite3.Row | None:
        """Return one analysis row by identifier."""
        with self._session() as connection:
            return connection.execute(
                "SELECT * FROM analysis_runs WHERE id = ?", (analysis_id,)
            ).fetchone()

    def list_analysis(self, limit: int = 30) -> list[sqlite3.Row]:
        """Return recent analysis history with the source video name."""
        with self._session() as connection:
            return connection.execute(
                """
                SELECT analysis_runs.*, videos.filename
                FROM analysis_runs
                JOIN videos ON videos.id = analysis_runs.video_id
                ORDER BY analysis_runs.created_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
