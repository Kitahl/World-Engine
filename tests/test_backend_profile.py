"""The profiling tool must measure honestly without retaining private SQL."""
from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
import tracemalloc
from pathlib import Path

import pytest

from scripts.profile_backend import check_budget, measure, summarize


def test_sample_summary_and_explicit_budget_results():
    report = {**summarize([1.0, 5.0, 3.0, 4.0, 2.0]),
              "python_peak_bytes": 80, "sql_trace_callbacks": 2}
    assert report["p50_ms"] == 3.0
    assert report["p95_ms"] == report["p99_ms"] == 5.0
    assert check_budget(report)["status"] == "unconfigured"
    assert check_budget(report, max_p95_ms=5, max_peak_bytes=80, max_sql=2)["status"] == "passed"
    assert check_budget(report, max_sql=1)["status"] == "failed"
    with pytest.raises(ValueError):
        check_budget(report, max_p95_ms=float("nan"))
    for values in ([], [-1], [float("inf")], [float("nan")]):
        with pytest.raises(ValueError):
            summarize(values)


def test_measurement_rolls_back_and_does_not_retain_sql_values():
    with sqlite3.connect(":memory:") as db:
        db.execute("CREATE TABLE private(value TEXT)")
        def operation():
            db.execute("INSERT INTO private VALUES('PRIVATE_SQL_CANARY')")
            return db.execute("SELECT count(*) FROM private").fetchone()[0]
        report = measure(operation, db, samples=3)
        assert db.execute("SELECT count(*) FROM private").fetchone()[0] == 0
        assert report["samples"] == 3
        assert report["sql_trace_callbacks"] == 2
        assert report["python_peak_bytes"] > 0
        assert "PRIVATE_SQL_CANARY" not in json.dumps(report)
        assert not tracemalloc.is_tracing()


def test_failed_measurement_rolls_back_and_preserves_external_tracer():
    with sqlite3.connect(":memory:") as db:
        db.execute("CREATE TABLE kept(value INTEGER)")
        def fail():
            db.execute("INSERT INTO kept VALUES(1)")
            raise RuntimeError("injected failure")
        with pytest.raises(RuntimeError, match="injected failure"):
            measure(fail, db, samples=1)
        assert db.execute("SELECT count(*) FROM kept").fetchone()[0] == 0
        tracemalloc.start()
        try:
            with pytest.raises(RuntimeError, match="existing tracemalloc"):
                measure(lambda: None, db, samples=1)
            assert tracemalloc.is_tracing()
        finally:
            tracemalloc.stop()


def test_cli_budget_failure_is_persisted_and_returns_nonzero(tmp_path):
    root = Path(__file__).resolve().parents[1]
    output = tmp_path / "budget_failure.json"
    command = [sys.executable, str(root / "scripts" / "profile_backend.py"),
               "--scenario", "routes", "--scales", "3", "--samples", "2",
               "--max-sql", "0", "--output", str(output)]
    result = subprocess.run(command, cwd=tmp_path, capture_output=True, text=True, timeout=60, check=False)
    assert result.returncode == 1, result.stdout + result.stderr
    receipt = json.loads(output.read_text(encoding="utf-8"))
    assert receipt["results"][0]["budget"]["status"] == "failed"
    assert receipt["results"][0]["sql_trace_callbacks"] > 0
    before = output.read_bytes()
    repeated = subprocess.run(command, cwd=tmp_path, capture_output=True, text=True, timeout=60, check=False)
    assert repeated.returncode != 0
    assert output.read_bytes() == before
