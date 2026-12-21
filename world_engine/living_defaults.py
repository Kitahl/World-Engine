"""Versioned new-game assumptions; not a retrofit or empirical life table.

The current low-level generator already authors human settlement cohorts.
These gameplay rates approximately preserve its prior aggregate birth/death
and labor rates, while making stage transitions and nonzero child mortality
explicit. Other settings can supply their own validated generation profiles.
"""
from copy import deepcopy

LIVING_WORLD_PROFILE_VERSION = "WE-LIVING-HUMAN-1.0"

_DEMOGRAPHICS = {"stages": [
    {"id": "childhood", "age_band": "child", "initial_share": 0.25,
     "labor_participation": 0, "birth_rate_annual": 0, "death_rate_annual": 0.01,
     "expected_residence_days": 18 * 365},
    {"id": "adulthood", "age_band": "adult", "initial_share": 0.60,
     "labor_participation": 0.85, "birth_rate_annual": 0.02 / 0.60, "death_rate_annual": 0.012,
     "expected_residence_days": 47 * 365},
    {"id": "elderhood", "age_band": "elder", "initial_share": 0.15,
     "labor_participation": 0.25, "birth_rate_annual": 0, "death_rate_annual": 0.035},
]}

_EMPLOYMENT = {
    "wage_mode": "completed_shift", "wage_amount": 1, "currency_key": "gp",
    "shift_minutes": 480, "max_commute_hours": 0, "job_capacity": 1,
    "wealth_need": 80,
}


def new_game_demographics():
    return deepcopy(_DEMOGRAPHICS)


def new_game_employment():
    return deepcopy(_EMPLOYMENT)
