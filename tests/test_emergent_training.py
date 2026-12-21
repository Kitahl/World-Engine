from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from world_engine import WorldEngine
from world_engine.rules import RulesKernel
from world_engine.training import TrainingKernel

UTC = timezone.utc
START = datetime(1492, 1, 1, 8, tzinfo=UTC)


class EmergentTrainingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "world.sqlite3"
        self.e = WorldEngine(self.db_path)
        self.e.ensure_campaign("c", "Training", START.isoformat())
        self.e.upsert_location("c", "school", "School")
        self.e.upsert_faction("c", "guild", "Guild")
        self.e.upsert_npc(
            "c", "teacher", "Teacher", location="school", faction_id="guild"
        )
        self.e.upsert_character("c", "student", "Student", location="school")
        self.rules = RulesKernel(self.e)
        self.rules.define_object("c", "lesson", "Lesson", "other")
        self.rules.grant_object("c", "npc", "teacher", "lesson", source="authored")
        self.training = TrainingKernel(self.e)
        with self.e._write_db() as db:
            self.training.install_schema_db(db)
            db.execute(
                """INSERT INTO owner_balances(
                       campaign_id,owner_kind,owner_id,currency_key,amount,updated_at)
                   VALUES('c','character','student','gold',100,?)""",
                (self.e._now(),),
            )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _revision(self, db) -> int:
        return self.e._next_revision(db, "c")

    def _offering(self, *, price: float = 20, waived: bool = False) -> None:
        kwargs = {}
        if waived:
            kwargs = {
                "waiver_policy_id": "guild.scholarship",
                "waiver_source_id": "guild",
                "waiver_reason": "Public scholarship",
            }
        self.training.save_offering(
            "c",
            "offer",
            educator_id="teacher",
            provider_faction_id="guild",
            location_id="school",
            rule_object_id="lesson",
            required_minutes=90,
            session_minutes=60,
            currency_key="gold",
            price=price,
            **kwargs,
        )

    def _start(self, *, waived: bool = False, command_id: str = "start-1") -> dict:
        with self.e._write_db() as db:
            return self.training.start_teaching_db(
                db,
                "c",
                student={"kind": "character", "id": "student"},
                educator={"kind": "npc", "id": "teacher"},
                offering_id="offer",
                waiver=True if waived else None,
                revision=self._revision(db),
                when=START,
                enrollment_id="enroll",
                command_id=command_id,
                max_attempts=2,
            )

    def _step(self, when: datetime) -> dict:
        with self.e._write_db() as db:
            return self.training.step_sessions_db(
                db, "c", self._revision(db), when, limit=256
            )

    def _balance(self, kind: str, actor_id: str) -> float:
        with self.e._db() as db:
            row = db.execute(
                """SELECT amount FROM owner_balances
                   WHERE campaign_id='c' AND owner_kind=? AND owner_id=? AND currency_key='gold'""",
                (kind, actor_id),
            ).fetchone()
        return float(row["amount"]) if row else 0.0

    def test_paid_elapsed_completion_is_once_only_and_conserves_money(self) -> None:
        self._offering()
        started = self._start()
        self.assertEqual("active", started["status"])
        self.assertEqual(80.0, self._balance("character", "student"))
        replay = self._start()
        self.assertTrue(replay["idempotent_replay"])

        first = self._step(START + timedelta(minutes=60))
        final = self._step(START + timedelta(minutes=120))
        again = self._step(START + timedelta(minutes=120))

        self.assertEqual(60, first["progress_minutes"])
        self.assertEqual(30, final["progress_minutes"])
        self.assertEqual(1, final["completed"])
        self.assertEqual(0, again["attempted"])
        self.assertEqual(80.0, self._balance("character", "student"))
        self.assertEqual(20.0, self._balance("npc", "teacher"))
        with self.e._db() as db:
            self.assertEqual(
                1,
                db.execute(
                    """SELECT COUNT(*) AS n FROM rule_actor_objects
                       WHERE campaign_id='c' AND actor_kind='character'
                         AND actor_id='student' AND object_id='lesson'"""
                ).fetchone()["n"],
            )

        reopened = WorldEngine(self.db_path)
        with reopened._write_db() as db:
            replay_after_restart = TrainingKernel(reopened).step_sessions_db(
                db,
                "c",
                reopened._next_revision(db, "c"),
                START + timedelta(minutes=120),
            )
        self.assertEqual(0, replay_after_restart["attempted"])
        with reopened._db() as db:
            self.assertEqual(
                1,
                db.execute(
                    """SELECT COUNT(*) AS n FROM rule_actor_objects
                       WHERE campaign_id='c' AND actor_kind='character'
                         AND actor_id='student' AND object_id='lesson'"""
                ).fetchone()["n"],
            )
            self.assertEqual(
                2,
                db.execute(
                    """SELECT COUNT(*) AS n FROM institution_teaching_session_receipts
                       WHERE campaign_id='c' AND enrollment_id='enroll'"""
                ).fetchone()["n"],
            )
            self.assertEqual(
                1,
                db.execute(
                    """SELECT COUNT(*) AS n FROM institution_teaching_terminal_receipts
                       WHERE campaign_id='c' AND enrollment_id='enroll'"""
                ).fetchone()["n"],
            )

    def test_waiver_is_explicit_and_moves_no_money_or_commitment(self) -> None:
        self._offering(price=0, waived=True)
        with self.assertRaisesRegex(ValueError, "zero price is not a waiver"):
            self._start()
        started = self._start(waived=True)
        public = self.training.project_enrollment(started)

        self.assertEqual("waived", started["payment_mode"])
        self.assertNotIn("commitment_id", public)
        self.assertNotIn("waiver_source_id", public)
        self._step(START + timedelta(minutes=60))
        final = self._step(START + timedelta(minutes=120))
        self.assertEqual(1, final["completed"])
        self.assertEqual(100.0, self._balance("character", "student"))
        self.assertEqual(0.0, self._balance("npc", "teacher"))
        with self.e._db() as db:
            self.assertEqual(
                0,
                db.execute(
                    """SELECT COUNT(*) AS n FROM politics_commitments
                       WHERE campaign_id='c' AND purpose_kind='institution_teaching'"""
                ).fetchone()["n"],
            )

    def test_death_cancels_and_refunds_once_without_progress_or_grant(self) -> None:
        self._offering()
        self._start()
        with self.e._write_db() as db:
            db.execute(
                "UPDATE npcs SET status='dead',hp=0 WHERE campaign_id='c' AND id='teacher'"
            )
        tally = self._step(START + timedelta(minutes=60))
        replay = self._step(START + timedelta(minutes=60))

        self.assertEqual(1, tally["cancelled"])
        self.assertEqual(1, tally["refunded"])
        self.assertEqual(0, replay["attempted"])
        self.assertEqual(100.0, self._balance("character", "student"))
        with self.e._db() as db:
            enrollment = self.training.get_db(db, "c", "enroll")
            self.assertEqual("cancelled", enrollment["status"])
            self.assertFalse(
                db.execute(
                    """SELECT 1 FROM rule_actor_objects WHERE campaign_id='c'
                       AND actor_kind='character' AND actor_id='student' AND object_id='lesson'"""
                ).fetchone()
            )

    def test_failed_slots_are_bounded_then_refund(self) -> None:
        self._offering()
        self._start()
        self.e.move_actor("c", "character", "student", "unknown")
        first = self._step(START + timedelta(minutes=60))
        second = self._step(START + timedelta(minutes=120))

        self.assertEqual(1, first["failed"])
        self.assertEqual(0, first["blocked"])
        self.assertEqual(1, second["blocked"])
        self.assertEqual(1, second["refunded"])
        self.assertEqual(100.0, self._balance("character", "student"))
        with self.e._db() as db:
            row = self.training.get_db(db, "c", "enroll")
            self.assertEqual("blocked", row["status"])
            self.assertEqual(2, row["attempt_count"])

    def test_late_grant_failure_rolls_back_money_and_retries_terminal_slot(
        self,
    ) -> None:
        self._offering()
        self._start()
        self._step(START + timedelta(minutes=60))
        before_student = self._balance("character", "student")
        with mock.patch.object(
            RulesKernel, "grant_object_db", side_effect=RuntimeError("late failure")
        ):
            failed = self._step(START + timedelta(minutes=120))

        self.assertEqual(1, failed["failed"])
        self.assertEqual(before_student, self._balance("character", "student"))
        self.assertEqual(0.0, self._balance("npc", "teacher"))
        with self.e._db() as db:
            row = self.training.get_db(db, "c", "enroll")
            self.assertEqual(60, row["completed_minutes"])
            self.assertEqual("retrying", row["status"])
            self.assertFalse(
                db.execute(
                    """SELECT 1 FROM institution_teaching_terminal_receipts
                       WHERE campaign_id='c' AND enrollment_id='enroll'"""
                ).fetchone()
            )
        completed = self._step(START + timedelta(minutes=180))
        self.assertEqual(1, completed["completed"])
        self.assertEqual(20.0, self._balance("npc", "teacher"))

    def test_due_boundaries_and_npc_occupancy_are_exact(self) -> None:
        self._offering()
        self._start()
        with self.e._db() as db:
            boundaries = self.training.due_boundaries_db(
                db, "c", START, START + timedelta(days=1)
            )
            busy = self.training._training_busy_through_db(db, "c", "teacher")
        self.assertEqual([START + timedelta(minutes=60)], boundaries)
        self.assertEqual((START + timedelta(minutes=60)).isoformat(), busy)

    def test_public_wrapper_lists_and_starts_without_private_policy_or_escrow(
        self,
    ) -> None:
        self._offering(waived=True)
        catalogue = self.e.institution_interact(
            "c", "training_offerings", "character", "student", {}
        )
        public_offer = catalogue["offerings"][0]
        self.assertTrue(public_offer["waiver_available"])
        self.assertNotIn("waiver_source_id", public_offer)
        self.assertNotIn("metadata", public_offer)

        started = self.e.institution_interact(
            "c",
            "start_teaching",
            "character",
            "student",
            {
                "offering_id": "offer",
                "payment_mode": "paid",
                "_server_execution_key": "server-turn-1",
            },
        )
        replay = self.e.institution_interact(
            "c",
            "start_teaching",
            "character",
            "student",
            {
                "offering_id": "offer",
                "payment_mode": "paid",
                "_server_execution_key": "server-turn-1",
            },
        )
        self.assertEqual(started, replay)
        self.assertNotIn("commitment_id", started["enrollment"])
        self.assertNotIn("waiver_source_id", started["enrollment"])

    def test_explicit_passive_wait_advances_lesson_to_completion(self) -> None:
        self._offering()
        started = self.e.institution_interact(
            "c",
            "start_teaching",
            "character",
            "student",
            {
                "offering_id": "offer",
                "payment_mode": "paid",
                "_server_execution_key": "start-wait",
            },
        )
        result = self.e.resolve_turn(
            "c",
            actor_kind="character",
            actor_id="student",
            intents=[{"type": "advance_time", "parameters": {"minutes": 120}}],
            idempotency_key="passive-training-wait",
            enforce_pbem=True,
        )
        self.assertEqual("completed", result["status"])
        status = self.e.institution_interact(
            "c",
            "get_teaching",
            "character",
            "student",
            {"enrollment_id": started["enrollment"]["id"]},
        )
        self.assertEqual("completed", status["enrollment"]["status"])
        self.assertEqual(90, status["enrollment"]["completed_minutes"])

    def test_time_bearing_non_wait_is_rejected_before_movement(self) -> None:
        self.e.upsert_location("c", "remote", "Remote")
        self.e.save_location_link("c", "school", "remote", 1)
        self._offering()
        self._start()
        before = self.e.get_campaign("c")

        result = self.e.resolve_turn(
            "c",
            actor_kind="character",
            actor_id="student",
            intents=[{"type": "move", "parameters": {"destination": "remote"}}],
            idempotency_key="training-overlap-move",
            enforce_pbem=True,
        )

        self.assertEqual(
            "ACTION_TIME_ACTOR_TRAINING_BUSY", result["steps"][0]["error"]["code"]
        )
        self.assertEqual("school", self.e.get_character("c", "student")["location"])
        after = self.e.get_campaign("c")
        self.assertEqual(before["world_time"], after["world_time"])
        with self.e._db() as db:
            self.assertEqual(
                0, self.training.get_db(db, "c", "enroll")["completed_minutes"]
            )

    def test_long_advance_discovers_every_dynamic_lesson_boundary(self) -> None:
        self._offering()
        self._start()
        result = self.e.advance_world("c", 120)

        self.assertEqual(2, result["simulation"]["training_attempted"])
        self.assertEqual(2, result["simulation"]["training_batches"])
        self.assertEqual(1, result["simulation"]["training_completed"])
        with self.e._db() as db:
            self.assertEqual(
                "completed", self.training.get_db(db, "c", "enroll")["status"]
            )

    def test_more_than_256_same_boundary_sessions_fully_drain_in_batches(self) -> None:
        count = 257
        with self.e._write_db() as db:
            for index in range(count):
                suffix = str(index)
                teacher_id = "teacher_" + suffix
                student_id = "student_" + suffix
                db.execute(
                    """INSERT INTO npcs(
                           campaign_id,id,name,hp,max_hp,ac,location,faction_id,attitude,
                           stats_json,conditions_json,beliefs_json,goals_json,routine_json,
                           memory_json,importance,status,died_on,updated_at)
                       SELECT campaign_id,?,?,hp,max_hp,ac,location,NULL,attitude,
                              stats_json,conditions_json,beliefs_json,goals_json,routine_json,
                              memory_json,importance,status,died_on,updated_at
                       FROM npcs WHERE campaign_id='c' AND id='teacher'""",
                    (teacher_id, "Teacher " + suffix),
                )
                db.execute(
                    """INSERT INTO characters(
                           campaign_id,id,name,level,hp,max_hp,ac,location,abilities_json,
                           proficiency_bonus,conditions_json,resources_json,inventory_json,
                           notes_json,status,died_on,updated_at)
                       SELECT campaign_id,?,?,level,hp,max_hp,ac,location,abilities_json,
                              proficiency_bonus,conditions_json,resources_json,inventory_json,
                              notes_json,status,died_on,updated_at
                       FROM characters WHERE campaign_id='c' AND id='student'""",
                    (student_id, "Student " + suffix),
                )
                self.rules.grant_object_db(
                    db,
                    "c",
                    "npc",
                    teacher_id,
                    "lesson",
                    source="authored",
                    preserve_existing=True,
                )
                offering_id = "offer_" + suffix
                self.training._save_offering_db(
                    db,
                    "c",
                    offering_id,
                    educator_id=teacher_id,
                    location_id="school",
                    rule_object_id="lesson",
                    required_minutes=60,
                    session_minutes=60,
                    price=0,
                    currency_key="gold",
                    waiver_policy_id="public.bursary",
                    waiver_source_id="guild",
                    waiver_reason="Public bursary",
                    when=START,
                )
                self.training.start_teaching_db(
                    db,
                    "c",
                    student={"kind": "character", "id": student_id},
                    educator={"kind": "npc", "id": teacher_id},
                    offering_id=offering_id,
                    waiver=True,
                    revision=self._revision(db),
                    when=START,
                    enrollment_id="enroll_" + suffix,
                    command_id="start_" + suffix,
                )

        result = self.e.advance_world("c", 60)
        self.assertEqual(count, result["simulation"]["training_attempted"])
        self.assertEqual(count, result["simulation"]["training_completed"])
        self.assertEqual(2, result["simulation"]["training_batches"])
        with self.e._db() as db:
            self.assertEqual(
                count,
                db.execute(
                    """SELECT COUNT(*) AS n FROM institution_teaching_enrollments
                       WHERE campaign_id='c' AND id LIKE 'enroll_%' AND status='completed'"""
                ).fetchone()["n"],
            )

    def test_mid_course_offering_mutation_blocks_boundedly_and_refunds(self) -> None:
        self._offering()
        self._start()
        with self.e._write_db() as db:
            db.execute(
                """UPDATE institution_teaching_offerings SET price=30
                   WHERE campaign_id='c' AND id='offer'"""
            )

        first = self._step(START + timedelta(minutes=60))
        second = self._step(START + timedelta(minutes=120))

        self.assertEqual(1, first["failed"])
        self.assertEqual(1, second["blocked"])
        self.assertEqual(1, second["refunded"])
        self.assertEqual(100.0, self._balance("character", "student"))
        self.assertEqual(0.0, self._balance("npc", "teacher"))
        with self.e._db() as db:
            enrollment = self.training.get_db(db, "c", "enroll")
            self.assertEqual("blocked", enrollment["status"])
            self.assertEqual(0, enrollment["completed_minutes"])

    def test_corrupted_escrow_cancel_fails_closed_without_terminal_or_mint(
        self,
    ) -> None:
        self._offering()
        started = self._start()
        with self.e._write_db() as db:
            db.execute(
                """UPDATE politics_commitments SET status='consumed',consumed=amount
                   WHERE campaign_id='c' AND id=?""",
                (started["commitment_id"],),
            )
        with (
            self.assertRaisesRegex(ValueError, "cannot be safely refunded"),
            self.e._write_db() as db,
        ):
            self.training.cancel_teaching_db(
                db,
                "c",
                "enroll",
                reason="cancel corrupted escrow",
                revision=self._revision(db),
                when=START,
                command_id="cancel-corrupt",
            )

        self.assertEqual(80.0, self._balance("character", "student"))
        self.assertEqual(0.0, self._balance("npc", "teacher"))
        with self.e._db() as db:
            self.assertEqual(
                "active", self.training.get_db(db, "c", "enroll")["status"]
            )
            self.assertFalse(
                db.execute(
                    """SELECT 1 FROM institution_teaching_terminal_receipts
                       WHERE campaign_id='c' AND enrollment_id='enroll'"""
                ).fetchone()
            )

    def test_mismatched_waiver_policy_is_rejected_before_enrollment(self) -> None:
        self._offering(price=0, waived=True)
        with (
            self.assertRaisesRegex(ValueError, "does not match"),
            self.e._write_db() as db,
        ):
            self.training.start_teaching_db(
                db,
                "c",
                student={"kind": "character", "id": "student"},
                educator={"kind": "npc", "id": "teacher"},
                offering_id="offer",
                waiver={
                    "policy_id": "unauthorized.policy",
                    "source_id": "teacher",
                    "reason": "Instructor override",
                },
                revision=self._revision(db),
                when=START,
                enrollment_id="unauthorized",
                command_id="unauthorized-waiver",
            )
        with self.e._db() as db:
            self.assertFalse(
                db.execute(
                    """SELECT 1 FROM institution_teaching_enrollments
                       WHERE campaign_id='c' AND id='unauthorized'"""
                ).fetchone()
            )


if __name__ == "__main__":
    unittest.main()
