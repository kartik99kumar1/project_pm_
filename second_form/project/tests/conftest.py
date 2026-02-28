"""
Shared test fixtures.

We use SQLite in-memory for unit tests (quick, CI-friendly).
For integration tests requiring PostgreSQL features (pgvector, FTS),
use a test PostgreSQL container via docker-compose.test.yml.
"""
from __future__ import annotations

import asyncio
import os
import uuid
from datetime import datetime, timezone
from typing import AsyncGenerator, Generator

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import StaticPool, create_engine
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import sessionmaker

# Force test settings before app imports
os.environ["APP_ENV"] = "test"
os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///:memory:"
os.environ["DATABASE_URL_SYNC"] = "sqlite:///:memory:"
os.environ["JWT_SECRET_KEY"] = "test-secret-key-for-testing-only-64chars-padding-0000000000000000"
os.environ["USE_CELERY"] = "false"
os.environ["DOCKER_ENABLED"] = "false"
os.environ["REDIS_URL"] = "redis://localhost:6379/15"
os.environ["RATE_LIMIT_ENABLED"] = "false"
os.environ["EMBEDDING_PROVIDER"] = "local"

from app.core.config import settings
from app.core.database import get_db
from app.core.security import create_access_token, hash_password
from app.main import app
from app.models.base import Base


# ── Async engine for tests (SQLite) ─────────────────────────────────
_test_engine = create_async_engine(
    "sqlite+aiosqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_test_session_factory = async_sessionmaker(bind=_test_engine, class_=AsyncSession, expire_on_commit=False)


@pytest_asyncio.fixture(scope="function")
async def db_session() -> AsyncGenerator[AsyncSession, None]:
    """Create tables and yield a test DB session."""
    async with _test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with _test_session_factory() as session:
        yield session
    async with _test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


@pytest.fixture(scope="function")
def client(db_session: AsyncSession) -> Generator[TestClient, None, None]:
    """FastAPI TestClient with overridden DB dependency."""

    async def _override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
def user_token() -> str:
    """Generate a USER access token."""
    return create_access_token(str(uuid.uuid4()), "USER")


@pytest.fixture
def admin_token() -> str:
    """Generate an ADMIN access token."""
    return create_access_token(str(uuid.uuid4()), "ADMIN")


@pytest.fixture
def expert_token() -> str:
    """Generate an EXPERT access token."""
    return create_access_token(str(uuid.uuid4()), "EXPERT")
