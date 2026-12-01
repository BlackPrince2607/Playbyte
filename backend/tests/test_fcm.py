from pathlib import Path
from unittest.mock import patch

import pytest

from app.config import Settings
from app.modules.notifications import fcm as fcm_mod
from app.modules.notifications.fcm import fcm_configured, send_fcm_notification


def test_fcm_not_configured_without_creds() -> None:
    settings = Settings(fcm_project_id="", fcm_service_account_json="")
    fcm_mod._cached_sa = None
    assert fcm_configured(settings) is False


def test_fcm_configured_with_path(tmp_path: Path) -> None:
    key = {
        "type": "service_account",
        "project_id": "maja-b8d59",
        "private_key_id": "x",
        "private_key": "-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEA0Z3VS5JJcds3xfn/ygWyF6PZFEw4S/example\n-----END RSA PRIVATE KEY-----\n",
        "client_email": "firebase-adminsdk@maja-b8d59.iam.gserviceaccount.com",
        "client_id": "1",
        "token_uri": "https://oauth2.googleapis.com/token",
    }
    # Minimal structurally-valid placeholder — we only test load + configured gate.
    import json

    path = tmp_path / "sa.json"
    # Use a real-looking key only for parse; configured() only loads JSON.
    path.write_text(json.dumps({**key, "private_key": "not-a-real-key"}), encoding="utf-8")
    settings = Settings(fcm_project_id="maja-b8d59", fcm_service_account_json=str(path))
    fcm_mod._cached_sa = None
    assert fcm_configured(settings) is True


@pytest.mark.asyncio
async def test_send_fcm_returns_not_configured() -> None:
    fcm_mod._cached_sa = None
    settings = Settings(fcm_project_id="", fcm_service_account_json="")
    result = await send_fcm_notification(
        token="abc",
        title="t",
        body="b",
        settings=settings,
    )
    assert result.ok is False
    assert result.error == "fcm_not_configured"


@pytest.mark.asyncio
async def test_send_fcm_posts_message(tmp_path: Path) -> None:
    import json

    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode()
    sa = {
        "type": "service_account",
        "project_id": "maja-b8d59",
        "private_key_id": "x",
        "private_key": pem,
        "client_email": "firebase-adminsdk@maja-b8d59.iam.gserviceaccount.com",
        "client_id": "1",
        "token_uri": "https://oauth2.googleapis.com/token",
    }
    path = tmp_path / "sa.json"
    path.write_text(json.dumps(sa), encoding="utf-8")
    settings = Settings(fcm_project_id="maja-b8d59", fcm_service_account_json=str(path))
    fcm_mod._cached_sa = None
    fcm_mod._cached_access = None

    class _Resp:
        status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return {"access_token": "ya29.test", "expires_in": 3600}

        @property
        def text(self):
            return ""

    class _AsyncResp:
        status_code = 200

        def json(self):
            return {"name": "projects/maja-b8d59/messages/1"}

        @property
        def text(self):
            return ""

    class _AsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, *args, **kwargs):
            return _AsyncResp()

    with (
        patch("app.modules.notifications.fcm.httpx.Client") as sync_client,
        patch("app.modules.notifications.fcm.httpx.AsyncClient", _AsyncClient),
    ):
        sync_client.return_value.__enter__.return_value.post.return_value = _Resp()
        result = await send_fcm_notification(
            token="device-token",
            title="Hello",
            body="World",
            settings=settings,
        )

    assert result.ok is True
    assert result.message_name == "projects/maja-b8d59/messages/1"
