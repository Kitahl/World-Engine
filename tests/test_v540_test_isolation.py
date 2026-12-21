"""Regression gates preventing tests and schema tooling from touching live saves."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import conftest
from world_engine import WorldEngine

ROOT = Path(__file__).resolve().parents[1]


def _child_env(*, trap: Path, test_root: Path) -> dict[str, str]:
    env = dict(os.environ)
    env.pop("WORLD_ENGINE_DATA_DIR", None)
    env.pop("WORLD_ENGINE_DB", None)
    env["WORLD_ENGINE_PYTEST_DATA_DIR"] = str(test_root)
    env["LOCALAPPDATA"] = str(trap)
    env["APPDATA"] = str(trap)
    env["PYTHONUTF8"] = "1"
    return env


def test_collection_imports_app_only_inside_pytest_data_root(tmp_path: Path) -> None:
    trap = tmp_path / "live-store-trap"
    test_root = tmp_path / "controlled-pytest"
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "--collect-only",
            "-q",
            "tests/test_openapi_compat.py",
            "-p",
            "no:cacheprovider",
        ],
        cwd=ROOT,
        env=_child_env(trap=trap, test_root=test_root),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert not (trap / "WorldEngine").exists()
    assert (test_root / "world_engine.sqlite3").is_file()


def test_plain_app_import_does_not_create_default_campaign(tmp_path: Path) -> None:
    controlled = tmp_path / "app-import"
    env = dict(os.environ)
    env["WORLD_ENGINE_DATA_DIR"] = str(controlled)
    env["WORLD_ENGINE_DB"] = str(controlled / "world_engine.sqlite3")
    env["PYTHONUTF8"] = "1"
    code = (
        "import json,sqlite3,app; "
        "db=sqlite3.connect(app.DB_PATH); "
        "print(json.dumps({'campaigns':db.execute('select count(*) from campaigns').fetchone()[0],"
        "'schema':db.execute('pragma user_version').fetchone()[0]}))"
    )
    completed = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    evidence = json.loads(completed.stdout.strip().splitlines()[-1])
    assert evidence == {"campaigns": 0, "schema": WorldEngine.SCHEMA_VERSION}


def test_openapi_export_binds_app_to_disposable_state_before_import() -> None:
    source = (ROOT / "scripts" / "export_openapi.py").read_text(encoding="utf-8")
    temp_index = source.index('TemporaryDirectory(prefix="world-engine-openapi-")')
    import_index = source.index("from app import app")
    assert temp_index < import_index
    assert 'os.environ["WORLD_ENGINE_DB"]' in source[temp_index:import_index]


@pytest.mark.parametrize(
    ("command", "label"),
    [
        (["C:/isolated/tools/cloudflared-2026.exe", "tunnel", "--url", "http://127.0.0.1:8000"], "cloudflared"),
        (["ngrok.exe", "http", "8000"], "ngrok"),
    ],
)
def test_pytest_external_tunnel_guard_recognizes_only_safe_labels(
    command: list[str], label: str
) -> None:
    assert conftest._external_tunnel_executable(command) == label
    assert "127.0.0.1" not in label
    assert "isolated" not in label


def test_pytest_external_tunnel_guard_allows_non_tunnel_children() -> None:
    assert conftest._external_tunnel_executable([sys.executable, "-c", "print('ok')"]) is None
    assert conftest._external_tunnel_executable(["cloudflared.exe", "version"]) is None


def test_pytest_external_tunnel_guard_blocks_before_process_creation() -> None:
    with pytest.raises(RuntimeError, match="pytest blocked a real external tunnel launch \\(cloudflared\\)"):
        subprocess.Popen(
            [
                "C:/does-not-exist/cloudflared.exe",
                "tunnel",
                "--url",
                "http://127.0.0.1:8000",
                "--no-autoupdate",
            ]
        )
