from __future__ import annotations

import copy
import math
import tempfile
import unittest
from pathlib import Path

from world_engine import WorldEngine
from world_engine.population import PopulationKernel

PROFILE = {
    "stages": [
        {
            "id": "childhood",
            "age_band": "child",
            "initial_share": 0.2,
            "labor_participation": 0,
            "birth_rate_annual": 0,
            "death_rate_annual": 0,
            "expected_residence_days": 7,
        },
        {
            "id": "adulthood",
            "age_band": "adult",
            "initial_share": 0.6,
            "labor_participation": 0.7,
            "birth_rate_annual": 365,
            "death_rate_annual": 0,
            "expected_residence_days": 30,
        },
        {
            "id": "elderhood",
            "age_band": "elder",
            "initial_share": 0.2,
            "labor_participation": 0,
            "birth_rate_annual": 0,
            "death_rate_annual": 0,
        },
    ]
}


class GeneratedDemographicProfileTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.engine = WorldEngine(Path(self.tmp.name) / "world.sqlite3")
        self.engine.ensure_campaign("c", "Demographics", "1492-01-01T23:00:00+00:00")
        self.engine.ensure_campaign("other", "Other", "1492-01-01T23:00:00+00:00")
        for campaign_id in ("c", "other"):
            self.engine.upsert_location(campaign_id, "origin", "Origin")
        self.kernel = PopulationKernel(self.engine)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _stage_values(self, profile: dict, stage_id: str) -> dict:
        return self.kernel.generated_cohort_stage_values(
            profile,
            stage_id,
            {"childhood": "children", "adulthood": "adults", "elderhood": "elders"},
        )

    def _save_stage_cohorts(self, profile: dict, *, adult_count: float) -> None:
        for stage_id, count in (
            ("childhood", 0),
            ("adulthood", adult_count),
            ("elderhood", 0),
        ):
            values = self._stage_values(profile, stage_id)
            if stage_id == "adulthood":
                values["state"] = {**values["state"], "child_cohort_id": "children"}
            self.kernel.save_cohort(
                "c",
                {"childhood": "children", "adulthood": "adults", "elderhood": "elders"}[
                    stage_id
                ],
                "origin",
                count=count,
                livelihood="dependent" if stage_id == "childhood" else "mixed",
                replace_legacy=True,
                **values,
            )

    def _cohort_total(self) -> float:
        with self.engine._db() as db:
            return float(
                db.execute(
                    "SELECT COALESCE(SUM(count), 0) FROM population_cohorts WHERE campaign_id='c'"
                ).fetchone()[0]
            )

    def test_profile_is_explicit_isolated_and_exposes_mean_stage_rates(self) -> None:
        self.kernel.configure("c", state={"unrelated_setting": "kept"})
        self.assertIsNone(self.kernel.generated_demographic_profile("c"))

        configured = self.kernel.configure_generated_demographic_profile("c", PROFILE)
        assert configured is not None
        self.assertEqual(PROFILE, configured)
        self.assertEqual(PROFILE, self.kernel.generated_demographic_profile("c"))
        self.assertIsNone(self.kernel.generated_demographic_profile("other"))
        self.assertEqual(
            "kept", self.kernel.configure("c")["state"]["unrelated_setting"]
        )

        child = self._stage_values(configured, "childhood")
        adult = self._stage_values(configured, "adulthood")
        elder = self._stage_values(configured, "elderhood")
        self.assertEqual(
            ("child", "adults"), (child["age_band"], child["next_cohort_id"])
        )
        self.assertAlmostEqual(365 / 7, child["transition_rate_annual"])
        self.assertAlmostEqual(365 / 30, adult["transition_rate_annual"])
        self.assertEqual(
            ("elder", None, 0.0),
            (
                elder["age_band"],
                elder["next_cohort_id"],
                elder["transition_rate_annual"],
            ),
        )
        self.assertEqual(7, child["state"]["expected_residence_days"])

    def test_profile_rejects_invalid_or_ambiguous_lifecycle_data(self) -> None:
        invalid_profiles = []
        bad_bool = copy.deepcopy(PROFILE)
        bad_bool["stages"][0]["expected_residence_days"] = True
        invalid_profiles.append(bad_bool)
        bad_nan = copy.deepcopy(PROFILE)
        bad_nan["stages"][1]["birth_rate_annual"] = math.nan
        invalid_profiles.append(bad_nan)
        bad_zero = copy.deepcopy(PROFILE)
        bad_zero["stages"][0]["expected_residence_days"] = 0
        invalid_profiles.append(bad_zero)
        bad_birth_band = copy.deepcopy(PROFILE)
        bad_birth_band["stages"][0]["birth_rate_annual"] = 1
        invalid_profiles.append(bad_birth_band)
        bad_unknown = copy.deepcopy(PROFILE)
        bad_unknown["stages"][1]["unexpected"] = 1
        invalid_profiles.append(bad_unknown)
        bad_terminal_link = copy.deepcopy(PROFILE)
        bad_terminal_link["stages"][2]["expected_residence_days"] = 1
        invalid_profiles.append(bad_terminal_link)

        for profile in invalid_profiles:
            with self.subTest(profile=profile), self.assertRaises(ValueError):
                self.kernel.configure_generated_demographic_profile("c", profile)

        configured = self.kernel.configure_generated_demographic_profile("c", PROFILE)
        assert configured is not None
        with self.assertRaises(KeyError):
            self.kernel.generated_cohort_stage_values(
                configured,
                "unknown-stage",
                {"childhood": "children", "adulthood": "adults", "elderhood": "elders"},
            )
        with self.assertRaises(ValueError):
            self.kernel.generated_cohort_stage_values(
                configured,
                "childhood",
                {"childhood": "same", "adulthood": "same", "elderhood": "elders"},
            )

    def test_birth_is_added_after_transition_scan_and_population_change_is_explainable(
        self,
    ) -> None:
        configured = self.kernel.configure_generated_demographic_profile("c", PROFILE)
        assert configured is not None
        self.kernel.save_settlement(
            "c",
            "origin",
            housing_capacity=10_000,
            water_capacity=10_000,
            healthcare=1,
            sanitation=1,
            prosperity=1,
            stability=1,
            attractiveness=1,
        )
        # Two adults make the configured daily expected births exceed one after
        # environmental modifiers, so the deterministic aggregate rounding cannot
        # legitimately yield zero at this canonical day boundary.
        self._save_stage_cohorts(configured, adult_count=2)
        with self.engine._write_db() as db:
            db.execute(
                "UPDATE population_state SET food_capacity=10000 WHERE campaign_id=? AND location_id=?",
                ("c", "origin"),
            )
        before = self._cohort_total()

        result = self.engine.advance_world("c", 120, "configured demographic boundary")
        births = float(result["simulation"]["population_births"])
        self.assertGreater(births, 0.0)
        # Children are appended after the transition scan. Their seven-day
        # residence setting is a mean aggregate flow, not an exact birthday.
        with self.engine._db() as db:
            children = float(
                db.execute(
                    "SELECT count FROM population_cohorts WHERE campaign_id='c' AND id='children'"
                ).fetchone()[0]
            )
        self.assertEqual(births, children)
        self.assertAlmostEqual(before + births, self._cohort_total())

    def test_explicit_mortality_changes_only_the_recorded_population_total(
        self,
    ) -> None:
        mortality_profile = copy.deepcopy(PROFILE)
        mortality_profile["stages"][1]["birth_rate_annual"] = 0
        mortality_profile["stages"][1]["death_rate_annual"] = 365
        configured = self.kernel.configure_generated_demographic_profile(
            "c", mortality_profile
        )
        assert configured is not None
        self.kernel.save_settlement(
            "c", "origin", housing_capacity=1_000, water_capacity=1_000
        )
        self._save_stage_cohorts(configured, adult_count=1)

        result = self.engine.advance_world("c", 120, "configured mortality boundary")
        self.assertEqual(1.0, float(result["simulation"]["population_deaths"]))
        self.assertEqual(0.0, self._cohort_total())


if __name__ == "__main__":
    unittest.main()
