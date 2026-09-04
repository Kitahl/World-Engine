from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from world_engine import WorldEngine


class PublicEconomyPopulationApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.key = "public-economy-population-test-key"
        self.old_env = os.environ.get("WORLD_ENGINE_API_KEY")
        os.environ["WORLD_ENGINE_API_KEY"] = self.key
        import app as api

        self.api = api
        self.old_engine = api.engine
        api.engine = WorldEngine(Path(self.tmp.name) / "api.sqlite3")
        api.engine.ensure_campaign("c", "Public economy and population")
        api.engine.upsert_location("c", "a", "A")
        api.engine.upsert_location("c", "b", "B")
        api.engine.upsert_character(
            "c", "hero", "Hero", location="a", hp=10, max_hp=10, ac=12
        )
        self.client = TestClient(api.app)
        self.headers = {"Authorization": f"Bearer {self.key}"}

    def tearDown(self) -> None:
        self.api.engine = self.old_engine
        if self.old_env is None:
            os.environ.pop("WORLD_ENGINE_API_KEY", None)
        else:
            os.environ["WORLD_ENGINE_API_KEY"] = self.old_env
        self.tmp.cleanup()

    def _seed_local_market(self) -> None:
        engine = self.api.engine
        engine.save_item_def("c", "bread", "Bread", base_price=5)
        engine.economy_dispatch(
            "save_market",
            "c",
            {"market_id": "shop", "location_id": "a", "name": "A Shop"},
        )
        engine.economy_dispatch(
            "set_market_item",
            "c",
            {"market_id": "shop", "item_id": "bread", "target_stock": 3},
        )
        engine.set_inventory_item("c", "location", "a", "bread", 3)
        with engine._write_db() as db:
            db.execute(
                """INSERT INTO owner_balances(
                       campaign_id,owner_kind,owner_id,currency_key,amount,updated_at)
                   VALUES('c','character','hero','gp',100,?)
                   ON CONFLICT(campaign_id,owner_kind,owner_id,currency_key)
                   DO UPDATE SET amount=excluded.amount,updated_at=excluded.updated_at""",
                (engine._now(),),
            )

    def test_public_buy_alias_reaches_local_market_with_server_bound_replay_key(self) -> None:
        self._seed_local_market()
        response = self.client.post(
            "/api/turn",
            headers=self.headers,
            json={
                "campaign_id": "c",
                "actor_kind": "character",
                "actor_id": "hero",
                "idempotency_key": "public-market-buy",
                "intents": [
                    {
                        "intent_id": "buy-bread",
                        "type": "buy",
                        "parameters": {
                            "market_id": "shop",
                            "item_id": "bread",
                            "qty": 1,
                            "transaction_key": "caller-replay-key",
                        },
                    }
                ],
            },
        )

        self.assertEqual(200, response.status_code, response.text)
        body = response.json()
        step = body["steps"][0]
        self.assertEqual("completed", body["status"])
        self.assertEqual("economy.interact", step["capability_id"])
        self.assertEqual("hero", step["result"]["actor_id"])
        self.assertEqual("PBEM_ECONOMY_INTERACTION_ACTOR_BOUND", step["pbem"]["code"])
        self.assertEqual(10, step["action_time"]["applied_minutes"])
        with self.api.engine._db() as db:
            transaction = db.execute(
                "SELECT tx_key,actor_kind,actor_id FROM economy_transactions WHERE campaign_id='c'"
            ).fetchone()
        self.assertEqual(("character", "hero"), (transaction["actor_kind"], transaction["actor_id"]))
        self.assertNotEqual("caller-replay-key", transaction["tx_key"])

    def test_public_market_identity_override_is_rejected_by_pbem(self) -> None:
        self._seed_local_market()
        response = self.client.post(
            "/api/turn",
            headers=self.headers,
            json={
                "campaign_id": "c",
                "actor_kind": "character",
                "actor_id": "hero",
                "intents": [
                    {
                        "type": "buy",
                        "parameters": {
                            "market_id": "shop",
                            "item_id": "bread",
                            "actor_id": "someone-else",
                        },
                    }
                ],
            },
        )

        self.assertEqual(200, response.status_code, response.text)
        step = response.json()["steps"][0]
        self.assertEqual("rejected_by_pbem", step["status"])
        self.assertEqual("PBEM_ACTOR_SCOPE_MISMATCH", step["pbem"]["code"])
        with self.api.engine._db() as db:
            count = db.execute(
                "SELECT COUNT(*) FROM economy_transactions WHERE campaign_id='c'"
            ).fetchone()[0]
        self.assertEqual(0, count)

    def test_public_population_alias_uses_actor_location_when_remote_location_is_requested(self) -> None:
        self.api.engine.world_systems_dispatch(
            "set_population", "c", {"location_id": "a", "population": 42, "food_capacity": 42}
        )
        self.api.engine.world_systems_dispatch(
            "set_population", "c", {"location_id": "b", "population": 99, "food_capacity": 99}
        )
        response = self.client.post(
            "/api/turn",
            headers=self.headers,
            json={
                "campaign_id": "c",
                "actor_kind": "character",
                "actor_id": "hero",
                "intents": [
                    {"type": "community", "parameters": {"location_id": "b"}}
                ],
            },
        )

        self.assertEqual(200, response.status_code, response.text)
        body = response.json()
        step = body["steps"][0]
        self.assertEqual("completed", body["status"])
        self.assertEqual("population.inspect", step["capability_id"])
        self.assertEqual(42.0, step["result"]["settlement"]["population"])
        self.assertEqual("PBEM_POPULATION_INSPECTION_ACTOR_LOCAL", step["pbem"]["code"])
        self.assertTrue(step["pbem"]["audit"]["stripped_location_override"])


if __name__ == "__main__":
    unittest.main()
