"""Explicit named-life dates and numerically stable mortality arithmetic.

Old birth-year-only saves keep their approximate age; dates are never invented.
Aggregate cohort residence times remain a separate Population model.
"""

from __future__ import annotations

import math
from datetime import date, datetime
from typing import Any, Mapping


def finite_nonnegative(value: Any, field: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be a finite non-negative number")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{field} must be a finite non-negative number") from exc
    if not math.isfinite(number) or number < 0:
        raise ValueError(f"{field} must be a finite non-negative number")
    return number


def validate_mortality(profile: Any) -> dict[str, Any]:
    if not isinstance(profile, Mapping):
        raise ValueError("mortality must be an object")
    result = dict(profile)
    if not isinstance(result.get("enabled", False), bool):
        raise ValueError("mortality.enabled must be boolean")
    for key in ("makeham", "A", "gompertz_b", "B", "gompertz_c", "C"):
        if key in result:
            result[key] = finite_nonnegative(result[key], f"mortality.{key}")
    return result


def normalized_birth_date(value: Any, birth_year: int, as_of: str) -> str:
    if not isinstance(value, str):
        raise ValueError("birth_date must be an ISO calendar date")
    try:
        birthday = date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("birth_date must be an ISO calendar date") from exc
    if birthday.isoformat() != value or birthday.year != birth_year:
        raise ValueError("birth_date must match birth_year and use YYYY-MM-DD")
    if birthday > datetime.fromisoformat(as_of).date():
        raise ValueError("birth_date cannot be in the future")
    return birthday.isoformat()


def age_at(birth_year: int, birth_date: str | None, as_of: str) -> tuple[int, str]:
    today = datetime.fromisoformat(as_of).date()
    if birth_date:
        birthday = date.fromisoformat(birth_date)
        age = today.year - birthday.year - ((today.month, today.day) < (birthday.month, birthday.day))
        return max(0, age), "explicit_birth_date"
    return max(0, today.year - int(birth_year)), "birth_year_approximation"


def mortality_probability(profile: Mapping[str, Any], age: float) -> float:
    """Daily Gompertz–Makeham risk, saturated before exponential overflow."""
    config = validate_mortality(profile)
    a = float(config.get("makeham", config.get("A", 0)))
    b = float(config.get("gompertz_b", config.get("B", 0)))
    c = float(config.get("gompertz_c", config.get("C", 0)))
    age = finite_nonnegative(age, "age")
    # Above annual hazard 40*year, daily risk rounds to one in binary64.
    saturation = 40.0 * 365.2425
    if a >= saturation:
        return 1.0
    if b > 0:
        log_hazard = math.log(b) + c * age
        if log_hazard >= math.log(saturation - a):
            return 1.0
        a += math.exp(log_hazard)
    return -math.expm1(-a / 365.2425)
