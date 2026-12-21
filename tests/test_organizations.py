from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from world_engine import WorldEngine
from world_engine.organizations import MAX_RANK, OrganizationKernel


class OrganizationKernelTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.engine = WorldEngine(Path(self.tmp.name) / "world.sqlite3")
        self.engine.ensure_campaign("c", "Organizations", "1492-01-01T00:00:00+00:00")
        self.engine.ensure_campaign("other", "Other", "1492-01-01T00:00:00+00:00")
        for faction_id in ("guild", "primary", "guild_two"):
            self.engine.upsert_faction("c", faction_id, faction_id.title())
        self.engine.upsert_faction("other", "guild", "Other Guild")
        self.engine.upsert_npc(
            "c", "incumbent", "Incumbent", hp=5, max_hp=5, faction_id="primary"
        )
        self.engine.upsert_npc(
            "c", "candidate", "Candidate", hp=5, max_hp=5, faction_id="primary"
        )
        self.engine.upsert_npc(
            "c", "outsider", "Outsider", hp=5, max_hp=5, faction_id="primary"
        )
        self.engine.upsert_npc("other", "foreign", "Foreign", hp=5, max_hp=5)
        self.engine.upsert_character("c", "hero", "Hero", hp=5, max_hp=5)
        self.kernel = OrganizationKernel(self.engine)
        with self.engine._write_db() as db:
            self.kernel.install_schema_db(db)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _organization(self, *, visibility: str = "private") -> None:
        self.kernel.save_profile(
            "c",
            "guild",
            kind="guild",
            objectives=["agency-goal:protect-market"],
            visibility=visibility,
            state={"private_note": "do not disclose"},
        )
        self.kernel.save_role(
            "c", "guild", "director", title="Director", rank=10, succession_enabled=True
        )
        self.kernel.save_role(
            "c", "guild", "clerk", title="Clerk", rank=1, succession_enabled=False
        )

    def test_profiles_roles_and_memberships_are_campaign_scoped_and_private_by_default(
        self,
    ) -> None:
        self._organization()
        profile = self.kernel.get_profile("c", "guild")
        self.assertEqual(["agency-goal:protect-market"], profile["objectives"])
        self.assertIsNone(self.kernel.public_profile_snapshot("c", "guild"))
        with self.assertRaises(KeyError):
            self.kernel.set_membership(
                "c", "guild", "npc", "foreign", eligible_role_ids=["director"]
            )
        membership = self.kernel.set_membership(
            "c", "guild", "npc", "candidate", eligible_role_ids=["director"]
        )
        self.assertEqual("active", membership["status"])
        self.assertEqual(["director"], membership["eligible_role_ids"])
        self.assertEqual(
            [membership], self.kernel.list_actor_memberships("c", "npc", "candidate")
        )
        with self.assertRaises(KeyError):
            self.kernel.set_membership(
                "c", "guild", "npc", "outsider", eligible_role_ids=["unknown"]
            )
        with self.assertRaises(TypeError):
            self.kernel.set_membership(
                "c", "guild", "npc", "outsider", eligible_role_ids="director"
            )

    def test_role_assignment_requires_living_explicitly_eligible_member(self) -> None:
        self._organization()
        self.kernel.set_membership(
            "c", "guild", "npc", "candidate", eligible_role_ids=["director"]
        )
        self.kernel.set_membership(
            "c", "guild", "npc", "outsider", eligible_role_ids=["clerk"]
        )
        with self.assertRaises(ValueError):
            self.kernel.assign_role("c", "guild", "director", "npc", "outsider")
        role = self.kernel.assign_role("c", "guild", "director", "npc", "candidate")
        self.assertEqual(("npc", "candidate"), (role["holder_kind"], role["holder_id"]))
        with self.assertRaises(ValueError):
            self.kernel.set_membership(
                "c", "guild", "npc", "candidate", eligible_role_ids=[]
            )
        with self.assertRaises(ValueError):
            self.kernel.assign_role("c", "guild", "director", "npc", None)
        self.kernel.set_membership(
            "c", "guild", "character", "hero", eligible_role_ids=["clerk"]
        )
        self.kernel.assign_role("c", "guild", "clerk", "character", "hero")
        ended = self.kernel.end_membership("c", "guild", "character", "hero")
        self.assertEqual("ended", ended["status"])
        clerk = self.kernel.assign_role("c", "guild", "clerk", None, None)
        self.assertIsNone(clerk["holder_id"])

    def test_death_succession_only_uses_eligible_living_npc_and_preserves_primary_faction(
        self,
    ) -> None:
        self._organization(visibility="public")
        self.kernel.set_membership(
            "c", "guild", "npc", "incumbent", eligible_role_ids=["director"]
        )
        self.kernel.set_membership(
            "c", "guild", "npc", "candidate", eligible_role_ids=["director"]
        )
        self.kernel.set_membership(
            "c", "guild", "npc", "outsider", eligible_role_ids=["clerk"]
        )
        self.kernel.assign_role("c", "guild", "director", "npc", "incumbent")
        with self.engine._write_db() as db:
            db.execute(
                "UPDATE npcs SET status='dead',hp=0 WHERE campaign_id='c' AND id='incumbent'"
            )
            revision = self.engine._next_revision(db, "c")
            changes = self.kernel._apply_succession_db(
                db,
                "c",
                "incumbent",
                world_time="1492-01-02T00:00:00+00:00",
                revision=revision,
            )
            event = db.execute(
                "SELECT payload_json FROM events WHERE campaign_id='c' AND event_type='organization_role_succession'"
            ).fetchone()
        self.assertEqual(
            [{"faction_id": "guild", "role_id": "director", "successor": "candidate"}],
            changes,
        )
        self.assertIn('"to":"candidate"', event["payload_json"])
        self.assertEqual("primary", self.engine.get_npc("c", "candidate")["faction_id"])
        self.assertEqual("primary", self.engine.get_npc("c", "outsider")["faction_id"])
        public = self.kernel.public_profile_snapshot("c", "guild")
        self.assertEqual("guild", public["kind"])
        self.assertNotIn("state", public)

    def test_job_validation_reuses_faction_employer_terms_without_a_second_job_system(
        self,
    ) -> None:
        self._organization()
        with self.engine._write_db() as db:
            self.kernel.validate_faction_employment_terms_db(
                db, "c", "guild", {"employer_kind": "faction", "employer_id": "guild"}
            )
            with self.assertRaises(ValueError):
                self.kernel.validate_faction_employment_terms_db(
                    db,
                    "c",
                    "guild",
                    {"employer_kind": "faction", "employer_id": "primary"},
                )


if __name__ == "__main__":
    unittest.main()


class OrganizationKernelHardeningTests(OrganizationKernelTests):
    def _revision(self) -> int:
        with self.engine._db() as db:
            return int(
                db.execute("SELECT revision FROM campaigns WHERE id='c'").fetchone()[0]
            )

    def test_public_profile_never_exposes_private_objectives_and_audits_are_private(
        self,
    ) -> None:
        self._organization(visibility="public")
        public = self.kernel.public_profile_snapshot("c", "guild")
        self.assertEqual(
            {"campaign_id": "c", "faction_id": "guild", "kind": "guild"}, public
        )
        with self.engine._db() as db:
            event = db.execute(
                "SELECT sensitivity,scope_type,principal_kind,principal_id,payload_json FROM events WHERE campaign_id='c' AND event_type='organization_profile_saved' ORDER BY id DESC"
            ).fetchone()
        self.assertEqual(("PRIVATE", "ENTITY", "faction", "guild"), tuple(event[:4]))
        self.assertIn('"perceivable":false', event["payload_json"])
        self.assertNotIn("protect-market", event["payload_json"])

    def test_living_npc_is_rejected_before_succession_writes(self) -> None:
        self._organization()
        self.kernel.set_membership(
            "c", "guild", "npc", "incumbent", eligible_role_ids=["director"]
        )
        self.kernel.assign_role("c", "guild", "director", "npc", "incumbent")
        before = self._revision()
        with self.engine._write_db() as db, self.assertRaises(ValueError):
            self.kernel._apply_succession_db(
                db,
                "c",
                "incumbent",
                world_time="1492-01-01T00:00:00+00:00",
                revision=before,
            )
        self.assertEqual(before, self._revision())
        self.assertEqual(
            "active",
            self.kernel.list_actor_memberships("c", "npc", "incumbent")[0]["status"],
        )

    def test_death_helper_then_succession_is_private_and_multi_org_isolated(
        self,
    ) -> None:
        self._organization()
        self.kernel.save_profile("c", "guild_two", kind="chapter")
        self.kernel.save_role(
            "c", "guild_two", "warden", title="Warden", succession_enabled=True
        )
        for faction_id, role_id in (("guild", "director"), ("guild_two", "warden")):
            self.kernel.set_membership(
                "c", faction_id, "npc", "incumbent", eligible_role_ids=[role_id]
            )
            self.kernel.set_membership(
                "c", faction_id, "npc", "candidate", eligible_role_ids=[role_id]
            )
            self.kernel.assign_role("c", faction_id, role_id, "npc", "incumbent")
        with self.engine._write_db() as db:
            revision = self.engine._next_revision(db, "c")
            changes = self.engine._mark_npc_dead_db(
                db,
                "c",
                "incumbent",
                revision=revision,
                world_time="1492-01-02T00:00:00+00:00",
                cause="test",
            )
            events = db.execute(
                "SELECT sensitivity,scope_type,payload_json FROM events WHERE campaign_id='c' AND event_type='organization_role_succession'"
            ).fetchall()
        self.assertEqual(2, len(changes))
        self.assertTrue(
            all(
                row[0] == "PRIVATE"
                and row[1] == "ENTITY"
                and '"perceivable":false' in row[2]
                for row in events
            )
        )

    def test_idempotent_reopen_end_and_limits_preserve_times_and_revisions(
        self,
    ) -> None:
        self._organization()
        first = self.kernel.set_membership(
            "c", "guild", "npc", "candidate", eligible_role_ids=["director"]
        )
        revision = self._revision()
        repeat = self.kernel.set_membership(
            "c", "guild", "npc", "candidate", eligible_role_ids=["director"]
        )
        self.assertEqual(first["joined_world_time"], repeat["joined_world_time"])
        self.assertEqual(revision, self._revision())
        ended = self.kernel.end_membership("c", "guild", "npc", "candidate")
        ending_revision = self._revision()
        self.assertEqual(
            ended["left_world_time"],
            self.kernel.end_membership("c", "guild", "npc", "candidate")[
                "left_world_time"
            ],
        )
        self.assertEqual(ending_revision, self._revision())
        self.engine.advance_world("c", 60, simulate=False)
        reopened = self.kernel.set_membership(
            "c", "guild", "npc", "candidate", eligible_role_ids=["director"]
        )
        self.assertNotEqual(first["joined_world_time"], reopened["joined_world_time"])
        with self.assertRaises(ValueError):
            self.kernel.save_profile("c", "guild", kind="guild", objectives=["x"] * 33)
        with self.assertRaises(ValueError):
            self.kernel.set_membership(
                "c", "guild", "npc", "candidate", eligible_role_ids=["director"] * 33
            )
        with self.assertRaises(ValueError):
            self.kernel.save_role(
                "c", "guild", "overflow", title="Overflow", rank=MAX_RANK + 1
            )
        with self.assertRaises(TypeError):
            self.kernel.set_membership("c", "guild", "npc", True, eligible_role_ids=[])

    def test_failing_audit_rolls_back_and_dead_character_cannot_join(self) -> None:
        original = self.engine._insert_event
        self.engine._insert_event = lambda *_a, **_k: (_ for _ in ()).throw(
            RuntimeError("audit fail")
        )
        try:
            with self.assertRaises(RuntimeError):
                self.kernel.save_profile("c", "guild", kind="guild")
        finally:
            self.engine._insert_event = original
        with self.assertRaises(KeyError):
            self.kernel.get_profile("c", "guild")
        with self.engine._write_db() as db:
            db.execute(
                "UPDATE characters SET status='dead' WHERE campaign_id='c' AND id='hero'"
            )
        self._organization()
        with self.assertRaises(ValueError):
            self.kernel.set_membership(
                "c", "guild", "character", "hero", eligible_role_ids=["clerk"]
            )
