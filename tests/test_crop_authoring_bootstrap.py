"""New-game authoring bridge for the opt-in starter crop plot."""

from __future__ import annotations

import copy

from fastapi.testclient import TestClient
import pytest

import app as api
from world_engine import WorldEngine
from world_engine.authoring import AuthoringKernel
from world_engine.crop_lifecycle import (
    CROP_PROFILE_KEY,
    STARTER_FARM_PROFILE_VERSION,
    CropLifecycleKernel,
    new_game_starter_farm,
    starter_crop_profile,
)
from world_engine.procedural import ProceduralWorldGenerator


def _setup(*, enabled: bool) -> dict:
    return {
        "seed": "starter-farm-witness",
        "namespace": "farmqa",
        "title": "Starter Farm Witness",
        "player_name": "Farmer",
        "enable_starter_farm": enabled,
        "config": {
            "location_count": 3,
            "faction_count": 2,
            "npcs_per_faction": 1,
            "resource_count": 1,
            "quest_count": 1,
        },
    }


def _turn(
    client: TestClient,
    campaign_id: str,
    actor_id: str,
    capability: str,
    parameters: dict,
    key: str,
) -> dict:
    response = client.post(
        "/api/turn",
        json={
            "mode": "execute",
            "campaign_id": campaign_id,
            "actor_kind": "character",
            "actor_id": actor_id,
            "idempotency_key": key,
            "intents": [{"capability": capability, "parameters": parameters}],
        },
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["status"] == "completed", result
    return result["steps"][0]["result"]


def test_opt_in_generator_adds_a_separate_owned_plot_without_free_inputs():
    generator = ProceduralWorldGenerator()
    baseline = generator.generate(
        "same",
        {
            "location_count": 3,
            "faction_count": 2,
            "npcs_per_faction": 1,
            "resource_count": 1,
            "quest_count": 1,
        },
    )
    explicit_none = generator.generate(
        "same",
        {
            "location_count": 3,
            "faction_count": 2,
            "npcs_per_faction": 1,
            "resource_count": 1,
            "quest_count": 1,
        },
        starter_farm_profile=None,
    )
    assert explicit_none == baseline

    generated = generator.generate(
        "same",
        {
            "location_count": 3,
            "faction_count": 2,
            "npcs_per_faction": 1,
            "resource_count": 1,
            "quest_count": 1,
        },
        starter_farm_profile=new_game_starter_farm(),
    )
    payload = generated["payload"]
    assert generated["manifest"]["starter_farm_profile"] == {
        "contract": STARTER_FARM_PROFILE_VERSION
    }
    assert (
        len(payload["resource_nodes"]) == len(baseline["payload"]["resource_nodes"]) + 1
    )
    assert (
        len(payload["economy_extractors"])
        == len(baseline["payload"]["economy_extractors"]) + 1
    )

    plot = next(
        row
        for row in payload["resource_nodes"]
        if row["id"] == "bootstrap__resource_starter_farm"
    )
    extractor = next(
        row
        for row in payload["economy_extractors"]
        if row["resource_node_id"] == plot["id"]
    )
    assert (plot["qty"], plot["regen_per_day"]) == (0.0, 0.0)
    assert plot["season_mult"] == {"winter": 0.7, "summer": 1.2}
    legacy = generator.generate("same", {
        "location_count": 3, "faction_count": 2, "npcs_per_faction": 1,
        "resource_count": 1, "quest_count": 1,
    }, starter_farm_profile={"contract": "WE-STARTER-FARM-1.0"})
    assert next(node for node in legacy["payload"]["resource_nodes"] if node["id"] == plot["id"])["season_mult"] == {}
    assert plot["metadata"]["farm_public_action_enabled"] is True
    assert plot["metadata"][CROP_PROFILE_KEY]["growth_minutes"] == 7 * 24 * 60
    assert (extractor["owner_kind"], extractor["owner_id"]) == (
        "character",
        "bootstrap__character_start",
    )
    # The original location-owned food extractor remains intact.
    assert any(
        row["owner_kind"] == "location" and row["resource_node_id"] != plot["id"]
        for row in payload["economy_extractors"]
    )
    water_id = "bootstrap__item_water"
    assert any(row["id"] == water_id for row in payload["items"])
    assert any(
        row["item_id"] == water_id and row["owner_kind"] == "location"
        for row in payload["economy_inventories"]
    )
    assert not any(
        row["owner_kind"] == "character"
        and row["item_id"] in {water_id, "bootstrap__item_grain"}
        for row in payload["economy_inventories"]
    )


def test_authoring_rejects_invalid_crop_profiles_and_accepts_staged_item_refs(tmp_path):
    profile = starter_crop_profile(seed_item_id="seed", water_item_id="water")
    with pytest.raises(ValueError, match="CROP_PROFILE_REGEN_MUST_BE_ZERO"):
        CropLifecycleKernel.normalize_profile(
            profile, regen_per_day=float("nan"), qty_max=20.0
        )
    base_payload = {
        "items": [
            {"id": "grain", "name": "Grain"},
            {"id": "seed", "name": "Seed"},
            {"id": "water", "name": "Water"},
        ],
        "locations": [{"id": "farm", "name": "Farm"}],
        "resource_nodes": [
            {
                "id": "plot",
                "location_id": "farm",
                "item_id": "grain",
                "qty": 0.0,
                "qty_max": 20.0,
                "regen_per_day": 0.0,
                "metadata": {CROP_PROFILE_KEY: profile},
            }
        ],
    }

    valid_engine = WorldEngine(tmp_path / "valid.sqlite3")
    valid_engine.ensure_campaign("c", "Valid")
    AuthoringKernel(valid_engine).stage("c", "valid", base_payload)
    assert AuthoringKernel(valid_engine).validate("c", "valid")["valid"] is True

    mutations = {
        "shape": lambda value: value["resource_nodes"][0]["metadata"][
            CROP_PROFILE_KEY
        ].pop("water_qty"),
        "regen": lambda value: value["resource_nodes"][0].update(regen_per_day=1.0),
        "missing_ref": lambda value: value["resource_nodes"][0]["metadata"][
            CROP_PROFILE_KEY
        ].update(water_item_id="missing-water"),
    }
    for name, mutate in mutations.items():
        engine = WorldEngine(tmp_path / f"{name}.sqlite3")
        engine.ensure_campaign("c", name)
        payload = copy.deepcopy(base_payload)
        mutate(payload)
        kernel = AuthoringKernel(engine)
        kernel.stage("c", name, payload)
        result = kernel.validate("c", name)
        assert result["valid"] is False, (name, result)
        assert any(CROP_PROFILE_KEY in row["path"] for row in result["errors"]), result


def test_public_bootstrap_discovers_buys_and_starts_the_opt_in_crop_cycle(
    tmp_path, monkeypatch
):
    engine = WorldEngine(tmp_path / "starter-farm-http.sqlite3")
    monkeypatch.setattr(api, "engine", engine)
    monkeypatch.setattr(api, "_pbem_policy_enabled", lambda: False)
    key = "isolated-starter-farm-key-not-a-real-credential"
    monkeypatch.setenv("WORLD_ENGINE_API_KEY", key)

    with TestClient(api.app) as client:
        client.headers["Authorization"] = f"Bearer {key}"
        created = client.post(
            "/api/turn",
            json={
                "mode": "new_game",
                "save_name": "Farm QA",
                "idempotency_key": "farm-slot",
            },
        )
        assert created.status_code == 200, created.text
        slot = created.json()
        boot = client.post(
            "/api/turn",
            json={
                "mode": "bootstrap",
                "campaign_id": slot["campaign_id"],
                "save_slot_id": slot["save_slot_id"],
                "campaign_setup": _setup(enabled=True),
            },
        )
        assert boot.status_code == 200, boot.text
        ready = boot.json()
        assert ready["status"] == "ready"
        campaign_id, actor_id = ready["campaign_id"], ready["actor_id"]

        scene = client.post("/api/turn", json=ready["next_request"])
        assert scene.status_code == 200, scene.text
        public_context = scene.json()["context_packet"]["context"]
        player_scene = next(
            row["payload"]
            for tier in public_context.values()
            for row in tier
            if row["item_id"] == f"player_scene:character:{actor_id}"
        )
        market_options = [
            row
            for row in player_scene["services"]
            if row.get("authority") == "public_economy_market"
            and row.get("available") is True
        ]
        assert market_options
        market_id = market_options[0]["id"]

        browsed = _turn(
            client,
            campaign_id,
            actor_id,
            "economy.interact",
            {"action": "browse", "market_id": market_id},
            "browse-starter-inputs",
        )
        quote_ids = {row["item_id"] for row in browsed["quotes"]}
        seed_item_id = next(
            item_id for item_id in quote_ids if item_id.endswith("__item_grain")
        )
        water_item_id = next(
            item_id for item_id in quote_ids if item_id.endswith("__item_water")
        )

        catalog = client.post(
            "/api/turn", json={"campaign_id": campaign_id, "mode": "capabilities"}
        )
        assert catalog.status_code == 200, catalog.text
        advertised = {row["capability_id"] for row in catalog.json()["capabilities"]}
        assert {"economy.interact", "player.farming.interact"} <= advertised

        status = _turn(
            client,
            campaign_id,
            actor_id,
            "player.farming.interact",
            {"action": "status"},
            "farm-status",
        )
        assert len(status["extractors"]) == 1
        extractor_id = status["extractors"][0]["id"]
        assert status["extractors"][0]["available_actions"] == ["prepare_soil", "pause"]

        with engine._db() as db:
            owned_inputs = db.execute(
                """SELECT item_id,qty FROM inventories WHERE campaign_id=?
                     AND owner_kind='character' AND owner_id=?
                     AND item_id IN ('farmqa__item_grain','farmqa__item_water')""",
                (campaign_id, actor_id),
            ).fetchall()
        assert owned_inputs == []

        for item_id, qty, purchase_key in (
            (seed_item_id, 1.0, "buy-seed"),
            (water_item_id, 2.0, "buy-water"),
        ):
            bought = _turn(
                client,
                campaign_id,
                actor_id,
                "economy.interact",
                {
                    "action": "buy",
                    "market_id": market_id,
                    "item_id": item_id,
                    "qty": qty,
                    "reason": "starter farm inputs",
                },
                purchase_key,
            )
            assert bought["action"] == "buy"

        prepared = _turn(
            client,
            campaign_id,
            actor_id,
            "player.farming.interact",
            {"action": "prepare_soil", "extractor_id": extractor_id},
            "prepare",
        )
        assert prepared["crop"]["phase"] == "prepared"
        planted = _turn(
            client,
            campaign_id,
            actor_id,
            "player.farming.interact",
            {"action": "plant", "extractor_id": extractor_id},
            "plant",
        )
        assert planted["crop"]["phase"] == "planted"
        irrigated = _turn(
            client,
            campaign_id,
            actor_id,
            "player.farming.interact",
            {"action": "irrigate", "extractor_id": extractor_id},
            "irrigate",
        )
        assert irrigated["crop"]["watered_qty"] == 2.0
        assert irrigated["crop"]["ready_to_harvest"] is False

        with engine._db() as db:
            remaining = {
                row["item_id"]: float(row["qty"])
                for row in db.execute(
                    """SELECT item_id,qty FROM inventories WHERE campaign_id=?
                         AND owner_kind='character' AND owner_id=?
                         AND item_id IN ('farmqa__item_grain','farmqa__item_water')""",
                    (campaign_id, actor_id),
                )
            }
        assert remaining == {"farmqa__item_grain": 0.0, "farmqa__item_water": 0.0}

        from datetime import datetime, timedelta
        maturity = datetime.fromisoformat(planted["crop"]["matures_world_time"])
        start = datetime.fromisoformat(planted["world_time"])
        assert maturity - start == timedelta(days=10)  # January, local winter at 0.7
        first_ready_day = (maturity - datetime.fromisoformat(irrigated["world_time"]) + timedelta(days=1, microseconds=-1)) // timedelta(days=1)
        for day in range(1, first_ready_day + 1):
            _turn(
                client,
                campaign_id,
                actor_id,
                "world.advance",
                {"minutes": 24 * 60},
                f"grow-day-{day}",
            )
            growing = _turn(
                client,
                campaign_id,
                actor_id,
                "player.farming.interact",
                {"action": "status"},
                f"growth-status-{day}",
            )["extractors"][0]
            assert growing["qty"] == 0.0
            assert growing["crop"]["yield_materialized"] is False
            assert growing["crop"]["ready_to_harvest"] is (day == first_ready_day)
            with engine._db() as db:
                crop_inventory = db.execute(
                    """SELECT qty FROM inventories WHERE campaign_id=?
                         AND owner_kind='character' AND owner_id=? AND item_id=?""",
                    (campaign_id, actor_id, seed_item_id),
                ).fetchone()
            assert crop_inventory is not None
            assert float(crop_inventory["qty"]) == 0.0

        # The winter plot is exposed to hourly hazards. Compare the harvest
        # against the damage reported before extraction, including after reopen.
        lost = growing["crop"]["lost_qty"]
        assert 0 <= lost <= 4.75 and bool(lost) == bool(growing["crop"]["hazards"])
        expected_harvest = 5.0 - lost
        print("Winter crop", growing["crop"]["hazards"], "lost", lost, "net", expected_harvest)
        harvested = _turn(
            client,
            campaign_id,
            actor_id,
            "player.farming.interact",
            {"action": "harvest", "extractor_id": extractor_id},
            "starter-harvest",
        )
        assert harvested["duration_minutes"] == 60
        assert harvested["extraction"]["extractor_id"] == extractor_id
        assert harvested["extraction"]["qty"] == pytest.approx(expected_harvest)
        assert harvested["inventory_after"] == pytest.approx(expected_harvest)
        assert harvested["stock_after"] == 0.0
        assert harvested["crop"]["phase"] == "fallow"

        # Reopen the same save, then complete the remaining days of a
        # 30-day horizon.  Each public wait stays within the one-day boundary.
        reopened = WorldEngine(engine.db_path)
        monkeypatch.setattr(api, "engine", reopened)
        with TestClient(api.app) as reopened_client:
            reopened_client.headers["Authorization"] = f"Bearer {key}"
            for day in range(first_ready_day + 1, 31):
                _turn(
                    reopened_client,
                    campaign_id,
                    actor_id,
                    "world.advance",
                    {"minutes": 24 * 60},
                    f"idle-day-{day}",
                )
            final_plot = _turn(
                reopened_client,
                campaign_id,
                actor_id,
                "player.farming.interact",
                {"action": "status"},
                "final-farm-status",
            )["extractors"][0]
            assert final_plot["id"] == extractor_id
            assert final_plot["qty"] == 0.0
            assert final_plot["crop"]["phase"] == "fallow"
            assert final_plot["crop"]["ready_to_harvest"] is False
        with reopened._db() as db:
            final_inventory = db.execute(
                """SELECT qty FROM inventories WHERE campaign_id=?
                     AND owner_kind='character' AND owner_id=? AND item_id=?""",
                (campaign_id, actor_id, seed_item_id),
            ).fetchone()
        assert final_inventory is not None
        assert float(final_inventory["qty"]) == pytest.approx(expected_harvest)


def test_default_false_bootstrap_cannot_retrofit_an_existing_save(
    tmp_path, monkeypatch
):
    engine = WorldEngine(tmp_path / "starter-farm-default-false.sqlite3")
    monkeypatch.setattr(api, "engine", engine)
    monkeypatch.setattr(api, "_pbem_policy_enabled", lambda: False)
    key = "isolated-default-false-key-not-a-real-credential"
    monkeypatch.setenv("WORLD_ENGINE_API_KEY", key)

    with TestClient(api.app) as client:
        client.headers["Authorization"] = f"Bearer {key}"
        created = client.post(
            "/api/turn",
            json={
                "mode": "new_game",
                "save_name": "No Starter Farm QA",
                "idempotency_key": "no-farm-slot",
            },
        )
        assert created.status_code == 200, created.text
        slot = created.json()
        request = {
            "mode": "bootstrap",
            "campaign_id": slot["campaign_id"],
            "save_slot_id": slot["save_slot_id"],
            "campaign_setup": _setup(enabled=False),
        }
        boot = client.post("/api/turn", json=request)
        assert boot.status_code == 200, boot.text
        assert boot.json()["status"] == "ready"

        toggled = copy.deepcopy(request)
        toggled["campaign_setup"]["enable_starter_farm"] = True
        denied = client.post("/api/turn", json=toggled)
        assert denied.status_code == 409, denied.text

        with engine._db() as db:
            assert (
                db.execute(
                    """SELECT COUNT(*) FROM resource_nodes
                       WHERE campaign_id=? AND id LIKE '%__resource_starter_farm'""",
                    (slot["campaign_id"],),
                ).fetchone()[0]
                == 0
            )
            assert (
                db.execute(
                    """SELECT COUNT(*) FROM economy_extractors
                       WHERE campaign_id=? AND id LIKE '%__extractor_starter_farm'""",
                    (slot["campaign_id"],),
                ).fetchone()[0]
                == 0
            )
