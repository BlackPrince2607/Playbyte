from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.main import app


def test_app_config_defaults_disable_force_update(monkeypatch) -> None:
    settings = Settings(android_min_version_code=0, android_package="app.maja.mobile")
    monkeypatch.setattr("app.api.v1.app_config.get_settings", lambda: settings)
    get_settings.cache_clear()
    client = TestClient(app)
    res = client.get("/v1/app-config")
    assert res.status_code == 200
    body = res.json()
    assert body["android"]["package"] == "app.maja.mobile"
    assert body["android"]["minVersionCode"] == 0
    assert "play.google.com" in body["android"]["storeUrl"]
    assert body["android"]["minVersion"] is None


def test_app_config_exposes_force_update_thresholds(monkeypatch) -> None:
    settings = Settings(
        android_min_version_code=14,
        android_min_version="1.0.6",
        android_latest_version_code=15,
        android_latest_version="1.0.7",
        android_force_update_message="Please update to keep playing.",
        app_download_url="https://play.google.com/store/apps/details?id=app.maja.mobile",
    )
    monkeypatch.setattr("app.api.v1.app_config.get_settings", lambda: settings)
    client = TestClient(app)
    res = client.get("/v1/app-config")
    assert res.status_code == 200
    android = res.json()["android"]
    assert android["minVersionCode"] == 14
    assert android["minVersion"] == "1.0.6"
    assert android["latestVersionCode"] == 15
    assert android["message"] == "Please update to keep playing."
