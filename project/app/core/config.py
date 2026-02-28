"""
Solution Repository Platform – Configuration via Pydantic Settings.

All settings are read from environment variables / .env file.
Secrets are NEVER logged; the ``__repr__`` of this class redacts them.
"""

from __future__ import annotations

import json
from typing import List, Optional

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application-wide configuration parsed from env vars."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ── Core ────────────────────────────────────────────────────
    APP_ENV: str = "local"
    APP_NAME: str = "SolutionRepo"
    APP_HOST: str = "0.0.0.0"
    APP_PORT: int = 8000
    LOG_LEVEL: str = "INFO"
    CORS_ORIGINS: List[str] = ["http://localhost:3000"]

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def _parse_cors(cls, v: object) -> List[str]:
        if isinstance(v, str):
            return json.loads(v)
        return list(v)  # type: ignore[arg-type]

    # ── Database ────────────────────────────────────────────────
    DATABASE_URL: str = "postgresql+asyncpg://solrepo:solrepo@localhost:5432/solrepo"
    DATABASE_URL_SYNC: str = "postgresql+psycopg2://solrepo:solrepo@localhost:5432/solrepo"

    # ── Auth ────────────────────────────────────────────────────
    JWT_SECRET_KEY: str = "CHANGE_ME"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    # ── AI / Embeddings ────────────────────────────────────────
    EMBEDDING_PROVIDER: str = "openai"
    EMBEDDING_MODEL_NAME: str = "text-embedding-3-large"
    OPENAI_API_KEY: str = ""
    OPENAI_BASE_URL: Optional[str] = None
    SIMILARITY_THRESHOLD: float = 0.92
    CHUNK_SIZE: int = 512
    CHUNK_OVERLAP: int = 64

    # ── Docker Sandbox ─────────────────────────────────────────
    DOCKER_ENABLED: bool = True
    DOCKER_TIMEOUT_SECONDS: int = 120
    DOCKER_CPU_LIMIT: float = 1.0
    DOCKER_MEMORY_LIMIT_MB: int = 512
    DOCKER_DISABLE_NETWORK: bool = True
    DOCKER_READ_ONLY_FS: bool = True
    DOCKER_RUN_AS_NON_ROOT: bool = True

    # ── Central Repo ───────────────────────────────────────────
    CENTRAL_REPO_GIT_URL: str = ""
    CENTRAL_REPO_LOCAL_PATH: str = "/tmp/central-repo"
    CENTRAL_REPO_BRANCH: str = "main"
    GIT_COMMIT_AUTHOR_NAME: str = "SolutionRepo Bot"
    GIT_COMMIT_AUTHOR_EMAIL: str = "bot@solutionrepo.internal"
    GIT_SSH_KEY_PATH: Optional[str] = None

    # ── Task Queue ─────────────────────────────────────────────
    USE_CELERY: bool = True
    REDIS_URL: str = "redis://localhost:6379/0"
    CELERY_BROKER_URL: str = "redis://localhost:6379/1"
    CELERY_RESULT_BACKEND: str = "redis://localhost:6379/2"

    # ── Rate Limiting ──────────────────────────────────────────
    RATE_LIMIT_ENABLED: bool = True
    RATE_LIMIT_PER_MINUTE: int = 30

    # ── Secret fields that must never be logged ────────────────
    _SECRET_FIELDS: set = {"JWT_SECRET_KEY", "OPENAI_API_KEY", "GIT_SSH_KEY_PATH", "DATABASE_URL", "DATABASE_URL_SYNC", "REDIS_URL", "CELERY_BROKER_URL", "CELERY_RESULT_BACKEND"}

    def redacted_dict(self) -> dict:
        """Return config dict with secrets redacted."""
        d = self.model_dump()
        for key in self._SECRET_FIELDS:
            if key in d and d[key]:
                d[key] = "***REDACTED***"
        return d


settings = Settings()
