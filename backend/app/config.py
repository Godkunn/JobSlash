"""Application configuration backed by Pydantic v2 BaseSettings."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import ValidationInfo, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_BACKEND_DIR = Path(__file__).resolve().parents[1]
_REPO_ROOT = _BACKEND_DIR.parent
_ENV_FILES = (_REPO_ROOT / ".env", _BACKEND_DIR / ".env")


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables and optional .env files."""

    model_config = SettingsConfigDict(
        env_file=_ENV_FILES,
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Database
    DATABASE_URL: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/jobslash"

    # Offline / CI mock mode
    MOCK_MODE: bool = False

    # LLM provider (OpenAI-compatible SDK; defaults target Gemini)
    LLM_API_KEY: str = ""
    LLM_BASE_URL: str = "https://generativelanguage.googleapis.com/v1beta/openai/"
    LLM_MODEL: str = "gemini-2.5-flash"

    # Embedding provider (blank values fall back to LLM_API_KEY / LLM_BASE_URL)
    EMBEDDING_API_KEY: str = ""
    EMBEDDING_BASE_URL: str = ""
    EMBEDDING_MODEL: str = "gemini-embedding-001"
    EMBEDDING_DIMENSIONS: int = 768
    EMBEDDING_BATCH_SIZE: int = 24

    # Ingestion
    GREENHOUSE_SLUGS: str = "vercel,stripe,figma,discord"
    INGESTION_DEFAULT_LIMIT: int = 40

    # API & Evals
    CORS_ORIGINS: str = "*"
    EVAL_REPORT_PATH: str = "evals/latest_report.json"

    @field_validator(
        "DATABASE_URL",
        "MOCK_MODE",
        "LLM_BASE_URL",
        "LLM_MODEL",
        "EMBEDDING_MODEL",
        "EMBEDDING_DIMENSIONS",
        "EMBEDDING_BATCH_SIZE",
        "GREENHOUSE_SLUGS",
        "INGESTION_DEFAULT_LIMIT",
        "CORS_ORIGINS",
        "EVAL_REPORT_PATH",
        mode="before",
    )
    @classmethod
    def _empty_string_to_default(cls, value: Any, info: ValidationInfo) -> Any:
        if isinstance(value, str) and not value.strip():
            return cls.model_fields[info.field_name].default
        return value

    @property
    def effective_embedding_api_key(self) -> str:
        """Return EMBEDDING_API_KEY if set, otherwise fall back to LLM_API_KEY."""
        return self.EMBEDDING_API_KEY.strip() or self.LLM_API_KEY.strip()

    @property
    def effective_embedding_base_url(self) -> str:
        """Return EMBEDDING_BASE_URL if set, otherwise fall back to LLM_BASE_URL."""
        return self.EMBEDDING_BASE_URL.strip() or self.LLM_BASE_URL.strip()

    @property
    def greenhouse_slug_list(self) -> list[str]:
        """Parse comma-separated Greenhouse board slugs into normalized lowercase list."""
        return [s.strip().lower() for s in self.GREENHOUSE_SLUGS.split(",") if s.strip()]

    @property
    def cors_origin_list(self) -> list[str]:
        """Parse comma-separated CORS origins."""
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @property
    def eval_report_abs_path(self) -> Path:
        """Resolve EVAL_REPORT_PATH relative to backend/ when not absolute."""
        path = Path(self.EVAL_REPORT_PATH)
        return path if path.is_absolute() else _BACKEND_DIR / path


@lru_cache(maxsize=8)
def _build_settings(
    env_sig: tuple[tuple[str, str | None], ...],
    env_mtimes: tuple[int | None, ...],
) -> Settings:
    del env_sig, env_mtimes
    return Settings()


def get_settings() -> Settings:
    """Return cached Settings, automatically refreshing when env vars or .env mtimes change."""
    upper_env = {k.upper(): v for k, v in os.environ.items()}
    env_sig = tuple((field, upper_env.get(field.upper())) for field in Settings.model_fields)
    env_mtimes = tuple(p.stat().st_mtime_ns if p.exists() else None for p in _ENV_FILES)
    return _build_settings(env_sig, env_mtimes)


get_settings.cache_clear = _build_settings.cache_clear  # type: ignore[attr-defined]
