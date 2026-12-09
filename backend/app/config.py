"""Application configuration loaded from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    """Runtime settings for the HonorCoach service."""

    provider: str
    openai_api_key: str
    openai_base_url: str
    perception_model: str
    decision_model: str
    database_path: Path
    upload_dir: Path
    frame_dir: Path
    max_upload_bytes: int

    @classmethod
    def from_environment(cls, root_dir: Path | None = None) -> Settings:
        """Build settings from environment variables and project defaults."""
        root = root_dir or Path(__file__).resolve().parents[2]
        load_dotenv(Path(__file__).resolve().parents[1] / ".env")
        return cls(
            provider=os.getenv("HC_PROVIDER", "mock").strip().lower(),
            openai_api_key=os.getenv("OPENAI_API_KEY", "").strip(),
            openai_base_url=os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/"),
            perception_model=os.getenv("HC_PERCEPTION_MODEL", "").strip(),
            decision_model=os.getenv("HC_DECISION_MODEL", "").strip(),
            database_path=Path(
                os.getenv("HC_DATABASE_PATH", str(root / "data" / "honorcoach.sqlite3"))
            ),
            upload_dir=Path(os.getenv("HC_UPLOAD_DIR", str(root / "data" / "uploads"))),
            frame_dir=Path(os.getenv("HC_FRAME_DIR", str(root / "data" / "frames"))),
            max_upload_bytes=int(os.getenv("HC_MAX_UPLOAD_BYTES", str(500 * 1024 * 1024))),
        )

    def ensure_directories(self) -> None:
        """Create runtime directories required by the application."""
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self.upload_dir.mkdir(parents=True, exist_ok=True)
        self.frame_dir.mkdir(parents=True, exist_ok=True)
