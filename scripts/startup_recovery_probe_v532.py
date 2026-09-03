#!/usr/bin/env python3
"""Exercise the real Windows first-run recovery from a pip-less private venv."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import world_engine_startup as startup


def _run(command: list[str], *, cwd: Path, env: dict[str, str] | None = None, timeout: int = 300) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="world-engine-v532-pipless-") as temporary:
        base = Path(temporary)
        install = base / "install"
        data = base / "persistent"
        install.mkdir()
        shutil.copy2(ROOT / "requirements.txt", install / "requirements.txt")
        created = _run(
            [sys.executable, "-m", "venv", "--without-pip", str(install / ".venv")],
            cwd=install,
            timeout=120,
        )
        if created.returncode:
            print(created.stdout + created.stderr, file=sys.stderr)
            return 1

        startup.persistent_data_dir = lambda: data
        messages: list[str] = []
        python_exe = startup.ensure_runtime_python(install, status=messages.append)
        pip_probe = _run([str(python_exe), "-m", "pip", "--version"], cwd=install, timeout=60)
        import_probe = _run(
            [str(python_exe), "-c", "import fastapi,pydantic,uvicorn,webview; print('IMPORTS_OK')"],
            cwd=install,
            timeout=60,
        )
        dependency_log = data / "logs" / "dependency_install.log"
        log_text = dependency_log.read_text(encoding="utf-8") if dependency_log.is_file() else ""

        vbs_probe: dict[str, object]
        cscript = shutil.which("cscript.exe")
        if os.name == "nt" and cscript:
            environment = dict(os.environ)
            environment["WORLD_ENGINE_VBS_SYNTAX_ONLY"] = "1"
            completed = _run([cscript, "//nologo", str(ROOT / "START_WORLD_ENGINE.vbs")], cwd=ROOT, env=environment, timeout=30)
            vbs_probe = {"executed": True, "passed": completed.returncode == 0, "exit_code": completed.returncode}
        else:
            vbs_probe = {"executed": False, "passed": os.name != "nt", "reason": "Windows Script Host unavailable"}

        checks = {
            "version": startup.VERSION == "5.3.2",
            "pip_repaired": pip_probe.returncode == 0,
            "dependencies_import": import_probe.returncode == 0 and "IMPORTS_OK" in import_probe.stdout,
            "repair_was_logged": "ensurepip repair" in log_text,
            "repair_was_reported": any("Repairing the private Python package installer" in item for item in messages),
            "vbs_parses": bool(vbs_probe["passed"]),
        }
        result = {
            "probe": "WE532-PIPLESS-VENV-1.0",
            "checks": checks,
            "vbs": vbs_probe,
            "passed": all(checks.values()),
        }
        print(json.dumps(result, indent=2))
        return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
