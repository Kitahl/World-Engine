"""Build fresh Windows artifacts, smoke-test extraction and publish only on success."""
from hashlib import sha256
from pathlib import Path
import argparse
import os
import subprocess
import sys
import tempfile
import zipfile

from checklist_runner import ROOT, isolated_environment


def source_paths():
    names = (ROOT / "PLAYER_SOURCE_FILES.txt").read_text(encoding="utf8").splitlines()
    if len(set(names)) != len(names):
        raise ValueError("Duplicate source manifest entries")
    for name in names:
        path = ROOT / name
        if (not path.is_file() or not path.resolve().is_relative_to(ROOT)
                or path.resolve().relative_to(ROOT).as_posix() != name
                or path.suffix.lower() in {".db", ".sqlite", ".sqlite3", ".env", ".key", ".log", ".pem"}):
            raise ValueError(f"Unsafe or missing source {name}")
        yield path


def fingerprint(paths):
    return {p: sha256(p.read_bytes()).digest() for p in paths}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tools", type=Path, required=True)
    parser.add_argument("--mcp", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    out = args.out.resolve()
    if out.exists():
        raise FileExistsError(out)
    tools, mcp = args.tools.resolve(strict=True), args.mcp.resolve(strict=True)
    original = fingerprint(source_paths())
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent, prefix="we-build-") as name:
        temp = Path(name)
        env = isolated_environment(temp)
        env["PYTHONPATH"] = os.pathsep.join(map(str, [tools, mcp, mcp/"win32", mcp/"win32/lib", mcp/"pywin32_system32"]))
        def run(*cmd):
            subprocess.run(cmd, cwd=ROOT, env=env, check=True, timeout=1800)
        py = sys.executable
        run(py, "-B", "scripts/development_workflow.py", "--audit")
        build = temp / "build"
        run(py, "-B", "-m", "PyInstaller", "--log-level", "WARN", "--distpath", build/"plugins",
            "--workpath", temp/"work", "player_windows.spec")
        ready = temp / "ready"
        ready.mkdir()
        binary = ready / "World_Engine_5_7_Windows_x64.zip"
        run(py, "-B", "scripts/package_local_player.py", build, binary, mcp, tools)
        extracted = temp / "clean"
        with zipfile.ZipFile(binary) as archive:
            archive.extractall(extracted)
        run(extracted/"World Engine 5.7/plugins/world-engine-desktop/WorldEngineBridge.exe", "--isolated-smoke")
        run(extracted/"World Engine 5.7/plugins/world-engine-desktop/WorldEngine.exe", "--isolated-map-smoke")
        source = ready / "World_Engine_5_7_Source.zip"
        with zipfile.ZipFile(source, "x", zipfile.ZIP_DEFLATED) as archive:
            for path, digest in original.items():
                data = path.read_bytes()
                if sha256(data).digest() != digest:
                    raise RuntimeError(f"Source changed during build: {path}")
                archive.writestr("World Engine 5.7 Source/" + path.relative_to(ROOT).as_posix(), data)
        hashes = []
        for path in (binary, source):
            with zipfile.ZipFile(path) as archive:
                if archive.testzip():
                    raise RuntimeError(f"Corrupt archive: {path}")
            hashes.append(f"{sha256(path.read_bytes()).hexdigest()}  {path.name}")
        (ready/"SHA256SUMS.txt").write_text("\n".join(hashes)+"\n", encoding="ascii")
        ready.rename(out)
        print(out)


if __name__ == "__main__":
    main()
