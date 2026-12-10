"""Runtime configuration for ProcessQuill."""

from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables or defaults."""

    model_config = SettingsConfigDict(
        env_prefix="PROCESSQUILL_",
        env_file=".env",
        extra="ignore",
    )

    env: str = "local"
    host: str = "127.0.0.1"
    port: int = 8000
    db_path: Path = Path("data/runtime/processquill.db")
    api_key: str = "dev-local-processquill-key-change-me"
    require_api_key: bool = False
    max_events_per_upload: int = 50_000
    simulate_only: bool = True
    n8n_api_url: str = "http://localhost:5678/api/v1"


def get_settings() -> Settings:
    """Return current ProcessQuill settings."""
    return Settings()
