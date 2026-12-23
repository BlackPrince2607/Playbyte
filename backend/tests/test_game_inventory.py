"""Inventory reporting, incremental adds, and delivery-gap detection."""

from app.modules.content.game_inventory import items_to_add, policy_for, replenishment_needed
from app.modules.content.reference_packs import ensure_reference_packs


def test_missing_reference_ids_are_the_only_incremental_adds() -> None:
    catalog = ensure_reference_packs()
    flag = catalog["packs"]["flag"]["en-IN"][0]
    report = {
        "packs": {
            "flag": {
                "locales": {
                    "en-IN": {"missingReferenceIds": [flag["id"]], "staleReferenceIds": [], "needsReplenishment": False},
                    "hi-IN": {"missingReferenceIds": [], "needsReplenishment": False},
                }
            }
        }
    }
    added = items_to_add(report, catalog)
    assert [item["id"] for item in added] == [flag["id"]]


def test_healthy_inventory_does_not_request_replenishment() -> None:
    report = {
        "packs": {
            "choice_pair": {
                "locales": {
                    "en-IN": {"needsReplenishment": False},
                    "hi-IN": {"needsReplenishment": False},
                }
            }
        }
    }
    assert replenishment_needed(report, "choice_pair", "en-IN") is False
    assert policy_for("myth_figure")["min"] <= policy_for("myth_figure")["target"]


def test_stale_football_aliases_and_missing_spot_pairs_are_incremental_updates() -> None:
    catalog = ensure_reference_packs()
    report = {
        "packs": {
            "emoji_football": {
                "locales": {
                    "en-IN": {
                        "missingReferenceIds": [],
                        "staleReferenceIds": ["ef.r9", "ef.ronaldo"],
                        "needsReplenishment": False,
                    },
                    "hi-IN": {
                        "missingReferenceIds": [],
                        "staleReferenceIds": ["ef.r9.hi", "ef.ronaldo.hi"],
                        "needsReplenishment": False,
                    },
                }
            },
            "spot_pair": {
                "locales": {
                    "en-IN": {
                        "missingReferenceIds": [
                            "spot.shapes.bedroom_1",
                            "spot.shapes.studio_1",
                            "spot.city.harbor_1",
                            "spot.city.plaza_1",
                            "spot.garden.pond_1",
                            "spot.garden.veggie_1",
                            "spot.space.rocket_1",
                            "spot.space.moon_1",
                        ],
                        "staleReferenceIds": [],
                        "needsReplenishment": True,
                    },
                    "hi-IN": {
                        "missingReferenceIds": [
                            "spot.shapes.bedroom_1.hi",
                            "spot.shapes.studio_1.hi",
                            "spot.city.harbor_1.hi",
                            "spot.city.plaza_1.hi",
                            "spot.garden.pond_1.hi",
                            "spot.garden.veggie_1.hi",
                            "spot.space.rocket_1.hi",
                            "spot.space.moon_1.hi",
                        ],
                        "staleReferenceIds": [],
                        "needsReplenishment": True,
                    },
                }
            },
        }
    }
    added = items_to_add(report, catalog)
    ids = {item["id"] for item in added}
    assert {"ef.r9", "ef.ronaldo", "ef.r9.hi", "ef.ronaldo.hi"} <= ids
    assert "spot.shapes.bedroom_1" in ids and "spot.space.moon_1.hi" in ids
    football = {item["id"]: item for item in added if str(item["id"]).startswith("ef.")}
    assert football["ef.ronaldo"]["aliases"] == ["CR7"]
    assert football["ef.r9"]["aliases"] == ["R9", "Brazilian Ronaldo"]


def test_reviewed_spot_pairs_cover_both_languages() -> None:
    catalog = ensure_reference_packs()
    english = catalog["packs"]["spot_pair"]["en-IN"]
    hindi = catalog["packs"]["spot_pair"]["hi-IN"]
    assert len(english) == 24
    assert len(hindi) == 24
    english_ids = {item["id"] for item in english}
    hindi_ids = {item["id"] for item in hindi}
    for item_id in (
        "spot.shapes.bedroom_1",
        "spot.shapes.studio_1",
        "spot.city.harbor_1",
        "spot.city.plaza_1",
        "spot.garden.pond_1",
        "spot.garden.veggie_1",
        "spot.space.rocket_1",
        "spot.space.moon_1",
    ):
        assert item_id in english_ids
        assert f"{item_id}.hi" in hindi_ids


def test_delivery_gap_is_visible_when_stored_rows_cannot_be_served() -> None:
    from app.modules.content.game_inventory import _health

    assert _health(0, 8, 12, True) == "undeliverable"
    assert _health(12, 8, 12, True) == "healthy"
    assert _health(4, 8, 12, True) == "below_minimum"
