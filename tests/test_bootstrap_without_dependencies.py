"""Startup imports must remain usable before optional runtime dependencies exist."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _run_isolated(code: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-I", "-S", "-c", code],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def test_no_site_bootstrap_imports_never_pull_runtime_dependencies() -> None:
    code = f"""
import importlib
import json
import sys

sys.path.insert(0, {str(ROOT)!r})
blocked = {{"pydantic", "fastapi", "starlette", "uvicorn", "world_engine.engine"}}

class BlockRuntimeImports:
    def find_spec(self, fullname, path=None, target=None):
        if fullname in blocked or fullname.partition(".")[0] in blocked:
            raise AssertionError("bootstrap imported runtime dependency: " + fullname)
        return None

sys.meta_path.insert(0, BlockRuntimeImports())
for name in (
    "world_engine_startup",
    "world_engine_permanent_endpoint",
    "world_engine.process_guard",
    "world_engine.openapi_compat",
    "launcher",
):
    importlib.import_module(name)
assert "world_engine.engine" not in sys.modules
assert not any(name.partition(".")[0] in {{"pydantic", "fastapi", "starlette", "uvicorn"}} for name in sys.modules)
print(json.dumps({{"imports": "ok"}}, sort_keys=True))
"""
    completed = _run_isolated(code)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert json.loads(completed.stdout) == {"imports": "ok"}


def test_startup_help_runs_before_dependency_installation() -> None:
    code = f"""
import runpy
import sys

sys.path.insert(0, {str(ROOT)!r})
sys.argv = [{str(ROOT / "world_engine_startup.py")!r}, "--help"]
runpy.run_path(sys.argv[0], run_name="__main__")
"""
    completed = subprocess.run(
        [sys.executable, "-I", "-S", "-c", code],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "World Engine" in completed.stdout
    assert "--no-launcher" in completed.stdout


def test_normal_runtime_exports_remain_engine_identities_and_preload_first() -> None:
    code = f"""
import importlib
import json
import sys

sys.path.insert(0, {str(ROOT)!r})

class ImportOrder:
    sqlite_runtime_seen = False
    def find_spec(self, fullname, path=None, target=None):
        if fullname == "world_engine.sqlite_runtime":
            self.sqlite_runtime_seen = True
        if fullname == "world_engine.engine" and not self.sqlite_runtime_seen:
            raise AssertionError("world_engine.engine loaded before sqlite runtime preload")
        return None

order = ImportOrder()
sys.meta_path.insert(0, order)
from world_engine import DiceResult, WorldEngine
import world_engine
engine = importlib.import_module("world_engine.engine")

assert order.sqlite_runtime_seen
assert WorldEngine is engine.WorldEngine
assert DiceResult is engine.DiceResult
assert world_engine.WorldEngine is engine.WorldEngine
assert world_engine.DiceResult is engine.DiceResult
assert world_engine.__all__ == ["DiceResult", "WorldEngine"]
try:
    world_engine.not_an_export
except AttributeError:
    pass
else:
    raise AssertionError("unknown package attributes must raise AttributeError")
print(json.dumps({{"exports": "ok"}}, sort_keys=True))
"""
    completed = subprocess.run(
        [sys.executable, "-I", "-c", code],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert json.loads(completed.stdout) == {"exports": "ok"}
