"""Read-only mini-game inventory diagnostic.

Prints reference-pack health and, when --api-url is set, live pack delivery counts.
Does not write to the database.

    python -m scripts.game_inventory_report
    python -m scripts.game_inventory_report --api-url https://majaa-production.up.railway.app
"""

from __future__ import annotations

import argparse
import json
import urllib.error
import urllib.request

from app.modules.content.game_inventory import PACK_POLICY, reference_inventory
from app.modules.content.reference_packs import REQUIRED_PACKS, reference_status
from app.modules.content.verification import VERIFIED, verify_game_item


def live_counts(api_url: str) -> dict[str, dict[str, int | str]]:
    out: dict[str, dict[str, int | str]] = {}
    for pack_id in REQUIRED_PACKS:
        out[pack_id] = {}
        for locale in ("en-IN", "hi-IN"):
            url = f"{api_url.rstrip('/')}/v1/content/packs/{pack_id}?locale={locale}"
            try:
                with urllib.request.urlopen(url, timeout=30) as res:
                    payload = json.loads(res.read().decode())
                    out[pack_id][locale] = len(payload.get("items") or [])
            except urllib.error.HTTPError as exc:
                out[pack_id][locale] = f"HTTP {exc.code}"
            except Exception as exc:  # noqa: BLE001
                out[pack_id][locale] = str(exc)
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-url")
    args = parser.parse_args(argv)
    status = reference_status()
    print(json.dumps({"reference": status, "policy": PACK_POLICY}, indent=2))
    if not status.get("ok"):
        return 1
    inventory = reference_inventory()
    failures = []
    from app.modules.content.reference_packs import ensure_reference_packs

    catalog = ensure_reference_packs()
    for pack_id, locales in inventory.items():
        for locale, info in locales.items():
            items = catalog["packs"][pack_id][locale]
            for item in items:
                result = verify_game_item(item, peers=items)
                if result.status != VERIFIED and pack_id not in {"choice_pair", "spot_pair"}:
                    failures.append(f"{item['id']}: {result.status} {result.reason}")
            print(f"{pack_id} {locale}: reference={info['reference']}")
    if args.api_url:
        delivered = live_counts(args.api_url)
        print(json.dumps({"liveApi": delivered}, indent=2))
        for pack_id, locales in delivered.items():
            for locale, count in locales.items():
                if count == 0:
                    failures.append(f"live API {pack_id} {locale} delivered 0")
    if failures:
        print("FAILURES:")
        print("\n".join(failures[:50]))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
