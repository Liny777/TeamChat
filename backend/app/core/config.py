"""TeamChat backend configuration."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parents[2]
LOCAL_DATA_DIR = BACKEND_ROOT / ".local_data"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="TEAMCHAT_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "TeamChat API"
    env: str = "dev"
    allow_demo_auth: bool = True
    trusted_auth_header: str | None = None
    trusted_auth_secret: str | None = None
    database_url: str = f"sqlite+aiosqlite:///{(LOCAL_DATA_DIR / 'teamchat.db').as_posix()}"
    redis_url: str | None = None
    storage_dir: Path = LOCAL_DATA_DIR / "uploads"
    s3_endpoint: str | None = None
    s3_access_key: str | None = None
    s3_secret_key: str | None = None
    s3_bucket: str = "teamchat-attachments"
    s3_key_prefix: str = "teamchat/"
    s3_region: str = "us-east-1"
    sandbox_uds_path: str = "/run/teamchat-sandbox/sandbox.sock"

    max_attachment_bytes: int = 8 * 1024 * 1024  # 8 MB
    max_attachments_per_message: int = 3
    attachment_stage_ttl_minutes: int = 60

    ai_circuit_failure_threshold: int = 3
    ai_circuit_open_seconds: int = 60

    auto_seed: bool = False


@lru_cache
def get_settings() -> Settings:
    return Settings()
