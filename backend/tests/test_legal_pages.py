from fastapi.testclient import TestClient

from app.main import create_app


def test_account_deletion_page_is_public_and_matches_the_app() -> None:
    with TestClient(create_app()) as client:
        res = client.get("/data-deletion")
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/html")
    assert "Delete your MAJA account" in res.text
    assert "Vault" in res.text
    assert "Your data" in res.text
    assert "Delete account" in res.text
    assert "Delete my data" not in res.text
    assert "privacy@maja.app" in res.text
    assert "What gets deleted" in res.text
    assert "What may be kept" in res.text


def test_delete_account_alias_redirects_to_deletion_page() -> None:
    with TestClient(create_app()) as client:
        res = client.get("/delete-account", follow_redirects=False)
    assert res.status_code == 308
    assert res.headers["location"] == "/data-deletion"


def test_privacy_page_is_public_and_links_to_deletion() -> None:
    with TestClient(create_app()) as client:
        res = client.get("/privacy")
    assert res.status_code == 200
    assert "Privacy Policy" in res.text
    assert 'href="/data-deletion"' in res.text
    assert "Vault → Your data → Delete account" in res.text
