"""Application configuration loaded from environment variables."""

from __future__ import annotations

from pathlib import Path
from typing import List

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Central configuration — values are read from .env automatically."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ── API Keys ────────────────────────────────────────────
    gemini_api_key: str = ""
    openai_api_key: str = ""
    groq_api_key: str = ""
    github_token: str = ""

    # ── LLM ─────────────────────────────────────────────────
    llm_provider: str = "gemini"          # gemini | openai | groq
    llm_model: str = "gemini-2.5-flash"
    llm_temperature: float = 0.1
    llm_max_tokens: int = 8192

    # ── Database ────────────────────────────────────────────
    database_url: str = "sqlite+aiosqlite:///./data/codecrak.db"

    # ── Server ──────────────────────────────────────────────
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    cors_origins: List[str] = [
        "http://localhost:8000",
        "http://127.0.0.1:8000",
    ]

    # ── Paths ───────────────────────────────────────────────
    data_dir: str = "./data"

    def ensure_dirs(self) -> None:
        """Create required directories if they don't exist."""
        Path(self.data_dir).mkdir(parents=True, exist_ok=True)


# Singleton — import this everywhere
settings = Settings()
