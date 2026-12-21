from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from world_engine import WorldEngine
from world_engine.economy import EconomyKernel
from world_engine.organizations import OrganizationKernel


class OrganizationResourceKernelTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "world.sqlite3"
        self.engine = WorldEngine(self.path)
        self.engine.ensure_campaign("c", "Resources", "1492-01-01T00:00:00+00:00")
        self.engine.ensure_campaign("foreign", "Foreign", "1492-01-01T00:00:00+00:00")
        self.engine.upsert_faction("c", "guild", "Guild")
        self.engine.upsert_npc("c", "leader", "Leader", hp=10, max_hp=10)
        self.engine.upsert_npc("c", "member", "Member", hp=10, max_hp=10)
        self.engine.upsert_npc("c", "outsider", "Outsider", hp=10, max_hp=10)
        self.engine.upsert_npc("foreign", "foreign_member", "Foreign", hp=10, max_hp=10)
        self.kernel = OrganizationKernel(self.engine)
        self.economy = EconomyKernel(self.engine)
        self.kernel.save_profile("c", "guild", kind="guild", visibility="public")
        self.kernel.save_role(
            "c", "guild", "chair", title="Chair", rank=10,
        )
        self.kernel.set_membership(
            "c", "guild", "npc", "leader", eligible_role_ids=["chair"],
        )
        self.kernel.set_membership(
            "c", "guild", "npc", "member", eligible_role_ids=[],
        )
        self.kernel.assign_role("c", "guild", "chair", "npc", "leader")
        self.kernel.set_resource_policy(
            "c", "guild", "npc", "leader", currency_key="gp",
            max_money_contribution=100.0, max_item_contribution_qty=100.0,
            max_labor_minutes=480.0, max_money_benefit=100.0,
            max_item_benefit_qty=100.0,
        )
        with self.engine._write_db() as db:
            db.execute(
                """INSERT INTO item_defs(
                       campaign_id,id,name,base_price,effect_dice,tags_json,metadata_json,updated_at)
                   VALUES(?,?,?,0,NULL,'[]','{}',?)""",
                ("c", "apple", "Apple", self.engine._now()),
            )
            self.economy._set_balance_db(db, "c", "npc", "member", "gp", 100.0)
            self.economy._set_inventory_qty_db(db, "c", "npc", "member", "apple", 8.0)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _balance(self, owner_kind: str, owner_id: str) -> float:
        with self.engine._db() as db:
            return self.economy._balance_db(db, "c", owner_kind, owner_id, "gp")

    def _qty(self, owner_kind: str, owner_id: str) -> float:
        with self.engine._db() as db:
            return self.economy._inventory_qty_db(db, "c", owner_kind, owner_id, "apple")

    def _revision(self) -> int:
        return int(self.engine.get_campaign("c")["revision"])

    def test_voluntary_contributions_and_benefits_conserve_canonical_resources(self) -> None:
        self.kernel.contribute_money(
            "c", "guild", "npc", "member", "gp", 25.0, idempotency_key="money-1",
        )
        self.kernel.contribute_item(
            "c", "guild", "npc", "member", "apple", 3.0, idempotency_key="item-1",
        )
        labor = self.kernel.contribute_labor(
            "c", "guild", "npc", "member", 60.0, idempotency_key="labor-1",
        )
        self.kernel.grant_money_benefit(
            "c", "guild", "npc", "leader", "npc", "member", "gp", 5.0,
            idempotency_key="benefit-money-1",
        )
        self.kernel.grant_item_benefit(
            "c", "guild", "npc", "leader", "npc", "member", "apple", 1.0,
            idempotency_key="benefit-item-1",
        )

        self.assertEqual((80.0, 20.0), (self._balance("npc", "member"), self._balance("faction", "guild")))
        self.assertEqual((6.0, 2.0), (self._qty("npc", "member"), self._qty("faction", "guild")))
        self.assertEqual((60.0, 60.0), (labor["available_labor_minutes"], labor["contributed_labor_minutes"]))
        public = self.kernel.public_resource_snapshot("c", "guild")
        self.assertEqual(
            {"campaign_id", "faction_id", "treasury", "item_store", "available_labor_minutes", "contributed_labor_minutes"},
            set(public or {}),
        )
        self.assertNotIn("member", str(public))

    def test_insufficient_funds_or_items_leave_both_canonical_ledgers_unchanged(self) -> None:
        with self.engine._write_db() as db:
            self.economy._set_balance_db(db, "c", "npc", "member", "gp", 50.0)
        with self.assertRaisesRegex(ValueError, "insufficient funds"):
            self.kernel.contribute_money(
                "c", "guild", "npc", "member", "gp", 99.0, idempotency_key="poor-money",
            )
        with self.assertRaisesRegex(ValueError, "(insufficient inventory|bound to equipment units)"):
            self.kernel.contribute_item(
                "c", "guild", "npc", "member", "apple", 20.0, idempotency_key="poor-item",
            )
        self.assertEqual((50.0, 0.0), (self._balance("npc", "member"), self._balance("faction", "guild")))
        self.assertEqual((8.0, 0.0), (self._qty("npc", "member"), self._qty("faction", "guild")))

    def test_nonmember_and_foreign_actor_are_denied(self) -> None:
        with self.assertRaises(PermissionError):
            self.kernel.contribute_labor(
                "c", "guild", "npc", "outsider", 30.0, idempotency_key="outsider-labor",
            )
        with self.assertRaises(KeyError):
            self.kernel.contribute_labor(
                "c", "guild", "npc", "foreign_member", 30.0, idempotency_key="foreign-labor",
            )
        with self.assertRaises(PermissionError):
            self.kernel.grant_money_benefit(
                "c", "guild", "npc", "leader", "npc", "outsider", "gp", 1.0,
                idempotency_key="outsider-benefit",
            )

    def test_receipt_replay_is_exactly_once_and_conflicting_reuse_is_rejected(self) -> None:
        first = self.kernel.contribute_money(
            "c", "guild", "npc", "member", "gp", 20.0, idempotency_key="replay-money",
        )
        revision = self._revision()
        replay = self.kernel.contribute_money(
            "c", "guild", "npc", "member", "gp", 20.0, idempotency_key="replay-money",
        )
        self.assertEqual(first, replay)
        self.assertEqual(revision, self._revision())
        self.assertEqual((80.0, 20.0), (self._balance("npc", "member"), self._balance("faction", "guild")))
        with self.assertRaisesRegex(ValueError, "IDEMPOTENCY_CONFLICT"):
            self.kernel.contribute_money(
                "c", "guild", "npc", "member", "gp", 21.0, idempotency_key="replay-money",
            )

    def test_late_audit_failure_rolls_back_transfer_receipt_and_revision(self) -> None:
        revision = self._revision()
        original = self.engine._insert_event
        self.engine._insert_event = lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("audit fail"))
        try:
            with self.assertRaisesRegex(RuntimeError, "audit fail"):
                self.kernel.contribute_item(
                    "c", "guild", "npc", "member", "apple", 2.0, idempotency_key="rollback-item",
                )
        finally:
            self.engine._insert_event = original
        self.assertEqual(revision, self._revision())
        self.assertEqual((8.0, 0.0), (self._qty("npc", "member"), self._qty("faction", "guild")))
        with self.engine._db() as db:
            self.assertIsNone(
                db.execute(
                    "SELECT 1 FROM organization_resource_receipts WHERE campaign_id='c' AND receipt_key='rollback-item'"
                ).fetchone()
            )

    def test_resources_and_receipts_survive_reopen(self) -> None:
        self.kernel.contribute_money(
            "c", "guild", "npc", "member", "gp", 12.0, idempotency_key="persist-money",
        )
        reopened = WorldEngine(self.path)
        kernel = OrganizationKernel(reopened)
        self.assertEqual(12.0, kernel.get_resource_snapshot("c", "guild")["treasury"][0]["amount"])
        replay = kernel.contribute_money(
            "c", "guild", "npc", "member", "gp", 12.0, idempotency_key="persist-money",
        )
        self.assertEqual(12.0, replay["amount"])
        with reopened._db() as db:
            economy = EconomyKernel(reopened)
            self.assertEqual(88.0, economy._balance_db(db, "c", "npc", "member", "gp"))


if __name__ == "__main__":
    unittest.main()
