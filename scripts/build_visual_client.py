"""Run isolated visual checks and optionally build a fresh Windows candidate."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

from checklist_runner import ROOT, command_text, isolated_environment

FOCUSED = (
    "tests/test_visual_map.py", "tests/test_c2_presentation.py",
    "tests/test_c3_nearby_work.py", "tests/test_c4_player.py",
    "tests/test_standalone_watch_window.py", "tests/test_c4_creature_window.py",
)
VISUAL_SOURCES = (
    "docs/visual/ART_DIRECTION.json", "docs/visual/ASTRA_LIGHT.md",
    "docs/visual/LAMPLIGHT.md", "docs/visual/RIVERHAVEN_ASCII.png",
    "docs/visual/RIVERHAVEN_LAMPLIGHT.png", "docs/visual/START_HERE.txt",
    "scripts/build_visual_client.py", "scripts/visual_preflight.py",
    "standalone_glyphs.py", "standalone_map.py", "tests/test_visual_map.py",
)


def validate_manifest() -> None:
    names = (ROOT / "PLAYER_SOURCE_FILES.txt").read_text(encoding="utf8").splitlines()
    if len(names) != len({name.casefold() for name in names}):
        raise ValueError("Duplicate source manifest entries")
    for name in names:
        path = (ROOT / name).resolve()
        if not path.is_relative_to(ROOT) or not path.is_file() or path.relative_to(ROOT).as_posix() != name:
            raise ValueError(f"Unsafe or missing manifest source {name}")
    positions = [names.index(name) for name in VISUAL_SOURCES]
    if positions != sorted(positions):
        raise ValueError("Visual source entries are out of order")
    print(f"Manifest {len(names)} sources, {len(positions)} visual entries", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--all", action="store_true", help="Run checks and build unless --check-only is set")
    parser.add_argument("--check-only", action="store_true", help="Run checks without building")
    parser.add_argument("--package-only", action="store_true", help="Retry packaging after checks were run separately")
    venv = ROOT / ".venv/Scripts/python.exe"
    parser.add_argument("--python", type=Path, default=venv if venv.is_file() else Path(sys.executable))
    parser.add_argument("--tools", type=Path, default=ROOT / "../../artifacts/player_bundle_tools_1217")
    parser.add_argument("--mcp", type=Path, default=ROOT / "../../artifacts/we_mcp_1217")
    parser.add_argument("--out", type=Path, help="New output directory; must not exist")
    args = parser.parse_args()
    if args.package_only and (args.all or args.check_only):
        parser.error("--package-only cannot be combined with --all or --check-only")
    if not (args.all or args.check_only or args.package_only):
        parser.error("select --all, --check-only, or --package-only")
    out = (args.out or ROOT / "reports/visual_runs" / time.strftime("%Y%m%dT%H%M%S" )).resolve()
    if out.exists():
        parser.error(f"output already exists: {out}")
    python = args.python.resolve()
    tools, mcp = args.tools.resolve(), args.mcp.resolve()
    print(f"Output {out}\nPython {python}\nTools {tools}\nMCP {mcp}", flush=True)
    if not python.is_file():
        print("HOLD missing interpreter", flush=True)
        return 1
    holds = []
    deps = [tools, mcp, mcp / "win32", mcp / "win32/lib", mcp / "pywin32_system32"]
    missing_deps = [str(p) for p in deps if not p.is_dir()]
    if missing_deps:
        print(f"Missing dependency directories: {missing_deps}", flush=True)

    def run(label: str, command: list[str], *, capture: bool = False) -> bool:
        with tempfile.TemporaryDirectory(prefix="we-visual-") as temp:
            env = isolated_environment(Path(temp))
            env["TEMP"] = env["TMP"] = temp
            env["PYTHONPATH"] = os.pathsep.join(map(str, deps))
            if capture:
                env["WE_CAPTURE_DIR"] = str(out / "captures")
            print(f"{label} {command_text(command)}", flush=True)
            start = time.monotonic()
            try:
                result = subprocess.run(command, cwd=ROOT, env=env, timeout=1800)
                ok = result.returncode == 0
                status = str(result.returncode)
            except (OSError, subprocess.TimeoutExpired) as exc:
                ok, status = False, str(exc)
            print(f"{label} exit {status}, {time.monotonic() - start:.2f}s", flush=True)
            if not ok:
                holds.append(label)
            return ok

    py = [str(python), "-B"]
    if not args.package_only:
        out.mkdir(parents=True, exist_ok=False)
        (out / "captures").mkdir()
        run("preflight", py + ["scripts/visual_preflight.py"])
        missing = [name for name in FOCUSED if not (ROOT / name).is_file()]
        if missing:
            holds.append("focused inputs")
            print(f"Missing focused tests: {missing}", flush=True)
        present = [name for name in FOCUSED if name not in missing]
        if present:
            junit = out / "focused.junit.xml"
            run("focused tests and captures", py + ["-m", "pytest", "-q", "-p", "no:cacheprovider",
                "--junitxml", str(junit), *present], capture=True)
            if junit.is_file():
                try:
                    cases = list(ET.parse(junit).iter("testcase"))
                    if not cases or any(c.find("skipped") is not None for c in cases):
                        holds.append("empty or skipped checks")
                    if len(list((out / "captures").glob("*.bmp"))) < 4:
                        holds.append("missing screenshots")
                    skipped = sum(case.find("skipped") is not None for case in cases)
                    failed = sum(case.find("failure") is not None or case.find("error") is not None for case in cases)
                    print(f"Test cases {len(cases)}, skipped {skipped}, failed {failed}; report {junit}; captures {out / 'captures'}", flush=True)
                    expected = {"real-1653x952.bmp", "fixture-1653x952.bmp", "fixture-1080x730.bmp", "fixture-800x580.bmp"}
                    missing_captures = expected - {p.name for p in (out / "captures").glob("*.bmp")}
                    if missing_captures:
                        holds.append("capture evidence")
                        print(f"HOLD missing captures {sorted(missing_captures)}", flush=True)
                except ET.ParseError as exc:
                    holds.append("test report")
                    print(f"Invalid test report {exc}", flush=True)
        run("index audit", py + ["scripts/development_workflow.py", "--audit"])
    try:
        validate_manifest()
    except ValueError as exc:
        holds.append("source manifest")
        print(f"HOLD source manifest: {exc}", flush=True)
    if args.package_only or (args.all and not args.check_only):
        if missing_deps:
            holds.append("packaging dependencies")
        elif not holds:
            target = out if args.package_only else out / "package"
            run("Windows package", py + ["scripts/build_desktop_milestone.py", "--tools", str(tools),
                "--mcp", str(mcp), "--out", str(target)])
    print(f"HOLD {', '.join(holds)}" if holds else "Selected steps passed", flush=True)
    return int(bool(holds))


if __name__ == "__main__":
    raise SystemExit(main())
