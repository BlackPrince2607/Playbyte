from __future__ import annotations

from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from fastapi import Depends, Header
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.errors import AppError
from app.common.supabase_jwt import decode_supabase_subject
from app.config import Settings, get_settings
from app.infrastructure.postgres.db import get_session
from app.infrastructure.postgres.models import User

ActorKind = Literal["user"]


@dataclass
class Actor:
    kind: ActorKind
    guest_id: UUID | None = None
    user_id: UUID | None = None
    is_admin: bool = False
    engagements: int = 0

    @property
    def prompt_account_creation(self) -> bool:
        return False


async def get_actor(
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
    authorization: str | None = Header(default=None),
) -> Actor:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise AppError("unauthenticated", "Sign in with Google to continue.", 401)
    token = authorization.split(" ", 1)[1].strip()
    if not token or token.startswith("gst_"):
        raise AppError("unauthenticated", "Sign in with Google to continue.", 401)
    return await _user_actor(session, settings, token)


async def get_optional_actor(
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
    authorization: str | None = Header(default=None),
) -> Actor | None:
    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    token = authorization.split(" ", 1)[1].strip()
    if not token or token.startswith("gst_"):
        return None
    return await _user_actor(session, settings, token)


async def require_user(actor: Actor = Depends(get_actor)) -> Actor:
    if actor.kind != "user" or actor.user_id is None:
        raise AppError("user_required", "Sign in to continue.", 401)
    return actor


async def _user_actor(session: AsyncSession, settings: Settings, token: str) -> Actor:
    subject = decode_supabase_subject(settings, token)
    user = await session.scalar(select(User).where(User.auth_subject == subject))
    if user is None:
        user = User(auth_subject=subject)
        session.add(user)
        await session.flush()
    if user.status != "active":
        raise AppError("forbidden", "Account is not active.", 403)
    return Actor(kind="user", user_id=user.id)
