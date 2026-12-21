"""Auth & user directory endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import get_current_user
from app.models import User

router = APIRouter(prefix="/api", tags=["auth"])


def serialize_user(u: User) -> dict:
    return {
        "id": u.id,
        "name": u.name,
        "role": u.role_label,
        "is_admin": u.is_admin,
        "is_user_only": u.is_user_only,
        "is_active": u.is_active,
    }


@router.get("/me")
async def get_me(user: User = Depends(get_current_user)) -> dict:
    return serialize_user(user)


@router.get("/users")
async def list_users(
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    rows = (await db.execute(select(User).order_by(User.id))).scalars().all()
    return {"items": [serialize_user(u) for u in rows]}
