from __future__ import annotations

import tempfile
import unittest
from collections import defaultdict
from pathlib import Path

from world_engine import WorldEngine
from world_engine.population import PopulationKernel
from world_engine.procedural import ProceduralWorldGenerator

PROFILE = {
    "stages": [
        {
            "id": "childhood",
            "age_band": "child",
            "initial_share": 0.2,
            "labor_participation": 0,
            "birth_rate_annual": 0,
            "death_rate_annual": 0.01,
            "expected_residence_days": 7,
        },
        {
            "id": "adulthood",
            "age_band": "adult",
            "initial_share": 0.6,
            "labor_participation": 0.7,
            "birth_rate_annual": 0.02,
            "death_rate_annual": 0.015,
            "expected_residence_days": 30,
        },
        {
            "id": "elderhood",
            "age_band": "elder",
            "initial_share": 0.2,
            "labor_participation": 0,
            "birth_rate_annual": 0,
            "death_rate_annual": 0.04,
        },
    ]
}


class GeneratedDemographicPayloadTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.engine = WorldEngine(Path(self.tmp.name) / "world.sqlite3")
        self.engine.ensure_campaign("c", "Generated demographics")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    @staticmethod
    def _cohorts(generation: dict) -> list[dict]:
        return generation["payload"]["population_cohorts"]

    def test_default_pure_generation_is_stable_and_keeps_legacy_mixed_shape(
        self,
    ) -> None:
        generator = ProceduralWorldGenerator()
        first = generator.generate("profile-stability", namespace="demographic")
        second = generator.generate("profile-stability", namespace="demographic")
        self.assertEqual(first, second)
        cohorts = self._cohorts(first)
        self.assertTrue(cohorts)
        self.assertTrue(all(row["age_band"] == "mixed" for row in cohorts))
        self.assertTrue(all(row.get("next_cohort_id") is None for row in cohorts))
        self.assertTrue(
            all(row.get("transition_rate_annual", 0) == 0 for row in cohorts)
        )

    def test_explicit_profile_splits_each_generated_cohort_without_inventing_people(
        self,
    ) -> None:
        generator = ProceduralWorldGenerator()
        baseline = generator.generate("profile-split", namespace="demographic")
        explicit = generator.generate(
            "profile-split", namespace="demographic", demographic_profile=PROFILE
        )
        replay = generator.generate(
            "profile-split", namespace="demographic", demographic_profile=PROFILE
        )
        self.assertEqual(explicit, replay)

        original = {row["location_id"]: row["count"] for row in self._cohorts(baseline)}
        by_location: dict[str, list[dict]] = defaultdict(list)
        for row in self._cohorts(explicit):
            by_location[row["location_id"]].append(row)
        self.assertEqual(set(original), set(by_location))
        stage_ids = {stage["id"] for stage in PROFILE["stages"]}
        for location_id, rows in by_location.items():
            self.assertEqual(3, len(rows))
            self.assertEqual(
                float(original[location_id]), sum(float(row["count"]) for row in rows)
            )
            stages = {row["state"]["generated_demographic_stage"]: row for row in rows}
            self.assertEqual(stage_ids, set(stages))
            self.assertEqual(0, stages["childhood"]["labor_participation"])
            self.assertEqual(0.7, stages["adulthood"]["labor_participation"])
            self.assertEqual(
                stages["childhood"]["id"],
                stages["adulthood"]["state"]["child_cohort_id"],
            )
            self.assertEqual(
                0.01, stages["adulthood"]["state"]["child_death_rate_annual"]
            )
            self.assertEqual(
                stages["adulthood"]["id"], stages["childhood"]["next_cohort_id"]
            )
            self.assertEqual(
                stages["elderhood"]["id"], stages["adulthood"]["next_cohort_id"]
            )
            self.assertIsNone(stages["elderhood"]["next_cohort_id"])

    def test_configured_campaign_profile_is_read_only_and_is_used_only_when_staging(
        self,
    ) -> None:
        kernel = PopulationKernel(self.engine)
        kernel.configure_generated_demographic_profile("c", PROFILE)
        revision = self.engine.get_campaign("c")["revision"]
        staged = self.engine.stage_generated_world(
            "c",
            "profile-batch",
            "profile-stage",
            namespace="demographic",
            expected_revision=revision,
        )
        cohorts = self._cohorts(staged["generation"])
        self.assertTrue(cohorts)
        self.assertTrue(all(row["age_band"] != "mixed" for row in cohorts))
        validation = self.engine.author_validate("c", "profile-batch")
        self.assertTrue(validation["valid"], validation)


if __name__ == "__main__":
    unittest.main()
