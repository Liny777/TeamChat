"""Domains & Admin settings API router."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import get_current_user, require_admin
from app.models import User
from app.modules.domains import service

router = APIRouter(prefix="/api", tags=["domains"])


class CreateDomainRequest(BaseModel):
    group_id: str | None = None
    group_title: str | None = None
    topics: list[str] | None = None
    title: str = Field(..., min_length=1, max_length=128)
    owner_id: str
    backup_id: str
    description: str = ""
    count: int | None = Field(default=None, ge=0, le=999)
    layer: int | None = Field(default=None, ge=0, le=2)


class UpdateModuleRequest(BaseModel):
    title: str | None = None
    owner_id: str | None = None
    backup_id: str | None = None
    description: str | None = None
    count: int | None = Field(default=None, ge=0, le=999)
    repo_mapping: list[str] | None = None


class UpdateSettingsRequest(BaseModel):
    duty_user_id: str | None = None
    escalation_owner_id: str | None = None
    escalation_backup_id: str | None = None
    overload_threshold: int | None = Field(default=None, ge=1, le=50)
    escalate_minutes: int | None = Field(default=None, ge=1, le=1440)
    ai_degrade_mode: str | None = None


@router.get("/domains/tree")
async def domains_tree(
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await service.get_domains_tree(db)


@router.post("/admin/domains")
async def admin_create_domain(
    payload: CreateDomainRequest,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await service.create_domain_module(
        db,
        group_id=payload.group_id,
        group_title=payload.group_title,
        topics=payload.topics,
        module_title=payload.title,
        owner_ref=payload.owner_id,
        backup_ref=payload.backup_id,
        description=payload.description,
        count=payload.count,
        layer=payload.layer,
    )


@router.patch("/admin/modules/{module_id}")
async def admin_update_module(
    module_id: str,
    payload: UpdateModuleRequest,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await service.update_module(
        db,
        module_id,
        title=payload.title,
        owner_ref=payload.owner_id,
        backup_ref=payload.backup_id,
        description=payload.description,
        count=payload.count,
        repo_mapping=payload.repo_mapping,
    )


@router.patch("/admin/settings")
async def admin_update_settings(
    payload: UpdateSettingsRequest,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await service.update_system_settings(
        db,
        duty_user_ref=payload.duty_user_id,
        escalation_owner_ref=payload.escalation_owner_id,
        escalation_backup_ref=payload.escalation_backup_id,
        overload_threshold=payload.overload_threshold,
        escalate_minutes=payload.escalate_minutes,
        ai_degrade_mode=payload.ai_degrade_mode,
    )
