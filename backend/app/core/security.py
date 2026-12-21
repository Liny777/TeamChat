"""Authentication and fine-grained action-level authorization helpers."""
from __future__ import annotations

import hmac
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit, urlunsplit

from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.models import (
    Attachment,
    ResponsibilityModule,
    Ticket,
    TicketHelper,
    TicketTransfer,
    User,
)


async def get_current_user(
    request: Request,
    x_demo_user: str | None = Header(default=None, alias="X-Demo-User"),
    db: AsyncSession = Depends(get_db),
) -> User:
    settings = get_settings()

    # Optional trusted SSO reverse-proxy header hook (review #02).
    if settings.trusted_auth_header and settings.trusted_auth_secret:
        proxy_secret = request.headers.get("X-Auth-Proxy-Secret")
        auth_ident = request.headers.get(settings.trusted_auth_header)
        if proxy_secret and auth_ident and hmac.compare_digest(
            proxy_secret, settings.trusted_auth_secret
        ):
            ident = unquote(auth_ident.strip())
            user = (
                await db.execute(
                    select(User).where((User.id == ident) | (User.name == ident))
                )
            ).scalar_one_or_none()
            if user is None:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail=f"受信任身份未在系统登记：{ident}",
                )
            if not user.is_active:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="账号已停用",
                )
            return user

    if not settings.allow_demo_auth:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="未登录或演示鉴权已禁用，请先接入企业 SSO / JWT",
        )

    if x_demo_user and x_demo_user.strip():
        identifier = unquote(x_demo_user.strip())
        stmt = select(User).where(
            (User.id == identifier) | (User.name == identifier)
        )
        user = (await db.execute(stmt)).scalar_one_or_none()
    else:
        # Prefer demo visitor u_fang; fall back to first active user (supports seed_minimal.sql).
        user = (
            await db.execute(select(User).where(User.id == "u_fang"))
        ).scalar_one_or_none()
        if user is None:
            user = (
                await db.execute(
                    select(User)
                    .where(User.is_active.is_(True))
                    .order_by(User.is_user_only.desc(), User.created_at, User.id)
                    .limit(1)
                )
            ).scalar_one_or_none()
        identifier = "default"

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"未找到用户身份：{identifier}",
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="账号已停用",
        )
    return user


def require_admin(user: User = Depends(get_current_user)) -> User:
    if not user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="仅管理员可执行此操作",
        )
    return user


def require_staff(user: User = Depends(get_current_user)) -> User:
    if user.is_user_only:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="仅开发或管理员可执行此操作",
        )
    return user


def normalize_wiki_url(raw_url: str) -> tuple[str, str]:
    """Validate an http/https wiki URL and produce a stable deduplication ``wiki_key``.

    - Preserves meaningful path casing and non-tracking query parameters.
    - Prefers explicit Wiki page ID params (``pageId`` / ``page_id``) when present.
    - Strips fragment and default ports.
    """
    cleaned = raw_url.strip()
    parsed = urlsplit(cleaned)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Wiki 地址必须为合法的 http:// 或 https:// 链接",
        )
    scheme = parsed.scheme.lower()
    host = parsed.hostname.lower()
    port = parsed.port
    default_port = 80 if scheme == "http" else 443
    netloc = f"{host}:{port}" if (port and port != default_port) else host

    path = parsed.path or "/"
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/")

    params = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=False)
        if not k.lower().startswith("utm_")
    ]
    params_dict = dict(params)
    page_id = params_dict.get("pageId") or params_dict.get("page_id")
    normalized_query = urlencode(sorted(params))
    normalized_url = urlunsplit((scheme, netloc, path, normalized_query, ""))

    if page_id:
        wiki_key = f"{host}:pageid:{page_id}"
    else:
        wiki_key = normalized_url
    return normalized_url, wiki_key


async def can_view_ticket_attachment(
    db: AsyncSession,
    user: User,
    attachment: Attachment,
) -> bool:
    """Policy ① (confirmed): allow asker, handler, helpers, duty, module owner/backup,
    pending transfer target, and admin to view original screenshots.
    """
    if user.is_admin:
        return True
    if attachment.uploader_id == user.id:
        return True
    if not attachment.ticket_id:
        return False

    ticket = await db.get(Ticket, attachment.ticket_id)
    if ticket is None:
        return False
    if user.id in {ticket.author_id, ticket.handler_id, ticket.duty_user_id}:
        return True

    helper_res = await db.execute(
        select(TicketHelper.id).where(
            TicketHelper.ticket_id == ticket.id,
            TicketHelper.user_id == user.id,
        )
    )
    if helper_res.first() is not None:
        return True

    if ticket.module_id:
        mod = await db.get(ResponsibilityModule, ticket.module_id)
        if mod and user.id in {mod.owner_id, mod.backup_id}:
            return True

    transfer_res = await db.execute(
        select(TicketTransfer.id).where(
            TicketTransfer.ticket_id == ticket.id,
            TicketTransfer.status == "pending",
            TicketTransfer.to_user_id == user.id,
        )
    )
    if transfer_res.first() is not None:
        return True

    return False
