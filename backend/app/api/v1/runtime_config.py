"""Admin runtime configuration: read, update, history and rollback."""

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin import require_admin, require_admin_manager
from app.common.auth import Actor
from app.common.errors import AppError
from app.infrastructure.postgres.db import get_session
from app.modules.runtime_config.store import (
    current_config,
    current_meta,
    list_runtime_config_history,
    refresh_runtime_config,
    rollback_runtime_config,
    save_runtime_config,
)
from app.modules.runtime_config.validate import RuntimeConfigError

router = APIRouter(prefix="/admin/runtime-config", tags=["admin"])


class RuntimeConfigIn(BaseModel):
    config: dict[str, Any]
    reason: str = Field(default="update", max_length=200)


class RollbackIn(BaseModel):
    revision: int = Field(ge=1)


@router.get("")
async def get_runtime_config(
    session: AsyncSession = Depends(get_session),
    _: Actor = Depends(require_admin),
) -> dict:
    await refresh_runtime_config(session, force=True)
    return {"meta": current_meta(), "config": current_config()}


@router.put("", dependencies=[Depends(require_admin_manager)])
async def put_runtime_config(
    body: RuntimeConfigIn,
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(require_admin),
) -> dict:
    try:
        return await save_runtime_config(session, body.config, actor_id=actor.user_id, reason=body.reason)
    except RuntimeConfigError as exc:
        raise AppError("invalid", str(exc), 422) from exc


@router.get("/history")
async def get_runtime_config_history(
    session: AsyncSession = Depends(get_session),
    _: Actor = Depends(require_admin),
) -> dict:
    return {"revisions": await list_runtime_config_history(session)}


@router.post("/rollback", dependencies=[Depends(require_admin_manager)])
async def post_runtime_config_rollback(
    body: RollbackIn,
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(require_admin),
) -> dict:
    try:
        return await rollback_runtime_config(session, revision=body.revision, actor_id=actor.user_id)
    except RuntimeConfigError as exc:
        raise AppError("invalid", str(exc), 422) from exc
