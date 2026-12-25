from fastapi.testclient import TestClient

from app.main import create_app


def test_guest_session_endpoint_is_removed() -> None:
    with TestClient(create_app()) as client:
        res = client.post("/v1/guest/sessions", json={})
    assert res.status_code == 404


def test_guest_token_cannot_read_the_feed() -> None:
    with TestClient(create_app()) as client:
        res = client.get("/v1/feed", headers={"Authorization": "Bearer gst_legacy"})
    assert res.status_code == 401


def test_feed_requires_google_sign_in() -> None:
    with TestClient(create_app()) as client:
        res = client.get("/v1/feed")
    assert res.status_code == 401


def test_convert_guest_endpoint_is_removed() -> None:
    with TestClient(create_app()) as client:
        res = client.post("/v1/me/convert-guest", json={"guestToken": "gst_legacy"})
    assert res.status_code in {401, 404}
