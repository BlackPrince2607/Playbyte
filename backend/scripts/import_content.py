"""Import content packs (JSON) into content_items / content_packs through the validation pipeline.

    python -m scripts.import_content                 # backend reviewed reference packs
    python -m scripts.import_content path/to/pack.json --dry-run

Pack file shape: {"packId": "flag", "title": "...", "items": [ContentItem, ...]}.
Reviewed packs live in backend/reference_packs. Mobile copies are an offline fallback only.
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path

from app.modules.content.validation import validate_items

DEFAULT_DIR = Path(__file__).resolve().parents[1] / "reference_packs"
HI_DIR = DEFAULT_DIR / "hi"


def default_pack_paths() -> list[Path]:
    """English and Hindi reviewed packs, including prepared emoji reserve."""
    en = sorted(DEFAULT_DIR.glob("*.json"))
    hi = sorted(HI_DIR.glob("*.json")) if HI_DIR.is_dir() else []
    reserve = DEFAULT_DIR / "reserve"
    reserve_en = sorted(reserve.glob("*.json")) if reserve.is_dir() else []
    reserve_hi_dir = reserve / "hi"
    reserve_hi = sorted(reserve_hi_dir.glob("*.json")) if reserve_hi_dir.is_dir() else []
    return [*en, *hi, *reserve_en, *reserve_hi]


def load_pack_file(path: Path) -> tuple[dict, list[dict], list[str]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        return {}, [], [f"{path.name}: expected an object with an 'items' array"]
    items, errors = validate_items(data["items"])
    if data.get("packId") != path.stem:
        errors.append(f"{path.name}: packId must equal the file name")
    return data, items, [f"{path.as_posix()}: {e}" for e in errors]


async def _write(packs: list[tuple[dict, list[dict]]]) -> None:
    from app.infrastructure.postgres.db import SessionLocal
    from app.modules.content.service import upsert_items, upsert_pack

    async with SessionLocal() as session:
        for meta, items in packs:
            await upsert_items(session, items)
            types = sorted({i["type"] for i in items})
            if types != [meta["packId"]]:
                await upsert_pack(session, meta["packId"], meta.get("title") or meta["packId"], types, [], None, 2000, "enabled")
            print(f"{meta['packId']}: {len(items)} items")
        await session.commit()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="*", type=Path)
    parser.add_argument("--dry-run", action="store_true", help="validate only")
    args = parser.parse_args(argv)
    paths = args.paths or default_pack_paths()
    if not paths:
        print("no pack files found", file=sys.stderr)
        return 1
    packs: list[tuple[dict, list[dict]]] = []
    errors: list[str] = []
    for p in paths:
        meta, items, errs = load_pack_file(p)
        errors.extend(errs)
        if meta:
            packs.append((meta, items))
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    if args.dry_run:
        for meta, items in packs:
            print(f"{meta['packId']}: {len(items)} items OK")
        return 0
    asyncio.run(_write(packs))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
