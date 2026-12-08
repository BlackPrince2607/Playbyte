"""Firebase Cloud Messaging HTTP v1 sender (service-account JWT, no firebase-admin)."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import jwt

from app.config import Settings, get_settings

_FCM_SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
_TOKEN_URL = "https://oauth2.googleapis.com/token"


@dataclass
class FcmSendResult:
    ok: bool
    message_name: str | None = None
    error: str | None = None
    status_code: int | None = None


_cached_access: tuple[str, float] | None = None
_cached_sa: dict[str, Any] | None = None


def _load_service_account(settings: Settings) -> dict[str, Any] | None:
    global _cached_sa
    raw = (settings.fcm_service_account_json or "").strip()
    if not raw:
        return None
    if _cached_sa is not None:
        return _cached_sa
    if raw.startswith("{"):
        _cached_sa = json.loads(raw)
    else:
        path = Path(raw)
        _cached_sa = json.loads(path.read_text(encoding="utf-8"))
    return _cached_sa


def fcm_configured(settings: Settings | None = None) -> bool:
    settings = settings or get_settings()
    return bool(settings.fcm_project_id.strip()) and _load_service_account(settings) is not None


def _access_token(sa: dict[str, Any]) -> str:
    global _cached_access
    now = time.time()
    if _cached_access and _cached_access[1] > now + 60:
        return _cached_access[0]

    assertion = jwt.encode(
        {
            "iss": sa["client_email"],
            "sub": sa["client_email"],
            "aud": _TOKEN_URL,
            "iat": int(now),
            "exp": int(now) + 3600,
            "scope": _FCM_SCOPE,
        },
        sa["private_key"],
        algorithm="RS256",
    )
    with httpx.Client(timeout=20.0) as client:
        resp = client.post(
            _TOKEN_URL,
            data={
                "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                "assertion": assertion,
            },
        )
        resp.raise_for_status()
        data = resp.json()
    token = data["access_token"]
    expires_in = int(data.get("expires_in", 3600))
    _cached_access = (token, now + expires_in)
    return token


async def send_fcm_notification(
    *,
    token: str,
    title: str,
    body: str,
    data: dict[str, str] | None = None,
    settings: Settings | None = None,
) -> FcmSendResult:
    """Send a notification+data message to a single FCM registration token."""
    settings = settings or get_settings()
    project_id = settings.fcm_project_id.strip()
    sa = _load_service_account(settings)
    if not project_id or sa is None:
        return FcmSendResult(ok=False, error="fcm_not_configured")

    message: dict[str, Any] = {
        "token": token,
        "notification": {"title": title, "body": body},
        # Must match apps/mobile app.config.js default channel (streak-reminders).
        "android": {
            "priority": "HIGH",
            "notification": {
                "channel_id": "streak-reminders",
                "default_sound": True,
            },
        },
    }
    if data:
        message["data"] = {str(k): str(v) for k, v in data.items()}

    url = f"https://fcm.googleapis.com/v1/projects/{project_id}/messages:send"
    try:
        access = _access_token(sa)
    except Exception as exc:  # noqa: BLE001 — surface as send failure
        return FcmSendResult(ok=False, error=f"auth_failed:{exc}")

    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.post(
            url,
            headers={"Authorization": f"Bearer {access}", "Content-Type": "application/json"},
            json={"message": message},
        )
    if resp.status_code >= 400:
        return FcmSendResult(
            ok=False,
            error=resp.text[:500],
            status_code=resp.status_code,
        )
    name = resp.json().get("name")
    return FcmSendResult(ok=True, message_name=name, status_code=resp.status_code)
