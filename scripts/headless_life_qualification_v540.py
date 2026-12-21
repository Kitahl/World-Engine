#!/usr/bin/env python3
"""Run an isolated, evidence-producing World Engine 5.4.0 life qualification.

The short campaign uses the authenticated ``resolveTurn`` HTTP surface. Trusted
controller access is limited to choosing generated IDs, one labelled combat
fixture, local save administration, and long-horizon simulation copies.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import random
import shutil
import subprocess
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

RELEASE = "5.4.0"
API_KEY = "headless-v540-private-test-key-0123456789"
ADMIN_KEY = "headless-v540-private-admin-key-0123456789"
NAMES = ("Ari Vale", "Bryn Alder", "Cora Fen", "Dain Marrow", "Elian Reed", "Fara Wren")
CONCEPTS = (
    "a level 1 courier trying to build an honest life",
    "a level 1 caravan guard seeking a place to belong",
    "a level 1 herbalist drawn onto the open road",
    "a level 1 dockhand with an inconvenient heroic streak",
)
KEY_TABLES = (
    "save_slots", "characters", "npcs", "events", "quests",
    "quest_runtime_instances", "economy_transactions", "population_cohorts",
    "incident_instances", "politics_claims", "politics_commitments",
    "agency_goals", "agency_plans", "rule_objects", "rule_activities",
    "rule_actor_objects",
)


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha(value: Any) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _json_safe(value: Any) -> Any:
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise AssertionError("non-finite number reached qualification output")
        return value
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return str(value)


def _write_json(path: Path, value: Any) -> None:
    path.write_text(json.dumps(_json_safe(value), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _select_playable_generated_quest(
    engine: Any,
    campaign_id: str,
    start_location: str,
    npc_rows: list[Any],
    quest_rows: list[Any],
) -> dict[str, Any] | None:
    """Choose one coherent generated contact -> destination quest.

    The qualification driver must follow a quest's own objective pair. Choosing
    the first local NPC and the first outgoing edge independently can combine
    objectives from different quests and report a false runtime failure.
    """
    npcs = {str(row["id"]): row for row in npc_rows}
    for quest in quest_rows:
        objectives = json.loads(str(quest["objectives_json"] or "[]"))
        contact = next(
            (
                str(item["target_id"])
                for item in objectives
                if item.get("target_kind") == "npc" and item.get("target_id")
            ),
            None,
        )
        destination = next(
            (
                str(item["target_id"])
                for item in objectives
                if item.get("target_kind") == "location" and item.get("target_id")
            ),
            None,
        )
        npc = npcs.get(contact or "")
        if not npc or str(npc["location"]) != start_location or not destination:
            continue
        route = engine.route_locations(campaign_id, start_location, destination)
        if route.get("reachable"):
            return {
                "quest_id": str(quest["id"]),
                "npc": npc,
                "destination": destination,
                "route": route,
            }
    return None


def _player_scene_from_context(result: dict[str, Any]) -> dict[str, Any] | None:
    """Return the controlled actor's bounded public scene projection."""
    context = (result.get("context_packet") or {}).get("context") or {}
    for tier in ("HOT", "WARM", "COLD", "ARCHIVE"):
        for item in context.get(tier, []):
            if isinstance(item, dict) and item.get("kind") == "player_scene":
                payload = item.get("payload")
                return payload if isinstance(payload, dict) else None
    return None


def _configure(db_path: Path) -> None:
    data_dir = db_path.parent.resolve()
    os.environ["WORLD_ENGINE_DATA_DIR"] = str(data_dir)
    os.environ["WORLD_ENGINE_DB"] = str(db_path.resolve())
    os.environ["WORLD_ENGINE_API_KEY"] = API_KEY
    os.environ["WORLD_ENGINE_ADMIN_KEY"] = ADMIN_KEY


def _resume_probe(db_path: Path, slot_id: str) -> int:
    _configure(db_path)
    from fastapi.testclient import TestClient
    import app as api

    with TestClient(api.app) as client:
        response = client.post(
            "/api/turn",
            headers={"Authorization": f"Bearer {API_KEY}"},
            json={"mode": "resume", "save_slot_id": slot_id},
        )
        body = response.json()
        followup = client.post(
            "/api/turn",
            headers={"Authorization": f"Bearer {API_KEY}"},
            json={
                "mode": "context_only",
                "campaign_id": body.get("campaign_id", "default"),
                "actor_kind": "character",
                "actor_id": body.get("actor_id"),
                "player_text": "I resume my saved adventure.",
            },
        )
    print(json.dumps({
        "status_code": response.status_code,
        "body": body,
        "followup_status_code": followup.status_code,
        "followup": followup.json(),
    }))
    return 0 if response.status_code == 200 and followup.status_code == 200 else 1


def _db_metrics(engine: Any, campaign_id: str) -> dict[str, Any]:
    with engine._db() as db:
        present = {str(row["name"]) for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        counts = {
            table: int(db.execute(f"SELECT COUNT(*) FROM {table} WHERE campaign_id=?", (campaign_id,)).fetchone()[0])
            for table in KEY_TABLES if table in present
        }
        integrity = str(db.execute("PRAGMA integrity_check").fetchone()[0])
        foreign_keys = [tuple(row) for row in db.execute("PRAGMA foreign_key_check").fetchall()]
        negative = {
            "cohort_count": int(db.execute("SELECT COUNT(*) FROM population_cohorts WHERE campaign_id=? AND count<0", (campaign_id,)).fetchone()[0]) if "population_cohorts" in present else 0,
            "inventory_qty": int(db.execute("SELECT COUNT(*) FROM inventories WHERE campaign_id=? AND qty<0", (campaign_id,)).fetchone()[0]) if "inventories" in present else 0,
            "character_hp_bounds": int(db.execute("SELECT COUNT(*) FROM characters WHERE campaign_id=? AND (hp<0 OR max_hp<0 OR hp>max_hp)", (campaign_id,)).fetchone()[0]) if "characters" in present else 0,
            "npc_hp_bounds": int(db.execute("SELECT COUNT(*) FROM npcs WHERE campaign_id=? AND (hp<0 OR max_hp<0 OR hp>max_hp)", (campaign_id,)).fetchone()[0]) if "npcs" in present else 0,
            "market_item_bounds": int(db.execute("SELECT COUNT(*) FROM economy_market_items WHERE campaign_id=? AND (target_stock<0 OR reorder_point<0 OR demand_per_day<0 OR floor_mult<=0 OR ceiling_mult<floor_mult)", (campaign_id,)).fetchone()[0]) if "economy_market_items" in present else 0,
            "settlement_capacity_bounds": int(db.execute("SELECT COUNT(*) FROM settlement_profiles WHERE campaign_id=? AND (housing_capacity<0 OR water_capacity<0)", (campaign_id,)).fetchone()[0]) if "settlement_profiles" in present else 0,
            "nonfinite_balances": int(db.execute("SELECT COUNT(*) FROM owner_balances WHERE campaign_id=? AND (amount IS NULL OR abs(amount)>1.0e100)", (campaign_id,)).fetchone()[0]) if "owner_balances" in present else 0,
        }
        ecology_tables = sorted(table for table in present if any(token in table.casefold() for token in ("wildlife", "plant", "flora", "fauna")))
    return {
        "integrity": integrity,
        "foreign_key_errors": foreign_keys,
        "counts": counts,
        "negative_rows": negative,
        "dedicated_ecology_tables": ecology_tables,
        "file_bytes": engine.db_path.stat().st_size,
    }


def _projection_summary(engine: Any, campaign_id: str, actor_id: str) -> dict[str, Any]:
    from world_engine.desktop import DesktopProjectionKernel

    value = DesktopProjectionKernel(engine, campaign_id, actor_id).snapshot()
    _json_safe(value)
    economy = value.get("economy") or {}
    population = value.get("population") or {}
    politics = value.get("politics") or {}
    environment = value.get("environment") or {}
    return {
        "schema": value.get("schema"),
        "mode": value.get("mode"),
        "world_time": (value.get("campaign") or {}).get("world_time"),
        "player": value.get("player"),
        "location": value.get("location"),
        "quest_count": len(value.get("quests") or []),
        "executable_quest_count": len(value.get("executable_quests") or []),
        "known_npc_count": len(value.get("known_npcs") or []),
        "market_count": len(economy.get("markets") or []),
        "population": (population.get("settlement") or {}).get("population"),
        "claim_count": len(politics.get("claims") or []),
        "grievance_count": len(politics.get("grievances") or []),
        "environment_effect_count": len(environment.get("location_effects") or []),
        "projection_sha256": value.get("projection_sha256"),
        "full_projection_sha256": _sha(value),
    }


def _horizon_copy(source: Path, destination: Path, campaign_id: str, actor_id: str, days: int) -> dict[str, Any]:
    from world_engine import WorldEngine

    shutil.copy2(source, destination)
    engine = WorldEngine(destination)
    before = engine.get_campaign(campaign_id)
    started = time.perf_counter()
    result = engine.advance_world(
        campaign_id,
        days * 24 * 60,
        reason=f"headless qualification {days}-day horizon",
    )
    after = engine.get_campaign(campaign_id)
    return {
        "days": days,
        "elapsed_seconds": round(time.perf_counter() - started, 6),
        "before_world_time": before["world_time"],
        "after_world_time": after["world_time"],
        "revision_before": before["revision"],
        "revision_after": after["revision"],
        "simulation_keys": sorted((result.get("simulation") or {}).keys()),
        "simulation": result.get("simulation") or {},
        "projection": _projection_summary(engine, campaign_id, actor_id),
        "database": _db_metrics(engine, campaign_id),
    }


class Qualification:
    def __init__(self, output_dir: Path, seed: str, horizon_days: int) -> None:
        self.output_dir = output_dir
        self.seed = seed
        self.horizon_days = horizon_days
        self.db_path = output_dir / "headless_life.sqlite3"
        self.transcript: list[dict[str, Any]] = []
        self.checks: list[dict[str, Any]] = []
        self.story: list[str] = []
        self.started = time.perf_counter()

    def check(self, name: str, passed: bool, detail: Any = None) -> None:
        self.checks.append({"name": name, "passed": bool(passed), "detail": _json_safe(detail)})
        if not passed:
            raise AssertionError(f"qualification check failed: {name}: {detail}")

    def check_minutes(self, name: str, result: dict[str, Any], expected: int) -> None:
        entries = (result.get("action_time") or {}).get("entries") or []
        valid = False
        if len(entries) == 1:
            entry = entries[0]
            try:
                elapsed = int(
                    (datetime.fromisoformat(entry["world_time_after"])
                     - datetime.fromisoformat(entry["world_time_before"])).total_seconds()
                    // 60
                )
            except (KeyError, TypeError, ValueError):
                elapsed = -1
            valid = (
                entry.get("planned_minutes") == expected
                and entry.get("applied_minutes") == expected
                and elapsed == expected
            )
        self.check(name, valid, entries)

    def request(self, client: Any, label: str, payload: dict[str, Any], expected: int = 200) -> dict[str, Any]:
        started = time.perf_counter()
        response = client.post("/api/turn", headers={"Authorization": f"Bearer {API_KEY}"}, json=payload)
        body = response.json()
        self.transcript.append({
            "label": label,
            "request": payload,
            "status_code": response.status_code,
            "elapsed_seconds": round(time.perf_counter() - started, 6),
            "response": body,
        })
        self.check(f"http:{label}", response.status_code == expected, body)
        return body

    def turn(self, client: Any, label: str, campaign_id: str, actor_id: str,
             player_text: str, intents: list[dict[str, Any]], *, expected: int = 200) -> dict[str, Any]:
        return self.request(client, label, {
            "mode": "execute",
            "campaign_id": campaign_id,
            "actor_kind": "character",
            "actor_id": actor_id,
            "player_text": player_text,
            "intents": intents,
            "idempotency_key": f"v540-life-{label}",
        }, expected=expected)

    def run(self) -> dict[str, Any]:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        if self.db_path.exists():
            raise FileExistsError(f"qualification database already exists: {self.db_path}")
        _configure(self.db_path)

        from fastapi.testclient import TestClient
        import app as api

        rng = random.Random(self.seed)
        player_name = rng.choice(NAMES)
        player_concept = rng.choice(CONCEPTS)
        namespace = "life_" + hashlib.sha256(self.seed.encode("utf-8")).hexdigest()[:8]
        save_name = f"Life of {player_name}"

        with TestClient(api.app) as client:
            empty = self.request(client, "campaigns-empty", {"mode": "campaigns"})
            self.check("fresh store has no saves", empty["saves"]["count"] == 0, empty["saves"])

            create_payload = {
                "mode": "new_game",
                "save_name": save_name,
                "idempotency_key": "v540-life-create-main",
            }
            created = self.request(client, "new-game", create_payload)
            replay = self.request(client, "new-game-retry", create_payload)
            slot_id = str(created["save_slot_id"])
            campaign_id = str(created["campaign_id"])
            self.check(
                "new game retry is idempotent",
                replay["save_slot_id"] == slot_id and replay["save"].get("idempotent_replay") is True,
            )

            boot = self.request(client, "bootstrap", {
                "mode": "bootstrap",
                "save_slot_id": slot_id,
                "campaign_setup": {
                    "seed": self.seed,
                    "namespace": namespace,
                    "title": "The Amber Roads",
                    "premise": "A newcomer tries to build a life while roads, markets, weather, and factions keep moving.",
                    "tone": "grounded fantasy adventure",
                    "magic": "rare but real",
                    "player_name": player_name,
                    "player_concept": player_concept,
                    "config": {
                        "location_count": 4,
                        "faction_count": 2,
                        "npcs_per_faction": 2,
                        "resource_count": 3,
                        "quest_count": 2,
                    },
                },
            })
            actor_id = str(boot["actor_id"])
            start_location = str(boot["location_id"])
            actor = api.engine.get_character(campaign_id, actor_id)
            self.check("generated character is level 1", actor["level"] == 1, actor)
            self.check(
                "generated character bound to save",
                api.engine.resume_save_slot(slot_id, touch=False)["active_character"]["id"] == actor_id,
            )

            # Controller reads IDs only to phrase legal public player actions.
            with api.engine._db() as db:
                npc_rows = db.execute(
                    "SELECT id,name,location FROM npcs WHERE campaign_id=? ORDER BY id", (campaign_id,)
                ).fetchall()
                quest_rows = db.execute(
                    "SELECT id,title,status,objectives_json FROM quests WHERE campaign_id=? ORDER BY id", (campaign_id,)
                ).fetchall()
                market_row = db.execute(
                    """SELECT m.id AS market_id,mi.item_id
                       FROM economy_markets m JOIN economy_market_items mi
                         ON mi.campaign_id=m.campaign_id AND mi.market_id=m.id
                       WHERE m.campaign_id=? AND m.location_id=? AND m.visibility='public'
                       ORDER BY m.id,mi.item_id LIMIT 1""", (campaign_id, start_location)
                ).fetchone()
            links = api.engine.get_location_links(campaign_id, start_location)
            self.check("generated world has a route", bool(links), links)
            self.check("generated world has quests", bool(quest_rows), [dict(row) for row in quest_rows])
            quest_plan = _select_playable_generated_quest(
                api.engine, campaign_id, start_location, list(npc_rows), list(quest_rows)
            )
            self.check(
                "generated world has a coherent playable quest route",
                quest_plan is not None,
                {"start_location": start_location, "npcs": [dict(row) for row in npc_rows],
                 "quests": [dict(row) for row in quest_rows], "links": links},
            )
            assert quest_plan is not None
            local_npc = quest_plan["npc"]
            destination = str(quest_plan["destination"])
            quest_route = dict(quest_plan["route"])
            with api.engine._db() as db:
                runtime = db.execute(
                    "SELECT bindings_json FROM quest_runtime_instances "
                    "WHERE campaign_id=? AND quest_id=?",
                    (campaign_id, quest_plan["quest_id"]),
                ).fetchone()
                contact_node = db.execute(
                    "SELECT status FROM quest_nodes WHERE campaign_id=? "
                    "AND quest_id=? AND id='contact'",
                    (campaign_id, quest_plan["quest_id"]),
                ).fetchone()
            bindings = json.loads(str(runtime["bindings_json"])) if runtime else {}
            self.check(
                "quest display objectives match the active executable graph",
                runtime is not None
                and contact_node is not None
                and str(contact_node["status"]) == "active"
                and str((bindings.get("contact") or {}).get("id")) == str(local_npc["id"])
                and str((bindings.get("place") or {}).get("id")) == destination,
                {"quest_plan": quest_plan, "bindings": bindings,
                 "contact_status": contact_node["status"] if contact_node else None},
            )
            self.check("generated start has a public market", market_row is not None, dict(market_row) if market_row else None)

            secret = "V540_PRIVATE_CANARY_" + hashlib.sha256(self.seed.encode()).hexdigest()[:12]
            api.engine.commit_event(
                campaign_id, "gm_private_qualification_note", secret,
                sensitivity="SECRET", scope_type="GM",
            )
            context = self.request(client, "observe", {
                "mode": "context_only",
                "campaign_id": campaign_id,
                "actor_kind": "character",
                "actor_id": actor_id,
                "player_text": "I look around and get my bearings.",
                "max_context_chars": 14000,
            })
            self.check("private event absent from public context", secret not in _canonical(context))

            population = self.turn(
                client, "population", campaign_id, actor_id, "What is this settlement like?",
                [{"intent_id": "population", "type": "population", "parameters": {}}],
            )
            self.check("population inspection completed", population["status"] == "completed", population)
            population_result = population["steps"][0]["result"]
            settlement = population_result.get("settlement") or {}
            self.check(
                "population inspection returned player-safe local demographics",
                population_result.get("location_id") == start_location
                and settlement.get("presentation_version") == "WE-POPULATION-PUBLIC-2.0"
                and bool(settlement.get("demographics"))
                and bool(settlement.get("epistemic_basis"))
                and "population" not in settlement and "cohorts" not in settlement
                and all("count" not in row for row in settlement["demographics"]),
                population_result,
            )

            market_id = str(market_row["market_id"])
            item_id = str(market_row["item_id"])
            market = self.turn(
                client, "market", campaign_id, actor_id, "I browse the local market.",
                [{"intent_id": "market", "type": "market", "parameters": {"market_id": market_id}}],
            )
            self.check("market inspection completed", market["status"] == "completed", market)
            market_result = market["steps"][0]["result"]
            quote_before = next(
                quote for quote in market_result.get("quotes", [])
                if str(quote.get("market_id")) == market_id and str(quote.get("item_id")) == item_id
            )
            bought = self.turn(
                client, "buy", campaign_id, actor_id, "I buy one useful local good.",
                [{"intent_id": "buy", "type": "buy", "parameters": {"market_id": market_id, "item_id": item_id, "qty": 1}}],
            )
            self.check("market purchase completed", bought["status"] == "completed", bought)
            buy_result = bought["steps"][0]["result"]
            with api.engine._db() as db:
                transaction_count = int(db.execute(
                    "SELECT COUNT(*) FROM economy_transactions WHERE campaign_id=? AND actor_kind='character' AND actor_id=? AND item_id=?",
                    (campaign_id, actor_id, item_id),
                ).fetchone()[0])
            self.check(
                "purchase changed stock and recorded a transaction",
                float(buy_result.get("actor_stock", 0)) >= 1
                and float(buy_result.get("market_stock", math.inf)) < float(quote_before["stock"])
                and float(buy_result.get("actor_balance", -1)) >= 0
                and transaction_count == 1,
                {"before": quote_before, "after": buy_result, "transactions": transaction_count},
            )
            self.check_minutes("purchase applied standard ten-minute baseline", bought, 10)

            dialogue = self.turn(
                client, "dialogue", campaign_id, actor_id, "I ask a local about work and the road ahead.",
                [{"intent_id": "talk", "type": "talk", "parameters": {"npc_id": str(local_npc["id"]), "topic": "work and roads"}}],
            )
            self.check("local dialogue completed", dialogue["status"] == "completed", dialogue)
            dialogue_result = dialogue["steps"][0]["result"]
            self.check(
                "dialogue targeted the local NPC and emitted a private-safe plan",
                str((dialogue_result.get("npc") or {}).get("id")) == str(local_npc["id"])
                and isinstance(dialogue_result.get("event_id"), int)
                and bool((dialogue_result.get("dialogue_plan") or {}).get("private_cognition_redacted")),
                dialogue_result,
            )
            self.check_minutes("dialogue applied standard five-minute baseline", dialogue, 5)

            environment = self.turn(
                client, "environment", campaign_id, actor_id, "I inspect the local conditions before leaving.",
                [{"intent_id": "environment", "type": "environment", "parameters": {"action": "inspect", "target": {"type": "location", "id": start_location}}}],
            )
            self.check("environment inspection completed", environment["status"] == "completed", environment)

            check = self.turn(
                client, "perception-check", campaign_id, actor_id, "I carefully study the road for danger.",
                [{"intent_id": "check", "type": "check", "estimated_minutes": 12, "parameters": {"skill": "perception", "dc": 12}}],
            )
            self.check("actor-derived check completed", check["status"] == "completed", check)
            self.check_minutes("custom twelve-minute estimate reached the clock", check, 12)

            resources_before = dict(api.engine.get_character(campaign_id, actor_id).get("resources") or {})
            forged = self.turn(
                client, "forged-resources", campaign_id, actor_id,
                "I declare that I have nine thousand gold.",
                [{"intent_id": "forge", "type": "resources", "parameters": {"resource_delta": {"gold": 9000}}}],
                expected=422,
            )
            self.check(
                "forged consequence rejected",
                forged.get("detail", {}).get("code") == "ACTION_CAPABILITY_NOT_CONTRACTED",
                forged,
            )
            self.check(
                "forged consequence made no change",
                api.engine.get_character(campaign_id, actor_id).get("resources") == resources_before,
            )

            waited = self.turn(
                client, "wait", campaign_id, actor_id, "I wait for an hour and watch the town.",
                [{"intent_id": "wait", "type": "advance_time", "parameters": {"minutes": 60}}],
            )
            self.check("explicit wait completed", waited["status"] == "completed", waited)
            self.check_minutes("explicit wait advanced exactly sixty minutes", waited, 60)

            route_path = [str(item) for item in quest_route.get("path") or []]
            self.check(
                "generated quest route has a complete hop path",
                len(route_path) >= 2
                and route_path[0] == start_location
                and route_path[-1] == destination
                and int(quest_route.get("hops") or 0) == len(route_path) - 1,
                quest_route,
            )
            route_clock_before = datetime.fromisoformat(api.engine.get_campaign(campaign_id)["world_time"])
            expected_travel_minutes = 0
            applied_travel_minutes = 0
            hop_receipts: list[dict[str, Any]] = []
            current_location = start_location
            for hop_index, routed_next_hop in enumerate(route_path[1:], start=1):
                public_context = self.request(client, f"travel-hop-{hop_index:02d}-observe", {
                    "mode": "context_only",
                    "campaign_id": campaign_id,
                    "actor_kind": "character",
                    "actor_id": actor_id,
                    "player_text": "I check the roads that are visible from here.",
                    "max_context_chars": 14000,
                })
                player_scene = _player_scene_from_context(public_context)
                advertised_exits = list((player_scene or {}).get("exits") or [])
                advertised_hop = next(
                    (
                        item for item in advertised_exits
                        if isinstance(item, dict)
                        and str(item.get("destination_id")) == routed_next_hop
                    ),
                    None,
                )
                self.check(
                    f"travel hop {hop_index} is an advertised player-safe exit",
                    player_scene is not None
                    and player_scene.get("contract_version") == "WE-PLAYER-SCENE-1.0"
                    and str(player_scene.get("location_id")) == current_location
                    and advertised_hop is not None,
                    {
                        "current_location": current_location,
                        "routed_next_hop": routed_next_hop,
                        "player_scene": player_scene,
                    },
                )
                assert advertised_hop is not None
                public_destination = str(advertised_hop["destination_id"])
                hop_minutes = math.ceil(float(advertised_hop["travel_hours"]) * 60)
                travel = self.turn(
                    client, f"travel-hop-{hop_index:02d}", campaign_id, actor_id,
                    "I take the advertised road to the next settlement.",
                    [{
                        "intent_id": f"travel-hop-{hop_index:02d}",
                        "type": "move",
                        "parameters": {"destination": public_destination},
                    }],
                )
                self.check(f"routed travel hop {hop_index} completed", travel["status"] == "completed", travel)
                self.check(
                    f"travel hop {hop_index} persisted location",
                    api.engine.get_character(campaign_id, actor_id)["location"] == public_destination,
                )
                # Match the action-time contract exactly for every adjacent
                # public exit: partial minutes conservatively round upward.
                self.check_minutes(
                    f"travel hop {hop_index} used its advertised route duration",
                    travel,
                    hop_minutes,
                )
                entry = ((travel.get("action_time") or {}).get("entries") or [])[0]
                expected_travel_minutes += hop_minutes
                applied_travel_minutes += int(entry["applied_minutes"])
                hop_receipts.append({
                    "from": current_location,
                    "to": public_destination,
                    "advertised_travel_hours": advertised_hop["travel_hours"],
                    "rounded_minutes": hop_minutes,
                    "applied_minutes": entry["applied_minutes"],
                })
                current_location = public_destination

            route_clock_after = datetime.fromisoformat(api.engine.get_campaign(campaign_id)["world_time"])
            route_elapsed_minutes = int((route_clock_after - route_clock_before).total_seconds() // 60)
            self.check(
                "travel accumulated exact per-hop rounded route duration",
                current_location == destination
                and applied_travel_minutes == expected_travel_minutes
                and route_elapsed_minutes == expected_travel_minutes,
                {
                    "expected_minutes": expected_travel_minutes,
                    "applied_minutes": applied_travel_minutes,
                    "clock_elapsed_minutes": route_elapsed_minutes,
                    "hops": hop_receipts,
                },
            )
            self.check(
                "travel persisted final quest destination",
                api.engine.get_character(campaign_id, actor_id)["location"] == destination,
            )

            remote_dialogue = self.turn(
                client, "remote-dialogue-denied", campaign_id, actor_id,
                "I somehow speak to the person I left behind.",
                [{"intent_id": "remote", "type": "talk", "parameters": {"npc_id": str(local_npc["id"]), "topic": "impossible conversation"}}],
            )
            self.check(
                "remote dialogue rejected",
                remote_dialogue["status"] == "failed"
                and remote_dialogue["steps"][0]["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE",
                remote_dialogue,
            )

            # This is a controller-labelled fixture, not generated story state.
            dummy_id = namespace + "__training_dummy"
            api.engine.upsert_npc(
                campaign_id,
                dummy_id,
                "Qualification Training Dummy",
                hp=20,
                max_hp=20,
                ac=10,
                location=destination,
                importance="minor",
            )
            actor_rules = api.engine.get_actor_rules(campaign_id, "character", actor_id)
            activities = [
                activity
                for activity in actor_rules.get("activities", [])
                if activity.get("activity_type") == "attack"
            ]
            self.check("generated character owns a legal attack activity", bool(activities), actor_rules)
            activity_id = str(activities[0]["id"])

            combat_id = namespace + "__qualification_combat"
            combat = self.turn(
                client, "combat-start", campaign_id, actor_id,
                "I begin a controlled sparring test.",
                [{
                    "intent_id": "combat",
                    "type": "combat_start",
                    "parameters": {
                        "combat_id": combat_id,
                        "location": destination,
                        "participants": [
                            {"kind": "character", "id": actor_id},
                            {"kind": "npc", "id": dummy_id},
                        ],
                    },
                }],
            )
            self.check("combat start completed", combat["status"] == "completed", combat)
            # Controller-only sparring fixture: public players must not author
            # grids or teleport participants through combat-start parameters.
            api.engine.set_combat_position(campaign_id, combat_id, "character", actor_id, 1, 1)
            api.engine.set_combat_position(campaign_id, combat_id, "npc", dummy_id, 2, 1)
            current = api.engine.get_combat(campaign_id, combat_id).get("current_turn") or {}
            for index in range(3):
                if current.get("kind") == "character" and current.get("id") == actor_id:
                    break
                advanced = self.turn(
                    client, f"combat-next-{index + 1}", campaign_id, actor_id,
                    "Advance to the next combat turn.",
                    [{"intent_id": "next", "type": "combat_next", "parameters": {"combat_id": combat_id}}],
                )
                self.check(f"combat next {index + 1} completed", advanced["status"] == "completed", advanced)
                current = api.engine.get_combat(campaign_id, combat_id).get("current_turn") or {}
            self.check("controlled actor received a combat turn", current.get("id") == actor_id, current)

            strike = self.turn(
                client, "combat-strike", campaign_id, actor_id,
                "I make a basic controlled strike.",
                [{
                    "intent_id": "strike",
                    "type": "rules",
                    "parameters": {
                        "operation": "resolve_activity",
                        "payload": {
                            "activity_id": activity_id,
                            "combat_id": combat_id,
                            "targets": [{"kind": "npc", "id": dummy_id}],
                        },
                    },
                }],
            )
            self.check("owned starter strike resolved", strike["status"] == "completed", strike)
            strike_result = strike["steps"][0]["result"]
            strike_outcomes = strike_result.get("results") or []
            self.check(
                "starter strike spent an action and produced an authoritative target outcome",
                bool((strike_result.get("action_economy") or {}).get("spent"))
                and len(strike_outcomes) == 1
                and str((strike_outcomes[0].get("target") or {}).get("id")) == dummy_id
                and isinstance(strike_outcomes[0].get("hit"), bool),
                strike_result,
            )
            if strike_outcomes[0].get("hit"):
                damage = strike_outcomes[0].get("damage") or {}
                self.check(
                    "successful starter strike persisted target HP",
                    int(api.engine.get_npc(campaign_id, dummy_id)["hp"]) == int(damage.get("new_hp", -1))
                    and int(damage.get("applied_total", 0)) > 0,
                    damage,
                )
            ended = self.turn(
                client, "combat-end", campaign_id, actor_id, "I end the sparring test.",
                [{"intent_id": "end", "type": "combat_end", "parameters": {"combat_id": combat_id, "reason": "qualification spar complete"}}],
            )
            self.check("combat end completed", ended["status"] == "completed", ended)
            self.check(
                "combat persisted ended state",
                ended["steps"][0]["result"].get("status") == "ended"
                and api.engine.get_combat(campaign_id, combat_id).get("status") == "ended",
                ended["steps"][0]["result"],
            )

            with api.engine._db() as db:
                weather_before_rest = {
                    f"{row['scope_type']}:{row['scope_id']}": str(
                        row["generated_world_time"]
                    )
                    for row in db.execute(
                        "SELECT scope_type,scope_id,generated_world_time "
                        "FROM environment_weather WHERE campaign_id=?",
                        (campaign_id,),
                    ).fetchall()
                }
            rest = self.turn(
                client, "long-rest", campaign_id, actor_id, "I sleep for the night.",
                [{"intent_id": "rest", "type": "rules", "parameters": {"operation": "rest", "payload": {"rest_type": "long"}}}],
            )
            self.check("long rest completed", rest["status"] == "completed", rest)
            self.check_minutes("long rest advanced exactly eight hours", rest, 480)
            rest_simulation = (
                rest["steps"][0]["result"].get("world", {}).get("simulation", {})
            )
            with api.engine._db() as db:
                weather_after_rest = {
                    f"{row['scope_type']}:{row['scope_id']}": str(
                        row["generated_world_time"]
                    )
                    for row in db.execute(
                        "SELECT scope_type,scope_id,generated_world_time "
                        "FROM environment_weather WHERE campaign_id=?",
                        (campaign_id,),
                    ).fetchall()
                }
            self.check(
                "time advancement executed the environment weather worker",
                any(
                    weather_before_rest.get(key) != value
                    for key, value in weather_after_rest.items()
                ),
                {
                    "simulation": rest_simulation,
                    "weather_before": weather_before_rest,
                    "weather_after": weather_after_rest,
                },
            )

            second = self.request(client, "new-second-save", {
                "mode": "new_game",
                "save_name": "Unused Test Slot",
                "idempotency_key": "v540-life-create-second",
            })
            second_slot = str(second["save_slot_id"])
            self.check("second save is isolated", second["campaign_id"] != campaign_id)
            api.engine.set_save_slot_archived(second_slot, archived=True)
            hidden = self.request(client, "campaigns-after-archive", {"mode": "campaigns"})
            self.check("archived save hidden from normal list", hidden["saves"]["count"] == 1, hidden["saves"])
            api.engine.set_save_slot_archived(second_slot, archived=False)

            resumed = self.request(client, "resume-main", {"mode": "resume", "save_slot_id": slot_id})
            self.check(
                "resume selects correct character",
                resumed["actor_id"] == actor_id and resumed["campaign_id"] == campaign_id,
                resumed,
            )

            final_context = self.request(client, "final-observe", {
                "mode": "context_only",
                "campaign_id": campaign_id,
                "actor_kind": "character",
                "actor_id": actor_id,
                "player_text": "I reflect on the day.",
                "max_context_chars": 14000,
            })
            self.check("private event absent after full day", secret not in _canonical(final_context))

        # A fresh Python process proves persistence and import/startup isolation.
        probe = subprocess.run(
            [
                sys.executable,
                str(Path(__file__).resolve()),
                "--resume-probe",
                str(self.db_path),
                "--slot-id",
                slot_id,
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
            check=False,
        )
        probe_body = json.loads(probe.stdout.strip().splitlines()[-1]) if probe.stdout.strip() else {}
        self.check(
            "fresh-process resume succeeded",
            probe.returncode == 0
            and probe_body.get("body", {}).get("actor_id") == actor_id
            and probe_body.get("body", {}).get("campaign_id") == campaign_id
            and probe_body.get("body", {}).get("location_id") == destination
            and probe_body.get("body", {}).get("save", {}).get("active_character", {}).get("level") == 1
            and probe_body.get("followup_status_code") == 200,
            {"returncode": probe.returncode, "stdout": probe.stdout[-2000:], "stderr": probe.stderr[-2000:]},
        )

        short_metrics = _db_metrics(api.engine, campaign_id)
        short_projection = _projection_summary(api.engine, campaign_id, actor_id)
        self.check(
            "short-run database integrity",
            short_metrics["integrity"] == "ok" and not short_metrics["foreign_key_errors"],
            short_metrics,
        )
        self.check(
            "short-run numeric invariants",
            not any(short_metrics["negative_rows"].values()), short_metrics["negative_rows"],
        )

        actor_after = api.engine.get_character(campaign_id, actor_id)
        quests_after = [api.engine.get_quest(campaign_id, str(row["id"])) for row in quest_rows]
        selected_quest_after = next(
            quest for quest in quests_after if quest["id"] == quest_plan["quest_id"]
        )
        self.check(
            "generated dialogue-and-travel quest completed",
            selected_quest_after.get("status") == "completed",
            {"selected": selected_quest_after, "all": quests_after},
        )

        source_campaign_before = api.engine.get_campaign(campaign_id)
        source_hash_before = _file_sha256(self.db_path)
        horizon = _horizon_copy(
            self.db_path,
            self.output_dir / f"headless_life_{self.horizon_days}_days.sqlite3",
            campaign_id,
            actor_id,
            self.horizon_days,
        )
        self.check(
            "horizon database integrity",
            horizon["database"]["integrity"] == "ok"
            and not horizon["database"]["foreign_key_errors"],
            horizon["database"],
        )
        self.check(
            "horizon numeric invariants",
            not any(horizon["database"]["negative_rows"].values()),
            horizon["database"]["negative_rows"],
        )
        self.check(
            "horizon invoked the major world workers",
            {
                "environment_weather",
                "economy_consumption",
                "population_settlements",
                "politics_projects_advanced",
                "agency_actors",
                "incident_pressures",
                "quest_events_processed",
            } <= set(horizon["simulation_keys"]),
            horizon["simulation_keys"],
        )
        source_campaign_after = api.engine.get_campaign(campaign_id)
        self.check(
            "copied horizon did not mutate the playable save",
            _file_sha256(self.db_path) == source_hash_before
            and source_campaign_after["world_time"] == source_campaign_before["world_time"]
            and source_campaign_after["revision"] == source_campaign_before["revision"],
            {
                "hash_before": source_hash_before,
                "hash_after": _file_sha256(self.db_path),
                "campaign_before": source_campaign_before,
                "campaign_after": source_campaign_after,
            },
        )

        self.story = [
            f"{player_name}, {player_concept}, was generated at level {actor['level']} in {api.engine.get_location(campaign_id, start_location)['name']}.",
            f"They inspected the settlement and local environment, browsed its market, bought one {item_id}, and spoke with {local_npc['name']} about work and roads.",
            "A Perception check used the character's authoritative ability state and a player estimate of 12 minutes; the engine, not the caller, resolved the roll.",
            f"After an hour of waiting they travelled along a generated route to {api.engine.get_location(campaign_id, destination)['name']}; the quest runtime processed the dialogue and movement events.",
            "A remote conversation and a forged 9,000-gold consequence were both rejected without granting the requested authority.",
            f"In a controller-labelled sparring fixture, the generated character used owned activity {activity_id}; combat began, advanced initiative, resolved the action, and ended cleanly.",
            f"They completed a long rest and remained level {actor_after['level']} with {actor_after['hp']}/{actor_after['max_hp']} HP at {actor_after['location']}.",
            f"An independent copy then simulated {self.horizon_days} days without changing the playable save; this is a world-kernel stress test, not thousands of narrated player turns.",
        ]

        return {
            "release": api.ENGINE_VERSION,
            "harness_release": RELEASE,
            "status": "passed" if all(item["passed"] for item in self.checks) else "failed",
            "seed": self.seed,
            "player": {
                "name": player_name,
                "concept": player_concept,
                "actor_id": actor_id,
                "level": actor["level"],
            },
            "save": {"name": save_name, "slot_id": slot_id, "campaign_id": campaign_id},
            "elapsed_seconds": round(time.perf_counter() - self.started, 6),
            "checks": self.checks,
            "check_counts": {
                "passed": sum(1 for item in self.checks if item["passed"]),
                "failed": sum(1 for item in self.checks if not item["passed"]),
            },
            "story": self.story,
            "short_run": {
                "projection": short_projection,
                "database": short_metrics,
                "quests": quests_after,
            },
            "horizon": horizon,
            "boundaries": {
                "public_player_surface": "new game, bootstrap, resume, context, dialogue, population, market, purchase, environment, check, wait, travel, combat lifecycle, owned activity, rest, and negative authority probes used authenticated /api/turn",
                "trusted_controller_surface": "read generated IDs, add one labelled training dummy and fixture combat positions, insert one GM-private confidentiality canary, archive/restore the disposable second slot, and run one copied-database horizon simulation",
                "not_claimed": [
                    "live ChatGPT narration or prose quality",
                    "browser or pywebview graphical behavior",
                    "ngrok/Cloudflare/Tailscale connectivity",
                    "music playback or native audio devices",
                    "native image generation",
                    "every possible rules object, spell, or administrative endpoint",
                ],
                "ecology": "No dedicated plant/wildlife tables were found; environment and aggregate population are simulated, but species ecology/migration is not a first-class runtime in this build.",
            },
            "artifacts": {
                "database": str(self.db_path),
                "transcript": str(self.output_dir / "HEADLESS_LIFE_TRANSCRIPT_V540.json"),
            },
        }


def _markdown(report: dict[str, Any]) -> str:
    checks = report.get("check_counts") or {}
    lines = [
        f"# World Engine {report['release']} — Headless Life Qualification",
        "",
        f"**Verdict:** {str(report.get('status', 'unknown')).upper()}",
        "",
        f"**Seed:** `{report.get('seed')}`  ",
        f"**Character:** {report['player']['name']} — {report['player']['concept']} (level {report['player']['level']})  ",
        f"**Save:** {report['save']['name']} (`{report['save']['slot_id']}` / `{report['save']['campaign_id']}`)  ",
        f"**Checks:** {checks.get('passed', 0)} passed / {checks.get('failed', 0)} failed  ",
        f"**Total wall time:** {report.get('elapsed_seconds')} seconds",
        "",
        "## What happened",
        "",
    ]
    lines.extend(f"- {item}" for item in report.get("story") or [])
    lines.extend([
        "",
        "## Bounded horizon stress",
        "",
        f"- {report['horizon']['days']} days: {report['horizon']['elapsed_seconds']} seconds; integrity `{report['horizon']['database']['integrity']}`; final time `{report['horizon']['after_world_time']}`.",
        "- This is one engine-level world catch-up run on a copied database, not fabricated narrated turns.",
        "",
        "## Coverage boundary",
        "",
        report["boundaries"]["public_player_surface"] + ".",
        "",
        "Not claimed:",
        "",
    ])
    lines.extend(f"- {item}" for item in report["boundaries"]["not_claimed"])
    lines.extend([
        "",
        "## Ecology finding",
        "",
        report["boundaries"]["ecology"],
        "",
        "## Machine evidence",
        "",
        "See `HEADLESS_LIFE_REPORT_V540.json` and `HEADLESS_LIFE_TRANSCRIPT_V540.json` beside this report. The transcript contains exact HTTP requests and returned packets; it contains no API key.",
        "",
    ])
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--seed")
    parser.add_argument("--horizon-days", type=int, default=365)
    parser.add_argument("--resume-probe", type=Path)
    parser.add_argument("--slot-id")
    args = parser.parse_args()
    if args.resume_probe:
        if not args.slot_id:
            parser.error("--slot-id is required with --resume-probe")
        return _resume_probe(args.resume_probe, args.slot_id)
    if args.output_dir is None:
        parser.error("--output-dir is required")
    if not 7 <= args.horizon_days <= 365:
        parser.error("--horizon-days must be 7..365")

    seed = args.seed or ("life-" + os.urandom(8).hex())
    args.output_dir.mkdir(parents=True, exist_ok=True)
    qualification = Qualification(args.output_dir, seed, args.horizon_days)
    try:
        report = qualification.run()
    except Exception as exc:
        report = {
            "release": RELEASE,
            "status": "failed",
            "seed": seed,
            "elapsed_seconds": round(time.perf_counter() - qualification.started, 6),
            "checks": qualification.checks,
            "check_counts": {
                "passed": sum(1 for item in qualification.checks if item["passed"]),
                "failed": sum(1 for item in qualification.checks if not item["passed"]) + 1,
            },
            "error": {
                "type": type(exc).__name__,
                "message": str(exc),
                "traceback": traceback.format_exc(),
            },
        }
        _write_json(args.output_dir / "HEADLESS_LIFE_TRANSCRIPT_V540.json", qualification.transcript)
        _write_json(args.output_dir / "HEADLESS_LIFE_REPORT_V540.json", report)
        print(json.dumps({"status": "failed", "error": report["error"], "output_dir": str(args.output_dir)}, indent=2))
        return 1

    _write_json(args.output_dir / "HEADLESS_LIFE_TRANSCRIPT_V540.json", qualification.transcript)
    _write_json(args.output_dir / "HEADLESS_LIFE_REPORT_V540.json", report)
    (args.output_dir / "HEADLESS_LIFE_QUALIFICATION_V540.md").write_text(_markdown(report), encoding="utf-8")
    print(json.dumps({
        "status": report["status"],
        "character": report["player"],
        "checks": report["check_counts"],
        "horizon_days": report["horizon"]["days"],
        "horizon_seconds": report["horizon"]["elapsed_seconds"],
        "output_dir": str(args.output_dir),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
