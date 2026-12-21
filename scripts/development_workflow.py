"""Plan by row/source, synchronize schema markers, audit and run isolated evidence."""
import argparse
import ast
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import checklist_runner as runner
from ledger_reconcile import reconcile

ROOT = runner.ROOT
CONTRACT = "world_engine/action_contracts.py"
TARGETS = """GPT_INSTRUCTIONS.md CUSTOM_GPT_INSTRUCTIONS_V570.txt
openapi_actions.json openapi_actions_PERMANENT.json scripts/package_local_player.py
scripts/release_verify_v570.py plugins/world-engine-desktop/skills/play/SKILL.md""".split()


def sync(root, write=False):
    token = rb"WE-ACTION-CONTRACT-(\d+\.\d+)"
    version, = re.findall(rb'^ACTION_CONTRACT_VERSION = "' + token + rb'"', (root / CONTRACT).read_bytes(), re.M)
    pending = {}
    for name in TARGETS:
        path = root / name
        original = path.read_bytes()
        prefix = b"For contract " if name.endswith("SKILL.md") else b"WE-ACTION-CONTRACT-"
        revised, count = re.subn(prefix + rb"\d+\.\d+", prefix + version, original)
        if count != 1 or path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
            raise ValueError(f"Ambiguous contract target {name}")
        if name.endswith(".json"):
            json.loads(revised)
        if name.endswith(".txt") and len(revised) > 8000:
            raise ValueError("Instructions exceed 8000 bytes")
        if revised != original:
            pending[path] = (original, revised)
    if write:
        for path, (original, revised) in pending.items():
            if path.read_bytes() != original:
                raise ValueError(f"Concurrent edit {path}")
            path.write_bytes(revised)
    return version.decode(), [p.relative_to(root).as_posix() for p in pending]


def inventory(root):
    records = {}
    for file in sorted((root / "world_engine").glob("*.py")):
        source = file.read_text(encoding="utf-8-sig")
        if "PublicActionProvider" not in source:
            continue
        for node in ast.walk(ast.parse(source)):
            if not isinstance(node, ast.Call) or getattr(node.func, "id", "") != "PublicActionProvider":
                continue
            values = {kw.arg: kw.value for kw in node.keywords}
            name = getattr(values.get("capability_id"), "value", None)
            if isinstance(name, str):
                records.setdefault(name, []).append({
                    "source": f"{file.name}:{node.lineno}",
                    "handlers": {key: ast.unparse(values[key]) for key in
                                 ("contract_type", "reference_resolver", "executor", "context_projector")
                                 if key in values}})
    return records


def plan(root, manifest, rows, changed):
    groups = [g.id for g in manifest.groups if set(g.rows).intersection(rows)]
    covered = {i for g in manifest.groups for i in g.rows}
    if set(rows) - covered:
        raise ValueError(f"No mapped evidence for {sorted(set(rows) - covered)}")
    return runner.select_groups(manifest, groups, changed, root)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--row", action="append", type=int, default=[])
    parser.add_argument("--changed", action="append", default=[])
    parser.add_argument("--sync", action="store_true")
    parser.add_argument("--inventory", action="store_true")
    parser.add_argument("--audit", action="store_true")
    parser.add_argument("--refresh-index", action="store_true",
                        help="Rebuild the checklist, Codex, action index and offline lookup in dependency order.")
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--witness-actions", action="store_true",
                        help="Record exercised public operation IDs with --run.")
    parser.add_argument("--workers", type=int, choices=range(1, 5), default=2)
    args = parser.parse_args()
    if args.refresh_index or args.audit or args.run:
        with tempfile.TemporaryDirectory() as home:
            env = runner.isolated_environment(Path(home))
            scripts = (["plan_index"] if args.refresh_index else []) + ["action_controller_index", "action_lookup"]
            for script in scripts:
                command = [sys.executable, "-B", f"scripts/{script}.py"]
                if args.refresh_index:
                    command.append("--write")
                checked = subprocess.run(command, cwd=ROOT, env=env, timeout=120, stdout=subprocess.PIPE)
                if checked.returncode:
                    sys.stdout.buffer.write(checked.stdout)
                    return 1
            if (ROOT / "docs/C4_DECISION_MATRIX.md").is_file():
                command = [sys.executable, "-B", "scripts/c4_decision_matrix.py"]
                if not args.refresh_index:
                    command.append("--check")
                if subprocess.run(command, cwd=ROOT, env=env, timeout=120,
                                  stdout=subprocess.PIPE).returncode:
                    return 1
    ledger = reconcile(ROOT)
    if (args.audit or args.run) and not ledger["errors"]:
        from plan_index import render, codex_sections
        menus = ROOT / "world_engine/codex_sections.py"
        if not menus.exists() or menus.read_text(encoding="utf8") != codex_sections():
            ledger["errors"].append("Stale Codex. Run scripts/plan_index.py --write.")
        if (ROOT / "docs/DOT_CHECKLIST_INDEX.md").read_text(encoding="utf8") != render():
            ledger["errors"].append("Stale Dot index. Review the evidence then run scripts/plan_index.py --write.")
    manifest = runner.load_manifest(ROOT)
    groups = plan(ROOT, manifest, args.row, args.changed)
    version, drift = sync(ROOT, args.sync)
    result = {"counts": ledger["counts"], "errors": ledger["errors"], "version": version,
              "synchronized" if args.sync else "drift": drift,
              "groups": [g.id for g in groups], "units": len(runner.build_test_units(groups)),
              "unmapped": sorted(set(range(1,159)) - {i for g in manifest.groups for i in g.rows})}
    if args.inventory:
        result["static_provider_sites"] = inventory(ROOT)
    if args.audit or args.run:
        with tempfile.TemporaryDirectory() as home:
            proc = subprocess.run([sys.executable, "-B", "scripts/audit_player_action_connections.py"],
                                  cwd=ROOT, env=runner.isolated_environment(Path(home)),
                                  stdout=subprocess.PIPE, timeout=120)
            if proc.returncode:
                sys.stdout.buffer.write(proc.stdout)
                return 1
            result["admitted_capabilities"] = len(json.loads(proc.stdout)["capabilities"])
    print(json.dumps(result, indent=2), flush=True)
    if ledger["errors"] or (drift and not args.sync):
        return 1
    if args.run:
        return runner.main(["--run", "--workers", str(args.workers)] +
                           (["--witness-actions"] if args.witness_actions else []) +
                           [arg for g in groups for arg in ("--group", g.id)])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
