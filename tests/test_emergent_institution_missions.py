from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from world_engine import WorldEngine
from world_engine.institutions import InstitutionKernel
from world_engine.quests import QuestRuntimeKernel


class InstitutionMissionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.e = WorldEngine(Path(self.tmp.name) / "world.sqlite3")
        self.e.ensure_campaign("c", "Institution", "1492-01-01T08:00:00+00:00")
        self.e.upsert_location("c", "town", "Town")
        self.e.upsert_npc("c", "patron", "Patron", location="town")
        self.e.upsert_character("c", "hero", "Hero", location="town")
        self.e.upsert_character("c", "other", "Other", location="town")
        with self.e._write_db() as db:
            QuestRuntimeKernel.install_schema_db(db)
            InstitutionKernel.install_schema_db(db)
            db.execute(
                """INSERT INTO owner_balances(campaign_id,owner_kind,owner_id,currency_key,amount,updated_at)
                   VALUES('c','npc','patron','gold',100,?)""",
                (self.e._now(),),
            )
        self.k = InstitutionKernel(self.e)
        self._register_template()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    @staticmethod
    def _template() -> dict:
        return {
            "template_id": "public_need_mission",
            "visibility": "public",
            "bindings": {"patron": {"kind": "npc"}},
            "quest": {
                "id": "public_need_mission",
                "title": "Repair the public need",
                "status": "inactive",
                "owner_id": "$patron.id",
                "region": "town",
                "objectives": ["Complete the observed task"],
            },
            "nodes": [{
                "id": "done",
                "status": "active",
                "success": {"event": {
                    "event_type": "mission_done",
                    "sensitivity": "PUBLIC",
                    "scope_type": "WORLD",
                }},
                "state": {"terminal": True},
            }],
            "edges": [],
        }

    def _register_template(self) -> None:
        with self.e._write_db() as db:
            self.k.register_mission_template_db(
                db, "c", "public_need_mission", self._template(),
                condition_event_type="need_observed",
            )

    def _revision(self, db) -> int:
        return self.e._next_revision(db, "c")

    def _event(self, event_type: str, *, sensitivity: str = "PUBLIC", scope_type: str = "WORLD") -> int:
        with self.e._write_db() as db:
            return self.e._insert_event(
                db, "c", self._revision(db), event_type, event_type,
                region="town", sensitivity=sensitivity, scope_type=scope_type,
            )

    def _propose(self, source_event_id: int, proposal_id: str = "mission1") -> dict:
        with self.e._write_db() as db:
            revision = self._revision(db)
            return self.k.propose_mission_db(
                db, "c", proposal_id, template_id="public_need_mission",
                source_event_id=source_event_id, patron_kind="npc", patron_id="patron",
                currency_key="gold", amount=25, bindings={"patron": "npc:patron"},
                revision=revision, when="1492-01-01T08:00:00+00:00", max_attempts=2,
            )

    def _balance(self, kind: str, actor_id: str) -> float:
        with self.e._db() as db:
            row = db.execute(
                "SELECT amount FROM owner_balances WHERE campaign_id='c' AND owner_kind=? AND owner_id=? AND currency_key='gold'",
                (kind, actor_id),
            ).fetchone()
        return float(row["amount"]) if row else 0.0

    def _accept(self, proposal_id: str = "mission1", character_id: str = "hero") -> dict:
        with self.e._write_db() as db:
            return self.k.accept_public_mission_db(
                db, "c", proposal_id, character_id=character_id,
                revision=self._revision(db), when="1492-01-01T08:00:00+00:00",
            )

    def test_public_condition_generates_one_funded_inactive_mission_then_explicit_acceptance(self) -> None:
        source = self._event("need_observed")
        created = self._propose(source)
        replay = self._propose(source, proposal_id="different_id")

        self.assertTrue(created["created"])
        self.assertFalse(replay["created"])
        self.assertEqual("offered", created["status"])
        self.assertEqual(75.0, self._balance("npc", "patron"))
        with self.e._db() as db:
            quest = db.execute("SELECT status FROM quests WHERE campaign_id='c' AND id=?", (created["quest_id"],)).fetchone()
        self.assertEqual("inactive", quest["status"])

        accepted = self._accept()
        self.assertTrue(accepted["accepted"])
        self.assertEqual("accepted", accepted["status"])
        with self.e._db() as db:
            quest = db.execute("SELECT status FROM quests WHERE campaign_id='c' AND id=?", (created["quest_id"],)).fetchone()
        self.assertEqual("active", quest["status"])
        self.assertFalse(self._accept()["accepted"])
        with self.assertRaises(ValueError):
            self._accept(character_id="other")

    def test_terminal_hook_pays_once_and_preserves_funded_total(self) -> None:
        source = self._event("need_observed")
        proposal = self._propose(source)
        self._accept()

        def terminal_hook(db, campaign_id, receipt, revision, when, emit):
            return self.k.settle_mission_terminal_db(
                db, campaign_id, receipt, revision=revision, when=when, emit=emit
            )

        self.e._apply_quest_terminal_obligations_db = terminal_hook
        self._event("mission_done")
        QuestRuntimeKernel(self.e).step("c")
        QuestRuntimeKernel(self.e).step("c")

        self.assertEqual(75.0, self._balance("npc", "patron"))
        self.assertEqual(25.0, self._balance("character", "hero"))
        with self.e._db() as db:
            proposal_row = db.execute("SELECT status FROM institution_mission_proposals WHERE campaign_id='c' AND id='mission1'").fetchone()
            receipts = db.execute("SELECT COUNT(*) n FROM institution_mission_settlement_receipts WHERE campaign_id='c' AND proposal_id='mission1' AND kind='paid'").fetchone()
            quest = db.execute("SELECT status FROM quests WHERE campaign_id='c' AND id=?", (proposal["quest_id"],)).fetchone()
        self.assertEqual("paid", proposal_row["status"])
        self.assertEqual(1, receipts["n"])
        self.assertEqual("completed", quest["status"])

    def test_private_or_wrong_campaign_or_unregistered_condition_cannot_fund(self) -> None:
        private_source = self._event("need_observed", sensitivity="PRIVATE", scope_type="GM")
        with self.assertRaises(ValueError):
            self._propose(private_source)
        self.assertEqual(100.0, self._balance("npc", "patron"))

        wrong_type = self._event("different_observation")
        with self.assertRaises(ValueError):
            self._propose(wrong_type)
        self.assertEqual(100.0, self._balance("npc", "patron"))

        self.e.ensure_campaign("other", "Other", "1492-01-01T08:00:00+00:00")
        with self.e._write_db() as db:
            revision = self.e._next_revision(db, "other")
            with self.assertRaises(KeyError):
                self.k.propose_mission_db(
                    db, "other", "cross_campaign", template_id="public_need_mission",
                    source_event_id=wrong_type, patron_kind="npc", patron_id="patron",
                    currency_key="gold", amount=25, bindings={}, revision=revision,
                    when="1492-01-01T08:00:00+00:00",
                )

    def test_cancel_refunds_once_and_failed_payment_rolls_back_quest_terminal(self) -> None:
        source = self._event("need_observed")
        self._propose(source)
        with self.e._write_db() as db:
            cancelled = self.k.cancel_mission_db(
                db, "c", "mission1", revision=self._revision(db),
                when="1492-01-01T08:00:00+00:00",
            )
            replay = self.k.cancel_mission_db(
                db, "c", "mission1", revision=self._revision(db),
                when="1492-01-01T08:00:00+00:00",
            )
        self.assertTrue(cancelled["cancelled"])
        self.assertTrue(replay["replayed"])
        self.assertEqual(100.0, self._balance("npc", "patron"))

        source = self._event("need_observed")
        self._propose(source, proposal_id="mission2")
        self._accept("mission2")
        def terminal_hook(db, campaign_id, receipt, revision, when, emit):
            return self.k.settle_mission_terminal_db(
                db, campaign_id, receipt, revision=revision, when=when, emit=emit
            )

        self.e._apply_quest_terminal_obligations_db = terminal_hook
        self._event("mission_done")
        with mock.patch.object(self.k.economy, "_transfer_balance_db", side_effect=RuntimeError("payment failure")):
            with self.assertRaisesRegex(RuntimeError, "payment failure"):
                QuestRuntimeKernel(self.e).step("c")
        self.assertEqual(75.0, self._balance("npc", "patron"))
        self.assertEqual(0.0, self._balance("character", "hero"))
        with self.e._db() as db:
            commitment = db.execute("SELECT status FROM politics_commitments WHERE campaign_id='c' AND purpose_id='mission2'").fetchone()
        self.assertEqual("reserved", commitment["status"])
        with self.e._db() as db:
            quest = db.execute("SELECT status FROM quests WHERE campaign_id='c' AND id=(SELECT quest_id FROM institution_mission_proposals WHERE campaign_id='c' AND id='mission2')").fetchone()
        self.assertEqual("active", quest["status"])

    def test_template_rejects_private_terminal_event(self) -> None:
        private_template = self._template()
        private_template["nodes"][0]["success"]["event"]["sensitivity"] = "PRIVATE"
        with self.e._write_db() as db:
            with self.assertRaisesRegex(ValueError, "PUBLIC/WORLD"):
                self.k.register_mission_template_db(
                    db, "c", "private_mission", private_template,
                    condition_event_type="need_observed",
                )

    def test_terminal_observation_and_funded_patron_binding_cannot_be_forged(self) -> None:
        indirect_terminal = self._template()
        indirect_terminal["nodes"][0]["success"] = {
            "not": {"event": {
                "event_type": "mission_done", "sensitivity": "PUBLIC", "scope_type": "WORLD",
            }}
        }
        with self.e._write_db() as db:
            with self.assertRaisesRegex(ValueError, "terminal success"):
                self.k.register_mission_template_db(
                    db, "c", "indirect_terminal", indirect_terminal,
                    condition_event_type="need_observed",
                )

        self.e.upsert_npc("c", "other_patron", "Other Patron", location="town")
        source = self._event("need_observed")
        with self.e._write_db() as db:
            with self.assertRaisesRegex(ValueError, "patron binding"):
                self.k.propose_mission_db(
                    db, "c", "forged_patron", template_id="public_need_mission",
                    source_event_id=source, patron_kind="npc", patron_id="patron",
                    currency_key="gold", amount=25, bindings={"patron": "npc:other_patron"},
                    revision=self._revision(db), when="1492-01-01T08:00:00+00:00",
                )
        self.assertEqual(100.0, self._balance("npc", "patron"))


if __name__ == "__main__":
    unittest.main()
