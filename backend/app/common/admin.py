from fastapi import Depends, Header, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.auth import Actor, _user_actor
from app.common.errors import AppError
from app.common.security import admin_key_accepted, rate_limiter
from app.config import Settings, get_settings
from app.infrastructure.postgres.db import get_session
from app.infrastructure.postgres.models import AdminUser

ADMIN_ROLES = {"admin", "owner", "superadmin"}
EDIT_ROLES = {"editor", *ADMIN_ROLES}
READ_ROLES = {"viewer", *EDIT_ROLES}


async def require_admin(
    request: Request,
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
    x_admin_key: str | None = Header(default=None, alias="X-Admin-Key"),
    authorization: str | None = Header(default=None),
) -> Actor:
    if admin_key_accepted(settings, x_admin_key):
        return Actor(kind="user", is_admin=True)

    def reject_attempt() -> None:
        host = request.client.host if request.client else "unknown"
        if not rate_limiter.allow(f"admin-failed:{host}", limit=30, window_seconds=60):
            raise AppError("rate_limited", "Too many admin attempts.", 429)

    if not authorization or not authorization.lower().startswith("bearer "):
        reject_attempt()
        raise AppError("forbidden", "Admin access required.", 403)
    token = authorization.split(" ", 1)[1].strip()
    if not token or token.startswith("gst_"):
        reject_attempt()
        raise AppError("forbidden", "Admin access required.", 403)
    try:
        actor = await _user_actor(session, settings, token)
    except AppError:
        reject_attempt()
        raise
    admin = await session.get(AdminUser, actor.user_id)
    if not admin:
        reject_attempt()
        raise AppError("forbidden", "Admin access required.", 403)
    actor.is_admin = True
    return actor


async def admin_role(
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(require_admin),
) -> str:
    if actor.user_id is None:
        return "admin"  # Authenticated automation key.
    admin = await session.get(AdminUser, actor.user_id)
    if admin is None:
        raise AppError("forbidden", "Admin access required.", 403)
    role = (admin.role or "").strip().lower()
    return role if role in READ_ROLES else "viewer"


async def require_admin_editor(role: str = Depends(admin_role)) -> None:
    if role not in EDIT_ROLES:
        raise AppError("forbidden", "Your admin role can view but cannot make changes.", 403)


async def require_admin_manager(role: str = Depends(admin_role)) -> None:
    if role not in ADMIN_ROLES:
        raise AppError("forbidden", "This action requires the admin role.", 403)
