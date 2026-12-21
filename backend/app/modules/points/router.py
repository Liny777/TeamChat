"""Points ranking & append-only ledger endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import get_current_user
from app.models import PointLedger, User

router = APIRouter(prefix="/api/ranking", tags=["points"])


@router.get("")
async def get_ranking(
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    users = (
        await db.execute(select(User).where(User.is_user_only.is_(False)))
    ).scalars().all()
    ledger_rows = (await db.execute(select(PointLedger))).scalars().all()

    ans_extra: dict[str, int] = {}
    man_extra: dict[str, int] = {}
    for row in ledger_rows:
        if row.ref_type == "answer":
            ans_extra[row.user_id] = ans_extra.get(row.user_id, 0) + 1
        elif row.ref_type == "manual":
            man_extra[row.user_id] = man_extra.get(row.user_id, 0) + 1

    items = []
    for u in users:
        answers = u.base_answers + ans_extra.get(u.id, 0)
        manuals = u.base_manuals + man_extra.get(u.id, 0)
        score = answers * 1 + manuals * 3
        items.append(
            {
                "user_id": u.id,
                "name": u.name,
                "role": u.role_label,
                "answers": answers,
                "manuals": manuals,
                "ledger_answers": ans_extra.get(u.id, 0),
                "ledger_manuals": man_extra.get(u.id, 0),
                "score": score,
            }
        )
    items.sort(key=lambda x: (-x["score"], -x["manuals"], x["name"]))
    for rank, item in enumerate(items, start=1):
        item["rank"] = rank
    return {
        "rules": {"formal_answer": 1, "manual_first_publish": 3, "qa_publish": 0},
        "items": items,
    }


@router.get("/{user_ref}/ledger")
async def get_user_ledger(
    user_ref: str,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    user = (
        await db.execute(select(User).where((User.id == user_ref) | (User.name == user_ref)))
    ).scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=404, detail="用户不存在")
    rows = (
        await db.execute(
            select(PointLedger)
            .where(PointLedger.user_id == user.id)
            .order_by(PointLedger.created_at.desc(), PointLedger.id.desc())
        )
    ).scalars().all()
    return {
        "user_id": user.id,
        "name": user.name,
        "items": [
            {
                "id": r.id,
                "ref_type": r.ref_type,
                "ref_id": r.ref_id,
                "score": r.score,
                "reason": r.reason,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ],
    }
