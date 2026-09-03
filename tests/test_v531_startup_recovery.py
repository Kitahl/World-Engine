"""Windows bootstrap recovery regressions for World Engine 5.3.1."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

import world_engine_startup as startup


def _completed(returncode: int, *, stdout: str = "", stderr: str = "") -> SimpleNamespace:
    return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)


def test_incomplete_existing_venv_repairs_missing_pip(tmp_path: Path) -> None:
    root = tmp_path / "install"
    py = root / ".venv" / "Scripts" / "python.exe"
    py.parent.mkdir(parents=True)
    py.write_bytes(b"placeholder")
    (root / "requirements.txt").write_text("fastapi\n", encoding="utf-8")
    data = tmp_path / "persistent"
    probes = [_completed(1, stderr="No module named pip"), _completed(0), _completed(0)]

    with (
        patch.object(startup, "venv_python", return_value=py),
        patch.object(startup, "persistent_data_dir", return_value=data),
        patch.object(startup, "run_text", side_effect=probes) as run,
        patch.object(startup.subprocess, "run", return_value=_completed(0, stdout="pip installed")) as commands,
    ):
        assert startup.ensure_runtime_python(root, status=lambda _message: None) == py

    assert commands.call_count == 1
    assert commands.call_args.args[0][1:] == ["-m", "ensurepip", "--upgrade", "--default-pip"]
    assert run.call_count == 3
    assert "ensurepip repair" in (data / "logs" / "dependency_install.log").read_text(encoding="utf-8")


def test_unrunnable_private_python_gets_one_bounded_rebuild(tmp_path: Path) -> None:
    root = tmp_path / "install"
    py = root / ".venv" / "Scripts" / "python.exe"
    py.parent.mkdir(parents=True)
    py.write_bytes(b"corrupt")
    data = tmp_path / "persistent"
    probes = [OSError("not a valid executable"), _completed(0), _completed(0)]
    commands = [_completed(1, stderr="not a valid executable"), _completed(0, stdout="rebuilt")]

    with (
        patch.object(startup, "venv_python", return_value=py),
        patch.object(startup, "persistent_data_dir", return_value=data),
        patch.object(startup, "run_text", side_effect=probes),
        patch.object(startup, "_captured_dependency_command", side_effect=commands) as captured,
    ):
        assert startup.ensure_runtime_python(root, status=lambda _message: None) == py

    assert captured.call_count == 2
    assert "ensurepip" in captured.call_args_list[0].args[0]
    assert "--clear" in captured.call_args_list[1].args[0]
    assert "private runtime rebuild" in (data / "logs" / "dependency_install.log").read_text(encoding="utf-8")

def test_pip_repair_failure_is_actionable_and_logged(tmp_path: Path) -> None:
    root = tmp_path / "install"
    py = root / ".venv" / "Scripts" / "python.exe"
    py.parent.mkdir(parents=True)
    py.write_bytes(b"placeholder")
    data = tmp_path / "persistent"

    with (
        patch.object(startup, "venv_python", return_value=py),
        patch.object(startup, "persistent_data_dir", return_value=data),
        patch.object(startup, "run_text", return_value=_completed(1)),
        patch.object(
            startup.subprocess,
            "run",
            return_value=_completed(1, stderr="ensurepip failed for a measured reason"),
        ),
        pytest.raises(startup.StartupError) as raised,
    ):
        startup.ensure_runtime_python(root, status=lambda _message: None)

    message = str(raised.value)
    assert "ensurepip failed for a measured reason" in message
    assert "dependency_install.log" in message
    assert "ensurepip failed for a measured reason" in (
        data / "logs" / "dependency_install.log"
    ).read_text(encoding="utf-8")


def test_dependency_failure_reports_tail_and_log(tmp_path: Path) -> None:
    root = tmp_path / "install"
    py = root / ".venv" / "Scripts" / "python.exe"
    py.parent.mkdir(parents=True)
    py.write_bytes(b"placeholder")
    (root / "requirements.txt").write_text("missing-package\n", encoding="utf-8")
    data = tmp_path / "persistent"

    with (
        patch.object(startup, "venv_python", return_value=py),
        patch.object(startup, "persistent_data_dir", return_value=data),
        patch.object(startup, "run_text", side_effect=[_completed(0), _completed(1)]),
        patch.object(
            startup.subprocess,
            "run",
            return_value=_completed(1, stderr="No matching distribution found"),
        ),
        pytest.raises(startup.StartupError) as raised,
    ):
        startup.ensure_runtime_python(root, status=lambda _message: None)

    message = str(raised.value)
    assert "No matching distribution found" in message
    assert "dependency_install.log" in message


def test_vbs_has_visible_bootstrap_fallback_and_failure_notice() -> None:
    source = Path("START_WORLD_ENGINE.vbs").read_text(encoding="utf-8")
    assert "WORLD_ENGINE_VBS_SYNTAX_ONLY" in source
    assert 'batch = fso.BuildPath(root, "START_WORLD_ENGINE.bat")' in source
    assert "If probe <> 0 Then" in source
    assert "shell.Run Chr(34) & batch & Chr(34), 1, False" in source
    assert "MsgBox" in source
    assert r'dataRoot = shell.ExpandEnvironmentStrings("%LOCALAPPDATA%\WorldEngine")' in source
    assert "World Engine 5.3.2 startup failed" in source


@pytest.mark.skipif(os.name != "nt" or shutil.which("cscript.exe") is None, reason="Windows Script Host required")
def test_vbs_parses_in_windows_script_host() -> None:
    environment = dict(os.environ)
    environment["WORLD_ENGINE_VBS_SYNTAX_ONLY"] = "1"
    completed = subprocess.run(
        [shutil.which("cscript.exe"), "//nologo", "START_WORLD_ENGINE.vbs"],
        cwd=Path.cwd(),
        env=environment,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr


@pytest.mark.skipif(os.name != "nt", reason="cmd.exe behavior is Windows-specific")
@pytest.mark.parametrize("fake_exit", [0, 7])
def test_bat_preserves_python_exit_code_without_stale_block_expansion(tmp_path: Path, fake_exit: int) -> None:
    shutil.copy2("START_WORLD_ENGINE.bat", tmp_path / "START_WORLD_ENGINE.bat")
    (tmp_path / "world_engine_startup.py").write_text("# fake target\n", encoding="utf-8")
    fake_bin = tmp_path / "fake-bin"
    fake_bin.mkdir()
    (fake_bin / "py.cmd").write_text(f"@echo fake py invoked\r\n@exit /b {fake_exit}\r\n", encoding="utf-8")
    environment = dict(os.environ)
    environment["PATH"] = str(fake_bin) + os.pathsep + environment.get("PATH", "")

    completed = subprocess.run(
        ["cmd.exe", "/d", "/c", str(tmp_path / "START_WORLD_ENGINE.bat")],
        cwd=tmp_path,
        env=environment,
        input="\n",
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )

    assert completed.returncode == fake_exit
    output = completed.stdout + completed.stderr
    assert "fake py invoked" in output


def test_active_startup_surfaces_use_patch_version() -> None:
    assert startup.VERSION == "5.3.2"
    assert "5.3.2" in Path("START_WORLD_ENGINE.bat").read_text(encoding="utf-8")
    assert "5.1.1" not in Path("START_WORLD_ENGINE.bat").read_text(encoding="utf-8")
