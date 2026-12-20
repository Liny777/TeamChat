"""Knowledge docs (Wiki-only manuals + Q&A drafts) & immutable author +3 scoring."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import is_postgres
from app.core.security import normalize_wiki_url
from app.models import KnowledgeDoc, PointLedger, ResponsibilityModule, User


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


async def _next_doc_id(db: AsyncSession) -> str:
    if is_postgres(db):
        val = (await db.execute(text("SELECT nextval('doc_id_seq')"))).scalar_one()
        return f"D{int(val)}"
    ids = (await db.execute(select(KnowledgeDoc.id))).scalars().all()
    nums = [int(m.group(1)) for did in ids if (m := re.fullmatch(r"D(\d+)", did))]
    return f"D{(max(nums) if nums else 120) + 1}"


def serialize_doc(doc: KnowledgeDoc, users: dict[str, User]) -> dict:
    return {
        "id": doc.id,
        "module_id": doc.module_id,
        "doc_type": doc.doc_type,
        "title": doc.title,
        "body": doc.body,
        "wiki_url": doc.wiki_url,
        "wiki_key": doc.wiki_key,
        "tags": json.loads(doc.tags_json or "[]"),
        "author_id": doc.author_id,
        "author_name": users[doc.author_id].name if doc.author_id in users else doc.author_id,
        "published_by_id": doc.published_by_id,
        "published_by_name": (
            users[doc.published_by_id].name
            if doc.published_by_id and doc.published_by_id in users
            else None
        ),
        "is_published": doc.is_published,
        "first_published_at": doc.first_published_at.isoformat() if doc.first_published_at else None,
        "doc_version": doc.doc_version,
        "source_ticket_id": doc.source_ticket_id,
        "permission_version": doc.permission_version,
        "created_at": doc.created_at.isoformat() if doc.created_at else None,
        "updated_at": doc.updated_at.isoformat() if doc.updated_at else None,
    }


async def list_history(
    db: AsyncSession,
    *,
    module_id: str | None = None,
    doc_type: str | None = None,
    include_drafts: bool = False,
) -> dict:
    stmt = select(KnowledgeDoc).order_by(KnowledgeDoc.updated_at.desc(), KnowledgeDoc.id.desc())
    if not include_drafts:
        stmt = stmt.where(KnowledgeDoc.is_published.is_(True))
    if module_id:
        stmt = stmt.where(KnowledgeDoc.module_id == module_id)
    if doc_type:
        stmt = stmt.where(KnowledgeDoc.doc_type == doc_type)
    docs = (await db.execute(stmt)).scalars().all()
    users = {u.id: u for u in (await db.execute(select(User))).scalars().all()}
    return {"items": [serialize_doc(d, users) for d in docs]}


async def create_doc(
    db: AsyncSession,
    *,
    author: User,
    module_id: str,
    title: str,
    doc_type: str = "manual",
    wiki_url: str | None = None,
    body: str = "",
    tags: list[str] | None = None,
) -> dict:
    mod = await db.get(ResponsibilityModule, module_id)
    if mod is None:
        raise HTTPException(status_code=404, detail=f"责任田模块不存在：{module_id}")
    cleaned_title = title.strip()
    if not cleaned_title:
        raise HTTPException(status_code=400, detail="文档标题/Wiki 名称不能为空")
    if doc_type not in {"manual", "qa"}:
        raise HTTPException(status_code=400, detail="doc_type 仅支持 manual 或 qa")

    norm_url: str | None = None
    wiki_key: str | None = None
    if doc_type == "manual":
        if not wiki_url or not wiki_url.strip():
            raise HTTPException(status_code=400, detail="开发者手册仅登记 Wiki 地址，wiki_url 为必填项")
        norm_url, wiki_key = normalize_wiki_url(wiki_url)
        # Pre-check duplicates for friendly 409 message; DB partial unique indexes also enforce
        dup_key = (
            await db.execute(
                select(KnowledgeDoc.id).where(
                    KnowledgeDoc.doc_type == "manual",
                    KnowledgeDoc.wiki_key == wiki_key,
                )
            )
        ).first()
        if dup_key is not None:
            raise HTTPException(status_code=409, detail="该 Wiki 地址已登记，请勿重复添加")
        dup_title = (
            await db.execute(
                select(KnowledgeDoc.id).where(
                    KnowledgeDoc.doc_type == "manual",
                    KnowledgeDoc.module_id == module_id,
                    KnowledgeDoc.title_key == cleaned_title.lower(),
                )
            )
        ).first()
        if dup_title is not None:
            raise HTTPException(status_code=409, detail="同模块下已存在同名 Wiki 手册")

    now = utcnow()
    doc = KnowledgeDoc(
        id=await _next_doc_id(db),
        module_id=module_id,
        doc_type=doc_type,
        title=cleaned_title,
        title_key=cleaned_title.lower(),
        body=body.strip(),
        wiki_url=norm_url,
        wiki_key=wiki_key,
        tags_json=json.dumps(tags or [], ensure_ascii=False),
        author_id=author.id,
        is_published=False,
        first_published_at=None,
        doc_version=1,
        created_at=now,
        updated_at=now,
    )
    db.add(doc)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail="Wiki 地址或同模块标题重复") from exc

    users = {u.id: u for u in (await db.execute(select(User))).scalars().all()}
    return serialize_doc(doc, users)


async def update_doc(
    db: AsyncSession,
    doc_id: str,
    *,
    actor: User,
    title: str | None = None,
    wiki_url: str | None = None,
    body: str | None = None,
    tags: list[str] | None = None,
) -> dict:
    """Update doc metadata. ``author_id`` is strictly immutable!"""
    doc = await db.get(KnowledgeDoc, doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="文档不存在")
    if not (actor.is_admin or actor.id == doc.author_id):
        raise HTTPException(status_code=403, detail="仅文档作者或管理员可编辑")

    if title is not None:
        cleaned = title.strip()
        if not cleaned:
            raise HTTPException(status_code=400, detail="文档标题不能为空")
        doc.title = cleaned
        doc.title_key = cleaned.lower()
    if wiki_url is not None and doc.doc_type == "manual":
        norm_url, wiki_key = normalize_wiki_url(wiki_url)
        doc.wiki_url = norm_url
        doc.wiki_key = wiki_key
    if body is not None:
        doc.body = body.strip()
    if tags is not None:
        doc.tags_json = json.dumps(tags, ensure_ascii=False)
    doc.doc_version += 1
    doc.updated_at = utcnow()
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail="Wiki 地址或同模块标题重复") from exc

    users = {u.id: u for u in (await db.execute(select(User))).scalars().all()}
    return serialize_doc(doc, users)


async def publish_doc(
    db: AsyncSession,
    doc_id: str,
    *,
    publisher: User,
) -> dict:
    """Publish a doc.

    - Manual (Wiki link): first publish awards +3 to immutable ``doc.author_id``
      (NOT ``publisher.id`` if different!). Subsequent publishes award 0.
    - QA draft: publish awards 0 points.
    """
    doc = await db.get(KnowledgeDoc, doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="文档不存在")
    now = utcnow()
    points_awarded = 0
    recipient_id: str | None = None

    is_first_publish = doc.first_published_at is None
    doc.is_published = True
    doc.published_by_id = publisher.id
    if is_first_publish:
        doc.first_published_at = now
        if doc.doc_type == "manual":
            existing_pts = (
                await db.execute(
                    select(PointLedger.id).where(
                        PointLedger.ref_type == "manual",
                        PointLedger.ref_id == doc.id,
                    )
                )
            ).first()
            if existing_pts is None:
                db.add(
                    PointLedger(
                        user_id=doc.author_id,  # immutable author!
                        ref_type="manual",
                        ref_id=doc.id,
                        score=3,
                        reason=f"首次发布 Wiki 手册 {doc.id}《{doc.title[:40]}》",
                        created_at=now,
                    )
                )
                points_awarded = 3
                recipient_id = doc.author_id
    else:
        doc.doc_version += 1
    doc.updated_at = now

    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail="文档发布积分写入冲突") from exc

    users = {u.id: u for u in (await db.execute(select(User))).scalars().all()}
    result = serialize_doc(doc, users)
    result["points_awarded"] = points_awarded
    result["points_recipient_id"] = recipient_id
    return result
