"""Public app config — force-update thresholds, store links and client runtime settings."""

from fastapi import APIRouter

from app.config import get_settings
from app.modules.feed.availability import disabled_category_slugs
from app.modules.runtime_config.store import public_config

router = APIRouter(tags=["app-config"])


@router.get("/app-config")
async def get_app_config() -> dict:
    """
    Mobile clients compare their native build against minVersionCode.
    Builds below the minimum must block and send the user to the store.
    Setting minVersionCode to 0 (default) disables force-update.

    Extra fields are additive. Older clients ignore them. If runtime_config tables
    are missing, safe application defaults are returned.
    """
    s = get_settings()
    android_store = (
        s.app_download_url.strip()
        or f"https://play.google.com/store/apps/details?id={s.android_package}"
    )
    payload = {
        "android": {
            "package": s.android_package,
            "minVersionCode": s.android_min_version_code,
            "minVersion": s.android_min_version or None,
            "latestVersionCode": s.android_latest_version_code or None,
            "latestVersion": s.android_latest_version or None,
            "storeUrl": android_store,
            "message": s.android_force_update_message or None,
        },
        "ios": {
            "minVersion": s.ios_min_version or None,
            "latestVersion": s.ios_latest_version or None,
            "storeUrl": s.ios_store_url or None,
            "message": s.ios_force_update_message or None,
        },
        "disabledCategories": sorted(disabled_category_slugs()),
    }
    payload.update(public_config())
    payload["disabledCategories"] = sorted(disabled_category_slugs())
    return payload
