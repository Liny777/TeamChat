"""Async database engine, session management, and cross-dialect helpers."""
from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from pathlib import Path

from sqlalchemy import event, select, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings


class Base(DeclarativeBase):
    pass


def _ensure_sqlite_dir(database_url: str) -> None:
    if database_url.startswith("sqlite") and ":memory:" not in database_url:
        raw_path = database_url.split("///", 1)[-1]
        if raw_path:
            Path(raw_path).parent.mkdir(parents=True, exist_ok=True)


def build_engine(database_url: str | None = None) -> AsyncEngine:
    url = database_url or get_settings().database_url
    _ensure_sqlite_dir(url)
    kwargs: dict = {"future": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
        if ":memory:" in url:
            kwargs["poolclass"] = StaticPool
    elif url.startswith("postgresql"):
        kwargs["pool_size"] = 20
        kwargs["max_overflow"] = 30
        kwargs["pool_pre_ping"] = True
    engine = create_async_engine(url, **kwargs)
    if url.startswith("sqlite"):
        @event.listens_for(engine.sync_engine, "connect")
        def _set_sqlite_pragma(dbapi_conn, _connection_record):  # type: ignore[no-untyped-def]
            cursor = dbapi_conn.cursor()
            if ":memory:" not in url:
                cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=5000")
            cursor.close()
    return engine


_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        _engine = build_engine()
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(
            bind=get_engine(),
            expire_on_commit=False,
            class_=AsyncSession,
        )
    return _session_factory


def configure_database(engine: AsyncEngine) -> None:
    """Override the global engine/session factory (used by tests)."""
    global _engine, _session_factory
    _engine = engine
    _session_factory = async_sessionmaker(
        bind=engine,
        expire_on_commit=False,
        class_=AsyncSession,
    )


async def get_db() -> AsyncIterator[AsyncSession]:
    factory = get_session_factory()
    async with factory() as session:
        yield session


@asynccontextmanager
async def session_scope() -> AsyncIterator[AsyncSession]:
    factory = get_session_factory()
    async with factory() as session:
        yield session


def is_postgres(session: AsyncSession) -> bool:
    bind = session.get_bind()
    return bind.dialect.name == "postgresql"


async def lock_users_in_order(session: AsyncSession, user_ids: Sequence[str]) -> list:
    """Lock candidate user rows in deterministic ID order to prevent load-split races.

    On PostgreSQL this issues ``SELECT ... FOR UPDATE ORDER BY id`` so concurrent
    ticket dispatches serialize on the candidate set before counting active load.
    On SQLite (single-writer dev/test mode) it orders deterministically; callers
    also benefit from SQLite's write lock during the enclosing transaction.
    """
    from app.models import User

    unique_ids = sorted({uid for uid in user_ids if uid})
    if not unique_ids:
        return []
    stmt = select(User).where(User.id.in_(unique_ids)).order_by(User.id)
    if is_postgres(session):
        stmt = stmt.with_for_update()
    res = await session.execute(stmt)
    return list(res.scalars().all())


def ensure_postgres_extensions_and_sequences_sync(conn) -> None:  # type: ignore[no-untyped-def]
    """Create pgvector extension and atomic ID sequences on PostgreSQL."""
    if conn.dialect.name != "postgresql":
        return
    conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    conn.execute(text("CREATE SEQUENCE IF NOT EXISTS team_work_ticket_id_seq START WITH 1027"))
    conn.execute(text("CREATE SEQUENCE IF NOT EXISTS team_work_doc_id_seq START WITH 121"))


async def sync_postgres_sequences(session: AsyncSession) -> None:
    """Align PG sequences with max existing seeded IDs so concurrent creates never collide."""
    if not is_postgres(session):
        return
    await session.execute(
        text(
            "SELECT setval('team_work_ticket_id_seq', "
            "GREATEST(1026, COALESCE((SELECT MAX(CAST(SUBSTRING(id FROM 2) AS INTEGER)) "
            "FROM team_work_tickets WHERE id ~ '^Q[0-9]+$'), 1026)))"
        )
    )
    await session.execute(
        text(
            "SELECT setval('team_work_doc_id_seq', "
            "GREATEST(120, COALESCE((SELECT MAX(CAST(SUBSTRING(id FROM 2) AS INTEGER)) "
            "FROM team_work_knowledge_docs WHERE id ~ '^D[0-9]+$'), 120)))"
        )
    )
    await session.commit()
