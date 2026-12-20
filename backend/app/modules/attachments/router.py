"""Confidential screenshot staging & authorized download endpoints (Policy ①)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import can_view_ticket_attachment, get_current_user
from app.core.storage import read_blob, save_validated_image
from app.models import Attachment, User

router = APIRouter(prefix="/api/attachments", tags=["attachments"])


@router.post("/stage", status_code=status.HTTP_201_CREATED)
async def stage_attachment(
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    settings = get_settings()
    raw = await file.read()
    stored = save_validated_image(raw, declared_content_type=file.content_type)
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=settings.attachment_stage_ttl_minutes)
    att = Attachment(
        ticket_id=None,
        message_id=None,
        uploader_id=user.id,
        storage_key=stored.storage_key,
        filename=(file.filename or "screenshot").strip()[:200],
        content_type=stored.content_type,
        size_bytes=stored.size_bytes,
        sha256=stored.sha256,
        expires_at=expires_at,
    )
    db.add(att)
    await db.commit()
    return {
        "id": att.id,
        "filename": att.filename,
        "content_type": att.content_type,
        "size_bytes": att.size_bytes,
        "expires_at": expires_at.isoformat(),
        "url": f"/api/attachments/{att.id}",
        "warning": "原始截图仅供授权人员排查使用，严禁进入草稿、公开问答或 AI 检索。",
    }


@router.get("/{attachment_id}")
async def get_attachment(
    attachment_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    att = await db.get(Attachment, attachment_id)
    if att is None:
        raise HTTPException(status_code=404, detail="附件不存在")
    allowed = await can_view_ticket_attachment(db, user, att)
    if not allowed:
        raise HTTPException(status_code=403, detail="无权查看该原始截图")
    data = read_blob(att.storage_key)
    return Response(
        content=data,
        media_type=att.content_type,
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
