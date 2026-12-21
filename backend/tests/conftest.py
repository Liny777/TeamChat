"""Shared pytest fixtures using an isolated SQLite database and temp upload dir."""
from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import config as config_mod
from app.core import database as db_mod
from app.core.database import Base, build_engine, configure_database
from app.main import create_app
from app.modules.ai import service as ai_service
from app.seed import seed_database


@pytest_asyncio.fixture
async def test_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "test_teamchat.db"
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setenv("TEAMCHAT_DATABASE_URL", f"sqlite+aiosqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("TEAMCHAT_STORAGE_DIR", str(upload_dir))
    # Review #01: explicitly disable external S3/MinIO & Redis during tests!
    monkeypatch.setenv("TEAMCHAT_S3_ENDPOINT", "")
    monkeypatch.setenv("TEAMCHAT_S3_ACCESS_KEY", "")
    monkeypatch.setenv("TEAMCHAT_S3_SECRET_KEY", "")
    monkeypatch.setenv("TEAMCHAT_REDIS_URL", "")
    monkeypatch.setenv("TEAMCHAT_ENV", "test")
    monkeypatch.setenv("TEAMCHAT_AUTO_SEED", "false")
    monkeypatch.setenv("TEAMCHAT_ALLOW_DEMO_AUTH", "true")
    config_mod.get_settings.cache_clear()
    ai_service.circuit_breaker.reset()

    engine = build_engine(f"sqlite+aiosqlite:///{db_file.as_posix()}")
    configure_database(engine)

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = db_mod.get_session_factory()
    async with factory() as session:
        await seed_database(session)

    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield {
            "client": client,
            "session_factory": factory,
            "upload_dir": upload_dir,
            "engine": engine,
        }

    ai_service.circuit_breaker.reset()
    await engine.dispose()
    config_mod.get_settings.cache_clear()


@pytest_asyncio.fixture
async def client(test_env) -> AsyncClient:
    return test_env["client"]


@pytest_asyncio.fixture
async def db_session(test_env) -> AsyncSession:
    factory = test_env["session_factory"]
    async with factory() as session:
        yield session
