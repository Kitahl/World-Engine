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
import tempfile
from pathlib import Path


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


@atexit.register
def _remove_pytest_data_root() -> None:
    if not _configured_test_root:
        shutil.rmtree(_PYTEST_DATA_ROOT, ignore_errors=True)
