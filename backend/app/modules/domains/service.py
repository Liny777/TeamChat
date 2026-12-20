"""Responsibility domains & non-retroactive system settings service."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    ResponsibilityGroup,
    ResponsibilityModule,
    SystemSetting,
    User,
)

GROUP_COLORS = [
    "#2867fc",
    "#7953e7",
    "#009d9b",
    "#4861e8",
    "#ed8b23",
    "#018cc4",
    "#9451de",
    "#168b70",
    "#e16273",
]


async def get_settings_row(db: AsyncSession) -> SystemSetting:
    row = await db.get(SystemSetting, 1)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="系统配置尚未初始化",
        )
    return row


async def resolve_user_ref(db: AsyncSession, ref: str) -> User:
    cleaned = ref.strip()
    user = (
        await db.execute(select(User).where((User.id == cleaned) | (User.name == cleaned)))
    ).scalar_one_or_none()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"未找到用户：{cleaned}",
        )
    if user.is_user_only:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"不能将普通项目用户 {user.name} 设为负责人或值班人",
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"用户 {user.name} 已停用",
        )
    return user


async def get_domains_tree(db: AsyncSession) -> dict:
    groups = (
        await db.execute(
            select(ResponsibilityGroup).order_by(ResponsibilityGroup.sort_index, ResponsibilityGroup.id)
        )
    ).scalars().all()
    modules = (
        await db.execute(select(ResponsibilityModule).order_by(ResponsibilityModule.id))
    ).scalars().all()
    users = {u.id: u for u in (await db.execute(select(User))).scalars().all()}
    settings = await get_settings_row(db)

    mods_by_group: dict[str, list[dict]] = {}
    for m in modules:
        owner = users.get(m.owner_id)
        backup = users.get(m.backup_id)
        mods_by_group.setdefault(m.group_id, []).append(
            {
                "id": m.id,
                "group_id": m.group_id,
                "title": m.title,
                "count": m.count_label,
                "owner_id": m.owner_id,
                "owner_name": owner.name if owner else m.owner_id,
                "backup_id": m.backup_id,
                "backup_name": backup.name if backup else m.backup_id,
                "description": m.description,
                "repo_mapping": json.loads(m.repo_mapping_json or "[]"),
            }
        )

    return {
        "groups": [
            {
                "id": g.id,
                "title": g.title,
                "topics": json.loads(g.topics_json or "[]"),
                "color": g.color,
                "index": g.sort_index,
                "layer": g.layer,
                "modules": mods_by_group.get(g.id, []),
            }
            for g in groups
        ],
        "settings": {
            "duty_user_id": settings.duty_user_id,
            "duty_user_name": users[settings.duty_user_id].name
            if settings.duty_user_id in users
            else settings.duty_user_id,
            "escalation_owner_id": settings.escalation_owner_id,
            "escalation_owner_name": users[settings.escalation_owner_id].name
            if settings.escalation_owner_id in users
            else settings.escalation_owner_id,
            "escalation_backup_id": settings.escalation_backup_id,
            "escalation_backup_name": users[settings.escalation_backup_id].name
            if settings.escalation_backup_id in users
            else settings.escalation_backup_id,
            "overload_threshold": settings.overload_threshold,
            "escalate_minutes": settings.escalate_minutes,
            "ai_degrade_mode": settings.ai_degrade_mode,
        },
    }


def _next_group_id(existing_ids: list[str]) -> str:
    nums = [int(m.group(1)) for gid in existing_ids if (m := re.fullmatch(r"R(\d+)", gid))]
    return f"R{(max(nums) if nums else 0) + 1}"


def _next_module_id(group_id: str, existing_ids: list[str]) -> str:
    pat = re.compile(rf"^{re.escape(group_id)}\.(\d+)$")
    nums = [int(m.group(1)) for mid in existing_ids if (m := pat.match(mid))]
    return f"{group_id}.{(max(nums) if nums else 0) + 1}"


async def create_domain_module(
    db: AsyncSession,
    *,
    group_id: str | None,
    group_title: str | None,
    topics: list[str] | None,
    module_title: str,
    owner_ref: str,
    backup_ref: str,
    description: str = "",
    count: int | None = None,
    layer: int | None = None,
) -> dict:
    owner = await resolve_user_ref(db, owner_ref)
    backup = await resolve_user_ref(db, backup_ref)
    if owner.id == backup.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="主责人与备份负责人不能为同一人",
        )
    cleaned_title = module_title.strip()
    if not cleaned_title:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="模块名称不能为空",
        )

    all_groups = (await db.execute(select(ResponsibilityGroup))).scalars().all()
    if group_id:
        target_group = next((g for g in all_groups if g.id == group_id), None)
        if target_group is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"责任域不存在：{group_id}",
            )
    else:
        g_title = (group_title or "").strip()
        if not g_title:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="新建责任域时必须提供 group_title",
            )
        gid = _next_group_id([g.id for g in all_groups])
        sort_idx = len(all_groups)
        target_group = ResponsibilityGroup(
            id=gid,
            title=g_title,
            topics_json=json.dumps(topics or [], ensure_ascii=False),
            color=GROUP_COLORS[sort_idx % len(GROUP_COLORS)],
            sort_index=sort_idx,
            layer=layer if layer is not None else sort_idx // 3,
        )
        db.add(target_group)
        await db.flush()

    mod_ids = [
        m.id
        for m in (
            await db.execute(
                select(ResponsibilityModule).where(
                    ResponsibilityModule.group_id == target_group.id
                )
            )
        ).scalars().all()
    ]
    mod_id = _next_module_id(target_group.id, mod_ids)
    mod = ResponsibilityModule(
        id=mod_id,
        group_id=target_group.id,
        title=cleaned_title,
        title_key=cleaned_title.lower(),
        count_label=count if count is not None else 0,
        owner_id=owner.id,
        backup_id=backup.id,
        description=description.strip(),
        repo_mapping_json="[]",
    )
    db.add(mod)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="同责任域下已存在同名模块",
        ) from exc

    return {
        "id": mod.id,
        "group_id": target_group.id,
        "group_title": target_group.title,
        "title": mod.title,
        "count": mod.count_label,
        "owner_id": owner.id,
        "owner_name": owner.name,
        "backup_id": backup.id,
        "backup_name": backup.name,
        "description": mod.description,
    }


async def update_module(
    db: AsyncSession,
    module_id: str,
    *,
    title: str | None = None,
    owner_ref: str | None = None,
    backup_ref: str | None = None,
    description: str | None = None,
    count: int | None = None,
    repo_mapping: list[str] | None = None,
) -> dict:
    """Update module metadata/owners.

    Policy ② (confirmed): NON-RETROACTIVE for in-flight tickets. Existing
    ``due_at``, ``handler_id``, and ``duty_user_id`` on open tickets are preserved.
    """
    mod = await db.get(ResponsibilityModule, module_id)
    if mod is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"责任田模块不存在：{module_id}",
        )
    if owner_ref is not None:
        owner = await resolve_user_ref(db, owner_ref)
        mod.owner_id = owner.id
    if backup_ref is not None:
        backup = await resolve_user_ref(db, backup_ref)
        mod.backup_id = backup.id
    if mod.owner_id == mod.backup_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="主责人与备份负责人不能为同一人",
        )
    if title is not None:
        cleaned = title.strip()
        if not cleaned:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="模块名称不能为空",
            )
        mod.title = cleaned
        mod.title_key = cleaned.lower()
    if description is not None:
        mod.description = description.strip()
    if count is not None:
        mod.count_label = max(0, count)
    if repo_mapping is not None:
        mod.repo_mapping_json = json.dumps(repo_mapping, ensure_ascii=False)
    mod.updated_at = datetime.now(timezone.utc)

    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="模块名称冲突或主备重复",
        ) from exc

    owner_u = await db.get(User, mod.owner_id)
    backup_u = await db.get(User, mod.backup_id)
    return {
        "id": mod.id,
        "group_id": mod.group_id,
        "title": mod.title,
        "owner_id": mod.owner_id,
        "owner_name": owner_u.name if owner_u else mod.owner_id,
        "backup_id": mod.backup_id,
        "backup_name": backup_u.name if backup_u else mod.backup_id,
        "description": mod.description,
        "count": mod.count_label,
        "repo_mapping": json.loads(mod.repo_mapping_json or "[]"),
        "retroactive": False,
    }


async def update_system_settings(
    db: AsyncSession,
    *,
    duty_user_ref: str | None = None,
    escalation_owner_ref: str | None = None,
    escalation_backup_ref: str | None = None,
    overload_threshold: int | None = None,
    escalate_minutes: int | None = None,
    ai_degrade_mode: str | None = None,
) -> dict:
    """Update singleton operational settings.

    Policy ② (confirmed): NON-RETROACTIVE — in-flight tickets retain their
    original ``due_at`` and ``duty_user_id``.
    """
    settings = await get_settings_row(db)
    if duty_user_ref is not None:
        settings.duty_user_id = (await resolve_user_ref(db, duty_user_ref)).id
    if escalation_owner_ref is not None:
        settings.escalation_owner_id = (await resolve_user_ref(db, escalation_owner_ref)).id
    if escalation_backup_ref is not None:
        settings.escalation_backup_id = (await resolve_user_ref(db, escalation_backup_ref)).id
    if overload_threshold is not None:
        if overload_threshold < 1:
            raise HTTPException(status_code=400, detail="过载阈值必须 >= 1")
        settings.overload_threshold = overload_threshold
    if escalate_minutes is not None:
        if escalate_minutes < 1:
            raise HTTPException(status_code=400, detail="升级超时时间必须 >= 1 分钟")
        settings.escalate_minutes = escalate_minutes
    if ai_degrade_mode is not None:
        if ai_degrade_mode not in {"auto", "force_manual"}:
            raise HTTPException(status_code=400, detail="ai_degrade_mode 仅支持 auto / force_manual")
        settings.ai_degrade_mode = ai_degrade_mode
    settings.updated_at = datetime.now(timezone.utc)
    await db.commit()
    return {
        "duty_user_id": settings.duty_user_id,
        "escalation_owner_id": settings.escalation_owner_id,
        "escalation_backup_id": settings.escalation_backup_id,
        "overload_threshold": settings.overload_threshold,
        "escalate_minutes": settings.escalate_minutes,
        "ai_degrade_mode": settings.ai_degrade_mode,
        "retroactive": False,
    }
