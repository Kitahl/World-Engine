#!/usr/bin/env python3
"""Check the desktop visual integration inputs from source without opening a save."""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import struct
import zlib
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
INDEX = "docs/action_controller_index.json"
REFERENCE = "docs/visual/RIVERHAVEN_ASCII.png"
ART = "docs/visual/ART_DIRECTION.json"
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


def read_source(path: str) -> ast.Module:
    return ast.parse((ROOT / path).read_bytes(), filename=path)


def definition(body, name, kinds):
    for node in body:
        if isinstance(node, kinds) and node.name == name:
            return node
    raise ValueError(f"definition of {name} is missing")


def literal_version(tree, name):
    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
        else:
            continue
        if any(isinstance(target, ast.Name) and target.id == name for target in targets):
            value = node.value
            if isinstance(value, ast.Constant) and isinstance(value.value, str) and value.value:
                return {"line": node.lineno, "value": value.value}
            break
    raise ValueError(f"expected a string literal for {name}")


def index_schema(tree):
    builder = definition(tree.body, "build_index", FUNCTIONS)
    for node in builder.body:
        if not isinstance(node, ast.Return) or not isinstance(node.value, ast.Dict):
            continue
        for key, value in zip(node.value.keys, node.value.values):
            if isinstance(key, ast.Constant) and key.value == "schema_version":
                if isinstance(value, ast.Constant) and isinstance(value.value, str) and value.value:
                    return {"line": key.lineno, "value": value.value}
    raise ValueError("expected a string literal for build_index's schema_version")


def read_index():
    data = json.loads((ROOT / INDEX).read_bytes())
    if not isinstance(data, dict):
        raise ValueError("expected an index object")
    for field in ("contract_version", "schema_version"):
        if not isinstance(data.get(field), str) or not data[field]:
            raise ValueError(f"expected a non-empty {field}")
    families = data.get("families")
    if not isinstance(families, list) or not families:
        raise ValueError("expected a non-empty families list")
    count = 0
    for ordinal, family in enumerate(families, start=1):
        operations = family.get("operations") if isinstance(family, dict) else None
        if not isinstance(operations, list) or any(not isinstance(row, dict) for row in operations):
            raise ValueError(f"expected operation objects for family {ordinal}")
        count += len(operations)
    summary = data.get("summary")
    declared = summary.get("operation_count") if isinstance(summary, dict) else None
    if not count or type(declared) is not int or count != declared:
        raise ValueError(f"counted {count} operation rows, summary.operation_count is {declared!r}")
    return {
        "contract_version": data["contract_version"],
        "schema_version": data["schema_version"],
        "public_operation_count": count,
    }


def read_reference():
    data = (ROOT / REFERENCE).read_bytes()
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("invalid PNG signature")
    if len(data) < 33 or data[8:16] != b"\x00\x00\x00\rIHDR":
        raise ValueError("missing or incomplete PNG IHDR")
    width, height = struct.unpack_from(">II", data, 16)
    (crc,) = struct.unpack_from(">I", data, 29)
    if zlib.crc32(data[12:29]) != crc or not (0 < width < 2**31 and 0 < height < 2**31):
        raise ValueError("invalid PNG IHDR checksum or dimensions")
    return {"width": width, "height": height, "sha256": hashlib.sha256(data).hexdigest()}


def read_art():
    art = json.loads((ROOT / ART).read_bytes())
    if not isinstance(art, dict) or not isinstance(art.get("reference"), dict):
        raise ValueError("expected reference metadata")
    ref = art["reference"]
    if ref.get("path") != REFERENCE:
        raise ValueError(f"expected {REFERENCE}")
    motifs = art.get("motifs")
    palette = art.get("palette")
    if not isinstance(palette, dict) or not isinstance(motifs, dict) or not motifs:
        raise ValueError("missing palette or motifs")
    for key, rows in motifs.items():
        if not isinstance(rows, list) or not rows:
            raise ValueError(f"missing glyph rows in {key}")
        for row in rows:
            if (not isinstance(row, list) or len(row) not in (2, 4)
                    or not isinstance(row[0], str) or row[0] not in palette
                    or not isinstance(row[1], str) or not row[1].strip()
                    or any(type(i) is not int or i < 0 for i in row[2:])):
                raise ValueError(f"invalid glyph row in {key}")
    return {"motifs": len(motifs), "colors": len(palette), "size": ref.get("size"),
            "sha256": ref.get("sha256")}


def inspect_methods(tree, class_name, *, required, public=False):
    cls = definition(tree.body, class_name, ast.ClassDef)
    methods = {node.name: node.lineno for node in cls.body if isinstance(node, FUNCTIONS)}
    missing = sorted(set(required) - methods.keys())
    if missing:
        raise ValueError(f"{class_name} is missing methods: {', '.join(missing)}")
    found = {class_name: cls.lineno}
    for name, line in methods.items():
        if name in required or (public and not name.startswith("_")):
            found[f"{class_name}.{name}"] = line
    return found


def preflight():
    sources = {}
    errors = []

    def inspect(path, check):
        try:
            sources[path] = check()
        except (OSError, SyntaxError, ValueError) as exc:
            errors.append(f"{path}: {exc}")

    player = "standalone_player.py"
    inspect(player, lambda: inspect_methods(
        read_source(player), "PlayerSession", public=True,
        required=("get_state", "refresh", "suggest", "stage_turn", "pending", "approve", "reject",
                  "play_local", "watch_step", "get_receipt", "_publish", "_apply"),
    ))
    window = "standalone_window.py"
    inspect(window, lambda: inspect_methods(
        read_source(window), "_PlayerWindow",
        required=("_build_play", "_show_state", "_render_scene", "_refresh_scene", "_show_options",
                  "_option_selected", "_play_selected", "_stage", "_decide", "_show_receipt", "_start_watch"),
    ))
    projection = "world_engine/desktop.py"
    inspect(projection, lambda: inspect_methods(read_source(projection), "DesktopProjectionKernel",
            required=("snapshot",)))

    def spatial_source():
        tree = read_source("world_engine/spatial.py")
        projector = definition(tree.body, "project_spatial_map_db", FUNCTIONS)
        return {"WESPACE_VERSION": literal_version(tree, "WESPACE_VERSION"),
                "project_spatial_map_db": projector.lineno}

    inspect("world_engine/spatial.py", spatial_source)
    contract = "world_engine/action_contracts.py"
    inspect(contract, lambda: {"ACTION_CONTRACT_VERSION": literal_version(
        read_source(contract), "ACTION_CONTRACT_VERSION")})
    generator = "scripts/action_controller_index.py"
    inspect(generator, lambda: {"schema_version": index_schema(read_source(generator))})
    inspect(INDEX, read_index)
    inspect(REFERENCE, read_reference)
    inspect(ART, read_art)
    if ART in sources and REFERENCE in sources:
        ref, art = sources[REFERENCE], sources[ART]
        if art["sha256"] != ref["sha256"] or art["size"] != [ref["width"], ref["height"]]:
            errors.append(f"{REFERENCE} differs from the chosen image in {ART}. Restore the original PNG.")

    for field, path, symbol in (("contract_version", contract, "ACTION_CONTRACT_VERSION"),
                                ("schema_version", generator, "schema_version")):
        if INDEX in sources and path in sources:
            observed = sources[INDEX][field]
            expected = sources[path][symbol]
            if observed != expected["value"]:
                errors.append(f"{INDEX}: {field} {observed!r} differs from {expected['value']!r} "
                              f"at {path}:{expected['line']}. Refresh the controller index.")
    return {"status": "failed" if errors else "passed", "sources": sources, "errors": errors}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="emit a JSON report")
    args = parser.parse_args()
    report = preflight()
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"Visual preflight {report['status']}")
        for path, details in report["sources"].items():
            print(path)
            for label, value in details.items():
                if isinstance(value, dict):
                    print(f"  {label} (line {value['line']}) = {value['value']}")
                elif path.endswith(".py"):
                    print(f"  {label} (line {value})")
                else:
                    print(f"  {label} = {value}")
        for error in report["errors"]:
            print(f"ERROR: {error}")
    return int(bool(report["errors"]))


if __name__ == "__main__":
    raise SystemExit(main())
