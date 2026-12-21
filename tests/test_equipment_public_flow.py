"""Bound-player HTTP equipment workflow; trusted setup is not player authority."""

import importlib
import json
from datetime import datetime, timedelta

from world_engine import WorldEngine
from world_engine.equipment import EquipmentKernel
from world_engine.item_policies import ItemPolicyKernel


def test_public_equipment_plan_execute_replay_and_reuse(tmp_path, monkeypatch, record_property):
    monkeypatch.setenv("WORLD_ENGINE_DB", str(tmp_path / "ambient.sqlite3"))
    monkeypatch.setenv("WORLD_ENGINE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("WORLD_ENGINE_API_KEY", "isolated-equipment-public-test-key")
    api = importlib.import_module("app")
    from fastapi.testclient import TestClient

    engine = WorldEngine(tmp_path / "equipment-public.sqlite3")
    monkeypatch.setattr(api, "engine", engine)
    slot = engine.create_save_slot("Equipment", campaign_id_hint="c", idempotency_key="slot")
    engine.upsert_location("c", "home", "Home")
    engine.upsert_character("c", "hero", "Hero", location="home", hp=8, max_hp=8)
    engine.bind_save_slot_character(slot["slot_id"], "hero")
    ItemPolicyKernel(engine).configure_actor_profile(
        "c", "character", "hero", body_tags=["humanoid"],
        slot_capacities={"hands": 2}, manipulators={"hand": 2},
        diet={"accepted_item_tags": ["food"]},
    )
    engine.save_item_def("c", "sword", "Sword", tags=["weapon"])
    engine.set_inventory_item("c", "character", "hero", "sword", 1)
    equipment = EquipmentKernel(engine)
    equipment.define_item_profile("c", "sword", slot_requirements={"hands": 1})
    headers = {"Authorization": "Bearer isolated-equipment-public-test-key"}

    def dump():
        with engine._db() as db:
            # The compiler may refresh its derived search index and append
            # diagnostic receipts. Those are not authoritative game state.
            audit_tables = ("context_compile_items", "context_compile_receipts",
                            "context_index_state", "we4_context_compilations",
                            "we4_entities", "we4_relations")
            return tuple(line for line in db.iterdump() if not (
                any(line.startswith(f'INSERT INTO "{table}"') for table in audit_tables)
                or line.startswith('INSERT INTO "knowledge_fts')
            ))

    def authoritative_state():
        """The plan receipt is allowed; game time, stock, units, and rules are not."""

        tables = (
            "campaigns",
            "inventories",
            "equipment_units",
            "equipment_receipts",
            "equipment_maintenance_jobs",
            "equipment_material_reservations",
            "equipment_rule_resource_reservations",
            "rule_resources",
            "mechanism_execution_receipts",
            "events",
        )
        with engine._db() as db:
            return {
                table: tuple(
                    tuple(row)
                    for row in db.execute(f"SELECT * FROM {table} ORDER BY rowid")
                )
                for table in tables
            }

    def request(mode, parameters, key=None):
        body = {
            "campaign_id": "c", "mode": mode,
            "actor_kind": "character", "actor_id": "hero",
            "intents": [{"capability": "equipment.interact", "parameters": parameters}],
        }
        if key:
            body.update(expected_revision=engine.get_campaign("c")["revision"], idempotency_key=key)
        return body

    with TestClient(api.app) as client:
        campaign_before_read = engine.get_campaign("c")
        context = client.post("/api/turn", headers=headers, json=request("context_only", {"action": "snapshot"}))
        assert context.status_code == 200, context.text
        assert engine.get_campaign("c") == campaign_before_read
        wire = json.dumps(context.json(), ensure_ascii=False, separators=(",", ":"))
        assert "sword" in wire and "can_equip" in wire
        record_property("equipment_whole_response_chars", len(wire))
        record_property("equipment_whole_response_utf8_bytes", len(wire.encode("utf-8")))
        # First observation initializes default presentation configuration. A
        # plan creates one auditable `planned` turn record, but cannot advance
        # time, spend resources, change inventory, or bind equipment.
        before = authoritative_state()
        with engine._db() as db:
            prior_turn_ids = {
                str(row["turn_id"])
                for row in db.execute(
                    "SELECT turn_id FROM we4_turn_records WHERE campaign_id='c'"
                )
            }
        planned = client.post("/api/turn", headers=headers, json=request("plan", {"action": "equip", "item_id": "sword"}))
        assert planned.status_code == 200, planned.text
        assert authoritative_state() == before, "Planning must not mutate authoritative game state"
        with engine._db() as db:
            planned_rows = [
                dict(row)
                for row in db.execute(
                    """SELECT turn_id,status,revision_before,revision_after,result_json
                       FROM we4_turn_records WHERE campaign_id='c'
                       ORDER BY created_at,turn_id"""
                )
                if str(row["turn_id"]) not in prior_turn_ids
            ]
        assert len(planned_rows) == 1
        assert planned_rows[0]["status"] == "planned"
        assert planned_rows[0]["revision_before"] == planned_rows[0]["revision_after"]

        initial_time = datetime.fromisoformat(engine.get_campaign("c")["world_time"])
        body = request("execute", {"action": "equip", "item_id": "sword"}, "equip-once")
        equipped = client.post("/api/turn", headers=headers, json=body)
        assert equipped.status_code == 200, equipped.text
        assert equipped.json()["status"] == "completed", equipped.text
        after_equip = dump()
        replay = client.post("/api/turn", headers=headers, json=body)
        assert replay.status_code == 200, replay.text
        assert dump() == after_equip, "Exact public replay must not consume time or create units"
        assert datetime.fromisoformat(engine.get_campaign("c")["world_time"]) - initial_time == timedelta(minutes=1)
        unit = equipment.snapshot("c", "character", "hero")["units"][0]
        unit_id = unit["unit_id"]

        unequipped = client.post("/api/turn", headers=headers, json=request("execute", {"action": "unequip", "unit_id": unit_id}, "unequip-once"))
        assert unequipped.status_code == 200 and unequipped.json()["status"] == "completed", unequipped.text
        option = next(row for row in equipment.snapshot("c", "character", "hero")["options"] if row["item_id"] == "sword")
        assert option["can_equip"] is True
        assert unit_id in option["equip_unit_ids"]
        reequipped = client.post("/api/turn", headers=headers, json=request("execute", {"action": "equip", "item_id": "sword", "unit_id": unit_id}, "reequip-once"))
        assert reequipped.status_code == 200 and reequipped.json()["status"] == "completed", reequipped.text
        assert [row["unit_id"] for row in equipment.snapshot("c", "character", "hero")["units"]] == [unit_id]
        before_forgery = dump()
        forged = client.post("/api/turn", headers=headers, json=request("execute", {"action": "equip", "item_id": "sword", "attack_bonus": 999}, "forged"))
        assert forged.status_code in (200, 400, 422), forged.text
        assert "ACTION_SCHEMA_INVALID" in forged.text, forged.text
        assert dump() == before_forgery
        reopened = WorldEngine(tmp_path / "equipment-public.sqlite3")
        assert EquipmentKernel(reopened).snapshot("c", "character", "hero")["units"][0]["unit_id"] == unit_id
