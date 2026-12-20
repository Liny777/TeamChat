"""TeamChat FastAPI application entrypoint."""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import get_settings
from app.core.database import Base, get_engine, session_scope
from app.modules.ai import service as ai_service
from app.modules.attachments.router import router as attachments_router
from app.modules.auth.router import router as auth_router
from app.modules.documents.router import router as documents_router
from app.modules.domains.router import router as domains_router
from app.modules.notifications.router import router as notifications_router
from app.modules.points.router import router as points_router
from app.modules.tickets.router import router as tickets_router
from app.seed import seed_database


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    engine = get_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    if settings.auto_seed:
        async with session_scope() as db:
            await seed_database(db)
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
        return {
            "status": "ok",
            "env": settings.env,
            "ai_circuit": ai_service.circuit_breaker.status(),
            "sandbox": ai_service.query_sandbox_stub(),
        }

    @app.post("/api/demo/reset", tags=["system"])
    async def demo_reset() -> dict:
        if not settings.allow_demo_auth:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="仅演示/开发环境允许重置数据",
            )
        engine = get_engine()
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)
        storage_root = settings.storage_dir.resolve()
        if storage_root.exists():
            for child in storage_root.iterdir():
                if child.is_file():
                    child.unlink(missing_ok=True)
        ai_service.circuit_breaker.reset()
        async with session_scope() as db:
            await seed_database(db)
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
