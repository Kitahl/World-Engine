"""Process-wide pytest isolation for World Engine.

This file is loaded before test-module collection.  Several tests import the
FastAPI module at module scope, so setting a temporary data root inside a test
class is too late: the process-global engine would already be attached to the
user's persistent database.  Preserve an explicit caller override, otherwise
force every collected test onto one disposable store.
"""

from __future__ import annotations

import atexit
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

_configured_test_root = os.environ.get("WORLD_ENGINE_PYTEST_DATA_DIR", "").strip()
_PYTEST_DATA_ROOT = (
    Path(_configured_test_root).expanduser().resolve()
    if _configured_test_root
    else Path(tempfile.mkdtemp(prefix="world-engine-pytest-"))
)
_PYTEST_DATA_ROOT.mkdir(parents=True, exist_ok=True)

# Intentionally override the ordinary runtime variables. A developer may select
# a stable *test* root through WORLD_ENGINE_PYTEST_DATA_DIR, but pytest is never
# allowed to inherit the user's runtime database by accident.
os.environ["WORLD_ENGINE_DATA_DIR"] = str(_PYTEST_DATA_ROOT)
os.environ["WORLD_ENGINE_DB"] = str(_PYTEST_DATA_ROOT / "world_engine.sqlite3")


def _external_tunnel_executable(command: object) -> str | None:
    """Return a safe executable label for forbidden real tunnel launches."""

    if not isinstance(command, (list, tuple)) or not command:
        return None
    executable = Path(os.fspath(command[0])).name.casefold()
    arguments = {str(item).casefold() for item in command[1:]}
    if executable.startswith("cloudflared") and "tunnel" in arguments:
        return "cloudflared"
    if executable in {"ngrok", "ngrok.exe"} and any(
        item in arguments for item in ("http", "tcp", "tunnel", "start")
    ):
        return "ngrok"
    return None


@pytest.fixture(autouse=True)
def _block_real_external_tunnels(monkeypatch: pytest.MonkeyPatch) -> None:
    """Require tests to mock the endpoint seam before starting a tunnel."""

    real_popen = subprocess.Popen

    def guarded_popen(command: object, *args: object, **kwargs: object):
        executable = _external_tunnel_executable(command)
        if executable is not None:
            raise RuntimeError(
                "pytest blocked a real external tunnel launch "
                f"({executable}); mock the endpoint process boundary explicitly"
            )
        return real_popen(command, *args, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", guarded_popen)


@atexit.register
def _remove_pytest_data_root() -> None:
    if not _configured_test_root:
        shutil.rmtree(_PYTEST_DATA_ROOT, ignore_errors=True)
