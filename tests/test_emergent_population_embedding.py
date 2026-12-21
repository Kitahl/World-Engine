from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from world_engine import WorldEngine
from world_engine.population import PopulationKernel
from world_engine.turn_router import TurnRouter


class NamedPopulationEmbeddingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.engine = WorldEngine(Path(self.tmp.name) / "world.sqlite3")
        self.engine.ensure_campaign("c", "Embedding", "1492-01-01T00:00:00+00:00")
        self.engine.ensure_campaign("other", "Other", "1492-01-01T00:00:00+00:00")
        for campaign_id in ("c", "other"):
            self.engine.upsert_location(campaign_id, "town", "Town")
            self.engine.upsert_faction(campaign_id, "guild", "Guild")
        self.population = PopulationKernel(self.engine)
        self.population.save_cohort(
            "c", "adults", "town", count=3, faction_id="guild", age_band="adult"
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _count(self) -> float:
        with self.engine._db() as db:
            return float(
                db.execute(
                    "SELECT count FROM population_cohorts WHERE campaign_id='c' AND id='adults'"
                ).fetchone()[0]
            )

    def _new_materialized(self, npc_id: str, *, campaign_id: str = "c") -> None:
        self.engine.upsert_npc(
            campaign_id,
            npc_id,
            npc_id.title(),
            hp=3,
            max_hp=3,
            location="town",
            faction_id="guild",
        )
        with self.engine._write_db() as db:
            db.execute(
                "UPDATE npcs SET materialized=1 WHERE campaign_id=? AND id=?",
                (campaign_id, npc_id),
            )

    def _embed(self, npc_id: str) -> dict:
        with self.engine._write_db() as db:
            revision = self.engine._next_revision(db, "c")
            return self.population._embed_newly_authored_npc_from_cohort_db(
                db,
                "c",
                "adults",
                npc_id,
                revision=revision,
                world_time="1492-01-01T00:00:00+00:00",
            )

    def test_explicit_embedding_conserves_once_replays_and_audits_privately(self) -> None:
        self._new_materialized("alice")
        self.assertTrue(self._embed("alice")["embedded"])
        self.assertEqual(2.0, self._count())
        self.assertFalse(self._embed("alice")["embedded"])
        self.assertEqual(2.0, self._count())
        with self.engine._db() as db:
            npc = db.execute(
                "SELECT stats_json FROM npcs WHERE campaign_id='c' AND id='alice'"
            ).fetchone()
            event = db.execute(
                "SELECT sensitivity,scope_type,payload_json FROM events WHERE campaign_id='c' AND event_type='population_named_embedded'"
            ).fetchone()
        self.assertIn('"cohort_id":"adults"', npc["stats_json"])
        self.assertEqual(("PRIVATE", "ENTITY"), tuple(event[:2]))
        self.assertIn('"perceivable":false', event["payload_json"])

    def test_embedding_conservation_and_replay_survive_save_reopen(self) -> None:
        self._new_materialized("alice")
        self.assertTrue(self._embed("alice")["embedded"])
        reopened_engine = WorldEngine(self.engine.db_path)
        reopened_population = PopulationKernel(reopened_engine)
        with reopened_engine._write_db() as db:
            revision = reopened_engine._next_revision(db, "c")
            replay = reopened_population._embed_newly_authored_npc_from_cohort_db(
                db,
                "c",
                "adults",
                "alice",
                revision=revision,
                world_time="1492-01-02T00:00:00+00:00",
            )
            count = db.execute(
                "SELECT count FROM population_cohorts WHERE campaign_id='c' AND id='adults'"
            ).fetchone()[0]
        self.assertFalse(replay["embedded"])
        self.assertEqual(2.0, float(count))

    def test_unknown_or_wrong_campaign_npc_never_silently_consumes_a_cohort(self) -> None:
        self.engine.upsert_npc("c", "legacy", "Legacy", location="town", faction_id="guild")
        self._new_materialized("foreign", campaign_id="other")
        with self.engine._write_db() as db:
            revision = self.engine._next_revision(db, "c")
            with self.assertRaises(ValueError):
                self.population._embed_newly_authored_npc_from_cohort_db(
                    db, "c", "adults", "legacy", revision=revision, world_time="1492-01-01T00:00:00+00:00"
                )
            with self.assertRaises(KeyError):
                self.population._embed_newly_authored_npc_from_cohort_db(
                    db, "c", "adults", "foreign", revision=revision, world_time="1492-01-01T00:00:00+00:00"
                )
        self.assertEqual(3.0, self._count())

    def test_named_death_and_named_birth_do_not_duplicate_the_residual_cohort(self) -> None:
        self._new_materialized("parent")
        self._embed("parent")
        self.engine.upsert_npc("c", "child", "Child", location="town", faction_id="guild")
        with self.engine._write_db() as db:
            revision = self.engine._next_revision(db, "c")
            result = self.population._register_named_birth_db(
                db, "c", "child", ["parent"], revision=revision, world_time="1492-01-02T00:00:00+00:00"
            )
            self.engine._mark_npc_dead_db(
                db, "c", "parent", revision=revision, world_time="1492-01-02T00:00:00+00:00", cause="test"
            )
        self.assertTrue(result["registered"])
        self.assertEqual(2.0, self._count())
        with self.engine._db() as db:
            child = db.execute("SELECT stats_json FROM npcs WHERE campaign_id='c' AND id='child'").fetchone()
        self.assertIn('"origin":"named_birth"', child["stats_json"])

    def test_reserved_link_survives_public_upsert_and_cannot_reembed(self) -> None:
        self._new_materialized("alice")
        self._embed("alice")
        self.engine.upsert_npc(
            "c", "alice", "Alice Updated", hp=3, max_hp=3, location="town", faction_id="guild", stats={"strength": 1}
        )
        self.assertFalse(self._embed("alice")["embedded"])
        self.assertEqual(2.0, self._count())

    def test_public_npc_projection_does_not_disclose_embedding_metadata(self) -> None:
        self._new_materialized("alice")
        self._embed("alice")
        raw = self.engine.get_npc_sheet("c", "alice")
        projected = TurnRouter._public_npc_payload(raw)
        self.assertIn("population_embedding", raw["stats"])
        self.assertNotIn("population_embedding", projected["stats"])
        self.assertIn("population_embedding", raw["stats"])

    def test_underflow_and_corrupt_link_are_rejected_without_loss(self) -> None:
        self.population.save_cohort("c", "empty", "town", count=0, faction_id="guild", age_band="adult")
        self._new_materialized("empty_npc")
        with self.engine._write_db() as db:
            revision = self.engine._next_revision(db, "c")
            with self.assertRaises(ValueError):
                self.population._embed_newly_authored_npc_from_cohort_db(
                    db, "c", "empty", "empty_npc", revision=revision, world_time="1492-01-01T00:00:00+00:00"
                )
            db.execute("UPDATE npcs SET stats_json='{""population_embedding"":true}' WHERE campaign_id='c' AND id='empty_npc'")
            with self.assertRaises(ValueError):
                self.population._embed_newly_authored_npc_from_cohort_db(
                    db, "c", "adults", "empty_npc", revision=revision, world_time="1492-01-01T00:00:00+00:00"
                )
        self.assertEqual(3.0, self._count())

    def test_oversubscribed_reservation_reports_actual_fill_after_population_decline(self) -> None:
        with self.engine._write_db() as db:
            db.execute(
                """INSERT INTO politics_commitments(
                       campaign_id,id,actor_kind,actor_id,resource_kind,resource_key,location_id,
                       amount,consumed,released,status,purpose_kind,purpose_id,created_world_time,
                       expires_world_time,revision,metadata_json,updated_at)
                   VALUES('c','reserve-general','faction','guild','labor','general','town',5,0,0,
                          'reserved','construction','wall','1492-01-01T00:00:00+00:00',NULL,1,'{}',?)""",
                (self.engine._now(),),
            )
            self.population.refresh_labor_db(
                db, "c", "town", datetime(1492, 1, 1, tzinfo=timezone.utc)
            )
        self.population.save_cohort(
            "c", "adults", "town", count=1, faction_id="guild", age_band="adult"
        )
        with self.engine._write_db() as db:
            self.population.refresh_labor_db(
                db, "c", "town", datetime(1492, 1, 2, tzinfo=timezone.utc)
            )
            row = db.execute(
                "SELECT state_json FROM settlement_labor WHERE campaign_id='c' AND location_id='town' AND occupation='general'"
            ).fetchone()
        self.assertIsNotNone(row)
        state = self.engine._loads(row["state_json"])
        self.assertEqual(5.0, state["politics_labor_reserved"])
        self.assertLess(state["politics_labor_reserved_filled"], state["politics_labor_reserved"])
        self.assertAlmostEqual(0.55, state["politics_labor_reserved_filled"])


if __name__ == "__main__":
    unittest.main()
