from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from world_engine import WorldEngine
from world_engine.rules import RulesKernel


class GeneratedStarterCombatTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.engine = WorldEngine(Path(self.tmp.name) / "starter-combat.sqlite3")
        self.engine.ensure_campaign("c", "Generated Starter")
        self.engine.set_simulation_seed("c", 1701)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _stage_ready(self, namespace: str) -> dict:
        staged = self.engine.stage_generated_world(
            "c",
            "generated",
            "starter-combat-seed",
            namespace=namespace,
            mode="bootstrap",
            expected_revision=self.engine.get_campaign("c")["revision"],
        )
        validation = self.engine.author_validate("c", "generated")
        self.assertTrue(validation["valid"], validation)
        dry_run = self.engine.author_dry_run("c", "generated", days=1)
        self.assertTrue(dry_run["passed"], dry_run)
        return staged

    def _promote(self, namespace: str) -> tuple[dict, str]:
        staged = self._stage_ready(namespace)
        promoted = self.engine.author_promote("c", "generated")
        self.assertEqual("promoted", promoted["status"])
        character_id = staged["generation"]["payload"]["characters"][0]["id"]
        return staged, character_id

    def _public_resolve(self, character_id: str, activity_id: str, target_id: str, **payload) -> dict:
        return self.engine.resolve_turn(
            "c",
            actor_kind="character",
            actor_id=character_id,
            enforce_pbem=True,
            intents=[{
                "type": "rules",
                "parameters": {
                    "operation": "resolve_activity",
                    "payload": {
                        "activity_id": activity_id,
                        "targets": [{"kind": "npc", "id": target_id}],
                        **payload,
                    },
                },
            }],
        )

    def test_generated_promotion_installs_deterministic_owned_basic_strike(self) -> None:
        _, character_id = self._promote("starter")
        object_id = "starter__basic_adventurer_training"
        activity_id = "starter__basic_strike"

        actor_rules = self.engine.rules_dispatch(
            "get_actor_rules",
            "c",
            {"actor_kind": "character", "actor_id": character_id},
        )
        self.assertEqual([object_id], [row["id"] for row in actor_rules["objects"]])
        training = actor_rules["objects"][0]
        self.assertEqual("Basic Adventurer Training", training["name"])
        self.assertEqual("other", training["object_kind"])
        self.assertNotEqual("magic_item", training["object_kind"])
        self.assertEqual("generated_starting_character", training["grant_source"])
        self.assertEqual(
            [activity_id], [row["id"] for row in actor_rules["activities"]]
        )

        strike = RulesKernel(self.engine).get_activity("c", activity_id)
        self.assertEqual(object_id, strike["object_id"])
        self.assertEqual("attack", strike["activity_type"])
        self.assertEqual({"ability": "str", "proficient": True}, strike["attack"])
        self.assertEqual(
            [{"formula": "1d4", "type": "bludgeoning"}], strike["damage"]
        )
        self.assertEqual(
            {"mode": "single", "max_targets": 1, "range_cells": 1},
            strike["targeting"],
        )

    def test_public_rules_generic_can_resolve_owned_basic_strike_in_combat(self) -> None:
        _, character_id = self._promote("combat")
        location = self.engine.get_character("c", character_id)["location"]
        self.engine.upsert_npc(
            "c", "training_dummy", "Training Dummy", hp=20, max_hp=20,
            ac=10, location=location,
        )
        combat = self.engine.start_combat(
            "c",
            "starter_fight",
            location,
            [{"kind": "character", "id": character_id}, {"kind": "npc", "id": "training_dummy"}],
            positions=[
                {"kind": "character", "id": character_id, "x": 0, "y": 0},
                {"kind": "npc", "id": "training_dummy", "x": 1, "y": 0},
            ],
        )
        current = combat["current_turn"]
        if (current["kind"], current["id"]) != ("character", character_id):
            combat = self.engine.next_turn("c", "starter_fight")
        self.assertEqual(
            ("character", character_id),
            (combat["current_turn"]["kind"], combat["current_turn"]["id"]),
        )

        result = self._public_resolve(
            character_id,
            "combat__basic_strike",
            "training_dummy",
            combat_id="starter_fight",
        )
        self.assertEqual("completed", result["status"])
        self.assertFalse(result["pbem"]["enforced"])
        self.assertNotIn("pbem", result["steps"][0])
        resolved = result["steps"][0]["result"]
        self.assertEqual("combat__basic_strike", resolved["activity"]["id"])
        self.assertEqual(3, resolved["results"][0]["attack"]["modifier"])
        self.assertEqual(1, resolved["results"][0]["spatial"]["distance_cells"])

    def test_generated_baseline_does_not_authorize_an_unowned_activity(self) -> None:
        staged, character_id = self._promote("closed")
        target_id = staged["generation"]["payload"]["npcs"][0]["id"]
        self.engine.rules_dispatch(
            "define_object",
            "c",
            {"object_id": "unowned_training", "name": "Unowned", "object_kind": "other"},
        )
        self.engine.rules_dispatch(
            "define_activity",
            "c",
            {
                "activity_id": "unowned_strike",
                "object_id": "unowned_training",
                "name": "Unowned Strike",
                "activity_type": "attack",
                "attack": {"ability": "str", "proficient": True},
                "damage": [{"formula": "1d4", "type": "bludgeoning"}],
                "targeting": {"mode": "single", "range_cells": 1},
            },
        )
        hp_before = self.engine.get_npc("c", target_id)["hp"]
        discoverable = self.engine.rules_dispatch(
            "get_actor_rules",
            "c",
            {"actor_kind": "character", "actor_id": character_id},
        )["activities"]
        self.assertEqual(
            ["closed__basic_strike"], [row["id"] for row in discoverable]
        )
        self.assertNotIn("unowned_strike", {row["id"] for row in discoverable})

        result = self._public_resolve(character_id, "unowned_strike", target_id)
        self.assertEqual("failed", result["status"])
        self.assertEqual(
            "ACTION_REFERENCE_NOT_AVAILABLE", result["steps"][0]["error"]["code"]
        )
        self.assertEqual("availability", result["steps"][0]["error"]["stage"])
        self.assertEqual(hp_before, self.engine.get_npc("c", target_id)["hp"])

    def test_starter_rule_collision_aborts_entire_generated_promotion(self) -> None:
        self._stage_ready("atomic")
        self.engine.rules_dispatch(
            "define_object",
            "c",
            {
                "object_id": "atomic__basic_adventurer_training",
                "name": "Pre-existing Authority",
                "object_kind": "other",
            },
        )
        tables = (
            "world_bible", "item_defs", "locations", "factions", "npcs",
            "characters", "quests", "rule_objects", "rule_activities",
            "rule_actor_objects",
        )
        with self.engine._db() as db:
            before = {
                table: db.execute(
                    f"SELECT COUNT(*) FROM {table} WHERE campaign_id='c'"
                ).fetchone()[0]
                for table in tables
            }
        revision_before = self.engine.get_campaign("c")["revision"]

        with self.assertRaisesRegex(ValueError, "generated starter combat collision"):
            self.engine.author_promote("c", "generated")

        with self.engine._db() as db:
            after = {
                table: db.execute(
                    f"SELECT COUNT(*) FROM {table} WHERE campaign_id='c'"
                ).fetchone()[0]
                for table in tables
            }
        self.assertEqual(before, after)
        self.assertEqual(revision_before, self.engine.get_campaign("c")["revision"])
        with self.engine._db() as db:
            status = db.execute(
                "SELECT status FROM authoring_batches WHERE campaign_id='c' AND id='generated'"
            ).fetchone()["status"]
        self.assertEqual("dry_run_passed", status)


if __name__ == "__main__":
    unittest.main()
