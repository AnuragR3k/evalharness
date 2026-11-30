"""Configuration: environment variables (EH_ prefix) with sensible local defaults."""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="EH_", env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # Server
    host: str = "127.0.0.1"
    port: int = 8000
    api_token: str = Field(default="dev-token", min_length=1)

    # Storage — SQLite now, Postgres is a URL change away
    database_url: str = "sqlite+aiosqlite:///./evalharness.db"

    # Defaults for new runs
    judge_model: str = "mock"
    default_repetitions: int = 3
    default_concurrency: int = 4
    default_timeout_ms: int = 15000
    default_pass_threshold: float = 80.0

    # Judge provider credentials (optional for the mock judge)
    openai_api_key: str | None = None
    anthropic_api_key: str | None = None

    # Compliance data files (resolved relative to the project root)
    pii_patterns_path: str = "config/pii_patterns.json"
    claims_lexicon_path: str = "config/claims_lexicon.json"
    cost_table_path: str = "config/cost_table.json"

    log_level: str = "INFO"


@lru_cache
def get_settings() -> Settings:
    return Settings()
