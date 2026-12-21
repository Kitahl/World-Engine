"""Opt-in, disposable backend profiles; no player saves or external services.

Latency samples exclude fixture setup and memory/SQL instrumentation. Memory
and SQL counts come from a separate repeat starting at the same DB savepoint.
Python-traced memory is NOT process RSS or native SQLite/NumPy allocation size.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
import sys
import tempfile
import time
import tracemalloc
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from world_engine import WorldEngine  # private SQLite must be selected first
from world_engine.environment import EnvironmentKernel
from world_engine.spatial import build_original_world, validate_spatial_package


def summarize(samples):
    if not samples or any(not math.isfinite(v) or v < 0 for v in samples):
        raise ValueError("Samples must be nonempty, finite, nonnegative milliseconds")
    ordered = sorted(samples)
    return {"samples": len(samples), **{
        f"p{percentile}_ms": ordered[math.ceil(len(ordered) * percentile / 100) - 1]
        for percentile in (50, 95, 99)
    }, "max_ms": ordered[-1]}


def check_budget(report, *, max_p95_ms=None, max_peak_bytes=None, max_sql=None):
    limits = {"p95_ms": max_p95_ms, "python_peak_bytes": max_peak_bytes,
              "sql_trace_callbacks": max_sql}
    checks = {}
    for name, maximum in limits.items():
        if maximum is not None:
            if not math.isfinite(maximum) or maximum < 0:
                raise ValueError("Budget limits must be finite and nonnegative")
            checks[name] = {"maximum": maximum, "observed": report[name],
                            "passed": report[name] <= maximum}
    return {"status": ("passed" if all(c["passed"] for c in checks.values()) else "failed")
            if checks else "unconfigured", "checks": checks}


@contextmanager
def fixture(scenario, scale):
    if scenario == "map_validation":
        locations = [{"id": f"place_{i}", "name": f"Place {i}", "region": "bench"}
                     for i in range(scale)]
        package = build_original_world(locations, seed=716, namespace="profile",
                                       width=48, height=32)
        yield lambda: validate_spatial_package(package["spatial"]), None
        return
    with tempfile.TemporaryDirectory(prefix="we-backend-profile-") as temp:
        engine = WorldEngine(Path(temp) / "profile.sqlite3")
        engine.ensure_campaign("profile", "Disposable profile", "1492-07-01T05:00:00+00:00")
        engine.set_simulation_seed("profile", 716)
        for i in range(scale):
            engine.upsert_location("profile", f"place_{i}", f"Place {i}", region="bench")
            if scenario == "environment":
                engine.world_systems_dispatch("set_climate", "profile", {
                    "scope_type": "location", "scope_id": f"place_{i}",
                    "climate": "temperate", "state": {"actor_exposure": False}})
        with engine._write_db() as db:
            if scenario == "routes":
                for i in range(scale - 1):
                    db.execute("INSERT INTO location_links(campaign_id,from_id,to_id,travel_hours,road_quality,metadata_json,updated_at) VALUES(?,?,?,?,?,?,?)",
                               ("profile", f"place_{i}", f"place_{i+1}", 1.0, "road", "{}", engine._now()))
                operation = lambda: engine._lod_tiers_db(db, "profile", "place_0")
            elif scenario == "environment":
                kernel = EnvironmentKernel(engine)
                when = datetime(1492, 7, 1, 6, tzinfo=timezone.utc)
                operation = lambda: kernel.step_db(db, "profile", 1, when)
            else:
                raise ValueError("Unknown profile scenario")
            yield operation, db


def measure(operation, db, samples):
    if not 1 <= samples <= 100:
        raise ValueError("samples must be 1..100")
    if tracemalloc.is_tracing():
        raise RuntimeError("Run this profiler without an existing tracemalloc session")
    def once(instrumented=False):
        sql_count = 0
        def count(_statement):
            nonlocal sql_count
            sql_count += 1  # do not retain statements, IDs, values, or secrets
        if db is not None:
            db.execute("SAVEPOINT backend_profile")
        try:
            if instrumented:
                if db is not None:
                    db.set_trace_callback(count)
                tracemalloc.start()
            started = time.perf_counter_ns()
            result = operation()
            elapsed = (time.perf_counter_ns() - started) / 1_000_000
            peak = tracemalloc.get_traced_memory()[1] if instrumented else None
            return elapsed, peak, sql_count, result
        finally:
            if instrumented:
                tracemalloc.stop()
            if db is not None:
                db.set_trace_callback(None)
                db.execute("ROLLBACK TO backend_profile")
                db.execute("RELEASE backend_profile")
    once()  # separate warmup; all measured repeats see the same initial DB
    timings = [once()[0] for _ in range(samples)]
    _elapsed, peak, sql_count, _result = once(instrumented=True)
    return {**summarize(timings), "latency_ms": timings, "python_peak_bytes": peak,
            "sql_trace_callbacks": sql_count}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", choices=("routes", "environment", "map_validation", "all"), default="all")
    parser.add_argument("--scales", nargs="+", type=int, default=[8, 32])
    parser.add_argument("--samples", type=int, default=7)
    parser.add_argument("--max-p95-ms", type=float)
    parser.add_argument("--max-peak-bytes", type=int)
    parser.add_argument("--max-sql", type=int)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if any(not 1 <= n <= 128 for n in args.scales) or not 1 <= args.samples <= 100:
        parser.error("scales must be 1..128 and samples 1..100")
    if args.output.exists():
        parser.error("output already exists; use a new evidence path")
    if any(v is not None and (not math.isfinite(v) or v < 0) for v in
           (args.max_p95_ms, args.max_peak_bytes, args.max_sql)):
        parser.error("budgets must be finite and nonnegative")
    scenarios = ("routes", "environment", "map_validation") if args.scenario == "all" else (args.scenario,)
    source_names = ("world_engine/engine.py", "world_engine/environment.py", "world_engine/spatial.py", "scripts/profile_backend.py")
    before = {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in source_names}
    rows = []
    for scenario in scenarios:
        for scale in args.scales:
            with fixture(scenario, scale) as (operation, db):
                report = {"scenario": scenario, "scale": scale, **measure(operation, db, args.samples)}
            report["budget"] = check_budget(report, max_p95_ms=args.max_p95_ms,
                                             max_peak_bytes=args.max_peak_bytes, max_sql=args.max_sql)
            rows.append(report)
    evidence = {"profile_version": 1, "python": platform.python_version(), "platform": platform.platform(),
                "limits": "Warm microbenchmarks, not full-turn/network latency; Python heap, not RSS. Small-sample percentiles are descriptive only.",
                "source_sha256": before,
                "results": rows}
    after = {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in source_names}
    if before != after:
        raise RuntimeError("Profile source changed during measurement; repeat on stable source")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(evidence, stream, indent=2, allow_nan=False)
        stream.write("\n")
    print(json.dumps({"output": str(args.output), "scenarios": len(rows),
                      "budgets": [row["budget"]["status"] for row in rows]}))
    return 1 if any(row["budget"]["status"] == "failed" for row in rows) else 0


if __name__ == "__main__":
    raise SystemExit(main())
