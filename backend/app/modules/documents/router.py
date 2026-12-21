"""Documents & history API router."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import get_current_user, require_staff
from app.models import User
from app.modules.documents import service

router = APIRouter(prefix="/api", tags=["documents"])


class CreateDocRequest(BaseModel):
    module_id: str
    title: str = Field(..., min_length=1, max_length=300)
    doc_type: str = "manual"
    wiki_url: str | None = None
    body: str = ""
    tags: list[str] = Field(default_factory=list)


class UpdateDocRequest(BaseModel):
    module_id: str | None = None
    title: str | None = None
    wiki_url: str | None = None
    body: str | None = None
    tags: list[str] | None = None


class PublishDocRequest(BaseModel):
    module_id: str | None = None
    expected_version: int | None = None


@router.get("/history")
async def get_history(
    module_id: str | None = Query(default=None),
    doc_type: str | None = Query(default=None),
    include_drafts: bool = Query(default=False),
    viewer: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    allow_drafts = include_drafts and not viewer.is_user_only
    return await service.list_history(
        db,
        viewer=viewer,
        module_id=module_id,
        doc_type=doc_type,
        include_drafts=allow_drafts,
    )


@router.post("/docs", status_code=status.HTTP_201_CREATED)
async def create_doc(
    payload: CreateDocRequest,
    user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await service.create_doc(
        db,
        author=user,
        module_id=payload.module_id,
        title=payload.title,
        doc_type=payload.doc_type,
        wiki_url=payload.wiki_url,
        body=payload.body,
        tags=payload.tags,
    )


@router.patch("/docs/{doc_id}")
async def update_doc(
    doc_id: str,
    payload: UpdateDocRequest,
    user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await service.update_doc(
        db,
        doc_id,
        actor=user,
        module_id=payload.module_id,
        title=payload.title,
        wiki_url=payload.wiki_url,
        body=payload.body,
        tags=payload.tags,
    )


@router.post("/docs/{doc_id}/publish")
async def publish_doc(
    doc_id: str,
    payload: PublishDocRequest | None = None,
    user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await service.publish_doc(
        db,
        doc_id,
        publisher=user,
        module_id=payload.module_id if payload else None,
        expected_version=payload.expected_version if payload else None,
    )
