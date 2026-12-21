"""TeamChat FastAPI application entrypoint.

注意：运行时已完全移除自动建表 / 删表 / 建扩展（DDL）逻辑。
内网与生产部署前请由 DBA 执行 ``sql/schema_postgresql.sql``（或 Alembic ``upgrade head``）。
"""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import delete, select, text

from app.core.config import get_settings
from app.core.database import (
    get_engine,
    session_scope,
    sync_postgres_sequences,
)
from app.core.storage import check_storage_health, clear_all_blobs
from app.models import (
    AIGeneration,
    Attachment,
    KnowledgeDoc,
    Notification,
    OutboxEvent,
    PointLedger,
    ResponsibilityGroup,
    ResponsibilityModule,
    SystemSetting,
    Ticket,
    TicketAssignmentLog,
    TicketHelper,
    TicketMessage,
    TicketTransfer,
    User,
)
from app.modules.ai import service as ai_service
from app.modules.attachments.router import router as attachments_router
from app.modules.auth.router import router as auth_router
from app.modules.documents.router import router as documents_router
from app.modules.domains.router import router as domains_router
from app.modules.notifications.router import router as notifications_router
from app.modules.points.router import router as points_router
from app.modules.tickets.router import router as tickets_router
from app.seed import seed_database

# 按外键逆序清空业务表（纯 DML，不触发 DROP / CREATE DDL）
_RESET_DELETE_ORDER = (
    Notification,
    OutboxEvent,
    PointLedger,
    KnowledgeDoc,
    TicketAssignmentLog,
    TicketTransfer,
    Attachment,
    TicketMessage,
    AIGeneration,
    TicketHelper,
    Ticket,
    SystemSetting,
    ResponsibilityModule,
    ResponsibilityGroup,
    User,
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    if settings.auto_seed:
        async with session_scope() as db:
            await seed_database(db)
            await sync_postgres_sequences(db)
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        description="TeamChat 责任田问答平台后端（v2 评审闭环版）",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/api/health", tags=["system"])
    async def health() -> dict:
        engine = get_engine()
        dialect = engine.dialect.name
        pgvector_version: str | None = None
        if dialect == "postgresql":
            try:
                async with engine.connect() as conn:
                    res = await conn.execute(
                        text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
                    )
                    row = res.first()
                    pgvector_version = row[0] if row else None
            except Exception:
                pgvector_version = None

        redis_info: dict = {"configured": bool(settings.redis_url), "connected": False}
        if settings.redis_url:
            try:
                import redis.asyncio as aioredis

                r = aioredis.from_url(settings.redis_url, socket_connect_timeout=2)
                try:
                    redis_info["connected"] = bool(await r.ping())
                finally:
                    await r.aclose()
            except Exception as exc:
                redis_info["error"] = str(exc)

        return {
            "status": "ok",
            "env": settings.env,
            "database_dialect": dialect,
            "pgvector": pgvector_version,
            "redis": redis_info,
            "storage": check_storage_health(),
            "ai_circuit": ai_service.circuit_breaker.status(),
            "sandbox": ai_service.query_sandbox_stub(),
        }

    @app.post("/api/demo/reset", tags=["system"])
    async def demo_reset() -> dict:
        if not settings.allow_demo_auth or settings.env == "production":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="仅非生产演示环境允许重置数据",
            )
        async with session_scope() as db:
            att_keys = list(
                (await db.execute(select(Attachment.storage_key))).scalars().all()
            )
            for model in _RESET_DELETE_ORDER:
                await db.execute(delete(model))
            await db.commit()
        clear_all_blobs(only_keys=att_keys)
        ai_service.circuit_breaker.reset()
        async with session_scope() as db:
            await seed_database(db)
            await sync_postgres_sequences(db)
        return {"status": "ok", "message": "演示数据已重置"}

    app.include_router(auth_router)
    app.include_router(domains_router)
    app.include_router(tickets_router)
    app.include_router(attachments_router)
    app.include_router(documents_router)
    app.include_router(points_router)
    app.include_router(notifications_router)
    return app


app = create_app()
